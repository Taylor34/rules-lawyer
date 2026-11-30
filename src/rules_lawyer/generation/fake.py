"""假 adapter：不呼叫任何模型，回傳可預期的回答。

給下游（T18 runner、T29 簡易生成）的單元測試用：不需要 GPU 與推論服務，
同樣的輸入一定得到同樣的輸出。

- 預設回答是 `Fake answer: <問題>`，後面依序引用每一段 context（`[1][2]…`）。
- 可以傳入固定字串，或傳入函式 `reply(question, contexts) -> str` 自訂回答；
  回答裡的 `[n]` 照真的 adapter 一樣解析成引用。
- token 數用空白切開的字數計算（只是可預期的假數字，不是真的 tokenizer）。
- `temperature`、`seed` 不影響回答（回答本來就是固定的），只原樣記在 `describe()`：
  下游（T18 runner）要求生成器回報固定的取樣參數，假 adapter 也照同一個格式回報。
- 每次呼叫都記在 `calls`，測試可以檢查下游傳了什麼進來。

另有 `FakeMessagesClient`：假的 Anthropic client，給 agent 迴圈（T40）用，說明見類別的 docstring。
"""

import copy
from collections.abc import Callable, Sequence
from typing import Any

from .base import Answer, Context, Usage
from .prompt import PROMPT_VERSION, build_messages, parse_citations

ReplyFn = Callable[[str, Sequence[Context]], str]


def _default_reply(question: str, contexts: Sequence[Context]) -> str:
    markers = "".join(f"[{i}]" for i in range(1, len(contexts) + 1))
    return f"Fake answer: {question}" + (f" {markers}" if markers else "")


class FakeGenerator:
    """測試用的生成器。"""

    def __init__(
        self,
        reply: str | ReplyFn | None = None,
        model: str = "fake",
        *,
        temperature: float = 0.0,
        seed: int = 0,
    ) -> None:
        if reply is None:
            self._reply: ReplyFn = _default_reply
        elif isinstance(reply, str):
            self._reply = lambda _q, _c: reply
        else:
            self._reply = reply
        self.model = model
        self.temperature = temperature
        self.seed = seed
        self.calls: list[tuple[str, tuple[Context, ...]]] = []

    def generate(self, question: str, contexts: Sequence[Context] = ()) -> Answer:
        contexts = tuple(contexts)
        self.calls.append((question, contexts))
        text = self._reply(question, contexts)
        prompt = "\n".join(m["content"] for m in build_messages(question, contexts))
        return Answer(
            text=text,
            citations=parse_citations(text, contexts),
            usage=Usage(
                prompt_tokens=len(prompt.split()),
                completion_tokens=len(text.split()),
                latency_s=0.0,
            ),
            finish_reason="stop",
        )

    def describe(self) -> dict[str, Any]:
        return {
            "adapter": "fake",
            "model": self.model,
            "params": {"temperature": self.temperature, "seed": self.seed},
            "prompt_version": PROMPT_VERSION,
        }


# 假 client 每一回合回報的 token 數（可預期的假數字，測試用來確認各回合加總）
FAKE_OUTPUT_TOKENS = 20
FAKE_THINKING_TOKENS = 7

DEFAULT_SCRIPT: tuple[dict[str, Any], ...] = (
    {"search": ["{question}"]},
    {"text": "Fake answer [1]."},
)


class FakeMessagesClient:
    """假的 Anthropic client，給 agent 迴圈（`agent.py`）的測試與 `--adapter fake` 試跑用。

    `messages.create(**kwargs)` 不連網路，依腳本逐回合回傳 dict 形式的回應（每一題都從
    腳本的第一步開始）；腳本用完後一直重複最後一步（用來測工具呼叫上限）。每一步是下列其中一種：

    - `{"search": [查詢, …]}`：回傳 thinking 區塊加上每個查詢一個 `tool_use`，
      `stop_reason` 是 `tool_use`。查詢裡的 `{question}` 換成題目。
    - `{"text": 回答}`：回傳 thinking 區塊加上 text 區塊，`stop_reason` 是 `end_turn`。
    - 兩者都可以加 `"stop_reason"` 覆寫（例如 `max_tokens`、`refusal`），
      `{"raw": {...}}` 則原樣回傳（測試格式錯誤用）。

    token 數：input 是 `100 + 10 × 訊息數`，output 固定 20（其中 thinking 7）。
    每次請求的參數（深拷貝）記在 `requests`。
    """

    def __init__(
        self, script: Sequence[dict[str, Any]] | None = None, model: str = "fake"
    ) -> None:
        self.script = tuple(script or DEFAULT_SCRIPT)
        if not self.script:
            raise ValueError("script 至少要有一步")
        self.model = model
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    def create(self, **kwargs: Any) -> dict[str, Any]:
        self.requests.append(copy.deepcopy(kwargs))
        # 第幾回合由這一題的對話決定（assistant 訊息數加一），同一個 client 可以跑很多題
        turn = 1 + sum(1 for m in kwargs["messages"] if m["role"] == "assistant")
        step = self.script[min(turn, len(self.script)) - 1]
        if "raw" in step:
            return step["raw"]
        first = kwargs["messages"][0]["content"]
        question = first.rsplit("Question: ", 1)[-1]
        content: list[dict[str, Any]] = [
            {"type": "thinking", "thinking": "", "signature": f"sig-{turn}"}
        ]
        if "search" in step:
            for n, query in enumerate(step["search"], start=1):
                content.append(
                    {
                        "type": "tool_use",
                        "id": f"toolu_{turn}_{n}",
                        "name": "search_rules",
                        "input": {"query": query.replace("{question}", question)}
                        if isinstance(query, str)
                        else {"query": query},
                    }
                )
            stop_reason = "tool_use"
        else:
            content.append({"type": "text", "text": step.get("text", "")})
            stop_reason = "end_turn"
        stop_reason = step.get("stop_reason", stop_reason)
        response: dict[str, Any] = {
            "model": self.model,
            "content": content,
            "stop_reason": stop_reason,
            "usage": {
                "input_tokens": 100 + 10 * len(kwargs["messages"]),
                "output_tokens": FAKE_OUTPUT_TOKENS,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
                "output_tokens_details": {"thinking_tokens": FAKE_THINKING_TOKENS},
            },
        }
        if stop_reason == "refusal":
            response["stop_details"] = {"category": "fake", "explanation": "假拒答"}
        return response
