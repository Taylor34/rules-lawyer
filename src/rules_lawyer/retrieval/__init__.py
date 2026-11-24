"""retrieval：檢索邏輯（embedding、BM25、hybrid、rerank、版本過濾）。

目前有：

- `embedding.py`：bge-m3 的 dense 與 sparse 向量（`BgeM3Embedder`），以及兩者的打分數學。
- `bm25.py`：BM25（包裝 bm25s，T21 的選定）：斷詞、索引（`BM25Index`）與 chunk 檢索器（`BM25Retriever`）。
- `pgvector.py`：把 chunk 的 dense（`vector`）與 sparse（`sparsevec`）向量存進 pgvector，
  以精確搜尋檢索（`PgVectorIndex`），以及 chunk 檢索器（`PgVectorRetriever`）。

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

from .bm25 import (
    DEFAULT_STOPWORDS,
    DEFAULT_TOKEN_PATTERN,
    DEFAULT_TOP_K,
    BM25Config,
    BM25Index,
    BM25Retriever,
    ChunkLike,
    tokenize,
)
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
    "DEFAULT_STOPWORDS",
    "DEFAULT_TOKEN_PATTERN",
    "DEFAULT_TOP_K",
    "BM25Config",
    "BM25Index",
    "BM25Retriever",
    "ChunkLike",
    "tokenize",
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
