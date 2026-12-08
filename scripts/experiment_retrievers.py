"""T30a、T39a 實驗用的檢索器進入點：給 `python -m eval.harness score／sanity／answer` 的 `--retriever`。

用法與參數見 scripts/README.md 的「experiment_retrievers.py」一節。在 repo 根目錄執行：

    uv run --group model python -m eval.harness score eval/dataset/w40k.toml \\
        --retriever scripts.experiment_retrievers:bm25 --retriever-params '{"chunker": "s1"}'

每個函式的簽名是 `(query, *, chunker="s1", limit=256, ...) -> list[dict]`，回傳 eval.harness 的檢索結果
格式，每次 100 筆（`TOP_K`）。harness 對每一題呼叫一次，所以切塊、索引、模型都在第一次呼叫時建立並快取在記憶體。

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
- `hybrid`（T39a）：T34 的 `HybridRetriever`，詞彙那一路是 `bm25`（預設）或 `sparse`（`lexical`），
  向量那一路是 `dense`，以 RRF 融合（`rrf_k` 預設 60、兩路各取 `depth` 預設 100 筆、融合後留 100 筆）。
- `rerank`（T39a）：T35 的 `RerankRetriever` 包在 `dense`（`upstream="dense"`，預設）或 `hybrid`
  （`upstream="hybrid"`）外面，bge-reranker-v2-m3 把上游的前 `candidates`（預設 100）筆全部重排、全部輸出。
- 標題直查與順著條號展開（T43a）：`rerank` 的 `heading_lookup`、`reference_expansion`（預設都是 False），
  加在 rerank 的輸出之上（`rules_lawyer.retrieval.inject_headings`、`expand_references`）。兩個都開時
  先做標題直查，再從它的前 5 名展開。條文的標題樣式與引用樣式是 `RULE_HEADING_PATTERN`、
  `RULE_REFERENCE_PATTERN`；條文索引建在要檢索的那一組 chunk 上（開版本過濾時只用現行版的文件）。
  兩個都是 False 時，回傳的結果和沒有這兩個參數時相同。
- 版本過濾（T36、T39a）：五個進入點都有 `version_filter`（預設 False）。開啟時每一路在取前 k 筆之前
  只留現行版（corpus.toml 的 `current_edition`）文件的 chunk；hybrid 與 rerank 照原本的方式組合。
- 參數的值照 experiments/2026-11-26-v3/README.md 第 2 節，預設值就是那裡的值。
- `chunks`：不是檢索器，是 `python -m eval.harness sanity` 的 `--chunks`（chunk provider）：回傳一份文件
  切出來的 chunk，參數 `chunker`、`limit` 和檢索器相同（用 `--chunks-params` 給）。
- 追蹤紀錄：環境變數 `RULES_LAWYER_TRACE` 指向一個檔案時，`hybrid` 與 `rerank` 每次查詢在檔尾加一行
  JSON（查詢的 sha256、每筆結果在兩路的名次、rerank 的耗時與被截斷的組數），給實驗報表用。
  harness 的評分輸出只留 `rank`、`doc`、`spans`、`tokens`，耗時也不該進評分輸出（T32 第 7 節第 11 項）。
- token 的算法：bge-m3 的 tokenizer，不含特殊 token（experiments/2026-11-24-chunking/README.md 2.1）。
- 文字層：`scripts.text_layers.text_root()`（環境變數 `RULES_LAWYER_TEXT_ROOT`，預設 data/w40k/text）。

依賴方向：scripts → rules_lawyer、eval.harness。模型相關的套件（transformers、FlagEmbedding）在用到時才
import，所以只 import 這個模組（例如 CI 的測試）不需要 dependency group「model」。

測試替換依賴的地方（tests/test_experiment_retrievers.py）：`make_token_counter`、`make_embedder`、
`open_index`、`make_scorer` 四個模組層級的函式，以及 `reset()` 清掉快取。
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import sys
import time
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
    DEFAULT_CANDIDATES,
    DEFAULT_DEPTH,
    DEFAULT_RRF_K,
    DEFAULT_SCHEMA,
    BM25Retriever,
    EmbeddingConfig,
    HybridRetriever,
    PgVectorIndex,
    PgVectorRetriever,
    RerankRetriever,
    RuleIndex,
    Scorer,
    connect,
    expand_references,
    inject_headings,
    parse_rule_sections,
    text_lookup,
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

# v3（T39a）：hybrid 與 rerank 的選項。數值照 experiments/2026-11-26-v3/README.md 第 2 節
LEXICAL_ROUTES = ("bm25", "sparse")
DEFAULT_LEXICAL = "bm25"
UPSTREAMS = ("dense", "hybrid")
DEFAULT_UPSTREAM = "dense"
# 2.2：RRF 的 k 是 60、兩路各取 100 筆；融合後留 TOP_K（100）筆
V3_RRF_K = DEFAULT_RRF_K
V3_DEPTH = DEFAULT_DEPTH
# 2.3：rerank 的候選是上一步的前 100 筆全部，全部輸出
V3_CANDIDATES = DEFAULT_CANDIDATES
# 追蹤紀錄（JSONL）的路徑；沒有設定就不寫
TRACE_ENV = "RULES_LAWYER_TRACE"
TRACE_FORMAT = "rules-lawyer/t39a-trace@1"

# T43a：w40k 11 版規則書的條文標題與條號引用（experiments/2026-12-02-rules-vs-datasheet/README.md）。
# 標題：整行是全大寫的標題（可以有「1. 」這種步驟編號），接空白與「兩位數.兩位數」的條號，
# 行尾可以有 \x08 與空白。和 corpus.toml 的 heading_pattern 相同的字元集，只多容許行尾的空白
# （有 5 個標題行尾多一個空白，切塊器 B 沒有把它們當斷點）。
RULE_HEADING_PATTERN = (
    r"^(?:\d+\. )?(?P<title>[A-Z\[][A-Z0-9 \-\u2011\[\]'\u2019,/&+:!?()]*?)"
    r"\s+(?P<number>\d{2}\.\d{2})[\x08\s]*$"
)
# 引用：內文裡的「兩位數.兩位數」，前面不能緊接數字或小數點，後面不能緊接數字或「小數點加數字」
# （句尾的句點可以，例如「… 02.01.」）
RULE_REFERENCE_PATTERN = r"(?<![\d.])(?P<number>\d{2}\.\d{2})(?!\.?\d)"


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


def make_scorer() -> Scorer:
    """bge-reranker-v2-m3 的打分器（`rules_lawyer.retrieval.BgeReranker`），設定是 T35 的預設值
    （fp16、`max_length` 1,024、batch 16）。模型在第一次打分時才載入，需要 dependency group「model」。"""
    from rules_lawyer.retrieval import BgeReranker

    return BgeReranker()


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
def scorer() -> Scorer:
    return make_scorer()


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


@functools.cache
def chunks_by_doc(
    chunker: str = DEFAULT_CHUNKER, limit: int = DEFAULT_LIMIT
) -> dict[str, tuple[Chunk, ...]]:
    """`chunk_set` 依文件分組（快取），文件內維持切塊的順序。"""
    grouped: dict[str, list[Chunk]] = {}
    for chunk in chunk_set(chunker, limit).chunks:
        grouped.setdefault(chunk.doc, []).append(chunk)
    return {doc: tuple(items) for doc, items in grouped.items()}


def chunks(
    doc_id: str, *, chunker: str = DEFAULT_CHUNKER, limit: int = DEFAULT_LIMIT
) -> tuple[Chunk, ...] | None:
    """chunk provider：給 `python -m eval.harness sanity` 的 `--chunks`。

    回傳 `doc_id` 這份文件用 `chunker`／`limit` 切出來的 chunk（`Chunk` 有 `start`、`end`、`text`，
    `text` 就是 BM25 與 pgvector 索引的文字）；沒有這份文件時回傳 None。參數要和 `--retriever-params`
    的 `chunker`、`limit` 相同，自我檢索的查詢才是檢索器索引的那一組 chunk。
    """
    check_params(chunker, limit)
    return chunks_by_doc(chunker, limit).get(doc_id)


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


def filter_edition(version_filter: bool) -> str | None:
    """版本過濾開啟時要留下的版次（語料設定的現行版）；關閉時是 None。"""
    if not isinstance(version_filter, bool):
        raise ValueError(f"version_filter 要是 true 或 false，收到 {version_filter!r}")
    if not version_filter:
        return None
    edition = current_edition()
    if edition is None:
        raise ValueError(f"{CORPUS} 沒有設定 [corpus] current_edition，無法做版本過濾")
    return edition


@functools.cache
def bm25_retriever(
    chunker: str, limit: int, edition: str | None = None
) -> BM25Retriever:
    """`edition` 不是 None 時開啟版本過濾（T36）：只留那個版次的文件切出來的 chunk。"""
    return BM25Retriever(
        chunk_set(chunker, limit).chunks,
        top_k=TOP_K,
        edition=edition,
        edition_of=None if edition is None else edition_of(),
    )


@functools.cache
def rule_index(chunker: str, limit: int, edition: str | None = None) -> RuleIndex:
    """T43a 的條文索引：`edition` 不是 None 時只用那個版次的文件（和版本過濾一致）。"""
    editions = edition_of()
    sections = []
    for layer in layers():
        if edition is not None and editions[layer.doc] != edition:
            continue
        sections.extend(
            parse_rule_sections(layer.doc, layer.text, RULE_HEADING_PATTERN)
        )
    docs = {s.doc for s in sections}
    members = [c for c in chunk_set(chunker, limit).chunks if c.doc in docs]
    return RuleIndex(sections, members)


@functools.cache
def chunk_texts(chunker: str, limit: int) -> Callable[[Any], str]:
    return text_lookup(chunk_set(chunker, limit).chunks)


@functools.cache
def vector_index(chunker: str, limit: int) -> Any:
    """`chunks_<chunker>_<limit>` 的索引，檢查過設定（同一張表只開一次連線）。"""
    index = open_index(table_name(chunker, limit))
    check_index(index, chunker, limit)
    return index


@functools.cache
def vector_retriever(
    mode: str, chunker: str, limit: int, edition: str | None = None
) -> PgVectorRetriever:
    index = vector_index(chunker, limit)
    model = embedder()
    if mode == "dense":

        def embed_query(query: str) -> Any:
            return model.encode([query]).dense[0]
    else:

        def embed_query(query: str) -> Any:
            return model.encode([query]).sparse[0]

    return PgVectorRetriever(
        index, embed_query, mode=mode, top_k=TOP_K, edition=edition
    )


def lexical_retriever(
    lexical: str, chunker: str, limit: int, edition: str | None
) -> Any:
    """hybrid 的詞彙那一路：`bm25` 或 bge-m3 `sparse`（A4、B4）。"""
    if lexical == "bm25":
        return bm25_retriever(chunker, limit, edition)
    return vector_retriever("sparse", chunker, limit, edition)


@functools.cache
def hybrid_retriever(
    chunker: str,
    limit: int,
    lexical: str,
    edition: str | None,
    rrf_k: int | float,
    depth: int,
) -> HybridRetriever:
    """T34 的 hybrid：詞彙那一路加 dense，RRF 融合，同分時向量那一路優先，融合後留 TOP_K 筆。"""
    return HybridRetriever(
        lexical_retriever(lexical, chunker, limit, edition),
        vector_retriever("dense", chunker, limit, edition),
        k=rrf_k,
        depth=depth,
        top_k=TOP_K,
        priority="vector",
    )


class _Timed:
    """包住上游檢索器：記下最近一次查詢的結果與耗時，給追蹤紀錄用（不改結果）。"""

    def __init__(self, upstream: Any) -> None:
        self.upstream = upstream
        self.last_results: list[Any] = []
        self.last_seconds = 0.0

    def __call__(self, query: str, n: int) -> list[Any]:
        started = time.perf_counter()
        results = list(self.upstream(query, n))
        self.last_seconds = time.perf_counter() - started
        self.last_results = results
        return results


@functools.cache
def rerank_retriever(
    chunker: str,
    limit: int,
    upstream: str,
    lexical: str,
    edition: str | None,
    rrf_k: int | float,
    depth: int,
    candidates: int,
) -> RerankRetriever:
    """T35 的 rerank 包在 `upstream`（dense 或 hybrid）外面；打分的文字是 chunk 的 `text`。"""
    if upstream == "hybrid":
        base: Any = hybrid_retriever(chunker, limit, lexical, edition, rrf_k, depth)
    else:
        base = vector_retriever("dense", chunker, limit, edition)
    return RerankRetriever(
        _Timed(base),
        text_lookup(chunk_set(chunker, limit).chunks),
        scorer(),
        candidates=candidates,
    )


def reset() -> None:
    """清掉全部快取（測試換掉依賴之後用）。"""
    for cached in (
        token_counter,
        embedder,
        scorer,
        layers,
        edition_of,
        current_edition,
        heading_pattern,
        merge_sections,
        chunk_set,
        chunks_by_doc,
        bm25_retriever,
        rule_index,
        chunk_texts,
        vector_index,
        vector_retriever,
        hybrid_retriever,
        rerank_retriever,
    ):
        cached.cache_clear()


# ---------------------------------------------------------------- 追蹤紀錄


def query_sha256(query: str) -> str:
    """追蹤紀錄用查詢的 sha256 對回題目，不寫查詢的原文。"""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def route_ranks(result: Any) -> list[int | None] | None:
    """hybrid 結果的 `ranks`（詞彙、向量兩路的名次）；不是 hybrid 的結果回傳 None。"""
    ranks = result.get("ranks") if isinstance(result, dict) else None
    if ranks is None:
        return None
    return [ranks.get("lexical"), ranks.get("vector")]


def write_trace(record: dict[str, Any]) -> None:
    """環境變數 `RULES_LAWYER_TRACE` 有設定時，把 `record` 以一行 JSON 加在那個檔案的最後。"""
    path = os.environ.get(TRACE_ENV)
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"format": TRACE_FORMAT, **record}, sort_keys=True) + "\n")


# ---------------------------------------------------------------- 參數檢查


def _check_choice(name: str, value: Any, choices: Sequence[str]) -> None:
    if value not in choices:
        raise ValueError(f"{name} 要是 {'、'.join(choices)} 之一，收到 {value!r}")


def _check_positive_int(name: str, value: Any) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} 要是正整數，收到 {value!r}")


def _check_rrf_k(value: Any) -> None:
    if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
        raise ValueError(f"rrf_k 要是非負的數字，收到 {value!r}")


# ---------------------------------------------------------------- 進入點


def bm25(
    query: str,
    *,
    chunker: str = DEFAULT_CHUNKER,
    limit: int = DEFAULT_LIMIT,
    version_filter: bool = False,
) -> list[dict[str, Any]]:
    """BM25（T26、T21 的參數）檢索 `chunker`／`limit` 切出來的 chunk，回傳前 100 筆。

    `version_filter` 為 True 時只留現行版文件的 chunk（取前 100 筆之前過濾，IDF 仍來自完整索引）。
    """
    check_params(chunker, limit)
    return bm25_retriever(chunker, limit, filter_edition(version_filter))(query)


def dense(
    query: str,
    *,
    chunker: str = DEFAULT_CHUNKER,
    limit: int = DEFAULT_LIMIT,
    version_filter: bool = False,
) -> list[dict[str, Any]]:
    """bge-m3 dense，在 pgvector 上以 cosine 精確搜尋，回傳前 100 筆。`version_filter` 同 `bm25`。"""
    check_params(chunker, limit)
    edition = filter_edition(version_filter)
    return vector_retriever("dense", chunker, limit, edition)(query)


def sparse(
    query: str,
    *,
    chunker: str = DEFAULT_CHUNKER,
    limit: int = DEFAULT_LIMIT,
    version_filter: bool = False,
) -> list[dict[str, Any]]:
    """bge-m3 sparse（lexical weights），在 pgvector 上以內積精確搜尋，回傳前 100 筆（分數大於 0 的）。"""
    check_params(chunker, limit)
    edition = filter_edition(version_filter)
    return vector_retriever("sparse", chunker, limit, edition)(query)


def hybrid(
    query: str,
    *,
    chunker: str = DEFAULT_CHUNKER,
    limit: int = DEFAULT_LIMIT,
    lexical: str = DEFAULT_LEXICAL,
    version_filter: bool = False,
    rrf_k: int | float = V3_RRF_K,
    depth: int = V3_DEPTH,
) -> list[dict[str, Any]]:
    """hybrid（T34）：詞彙那一路（`lexical`：`bm25` 或 `sparse`）與 dense 各取 `depth` 筆，
    以 RRF（`rrf_k`）融合，回傳前 100 筆。`version_filter` 開啟時兩路都先過濾再取筆數。"""
    check_params(chunker, limit)
    _check_choice("lexical", lexical, LEXICAL_ROUTES)
    _check_rrf_k(rrf_k)
    _check_positive_int("depth", depth)
    edition = filter_edition(version_filter)
    results = hybrid_retriever(chunker, limit, lexical, edition, rrf_k, depth)(query)
    write_trace(
        {
            "entry": "hybrid",
            "params": {
                "chunker": chunker,
                "limit": limit,
                "lexical": lexical,
                "version_filter": version_filter,
                "rrf_k": rrf_k,
                "depth": depth,
            },
            "query_sha256": query_sha256(query),
            "routes": [route_ranks(r) for r in results],
        }
    )
    return results


def rerank(
    query: str,
    *,
    chunker: str = DEFAULT_CHUNKER,
    limit: int = DEFAULT_LIMIT,
    upstream: str = DEFAULT_UPSTREAM,
    lexical: str | None = None,
    version_filter: bool = False,
    rrf_k: int | float | None = None,
    depth: int | None = None,
    candidates: int = V3_CANDIDATES,
    heading_lookup: bool = False,
    reference_expansion: bool = False,
) -> list[dict[str, Any]]:
    """rerank（T35）：向上游（`upstream`：`dense` 或 `hybrid`）要前 `candidates` 筆，
    bge-reranker-v2-m3 全部打分、依分數重排、全部輸出（同分維持上游的順序）。

    `lexical`、`rrf_k`、`depth` 是 hybrid 的參數，只在 `upstream="hybrid"` 時能給（沒給用
    `hybrid` 的預設值）；`upstream="dense"` 時給了就丟出 `ValueError`，避免以為有作用。

    `heading_lookup`、`reference_expansion`（T43a）：在 rerank 的輸出之上做標題直查、順著條號展開，
    預設都不開；兩個都開時先標題直查、再展開。
    """
    check_params(chunker, limit)
    _check_choice("upstream", upstream, UPSTREAMS)
    _check_positive_int("candidates", candidates)
    if upstream == "dense":
        given = [
            name
            for name, value in (
                ("lexical", lexical),
                ("rrf_k", rrf_k),
                ("depth", depth),
            )
            if value is not None
        ]
        if given:
            raise ValueError(
                f"upstream 是 dense 時不能給 {'、'.join(given)}（那是 hybrid 的參數）"
            )
    lexical = DEFAULT_LEXICAL if lexical is None else lexical
    rrf_k = V3_RRF_K if rrf_k is None else rrf_k
    depth = V3_DEPTH if depth is None else depth
    _check_choice("lexical", lexical, LEXICAL_ROUTES)
    _check_rrf_k(rrf_k)
    _check_positive_int("depth", depth)
    for name, value in (
        ("heading_lookup", heading_lookup),
        ("reference_expansion", reference_expansion),
    ):
        if not isinstance(value, bool):
            raise ValueError(f"{name} 要是 true 或 false，收到 {value!r}")
    edition = filter_edition(version_filter)
    retriever = rerank_retriever(
        chunker, limit, upstream, lexical, edition, rrf_k, depth, candidates
    )
    started = time.perf_counter()
    results = retriever(query)
    total = time.perf_counter() - started
    timed: _Timed = retriever.upstream
    upstream_results = timed.last_results
    params: dict[str, Any] = {
        "chunker": chunker,
        "limit": limit,
        "upstream": upstream,
        "version_filter": version_filter,
        "candidates": candidates,
    }
    if upstream == "hybrid":
        params.update({"lexical": lexical, "rrf_k": rrf_k, "depth": depth})
    reranked = results
    extra: dict[str, Any] = {}
    if heading_lookup or reference_expansion:
        index = rule_index(chunker, limit, edition)
        params.update(
            {
                "heading_lookup": heading_lookup,
                "reference_expansion": reference_expansion,
            }
        )
        if heading_lookup:
            results = inject_headings(query, results, index)
        if reference_expansion:
            results = expand_references(
                results,
                index,
                chunk_texts(chunker, limit),
                reference_pattern=RULE_REFERENCE_PATTERN,
            )
        # 帶入的 chunk：名次、怎麼來的與條號（只有 ID 與數字，沒有文字）
        extra["injected"] = [
            {"rank": r["rank"], "via": r["via"], "rule": r["rule"]}
            for r in results
            if "via" in r
        ]
    write_trace(
        {
            "entry": "rerank",
            "params": params,
            "query_sha256": query_sha256(query),
            # 每筆結果在 hybrid 兩路的名次（上游是 dense 時是 None）與在上游的名次。
            # 這三項是 rerank 本身的輸出，不含 T43a 帶入的 chunk（帶入的記在 injected）
            "routes": [
                route_ranks(upstream_results[r["upstream_rank"] - 1]) for r in reranked
            ],
            "upstream_ranks": [r["upstream_rank"] for r in reranked],
            "pairs": len(reranked),
            "truncated": retriever.last_truncated,
            "upstream_seconds": timed.last_seconds,
            "rerank_seconds": total - timed.last_seconds,
            **extra,
        }
    )
    return results
