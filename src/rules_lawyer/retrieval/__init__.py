"""retrieval：檢索邏輯（embedding、BM25、hybrid、rerank、版本過濾）。

目前有：

- `embedding.py`：bge-m3 的 dense 與 sparse 向量（`BgeM3Embedder`），以及兩者的打分數學。
- `pgvector.py`：把 chunk 的 dense（`vector`）與 sparse（`sparsevec`）向量存進 pgvector，
  以精確搜尋檢索（`PgVectorIndex`），以及 chunk 檢索器（`PgVectorRetriever`）。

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
from .pgvector import (
    BGE_M3_VOCAB_SIZE,
    DEFAULT_SCHEMA,
    PgVectorError,
    PgVectorHit,
    PgVectorIndex,
    PgVectorRetriever,
    VectorChunk,
    connect,
    connection_settings,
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
    "BGE_M3_VOCAB_SIZE",
    "DEFAULT_SCHEMA",
    "PgVectorError",
    "PgVectorHit",
    "PgVectorIndex",
    "PgVectorRetriever",
    "VectorChunk",
    "connect",
    "connection_settings",
]
