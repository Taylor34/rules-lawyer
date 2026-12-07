"""agent 組的作答 runner（T40）：模型用 tool use 自行決定要不要檢索、檢索幾次。

T40 的三組對照共用同一批題目與同一個檢索設定：

- 不檢索：`answer`（閉卷），不必新寫程式。
- 固定一次檢索：`answer --retriever … --top-k K`，由程式先檢索一次再把段落放進 prompt。
- agent 自行檢索：本模組。迴圈在 `rules_lawyer.generation.agent`，這裡負責題目的選取、
  把檢索器與文字層包成 agent 的檢索工具、逐題記錄與彙總。

- 檢索工具每次呼叫都用模型給的查詢字串查 `retrieve`，回傳前 `top_k` 名（與「固定一次檢索」
  的 `--top-k` 相同），原文由文字層取出。檢索結果格式不對、取不到文字層是設定問題，停止作答，
  和 `answer` 一樣丟 `AnswerAborted`（T46）：`report` 是已完成題目的輸出，`aborted` 記下中止的
  題目、查詢版本與原因。中止的那一題在中止前已經送出的回合（已花的 token）不記錄：
  錯誤發生在 agent 迴圈的中途，迴圈沒有把已完成的回合交回來。
- 輸出格式 `rules-lawyer/agent-run@1`。逐題的欄位是 `answer` 的欄位（`answer-run@1`）再加上
  agent 特有的欄位，兩種輸出才能逐題比較：
  - `latency_s` 只含模型請求（各回合加總），檢索耗時另記在 `retrieval_latency_s`。
  - `prompt_tokens`、`completion_tokens` 是各回合加總；各回合的明細在 `turns`。
  - `contexts` 是整題取得的全部段落（不重複），依 prompt 裡的編號排序。
  - `retrieval_trace` 是每次工具呼叫：查詢字串、有沒有執行、回傳的段落（doc、spans、排名、編號）、
    檢索耗時。
- 預設只跑 dev、只跑 `ready` 的題目；test 必須明確指定（ADR-0001 第 6 節）。
- 單題的 API 錯誤不中斷：該題記下錯誤訊息，失敗前已完成的回合與呼叫照樣記錄。
"""

import datetime as dt
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from rules_lawyer.generation import (
    AgentAnswer,
    Context,
    GenerationError,
    PassageError,
    SourcePassage,
    ToolCall,
    Turn,
    build_contexts,
)

from .answer import (
    DEFAULT_ANSWER_VARIANTS,
    DEFAULT_STATUSES,
    TOP_K,
    AnswerAborted,
    AnswerConfig,
    AnswerError,
    aborted_json,
    check_generator,
)
from .evaluate import VARIANTS, Retriever, config_hash, dataset_info
from .schema import Dataset
from .scoring import Cutoff, ResultError, Retrieved, parse_results, truncate
from .textlayer import TextLayerProvider

AGENT_FORMAT = "rules-lawyer/agent-run@1"
SYSTEM_AGENT = "agent"
AGENT_MODE = "agent"


class Agent(Protocol):
    """`rules_lawyer.generation.AnthropicAgent` 的介面。"""

    def run(
        self, question: str, search: Callable[[str], Sequence[Context]]
    ) -> AgentAnswer: ...

    def describe(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class AgentRunConfig:
    """agent 組的設定。`to_json()` 加上 agent 的 `describe()` 決定設定雜湊。

    檢索器、參數、top_k、文字層的意思與 `answer` 的簡易生成相同（三組共用同一個檢索設定）。
    工具呼叫上限屬於 agent 的設定，記在 `describe()["params"]["max_tool_calls"]`。
    """

    retriever: str
    text_layers: str
    top_k: int
    retriever_params: Mapping[str, Any] = field(default_factory=dict)
    system: str = SYSTEM_AGENT
    split: str = "dev"
    variants: tuple[str, ...] = DEFAULT_ANSWER_VARIANTS
    statuses: tuple[str, ...] = DEFAULT_STATUSES

    def __post_init__(self) -> None:
        # 查詢版本、狀態、檢索器、k、文字層的檢查與 answer 的簡易生成相同
        AnswerConfig(
            split=self.split,
            variants=self.variants,
            statuses=self.statuses,
            contexts=TOP_K,
            retriever=self.retriever,
            retriever_params=self.retriever_params,
            top_k=self.top_k,
            text_layers=self.text_layers,
        )
        if self.split not in ("dev", "test"):
            raise AnswerError(f"split 要是 dev 或 test：{self.split!r}")

    def to_json(self, agent: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "format": AGENT_FORMAT,
            "system": self.system,
            "generator": dict(agent),
            "split": self.split,
            "variants": list(self.variants),
            "statuses": sorted(self.statuses),
            "contexts": {
                "mode": AGENT_MODE,
                "retriever": self.retriever,
                "retriever_params": dict(self.retriever_params),
                "k": self.top_k,
                "text_layers": self.text_layers,
            },
        }


class _Search:
    """一題用的檢索工具：查詢 → 前 k 名的段落；記下每個段落的檢索結果（排名、token 數）。"""

    def __init__(
        self,
        retrieve: Retriever,
        text_layers: TextLayerProvider,
        k: int,
        question_id: str,
    ) -> None:
        self._retrieve = retrieve
        self._text_layers = text_layers
        self._k = k
        self._question_id = question_id
        # (呼叫序號, 段落 ID) → 檢索結果；同一段在不同呼叫的排名可能不同
        self.retrieved: dict[tuple[int, str], Retrieved] = {}
        self._calls = 0

    def _text_of(self, doc: str) -> str | None:
        layer = self._text_layers(doc)
        return None if layer is None else layer.text

    def __call__(self, query: str) -> tuple[Context, ...]:
        self._calls += 1
        where = f"questions[{self._question_id}] 的第 {self._calls} 次檢索"
        try:
            ranked = parse_results(self._retrieve(query))
        except ResultError as error:
            raise AnswerError(f"{where}：檢索結果格式不對：{error}") from error
        top = truncate(ranked, Cutoff(k=self._k))
        passages = [SourcePassage(doc=r.doc, spans=r.spans) for r in top]
        try:
            contexts = build_contexts(passages, self._text_of)
        except PassageError as error:
            raise AnswerError(f"{where}：{error}") from error
        for context, result in zip(contexts, top, strict=True):
            self.retrieved[(self._calls, context.id)] = result
        return contexts


def _trace(
    calls: Sequence[ToolCall], search: _Search
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """每次呼叫的紀錄，以及每個段落第一次被取得時的排名與 token 數。"""
    trace = []
    first: dict[str, dict[str, Any]] = {}
    executed = 0
    for call in calls:
        results = []
        if call.executed:
            executed += 1
            for context, marker in zip(call.contexts, call.markers, strict=True):
                found = search.retrieved[(executed, context.id)]
                item = {
                    "marker": marker,
                    "doc": context.doc,
                    "spans": [list(span) for span in found.spans],
                    "rank": found.rank,
                    "tokens": found.tokens,
                }
                results.append(item)
                first.setdefault(context.id, {**item, "call": call.index})
        trace.append(
            {
                "call": call.index,
                "turn": call.turn,
                "query": call.query,
                "executed": call.executed,
                "error": call.error,
                "latency_s": call.latency_s,
                "results": results,
            }
        )
    return trace, first


def _contexts_json(
    contexts: Sequence[Context], first: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    return [
        {
            "marker": marker,
            "doc": context.doc,
            "spans": first[context.id]["spans"],
            "rank": first[context.id]["rank"],
            "tokens": first[context.id]["tokens"],
            "evidence": None,
            "call": first[context.id]["call"],
        }
        for marker, context in enumerate(contexts, start=1)
    ]


def _agent_fields(
    calls: Sequence[ToolCall],
    turns: Sequence[Turn],
    contexts: Sequence[Context],
    limit_reached: bool,
    search: _Search,
) -> dict[str, Any]:
    trace, first = _trace(calls, search)
    return {
        "contexts": _contexts_json(contexts, first),
        "retrieval_calls": sum(1 for call in calls if call.executed),
        "tool_calls": len(calls),
        "tool_limit_reached": limit_reached,
        "retrieval_latency_s": sum(call.latency_s or 0.0 for call in calls),
        "turns": [turn.to_json() for turn in turns],
        "retrieval_trace": trace,
    }


def _ok_json(outcome: AgentAnswer, search: _Search) -> dict[str, Any]:
    answer = outcome.answer
    usage = answer.usage
    return {
        **_agent_fields(
            outcome.calls,
            outcome.turns,
            outcome.contexts,
            outcome.tool_limit_reached,
            search,
        ),
        "answer": answer.text,
        "finish_reason": answer.finish_reason,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "latency_s": usage.latency_s,
        "usage_detail": dict(usage.detail),
        "citations": [citation.marker for citation in answer.citations],
        "error": None,
    }


def _failed_json(error: GenerationError, search: _Search) -> dict[str, Any]:
    calls = getattr(error, "calls", ())
    turns = getattr(error, "turns", ())
    contexts = getattr(error, "contexts", ())
    return {
        **_agent_fields(calls, turns, contexts, False, search),
        "answer": None,
        "finish_reason": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "latency_s": None,
        "usage_detail": {},
        "citations": [],
        "error": str(error),
    }


def run_agent(
    dataset: Dataset,
    agent: Agent,
    config: AgentRunConfig,
    *,
    retrieve: Retriever,
    text_layers: TextLayerProvider,
    now: Callable[[], dt.datetime] | None = None,
) -> dict[str, Any]:
    """逐題讓 agent 作答，回傳可序列化成 JSON 的結果。

    檢索工具遇到設定問題時停止作答，丟 `AnswerAborted`（見模組說明）。
    """
    description = agent.describe()
    sampling = check_generator(description)
    settings = config.to_json(description)
    questions = dataset.select(split=config.split, statuses=config.statuses)

    results: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    aborted: dict[str, Any] | None = None
    for question in questions:
        for variant in config.variants:
            text = getattr(question, VARIANTS[variant])
            if not text:
                skipped.append({"id": question.id, "variant": variant})
                continue
            search = _Search(retrieve, text_layers, config.top_k, question.id)
            try:
                outcome = _ok_json(agent.run(text, search), search)
            except GenerationError as error:
                # AgentRunError 帶著失敗前的回合與呼叫；其他 GenerationError 沒有
                outcome = _failed_json(error, search)
            except AnswerError as error:
                aborted = aborted_json(question.id, variant, error)
                break
            results.append(
                {
                    "id": question.id,
                    "type": question.type,
                    "status": question.status,
                    "variant": variant,
                    "question": text,
                    **outcome,
                }
            )
        if aborted is not None:
            break

    clock = now or (lambda: dt.datetime.now(dt.UTC))
    report = {
        "format": AGENT_FORMAT,
        "created_at": clock().isoformat(timespec="seconds"),
        "system": config.system,
        "dataset": dataset_info(dataset, config.split),
        "model": description["model"],
        "sampling": sampling,
        "generator": dict(description),
        "config": settings,
        "config_hash": config_hash(settings),
        "aborted": aborted,
        "summary": summarize_agent(len(questions), results, skipped),
        "results": results,
    }
    if aborted is not None:
        raise AnswerAborted(aborted["reason"], report)
    return report


def _stats(values: list[float]) -> dict[str, float | None]:
    return {
        "total": sum(values) if values else None,
        "mean": statistics.fmean(values) if values else None,
        "median": statistics.median(values) if values else None,
        "max": max(values) if values else None,
    }


def summarize_agent(
    questions: int, results: list[dict[str, Any]], skipped: list[dict[str, str]]
) -> dict[str, Any]:
    """彙總：`answer` 的欄位加上檢索次數、達到上限的題數、回合數、檢索耗時。

    和 `answer` 一樣只算回答成功的題目；失敗的題目只計入 `errors`。
    """
    ok = [r for r in results if r["error"] is None]

    def total(key: str) -> int | None:
        values = [r[key] for r in ok]
        if not values or any(v is None for v in values):
            return None
        return sum(values)

    calls = [r["retrieval_calls"] for r in ok]
    return {
        "questions": questions,
        "answers": len(ok),
        "errors": len(results) - len(ok),
        "skipped": skipped,
        "excluded": [],
        "truncated": sum(1 for r in ok if r["finish_reason"] == "length"),
        "prompt_tokens": total("prompt_tokens"),
        "completion_tokens": total("completion_tokens"),
        "latency_s": _stats([r["latency_s"] for r in ok]),
        "retrieval_latency_s": _stats([r["retrieval_latency_s"] for r in ok]),
        "retrieval_calls": {
            "total": sum(calls) if calls else None,
            "mean": statistics.fmean(calls) if calls else None,
            "max": max(calls) if calls else None,
            "zero": sum(1 for n in calls if n == 0),
        },
        "tool_limit_reached": sum(1 for r in ok if r["tool_limit_reached"]),
        "turns": {
            "mean": statistics.fmean(len(r["turns"]) for r in ok) if ok else None,
            "max": max(len(r["turns"]) for r in ok) if ok else None,
        },
    }
