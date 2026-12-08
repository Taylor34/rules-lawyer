"""生成器的共同介面：`generate(question, contexts) -> Answer`。

每個 adapter（本機 Ollama、雲端 Anthropic、測試用的假 adapter）都實作
`Generator` 這個 Protocol，呼叫端只依賴這裡的型別，換模型只改設定
（見 `registry.create_generator`）。

- `Context`：交給生成器的一段參考文字。`doc`、`start`、`end` 是原文位置
  （ADR-0001：評分看原文位置，不看 chunk ID），檢索端有就帶上，引用才能直接計分。
- `Citation`：回答裡用 `[n]` 標出的引用，對應到第 n 段 context（從 1 起算）。
- `Usage`：token 數與延遲。拿不到的數字是 `None`，不要補 0，免得和「真的是 0」混在一起。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class GenerationError(RuntimeError):
    """生成失敗：推論服務連不上、回應格式不對、或服務回報錯誤。"""


@dataclass(frozen=True)
class Context:
    """交給生成器的一段參考文字。"""

    id: str
    text: str
    doc: str | None = None
    start: int | None = None
    end: int | None = None


@dataclass(frozen=True)
class Citation:
    """回答裡的一個引用。`marker` 是回答中的編號，`context` 是它指到的那一段。"""

    marker: int
    context: Context


@dataclass(frozen=True)
class Usage:
    """一次生成的用量。"""

    prompt_tokens: int | None
    completion_tokens: int | None
    # 從送出請求到收到完整回應的牆鐘時間（秒），由 adapter 自己量。
    latency_s: float
    # adapter 特有的細項（例如 Ollama 的載入時間、prompt 處理時間），單位寫在鍵名裡。
    detail: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Answer:
    """生成結果。"""

    text: str
    citations: tuple[Citation, ...]
    usage: Usage
    # 停止原因，例如 "stop"（自然結束）、"length"（到達生成上限，回答可能不完整）、
    # "refusal"（雲端模型拒答；仍是一筆回答，不是生成失敗）。
    finish_reason: str | None = None


@runtime_checkable
class Generator(Protocol):
    """生成器介面。"""

    def generate(self, question: str, contexts: Sequence[Context] = ()) -> Answer:
        """依問題與參考文字作答。contexts 為空時是閉卷作答（v0）。"""
        ...

    def describe(self) -> dict[str, Any]:
        """回傳可序列化成 JSON 的設定（adapter、model、參數、prompt 版本），供實驗記錄。"""
        ...
