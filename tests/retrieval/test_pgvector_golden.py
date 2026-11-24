"""pgvector 的精確搜尋與 golden 一致、可以重建、能接 eval.harness（T28）。

需要 pgvector 服務（docker compose up -d，docker compose ps 顯示 healthy）。連線設定從環境變數或
repo 根目錄的 .env 讀（`rules_lawyer.retrieval.connection_settings`）。連不上時整個檔案的測試
自動跳過，所以 CI（沒有資料庫）照樣通過。

- dense：tests/golden/cosine_topk.json 的 12 個文件向量與 3 個查詢向量（T16，bge-m3 官方套件）。
- sparse：tests/golden/bge_m3_sparse.json 的 lexical weights 與官方的分數（T27）。
- 每個測試模組在自己的 schema（`test_t28_<隨機>`）裡建表，結束後 DROP SCHEMA … CASCADE，
  不讀寫正式索引用的 schema（`DEFAULT_SCHEMA`）。
- chunk 與 embedding 只有 golden 的向量，或這裡自己寫的假資料，不對應任何語料。
"""

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import psycopg
import pytest

from eval.harness import EvalConfig, evaluate, load_dataset
from eval.harness.scoring import parse_results
from rules_lawyer.retrieval import (
    DEFAULT_SCHEMA,
    PgVectorIndex,
    PgVectorRetriever,
    connect,
)

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
EXAMPLE = (
    Path(__file__).resolve().parents[1] / "eval_harness" / "fixtures" / "example.toml"
)

# 分數的容許誤差，只用來確認分數的意義（cosine、內積）沒有弄錯；排序另外逐筆比對。
# pgvector 以 float32 存向量、計算距離。2026-11-24 實測（pgvector 0.8.7）與 golden 的最大差距：
# - dense：2.6e-4（golden 的分數本身和 float64 重算的 cosine 就差 2.4e-4），用 golden 的 atol（1e-3）。
# - sparse：2.9e-5，和 test_sparse_golden.py 相同用 1e-4。
SPARSE_SCORE_ATOL = 1e-4


@dataclass(frozen=True)
class FakeChunk:
    doc: str
    start: int
    end: int
    tokens: int


def golden_chunks(n: int) -> list[FakeChunk]:
    """golden 的第 i 個文件對應一個假 chunk：文件 ID 帶編號，範圍與 token 數是隨意給的。"""
    return [FakeChunk(f"golden:doc:{i}", 0, 100 + i, 20 + i) for i in range(n)]


# ---------------------------------------------------------------- fixture


@pytest.fixture(scope="module")
def conn():
    try:
        connection = connect()
    except psycopg.OperationalError as exc:
        # 錯誤訊息只留第一行（不含連線參數），避免把設定印進 log
        first = (
            str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        )
        pytest.skip(f"連不上 pgvector（docker compose ps 要顯示 healthy）：{first}")
    with connection:
        yield connection


@pytest.fixture(scope="module")
def schema(conn):
    """這個模組專用的 schema，結束後連同裡面的表一起刪掉。"""
    name = f"test_t28_{uuid.uuid4().hex[:12]}"
    assert name != DEFAULT_SCHEMA
    yield name
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
    conn.commit()


@pytest.fixture(scope="module")
def cosine_golden():
    return json.loads((GOLDEN / "cosine_topk.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def sparse_golden():
    return json.loads((GOLDEN / "bge_m3_sparse.json").read_text(encoding="utf-8"))


def table_indexes(conn, schema: str, table: str) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = %s AND tablename = %s",
            (schema, table),
        )
        rows = [r[0] for r in cur.fetchall()]
    conn.commit()
    return rows


# ---------------------------------------------------------------- dense（AC2）


def test_dense_exact_topk_matches_golden(conn, schema, cosine_golden):
    """12 個 doc_vecs 存進 pgvector，3 個 query_vecs 精確搜尋，前 k 筆的文件與順序和 golden 相同。"""
    g = cosine_golden
    chunks = golden_chunks(len(g["doc_vecs"]))
    index = PgVectorIndex(conn, "golden_dense", schema=schema)
    assert index.build(chunks, dense=g["doc_vecs"]) == 12
    assert index.count() == 12

    # 精確搜尋：表上只有主鍵，沒有 HNSW／IVFFlat 之類的近似索引
    defs = table_indexes(conn, schema, "golden_dense")
    assert len(defs) == 1 and "pkey" in defs[0], defs
    assert not any("hnsw" in d.lower() or "ivfflat" in d.lower() for d in defs)

    k = g["k"]
    for qi, query in enumerate(g["query_vecs"]):
        hits = index.search_dense(query, k=k)
        assert [h.idx for h in hits] == g["topk"][qi], f"第 {qi} 個查詢"
        # 結果對回原本的 chunk
        for h in hits:
            assert h.doc == chunks[h.idx].doc
            assert (h.start, h.end, h.tokens) == (
                chunks[h.idx].start,
                chunks[h.idx].end,
                chunks[h.idx].tokens,
            )
        # 分數是 cosine，和 golden 的分數一致
        np.testing.assert_allclose(
            [h.score for h in hits],
            [g["scores"][qi][i] for i in g["topk"][qi]],
            rtol=0,
            atol=g["atol"],
        )


def test_dense_full_ranking_matches_numpy(conn, schema, cosine_golden):
    """不限筆數時，全部 12 筆的順序和 golden 分數由高到低的順序相同（k 之後的名次也對）。"""
    g = cosine_golden
    index = PgVectorIndex(conn, "golden_dense_full", schema=schema)
    index.build(golden_chunks(len(g["doc_vecs"])), dense=g["doc_vecs"])
    for qi, query in enumerate(g["query_vecs"]):
        scores = np.array(g["scores"][qi])
        expected = list(np.lexsort((np.arange(len(scores)), -scores)))
        assert [h.idx for h in index.search_dense(query)] == expected


# ---------------------------------------------------------------- sparse（AC4）


def test_sparse_matches_golden_positive_scores(conn, schema, sparse_golden):
    """doc_weights 存進 pgvector，query_weights 搜尋：只回傳分數大於 0 的文件，順序和 golden 相同。"""
    g = sparse_golden
    chunks = golden_chunks(len(g["doc_weights"]))
    index = PgVectorIndex(conn, "golden_sparse", schema=schema)
    assert index.build(chunks, sparse=g["doc_weights"]) == 12

    for qi, query in enumerate(g["query_weights"]):
        scores = g["scores"][qi]
        expected = sorted(
            (i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i]
        )
        # golden 裡分數大於 0 的文件之間沒有同分，排序是唯一的
        positive = [scores[i] for i in expected]
        assert len(set(positive)) == len(positive)

        hits = index.search_sparse(query)
        assert [h.idx for h in hits] == expected, f"第 {qi} 個查詢"
        assert all(h.score > 0 for h in hits)
        np.testing.assert_allclose(
            [h.score for h in hits], positive, rtol=0, atol=SPARSE_SCORE_ATOL
        )
        # 限筆數時取前面幾筆
        assert [h.idx for h in index.search_sparse(query, k=2)] == expected[:2]


def test_sparse_empty_query_returns_nothing(conn, schema, sparse_golden):
    index = PgVectorIndex(conn, "golden_sparse_empty", schema=schema)
    index.build(golden_chunks(12), sparse=sparse_golden["doc_weights"])
    assert index.search_sparse({}) == []
    # 和任何文件都沒有共同 token 的查詢
    assert index.search_sparse({249_999: 1.0}) == []


# ---------------------------------------------------------------- 重建（AC3）


def test_rebuild_same_data_twice(conn, schema, cosine_golden, sparse_golden):
    """同一批資料連續建索引兩次：第二次不出錯，筆數與檢索結果都和第一次相同。"""
    chunks = golden_chunks(12)
    dense = cosine_golden["doc_vecs"]
    sparse = sparse_golden["doc_weights"]
    index = PgVectorIndex(conn, "rebuild", schema=schema)

    def snapshot():
        return (
            index.count(),
            [index.search_dense(q) for q in cosine_golden["query_vecs"]],
            [index.search_sparse(q) for q in sparse_golden["query_weights"]],
        )

    assert index.build(chunks, dense=dense, sparse=sparse) == 12
    first = snapshot()
    assert index.build(chunks, dense=dense, sparse=sparse) == 12
    second = snapshot()
    assert first[0] == second[0] == 12
    assert first == second


def test_failed_rebuild_keeps_old_table(conn, schema, cosine_golden):
    """重建中途失敗（向量維度不對）時 rollback，原本的表與資料不變。"""
    chunks = golden_chunks(12)
    index = PgVectorIndex(conn, "rollback", schema=schema)
    index.build(chunks, dense=cosine_golden["doc_vecs"])
    before = index.search_dense(cosine_golden["query_vecs"][0])
    with pytest.raises(psycopg.Error):
        # 文件 ID 有 NUL 字元，PostgreSQL 的 text 不接受：在寫入時失敗，DROP 已經執行過
        index.build(
            [FakeChunk("bad\x00doc", 0, 1, 1)] + chunks[1:],
            dense=cosine_golden["doc_vecs"],
        )
    conn.rollback()
    assert index.count() == 12
    assert index.search_dense(cosine_golden["query_vecs"][0]) == before


# ---------------------------------------------------------------- 接 eval.harness（AC5）

# 假評測集（tests/eval_harness/fixtures/example.toml）的文件 ID，讓計分有對象
DOC_RULES = "example:rulebook:2nd@2026-01-01"
DOC_OLD = "example:rulebook:1st@2024-03-01"
DOC_CARD = "example:cards:2nd:0001@20260101T000000"

# 自己寫的假 chunk：範圍在假文字層的長度內，token 數隨意
FAKE_CHUNKS = [
    FakeChunk(DOC_RULES, 0, 120, 30),
    FakeChunk(DOC_RULES, 120, 260, 35),
    FakeChunk(DOC_RULES, 260, 400, 28),
    FakeChunk(DOC_RULES, 400, 580, 40),
    FakeChunk(DOC_OLD, 0, 150, 32),
    FakeChunk(DOC_CARD, 0, 97, 20),
]
# 假 embedding 的關鍵字：每個關鍵字一維，再加一維常數 1，讓任何文字都不是零向量
KEYWORDS = ("sprint", "衝刺", "charge", "衝鋒", "ambush", "埋伏", "armour", "護甲")
# 每個假 chunk「含有」的關鍵字
FAKE_CHUNK_WORDS = [
    ("sprint", "衝刺"),
    ("charge", "衝鋒"),
    ("ambush", "埋伏"),
    ("sprint",),
    ("sprint", "衝刺"),
    ("armour", "護甲"),
]


def fake_dense(text: str) -> np.ndarray:
    lower = text.lower()
    return np.array([1.0] + [float(lower.count(w)) for w in KEYWORDS])


def fake_sparse(text: str) -> dict[int, float]:
    lower = text.lower()
    return {i: float(lower.count(w)) for i, w in enumerate(KEYWORDS) if w in lower}


@pytest.fixture(scope="module")
def fake_index(conn, schema):
    texts = [" ".join(words) for words in FAKE_CHUNK_WORDS]
    index = PgVectorIndex(conn, "fake_chunks", schema=schema)
    index.build(
        FAKE_CHUNKS,
        dense=[fake_dense(t) for t in texts],
        sparse=[fake_sparse(t) for t in texts],
        sparse_dim=len(KEYWORDS),
    )
    return index


@pytest.mark.parametrize("mode", ["dense", "sparse"])
def test_retriever_result_fields(fake_index, mode):
    embed = fake_dense if mode == "dense" else fake_sparse
    retriever = PgVectorRetriever(fake_index, embed, mode=mode, top_k=4)
    results = retriever("sprint move")
    assert results, "至少要有一筆"
    assert len(results) <= 4
    for rank, item in enumerate(results, start=1):
        assert {"rank", "doc", "spans", "tokens"} <= item.keys()
        assert item["rank"] == rank
        assert isinstance(item["doc"], str) and item["doc"]
        assert item["spans"] and all(len(s) == 2 for s in item["spans"])
        assert isinstance(item["tokens"], int)
    scores = [r["score"] for r in results]
    assert scores == sorted(scores, reverse=True)
    # 第一名是含 sprint 的 chunk，位置與 token 數對回原本的假 chunk
    first = results[0]
    chunk = next(
        c
        for c in FAKE_CHUNKS
        if c.doc == first["doc"] and [c.start, c.end] == first["spans"][0]
    )
    assert "sprint" in FAKE_CHUNK_WORDS[FAKE_CHUNKS.index(chunk)]
    assert first["tokens"] == chunk.tokens
    # harness 的格式檢查
    assert len(parse_results(results)) == len(results)


@pytest.mark.parametrize("mode", ["dense", "sparse"])
def test_evaluate_accepts_results(fake_index, mode):
    """交給 eval.harness 的 evaluate 計分時不丟出 ResultError（evaluate 內部呼叫 parse_results）。"""
    embed = fake_dense if mode == "dense" else fake_sparse
    retriever = PgVectorRetriever(fake_index, embed, mode=mode)
    dataset = load_dataset(EXAMPLE)
    report = evaluate(dataset, retriever, EvalConfig(retriever=f"pgvector:{mode}:test"))
    scored = [q for q in report["questions"] if q["scored"]]
    assert scored, "假評測集要有可以計分的題目"
    variants = [v for q in scored for v in q["variants"].values() if v["scored"]]
    assert variants
    # 至少有一題真的檢索到東西，不是全部空結果
    assert any(v["results"] for v in variants)
    for v in variants:
        for item in v["results"]:
            assert set(item) == {"rank", "doc", "spans", "tokens"}


# ---------------------------------------------------------------- 獨立的 schema（AC7）


def test_tests_use_own_schema(conn, schema, fake_index):
    """測試的表都在這個模組的 schema 裡，不是正式索引用的 schema。"""
    assert schema != DEFAULT_SCHEMA
    assert fake_index.schema == schema
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT table_schema FROM information_schema.tables"
            " WHERE table_name = 'fake_chunks'"
        )
        schemas = {r[0] for r in cur.fetchall()}
    conn.commit()
    assert schema in schemas
    assert DEFAULT_SCHEMA not in schemas


def test_temporary_schema_is_dropped(conn):
    """和 `schema` fixture 相同的清理方式：DROP SCHEMA … CASCADE 之後 schema 與表都不在了。"""
    name = f"test_t28_{uuid.uuid4().hex[:12]}"
    index = PgVectorIndex(conn, "tmp", schema=name)
    index.build([FakeChunk("x", 0, 1, 1)], dense=[[1.0, 0.0]])
    assert index.exists()
    with conn.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
        conn.commit()
        cur.execute(
            "SELECT count(*) FROM information_schema.schemata WHERE schema_name = %s",
            (name,),
        )
        assert cur.fetchone()[0] == 0
    conn.commit()
    assert not index.exists()
