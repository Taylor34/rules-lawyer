"""agent 組（T40）：模型用 tool use 自行決定要不要檢索、檢索幾次。

`AnthropicAgent.run(question, search)` 在自己的程式裡跑 tool use 迴圈（Messages API 的
manual loop，不用 SDK 的 beta tool runner）：

1. 送出題目與一個檢索工具（`search_rules`，參數只有 `query`）。`tool_choice` 用預設的
   `auto`：Sonnet 5.5、Opus 5.5 不接受強制的 `any`／`tool`（送了回 400），要不要檢索由模型決定。
2. 回應的 `stop_reason` 是 `tool_use` 時，逐一執行工具呼叫：用 `search(query)` 取得段落，
   依第一次出現的順序編號 `[1]`、`[2]`…（同一段再被檢索到時沿用原編號），以 `tool_result`
   回傳編號與原文，再送下一回合。
3. 模型不再呼叫工具（`end_turn`）、到達 max_tokens 或拒答時結束；最後一回合的文字就是回答，
   回答裡的 `[n]` 依全部回合取得的段落解析成引用。

- **工具呼叫上限**（`max_tool_calls`，預設 5）：每個 `tool_use` 區塊算一次呼叫（含參數不合法、
  沒有執行的）。已達上限後再要求的呼叫**不執行**，回傳 `is_error` 的 `tool_result`，請模型用已有的
  段落作答，並記下 `tool_limit_reached`。被告知之後模型仍要求工具時，迴圈結束，
  `finish_reason` 記成 `tool_limit`，回答是那一回合的文字（可能是空字串）。
  因此迴圈最多 `max_tool_calls + 2` 回合，不會無限循環。
- **每一回合的設定與 `AnthropicGenerator` 相同**：effort 明確送出、`thinking` 送
  `{"type": "adaptive"}`、max_tokens、不送取樣參數、不啟用 fallback、拒答記成回答。
- **thinking 區塊原封不動接回去**：assistant 回合的 `content` 整份放回 `messages`，不挑出
  text 或 tool_use，否則下一回合的 thinking 會失效。回答與紀錄裡不存 thinking 的內容。
- **token 是各回合加總**：每一回合都會重送完整歷史，計費也是逐回合計，所以 `prompt_tokens`
  與 `completion_tokens` 是全部回合的總和；各回合的明細在 `turns`。
- **延遲分開記**：`Usage.latency_s` 只含模型請求的牆鐘時間（和 `answer` 的 `latency_s` 同義），
  檢索耗時另外記在每次呼叫的 `latency_s` 與 `AgentAnswer.retrieval_latency_s`。
- API 錯誤一律轉成 `AgentRunError`（`GenerationError` 的子類別），帶著出錯前已完成的回合與呼叫，
  呼叫端才記得到已經花掉的 token。`search` 丟出的例外不攔：那是設定問題，由呼叫端處理。
- client 在第一次 `run` 時才建立；測試傳入 `client`（有 `messages.create(**kwargs)` 的物件）。
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import anthropic

from .anthropic_api import (
    DEFAULT_EFFORT,
    DEFAULT_MAX_TOKENS,
    EFFORTS,
    FINISH_REASONS,
    _describe_error,
    _get,
    response_usage,
)
from .base import Answer, Context, GenerationError, Usage
from .prompt import PROMPT_VERSION, SYSTEM_PROMPT, parse_citations

DEFAULT_AGENT_MODEL = "claude-sonnet-5-5"
DEFAULT_MAX_TOOL_CALLS = 5
# agent 的 user 指示與工具說明有變動時加一（和 PROMPT_VERSION 分開：system 提示仍共用）
AGENT_PROMPT_VERSION = 1
TOOL_NAME = "search_rules"
# 被告知上限之後仍要求工具時的 finish_reason
FINISH_TOOL_LIMIT = "tool_limit"

AGENT_INSTRUCTIONS = (
    "You can call the {tool} tool to look up excerpts from the rule documents. "
    "Decide for yourself whether to search and how many times; you can search "
    "at most {limit} times in total. Every excerpt in a search result has a "
    "number in square brackets. After each sentence that relies on an excerpt, "
    "cite it with its number, for example [1] or [2][3].\n\n"
    "Question: {question}"
)

TOOL_DESCRIPTION = (
    "Search the rule documents (core rules, rules updates and unit datasheets) "
    "and return the most relevant excerpts for the query. Each excerpt is "
    "numbered; cite excerpts by these numbers in the answer."
)

LIMIT_MESSAGE = (
    "Search limit reached ({limit} searches). This search was not run. "
    "Answer now using the excerpts you already have."
)
BAD_INPUT_MESSAGE = "The query must be a non-empty string. This search was not run."
NO_RESULTS = "No excerpts found."

# 輸入查詢字串，回傳依排名排好的段落（第 1 名在前）
type Search = Callable[[str], Sequence[Context]]


class AgentRunError(GenerationError):
    """agent 迴圈中途失敗。帶著失敗前已完成的回合、工具呼叫與段落。"""

    def __init__(
        self,
        message: str,
        turns: Sequence[Turn] = (),
        calls: Sequence[ToolCall] = (),
        contexts: Sequence[Context] = (),
    ) -> None:
        super().__init__(message)
        self.turns = tuple(turns)
        self.calls = tuple(calls)
        self.contexts = tuple(contexts)


@dataclass(frozen=True)
class Turn:
    """一次模型請求（一回合）的用量。"""

    index: int
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_s: float
    stop_reason: str | None
    tool_calls: int
    detail: Mapping[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "turn": self.index,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_s": self.latency_s,
            "stop_reason": self.stop_reason,
            "tool_calls": self.tool_calls,
            **{
                key: self.detail.get(key)
                for key in (
                    "input_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                    "thinking_tokens",
                )
            },
        }


@dataclass(frozen=True)
class ToolCall:
    """一次工具呼叫。`executed` 為 False 時沒有檢索（`error` 寫原因：`limit`、`bad-input`）。

    `contexts` 是這次回傳的段落（依排名），`markers` 是它們在 prompt 裡的編號。
    """

    index: int
    turn: int
    query: str | None
    executed: bool
    contexts: tuple[Context, ...] = ()
    markers: tuple[int, ...] = ()
    latency_s: float | None = None
    error: str | None = None


@dataclass(frozen=True)
class AgentAnswer:
    """agent 的結果：回答（用量是各回合加總）、全部段落、工具呼叫與各回合的明細。"""

    answer: Answer
    contexts: tuple[Context, ...]
    calls: tuple[ToolCall, ...]
    turns: tuple[Turn, ...]
    tool_limit_reached: bool

    @property
    def retrieval_calls(self) -> int:
        """實際執行的檢索次數。"""
        return sum(1 for call in self.calls if call.executed)

    @property
    def retrieval_latency_s(self) -> float:
        return sum(call.latency_s or 0.0 for call in self.calls)


def tool_definition() -> dict[str, Any]:
    """檢索工具的定義。`strict` 讓 `query` 一定符合 schema。"""
    return {
        "name": TOOL_NAME,
        "description": TOOL_DESCRIPTION,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "What to search for in the rule documents.",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "strict": True,
    }


def format_results(contexts: Sequence[Context], markers: Sequence[int]) -> str:
    """工具回傳的文字：每段一個 `[n] 原文`，段落之間空一行。"""
    if not contexts:
        return NO_RESULTS
    return "\n\n".join(
        f"[{marker}] {context.text}"
        for marker, context in zip(markers, contexts, strict=True)
    )


def _sum_or_none(values: Sequence[int | None]) -> int | None:
    # 有任何一回合拿不到數字就不加總，免得把缺的當成 0
    if not values or any(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


class AnthropicAgent:
    """用 Messages API 的 tool use 讓模型自行檢索的 agent。"""

    custom_sampling = False

    def __init__(
        self,
        model: str = DEFAULT_AGENT_MODEL,
        *,
        effort: str = DEFAULT_EFFORT,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
        timeout: float = 600.0,
        max_retries: int = 2,
        client: Any = None,
        adapter: str = "anthropic",
    ) -> None:
        if effort not in EFFORTS:
            raise ValueError(f"effort 要是 {'、'.join(EFFORTS)} 之一：{effort!r}")
        for name, value in (
            ("max_tokens", max_tokens),
            ("max_tool_calls", max_tool_calls),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} 必須是正整數")
        if not model:
            raise ValueError("model 不能是空的")
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.max_tool_calls = max_tool_calls
        self.timeout = timeout
        self.max_retries = max_retries
        self.adapter = adapter
        self._client = client

    def _thinking(self) -> dict[str, str]:
        return {"type": "adaptive"}

    def _client_or_create(self) -> Any:
        if self._client is None:
            # 憑證由 SDK 自己解析（ANTHROPIC_API_KEY 等），這裡不讀也不記錄
            self._client = anthropic.Anthropic(
                timeout=self.timeout, max_retries=self.max_retries
            )
        return self._client

    def first_message(self, question: str) -> str:
        return AGENT_INSTRUCTIONS.format(
            tool=TOOL_NAME, limit=self.max_tool_calls, question=question
        )

    def build_request(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """一回合的 `messages.create` 參數。每一回合除了 `messages` 都相同。"""
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT,
            "messages": messages,
            "tools": [tool_definition()],
            "tool_choice": {"type": "auto"},
            "thinking": self._thinking(),
            "output_config": {"effort": self.effort},
        }

    def _create(
        self,
        client: Any,
        messages: list[dict[str, Any]],
        turns: list[Turn],
        calls: list[ToolCall],
        contexts: list[Context],
    ) -> tuple[Any, float]:
        started = time.perf_counter()
        try:
            response = client.messages.create(**self.build_request(messages))
        except anthropic.AnthropicError as e:
            raise AgentRunError(_describe_error(e), turns, calls, contexts) from e
        except TypeError as e:
            # SDK 找不到任何憑證時丟 TypeError（請求還沒送出）；其他 TypeError 是程式錯誤，照丟
            if "authentication method" not in str(e):
                raise
            raise AgentRunError(
                "找不到 Anthropic 的憑證：請設定環境變數 ANTHROPIC_API_KEY",
                turns,
                calls,
                contexts,
            ) from e
        return response, time.perf_counter() - started

    def run(self, question: str, search: Search) -> AgentAnswer:
        client = self._client_or_create()
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": self.first_message(question)}
        ]
        contexts: list[Context] = []
        marker_of: dict[str, int] = {}
        calls: list[ToolCall] = []
        turns: list[Turn] = []
        limit_reached = False
        limit_told = False

        while True:
            response, latency = self._create(client, messages, turns, calls, contexts)
            content = _get(response, "content")
            if not isinstance(content, Sequence):
                raise AgentRunError(
                    "Anthropic 的回應缺少 content", turns, calls, contexts
                )
            stop_reason = _get(response, "stop_reason")
            prompt_tokens, completion_tokens, detail = response_usage(response)
            tool_uses = [b for b in content if _get(b, "type") == "tool_use"]
            turns.append(
                Turn(
                    index=len(turns) + 1,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_s=latency,
                    stop_reason=stop_reason,
                    tool_calls=len(tool_uses) if stop_reason == "tool_use" else 0,
                    detail=detail,
                )
            )
            text = "".join(
                _get(block, "text") or ""
                for block in content
                if _get(block, "type") == "text"
            ).strip()

            if stop_reason != "tool_use" or not tool_uses:
                finish = FINISH_REASONS.get(stop_reason, stop_reason)
                break
            if limit_told:
                # 已告知上限仍要求工具：不再回應，以這一回合的文字結束
                finish = FINISH_TOOL_LIMIT
                break

            # thinking 區塊要原封不動接回去，所以整份 content 放回 messages
            messages.append({"role": "assistant", "content": content})
            results: list[dict[str, Any]] = []
            for block in tool_uses:
                tool_input = _get(block, "input")
                query = _get(tool_input, "query") if tool_input is not None else None
                index = len(calls) + 1
                turn = turns[-1].index
                if len(calls) >= self.max_tool_calls:
                    limit_reached = limit_told = True
                    calls.append(
                        ToolCall(index, turn, _str_or_none(query), False, error="limit")
                    )
                    results.append(
                        _tool_result(
                            block, LIMIT_MESSAGE.format(limit=self.max_tool_calls), True
                        )
                    )
                    continue
                if not isinstance(query, str) or not query.strip():
                    calls.append(
                        ToolCall(
                            index, turn, _str_or_none(query), False, error="bad-input"
                        )
                    )
                    results.append(_tool_result(block, BAD_INPUT_MESSAGE, True))
                    continue
                started = time.perf_counter()
                found = tuple(search(query))
                elapsed = time.perf_counter() - started
                markers = []
                for context in found:
                    if context.id not in marker_of:
                        contexts.append(context)
                        marker_of[context.id] = len(contexts)
                    markers.append(marker_of[context.id])
                calls.append(
                    ToolCall(
                        index,
                        turn,
                        query,
                        True,
                        contexts=found,
                        markers=tuple(markers),
                        latency_s=elapsed,
                    )
                )
                results.append(_tool_result(block, format_results(found, markers)))
            # 同一回合的全部 tool_result 放在同一則 user 訊息
            messages.append({"role": "user", "content": results})

        return AgentAnswer(
            answer=Answer(
                text=text,
                citations=parse_citations(text, contexts),
                usage=Usage(
                    prompt_tokens=_sum_or_none([t.prompt_tokens for t in turns]),
                    completion_tokens=_sum_or_none(
                        [t.completion_tokens for t in turns]
                    ),
                    latency_s=sum(t.latency_s for t in turns),
                    detail=_total_detail(turns),
                ),
                finish_reason=finish,
            ),
            contexts=tuple(contexts),
            calls=tuple(calls),
            turns=tuple(turns),
            tool_limit_reached=limit_reached,
        )

    def describe(self) -> dict[str, Any]:
        """實際送出的設定。沒有 temperature、seed：不支援自訂取樣。"""
        return {
            "adapter": self.adapter,
            "model": self.model,
            "custom_sampling": self.custom_sampling,
            "params": {
                "effort": self.effort,
                "max_tokens": self.max_tokens,
                "thinking": self._thinking(),
                "tool_choice": "auto",
                "max_tool_calls": self.max_tool_calls,
            },
            "prompt_version": PROMPT_VERSION,
            "agent_prompt_version": AGENT_PROMPT_VERSION,
            "tool": TOOL_NAME,
        }


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _tool_result(block: Any, text: str, is_error: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": _get(block, "id"),
        "content": text,
    }
    if is_error:
        result["is_error"] = True
    return result


def _total_detail(turns: Sequence[Turn]) -> dict[str, Any]:
    """`Usage.detail`：各回合加總的細項，加上最後一回合的 model、stop_reason 與拒答說明。"""
    last = turns[-1].detail
    detail: dict[str, Any] = {
        "model": last.get("model"),
        "stop_reason": last.get("stop_reason"),
        "turns": len(turns),
    }
    for key in (
        "input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "thinking_tokens",
    ):
        detail[key] = _sum_or_none([t.detail.get(key) for t in turns])
    for key in ("refusal_category", "refusal_explanation"):
        if key in last:
            detail[key] = last[key]
    return detail


AGENT_ADAPTERS = ("anthropic", "fake")


def create_agent(config: Mapping[str, Any]) -> AnthropicAgent:
    """依設定建立 agent。設定格式與 `create_generator` 相同，例如：

        {"adapter": "anthropic", "model": "claude-sonnet-5-5", "effort": "high", "max_tool_calls": 5}
        {"adapter": "fake", "script": [{"search": ["{question}"]}, {"text": "Yes [1]."}]}

    `fake` 用 `FakeMessagesClient`（不連網路、不花錢）跑同一個迴圈；`script` 沒給就搜尋一次再作答。
    不支援自訂取樣：設定裡有 temperature、top_p、top_k、seed 時丟 ValueError。
    """
    from .fake import FakeMessagesClient

    options = dict(config)
    name = options.pop("adapter", None)
    if name not in AGENT_ADAPTERS:
        raise ValueError(
            f"agent 不支援的 adapter：{name!r}（可用：{'、'.join(AGENT_ADAPTERS)}）"
        )
    sampling = [
        key for key in ("temperature", "top_p", "top_k", "seed") if key in options
    ]
    if sampling:
        raise ValueError(f"agent 不支援自訂取樣，不能指定 {'、'.join(sampling)}")
    if name == "fake":
        script = options.pop("script", None)
        options.setdefault("model", "fake")
        if "client" not in options:
            options["client"] = FakeMessagesClient(script, model=options["model"])
    try:
        return AnthropicAgent(adapter=name, **options)
    except TypeError as e:
        raise ValueError(f"agent 的設定不正確：{e}") from e
