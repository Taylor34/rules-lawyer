"""retrieval：檢索邏輯（embedding、BM25、hybrid、rerank、版本過濾）。

目前有：

- `embedding.py`：bge-m3 的 dense 與 sparse 向量（`BgeM3Embedder`），以及兩者的打分數學。
- `bm25.py`：BM25（包裝 bm25s，T21 的選定）：斷詞、索引（`BM25Index`）與 chunk 檢索器（`BM25Retriever`）。
- `hybrid.py`：hybrid 檢索（T34），以 RRF 融合詞彙與向量兩路的排名（`rrf_fuse`、`HybridRetriever`）。
- `rerank.py`：rerank（T35），把上游檢索器的候選交給 cross-encoder（bge-reranker-v2-m3）重新排序
  （`RerankRetriever`、`BgeReranker`、`text_lookup`）。
- `pgvector.py`：把 chunk 的 dense（`vector`）與 sparse（`sparsevec`）向量存進 pgvector，
  以精確搜尋檢索（`PgVectorIndex`），以及 chunk 檢索器（`PgVectorRetriever`）。

- `version_filter.py`：版本過濾（T36）共用的查表與檢查（`chunk_editions`、`check_edition`）；
  過濾本身寫在各路的檢索器裡，檢索前只留指定版次的 chunk。
- `rule_sections.py`、`heading_lookup.py`、`reference_expansion.py`（T43a，實驗用、預設不開）：
  從文字層認出有條號的條文（`RuleIndex`），標題直查（`inject_headings`）與順著條號展開
  （`expand_references`）。兩者都加在檢索結果之上，不呼叫 LLM。
- `search.py`：組出可直接查詢的檢索器（T42），設定是 v3 的預設 C8（hybrid、rerank、版本過濾全開）：
  `load_searcher` 讀真實資料、`build_searcher` 組裝（測試用假的依賴），回傳 `RuleSearcher`，
  結果補上版次與 chunk 的文字。MCP server 只呼叫這裡。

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
from .heading_lookup import inject_headings, match_headings
from .hybrid import (
    DEFAULT_DEPTH,
    DEFAULT_HYBRID_TOP_K,
    DEFAULT_PRIORITY,
    DEFAULT_RRF_K,
    ROUTES,
    HybridRetriever,
    rrf_fuse,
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
from .reference_expansion import expand_references, find_references
from .rerank import (
    DEFAULT_CANDIDATES,
    DEFAULT_RERANK_BATCH_SIZE,
    DEFAULT_RERANK_MAX_LENGTH,
    DEFAULT_RERANK_MAX_TOKENS_PER_BATCH,
    RERANKER_MODEL,
    BgeReranker,
    RerankerConfig,
    RerankError,
    RerankRetriever,
    Scorer,
    text_lookup,
)
from .rule_sections import RuleIndex, RuleSection, normalize_title, parse_rule_sections
from .search import (
    DEFAULT_SEARCH_K,
    RuleSearcher,
    SearchSettings,
    build_searcher,
    load_searcher,
)
from .version_filter import check_edition, chunk_editions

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
    "DEFAULT_DEPTH",
    "DEFAULT_HYBRID_TOP_K",
    "DEFAULT_PRIORITY",
    "DEFAULT_RRF_K",
    "ROUTES",
    "HybridRetriever",
    "rrf_fuse",
    "DEFAULT_CANDIDATES",
    "DEFAULT_RERANK_BATCH_SIZE",
    "DEFAULT_RERANK_MAX_LENGTH",
    "DEFAULT_RERANK_MAX_TOKENS_PER_BATCH",
    "RERANKER_MODEL",
    "BgeReranker",
    "RerankerConfig",
    "RerankError",
    "RerankRetriever",
    "Scorer",
    "text_lookup",
    "BGE_M3_VOCAB_SIZE",
    "DEFAULT_SCHEMA",
    "PgVectorError",
    "PgVectorHit",
    "PgVectorIndex",
    "PgVectorRetriever",
    "VectorChunk",
    "connect",
    "connection_settings",
    "DEFAULT_SEARCH_K",
    "RuleSearcher",
    "SearchSettings",
    "build_searcher",
    "load_searcher",
    "check_edition",
    "chunk_editions",
    "RuleIndex",
    "RuleSection",
    "normalize_title",
    "parse_rule_sections",
    "inject_headings",
    "match_headings",
    "expand_references",
    "find_references",
]
