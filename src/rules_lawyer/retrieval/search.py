"""組出可直接查詢的檢索器（T42）：給 MCP server 與其他呼叫端用，不必自己拼各個環節。

檢索設定是 v3 的預設 C8（experiments/2026-11-26-v3/README.md 第 2 節與 5.5 節；Taylor 2026-11-30）：

- 切塊：切塊器 B（S1）、token 上限 256（含前綴），token 用 bge-m3 的 tokenizer 算、不含特殊 token。
- 檢索：BM25（`BM25Config()` 預設值）與 bge-m3 dense（pgvector 精確搜尋）各取 100 筆，
  以 RRF（k 60）融合，同分時向量那一路優先，融合後留 100 筆。
- rerank：bge-reranker-v2-m3 重排融合後的前 100 筆，全部輸出。
- 版本過濾：開啟，只留語料設定 `current_edition` 那一版的文件；每一路在取前 100 筆之前過濾。

這些值和 `scripts/experiment_retrievers.py` 的 `rerank(upstream="hybrid", version_filter=True)` 預設相同，
兩邊用同一組 chunk 與同一張索引表時，結果應該逐筆相同（T42 的 AC6 實測過）。

分兩層：

- `build_searcher`：把已經準備好的 chunk、版次對照表、索引、embedder、打分器組成 `RuleSearcher`。
  不做 I/O，測試用假的 embedder、索引與打分器（tests/retrieval/test_search.py）。
- `load_searcher`：讀語料設定與文字層、切塊、連上 pgvector 並檢查索引表、建立 bge-m3 與 reranker，
  再交給 `build_searcher`。需要 dependency group「model」（transformers、FlagEmbedding）、GPU、
  pgvector 裡已有 `chunks_s1_256`（`scripts/build_vector_index.py` 建的，含 `edition` 欄位）。

檢索器回傳的只有 `rank`、`doc`、`spans`、`tokens`、`score`；`RuleSearcher` 再補上版次
（`chunk_editions` 建的對照表）與 chunk 的文字（`text_lookup`，前綴加範圍內的原文，和建索引的文字相同）。

依賴方向：retrieval 可以 import ingest，不得 import mcp_server（見 CLAUDE.md）。
"""

from __future__ import annotations

import importlib
import json
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..ingest import (
    Chunk,
    TextLayer,
    chunk_document_structured,
    chunk_set_sha256,
    iter_records,
    read_text_layer,
)
from ..ingest.corpus import load_corpus
from ..ingest.run import TEXT_DIR
from .bm25 import BM25Retriever
from .embedding import EmbeddingConfig
from .hybrid import DEFAULT_DEPTH, DEFAULT_RRF_K, HybridRetriever, _chunk_key
from .pgvector import DEFAULT_SCHEMA, PgVectorRetriever, _repo_root
from .rerank import DEFAULT_CANDIDATES, RerankRetriever, Scorer, text_lookup
from .version_filter import check_edition, chunk_editions

# 文字層根目錄的環境變數，與 scripts/text_layers.py 相同；沒設定時用 <data_root>/text
TEXT_ROOT_ENV = "RULES_LAWYER_TEXT_ROOT"
DEFAULT_CORPUS = Path("corpora") / "w40k" / "corpus.toml"
TOKENIZER = "BAAI/bge-m3"
# search() 預設回傳幾筆
DEFAULT_SEARCH_K = 10


@dataclass(frozen=True)
class SearchSettings:
    """檢索設定，預設值就是 C8。

    `embedding` 與建索引時相同（`scripts/experiment_retrievers.py` 的 `EMBEDDING`）：
    max_length 512、batch 32，查詢與 chunk 共用；`load_searcher` 會和索引表記錄的設定比對。
    """

    chunker: str = "s1"
    limit: int = 256
    rrf_k: int | float = DEFAULT_RRF_K
    depth: int = DEFAULT_DEPTH
    fused: int = 100
    candidates: int = DEFAULT_CANDIDATES
    version_filter: bool = True
    embedding: EmbeddingConfig = field(
        default_factory=lambda: EmbeddingConfig(max_length=512, batch_size=32)
    )

    def __post_init__(self) -> None:
        if self.chunker != "s1":
            raise ValueError(f"目前只支援切塊器 s1，收到 {self.chunker!r}")
        for name in ("limit", "depth", "fused", "candidates"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f"{name} 要是正整數，收到 {value!r}")
        if not isinstance(self.version_filter, bool):
            raise ValueError(
                f"version_filter 要是 True 或 False，收到 {self.version_filter!r}"
            )

    @property
    def table(self) -> str:
        """pgvector 的索引表名稱，和 `scripts/experiment_retrievers.table_name` 相同。"""
        return f"chunks_{self.chunker}_{self.limit}"


def tool_max_k() -> int:
    """`search_rules` 宣告的 k 上限（一次最多回傳幾筆）。

    上限只定義在工具那一邊；第一次需要時才讀，import 這個模組時不必先載入 MCP SDK。
    """
    server = importlib.import_module(
        f"{__package__.rpartition('.')[0]}.mcp_server.server"
    )
    return int(server.MAX_K)


class RuleSearcher:
    """C8 的檢索器加上版次與文字的查表。`search(query, k)` 回傳前 `k` 筆，每筆是：

    `{"rank", "doc", "edition", "spans", "tokens", "score", "text"}`

    - `doc`：文件 ID（ADR-0001，例如 `gw:core-rules:11th@2026-06-01`）。
    - `edition`：文件的版次（文字層紀錄的 `edition`）。
    - `spans`：在該文件文字層裡的字元範圍 `[[start, end]]`（左閉右開）。
    - `tokens`：chunk 的 token 數（含前綴）。
    - `score`：rerank 分數，越高越相關。
    - `text`：chunk 的文字（前綴加範圍內的原文）。

    同一個檢索器同時只跑一個查詢（模型推論不保證可以並行），用鎖排隊。
    """

    def __init__(
        self,
        retriever: Callable[[str, int | None], list[dict[str, Any]]],
        chunks: Sequence[Any],
        edition_of: Mapping[str, str],
        *,
        edition: str | None,
        max_k: int,
    ) -> None:
        self.retriever = retriever
        self.text_of = text_lookup(chunks)
        # 每個 chunk（文件 ID 與範圍）→ 版次；查不到版次的文件在這裡就報錯
        self._editions = {
            _chunk_key({"doc": c.doc, "spans": [[c.start, c.end]]}): e
            for c, e in zip(chunks, chunk_editions(chunks, edition_of), strict=True)
        }
        self.edition = edition
        self.max_k = max_k
        self._lock = threading.Lock()

    def search(self, query: str, k: int = DEFAULT_SEARCH_K) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query 要是非空字串")
        if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= self.max_k:
            raise ValueError(f"k 要是 1 到 {self.max_k} 的整數，收到 {k!r}")
        with self._lock:
            results = self.retriever(query, k)
        return [
            {
                "rank": r["rank"],
                "doc": r["doc"],
                "edition": self._editions[_chunk_key(r)],
                "spans": [list(span) for span in r["spans"]],
                "tokens": r["tokens"],
                "score": r["score"],
                "text": self.text_of(r),
            }
            for r in results
        ]

    __call__ = search


def build_searcher(
    chunks: Sequence[Any],
    edition_of: Mapping[str, str],
    *,
    index: Any,
    embedder: Any,
    scorer: Scorer,
    current_edition: str | None,
    settings: SearchSettings | None = None,
) -> RuleSearcher:
    """把各環節組成 C8：BM25 與 dense → RRF → rerank，版本過濾依 `settings.version_filter`。

    - `chunks`：建索引用的那一組 chunk（`doc`、`start`、`end`、`tokens`、`text`），BM25 直接建在上面，
      rerank 與回傳的文字也從這裡查。必須和 `index` 是同一組，否則查文字時會 `KeyError`。
    - `edition_of`：文件 ID → 版次。
    - `index`：`PgVectorIndex`（或有同樣 `search`、`editions` 的物件）。
    - `embedder`：有 `encode([query]).dense[0]` 的物件，例如 `BgeM3Embedder`。
    - `scorer`：`Scorer`，例如 `BgeReranker()`。
    - `current_edition`：版本過濾開啟時要留的版次（語料設定的 `current_edition`）。
    """
    settings = settings or SearchSettings()
    chunks = list(chunks)
    edition: str | None = None
    if settings.version_filter:
        if current_edition is None:
            raise ValueError("版本過濾開啟時要給 current_edition（語料設定沒有設定）")
        edition = check_edition(current_edition)

    lexical = BM25Retriever(
        chunks,
        top_k=settings.depth,
        edition=edition,
        edition_of=None if edition is None else edition_of,
    )

    def embed_query(query: str) -> Any:
        return embedder.encode([query]).dense[0]

    vector = PgVectorRetriever(
        index, embed_query, mode="dense", top_k=settings.depth, edition=edition
    )
    hybrid = HybridRetriever(
        lexical,
        vector,
        k=settings.rrf_k,
        depth=settings.depth,
        top_k=settings.fused,
        priority="vector",
    )
    rerank = RerankRetriever(
        hybrid, text_lookup(chunks), scorer, candidates=settings.candidates
    )
    return RuleSearcher(
        rerank,
        chunks,
        edition_of,
        edition=edition,
        # 設定的筆數再大，也不超過 search_rules 宣告的上限
        max_k=min(settings.fused, settings.candidates, tool_max_k()),
    )


# ---------------------------------------------------------------- 讀真實資料


def bge_m3_token_counter() -> Callable[[str], int]:
    """bge-m3 的 tokenizer，不含特殊 token（和切塊實驗相同）。需要 transformers（group「model」）。"""
    try:
        from transformers import AutoTokenizer
    except ImportError as e:  # pragma: no cover - 只在沒有 model group 時發生
        raise RuntimeError(
            "需要 transformers（dependency group「model」）：uv run --group model ..."
        ) from e
    tokenizer = AutoTokenizer.from_pretrained(TOKENIZER)

    def count(text: str) -> int:
        return len(tokenizer(text, add_special_tokens=False)["input_ids"])

    return count


def read_layers(text_root: Path) -> list[TextLayer]:
    """文字層目錄裡的全部文件，依 `iter_records` 的順序（和建索引時相同）。"""
    if not text_root.is_dir():
        raise FileNotFoundError(f"找不到文字層目錄：{text_root}")
    return [read_text_layer(text_root, r["doc"]) for r in iter_records(text_root)]


def make_chunks(
    layers: Sequence[TextLayer],
    count_tokens: Callable[[str], int],
    *,
    heading_pattern: str | None,
    limit: int,
) -> list[Chunk]:
    """切塊器 B（S1）切每一份文件，依文件順序、文件內的順序串起來。"""
    out: list[Chunk] = []
    for layer in layers:
        result = chunk_document_structured(
            layer,
            count_tokens=count_tokens,
            heading_pattern=heading_pattern,
            limit=limit,
        )
        out.extend(result.chunks)
    return out


def read_index_meta(index: Any) -> dict[str, Any] | None:
    """讀索引表的 COMMENT（`scripts/build_vector_index.py` 寫入的 JSON）；沒有就回傳 None。"""
    with index.conn.cursor() as cur:
        cur.execute(
            "SELECT obj_description(to_regclass(%s), 'pg_class')",
            (f"{index.schema}.{index.name}",),
        )
        row = cur.fetchone()
    index.conn.commit()
    if row is None or row[0] is None:
        return None
    return json.loads(row[0])


def check_index(
    index: Any,
    meta: Mapping[str, Any] | None,
    chunks: Sequence[Chunk],
    settings: SearchSettings,
) -> None:
    """確認索引表就是用這組 chunk 與這個 embedding 設定建的：chunk 集合的雜湊、筆數、模型、max_length。"""
    if not index.exists():
        raise RuntimeError(
            f"索引 {index.schema}.{index.name} 不存在，先跑 "
            f"scripts/build_vector_index.py --chunker {settings.chunker} --limit {settings.limit}"
        )
    expected = {
        "chunker": settings.chunker,
        "limit": settings.limit,
        "chunks": len(chunks),
        "chunk_set_sha256": chunk_set_sha256(chunks),
        "model": settings.embedding.model_name,
        "max_length": settings.embedding.max_length,
    }
    if meta is None or any(meta.get(k) != v for k, v in expected.items()):
        got = None if meta is None else {k: meta.get(k) for k in expected}
        raise RuntimeError(
            f"索引 {index.schema}.{index.name} 的設定是 {got}，和這次切出來的 {expected} 不同；"
            "文字層或切塊變了，用 scripts/build_vector_index.py 重建"
        )
    if index.count() != len(chunks):
        raise RuntimeError(
            f"索引 {index.schema}.{index.name} 有 {index.count()} 筆，這次切出 {len(chunks)} 筆"
        )


def default_text_root(data_root: str) -> Path:
    """`RULES_LAWYER_TEXT_ROOT` 有設定就用它，否則是 `<repo 根目錄>/<data_root>/text`。"""
    value = os.environ.get(TEXT_ROOT_ENV)
    if value:
        return Path(value)
    return _repo_root() / data_root / TEXT_DIR


def load_searcher(
    corpus_path: Path | None = None,
    *,
    text_root: Path | None = None,
    settings: SearchSettings | None = None,
    schema: str = DEFAULT_SCHEMA,
) -> RuleSearcher:
    """讀真實資料組出 C8 的 `RuleSearcher`（慢：切全部文件、連 pgvector；模型在第一次查詢時載入）。

    - `corpus_path`：語料設定，預設 `<repo 根目錄>/corpora/w40k/corpus.toml`。
    - `text_root`：文字層根目錄，預設見 `default_text_root`。
    """
    from .embedding import BgeM3Embedder
    from .pgvector import PgVectorIndex, connect
    from .rerank import BgeReranker

    settings = settings or SearchSettings()
    corpus_path = corpus_path or _repo_root() / DEFAULT_CORPUS
    corpus = load_corpus(corpus_path)
    root = text_root or default_text_root(corpus.data_root)

    layers = read_layers(root)
    edition_of = {layer.doc: layer.record["edition"] for layer in layers}
    chunks = make_chunks(
        layers,
        bge_m3_token_counter(),
        heading_pattern=corpus.heading_pattern,
        limit=settings.limit,
    )
    index = PgVectorIndex(connect(), settings.table, schema=schema)
    check_index(index, read_index_meta(index), chunks, settings)
    return build_searcher(
        chunks,
        edition_of,
        index=index,
        embedder=BgeM3Embedder(settings.embedding),
        scorer=BgeReranker(),
        current_edition=corpus.current_edition,
        settings=settings,
    )
