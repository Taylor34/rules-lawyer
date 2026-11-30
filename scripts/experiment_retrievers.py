"""T30a 實驗用的檢索器進入點：給 `python -m eval.harness score／sanity／answer` 的 `--retriever`。

用法與參數見 scripts/README.md 的「experiment_retrievers.py」一節。在 repo 根目錄執行：

    uv run --group model python -m eval.harness score eval/dataset/w40k.toml \\
        --retriever scripts.experiment_retrievers:bm25 --retriever-params '{"chunker": "s1"}'

三個函式的簽名相同：`(query, *, chunker="s1", limit=256) -> list[dict]`，回傳 eval.harness 的檢索結果格式，
每次 100 筆（`TOP_K`）。harness 對每一題呼叫一次，所以切塊、索引、模型都在第一次呼叫時建立並快取在記憶體。

- `bm25`：T26 的 `BM25Retriever`，參數是 T21 的選定（`BM25Config()` 的預設值），索引的文字是 chunk 的 `text`
  （前綴加範圍內的原文）。不需要 GPU 與 pgvector，切塊與建索引在記憶體裡做。
- `dense`、`sparse`：T28 的 `PgVectorRetriever`（精確搜尋），查詢用 bge-m3 轉成向量。
  需要 GPU、pgvector，以及先用 `scripts/build_vector_index.py` 建好的索引（一組 chunk 一張表）。
- `chunker`：`s1` 是切塊器 B（T25 的 `chunk_document_structured`，標題樣式讀 corpora/w40k/corpus.toml），
  `f2` 是切塊器 A（T24 的 `chunk_document`）。`limit` 是 token 上限（含前綴）。
  補充組 f2a 就是 `chunker="f2"` 加上較小的 `limit`。
  `s1_noprefix`、`s1_noheading`、`s1_merge` 是 S1 開啟一個消融選項（T32a，
  experiments/2026-11-26-v3/README.md 第 8 節）：不加文件層的前綴、接續的塊不重複標題行、
  合併 datasheet 的相鄰小區段（名單讀 corpus.toml 的 `[chunking] merge_sections`）。
- token 的算法：bge-m3 的 tokenizer，不含特殊 token（experiments/2026-11-24-chunking/README.md 2.1）。
- 文字層：`scripts.text_layers.text_root()`（環境變數 `RULES_LAWYER_TEXT_ROOT`，預設 data/w40k/text）。

依賴方向：scripts → rules_lawyer、eval.harness。模型相關的套件（transformers、FlagEmbedding）在用到時才
import，所以只 import 這個模組（例如 CI 的測試）不需要 dependency group「model」。

測試替換依賴的地方（tests/test_experiment_retrievers.py）：`make_token_counter`、`make_embedder`、
`open_index` 三個模組層級的函式，以及 `reset()` 清掉快取。
"""

from __future__ import annotations

import functools
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
# scripts/ 不是套件：以 `python scripts/build_vector_index.py` 執行時 sys.path[0] 是 scripts/，
# 要把 repo 根目錄加進去才 import 得到 rules_lawyer 以外的 eval、scripts。
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rules_lawyer.ingest import (  # noqa: E402
    Chunk,
    TextLayer,
    chunk_document,
    chunk_document_structured,
    chunk_set_sha256,
    iter_records,
    read_text_layer,
)
from rules_lawyer.ingest.corpus import load_corpus  # noqa: E402
from rules_lawyer.ingest.run import layers_digest  # noqa: E402
from rules_lawyer.retrieval import (  # noqa: E402
    DEFAULT_SCHEMA,
    BM25Retriever,
    EmbeddingConfig,
    PgVectorIndex,
    PgVectorRetriever,
    connect,
)
from scripts.text_layers import text_root  # noqa: E402

CHUNKERS = ("s1", "f2", "s1_noprefix", "s1_noheading", "s1_merge")
# 切塊器 B（S1 與它的消融選項）的 chunker 值
STRUCTURED = ("s1", "s1_noprefix", "s1_noheading", "s1_merge")
DEFAULT_CHUNKER = "s1"
# README 第 3 節控制變因 6
DEFAULT_LIMIT = 256
# 每次檢索回傳的筆數（任務卡：檢索回傳 100 筆）
TOP_K = 100
TOKENIZER = "BAAI/bge-m3"
CORPUS = ROOT / "corpora" / "w40k" / "corpus.toml"

# embedding 的設定：chunk 的 token 數（不含特殊 token）不超過上限 256，加上 CLS、EOS 兩個特殊 token
# 是 258，max_length 512 留了餘裕，被截斷的 chunk 應該是 0（控制變因 10，建索引時檢查）。
# 512 × 32 = 16,384，等於 T16 實測建議的單一 batch 上限（DEFAULT_MAX_TOKENS_PER_BATCH）。
# 查詢與 chunk 用同一個設定。
EMBEDDING = EmbeddingConfig(max_length=512, batch_size=32)

# 索引表的 COMMENT 存建表時的設定，檢索時比對，避免拿錯表或拿到舊的表
INDEX_FORMAT = "rules-lawyer/t30a-vector-index@1"


def check_params(chunker: str, limit: int) -> None:
    if chunker not in CHUNKERS:
        raise ValueError(f"chunker 要是 {'、'.join(CHUNKERS)} 之一，收到 {chunker!r}")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError(f"limit 要是正整數，收到 {limit!r}")


def table_name(chunker: str, limit: int) -> str:
    """一組 chunk 一張 pgvector 表：`chunks_<chunker>_<limit>`，例如 `chunks_s1_256`。"""
    check_params(chunker, limit)
    return f"chunks_{chunker}_{limit}"


# ---------------------------------------------------------------- 可替換的依賴


def make_token_counter() -> Callable[[str], int]:
    """bge-m3 的 tokenizer，不含特殊 token。需要 transformers（dependency group「model」）。"""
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


def make_embedder() -> Any:
    """bge-m3 的 embedder（`rules_lawyer.retrieval.BgeM3Embedder`），設定是 `EMBEDDING`。"""
    from rules_lawyer.retrieval import BgeM3Embedder

    return BgeM3Embedder(EMBEDDING)


def open_index(name: str) -> Any:
    """連上 pgvector，回傳 `PgVectorIndex`（正式的 schema `DEFAULT_SCHEMA`）。連線留到程序結束。"""
    return PgVectorIndex(connect(), name, schema=DEFAULT_SCHEMA)


# ---------------------------------------------------------------- 快取的資源


@functools.cache
def token_counter() -> Callable[[str], int]:
    return make_token_counter()


@functools.cache
def embedder() -> Any:
    return make_embedder()


@functools.cache
def layers() -> tuple[TextLayer, ...]:
    """文字層目錄裡的全部文件，依 `iter_records` 的順序。"""
    root = text_root()
    if not root.is_dir():
        raise FileNotFoundError(f"找不到文字層目錄：{root}")
    return tuple(read_text_layer(root, record["doc"]) for record in iter_records(root))


@functools.cache
def edition_of() -> dict[str, str]:
    """文件 ID → 版次，從文字層紀錄的 `edition` 欄位建出來（T36 的版本過濾用）。"""
    return {layer.doc: layer.record["edition"] for layer in layers()}


@functools.cache
def current_edition() -> str | None:
    """語料設定的現行版（`[corpus] current_edition`）；沒有設定時是 None。"""
    return load_corpus(CORPUS).current_edition


@functools.cache
def heading_pattern() -> str | None:
    return load_corpus(CORPUS).heading_pattern


@functools.cache
def merge_sections() -> tuple[str, ...]:
    """`s1_merge` 合併的 datasheet 段落名單（corpus.toml 的 `[chunking] merge_sections`）。"""
    return load_corpus(CORPUS).merge_sections


def structured_options(chunker: str) -> dict[str, Any]:
    """切塊器 B 的 chunker 值對應的消融選項（`chunk_document_structured` 的關鍵字參數）。"""
    if chunker == "s1_noprefix":
        return {"doc_prefix": False}
    if chunker == "s1_noheading":
        return {"heading_prefix": False}
    if chunker == "s1_merge":
        names = merge_sections()
        if not names:
            raise ValueError(
                f"{CORPUS} 的 [chunking] 沒有 merge_sections，s1_merge 無法切塊"
            )
        return {"merge_sections": names}
    return {}


@dataclass(frozen=True)
class ChunkSet:
    """一組 chunk：切塊器、上限、全部 chunk、超過上限的塊數與 chunk 集合的雜湊。"""

    chunker: str
    limit: int
    chunks: tuple[Chunk, ...]
    over_limit: int
    sha256: str


def make_chunks(
    chunker: str,
    limit: int,
    docs: Sequence[TextLayer],
    count_tokens: Callable[[str], int],
) -> ChunkSet:
    """依 `chunker` 與 `limit` 切 `docs` 的每一份文件，chunk 依文件順序、文件內的順序串起來。"""
    check_params(chunker, limit)
    structured = chunker in STRUCTURED
    pattern = heading_pattern() if structured else None
    options = structured_options(chunker) if structured else {}
    out: list[Chunk] = []
    over = 0
    for layer in docs:
        if structured:
            result = chunk_document_structured(
                layer,
                count_tokens=count_tokens,
                heading_pattern=pattern,
                limit=limit,
                **options,
            )
        else:
            result = chunk_document(layer, count_tokens=count_tokens, limit=limit)
        out.extend(result.chunks)
        over += result.over_limit
    return ChunkSet(chunker, limit, tuple(out), over, chunk_set_sha256(out))


@functools.cache
def chunk_set(chunker: str = DEFAULT_CHUNKER, limit: int = DEFAULT_LIMIT) -> ChunkSet:
    """全部文字層切出來的一組 chunk（快取）。"""
    return make_chunks(chunker, limit, layers(), token_counter())


def text_layers_digest() -> str:
    """文字層的總雜湊（與 ingest 印出的「總雜湊」相同算法，ADR-0001）。"""
    return layers_digest(list(layers()))


def index_meta(chunks: ChunkSet) -> dict[str, Any]:
    """寫進索引表 COMMENT 的設定，檢索時比對。"""
    return {
        "format": INDEX_FORMAT,
        "chunker": chunks.chunker,
        "limit": chunks.limit,
        "chunks": len(chunks.chunks),
        "chunk_set_sha256": chunks.sha256,
        "model": EMBEDDING.model_name,
        "max_length": EMBEDDING.max_length,
    }


def write_index_meta(index: Any, meta: dict[str, Any]) -> None:
    """把 `meta` 以 JSON 寫進索引表的 COMMENT（建完表之後呼叫）。"""
    from psycopg import sql

    with index.conn.transaction(), index.conn.cursor() as cur:
        cur.execute(
            sql.SQL("COMMENT ON TABLE {} IS {}").format(
                sql.Identifier(index.schema, index.name),
                sql.Literal(json.dumps(meta, sort_keys=True)),
            )
        )


def read_index_meta(index: Any) -> dict[str, Any] | None:
    """讀索引表的 COMMENT（`build_vector_index.py` 寫入的 JSON）；沒有就回傳 None。"""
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


def check_index(index: Any, chunker: str, limit: int) -> None:
    """確認索引表存在、是用同一個切塊器、上限與 embedding 設定建的，筆數也對得上。"""
    if not index.exists():
        raise RuntimeError(
            f"索引 {index.schema}.{index.name} 不存在，先跑 "
            f"scripts/build_vector_index.py --chunker {chunker} --limit {limit}"
        )
    meta = read_index_meta(index)
    expected = {
        "format": INDEX_FORMAT,
        "chunker": chunker,
        "limit": limit,
        "model": EMBEDDING.model_name,
        "max_length": EMBEDDING.max_length,
    }
    if meta is None or any(meta.get(k) != v for k, v in expected.items()):
        raise RuntimeError(
            f"索引 {index.schema}.{index.name} 的設定是 {meta}，和這次要用的 {expected} 不同；"
            "用 scripts/build_vector_index.py 重建"
        )
    if index.count() != meta["chunks"]:
        raise RuntimeError(
            f"索引 {index.schema}.{index.name} 有 {index.count()} 筆，設定記的是 {meta['chunks']} 筆"
        )


@functools.cache
def bm25_retriever(chunker: str, limit: int) -> BM25Retriever:
    return BM25Retriever(chunk_set(chunker, limit).chunks, top_k=TOP_K)


@functools.cache
def vector_retriever(mode: str, chunker: str, limit: int) -> PgVectorRetriever:
    index = open_index(table_name(chunker, limit))
    check_index(index, chunker, limit)
    model = embedder()
    if mode == "dense":

        def embed_query(query: str) -> Any:
            return model.encode([query]).dense[0]
    else:

        def embed_query(query: str) -> Any:
            return model.encode([query]).sparse[0]

    return PgVectorRetriever(index, embed_query, mode=mode, top_k=TOP_K)


def reset() -> None:
    """清掉全部快取（測試換掉依賴之後用）。"""
    for cached in (
        token_counter,
        embedder,
        layers,
        edition_of,
        current_edition,
        heading_pattern,
        merge_sections,
        chunk_set,
        bm25_retriever,
        vector_retriever,
    ):
        cached.cache_clear()


# ---------------------------------------------------------------- 進入點


def bm25(
    query: str, *, chunker: str = DEFAULT_CHUNKER, limit: int = DEFAULT_LIMIT
) -> list[dict[str, Any]]:
    """BM25（T26、T21 的參數）檢索 `chunker`／`limit` 切出來的 chunk，回傳前 100 筆。"""
    check_params(chunker, limit)
    return bm25_retriever(chunker, limit)(query)


def dense(
    query: str, *, chunker: str = DEFAULT_CHUNKER, limit: int = DEFAULT_LIMIT
) -> list[dict[str, Any]]:
    """bge-m3 dense，在 pgvector 上以 cosine 精確搜尋，回傳前 100 筆。"""
    check_params(chunker, limit)
    return vector_retriever("dense", chunker, limit)(query)


def sparse(
    query: str, *, chunker: str = DEFAULT_CHUNKER, limit: int = DEFAULT_LIMIT
) -> list[dict[str, Any]]:
    """bge-m3 sparse（lexical weights），在 pgvector 上以內積精確搜尋，回傳前 100 筆（分數大於 0 的）。"""
    check_params(chunker, limit)
    return vector_retriever("sparse", chunker, limit)(query)
