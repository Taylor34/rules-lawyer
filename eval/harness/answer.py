"""作答 runner：用評測集的題目呼叫生成器，輸出逐題的回答、放進 prompt 的段落與用量。

三種參考文字的來源（`AnswerConfig.contexts`），共用同一份輸出格式，才能逐題比較：

- `closed-book`（v0，純 LLM baseline）：不檢索直接作答，`contexts` 為空。
- `top-k`（簡易生成，T29）：用題目查檢索器，前 k 名結果的原文依排名編成 `[1]`…`[k]`。
- `oracle`（正確段落對照組，T29）：不檢索，直接把該題每個必要段落的**主要位置**
  依評測集的順序放進 prompt。和 `top-k` 對照，才分得出答錯是檢索沒找到、還是生成沒用好。

- 生成器由呼叫端傳入（`rules_lawyer.generation.Generator`），runner 不認得任何模型。
- 段落的原文從呼叫端傳入的文字層取出（`TextLayerProvider`），組 prompt 的方式見
  `rules_lawyer.generation.passages`。輸出只記段落的位置（文件 ID 與範圍），不記原文。
- **temperature 與 seed 必須固定**：`describe()["params"]` 沒有回報這兩個值的生成器
  一律拒絕（`AnswerError`），避免留下一份說不出取樣設定的回答。
  例外是**宣告不支援自訂取樣**的生成器（`describe()["custom_sampling"]` 是 `False`，
  例如雲端的 `anthropic` adapter：模型不接受 temperature 等參數）：放行，輸出的 `sampling`
  記成 `{"custom_sampling": false}`，實際送出的設定在 `generator.params`。宣告了卻又在
  `params` 回報取樣參數的生成器自相矛盾，一樣拒絕。
- 預設只跑 dev、只跑 `ready` 的題目；test 必須明確指定（ADR-0001 第 6 節）。
- 輸出含模型的回答，一律放 `data/`（不進版控）；`experiments/` 只寫位置與設定雜湊。
- 輸出不含參考答案與判定要點：T20 的評分另外對照評測集。
- 單題生成失敗（`GenerationError`）不中斷：該題記下錯誤訊息，其餘照跑。
  檢索結果格式不對、取不到文字層、位置與文字層不符則是設定問題，停止作答（T46）：
  丟 `AnswerAborted`（`AnswerError` 的子類別），例外的 `report` 是已完成題目的輸出，
  最上層的 `aborted` 記下中止的題目、查詢版本與原因。中止的那一題不列入 `results`，
  `summary` 只統計已完成的題目（`summary.questions` 仍是選到的總題數）。
  正常跑完時 `aborted` 是 `None`；沒有這個欄位的舊輸出檔當成正常跑完。
- `oracle` 沒有必要段落可放的題目（無答案題、位置沒有範圍的 draft 題）不作答，
  列在 `summary.excluded`：把它們改成閉卷作答會換成另一種 prompt，就不是同一個對照組了。
"""

import datetime as dt
import statistics
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from rules_lawyer.generation import (
    Answer,
    Context,
    GenerationError,
    Generator,
    PassageError,
    SourcePassage,
    build_contexts,
)

from .evaluate import VARIANTS, Retriever, config_hash, dataset_info
from .schema import STATUSES, Dataset, Question
from .scoring import Cutoff, ResultError, Retrieved, parse_results, truncate
from .textlayer import TextLayerProvider, span_check

# 輸出格式的版本；格式不相容時才改
ANSWER_FORMAT = "rules-lawyer/answer-run@1"

# 參考文字的來源
CLOSED_BOOK = "closed-book"
TOP_K = "top-k"
ORACLE = "oracle"
CONTEXT_MODES = (CLOSED_BOOK, TOP_K, ORACLE)

# 系統名稱（輸出檔名的開頭）：沒指定時依參考文字的來源決定
SYSTEM_V0 = "v0-closed-book"
SYSTEM_TOP_K = "top-k"
SYSTEM_ORACLE = "oracle-passages"
DEFAULT_SYSTEMS = {CLOSED_BOOK: SYSTEM_V0, TOP_K: SYSTEM_TOP_K, ORACLE: SYSTEM_ORACLE}

DEFAULT_ANSWER_VARIANTS = ("clear",)
DEFAULT_STATUSES = ("ready",)

# 生成器一定要回報的取樣參數
REQUIRED_PARAMS = ("temperature", "seed")
# 宣告不支援自訂取樣的生成器，params 裡不該出現的參數
SAMPLING_PARAMS = ("temperature", "top_p", "top_k", "seed")


class AnswerError(ValueError):
    """無法作答：設定不對、生成器沒有固定的取樣參數，或作答途中遇到設定問題。"""


class AnswerAborted(AnswerError):
    """作答途中停止（T46）：`report` 是已完成題目的輸出，`aborted` 欄位記下中止的位置。

    `answer` 與 `agent` 的 runner 共用。呼叫端照樣可以當成 `AnswerError` 處理；
    要保留已花掉的用量時，把 `report` 寫出。
    """

    def __init__(self, message: str, report: dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


def aborted_json(
    question_id: str, variant: str | None, error: Exception
) -> dict[str, Any]:
    """輸出最上層的 `aborted` 欄位：中止的題目 ID、查詢版本與原因（錯誤訊息）。"""
    return {"id": question_id, "variant": variant, "reason": str(error)}


@dataclass(frozen=True)
class AnswerConfig:
    """一次作答的設定。`to_json()` 加上生成器的 `describe()` 決定設定雜湊。

    - `contexts`：參考文字的來源，`closed-book`、`top-k` 或 `oracle`。
    - `retriever`、`retriever_params`、`top_k`：只有 `top-k` 用，而且一定要給。
      `retriever` 是檢索器的名稱（CLI 用 `模組:函式`），實際的函式另外傳給 `run_answers`。
    - `text_layers`：文字層的名稱（CLI 用 `模組:函式`），`top-k` 與 `oracle` 一定要給。
    - `system`：輸出的系統名稱；沒給就依 `contexts` 決定（見 `DEFAULT_SYSTEMS`）。

    名稱與參數都列入設定雜湊；`closed-book` 的設定內容與加入 T29 之前相同，
    既有的 v0 輸出雜湊不變。
    """

    system: str | None = None
    split: str = "dev"
    variants: tuple[str, ...] = DEFAULT_ANSWER_VARIANTS
    statuses: tuple[str, ...] = DEFAULT_STATUSES
    contexts: str = CLOSED_BOOK
    retriever: str | None = None
    retriever_params: Mapping[str, Any] = field(default_factory=dict)
    top_k: int | None = None
    text_layers: str | None = None

    def __post_init__(self) -> None:
        unknown = [v for v in self.variants if v not in VARIANTS]
        if unknown:
            raise AnswerError(f"不支援的查詢版本：{unknown}")
        if not self.variants:
            raise AnswerError("至少要有一個查詢版本")
        if len(set(self.variants)) != len(self.variants):
            raise AnswerError(f"查詢版本重複：{list(self.variants)}")
        bad = [s for s in self.statuses if s not in STATUSES]
        if bad or not self.statuses:
            raise AnswerError(
                f"statuses 要是狀態的集合（{'、'.join(STATUSES)}）：{list(self.statuses)}"
            )
        self._check_contexts()
        if self.system is None:
            object.__setattr__(self, "system", DEFAULT_SYSTEMS[self.contexts])

    def _check_contexts(self) -> None:
        mode = self.contexts
        if mode not in CONTEXT_MODES:
            raise AnswerError(
                f"不支援的參考文字來源：{mode!r}（可用：{'、'.join(CONTEXT_MODES)}）"
            )
        uses_retriever = mode == TOP_K
        if uses_retriever:
            if not self.retriever:
                raise AnswerError("top-k 要指定檢索器（retriever）")
            k = self.top_k
            if isinstance(k, bool) or not isinstance(k, int) or k < 1:
                raise AnswerError(f"top-k 的 k 要是正整數：{k!r}")
        else:
            extra = [
                name
                for name, value in (
                    ("retriever", self.retriever),
                    ("retriever_params", self.retriever_params or None),
                    ("top_k", self.top_k),
                )
                if value is not None
            ]
            if extra:
                raise AnswerError(f"{mode} 不檢索，不能指定 {'、'.join(extra)}")
        if mode == CLOSED_BOOK:
            if self.text_layers is not None:
                raise AnswerError("closed-book 不放參考文字，不能指定 text_layers")
        elif not self.text_layers:
            raise AnswerError(f"{mode} 要指定文字層（text_layers），才取得到段落原文")

    def to_json(self, generator: Mapping[str, Any]) -> dict[str, Any]:
        settings: dict[str, Any] = {
            "format": ANSWER_FORMAT,
            "system": self.system,
            "generator": dict(generator),
            "split": self.split,
            "variants": list(self.variants),
            # 排序：狀態的集合與指定順序無關，不該影響設定雜湊
            "statuses": sorted(self.statuses),
        }
        if self.contexts == TOP_K:
            settings["contexts"] = {
                "mode": TOP_K,
                "retriever": self.retriever,
                "retriever_params": dict(self.retriever_params),
                "k": self.top_k,
                "text_layers": self.text_layers,
            }
        elif self.contexts == ORACLE:
            settings["contexts"] = {"mode": ORACLE, "text_layers": self.text_layers}
        return settings


def check_generator(description: Mapping[str, Any]) -> dict[str, Any]:
    """確認生成器回報了 model 與固定的 temperature、seed，回傳輸出的 `sampling` 欄位。

    一般的生成器回傳 `{"temperature": …, "seed": …}`；宣告不支援自訂取樣
    （`custom_sampling` 是 `False`）的生成器回傳 `{"custom_sampling": False}`。
    """
    model = description.get("model")
    if not isinstance(model, str) or not model:
        raise AnswerError("生成器的 describe() 沒有回報 model")
    params = description.get("params")
    if not isinstance(params, Mapping):
        raise AnswerError("生成器的 describe() 沒有回報 params")
    if description.get("custom_sampling") is False:
        reported = [key for key in SAMPLING_PARAMS if key in params]
        if reported:
            raise AnswerError(
                "生成器宣告不支援自訂取樣，params 卻有 "
                f"{'、'.join(reported)}：describe() 要回報實際送出的設定"
            )
        return {"custom_sampling": False}
    missing = [key for key in REQUIRED_PARAMS if params.get(key) is None]
    if missing:
        raise AnswerError(
            f"生成器沒有固定的取樣參數：{'、'.join(missing)}"
            "（describe()['params'] 要有 temperature 與 seed）"
        )
    return {key: params[key] for key in REQUIRED_PARAMS}


def _answer_json(answer: Answer) -> dict[str, Any]:
    usage = answer.usage
    return {
        "answer": answer.text,
        "finish_reason": answer.finish_reason,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "latency_s": usage.latency_s,
        "usage_detail": dict(usage.detail),
        "citations": [citation.marker for citation in answer.citations],
        "error": None,
    }


def _failed_json(error: GenerationError) -> dict[str, Any]:
    return {
        "answer": None,
        "finish_reason": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "latency_s": None,
        "usage_detail": {},
        "citations": [],
        "error": str(error),
    }


@dataclass(frozen=True)
class _Slot:
    """放進 prompt 的一段：原文位置，加上它從哪裡來（檢索的排名或第幾個必要段落）。"""

    passage: SourcePassage
    rank: int | None = None
    tokens: int | None = None
    evidence: int | None = None

    def to_json(self, marker: int) -> dict[str, Any]:
        return {
            "marker": marker,
            "doc": self.passage.doc,
            "spans": [list(span) for span in self.passage.spans],
            "rank": self.rank,
            "tokens": self.tokens,
            "evidence": self.evidence,
        }


def _text_lookup(text_layers: TextLayerProvider) -> Callable[[str], str | None]:
    def text_of(doc: str) -> str | None:
        layer = text_layers(doc)
        return None if layer is None else layer.text

    return text_of


def _retrieved_slots(results: tuple[Retrieved, ...]) -> list[_Slot]:
    return [
        _Slot(
            passage=SourcePassage(doc=r.doc, spans=r.spans),
            rank=r.rank,
            tokens=r.tokens,
        )
        for r in results
    ]


def _oracle_slots(
    question: Question, text_layers: TextLayerProvider
) -> list[_Slot] | str:
    """必要段落的主要位置；放不進 prompt 時回傳不作答的原因。

    位置有 `check` 時與文字層核對：對不上代表文字層不是標註時的版本，整次停下來。
    """
    if not question.evidence:
        return "unanswerable"
    primaries = [passage.primary for passage in question.evidence]
    if any(not position.has_range for position in primaries):
        return "no-range"
    slots = []
    for index, position in enumerate(primaries, start=1):
        assert position.start is not None and position.end is not None
        layer = text_layers(position.doc)
        where = f"questions[{question.id}].evidence[#{index}]"
        if layer is None:
            raise AnswerError(f"{where}：取不到文件 {position.doc} 的文字層")
        if position.end > len(layer.text):
            raise AnswerError(f"{where}：範圍超出文字層長度 {len(layer.text)}")
        if (
            position.check is not None
            and span_check(layer.text, position.start, position.end) != position.check
        ):
            raise AnswerError(
                f"{where}：check 與文字層不符，文字層可能不是標註時的版本"
            )
        slots.append(
            _Slot(
                passage=SourcePassage(
                    doc=position.doc, spans=((position.start, position.end),)
                ),
                evidence=index,
            )
        )
    return slots


def run_answers(
    dataset: Dataset,
    generator: Generator,
    config: AnswerConfig | None = None,
    *,
    retrieve: Retriever | None = None,
    text_layers: TextLayerProvider | None = None,
    now: Callable[[], dt.datetime] | None = None,
    timer: Callable[[], float] = time.perf_counter,
) -> dict[str, Any]:
    """逐題作答，回傳可序列化成 JSON 的結果。

    - `retrieve`：`top-k` 用的檢索器（輸入查詢字串，回傳依排名排好的結果）。
    - `text_layers`：`top-k` 與 `oracle` 取段落原文用的文字層。
    - `now` 只用來產生 `created_at`，測試可以傳入固定的時間。
    - `timer` 用來量 `top-k` 每題的檢索耗時（秒），測試可以傳入固定的值。

    作答途中遇到設定問題（檢索結果格式不對、取不到文字層、範圍或 check 與文字層不符）時
    停止作答，丟 `AnswerAborted`：`report` 是已完成題目（以題目與查詢版本為單位）的輸出，
    `aborted` 記下中止的位置。作答開始前的設定錯誤仍然是一般的 `AnswerError`。
    """
    config = config or AnswerConfig()
    if config.contexts == TOP_K and retrieve is None:
        raise AnswerError("top-k 要傳入檢索器（retrieve）")
    if config.contexts != CLOSED_BOOK and text_layers is None:
        raise AnswerError(f"{config.contexts} 要傳入文字層（text_layers）")
    description = generator.describe()
    sampling = check_generator(description)
    settings = config.to_json(description)
    questions = dataset.select(split=config.split, statuses=config.statuses)
    text_of = _text_lookup(text_layers) if text_layers is not None else None

    results: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    excluded: list[dict[str, str]] = []
    aborted: dict[str, Any] | None = None
    for question in questions:
        try:
            _answer_question(
                question,
                generator,
                config,
                retrieve=retrieve,
                text_layers=text_layers,
                text_of=text_of,
                timer=timer,
                results=results,
                skipped=skipped,
                excluded=excluded,
            )
        except _Stopped as stopped:
            aborted = aborted_json(question.id, stopped.variant, stopped.error)
            break

    clock = now or (lambda: dt.datetime.now(dt.UTC))
    report = {
        "format": ANSWER_FORMAT,
        "created_at": clock().isoformat(timespec="seconds"),
        "system": config.system,
        "dataset": dataset_info(dataset, config.split),
        "model": description["model"],
        "sampling": sampling,
        "generator": dict(description),
        "config": settings,
        "config_hash": config_hash(settings),
        "aborted": aborted,
        "summary": _summarize(len(questions), results, skipped, excluded),
        "results": results,
    }
    if aborted is not None:
        raise AnswerAborted(aborted["reason"], report)
    return report


class _Stopped(Exception):
    """一題作答途中遇到 `AnswerError`：帶著查詢版本與原本的錯誤，交給 `run_answers` 收尾。"""

    def __init__(self, variant: str | None, error: AnswerError) -> None:
        super().__init__(str(error))
        self.variant = variant
        self.error = error


def _answer_question(
    question: Question,
    generator: Generator,
    config: AnswerConfig,
    *,
    retrieve: Retriever | None,
    text_layers: TextLayerProvider | None,
    text_of: Callable[[str], str | None] | None,
    timer: Callable[[], float],
    results: list[dict[str, Any]],
    skipped: list[dict[str, str]],
    excluded: list[dict[str, str]],
) -> None:
    """一題的所有查詢版本；作答途中的 `AnswerError` 轉成 `_Stopped`。"""
    variants = [
        (variant, getattr(question, VARIANTS[variant])) for variant in config.variants
    ]
    oracle: list[_Slot] = []
    if config.contexts == ORACLE:
        assert text_layers is not None
        try:
            found = _oracle_slots(question, text_layers)
        except AnswerError as error:
            # 段落對所有查詢版本共用；記成下一個要作答的版本
            first = next((variant for variant, text in variants if text), None)
            raise _Stopped(first, error) from error
        if isinstance(found, str):
            excluded.append({"id": question.id, "reason": found})
            return
        oracle = found
    for variant, text in variants:
        if not text:
            # 例如沒有英文版的題目：不計入，但列出來，題數才對得起來
            skipped.append({"id": question.id, "variant": variant})
            continue
        slots = oracle
        retrieval_latency = None
        try:
            if config.contexts == TOP_K:
                assert retrieve is not None and config.top_k is not None
                started = timer()
                slots = _retrieve_slots(retrieve, text, config.top_k, question.id)
                retrieval_latency = timer() - started
            contexts = _contexts(slots, text_of, question.id)
        except AnswerError as error:
            raise _Stopped(variant, error) from error
        try:
            outcome = _answer_json(generator.generate(text, contexts))
        except GenerationError as error:
            outcome = _failed_json(error)
        results.append(
            {
                "id": question.id,
                "type": question.type,
                "status": question.status,
                "variant": variant,
                "question": text,
                "contexts": [
                    slot.to_json(marker) for marker, slot in enumerate(slots, start=1)
                ],
                **outcome,
                "retrieval_latency_s": retrieval_latency,
            }
        )


def _retrieve_slots(
    retrieve: Retriever, query: str, k: int, question_id: str
) -> list[_Slot]:
    try:
        ranked = parse_results(retrieve(query))
    except ResultError as error:
        raise AnswerError(
            f"questions[{question_id}] 的檢索結果格式不對：{error}"
        ) from error
    return _retrieved_slots(truncate(ranked, Cutoff(k=k)))


def _contexts(
    slots: list[_Slot],
    text_of: Callable[[str], str | None] | None,
    question_id: str,
) -> tuple[Context, ...]:
    if not slots:
        return ()
    assert text_of is not None
    try:
        return build_contexts([slot.passage for slot in slots], text_of)
    except PassageError as error:
        raise AnswerError(f"questions[{question_id}]：{error}") from error


def _summarize(
    questions: int,
    results: list[dict[str, Any]],
    skipped: list[dict[str, str]],
    excluded: list[dict[str, str]],
) -> dict[str, Any]:
    ok = [r for r in results if r["error"] is None]
    latencies = [r["latency_s"] for r in ok]
    retrieval = [
        r["retrieval_latency_s"] for r in ok if r["retrieval_latency_s"] is not None
    ]

    def total(key: str) -> int | None:
        # 有任何一題拿不到數字就不加總，免得把缺的當成 0
        values = [r[key] for r in ok]
        if not values or any(v is None for v in values):
            return None
        return sum(values)

    return {
        "questions": questions,
        "answers": len(ok),
        "errors": len(results) - len(ok),
        "skipped": skipped,
        "excluded": excluded,
        "truncated": sum(1 for r in ok if r["finish_reason"] == "length"),
        "prompt_tokens": total("prompt_tokens"),
        "completion_tokens": total("completion_tokens"),
        "latency_s": {
            "total": sum(latencies) if latencies else None,
            "mean": statistics.fmean(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
        },
        # 只有簡易生成（top-k）會檢索；閉卷與對照組是 None。和 latency_s 分開記，
        # 端到端延遲是兩者相加（T41）
        "retrieval_latency_s": (
            {
                "total": sum(retrieval),
                "mean": statistics.fmean(retrieval),
                "median": statistics.median(retrieval),
                "max": max(retrieval),
            }
            if retrieval
            else None
        ),
    }


def default_out_name(report: Mapping[str, Any]) -> str:
    """預設的輸出檔名：系統、評測集版本、split、設定雜湊前 12 碼。"""
    dataset = report["dataset"]
    return (
        f"{report['system']}_{dataset['name']}-{dataset['version']}"
        f"_{dataset['split']}_{report['config_hash'][:12]}.json"
    )
