"""本機 adapter：呼叫 Ollama 的 `/api/chat`。

推論服務與模型依 T16 的選定（experiments/2026-11-19-local-inference/README.md
「本機推論服務的選定」）：Ollama、`qwen3:8b` Q4_K_M、`num_ctx` 預設 8,192
（和 bge-m3、reranker 同時常駐時的實測上限建議）。

- 用標準函式庫的 urllib 發 HTTP 請求，不加套件依賴。
- `num_ctx` 一律明確送出：Ollama 在這張卡上的預設只有 4,096，超過的 prompt 會被截掉。
- `num_predict` 限制生成長度，避免回答失控撐滿 context。
- `think`：qwen3 的思考模式。預設關閉；開啟時思考內容不放進回答，只把字數記在
  `Usage.detail["thinking_chars"]`（它的 token 已算在 `completion_tokens` 裡）。
- 測試時可以傳入 `post` 取代真正的 HTTP 呼叫，不需要推論服務。
"""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .base import Answer, Context, GenerationError, Usage
from .prompt import PROMPT_VERSION, build_messages, parse_citations

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3:8b"
DEFAULT_NUM_CTX = 8192

# post(url, payload, timeout) -> 回應的 JSON 物件
PostFn = Callable[[str, Mapping[str, Any], float], Mapping[str, Any]]


def _http_post(
    url: str, payload: Mapping[str, Any], timeout: float
) -> Mapping[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise GenerationError(f"Ollama 回應 HTTP {e.code}：{detail}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise GenerationError(f"連不上 Ollama（{url}）：{e}") from e
    except json.JSONDecodeError as e:
        raise GenerationError(f"Ollama 的回應不是 JSON：{e}") from e


def _ns_to_s(value: Any) -> float | None:
    return value / 1e9 if isinstance(value, int) else None


class OllamaGenerator:
    """透過 Ollama 呼叫本機模型的生成器。"""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_HOST,
        *,
        num_ctx: int = DEFAULT_NUM_CTX,
        num_predict: int = 1024,
        temperature: float = 0.0,
        seed: int = 0,
        think: bool = False,
        timeout: float = 600.0,
        post: PostFn | None = None,
    ) -> None:
        if num_ctx <= 0 or num_predict <= 0:
            raise ValueError("num_ctx 與 num_predict 必須是正整數")
        self.model = model
        self.host = host.rstrip("/")
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.temperature = temperature
        self.seed = seed
        self.think = think
        self.timeout = timeout
        self._post = post or _http_post

    def _options(self) -> dict[str, Any]:
        return {
            "num_ctx": self.num_ctx,
            "num_predict": self.num_predict,
            "temperature": self.temperature,
            "seed": self.seed,
        }

    def build_payload(
        self, question: str, contexts: Sequence[Context]
    ) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": build_messages(question, contexts),
            "stream": False,
            "think": self.think,
            "options": self._options(),
        }

    def generate(self, question: str, contexts: Sequence[Context] = ()) -> Answer:
        contexts = tuple(contexts)
        payload = self.build_payload(question, contexts)
        started = time.perf_counter()
        data = self._post(f"{self.host}/api/chat", payload, self.timeout)
        latency = time.perf_counter() - started

        if "error" in data:
            raise GenerationError(f"Ollama 回報錯誤：{data['error']}")
        message = data.get("message")
        if not isinstance(message, Mapping) or not isinstance(
            message.get("content"), str
        ):
            raise GenerationError("Ollama 的回應缺少 message.content")

        text = message["content"].strip()
        detail: dict[str, Any] = {
            "model": data.get("model"),
            "total_duration_s": _ns_to_s(data.get("total_duration")),
            "load_duration_s": _ns_to_s(data.get("load_duration")),
            "prompt_eval_duration_s": _ns_to_s(data.get("prompt_eval_duration")),
            "eval_duration_s": _ns_to_s(data.get("eval_duration")),
        }
        thinking = message.get("thinking")
        if isinstance(thinking, str) and thinking:
            detail["thinking_chars"] = len(thinking)

        return Answer(
            text=text,
            citations=parse_citations(text, contexts),
            usage=Usage(
                prompt_tokens=data.get("prompt_eval_count"),
                completion_tokens=data.get("eval_count"),
                latency_s=latency,
                detail=detail,
            ),
            finish_reason=data.get("done_reason"),
        )

    def describe(self) -> dict[str, Any]:
        return {
            "adapter": "ollama",
            "model": self.model,
            "params": {**self._options(), "think": self.think},
            "prompt_version": PROMPT_VERSION,
        }
