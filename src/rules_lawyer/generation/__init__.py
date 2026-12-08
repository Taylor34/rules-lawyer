"""生成模組：生成器介面與各 adapter。

    from rules_lawyer.generation import Context, create_generator

    gen = create_generator({"adapter": "ollama", "model": "qwen3:8b"})
    answer = gen.generate("Can a unit shoot after advancing?", [Context(id="c1", text="...")])
    answer.text, answer.citations, answer.usage

agent（T40，模型用 tool use 自行檢索）：`create_agent(...)` 與 `AnthropicAgent.run(question, search)`，
說明見 `agent.py`。

指令列（手動試一題）：`python -m rules_lawyer.generation --help`。
"""

from .agent import (
    AgentAnswer,
    AgentRunError,
    AnthropicAgent,
    ToolCall,
    Turn,
    create_agent,
)
from .anthropic_api import AnthropicGenerator
from .base import Answer, Citation, Context, GenerationError, Generator, Usage
from .fake import FakeGenerator, FakeMessagesClient
from .ollama import OllamaGenerator
from .passages import PassageError, SourcePassage, TextLookup, build_contexts
from .prompt import PROMPT_VERSION
from .registry import ADAPTERS, create_generator, supports_custom_sampling

__all__ = [
    "ADAPTERS",
    "AgentAnswer",
    "AgentRunError",
    "AnthropicAgent",
    "PROMPT_VERSION",
    "AnthropicGenerator",
    "Answer",
    "Citation",
    "Context",
    "FakeGenerator",
    "FakeMessagesClient",
    "GenerationError",
    "Generator",
    "OllamaGenerator",
    "PassageError",
    "SourcePassage",
    "TextLookup",
    "ToolCall",
    "Turn",
    "Usage",
    "build_contexts",
    "create_agent",
    "create_generator",
    "supports_custom_sampling",
]
