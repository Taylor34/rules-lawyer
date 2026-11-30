"""版本過濾（T36）：檢索前排除舊版文件，只留指定版次的 chunk。

規則見 experiments/2026-11-26-v3/README.md 2.4 節。chunk 與向量一律是這裡自己寫的假資料，
不對應任何語料；文件 ID 與版次也是假的。

- BM25 的測試不需要任何服務。
- dense 與 sparse 的測試需要 pgvector 服務（docker compose up -d，docker compose ps 顯示
  healthy），連不上時自動跳過。過濾寫在 SQL 的 WHERE 裡，只有資料庫真的執行過才驗得到。
  每次在自己的 schema（`test_t36_<隨機>`）裡建表，結束後 DROP SCHEMA … CASCADE。
"""

import uuid
from dataclasses import dataclass

import psycopg
import pytest

from rules_lawyer.retrieval import (
    DEFAULT_SCHEMA,
    BM25Retriever,
    HybridRetriever,
    PgVectorError,
    PgVectorIndex,
    PgVectorRetriever,
    RerankRetriever,
    connect,
    text_lookup,
)

DOC_OLD = "fake:rulebook:10th@2023-01-01"
DOC_NEW = "fake:rulebook:11th@2026-01-01"
DOC_CARD = "fake:cards:11th:0001@20260101T000000"

# B 方案的對照表：文件 ID → 版次
EDITION_OF = {DOC_OLD: "10th", DOC_NEW: "11th", DOC_CARD: "11th"}


@dataclass(frozen=True)
class FakeChunk:
    doc: str
    start: int
    end: int
    tokens: int
    text: str


# 查詢 "ember shield" 時，舊版的兩個 chunk 排在最前面：它們短，而且查詢的詞重複出現。
# 範圍與 token 數是隨意給的，只要合法。
CHUNKS = [
    FakeChunk(DOC_OLD, 0, 40, 8, "Ember shield. An ember shield stops one strike."),
    FakeChunk(DOC_OLD, 40, 80, 8, "Ember shield lasts one round."),
    FakeChunk(DOC_OLD, 80, 130, 10, "Ember tokens are discarded when dawn arrives."),
    FakeChunk(
        DOC_NEW,
        0,
        90,
        20,
        "A warden may raise an ember shield once per round, and the shield stops "
        "two strikes before it fades at the end of that round.",
    ),
    FakeChunk(
        DOC_NEW,
        90,
        170,
        18,
        "When a shield fades, the warden returns every ember token to the common "
        "pool and may not raise another until the next round.",
    ),
    FakeChunk(DOC_NEW, 170, 220, 10, "Ember tokens return to the pool at dusk."),
    FakeChunk(DOC_NEW, 220, 260, 8, "Movement is measured on the hex grid."),
]

QUERY = "ember shield"


def key(result: dict) -> tuple[str, tuple[int, int]]:
    """一筆結果對應的 chunk：文件 ID 加範圍。"""
    return result["doc"], tuple(result["spans"][0])


# ---------------------------------------------------------------- BM25


@pytest.fixture(scope="module")
def unfiltered() -> list[dict]:
    """不過濾的完整排名。"""
    return BM25Retriever(CHUNKS).retrieve(QUERY)


def test_fake_data_puts_old_edition_first(unfiltered):
    """假資料的前提：不過濾時前 2 筆都是舊版。這個前提不成立，下面的測試就沒有鑑別力。"""
    assert [r["doc"] for r in unfiltered[:2]] == [DOC_OLD, DOC_OLD]
    # 新版至少有 3 個 chunk 有分數，才看得出「取前 2 筆」是在過濾之後
    assert sum(r["doc"] == DOC_NEW for r in unfiltered) >= 3


def test_bm25_keeps_only_requested_edition():
    """(1) 開啟時結果只有指定版次的文件。"""
    retriever = BM25Retriever(CHUNKS, edition="11th", edition_of=EDITION_OF)
    results = retriever.retrieve(QUERY)
    assert results
    assert {r["doc"] for r in results} == {DOC_NEW}
    assert [r["rank"] for r in results] == list(range(1, len(results) + 1))


def test_bm25_filters_before_taking_top_k(unfiltered):
    """(2) 結果等於「不過濾的完整排名去掉舊版之後的前 k 筆」。

    取前 2 筆之後才過濾的話，前 2 筆都是舊版，會得到空的結果。
    """
    k = 2
    expected = [key(r) for r in unfiltered if r["doc"] == DOC_NEW][:k]
    assert len(expected) == k

    retriever = BM25Retriever(CHUNKS, edition="11th", edition_of=EDITION_OF)
    results = retriever.retrieve(QUERY, k)
    assert [key(r) for r in results] == expected
    assert [r["rank"] for r in results] == [1, 2]


def test_bm25_top_k_default_also_filters_first(unfiltered):
    """用建立時的 `top_k` 而不是 `retrieve` 的 k，行為相同。"""
    expected = [key(r) for r in unfiltered if r["doc"] == DOC_NEW][:2]
    retriever = BM25Retriever(CHUNKS, top_k=2, edition="11th", edition_of=EDITION_OF)
    assert [key(r) for r in retriever.retrieve(QUERY)] == expected


def test_bm25_scores_unchanged(unfiltered):
    """(3) 留下的 chunk，分數和不過濾時相同：IDF 與平均長度來自完整的索引。"""
    full_scores = {key(r): r["score"] for r in unfiltered}
    retriever = BM25Retriever(CHUNKS, edition="11th", edition_of=EDITION_OF)
    results = retriever.retrieve(QUERY)
    assert results
    for r in results:
        assert r["score"] == full_scores[key(r)]


def test_bm25_without_edition_is_unchanged(unfiltered):
    """(5) 沒有開啟過濾時，輸出和不經過這個功能時相同；只給對照表不算開啟。"""
    assert BM25Retriever(CHUNKS, edition=None).retrieve(QUERY) == unfiltered
    assert BM25Retriever(CHUNKS, edition_of=EDITION_OF).retrieve(QUERY) == unfiltered


@pytest.mark.parametrize(
    "query",
    ["ember shield in the 10th edition", "ember shield 舊版", "10th ember shield"],
)
def test_bm25_ignores_edition_words_in_query(query):
    """(6) 查詢裡有「10th」「舊版」等字樣時，結果仍然只有指定版次的文件。"""
    retriever = BM25Retriever(CHUNKS, edition="11th", edition_of=EDITION_OF)
    results = retriever.retrieve(query)
    assert results
    assert {r["doc"] for r in results} == {DOC_NEW}


def test_bm25_other_edition_can_be_requested():
    """版次是參數，不是寫死的現行版：也可以只留舊版。"""
    retriever = BM25Retriever(CHUNKS, edition="10th", edition_of=EDITION_OF)
    assert {r["doc"] for r in retriever.retrieve(QUERY)} == {DOC_OLD}


def test_bm25_unknown_edition_returns_nothing():
    """沒有任何文件屬於指定的版次時，結果是空的。"""
    retriever = BM25Retriever(CHUNKS, edition="12th", edition_of=EDITION_OF)
    assert retriever.retrieve(QUERY) == []


def test_bm25_edition_needs_lookup_table():
    """給了版次卻沒有對照表：報錯，不默默放行。"""
    with pytest.raises(ValueError, match="edition_of"):
        BM25Retriever(CHUNKS, edition="11th")


def test_bm25_chunk_missing_from_lookup_table():
    """對照表裡查不到某個 chunk 的文件：報錯，並指出是哪一份文件。"""
    with pytest.raises(ValueError, match="fake:rulebook:10th"):
        BM25Retriever(CHUNKS, edition="11th", edition_of={DOC_NEW: "11th"})


@pytest.mark.parametrize("edition", ["", 11, True])
def test_bm25_edition_must_be_non_empty_string(edition):
    with pytest.raises(ValueError, match="edition"):
        BM25Retriever(CHUNKS, edition=edition, edition_of=EDITION_OF)


# ---------------------------------------------------------------- pgvector（dense、sparse）


@dataclass(frozen=True)
class VectorChunk:
    doc: str
    start: int
    end: int
    tokens: int


# 7 個假 chunk：前 3 個屬於舊版文件，後 4 個屬於兩份新版文件
VCHUNKS = [
    VectorChunk(DOC_OLD, 0, 40, 8),
    VectorChunk(DOC_OLD, 40, 80, 8),
    VectorChunk(DOC_OLD, 80, 130, 10),
    VectorChunk(DOC_NEW, 0, 90, 20),
    VectorChunk(DOC_NEW, 90, 170, 18),
    VectorChunk(DOC_NEW, 170, 220, 10),
    VectorChunk(DOC_CARD, 0, 40, 8),
]
NEW_DOCS = {DOC_NEW, DOC_CARD}

# dense：查詢是 [1, 0, 0]，舊版的前兩個 chunk 和它最接近
DENSE = [
    [1.0, 0.0, 0.0],
    [0.9, 0.1, 0.0],
    [0.0, 1.0, 0.0],
    [0.8, 0.6, 0.0],
    [0.6, 0.8, 0.0],
    [0.5, 0.5, 0.7],
    [0.0, 0.0, 1.0],
]
# sparse：查詢是 token 1 與 2，舊版的前兩個 chunk 內積最大；權重都是 float32 能精確表示的數
SPARSE_DIM = 8
SPARSE = [
    {1: 2.0, 2: 2.0},
    {1: 1.5, 2: 1.0},
    {3: 1.0},
    {1: 1.0, 2: 0.5},
    {2: 1.0, 4: 1.0},
    {1: 0.5},
    {5: 1.0},
]
QUERIES = {"dense": [1.0, 0.0, 0.0], "sparse": {1: 1.0, 2: 1.0}}
MODES = ["dense", "sparse"]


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
    name = f"test_t36_{uuid.uuid4().hex[:12]}"
    assert name != DEFAULT_SCHEMA
    yield name
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
    conn.commit()


def build(conn, schema: str, name: str, *, edition_of=None) -> PgVectorIndex:
    index = PgVectorIndex(conn, name, schema=schema)
    index.build(
        VCHUNKS,
        dense=DENSE,
        sparse=SPARSE,
        sparse_dim=SPARSE_DIM,
        edition_of=edition_of,
    )
    return index


@pytest.fixture(scope="module")
def index(conn, schema) -> PgVectorIndex:
    """建表時就給對照表的索引。"""
    return build(conn, schema, "with_editions", edition_of=EDITION_OF)


def hit_key(hit) -> tuple[str, int, int]:
    return hit.doc, hit.start, hit.end


@pytest.mark.parametrize("mode", MODES)
def test_vector_fake_data_puts_old_edition_first(index, mode):
    """假資料的前提：不過濾時前 2 筆都是舊版，而且新版至少有 3 個 chunk 會被找到。"""
    hits = index.search(mode, QUERIES[mode])
    assert [h.doc for h in hits[:2]] == [DOC_OLD, DOC_OLD]
    assert sum(h.doc in NEW_DOCS for h in hits) >= 3


@pytest.mark.parametrize("mode", MODES)
def test_vector_keeps_only_requested_edition(index, mode):
    """(1) 開啟時結果只有指定版次的文件。"""
    hits = index.search(mode, QUERIES[mode], edition="11th")
    assert hits
    assert {h.doc for h in hits} <= NEW_DOCS
    assert {h.doc for h in index.search(mode, QUERIES[mode], edition="10th")} == {
        DOC_OLD
    }


@pytest.mark.parametrize("mode", MODES)
def test_vector_filters_before_taking_top_k(index, mode):
    """(2) 結果等於「不過濾的完整排名去掉舊版之後的前 k 筆」。"""
    k = 2
    full = index.search(mode, QUERIES[mode])
    expected = [hit_key(h) for h in full if h.doc in NEW_DOCS][:k]
    assert len(expected) == k

    hits = index.search(mode, QUERIES[mode], k, edition="11th")
    assert [hit_key(h) for h in hits] == expected


@pytest.mark.parametrize("mode", MODES)
def test_vector_scores_unchanged(index, mode):
    """(3) 留下的 chunk，分數和不過濾時相同。"""
    full = {hit_key(h): h.score for h in index.search(mode, QUERIES[mode])}
    hits = index.search(mode, QUERIES[mode], edition="11th")
    assert hits
    for h in hits:
        assert h.score == full[hit_key(h)]


@pytest.mark.parametrize("mode", MODES)
def test_vector_without_edition_is_unchanged(conn, schema, index, mode):
    """(5) 沒有開啟過濾時，結果和一張沒有版次的表相同。"""
    plain = build(conn, schema, "plain_unchanged")
    assert index.search(mode, QUERIES[mode]) == plain.search(mode, QUERIES[mode])
    assert index.search(mode, QUERIES[mode], edition=None) == plain.search(
        mode, QUERIES[mode]
    )


def test_vector_unknown_edition_returns_nothing(index):
    assert index.search_dense(QUERIES["dense"], edition="12th") == []


@pytest.mark.parametrize("edition", ["", 11])
def test_vector_edition_must_be_non_empty_string(index, edition):
    with pytest.raises(ValueError, match="edition"):
        index.search_dense(QUERIES["dense"], edition=edition)


def test_editions_counts_documents_and_chunks(index):
    """每個版次有幾份文件、幾個 chunk：T39a 用它報告「留下的文件數」。"""
    assert index.editions() == {
        "10th": {"docs": 1, "chunks": 3},
        "11th": {"docs": 2, "chunks": 4},
    }


@pytest.mark.parametrize("mode", MODES)
def test_vector_retriever_filters(index, mode):
    """檢索器（harness 的結果格式）：建立時給版次，之後每次查詢都過濾。"""
    full = PgVectorRetriever(index, lambda q: QUERIES[mode], mode=mode)
    retriever = PgVectorRetriever(
        index, lambda q: QUERIES[mode], mode=mode, edition="11th"
    )
    results = retriever.retrieve("ember shield in the 10th edition", 2)
    expected = [key(r) for r in full.retrieve("any") if r["doc"] in NEW_DOCS][:2]
    assert [key(r) for r in results] == expected
    assert [r["rank"] for r in results] == [1, 2]


def test_build_rejects_chunk_missing_from_lookup_table(conn, schema):
    """建表時對照表缺文件：報錯，而且不留下建到一半的表。"""
    index = PgVectorIndex(conn, "missing_doc", schema=schema)
    with pytest.raises(ValueError, match="fake:cards:11th"):
        index.build(
            VCHUNKS,
            dense=DENSE,
            edition_of={DOC_OLD: "10th", DOC_NEW: "11th"},
        )
    assert not index.exists()


# ---- 已經建好的表：沒有版次時不能過濾，補上之後可以


def test_retriever_rejects_table_without_editions(conn, schema):
    """表裡的 chunk 沒有版次：建立檢索器時就報錯，不讓過濾悄悄回傳空結果。"""
    plain = build(conn, schema, "plain_reject")
    assert plain.editions() == {None: {"docs": 3, "chunks": 7}}
    with pytest.raises(PgVectorError, match="set_editions"):
        PgVectorRetriever(plain, lambda q: QUERIES["dense"], edition="11th")
    # 不過濾時照常可用
    assert PgVectorRetriever(plain, lambda q: QUERIES["dense"]).retrieve("any")


def test_table_built_before_t36_has_no_edition_column(conn, schema):
    """T36 之前建的表沒有 edition 欄位：用版本過濾時報出看得懂的錯誤。"""
    old = build(conn, schema, "old_format")
    with conn.cursor() as cur:
        cur.execute(f"ALTER TABLE {schema}.old_format DROP COLUMN edition")
    conn.commit()

    assert old.search_dense(QUERIES["dense"])  # 不過濾時照常可用
    with pytest.raises(PgVectorError, match="set_editions"):
        old.search_dense(QUERIES["dense"], edition="11th")
    with pytest.raises(PgVectorError, match="set_editions"):
        PgVectorRetriever(old, lambda q: QUERIES["dense"], edition="11th")


@pytest.mark.parametrize("mode", MODES)
def test_set_editions_backfills_existing_table(conn, schema, index, mode):
    """補上版次之後，過濾的結果和建表時就給對照表的索引相同；向量沒有被動到。"""
    old = build(conn, schema, f"backfill_{mode}")
    with conn.cursor() as cur:
        cur.execute(f"ALTER TABLE {schema}.backfill_{mode} DROP COLUMN edition")
    conn.commit()
    before = old.search(mode, QUERIES[mode])

    assert old.set_editions(EDITION_OF) == len(VCHUNKS)
    assert old.set_editions(EDITION_OF) == len(VCHUNKS)  # 重做一次結果相同
    assert old.editions() == index.editions()
    assert old.search(mode, QUERIES[mode]) == before
    assert old.search(mode, QUERIES[mode], edition="11th") == index.search(
        mode, QUERIES[mode], edition="11th"
    )


def test_set_editions_rejects_missing_document(conn, schema):
    """對照表缺文件：報錯並 rollback，表保持原狀。"""
    plain = build(conn, schema, "backfill_missing")
    with pytest.raises(ValueError, match="fake:cards:11th"):
        plain.set_editions({DOC_OLD: "10th", DOC_NEW: "11th"})
    assert plain.editions() == {None: {"docs": 3, "chunks": 7}}


# ---------------------------------------------------------------- 接上 hybrid 與 rerank

OLD_TEXTS = {c.text for c in CHUNKS if c.doc == DOC_OLD}


class OldEditionScorer:
    """假的 reranker：舊版 chunk 的文字一律給高分，其他給低分。

    用它確認過濾在最前面：reranker 再怎麼偏好舊版，也只能重排上游給它的候選，
    拿不回已經被排除的 chunk。
    """

    max_length = 512

    def score(self, pairs):
        return [1.0 if text in OLD_TEXTS else 0.0 for _, text in pairs]

    def count_tokens(self, pairs):
        return [1] * len(pairs)


def test_rerank_after_filter_cannot_bring_back_old_edition():
    """(4) 過濾後接上 rerank（不需要資料庫）：結果沒有舊版文件。"""
    text_of = text_lookup(CHUNKS)

    # 前提：不過濾時，這個 reranker 會把舊版排到最前面
    plain = RerankRetriever(BM25Retriever(CHUNKS), text_of, OldEditionScorer())
    assert plain.retrieve(QUERY)[0]["doc"] == DOC_OLD

    upstream = BM25Retriever(CHUNKS, edition="11th", edition_of=EDITION_OF)
    results = RerankRetriever(upstream, text_of, OldEditionScorer()).retrieve(QUERY)
    assert results
    assert {r["doc"] for r in results} == {DOC_NEW}
    # rerank 只重排，不增不減：和上游是同一批 chunk
    assert {key(r) for r in results} == {key(r) for r in upstream.retrieve(QUERY)}


@pytest.fixture(scope="module")
def text_index(conn, schema) -> PgVectorIndex:
    """和 BM25 用同一組假 chunk（有文字）建的索引，兩路才能融合。"""
    index = PgVectorIndex(conn, "same_chunks", schema=schema)
    index.build(
        CHUNKS,
        dense=DENSE,
        sparse=SPARSE,
        sparse_dim=SPARSE_DIM,
        edition_of=EDITION_OF,
    )
    return index


def make_routes(text_index, lexical: str, edition: str | None):
    """hybrid 的兩路：詞彙那一路是 BM25 或 sparse（T32 消融表的 A4），向量那一路是 dense。"""
    if lexical == "bm25":
        lexical_route = BM25Retriever(CHUNKS, edition=edition, edition_of=EDITION_OF)
    else:
        lexical_route = PgVectorRetriever(
            text_index, lambda q: QUERIES["sparse"], mode="sparse", edition=edition
        )
    vector_route = PgVectorRetriever(
        text_index, lambda q: QUERIES["dense"], mode="dense", edition=edition
    )
    return lexical_route, vector_route


@pytest.mark.parametrize("lexical", ["bm25", "sparse"])
def test_hybrid_and_rerank_on_filtered_routes(text_index, lexical):
    """(4) 過濾 → hybrid → rerank：融合與重排看到的都只有指定版次的 chunk。"""
    # 前提：不過濾時 hybrid 的第 1 名是舊版
    plain = HybridRetriever(*make_routes(text_index, lexical, None)).retrieve(QUERY)
    assert plain[0]["doc"] == DOC_OLD

    lexical_route, vector_route = make_routes(text_index, lexical, "11th")
    hybrid = HybridRetriever(lexical_route, vector_route)
    fused = hybrid.retrieve(QUERY)
    assert fused
    assert {r["doc"] for r in fused} == {DOC_NEW}

    # 融合用的名次是過濾之後的名次：每一路都是從第 1 名開始排的新版 chunk
    lexical_rank = {key(r): r["rank"] for r in lexical_route.retrieve(QUERY, 100)}
    vector_rank = {key(r): r["rank"] for r in vector_route.retrieve(QUERY, 100)}
    for r in fused:
        assert r["ranks"]["lexical"] == lexical_rank.get(key(r))
        assert r["ranks"]["vector"] == vector_rank.get(key(r))
    assert 1 in {r["ranks"]["lexical"] for r in fused}
    assert 1 in {r["ranks"]["vector"] for r in fused}

    reranked = RerankRetriever(
        hybrid, text_lookup(CHUNKS), OldEditionScorer()
    ).retrieve(QUERY)
    assert {r["doc"] for r in reranked} == {DOC_NEW}
    assert {key(r) for r in reranked} == {key(r) for r in fused}
