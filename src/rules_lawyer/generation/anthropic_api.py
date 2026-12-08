"""雲端 adapter：用官方 Anthropic Python SDK 呼叫 Messages API（T37）。

用途是 plan.md 決策 #10、3.4 的對照基準：Claude Opus 5.5（`claude-opus-5-5`）與
Claude Sonnet 5.5（`claude-sonnet-5-5`）的閉卷回答。模型與 SDK 的現況在 2026-11-24 查證
（SDK `anthropic==2.13.0`，固定在 pyproject.toml 的主依賴）。

- **不支援自訂取樣**：這兩個模型不接受 temperature、top_p、top_k（API 版本 2026-10-21 起
  帶了一律回 400），所以請求不送這些參數，也沒有 seed。`describe()` 以
  `"custom_sampling": False` 宣告這件事，`params` 只列實際送出的設定；
  eval harness 的 runner 對這種宣告放行並記錄（見 eval/harness/answer.py）。
  建構子不接受 `temperature`、`seed` 等參數，給了就是設定錯誤。
- **effort**：預設 `high`，以 `output_config.effort` 明確送出（Opus 5.5 的 API 預設是
  `medium`，不送就不是對照基準要的設定）。
- **thinking**：明確送 `{"type": "adaptive"}`（兩個模型都不能關 thinking）。
  thinking 的摘要不存：不要求 `display`，回應裡的 thinking 區塊一律略過，
  只把 token 數記在 `Usage.detail["thinking_tokens"]`（它已算在 `completion_tokens` 裡）。
- **max_tokens** 預設 16,000（thinking 的 token 也算在內），不用 streaming。
- **system 提示**放在請求頂層的 `system` 參數，`messages` 只有 user 一則。
- **不啟用 fallback**：評測量的是指定的模型。被拒答（`stop_reason` 為 `refusal`）時照樣
  回傳 `Answer`，`finish_reason` 記成 `refusal`，不算生成失敗；拒答的類別與說明記在
  `Usage.detail`。
- `finish_reason` 的對應：`end_turn` → `stop`、`max_tokens` → `length`（和 Ollama 相同，
  runner 的彙總才算得到「到達生成上限」）、`refusal` → `refusal`，其他原樣保留。
- API 錯誤（連線、逾時、4xx、5xx、沒有憑證）一律轉成 `GenerationError`；SDK 本身會先重試
  可以重試的錯誤（`max_retries`）。
- client 在第一次生成時才建立：只呼叫 `describe()`（例如被 runner 拒絕時）不需要 API key。
  測試時傳入 `client`（有 `messages.create(**kwargs)` 的物件），不連網路。
"""

import time
from collections.abc import Mapping, Sequence
from typing import Any

import anthropic

from .base import Answer, Context, GenerationError, Usage
from .prompt import PROMPT_VERSION, build_messages, parse_citations

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"
DEFAULT_MAX_TOKENS = 16000
EFFORTS = ("low", "medium", "high", "xhigh", "max")

# Messages API 的 stop_reason → Answer.finish_reason
FINISH_REASONS = {"end_turn": "stop", "max_tokens": "length", "refusal": "refusal"}


def _get(obj: Any, name: str) -> Any:
    """SDK 的回應是物件；測試的假回應也可以是 dict。兩種都讀得到。"""
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class AnthropicGenerator:
    """透過 Anthropic Messages API 呼叫雲端模型的生成器。"""

    # 宣告不支援自訂取樣（temperature、top_p、top_k、seed）。
    # eval harness 的指令列在建立生成器之前就讀這個值，明確給 --temperature 或 --seed 時拒絕。
    custom_sampling = False

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        effort: str = DEFAULT_EFFORT,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        timeout: float = 600.0,
        max_retries: int = 2,
        client: Any = None,
    ) -> None:
        if effort not in EFFORTS:
            raise ValueError(f"effort 要是 {'、'.join(EFFORTS)} 之一：{effort!r}")
        if (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or max_tokens <= 0
        ):
            raise ValueError("max_tokens 必須是正整數")
        if not model:
            raise ValueError("model 不能是空的")
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.max_retries = max_retries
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

    def build_request(
        self, question: str, contexts: Sequence[Context]
    ) -> dict[str, Any]:
        """組出 `messages.create` 的參數。system 放頂層，messages 只有 user 一則。"""
        system: str | None = None
        messages: list[dict[str, str]] = []
        for message in build_messages(question, contexts):
            if message["role"] == "system":
                system = message["content"]
            else:
                messages.append(message)
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": messages,
            "thinking": self._thinking(),
            "output_config": {"effort": self.effort},
        }
        if system is not None:
            request["system"] = system
        return request

    def generate(self, question: str, contexts: Sequence[Context] = ()) -> Answer:
        contexts = tuple(contexts)
        request = self.build_request(question, contexts)
        client = self._client_or_create()
        started = time.perf_counter()
        try:
            response = client.messages.create(**request)
        except anthropic.AnthropicError as e:
            raise GenerationError(_describe_error(e)) from e
        except TypeError as e:
            # SDK 找不到任何憑證時丟 TypeError（請求還沒送出）；其他 TypeError 是程式錯誤，照丟
            if "authentication method" not in str(e):
                raise
            raise GenerationError(
                "找不到 Anthropic 的憑證：請設定環境變數 ANTHROPIC_API_KEY"
            ) from e
        latency = time.perf_counter() - started

        content = _get(response, "content")
        if not isinstance(content, Sequence):
            raise GenerationError("Anthropic 的回應缺少 content")
        # 只取 text 區塊；thinking 區塊（摘要預設是空的）不存
        text = "".join(
            _get(block, "text") or ""
            for block in content
            if _get(block, "type") == "text"
        ).strip()

        stop_reason = _get(response, "stop_reason")
        prompt_tokens, completion_tokens, detail = response_usage(response)
        return Answer(
            text=text,
            citations=parse_citations(text, contexts),
            usage=Usage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_s=latency,
                detail=detail,
            ),
            finish_reason=FINISH_REASONS.get(stop_reason, stop_reason),
        )

    def describe(self) -> dict[str, Any]:
        """實際送出的設定。沒有 temperature、seed：這個 adapter 不支援自訂取樣。"""
        return {
            "adapter": "anthropic",
            "model": self.model,
            "custom_sampling": self.custom_sampling,
            "params": {
                "effort": self.effort,
                "max_tokens": self.max_tokens,
                "thinking": self._thinking(),
            },
            "prompt_version": PROMPT_VERSION,
        }


def response_usage(response: Any) -> tuple[int | None, int | None, dict[str, Any]]:
    """一次回應的 `(prompt_tokens, completion_tokens, detail)`。agent 迴圈（`agent.py`）共用。

    `prompt_tokens` 是 `input_tokens` 加上快取寫入與讀取的 token；`completion_tokens` 是
    `output_tokens`（含 thinking）。拒答時 `detail` 另有拒答的類別與說明。
    """
    stop_reason = _get(response, "stop_reason")
    usage = _get(response, "usage")
    input_tokens = _int_or_none(_get(usage, "input_tokens"))
    cache_creation = _int_or_none(_get(usage, "cache_creation_input_tokens")) or 0
    cache_read = _int_or_none(_get(usage, "cache_read_input_tokens")) or 0
    prompt_tokens = (
        None if input_tokens is None else input_tokens + cache_creation + cache_read
    )
    details = _get(usage, "output_tokens_details")
    detail: dict[str, Any] = {
        "model": _get(response, "model"),
        "stop_reason": stop_reason,
        "input_tokens": input_tokens,
        "cache_creation_input_tokens": cache_creation,
        "cache_read_input_tokens": cache_read,
        "thinking_tokens": _int_or_none(_get(details, "thinking_tokens")),
    }
    if stop_reason == "refusal":
        stop_details = _get(response, "stop_details")
        detail["refusal_category"] = _get(stop_details, "category")
        detail["refusal_explanation"] = _get(stop_details, "explanation")
    return prompt_tokens, _int_or_none(_get(usage, "output_tokens")), detail


def _describe_error(error: anthropic.AnthropicError) -> str:
    """API 錯誤的一行說明：類別、HTTP 狀態碼、訊息。不含請求內容與憑證。"""
    status = getattr(error, "status_code", None)
    message = getattr(error, "message", None) or str(error)
    where = f"HTTP {status}，" if status is not None else ""
    return f"Anthropic API 錯誤（{type(error).__name__}，{where}{message[:500]}）"
