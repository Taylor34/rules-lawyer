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
"""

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
