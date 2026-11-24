"""BM25 檢索器（`BM25Retriever`）的輸出格式與邊界情況（CI 跑）。

chunk 一律是這裡自己寫的假資料，不對應任何語料。評測集用 eval.harness 的假評測集
（tests/eval_harness/fixtures/example.toml），chunk 的文件 ID 沿用它的文件 ID，讓計分有對象。
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

from eval.harness import EvalConfig, evaluate, load_dataset
from eval.harness.scoring import parse_results
from rules_lawyer.ingest.chunk import Chunk
from rules_lawyer.retrieval import BM25Config, BM25Index, BM25Retriever

EXAMPLE = (
    Path(__file__).resolve().parents[1] / "eval_harness" / "fixtures" / "example.toml"
)

DOC_RULES = "example:rulebook:2nd@2026-01-01"
DOC_OLD = "example:rulebook:1st@2024-03-01"
DOC_CARD = "example:cards:2nd:0001@20260101T000000"


@dataclass(frozen=True)
class FakeChunk:
    doc: str
    start: int
    end: int
    tokens: int
    text: str


# 自己寫的假 chunk：範圍與 token 數是隨意給的，只要合法
CHUNKS = [
    FakeChunk(
        DOC_RULES,
        0,
        120,
        30,
        "A sprint move lets a unit travel its Speed plus three inches.",
    ),
    FakeChunk(
        DOC_RULES,
        120,
        260,
        35,
        "Units that charge must strike first in the fight step.",
    ),
    FakeChunk(
        DOC_RULES,
        260,
        400,
        28,
        "Cover grants a bonus to saving throws against ranged attacks.",
    ),
    FakeChunk(
        DOC_OLD, 0, 150, 32, "In the old edition a sprint move adds one die to Speed."
    ),
    FakeChunk(
        DOC_CARD, 0, 97, 20, "Shield Wall: this unit gains cover while it stays still."
    ),
]


@pytest.fixture(scope="module")
def retriever():
    return BM25Retriever(CHUNKS)


def test_result_fields(retriever):
    results = retriever("sprint move speed")
    assert results, "至少要有一筆"
    for rank, item in enumerate(results, start=1):
        assert {"rank", "doc", "spans", "tokens"} <= item.keys()
        assert item["rank"] == rank
        assert isinstance(item["doc"], str) and item["doc"]
        assert item["spans"] and all(len(s) == 2 for s in item["spans"])
        assert isinstance(item["tokens"], int)
        assert item["score"] > 0
    # 分數由高到低
    scores = [r["score"] for r in results]
    assert scores == sorted(scores, reverse=True)
    # 結果對回原本的 chunk
    first = results[0]
    chunk = next(
        c
        for c in CHUNKS
        if c.doc == first["doc"] and [c.start, c.end] == first["spans"][0]
    )
    assert first["tokens"] == chunk.tokens
    # harness 的格式檢查
    assert len(parse_results(results)) == len(results)


def test_evaluate_accepts_results(retriever):
    """交給 eval.harness 的 evaluate 計分時不丟出 ResultError（evaluate 內部呼叫 parse_results）。"""
    dataset = load_dataset(EXAMPLE)
    report = evaluate(dataset, retriever, EvalConfig(retriever="bm25:test"))
    scored = [q for q in report["questions"] if q["scored"]]
    assert scored, "假評測集要有可以計分的題目"
    variants = [v for q in scored for v in q["variants"].values() if v["scored"]]
    assert variants
    # 至少有一題真的檢索到東西，不是全部空結果
    assert any(v["results"] for v in variants)
    for v in variants:
        for item in v["results"]:
            assert set(item) == {"rank", "doc", "spans", "tokens"}


def test_k_larger_than_corpus_returns_all_positive():
    """要求的筆數大於文件數時不丟出例外，回傳全部分數大於 0 的文件。"""
    retriever = BM25Retriever(CHUNKS, top_k=1000)
    query = "sprint move"
    results = retriever(query)
    expected = [i for i, s in enumerate(retriever.index.scores(query)) if s > 0]
    assert len(results) == len(expected) < len(CHUNKS)
    assert {(r["doc"], r["spans"][0][0]) for r in results} == {
        (CHUNKS[i].doc, CHUNKS[i].start) for i in expected
    }
    # 明確給 k 也一樣
    assert retriever.retrieve(query, k=len(CHUNKS) + 5) == results


def test_zero_score_not_returned(retriever):
    # 詞彙表裡沒有的詞：bm25s 的 retrieve 會照樣回傳 0 分的結果，這裡不回傳
    assert retriever("zebra xylophone") == []
    # 斷詞後沒有詞（停用詞、單一字元）：bm25s 的 get_scores([]) 會丟出 IndexError
    assert retriever("the a of") == []
    assert retriever("") == []
    # 中文整串變成一個詞，對不上英文
    assert retriever("衝刺可以跑多遠？") == []


def test_top_k_limits(retriever):
    assert len(retriever("unit", k=1)) == 1
    assert retriever.retrieve("unit", k=0) == []


def test_ties_break_by_index():
    hits = BM25Index(["green pear", "red apple", "red apple"]).search("apple")
    assert [i for i, _ in hits] == [1, 2]
    assert hits[0][1] == hits[1][1] > 0


def test_ingest_chunk_compatible():
    chunks = [
        Chunk(
            doc=DOC_RULES,
            index=0,
            start=0,
            end=40,
            tokens=10,
            text="Overwatch fires at a moving enemy.",
        ),
        Chunk(
            doc=DOC_RULES,
            index=1,
            start=40,
            end=90,
            tokens=12,
            text="Reserves arrive from the board edge.",
        ),
    ]
    results = BM25Retriever(chunks)("overwatch enemy")
    assert [(r["doc"], r["spans"], r["tokens"]) for r in results] == [
        (DOC_RULES, [[0, 40]], 10)
    ]


def test_empty_corpus():
    assert BM25Retriever([])("anything") == []
    assert BM25Index([]).search("anything", k=5) == []


def test_text_of():
    retriever = BM25Retriever(CHUNKS, text_of=lambda c: c.doc)
    assert {r["doc"] for r in retriever("cards")} == {DOC_CARD}


@pytest.mark.parametrize(
    "kwargs",
    [{"method": "okapi"}, {"k1": -1}, {"b": 1.5}, {"k1": True}],
)
def test_config_rejects_invalid(kwargs):
    with pytest.raises(ValueError):
        BM25Config(**kwargs)


@pytest.mark.parametrize("top_k", [0, -1, True, 1.5])
def test_retriever_rejects_invalid_top_k(top_k):
    with pytest.raises(ValueError):
        BM25Retriever(CHUNKS, top_k=top_k)


def test_search_rejects_invalid_k():
    with pytest.raises(ValueError):
        BM25Index(["red apple"]).search("apple", k=-1)
