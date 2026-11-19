"""retrieval：檢索邏輯（embedding、BM25、hybrid、rerank、版本過濾）。

目前有：

- `embedding.py`：bge-m3 的 dense 與 sparse 向量（`BgeM3Embedder`），以及兩者的打分數學。

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

from .embedding import (
    DEFAULT_MAX_TOKENS_PER_BATCH,
    MODEL_MAX_LENGTH,
    BgeM3Embedder,
    Embedder,
    EmbeddingConfig,
    EmbeddingError,
    EmbeddingResult,
    SparseVector,
    cosine_matrix,
    dense_scores,
    normalize_rows,
    sparse_dot,
    sparse_scores,
    to_sparse_vector,
    top_k,
)

__all__ = [
    "DEFAULT_MAX_TOKENS_PER_BATCH",
    "MODEL_MAX_LENGTH",
    "BgeM3Embedder",
    "Embedder",
    "EmbeddingConfig",
    "EmbeddingError",
    "EmbeddingResult",
    "SparseVector",
    "cosine_matrix",
    "dense_scores",
    "normalize_rows",
    "sparse_dot",
    "sparse_scores",
    "to_sparse_vector",
    "top_k",
]
