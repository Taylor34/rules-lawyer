"""評測集的格式定義：列舉值、配額、資料類別，以及把 TOML 解析結果轉成物件。

格式依 docs/adr/0001-eval-dataset-format.md「評測集格式」第 3–10 節（schema 1）。

這一層只檢查結構：必填欄位、型別、列舉值、格式、未知欄位。
跨題目的規則（類型的必要條件、split 樣式、配額）與位置檢查在 validator.py。
"""

import datetime as dt
import math
import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from .issues import Issue

# 本模組支援的格式版本（檔頭的 `schema`）
SCHEMA_VERSION = 1

type Status = Literal["draft", "ready", "retired"]
type Split = Literal["dev", "test"]

STATUSES = ("draft", "ready", "retired")
TYPES = (
    "terminology",
    "version",
    "interaction",
    "table",
    "multi_span",
    "unanswerable",
)
SPLITS = ("dev", "test")
LANGS = ("zh-TW",)
ORIGINS = ("play", "rules-diff", "errata", "datasheet", "community")
DRAFTERS = ("human", "llm")

# 每個類型內，依 id 順序套用的固定樣式（ADR-0001 第 6 節）
SPLIT_PATTERN = ("dev", "dev", "test")


@dataclass(frozen=True, slots=True)
class Quota:
    """一個類型的配額（總數與 dev、test 各幾題）。"""

    total: int
    dev: int
    test: int


# ADR-0001 第 5 節：48 題的配額（2026-11-23 從 60 題縮減，數字是暫定的）。
# 配額變動時（例如調整分配、補到 60 題）要先修訂 ADR，再改這張表。
QUOTAS: Mapping[str, Quota] = {
    "terminology": Quota(total=6, dev=4, test=2),
    "version": Quota(total=9, dev=6, test=3),
    "interaction": Quota(total=9, dev=6, test=3),
    "table": Quota(total=9, dev=6, test=3),
    "multi_span": Quota(total=9, dev=6, test=3),
    "unanswerable": Quota(total=6, dev=4, test=2),
}

# 各類型至少要有幾個必要段落；unanswerable 不得有必要段落
MIN_EVIDENCE: Mapping[str, int] = {
    "terminology": 1,
    "version": 1,
    "interaction": 2,
    "table": 1,
    "multi_span": 2,
    "unanswerable": 0,
}

MAX_KEY_POINTS = 5
# `text_gap` 的題目全評測集不超過 2 題
MAX_TEXT_GAP = 2
# 位置超過這個長度時提出警告
LONG_POSITION_CHARS = 1000

_VERSION = re.compile(r"\d+\.\d+\.\d+")
# 完整文件 ID：<邏輯 ID>@<版本>。邏輯 ID 是 3 或 4 段，用 ":" 分隔；版本只用 [0-9A-Za-z._-]
_DOC_ID = re.compile(r"[^\s:@]+(?::[^\s:@]+){2,3}@[0-9A-Za-z._-]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHECK = re.compile(r"[0-9a-f]{12}")
_QUESTION_ID = re.compile(r"\S+-\d{3}")


# --- 資料類別 ---


@dataclass(frozen=True, slots=True)
class DatasetMeta:
    """檔頭 `[dataset]`。"""

    name: str
    version: str
    schema: int
    current_edition: str
    as_of: dt.date


@dataclass(frozen=True, slots=True)
class Document:
    """`[[documents]]`：題目引用到的一份文件。"""

    id: str
    text_sha256: str
    chars: int


@dataclass(frozen=True, slots=True)
class Position:
    """文字層上的一段連續文字 `[start, end)`。draft 的題目可以只有 `page` 與 `label`。"""

    doc: str
    start: int | None = None
    end: int | None = None
    page: int | None = None
    check: str | None = None
    label: str | None = None

    @property
    def has_range(self) -> bool:
        return self.start is not None and self.end is not None


@dataclass(frozen=True, slots=True)
class Passage:
    """一個必要段落（或舊版段落）：主要位置加上替代位置。

    檢索到 `primary` 或任何一個 `alts`，這個段落就算找到。
    """

    primary: Position
    alts: tuple[Position, ...] = ()

    @property
    def positions(self) -> tuple[Position, ...]:
        return (self.primary, *self.alts)


@dataclass(frozen=True, slots=True)
class Source:
    """`[questions.source]`：題目來源。"""

    origin: str
    drafted_by: str
    reviewed: bool
    model: str | None = None
    ref: str | None = None


@dataclass(frozen=True, slots=True)
class OldAnswer:
    """`[questions.old]`：舊版答案與它的位置。"""

    answer: str
    evidence: tuple[Passage, ...] = ()


@dataclass(frozen=True, slots=True)
class Question:
    """`[[questions]]`：一題。"""

    id: str
    created: dt.date
    status: Status
    type: str
    split: Split
    lang: str
    question_clear: str
    question_vague: str
    answer: str
    key_points: tuple[str, ...]
    source: Source
    question_en: str | None = None
    must_not: tuple[str, ...] = ()
    text_gap: bool = False
    annotation_minutes: float | None = None
    notes: str | None = None
    retired_reason: str | None = None
    evidence: tuple[Passage, ...] = ()
    old: OldAnswer | None = None
    near_miss: tuple[Position, ...] = ()

    @property
    def seq(self) -> int:
        """id 結尾的三位數序號。"""
        return int(self.id[-3:])

    def iter_positions(self) -> Iterator[tuple[str, Position]]:
        """逐一給出這一題的所有位置，以及它相對於題目的欄位路徑。"""
        yield from _iter_passages("evidence", self.evidence)
        if self.old is not None:
            yield from _iter_passages("old.evidence", self.old.evidence)
        for index, position in enumerate(self.near_miss, start=1):
            yield f"near_miss[#{index}]", position


def _iter_passages(
    prefix: str, passages: tuple[Passage, ...]
) -> Iterator[tuple[str, Position]]:
    for index, passage in enumerate(passages, start=1):
        yield f"{prefix}[#{index}]", passage.primary
        for alt_index, alt in enumerate(passage.alts, start=1):
            yield f"{prefix}[#{index}].alt[#{alt_index}]", alt


@dataclass(frozen=True, slots=True)
class Dataset:
    """一份評測集。

    實驗一律用 `select()` 取題目：預設只給 dev、只給 `ready`。
    `all_questions` 含 test 與退役的題目，只給 validator 與標註工具用。
    """

    meta: DatasetMeta
    documents: tuple[Document, ...]
    all_questions: tuple[Question, ...]
    # 評測集檔案的 sha256；從檔案載入時才有。實驗輸出要連同 `meta.version` 一起記錄
    file_sha256: str | None = None

    def select(
        self,
        *,
        split: Split = "dev",
        statuses: Collection[Status] = ("ready",),
    ) -> tuple[Question, ...]:
        """依檔案順序回傳指定 split、指定狀態的題目。

        預設只回傳 dev；要讀 test 必須明確寫 `split="test"`，一次只能讀一個 split。
        預設只回傳 `ready` 的題目（只有它們的位置完整、可以計分）。
        """
        if split not in SPLITS:
            raise ValueError(f"split 只能是 dev 或 test：{split!r}")
        if isinstance(statuses, str) or not set(statuses) <= set(STATUSES):
            raise ValueError(
                f"statuses 要是狀態的集合（{'、'.join(STATUSES)}）：{statuses!r}"
            )
        return tuple(
            question
            for question in self.all_questions
            if question.split == split and question.status in statuses
        )


# --- 解析 ---

_MISSING: Any = object()

_TYPE_NAMES = {
    bool: "布林",
    int: "整數",
    float: "浮點數",
    str: "字串",
    list: "陣列",
    dict: "表",
    dt.datetime: "日期時間",
    dt.date: "日期",
    dt.time: "時間",
}

# 題目層級的純量欄位。它們出現在子表裡，通常是因為寫在子表的標頭之後
_QUESTION_SCALARS = frozenset(
    {
        "id",
        "created",
        "status",
        "type",
        "split",
        "lang",
        "question_clear",
        "question_vague",
        "question_en",
        "answer",
        "key_points",
        "must_not",
        "text_gap",
        "annotation_minutes",
        "notes",
        "retired_reason",
    }
)


class _Table:
    """一個 TOML 表的讀取器。

    記錄讀過哪些鍵，`finish()` 時把沒讀過的鍵報成未知欄位。
    值不合規定時加一筆錯誤並回傳 None。
    """

    def __init__(self, raw: Mapping[str, Any], where: str, issues: list[Issue]) -> None:
        self._raw = raw
        self._where = where
        self._issues = issues
        self._seen: set[str] = set()

    def path(self, key: str) -> str:
        return f"{self._where}.{key}" if self._where else key

    def has(self, key: str) -> bool:
        return key in self._raw

    def error(self, code: str, key: str, message: str) -> None:
        self._issues.append(Issue("error", code, self.path(key), message))

    def _take(self, key: str, required: bool) -> Any:
        self._seen.add(key)
        if key not in self._raw:
            if required:
                self.error("missing-field", key, "缺少必填欄位")
            return _MISSING
        return self._raw[key]

    def _wrong_type(self, key: str, expected: str, value: Any) -> None:
        actual = _TYPE_NAMES.get(type(value), type(value).__name__)
        self.error("wrong-type", key, f"型別應為{expected}，實際是{actual}")

    def string(
        self,
        key: str,
        *,
        required: bool = True,
        choices: tuple[str, ...] | None = None,
        pattern: re.Pattern[str] | None = None,
        expect: str = "",
    ) -> str | None:
        value = self._take(key, required)
        if value is _MISSING:
            return None
        if not isinstance(value, str):
            self._wrong_type(key, "字串", value)
            return None
        if not value.strip():
            self.error("bad-value", key, "不得為空字串")
            return None
        if choices is not None and value not in choices:
            allowed = "、".join(choices)
            self.error("bad-value", key, f"{value!r} 不是允許的值（{allowed}）")
            return None
        if pattern is not None and not pattern.fullmatch(value):
            self.error("bad-value", key, f"{value!r} 格式不符，應為{expect}")
            return None
        return value

    def integer(
        self, key: str, *, required: bool = True, minimum: int = 0
    ) -> int | None:
        value = self._take(key, required)
        if value is _MISSING:
            return None
        # bool 是 int 的子類別，要另外排除
        if type(value) is not int:
            self._wrong_type(key, "整數", value)
            return None
        if value < minimum:
            self.error("bad-value", key, f"不得小於 {minimum}，實際是 {value}")
            return None
        return value

    def number(self, key: str, *, required: bool = True) -> float | None:
        value = self._take(key, required)
        if value is _MISSING:
            return None
        if type(value) not in (int, float):
            self._wrong_type(key, "數字", value)
            return None
        if not math.isfinite(value) or value < 0:
            self.error("bad-value", key, f"要是不小於 0 的有限數字，實際是 {value}")
            return None
        return value

    def boolean(self, key: str, *, required: bool = True) -> bool | None:
        value = self._take(key, required)
        if value is _MISSING:
            return None
        if type(value) is not bool:
            self._wrong_type(key, "布林", value)
            return None
        return value

    def date(self, key: str) -> dt.date | None:
        value = self._take(key, True)
        if value is _MISSING:
            return None
        # datetime 是 date 的子類別，要另外排除
        if type(value) is not dt.date:
            self._wrong_type(key, "日期（例如 2026-11-12，不加引號）", value)
            return None
        return value

    def strings(
        self,
        key: str,
        *,
        required: bool = True,
        min_items: int = 0,
        max_items: int | None = None,
    ) -> tuple[str, ...] | None:
        value = self._take(key, required)
        if value is _MISSING:
            return None
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            self._wrong_type(key, "字串陣列", value)
            return None
        if any(not item.strip() for item in value):
            self.error("bad-value", key, "陣列內不得有空字串")
            return None
        too_many = max_items is not None and len(value) > max_items
        if len(value) < min_items or too_many:
            limit = f"{min_items}–{max_items}" if max_items else f"至少 {min_items}"
            self.error("bad-value", key, f"要有 {limit} 項，實際是 {len(value)} 項")
            return None
        return tuple(value)

    def table(self, key: str, *, required: bool = True) -> Mapping[str, Any] | None:
        value = self._take(key, required)
        if value is _MISSING:
            return None
        if not isinstance(value, dict):
            self._wrong_type(key, "表", value)
            return None
        return value

    def tables(
        self, key: str, *, by_id: bool = False
    ) -> list[tuple[str, Mapping[str, Any]]]:
        """讀出表的陣列，回傳每一項的（欄位路徑、內容）；沒有這個鍵時回傳空清單。

        路徑預設用順序（`key[#n]`）。`by_id` 時改用該項的 `id`（`key[<id>]`），
        方便對照檔案；`id` 不能用的項目仍用順序。
        """
        value = self._take(key, False)
        if value is _MISSING:
            return []
        if not isinstance(value, list):
            self._wrong_type(key, "表的陣列", value)
            return []
        items = []
        for index, item in enumerate(value, start=1):
            if not isinstance(item, dict):
                self._wrong_type(f"{key}[#{index}]", "表", item)
                continue
            item_id = item.get("id") if by_id else None
            if isinstance(item_id, str) and item_id.strip():
                items.append((f"{self.path(key)}[{item_id}]", item))
            else:
                items.append((f"{self.path(key)}[#{index}]", item))
        return items

    def finish(self, *, in_question_subtable: bool = False) -> None:
        for key in self._raw:
            if key in self._seen:
                continue
            message = "未知的欄位"
            if in_question_subtable and key in _QUESTION_SCALARS:
                message += (
                    f"。{key} 是題目層級的欄位：純量欄位要寫在所有子表之前，"
                    "寫在子表的標頭之後會被 TOML 併入子表"
                )
            self.error("unknown-field", key, message)


def parse_dataset(
    raw: Mapping[str, Any], *, file_sha256: str | None = None
) -> tuple[Dataset | None, list[Issue]]:
    """把 TOML 解析出的內容轉成 `Dataset`，並回傳結構上的問題。

    有任何結構錯誤時，`Dataset` 是 None。
    """
    issues: list[Issue] = []
    top = _Table(raw, "", issues)

    meta_raw = top.table("dataset")
    meta = _parse_meta(meta_raw, issues) if meta_raw is not None else None

    documents = [
        _parse_document(item, path, issues)
        for path, item in top.tables("documents", by_id=True)
    ]
    questions = [
        _parse_question(item, path, issues)
        for path, item in top.tables("questions", by_id=True)
    ]
    top.finish()

    _report_duplicates("documents", raw.get("documents"), issues)
    _report_duplicates("questions", raw.get("questions"), issues)

    if issues:
        return None, issues
    dataset = Dataset(
        meta=meta,
        documents=tuple(documents),
        all_questions=tuple(questions),
        file_sha256=file_sha256,
    )
    return dataset, issues


def _report_duplicates(key: str, items: Any, issues: list[Issue]) -> None:
    if not isinstance(items, list):
        return
    seen: set[str] = set()
    for item in items:
        item_id = item.get("id") if isinstance(item, dict) else None
        if not isinstance(item_id, str):
            continue
        if item_id in seen:
            issues.append(
                Issue("error", "duplicate-id", f"{key}[{item_id}]", "id 重複出現")
            )
        seen.add(item_id)


def _parse_meta(raw: Mapping[str, Any], issues: list[Issue]) -> DatasetMeta | None:
    before = len(issues)
    table = _Table(raw, "dataset", issues)
    name = table.string("name")
    version = table.string(
        "version", pattern=_VERSION, expect="「主.次.修」，例如 0.1.0"
    )
    schema = table.integer("schema")
    if schema is not None and schema != SCHEMA_VERSION:
        table.error(
            "unsupported-schema",
            "schema",
            f"只支援 schema {SCHEMA_VERSION}，檔案寫的是 {schema}",
        )
    current_edition = table.string("current_edition")
    as_of = table.date("as_of")
    table.finish()
    if len(issues) > before:
        return None
    return DatasetMeta(
        name=name,
        version=version,
        schema=schema,
        current_edition=current_edition,
        as_of=as_of,
    )


def _parse_document(
    raw: Mapping[str, Any], where: str, issues: list[Issue]
) -> Document | None:
    before = len(issues)
    table = _Table(raw, where, issues)
    doc_id = table.string(
        "id", pattern=_DOC_ID, expect="完整文件 ID「<邏輯 ID>@<版本>」"
    )
    text_sha256 = table.string(
        "text_sha256", pattern=_SHA256, expect=" 64 個小寫十六進位字元"
    )
    chars = table.integer("chars", minimum=1)
    table.finish()
    if len(issues) > before:
        return None
    return Document(id=doc_id, text_sha256=text_sha256, chars=chars)


def _parse_question(
    raw: Mapping[str, Any], where: str, issues: list[Issue]
) -> Question | None:
    before = len(issues)
    table = _Table(raw, where, issues)
    question_id = table.string(
        "id", pattern=_QUESTION_ID, expect="「<語料名稱>-<三位數序號>」，例如 w40k-001"
    )
    created = table.date("created")
    status = table.string("status", choices=STATUSES)
    question_type = table.string("type", choices=TYPES)
    split = table.string("split", choices=SPLITS)
    lang = table.string("lang", choices=LANGS)
    question_clear = table.string("question_clear")
    question_vague = table.string("question_vague")
    question_en = table.string("question_en", required=False)
    answer = table.string("answer")
    key_points = table.strings("key_points", min_items=1, max_items=MAX_KEY_POINTS)
    must_not = table.strings("must_not", required=False)
    text_gap = table.boolean("text_gap", required=False)
    annotation_minutes = table.number("annotation_minutes", required=False)
    notes = table.string("notes", required=False)
    retired_reason = table.string("retired_reason", required=False)

    source_raw = table.table("source")
    source = (
        _parse_source(source_raw, table.path("source"), issues)
        if source_raw is not None
        else None
    )
    evidence = [
        _parse_passage(item, path, issues) for path, item in table.tables("evidence")
    ]
    old_raw = table.table("old", required=False)
    old = (
        _parse_old(old_raw, table.path("old"), issues) if old_raw is not None else None
    )
    near_miss = [
        _parse_position(item, path, issues) for path, item in table.tables("near_miss")
    ]
    table.finish()

    if len(issues) > before:
        return None
    return Question(
        id=question_id,
        created=created,
        status=status,
        type=question_type,
        split=split,
        lang=lang,
        question_clear=question_clear,
        question_vague=question_vague,
        answer=answer,
        key_points=key_points,
        source=source,
        question_en=question_en,
        must_not=must_not or (),
        text_gap=bool(text_gap),
        annotation_minutes=annotation_minutes,
        notes=notes,
        retired_reason=retired_reason,
        evidence=tuple(evidence),
        old=old,
        near_miss=tuple(near_miss),
    )


def _parse_source(
    raw: Mapping[str, Any], where: str, issues: list[Issue]
) -> Source | None:
    before = len(issues)
    table = _Table(raw, where, issues)
    origin = table.string("origin", choices=ORIGINS)
    drafted_by = table.string("drafted_by", choices=DRAFTERS)
    # LLM 起草的題目要記錄模型 ID
    model = table.string("model", required=drafted_by == "llm")
    reviewed = table.boolean("reviewed")
    ref = table.string("ref", required=False)
    table.finish(in_question_subtable=True)
    if len(issues) > before:
        return None
    return Source(
        origin=origin, drafted_by=drafted_by, reviewed=reviewed, model=model, ref=ref
    )


def _parse_old(
    raw: Mapping[str, Any], where: str, issues: list[Issue]
) -> OldAnswer | None:
    before = len(issues)
    table = _Table(raw, where, issues)
    answer = table.string("answer")
    evidence = [
        _parse_passage(item, path, issues) for path, item in table.tables("evidence")
    ]
    table.finish(in_question_subtable=True)
    if len(issues) > before:
        return None
    return OldAnswer(answer=answer, evidence=tuple(evidence))


def _parse_passage(
    raw: Mapping[str, Any], where: str, issues: list[Issue]
) -> Passage | None:
    """必要段落或舊版段落：位置欄位加上可省略的 `alt`。"""
    before = len(issues)
    table = _Table(raw, where, issues)
    primary = _read_position(table)
    alts = [_parse_position(item, path, issues) for path, item in table.tables("alt")]
    table.finish(in_question_subtable=True)
    if len(issues) > before:
        return None
    return Passage(primary=primary, alts=tuple(alts))


def _parse_position(
    raw: Mapping[str, Any], where: str, issues: list[Issue]
) -> Position | None:
    """單一位置（替代位置、誤導位置）：不能再有 `alt`。"""
    before = len(issues)
    table = _Table(raw, where, issues)
    position = _read_position(table)
    table.finish(in_question_subtable=True)
    if len(issues) > before:
        return None
    return position


def _read_position(table: _Table) -> Position | None:
    doc = table.string("doc", pattern=_DOC_ID, expect="完整文件 ID「<邏輯 ID>@<版本>」")
    start = table.integer("start", required=False)
    end = table.integer("end", required=False, minimum=1)
    page = table.integer("page", required=False, minimum=1)
    check = table.string(
        "check", required=False, pattern=_CHECK, expect=" 12 個小寫十六進位字元"
    )
    label = table.string("label", required=False)

    if table.has("start") != table.has("end"):
        missing = "end" if table.has("start") else "start"
        table.error("missing-field", missing, "start 與 end 要同時出現")
    elif start is not None and end is not None and start >= end:
        table.error("bad-value", "end", f"end（{end}）要大於 start（{start}）")
    if table.has("check") and not (table.has("start") and table.has("end")):
        table.error("bad-value", "check", "有 check 就要有 start 與 end")

    if doc is None:
        return None
    return Position(doc=doc, start=start, end=end, page=page, check=check, label=label)
