"""評測集 validator。

規則依 docs/adr/0001-eval-dataset-format.md。檢查分三層：

1. 結構（schema.py）：必填欄位、型別、列舉值、格式、未知欄位。
   這一層有錯就只回報結構錯誤，後兩層不執行。
2. 規則（不需要文字層）：狀態與類型的必要條件、split 樣式、配額、`text_gap` 上限、
   位置的文件在清單內、範圍不超過文件長度、dev 與 test 的必要段落重疊（警告）。
3. 位置（需要文字層）：文字層與 `[[documents]]` 相符、`page` 與 `start` 一致、
   不跨頁、頭尾不是空白字元、`check` 相符。

沒有傳入文字層時只做前兩層，CI 用這個模式。
退役的題目只檢查結構，並計入 split 樣式；其餘規則與位置都不檢查。
輸出只含欄位路徑、偏移與雜湊，不含文字層的內容。
"""

import hashlib
import os
import tomllib
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .issues import Issue
from .schema import (
    LONG_POSITION_CHARS,
    MAX_TEXT_GAP,
    MIN_EVIDENCE,
    QUOTAS,
    SPLIT_PATTERN,
    TYPES,
    Dataset,
    Document,
    Position,
    Question,
    Quota,
    parse_dataset,
)
from .textlayer import (
    TextLayer,
    TextLayerProvider,
    is_blank,
    pages_problem,
    span_check,
    text_sha256,
)


@dataclass(frozen=True, slots=True)
class TypeCount:
    """一個類型目前的題數（不含退役）與它的配額。"""

    type: str
    total: int
    dev: int
    test: int
    quota: Quota


@dataclass(frozen=True, slots=True)
class Report:
    """一次檢查的結果。"""

    issues: tuple[Issue, ...]
    # 結構正確時才有；結構有錯時是 None，規則與位置都沒有檢查
    dataset: Dataset | None
    # 是否對照文字層檢查了位置
    positions_checked: bool
    file_sha256: str | None = None

    @property
    def errors(self) -> tuple[Issue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "error")

    @property
    def warnings(self) -> tuple[Issue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "warning")

    @property
    def ok(self) -> bool:
        """沒有錯誤。警告不影響結果。"""
        return not self.errors


def validate_file(
    path: str | os.PathLike[str],
    *,
    text_layers: TextLayerProvider | None = None,
    require_full_quota: bool = False,
) -> Report:
    """檢查一個評測集檔案。參數見 `validate_raw`。讀不到檔案時丟出 `OSError`。"""
    data = Path(path).read_bytes()
    file_sha256 = hashlib.sha256(data).hexdigest()
    try:
        raw = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        issue = Issue("error", "toml-syntax", "(檔案)", f"不是合法的 TOML：{error}")
        return Report(
            issues=(issue,),
            dataset=None,
            positions_checked=False,
            file_sha256=file_sha256,
        )
    return validate_raw(
        raw,
        text_layers=text_layers,
        require_full_quota=require_full_quota,
        file_sha256=file_sha256,
    )


def validate_raw(
    raw: Mapping[str, Any],
    *,
    text_layers: TextLayerProvider | None = None,
    require_full_quota: bool = False,
    file_sha256: str | None = None,
) -> Report:
    """檢查 TOML 解析出的內容。

    - `text_layers`：輸入完整文件 ID、回傳文字層的函式。沒有傳入時不檢查位置。
    - `require_full_quota`：每個類型的總數、dev、test 都要剛好等於配額（1.0.0 定版時用）。
      預設只檢查沒有超過配額，因為評測集是分批標註的。
    """
    dataset, issues = parse_dataset(raw, file_sha256=file_sha256)
    if dataset is None:
        return Report(
            issues=tuple(issues),
            dataset=None,
            positions_checked=False,
            file_sha256=file_sha256,
        )

    documents = {document.id: document for document in dataset.documents}
    for question in dataset.all_questions:
        _check_question(question, dataset, documents, issues)
    _check_split(dataset, issues)
    _check_quota(dataset, require_full_quota, issues)
    _check_text_gap(dataset, issues)
    _check_overlap(dataset, issues)
    if text_layers is not None:
        _check_text_layers(dataset, text_layers, issues)

    return Report(
        issues=tuple(issues),
        dataset=dataset,
        positions_checked=text_layers is not None,
        file_sha256=file_sha256,
    )


def count_by_type(dataset: Dataset) -> tuple[TypeCount, ...]:
    """每個類型的題數（不含退役）與配額，順序同 `TYPES`。"""
    counts = []
    for question_type in TYPES:
        questions = [
            question for question in _active(dataset) if question.type == question_type
        ]
        counts.append(
            TypeCount(
                type=question_type,
                total=len(questions),
                dev=sum(question.split == "dev" for question in questions),
                test=sum(question.split == "test" for question in questions),
                quota=QUOTAS[question_type],
            )
        )
    return tuple(counts)


def _active(dataset: Dataset) -> tuple[Question, ...]:
    """沒有退役的題目。"""
    return tuple(
        question for question in dataset.all_questions if question.status != "retired"
    )


def _where(question: Question, field: str = "") -> str:
    base = f"questions[{question.id}]"
    return f"{base}.{field}" if field else base


def _error(issues: list[Issue], code: str, where: str, message: str) -> None:
    issues.append(Issue("error", code, where, message))


def _warning(issues: list[Issue], code: str, where: str, message: str) -> None:
    issues.append(Issue("warning", code, where, message))


# --- 規則：單一題目 ---


def _check_question(
    question: Question,
    dataset: Dataset,
    documents: Mapping[str, Document],
    issues: list[Issue],
) -> None:
    name = dataset.meta.name
    if question.id[:-4] != name:
        _error(
            issues,
            "bad-value",
            _where(question, "id"),
            f"id 要以語料名稱開頭：{name}-<三位數序號>",
        )

    if question.status == "retired":
        if question.retired_reason is None:
            _error(
                issues,
                "missing-field",
                _where(question, "retired_reason"),
                "退役的題目要寫退役原因",
            )
        return

    if question.status == "ready" and not question.source.reviewed:
        _error(
            issues,
            "not-reviewed",
            _where(question, "source.reviewed"),
            "ready 的題目要由人逐項核對過（reviewed = true）",
        )
    _check_type(question, issues)
    for field, position in question.iter_positions():
        _check_position(question, field, position, documents, issues)


def _check_type(question: Question, issues: list[Issue]) -> None:
    count = len(question.evidence)
    if question.type == "unanswerable":
        if count:
            _error(
                issues,
                "type-requirement",
                _where(question, "evidence"),
                f"unanswerable 類不得有必要段落，實際有 {count} 個；"
                "會誤導的段落請寫成 near_miss",
            )
    elif count < MIN_EVIDENCE[question.type]:
        _error(
            issues,
            "type-requirement",
            _where(question, "evidence"),
            f"{question.type} 類至少要有 {MIN_EVIDENCE[question.type]} 個必要段落，"
            f"實際有 {count} 個",
        )

    if question.type == "version":
        if question.old is None:
            _error(
                issues,
                "type-requirement",
                _where(question, "old"),
                "version 類要有舊版答案 [questions.old]",
            )
        elif not question.old.evidence:
            _error(
                issues,
                "type-requirement",
                _where(question, "old.evidence"),
                "version 類的舊版答案至少要有 1 個位置",
            )


def _check_position(
    question: Question,
    field: str,
    position: Position,
    documents: Mapping[str, Document],
    issues: list[Issue],
) -> None:
    where = _where(question, field)

    if question.status == "ready":
        for key in ("start", "end", "check"):
            if getattr(position, key) is None:
                _error(
                    issues,
                    "missing-field",
                    f"{where}.{key}",
                    "ready 的題目，位置要有 start、end、check",
                )
    elif position.label is None:
        _error(
            issues,
            "missing-field",
            f"{where}.label",
            "draft 的題目，位置要有 label",
        )

    document = documents.get(position.doc)
    if document is None:
        _error(
            issues,
            "unknown-document",
            f"{where}.doc",
            f"{position.doc} 不在 [[documents]] 清單內",
        )
        return
    if not position.has_range:
        return
    if position.end > document.chars:
        _error(
            issues,
            "out-of-range",
            f"{where}.end",
            f"end（{position.end}）超過文件的字元數（{document.chars}）",
        )
    length = position.end - position.start
    if length > LONG_POSITION_CHARS:
        _warning(
            issues,
            "long-position",
            where,
            f"位置長 {length} 字元，超過 {LONG_POSITION_CHARS}；只標回答所需的最少文字",
        )


# --- 規則：跨題目 ---


def _check_split(dataset: Dataset, issues: list[Issue]) -> None:
    """每個類型內依 id 順序（含退役的題目）重算 split，與檔案寫的比對。"""
    by_type: dict[str, list[Question]] = defaultdict(list)
    for question in sorted(dataset.all_questions, key=lambda question: question.seq):
        by_type[question.type].append(question)
    pattern = "、".join(SPLIT_PATTERN)
    for question_type, questions in by_type.items():
        for index, question in enumerate(questions):
            expected = SPLIT_PATTERN[index % len(SPLIT_PATTERN)]
            if question.split != expected:
                _error(
                    issues,
                    "split-mismatch",
                    _where(question, "split"),
                    f"應為 {expected}，檔案寫的是 {question.split}："
                    f"這是 {question_type} 類的第 {index + 1} 題"
                    f"（依 id 順序、含退役，樣式 {pattern}）",
                )


def _check_quota(
    dataset: Dataset, require_full_quota: bool, issues: list[Issue]
) -> None:
    for count in count_by_type(dataset):
        where = f"questions（{count.type} 類）"
        pairs = (
            ("總數", count.total, count.quota.total),
            ("dev", count.dev, count.quota.dev),
            ("test", count.test, count.quota.test),
        )
        for label, actual, limit in pairs:
            if actual > limit:
                _error(
                    issues,
                    "quota-exceeded",
                    where,
                    f"{label} {actual} 題，超過配額 {limit} 題（不含退役的題目）",
                )
            elif require_full_quota and actual < limit:
                _error(
                    issues,
                    "quota-incomplete",
                    where,
                    f"{label} {actual} 題，未達配額 {limit} 題（不含退役的題目）",
                )


def _check_text_gap(dataset: Dataset, issues: list[Issue]) -> None:
    gap_ids = [question.id for question in _active(dataset) if question.text_gap]
    if len(gap_ids) > MAX_TEXT_GAP:
        _error(
            issues,
            "text-gap-limit",
            "questions",
            f"text_gap 的題目有 {len(gap_ids)} 題（{'、'.join(gap_ids)}），"
            f"全評測集不得超過 {MAX_TEXT_GAP} 題",
        )


def _check_overlap(dataset: Dataset, issues: list[Issue]) -> None:
    """dev 題與 test 題的必要段落（含替代位置）重疊時提出警告。"""
    spans: dict[str, list[tuple[Question, str, Position]]] = {"dev": [], "test": []}
    for question in _active(dataset):
        for index, passage in enumerate(question.evidence, start=1):
            for alt_index, position in enumerate(passage.positions):
                if not position.has_range:
                    continue
                field = f"evidence[#{index}]"
                if alt_index:
                    field += f".alt[#{alt_index}]"
                spans[question.split].append((question, field, position))
    for dev_question, dev_field, dev in spans["dev"]:
        for test_question, test_field, test in spans["test"]:
            if dev.doc != test.doc or dev.end <= test.start or test.end <= dev.start:
                continue
            _warning(
                issues,
                "overlap-dev-test",
                _where(test_question, test_field),
                f"test 題的 [{test.start}:{test.end}) 與 dev 題 "
                f"{_where(dev_question, dev_field)} 的 [{dev.start}:{dev.end}) 重疊"
                f"（{test.doc}）",
            )


# --- 位置：對照文字層 ---


def _check_text_layers(
    dataset: Dataset, provider: TextLayerProvider, issues: list[Issue]
) -> None:
    references: dict[str, list[tuple[str, Position]]] = defaultdict(list)
    for question in _active(dataset):
        for field, position in question.iter_positions():
            references[position.doc].append((_where(question, field), position))

    for document in dataset.documents:
        where = f"documents[{document.id}]"
        layer = provider(document.id)
        if layer is None:
            _error(
                issues,
                "text-layer-missing",
                where,
                "找不到這份文件的文字層，位置無法檢查",
            )
            continue
        problem = _layer_mismatch(document, layer)
        if problem is not None:
            _error(issues, "text-layer-mismatch", where, problem)
            continue
        problem = pages_problem(layer)
        if problem is not None:
            _error(
                issues, "text-layer-pages", where, f"文字層的逐頁範圍有誤：{problem}"
            )
            continue
        for position_where, position in references[document.id]:
            _check_position_on_layer(position, position_where, layer, issues)


def _layer_mismatch(document: Document, layer: TextLayer) -> str | None:
    """文字層與 `[[documents]]` 的紀錄不符時回傳說明。不符就代表座標系不同。"""
    if layer.doc != document.id:
        return f"文字層的文件 ID 是 {layer.doc}"
    if len(layer.text) != document.chars:
        return f"字元數不符：評測集記錄 {document.chars}，文字層是 {len(layer.text)}"
    actual = text_sha256(layer.text)
    if actual != document.text_sha256:
        return f"text_sha256 不符：評測集記錄 {document.text_sha256}，文字層是 {actual}"
    return None


def _check_position_on_layer(
    position: Position, where: str, layer: TextLayer, issues: list[Issue]
) -> None:
    paged = layer.pages is not None
    if paged and position.page is None:
        _error(issues, "page-required", f"{where}.page", "有分頁的文件，page 必填")
    if not paged and position.page is not None:
        _error(
            issues,
            "page-unexpected",
            f"{where}.page",
            f"{position.doc} 沒有分頁，不能寫 page；請確認 doc 是否寫錯",
        )
    page_known = False
    if paged and position.page is not None:
        page_known = layer.page_by_number(position.page) is not None
        if not page_known:
            _error(
                issues,
                "page-mismatch",
                f"{where}.page",
                f"文字層沒有第 {position.page} 頁（共 {len(layer.pages)} 頁）",
            )

    # 範圍超過文件長度時，規則層已經報過 out-of-range
    if not position.has_range or position.end > len(layer.text):
        return
    start, end = position.start, position.end

    if paged:
        actual = layer.page_at(start)
        if page_known and actual.page != position.page:
            _error(
                issues,
                "page-mismatch",
                f"{where}.page",
                f"start（{start}）落在第 {actual.page} 頁，page 寫的是 {position.page}",
            )
        if end > actual.end:
            _error(
                issues,
                "cross-page",
                where,
                f"位置跨頁：第 {actual.page} 頁到 {actual.end} 為止，end 是 {end}；"
                "跨頁的句子要拆成兩個位置",
            )
    if is_blank(layer.text[start]):
        _error(issues, "blank-edge", f"{where}.start", "位置的開頭是空白字元")
    if is_blank(layer.text[end - 1]):
        _error(issues, "blank-edge", f"{where}.end", "位置的結尾是空白字元")
    if position.check is not None:
        actual_check = span_check(layer.text, start, end)
        if actual_check != position.check:
            _error(
                issues,
                "check-mismatch",
                f"{where}.check",
                f"text[{start}:{end}] 算出的 check 是 {actual_check}，"
                f"檔案寫的是 {position.check}",
            )
