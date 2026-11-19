"""依設定建立生成器：換模型只改設定，不改呼叫端的程式。

設定是一個 mapping（通常從 JSON 讀進來），`adapter` 指定用哪個 adapter，
其餘的鍵原樣傳給該 adapter 的建構子，例如：

    {"adapter": "ollama", "model": "qwen3:8b", "num_ctx": 8192, "seed": 0}
    {"adapter": "fake", "reply": "Yes [1]."}

新增 adapter（例如 T37 的雲端 adapter）時，在 `ADAPTERS` 加一筆。
"""

from collections.abc import Callable, Mapping
from typing import Any

from .base import Generator
from .fake import FakeGenerator
from .ollama import OllamaGenerator

ADAPTERS: dict[str, Callable[..., Generator]] = {
    "fake": FakeGenerator,
    "ollama": OllamaGenerator,
}


def create_generator(config: Mapping[str, Any]) -> Generator:
    """依設定建立生成器。adapter 不存在或參數不對時丟 ValueError。"""
    options = dict(config)
    name = options.pop("adapter", None)
    if name not in ADAPTERS:
        known = "、".join(sorted(ADAPTERS))
        raise ValueError(f"未知的 adapter：{name!r}（可用：{known}）")
    try:
        return ADAPTERS[name](**options)
    except TypeError as e:
        raise ValueError(f"adapter {name!r} 的設定不正確：{e}") from e
