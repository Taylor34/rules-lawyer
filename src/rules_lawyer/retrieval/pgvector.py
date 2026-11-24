"""pgvector：把 chunk 的 dense 與 sparse 向量存進 PostgreSQL，以精確搜尋取回前 k 筆。

- dense 用 `vector(維度)`，以 cosine 距離（`<=>`）排序，分數是 `1 - 距離`，也就是 cosine。
- sparse 用 `sparsevec(維度)`，以內積（`<#>`，pgvector 回傳的是內積的負值）排序，分數是內積。
  只回傳分數大於 0 的 chunk（和查詢沒有共同 token 的 chunk 不回傳），與 BM25 的作法相同。
- 精確搜尋：這個模組不建近似索引（HNSW、IVFFlat），查詢一律掃過整張表，結果和 numpy 的
  暴力 top-k 相同（T28 以 tests/golden/ 驗收）。語料只有數千 chunk，精確搜尋就夠
  （docs/rag-concepts.md 的「⑤ 索引與儲存」）。
- 同分時依 chunk 建索引時的順序（`idx`，從 0 起算）由小到大，結果可以重現。

資料表（一個索引一張表，`<schema>.<name>`）：

| 欄位 | 型別 | 內容 |
|---|---|---|
| `idx` | `integer` 主鍵 | chunk 在建索引時的順序，從 0 起算 |
| `doc` | `text` | 文件 ID |
| `span_start`、`span_end` | `integer` | chunk 在文字層的範圍 `[start, end)` |
| `tokens` | `integer` | chunk 放進 prompt 的 token 數 |
| `dense` | `vector(維度)` | dense 向量；沒有給 dense 時整欄是 NULL |
| `sparse` | `sparsevec(維度)` | sparse 向量；沒有給 sparse 時整欄是 NULL |

不存 chunk 的文字：檢索與計分只需要位置與 token 數，語料原文留在 data/ 的文字層。

建索引（`PgVectorIndex.build`）在一個 transaction 裡先 DROP 再 CREATE 這張表，然後寫入全部
chunk：同一批資料重建幾次，結果都相同；中途失敗時 rollback，舊的表保持原狀。

sparse 的 token id 從 0 起算（tokenizer 的 id），pgvector 的 `sparsevec` 文字格式的索引從 1
起算，所以寫入與查詢時都把 id 加 1。維度預設是 bge-m3 的詞彙量（`BGE_M3_VOCAB_SIZE`）。

連線設定從環境變數讀，沒有設定的再從 repo 根目錄的 `.env` 讀（`connection_settings`）：
`POSTGRES_USER`、`POSTGRES_DB`、`POSTGRES_PASSWORD`、`PGVECTOR_PORT`，主機固定 127.0.0.1
（docker-compose.yml 只綁這個位址），可以用 `PGVECTOR_HOST` 改。密碼不寫進程式與 log。

用法：

    from rules_lawyer.retrieval import PgVectorIndex, PgVectorRetriever, connect

    with connect() as conn:
        index = PgVectorIndex(conn, "chunks_b")
        index.build(chunks, dense=dense_vecs, sparse=sparse_vecs)
        index.search_dense(query_vec, k=10)         # [PgVectorHit, …]，依分數由高到低

        retriever = PgVectorRetriever(index, embed_query, mode="dense", top_k=100)
        retriever("query text")                     # eval.harness 的檢索結果格式
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
import psycopg
from psycopg import sql

# 正式索引用的 schema。測試要用自己的 schema，不讀寫這裡（T28 AC7）。
DEFAULT_SCHEMA = "rules_lawyer"
# bge-m3（XLM-RoBERTa tokenizer）的詞彙量，sparse 向量的維度
BGE_M3_VOCAB_SIZE = 250_002
# pgvector 0.8 的上限：vector 最多 16,000 維；sparsevec 最多 1,000,000,000 維、16,000 個非零值
MAX_DENSE_DIM = 16_000
MAX_SPARSE_DIM = 1_000_000_000
MAX_SPARSE_NNZ = 16_000
# 連線逾時（秒）：服務沒啟動時很快失敗，測試才能很快跳過
DEFAULT_CONNECT_TIMEOUT = 3

# schema 與表名只接受小寫英數與底線，避免大小寫與引號的歧義
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

# PgVectorRetriever 預設回傳的筆數，和 BM25 檢索器（T26）相同：harness 的固定 token 預算
# 需要「足夠多筆」，100 筆在 chunk 數百 token 時遠超過最大的預算（2,048 token）。
DEFAULT_TOP_K = 100

type Mode = Literal["dense", "sparse"]
MODES: tuple[Mode, ...] = ("dense", "sparse")


class PgVectorError(RuntimeError):
    """索引不存在、缺少要查的向量欄位等，和輸入格式無關的錯誤。"""


class VectorChunk(Protocol):
    """建索引需要的 chunk 欄位，ingest 的 `Chunk` 符合這個形狀。

    - `doc`：文件 ID。
    - `start`、`end`：chunk 在文字層的範圍 `[start, end)`。
    - `tokens`：chunk 放進 prompt 的 token 數。
    """

    doc: str
    start: int
    end: int
    tokens: int


# ---------------------------------------------------------------- 連線


def _repo_root() -> Path:
    # src/rules_lawyer/retrieval/pgvector.py → repo 根目錄
    return Path(__file__).resolve().parents[3]


def read_dotenv(path: Path) -> dict[str, str]:
    """讀 `.env`：每行 `KEY=VALUE`，略過空行與 `#` 開頭的行，去掉值外圍的一組引號。

    只支援 docker compose 的 `.env` 常用寫法，不展開變數、不處理跨行的值。檔案不存在時回傳空的 dict。
    """
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def connection_settings(
    env: Mapping[str, str] | None = None, dotenv: Path | None = None
) -> dict[str, Any]:
    """psycopg 的連線參數。環境變數優先，沒有設定的從 `.env`（預設是 repo 根目錄的）補。

    使用者與資料庫的預設值和 docker-compose.yml 相同（`rules_lawyer`）。密碼沒有預設值：
    沒有設定時不帶密碼，連線會被拒絕。
    """
    env = os.environ if env is None else env
    fallback = read_dotenv(dotenv if dotenv is not None else _repo_root() / ".env")

    def get(key: str, default: str | None = None) -> str | None:
        value = env.get(key) or fallback.get(key)
        return value if value else default

    port = get("PGVECTOR_PORT", "5432")
    settings: dict[str, Any] = {
        "host": get("PGVECTOR_HOST", "127.0.0.1"),
        "port": int(port),
        "user": get("POSTGRES_USER", "rules_lawyer"),
        "dbname": get("POSTGRES_DB", "rules_lawyer"),
        "connect_timeout": DEFAULT_CONNECT_TIMEOUT,
    }
    password = get("POSTGRES_PASSWORD")
    if password:
        settings["password"] = password
    return settings


def connect(
    env: Mapping[str, str] | None = None, dotenv: Path | None = None
) -> psycopg.Connection:
    """依 `connection_settings` 連上 pgvector。呼叫端負責關閉（可以用 `with`）。"""
    return psycopg.connect(**connection_settings(env, dotenv))


# ---------------------------------------------------------------- 向量的文字格式


def _check_identifier(value: str, what: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.match(value):
        raise ValueError(
            f"{what} 只能用小寫英文字母、數字與底線，以字母或底線開頭，最多 63 字，收到 {value!r}"
        )
    return value


def _finite(x: float, what: str) -> float:
    if not math.isfinite(x):
        raise ValueError(f"{what} 不能有 NaN 或無限大")
    return x


def dense_literal(vec: Sequence[float] | np.ndarray) -> str:
    """dense 向量轉成 pgvector `vector` 的文字格式 `[x1,x2,…]`。

    以 Python float 的 `repr` 輸出，數值不會在轉換時損失（pgvector 再存成 float32）。
    """
    arr = np.asarray(vec, dtype=np.float64)
    if arr.ndim != 1 or arr.size == 0:
        raise ValueError(f"dense 向量要是非空的一維陣列，收到形狀 {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("dense 向量不能有 NaN 或無限大")
    if not np.any(arr):
        # cosine 對零向量沒有定義，pgvector 會算出 NaN，排序會出錯
        raise ValueError("dense 向量不能全是 0（cosine 沒有定義）")
    return "[" + ",".join(repr(float(x)) for x in arr) + "]"


def sparse_literal(weights: Mapping[Any, Any], dim: int) -> str:
    """sparse 向量（token id → 權重）轉成 pgvector `sparsevec` 的文字格式 `{i:w,…}/維度`。

    - 鍵可以是 int 或數字字串（FlagEmbedding 的 lexical weights 是字串），從 0 起算，要小於 `dim`。
    - 文字格式的索引從 1 起算，所以輸出的索引是 token id 加 1。
    - 權重是 0 的項目略過（sparsevec 不存 0）。可以是空的：查詢時沒有任何 token 就是空向量。
    """
    items: dict[int, float] = {}
    for key, value in weights.items():
        token = int(key)
        if str(token) != str(key).strip():
            raise ValueError(f"sparse 向量的鍵要是整數，收到 {key!r}")
        if not 0 <= token < dim:
            raise ValueError(
                f"sparse 向量的 token id 要介於 0 與 {dim - 1}，收到 {token}"
            )
        if token in items:
            raise ValueError(f"sparse 向量的 token id 重複：{token}")
        weight = _finite(float(value), "sparse 向量的權重")
        if weight != 0:
            items[token] = weight
    if len(items) > MAX_SPARSE_NNZ:
        raise ValueError(
            f"sparse 向量最多 {MAX_SPARSE_NNZ} 個非零值（pgvector 的上限），收到 {len(items)}"
        )
    body = ",".join(f"{t + 1}:{items[t]!r}" for t in sorted(items))
    return "{" + body + "}/" + str(dim)


# ---------------------------------------------------------------- 索引


@dataclass(frozen=True, slots=True)
class PgVectorHit:
    """一筆檢索結果：chunk 的位置與分數（dense 是 cosine，sparse 是內積）。"""

    idx: int
    doc: str
    start: int
    end: int
    tokens: int
    score: float


def _check_k(k: int | None) -> None:
    if k is not None and (not isinstance(k, int) or isinstance(k, bool) or k < 0):
        raise ValueError(f"k 必須是非負整數或 None，收到 {k!r}")


class PgVectorIndex:
    """`<schema>.<name>` 這張表上的 chunk 向量索引。

    `conn` 由呼叫端建立與關閉。這個類別不改連線的 autocommit 設定：寫入包在
    `conn.transaction()` 裡，查詢結束後如果是這裡開的 transaction 就 commit，不留下閒置的 transaction。
    """

    def __init__(
        self,
        conn: psycopg.Connection,
        name: str = "chunks",
        *,
        schema: str = DEFAULT_SCHEMA,
    ) -> None:
        self.conn = conn
        self.name = _check_identifier(name, "索引名稱")
        self.schema = _check_identifier(schema, "schema 名稱")
        self._table = sql.Identifier(self.schema, self.name)

    # -- 建索引

    def build(
        self,
        chunks: Iterable[VectorChunk],
        dense: Sequence[Sequence[float]] | np.ndarray | None = None,
        sparse: Sequence[Mapping[Any, Any]] | None = None,
        *,
        sparse_dim: int = BGE_M3_VOCAB_SIZE,
    ) -> int:
        """重建這張表：DROP 再 CREATE，寫入每個 chunk 與它的向量，回傳寫入的筆數。

        - `dense`：每個 chunk 一個向量（形狀 `(n, 維度)`），維度由資料決定。
        - `sparse`：每個 chunk 一個 token id → 權重的 dict，維度是 `sparse_dim`。
        - 至少要給一種。給了的那種要和 chunk 一樣多。
        - 整個過程在一個 transaction 裡，任何一步失敗都 rollback，原本的表不受影響。
        """
        chunks = list(chunks)
        n = len(chunks)
        if dense is None and sparse is None:
            raise ValueError("dense 與 sparse 至少要給一種")

        dense_rows: list[str] | None = None
        dense_dim: int | None = None
        if dense is not None:
            arr = np.asarray(dense, dtype=np.float64)
            if arr.ndim != 2 or arr.shape[0] != n:
                raise ValueError(
                    f"dense 的形狀要是 ({n}, 維度)，和 chunk 一樣多，收到 {arr.shape}"
                )
            dense_dim = int(arr.shape[1])
            if not 1 <= dense_dim <= MAX_DENSE_DIM:
                raise ValueError(
                    f"dense 的維度要介於 1 與 {MAX_DENSE_DIM}，收到 {dense_dim}"
                )
            dense_rows = [dense_literal(row) for row in arr]

        sparse_rows: list[str] | None = None
        if sparse is not None:
            if (
                not isinstance(sparse_dim, int)
                or isinstance(sparse_dim, bool)
                or not 1 <= sparse_dim <= MAX_SPARSE_DIM
            ):
                raise ValueError(
                    f"sparse_dim 要是介於 1 與 {MAX_SPARSE_DIM} 的整數，收到 {sparse_dim!r}"
                )
            sparse = list(sparse)
            if len(sparse) != n:
                raise ValueError(
                    f"sparse 要和 chunk 一樣多（{n} 個），收到 {len(sparse)} 個"
                )
            sparse_rows = [sparse_literal(w, sparse_dim) for w in sparse]

        rows = []
        for i, chunk in enumerate(chunks):
            start, end, tokens = int(chunk.start), int(chunk.end), int(chunk.tokens)
            if not isinstance(chunk.doc, str) or not chunk.doc:
                raise ValueError(f"第 {i} 個 chunk 的 doc 要是非空字串")
            if not 0 <= start < end:
                raise ValueError(f"第 {i} 個 chunk 的範圍不合法：[{start}, {end})")
            if tokens < 0:
                raise ValueError(f"第 {i} 個 chunk 的 tokens 不能是負數")
            rows.append(
                (
                    i,
                    chunk.doc,
                    start,
                    end,
                    tokens,
                    dense_rows[i] if dense_rows is not None else None,
                    sparse_rows[i] if sparse_rows is not None else None,
                )
            )

        dense_type = (
            sql.SQL("vector({})").format(sql.Literal(dense_dim))
            if dense_dim is not None
            else sql.SQL("vector")
        )
        sparse_type = sql.SQL("sparsevec({})").format(sql.Literal(sparse_dim))
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                    sql.Identifier(self.schema)
                )
            )
            cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(self._table))
            cur.execute(
                sql.SQL(
                    "CREATE TABLE {} ("
                    " idx integer PRIMARY KEY,"
                    " doc text NOT NULL,"
                    " span_start integer NOT NULL,"
                    " span_end integer NOT NULL,"
                    " tokens integer NOT NULL,"
                    " dense {},"
                    " sparse {})"
                ).format(self._table, dense_type, sparse_type)
            )
            if rows:
                cur.executemany(
                    sql.SQL(
                        "INSERT INTO {} (idx, doc, span_start, span_end, tokens, dense, sparse)"
                        " VALUES (%s, %s, %s, %s, %s, %s::vector, %s::sparsevec)"
                    ).format(self._table),
                    rows,
                )
        return n

    # -- 讀取

    def exists(self) -> bool:
        """這張表是否存在。"""
        with self._read() as cur:
            cur.execute(
                "SELECT to_regclass(%s) IS NOT NULL",
                (f"{self.schema}.{self.name}",),
            )
            return bool(cur.fetchone()[0])

    def count(self) -> int:
        """表裡的 chunk 數。表不存在時丟出 `PgVectorError`。"""
        self._require()
        with self._read() as cur:
            cur.execute(sql.SQL("SELECT count(*) FROM {}").format(self._table))
            return int(cur.fetchone()[0])

    __len__ = count

    def search_dense(
        self, query: Sequence[float] | np.ndarray, k: int | None = None
    ) -> list[PgVectorHit]:
        """以 cosine 精確搜尋，依分數由高到低、同分依 `idx` 由小到大，最多 `k` 筆（None 表示全部）。

        沒有 dense 向量的 chunk 不參與。
        """
        _check_k(k)
        literal = dense_literal(query)
        self._require()
        dim = self._dense_dim()
        if dim is not None and dim != len(np.asarray(query).reshape(-1)):
            raise ValueError(
                f"查詢向量是 {len(np.asarray(query).reshape(-1))} 維，索引是 {dim} 維"
            )
        query_sql = sql.SQL(
            "SELECT idx, doc, span_start, span_end, tokens, 1 - (dense <=> q.v) AS score"
            " FROM {}, (SELECT %s::vector AS v) AS q"
            " WHERE dense IS NOT NULL"
            " ORDER BY dense <=> q.v, idx"
        ).format(self._table)
        return self._search(query_sql, literal, k)

    def search_sparse(
        self, query: Mapping[Any, Any], k: int | None = None
    ) -> list[PgVectorHit]:
        """以內積精確搜尋，只回傳分數大於 0 的 chunk；依分數由高到低、同分依 `idx` 由小到大。

        沒有 sparse 向量的 chunk 不參與。查詢是空的（沒有任何 token）時回傳空的結果。
        """
        _check_k(k)
        self._require()
        dim = self._sparse_dim()
        literal = sparse_literal(query, dim)
        # <#> 是內積的負值：分數大於 0 等於 <#> 小於 0
        query_sql = sql.SQL(
            "SELECT idx, doc, span_start, span_end, tokens, -(sparse <#> q.v) AS score"
            " FROM {}, (SELECT %s::sparsevec AS v) AS q"
            " WHERE sparse IS NOT NULL AND (sparse <#> q.v) < 0"
            " ORDER BY sparse <#> q.v, idx"
        ).format(self._table)
        return self._search(query_sql, literal, k)

    def search(self, mode: Mode, query: Any, k: int | None = None) -> list[PgVectorHit]:
        """依 `mode`（`dense` 或 `sparse`）呼叫 `search_dense` 或 `search_sparse`。"""
        if mode == "dense":
            return self.search_dense(query, k)
        if mode == "sparse":
            return self.search_sparse(query, k)
        raise ValueError(f"mode 要是 {', '.join(MODES)} 之一，收到 {mode!r}")

    # -- 內部

    def _search(
        self, query_sql: sql.Composed, literal: str, k: int | None
    ) -> list[PgVectorHit]:
        if k == 0:
            return []
        if k is not None:
            query_sql = query_sql + sql.SQL(" LIMIT {}").format(sql.Literal(k))
        with self._read() as cur:
            cur.execute(query_sql, (literal,))
            return [
                PgVectorHit(int(i), doc, int(s), int(e), int(t), float(score))
                for i, doc, s, e, t, score in cur.fetchall()
            ]

    def _require(self) -> None:
        if not self.exists():
            raise PgVectorError(
                f"索引 {self.schema}.{self.name} 不存在，先呼叫 build 建立"
            )

    def _column_dim(self, column: str) -> int | None:
        # vector(n)、sparsevec(n) 的維度存在 atttypmod；沒有指定維度時是 -1
        with self._read() as cur:
            cur.execute(
                "SELECT atttypmod FROM pg_attribute"
                " WHERE attrelid = to_regclass(%s) AND attname = %s AND NOT attisdropped",
                (f"{self.schema}.{self.name}", column),
            )
            row = cur.fetchone()
        if row is None or row[0] is None or row[0] < 0:
            return None
        return int(row[0])

    def _dense_dim(self) -> int | None:
        return self._column_dim("dense")

    def _sparse_dim(self) -> int:
        dim = self._column_dim("sparse")
        if dim is None:
            raise PgVectorError(
                f"索引 {self.schema}.{self.name} 沒有 sparse 欄位的維度"
            )
        return dim

    def _read(self) -> _ReadCursor:
        return _ReadCursor(self.conn)


class _ReadCursor:
    """查詢用的 cursor。連線原本不在 transaction 裡時，查完就 commit，不留下閒置的 transaction。"""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn
        self._owns = False
        self._cur: psycopg.Cursor | None = None

    def __enter__(self) -> psycopg.Cursor:
        status = self.conn.info.transaction_status
        self._owns = (
            not self.conn.autocommit and status == psycopg.pq.TransactionStatus.IDLE
        )
        self._cur = self.conn.cursor()
        return self._cur

    def __exit__(self, exc_type, exc, tb) -> None:
        assert self._cur is not None
        self._cur.close()
        if self._owns:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()


# ---------------------------------------------------------------- 檢索器


class PgVectorRetriever:
    """以 chunk 為單位的 pgvector 檢索器，輸出 eval.harness 的檢索結果格式。

    每筆結果是 `{"rank", "doc", "spans", "tokens", "score"}`，和 T26 的 BM25 檢索器相同：rank 從 1
    起算、依序不跳號；spans 是 `[[start, end]]`；`score` 是 cosine（dense）或內積（sparse），
    harness 不讀它，留給分析用。

    `embed_query` 把查詢字串轉成向量：dense 模式回傳一維陣列，sparse 模式回傳 token id → 權重。
    用 bge-m3 時可以傳 `lambda q: embedder.encode([q]).dense[0]`（或 `.sparse[0]`）。
    """

    def __init__(
        self,
        index: PgVectorIndex,
        embed_query: Callable[[str], Any],
        *,
        mode: Mode = "dense",
        top_k: int = DEFAULT_TOP_K,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"mode 要是 {', '.join(MODES)} 之一，收到 {mode!r}")
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0:
            raise ValueError(f"top_k 必須是正整數，收到 {top_k!r}")
        self.index = index
        self.embed_query = embed_query
        self.mode = mode
        self.top_k = top_k

    def retrieve(self, query: str, k: int | None = None) -> list[dict[str, Any]]:
        """前 `k` 筆（預設 `top_k`）。sparse 模式只回傳分數大於 0 的 chunk，筆數可能少於 k。"""
        hits = self.index.search(
            self.mode, self.embed_query(query), self.top_k if k is None else k
        )
        return [
            {
                "rank": rank,
                "doc": hit.doc,
                "spans": [[hit.start, hit.end]],
                "tokens": hit.tokens,
                "score": hit.score,
            }
            for rank, hit in enumerate(hits, start=1)
        ]

    __call__ = retrieve
