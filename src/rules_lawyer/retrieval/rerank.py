"""rerank：把上游檢索器的候選交給 cross-encoder 逐筆打分，再依分數重新排序（T35）。

參數照 T32 的實驗設計（experiments/2026-11-26-v3/README.md 2.3）：

- 候選：向上游要前 `candidates` 筆（預設 100），全部打分。
- 輸出：全部候選依 rerank 分數由高到低排；同分時維持上游的順序（stable 排序）。
  不設分數門檻、不丟棄，回傳的 chunk 集合和上游的候選相同。
- 打分的輸入：題目原文，以及 chunk 放進 prompt 的文字（前綴加範圍內的原文），和索引的文字相同。
  檢索結果只有 `doc`、`spans`、`tokens`、`score`，沒有文字，所以建立 `RerankRetriever` 時要傳入
  「依檢索結果取 chunk 文字」的函式 `text_of`；手上有 chunk 清單時可以用 `text_lookup(chunks)` 產生。
- 長度：`max_length` 要大到沒有任何一組（題目，chunk）被截斷。每次打分都先算每組的 token 數，
  超過 `max_length` 的組數累計在 `RerankRetriever.truncated_pairs`（T39a 的實驗紀錄要寫，預期是 0）。

分兩層，和 embedding.py 相同：

- `RerankRetriever`：包住上游檢索器、排序與截斷計數，只依賴 `Scorer` 介面，CI 用假的打分函式測。
- `BgeReranker`：`Scorer` 的實作，用 FlagEmbedding 的 `FlagReranker` 載入
  `BAAI/bge-reranker-v2-m3`（fp16），需要 dependency group「model」與 GPU，只在本機跑。
  FlagEmbedding 在第一次用到模型時才 import。

上限（VRAM）：FlagReranker 把一個 batch 補齊到 batch 裡最長的那一組，所以峰值的上界是
`max_length × batch_size`。預設 1,024 × 16 = 16,384 token，就是 T16 量過的組合
（experiments/2026-11-19-local-inference/README.md）；`RerankerConfig` 在建立時檢查這個乘積，
超過 `max_tokens_per_batch` 直接報錯，不在推論時才 OOM。

用法：

    from rules_lawyer.retrieval import BgeReranker, HybridRetriever, RerankRetriever, text_lookup

    hybrid = HybridRetriever(bm25_retriever, dense_retriever)
    reranked = RerankRetriever(hybrid, text_lookup(chunks), BgeReranker(), candidates=100)
    reranked("bicycle tire")      # eval.harness 的檢索結果格式
    reranked.truncated_pairs      # 到目前為止被截斷的（題目，chunk）組數

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from .hybrid import Retrieve, _chunk_key, _field, _is_positive_int

# T32 的實驗設計 2.3：候選是上游的前 100 筆全部
DEFAULT_CANDIDATES = 100
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"
# bge-reranker-v2-m3 的位置編碼上限（與 bge-m3 相同，XLM-RoBERTa 架構延長到 8,192）
RERANKER_MODEL_MAX_LENGTH = 8192
# T16 量過的組合：max_length 1,024、batch 16。chunk 上限是 256 token（含前綴），
# 題目加特殊 token 遠小於 768，所以 1,024 不會截斷（實際組數由 truncated_pairs 回報）。
DEFAULT_RERANK_MAX_LENGTH = 1024
DEFAULT_RERANK_BATCH_SIZE = 16
# 一個 batch 的 token 上限（max_length × batch_size），與 bge-m3 的上限相同（T16）
DEFAULT_RERANK_MAX_TOKENS_PER_BATCH = 16_384

Pair = tuple[str, str]
TextOf = Callable[[Any], str]


class RerankError(RuntimeError):
    """rerank 失敗：打分函式的輸出格式不對，或缺少需要的套件。"""


@runtime_checkable
class Scorer(Protocol):
    """cross-encoder 打分的共同介面。測試用的假打分函式與 `BgeReranker` 都實作它。

    - `max_length`：一組（題目，chunk）最多送進模型幾個 token（含特殊 token），超過就會被截斷。
    - `score(pairs)`：每組一個分數，順序與輸入相同，越高越相關。
    - `count_tokens(pairs)`：每組不截斷時的 token 數（含特殊 token），用來算被截斷的組數。
    """

    max_length: int

    def score(self, pairs: Sequence[Pair]) -> Sequence[float]: ...

    def count_tokens(self, pairs: Sequence[Pair]) -> Sequence[int]: ...


def text_lookup(chunks: Iterable[Any]) -> TextOf:
    """由 chunk 清單產生 `text_of`：依檢索結果的 `doc` 與 `spans` 找到 chunk，回傳它的 `text`。

    `chunks` 的每一項要有 `doc`、`start`、`end`、`text`（`rules_lawyer.ingest.Chunk` 符合），
    或是 dict 形式的同名鍵。同一個 chunk 的判定與 `HybridRetriever` 相同（文件 ID 與範圍）。
    找不到時丟出 `KeyError`，代表檢索器和這份 chunk 清單不是同一組。
    """
    texts: dict[tuple[str, tuple[tuple[int, int], ...]], str] = {}
    for chunk in chunks:
        key = (
            _field(chunk, "doc"),
            ((int(_field(chunk, "start")), int(_field(chunk, "end"))),),
        )
        texts[key] = _field(chunk, "text")

    def text_of(result: Any) -> str:
        key = _chunk_key(result)
        try:
            return texts[key]
        except KeyError:
            raise KeyError(
                f"找不到 chunk（{key[0]} {list(map(list, key[1]))}）的文字，"
                "檢索器和 chunk 清單要是同一組"
            ) from None

    return text_of


class RerankRetriever:
    """包在一個檢索器外面的 reranker，輸出 eval.harness 的檢索結果格式。

    每筆結果是 `{"rank", "doc", "spans", "tokens", "score", "upstream_rank", "upstream_score"}`：
    rank 從 1 起算、依序不跳號；`score` 是 rerank 分數（float）；`upstream_rank` 是這個 chunk
    在上游清單裡的名次，`upstream_score` 是上游給的分數（上游沒給時是 None），留給分析用，
    harness 不讀這三個欄位。

    參數：

    - `upstream`：上游檢索器，`retrieve(query, n)` 回傳依名次排好的結果，最多 `n` 筆
      （dense 的 `PgVectorRetriever`、BM25、T34 的 `HybridRetriever` 都符合）。
    - `text_of`：依一筆檢索結果回傳 chunk 放進 prompt 的文字（前綴加範圍內的原文）。
    - `scorer`：`Scorer`，例如 `BgeReranker()`。
    - `candidates`：向上游要幾筆候選，預設 100，全部打分。

    截斷計數：`truncated_pairs` 是建立以來（或上次 `reset_counts()` 以來）被截斷的組數，
    `scored_pairs` 是打過分的組數，`last_truncated` 是最近一次查詢被截斷的組數。
    """

    def __init__(
        self,
        upstream: Retrieve,
        text_of: TextOf,
        scorer: Scorer,
        *,
        candidates: int = DEFAULT_CANDIDATES,
    ) -> None:
        if not _is_positive_int(candidates):
            raise ValueError(f"candidates 必須是正整數，收到 {candidates!r}")
        if not _is_positive_int(getattr(scorer, "max_length", None)):
            raise ValueError("scorer 要有正整數的 max_length")
        self.upstream = upstream
        self.text_of = text_of
        self.scorer = scorer
        self.candidates = candidates
        self.reset_counts()

    def reset_counts(self) -> None:
        """把截斷計數歸零（例如換一組題目之前）。"""
        self.truncated_pairs = 0
        self.scored_pairs = 0
        self.last_truncated = 0

    def retrieve(self, query: str, k: int | None = None) -> list[dict[str, Any]]:
        """rerank 後的結果。`k` 是回傳筆數，預設（None）回傳全部候選，不丟棄。"""
        if k is not None and not _is_positive_int(k):
            raise ValueError(f"回傳筆數必須是正整數，收到 {k!r}")

        results = list(self.upstream(query, self.candidates))[: self.candidates]
        texts = []
        for result in results:
            text = self.text_of(result)
            if not isinstance(text, str):
                raise TypeError(f"text_of 要回傳字串，收到 {type(text).__name__}")
            texts.append(text)
        pairs = [(query, text) for text in texts]
        scores = self._score(pairs)

        lengths = list(self.scorer.count_tokens(pairs)) if pairs else []
        if len(lengths) != len(pairs):
            raise RerankError(
                f"count_tokens 回傳 {len(lengths)} 個長度，送進去的是 {len(pairs)} 組"
            )
        truncated = sum(1 for n in lengths if n > self.scorer.max_length)
        self.last_truncated = truncated
        self.truncated_pairs += truncated
        self.scored_pairs += len(pairs)

        # sorted 是 stable 排序：同分時維持上游的順序
        order = sorted(range(len(results)), key=lambda i: -scores[i])
        if k is not None:
            order = order[:k]
        out = []
        for rank, i in enumerate(order, start=1):
            result = results[i]
            doc, spans = _chunk_key(result)
            upstream_score = _optional_field(result, "score")
            out.append(
                {
                    "rank": rank,
                    "doc": doc,
                    "spans": [list(span) for span in spans],
                    "tokens": _field(result, "tokens"),
                    "score": scores[i],
                    "upstream_rank": i + 1,
                    "upstream_score": upstream_score,
                }
            )
        return out

    __call__ = retrieve

    def _score(self, pairs: list[Pair]) -> list[float]:
        if not pairs:
            return []
        raw = self.scorer.score(pairs)
        if isinstance(raw, int | float):  # 只有一組時，打分函式可能回傳單一數字
            raw = [raw]
        scores = [float(s) for s in raw]
        if len(scores) != len(pairs):
            raise RerankError(
                f"打分函式回傳 {len(scores)} 個分數，送進去的是 {len(pairs)} 組"
            )
        bad = [i for i, s in enumerate(scores) if math.isnan(s)]
        if bad:
            raise RerankError(f"第 {bad} 組的分數是 NaN，無法排序")
        return scores


def _optional_field(result: Any, name: str) -> Any:
    try:
        value = _field(result, name)
    except KeyError, AttributeError:
        return None
    return None if value is None else float(value)


# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RerankerConfig:
    """reranker 模型的設定。

    - `max_length`：一組（題目，chunk）最多送進模型幾個 token（含特殊 token），超過的部分截掉。
      題目的上限也設成同一個值（FlagReranker 的 `query_max_length`），所以「這一組被截斷」
      等於「這一組不截斷時的 token 數超過 `max_length`」。
    - `batch_size`：一次送進模型幾組。
    - `max_tokens_per_batch`：`max_length × batch_size` 的上限，保護 VRAM。要放寬先重量 VRAM。
    - `device`：例如 `"cuda:0"`、`"cpu"`；`None` 交給 FlagEmbedding 自己選（有 GPU 就用 GPU）。
    - `normalize`：True 時分數經過 sigmoid 變成 0 到 1。不影響排序，預設 False（原始 logit）。
    """

    model_name: str = RERANKER_MODEL
    use_fp16: bool = True
    max_length: int = DEFAULT_RERANK_MAX_LENGTH
    batch_size: int = DEFAULT_RERANK_BATCH_SIZE
    max_tokens_per_batch: int = DEFAULT_RERANK_MAX_TOKENS_PER_BATCH
    device: str | None = None
    normalize: bool = False

    def __post_init__(self) -> None:
        for name in ("max_length", "batch_size", "max_tokens_per_batch"):
            if not _is_positive_int(getattr(self, name)):
                raise ValueError(f"{name} 必須是正整數，收到 {getattr(self, name)!r}")
        if self.max_length > RERANKER_MODEL_MAX_LENGTH:
            raise ValueError(
                f"max_length={self.max_length} 超過模型的上限 {RERANKER_MODEL_MAX_LENGTH}"
            )
        tokens = self.max_length * self.batch_size
        if tokens > self.max_tokens_per_batch:
            raise ValueError(
                f"max_length × batch_size = {self.max_length} × {self.batch_size} = {tokens}，"
                f"超過 max_tokens_per_batch={self.max_tokens_per_batch}（VRAM 上限，見 T16 實測）"
            )


class BgeReranker:
    """用 FlagEmbedding 的 `FlagReranker` 打分（cross-encoder），實作 `Scorer`。

    模型在第一次用到時才載入。測試可以用 `model=` 傳入假的模型物件，它要有
    `compute_score(pairs, batch_size=, max_length=, normalize=)` 與 `tokenizer`
    （可呼叫，`tokenizer(queries, passages, ...)` 回傳含 `input_ids` 的 dict）。
    """

    def __init__(
        self, config: RerankerConfig | None = None, *, model: Any = None
    ) -> None:
        self.config = config or RerankerConfig()
        self._model = model

    @property
    def max_length(self) -> int:
        return self.config.max_length

    @property
    def model(self) -> Any:
        if self._model is None:
            try:
                from FlagEmbedding import FlagReranker
            except ImportError as e:
                raise RerankError(
                    "需要 FlagEmbedding（本機執行，在 dependency group「model」）："
                    "uv run --group model ..."
                ) from e
            cfg = self.config
            self._model = FlagReranker(
                cfg.model_name,
                use_fp16=cfg.use_fp16,
                devices=cfg.device,
                batch_size=cfg.batch_size,
                query_max_length=cfg.max_length,
                max_length=cfg.max_length,
                normalize=cfg.normalize,
            )
        return self._model

    def count_tokens(self, pairs: Sequence[Pair]) -> list[int]:
        """每組（題目，chunk）不截斷時的 token 數，含特殊 token，與模型實際看到的長度相同。"""
        if not pairs:
            return []
        encoded = self.model.tokenizer(
            [q for q, _ in pairs],
            [p for _, p in pairs],
            add_special_tokens=True,
            truncation=False,
        )
        return [len(ids) for ids in encoded["input_ids"]]

    def score(self, pairs: Sequence[Pair]) -> list[float]:
        if not pairs:
            return []
        cfg = self.config
        raw = self.model.compute_score(
            [(q, p) for q, p in pairs],
            batch_size=cfg.batch_size,
            max_length=cfg.max_length,
            normalize=cfg.normalize,
        )
        if isinstance(raw, int | float):
            raw = [raw]
        return [float(s) for s in raw]
