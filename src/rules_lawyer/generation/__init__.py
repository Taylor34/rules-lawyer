"""生成模組：生成器介面與各 adapter。

    from rules_lawyer.generation import Context, create_generator

    gen = create_generator({"adapter": "ollama", "model": "qwen3:8b"})
    answer = gen.generate("Can a unit shoot after advancing?", [Context(id="c1", text="...")])
    answer.text, answer.citations, answer.usage

指令列（手動試一題）：`python -m rules_lawyer.generation --help`。
"""

from .base import Answer, Citation, Context, GenerationError, Generator, Usage
from .fake import FakeGenerator
from .ollama import OllamaGenerator
from .prompt import PROMPT_VERSION
from .registry import ADAPTERS, create_generator

__all__ = [
    "ADAPTERS",
    "PROMPT_VERSION",
    "Answer",
    "Citation",
    "Context",
    "FakeGenerator",
    "GenerationError",
    "Generator",
    "OllamaGenerator",
    "Usage",
    "create_generator",
]
