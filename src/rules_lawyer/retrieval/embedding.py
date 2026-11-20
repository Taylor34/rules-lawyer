"""embedding：把文字轉成 bge-m3 的 dense 與 sparse 向量，並提供兩者的打分數學。

分兩層：

- 純數學（只用 numpy，CI 可以測）：`normalize_rows`、`cosine_matrix`、`dense_scores`、
  `sparse_dot`、`sparse_scores`、`top_k`、`to_sparse_vector`。
- 模型（需要 FlagEmbedding 與 GPU，只在本機跑）：`BgeM3Embedder`。FlagEmbedding 在第一次
  `encode` 時才 import，所以只用純數學的程式（與 CI）不必安裝它。

向量的格式：

- dense：`numpy.ndarray`，形狀 `(n, 1024)`、dtype float32，每列已正規化成單位向量，
  所以兩個 dense 向量的內積就是 cosine。
- sparse：`SparseVector`，即 `dict[int, float]`，鍵是 tokenizer 的 token id，值是權重
  （bge-m3 的 lexical weights）。一段文字裡同一個 token 出現多次時取最大權重，特殊 token
  （CLS、EOS、PAD、UNK）與權重 ≤ 0 的 token 不收，這兩點由 FlagEmbedding 處理。
  兩個 sparse 向量的分數是共同 token 的權重乘積和（`sparse_dot`），與
  `BGEM3FlagModel.compute_lexical_matching_score` 相同。

上限（VRAM）：一個 batch 的峰值由總 token 數（`max_length × batch_size`）決定，T16 實測建議
不超過 16,384 token（`experiments/2026-11-19-local-inference/README.md`）。`EmbeddingConfig`
在建立時就檢查這一點，超過直接報錯，不在推論時才 OOM。

用法：

    from rules_lawyer.retrieval import BgeM3Embedder, EmbeddingConfig, dense_scores, top_k

    embedder = BgeM3Embedder(EmbeddingConfig(max_length=2048, batch_size=8))
    docs = embedder.encode(doc_texts)
    queries = embedder.encode(query_texts)
    scores = dense_scores(queries.dense, docs.dense)   # (查詢數, 文件數)
    top_k(scores, 10)                                  # 每個查詢的前 10 名文件索引
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import numpy as np

SparseVector = dict[int, float]

# bge-m3 的位置編碼上限是 8,192 token；超過這個值的 max_length 沒有意義。
MODEL_MAX_LENGTH = 8192
# T16 實測：一個 batch 的總 token 數 ≤ 16,384 時，bge-m3 程序增量約 1.7GB，
# 可以和 reranker、本機 LLM（num_ctx 8,192）同時常駐。
DEFAULT_MAX_TOKENS_PER_BATCH = 16_384


class EmbeddingError(RuntimeError):
    """embedding 失敗：模型輸出的格式不對，或缺少需要的套件。"""


@dataclass(frozen=True)
class EmbeddingConfig:
    """embedding 模型的設定。

    - `max_length`：每段文字最多取幾個 token，超過的部分截掉（截斷數見 `EmbeddingResult.truncated`）。
    - `batch_size`：一次送進模型幾段文字。
    - `max_tokens_per_batch`：`max_length × batch_size` 的上限，保護 VRAM。要放寬先重量 VRAM。
    - `device`：例如 `"cuda:0"`、`"cpu"`；`None` 交給 FlagEmbedding 自己選（有 GPU 就用 GPU）。
    """

    model_name: str = "BAAI/bge-m3"
    use_fp16: bool = True
    max_length: int = 2048
    batch_size: int = 8
    max_tokens_per_batch: int = DEFAULT_MAX_TOKENS_PER_BATCH
    device: str | None = None

    def __post_init__(self) -> None:
        for name in ("max_length", "batch_size", "max_tokens_per_batch"):
            value = getattr(self, name)
            # bool 是 int 的子類別，True 不該被當成 1
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} 必須是正整數，收到 {value!r}")
        if self.max_length > MODEL_MAX_LENGTH:
            raise ValueError(
                f"max_length={self.max_length} 超過 bge-m3 的上限 {MODEL_MAX_LENGTH}"
            )
        tokens = self.max_length * self.batch_size
        if tokens > self.max_tokens_per_batch:
            raise ValueError(
                f"max_length × batch_size = {self.max_length} × {self.batch_size} = {tokens}，"
                f"超過 max_tokens_per_batch={self.max_tokens_per_batch}（VRAM 上限，見 T16 實測）"
            )


@dataclass(frozen=True)
class EmbeddingResult:
    """一批文字的 embedding，順序與輸入相同。

    - `dense`：形狀 `(n, d)` 的 float32 陣列，每列是單位向量。
    - `sparse`：長度 n 的 `SparseVector` 清單。
    - `truncated`：超過 `max_length` 而被截斷的輸入索引（由小到大）。
    """

    dense: np.ndarray
    sparse: list[SparseVector]
    truncated: tuple[int, ...] = ()


@runtime_checkable
class Embedder(Protocol):
    """embedding 模型的共同介面。之後換模型或加假 embedder，只要實作這個方法。"""

    def encode(self, texts: Sequence[str]) -> EmbeddingResult: ...


# ---------------------------------------------------------------------------
# 純數學（只用 numpy）
# ---------------------------------------------------------------------------


def normalize_rows(x: np.ndarray) -> np.ndarray:
    """把 `(n, d)` 的每一列除以自己的長度，變成單位向量。全零的列會報錯，不回傳 NaN。"""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 2:
        raise ValueError(f"需要二維陣列 (n, d)，收到形狀 {x.shape}")
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    if np.any(norms == 0):
        rows = np.flatnonzero(norms[:, 0] == 0).tolist()
        raise ValueError(f"第 {rows} 列是零向量，無法正規化")
    return x / norms


def cosine_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """`a`：(m, d)、`b`：(n, d) → (m, n)，第 [i, j] 格是 a[i] 與 b[j] 的 cosine。不要求輸入已正規化。"""
    return normalize_rows(a) @ normalize_rows(b).T


def dense_scores(queries: np.ndarray, docs: np.ndarray) -> np.ndarray:
    """已正規化的 dense 向量的分數矩陣（內積，等於 cosine），形狀 (查詢數, 文件數)，float64。

    bge-m3 的輸出已經是單位向量，直接做內積，不再正規化一次。
    """
    q = np.asarray(queries, dtype=np.float64)
    d = np.asarray(docs, dtype=np.float64)
    if q.ndim != 2 or d.ndim != 2:
        raise ValueError(f"需要二維陣列，收到 {q.shape} 與 {d.shape}")
    if q.shape[1] != d.shape[1]:
        raise ValueError(f"維度不同：查詢 {q.shape[1]}、文件 {d.shape[1]}")
    return q @ d.T


def sparse_dot(a: Mapping[int, float], b: Mapping[int, float]) -> float:
    """兩個 sparse 向量的分數：共同 token 的權重乘積和。沒有共同 token 時是 0.0。"""
    if len(a) > len(b):
        a, b = b, a  # 走訪較短的那一個
    return float(sum(w * b[t] for t, w in a.items() if t in b))


def sparse_scores(
    queries: Sequence[Mapping[int, float]], docs: Sequence[Mapping[int, float]]
) -> np.ndarray:
    """sparse 向量的分數矩陣，形狀 (查詢數, 文件數)，float64。"""
    out = np.zeros((len(queries), len(docs)), dtype=np.float64)
    for i, q in enumerate(queries):
        for j, d in enumerate(docs):
            out[i, j] = sparse_dot(q, d)
    return out


def top_k(scores: np.ndarray, k: int) -> np.ndarray:
    """分數矩陣 (m, n) → (m, min(k, n))，每列是分數由高到低的文件索引。

    同分時索引小的排前面（stable 排序），結果可重現。
    """
    scores = np.asarray(scores)
    if scores.ndim != 2:
        raise ValueError(f"需要二維陣列 (m, n)，收到形狀 {scores.shape}")
    if not isinstance(k, int) or isinstance(k, bool) or k <= 0:
        raise ValueError(f"k 必須是正整數，收到 {k!r}")
    return np.argsort(-scores, axis=1, kind="stable")[:, :k]


def to_sparse_vector(weights: Mapping[Any, Any]) -> SparseVector:
    """把 FlagEmbedding 的 lexical weights（鍵是字串形式的 token id）轉成 `SparseVector`。"""
    out: SparseVector = {}
    for key, value in weights.items():
        try:
            token_id = int(key)
        except (TypeError, ValueError) as e:
            raise EmbeddingError(f"lexical weights 的鍵不是 token id：{key!r}") from e
        out[token_id] = float(value)
    return out


# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


class BgeM3Embedder:
    """用 FlagEmbedding 的 `BGEM3FlagModel` 輸出 dense 與 sparse 向量（不輸出 ColBERT 向量）。

    模型在第一次 `encode` 時才載入。測試可以用 `model=` 傳入假的模型物件，它要有
    `encode(sentences, batch_size=, max_length=, return_dense=, return_sparse=, return_colbert_vecs=)`
    與 `tokenizer`（可呼叫，回傳含 `input_ids` 的 dict）。
    """

    def __init__(
        self, config: EmbeddingConfig | None = None, *, model: Any = None
    ) -> None:
        self.config = config or EmbeddingConfig()
        self._model = model

    @property
    def model(self) -> Any:
        if self._model is None:
            try:
                from FlagEmbedding import BGEM3FlagModel
            except ImportError as e:
                raise EmbeddingError(
                    "需要 FlagEmbedding（本機執行，不在專案依賴裡）："
                    "uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0 ..."
                ) from e
            cfg = self.config
            self._model = BGEM3FlagModel(
                cfg.model_name,
                use_fp16=cfg.use_fp16,
                normalize_embeddings=True,
                devices=cfg.device,
                batch_size=cfg.batch_size,
                query_max_length=cfg.max_length,
                passage_max_length=cfg.max_length,
            )
        return self._model

    def count_tokens(self, texts: Sequence[str]) -> list[int]:
        """每段文字的 token 數（含特殊 token，與模型實際看到的長度相同），不截斷。"""
        encoded = self.model.tokenizer(
            list(texts), add_special_tokens=True, truncation=False
        )
        return [len(ids) for ids in encoded["input_ids"]]

    def encode(self, texts: Sequence[str]) -> EmbeddingResult:
        if isinstance(texts, str):
            raise TypeError("texts 要是字串的序列，不是單一字串")
        texts = list(texts)
        if not texts:
            return EmbeddingResult(dense=np.zeros((0, 0), dtype=np.float32), sparse=[])
        cfg = self.config
        out = self.model.encode(
            texts,
            batch_size=cfg.batch_size,
            max_length=cfg.max_length,
            return_dense=True,
            return_sparse=True,
            return_colbert_vecs=False,
        )
        dense = np.asarray(out["dense_vecs"], dtype=np.float32)
        if dense.ndim == 1:  # 只有一段文字時，FlagEmbedding 可能回傳一維陣列
            dense = dense.reshape(1, -1)
        lexical = out["lexical_weights"]
        if isinstance(lexical, Mapping):
            lexical = [lexical]
        if dense.shape[0] != len(texts) or len(lexical) != len(texts):
            raise EmbeddingError(
                f"模型輸出數量不符：輸入 {len(texts)} 段，dense {dense.shape[0]}、sparse {len(lexical)}"
            )
        truncated = tuple(
            i for i, n in enumerate(self.count_tokens(texts)) if n > cfg.max_length
        )
        return EmbeddingResult(
            dense=dense,
            sparse=[to_sparse_vector(w) for w in lexical],
            truncated=truncated,
        )
