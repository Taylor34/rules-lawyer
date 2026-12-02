"""hybrid 檢索（`rrf_fuse`、`HybridRetriever`，T34）的測試（CI 跑）。

不需要 GPU 與 pgvector：兩路一律是假檢索器。

- T33 的手算例子（k = 60，名次從 1 起算；出處見 T34 任務卡的技術選型，已用 ranx 核對）
  當期望值，斷言融合分數與排序和手算結果相同。分數以 `Fraction` 比對，不用近似值。
- chunk 是這裡自己寫的假資料，或 `tests/eval_harness/retrievers.py` 的假檢索器，不對應任何語料。
"""

from fractions import Fraction
from pathlib import Path

import pytest

from eval.harness import EvalConfig, evaluate, load_dataset
from eval.harness.scoring import parse_results
from rules_lawyer.retrieval import (
    DEFAULT_DEPTH,
    DEFAULT_HYBRID_TOP_K,
    DEFAULT_PRIORITY,
    DEFAULT_RRF_K,
    HybridRetriever,
    rrf_fuse,
)
from tests.eval_harness import retrievers as fake

EXAMPLE = (
    Path(__file__).resolve().parents[1] / "eval_harness" / "fixtures" / "example.toml"
)

DOC = "fake:doc:1st@2026-01-01"
# 假 chunk：名稱 → 範圍。每個 chunk 的 tokens 是 10
SPANS = {
    "A": (0, 10),
    "B": (10, 20),
    "C": (20, 30),
    "D": (30, 40),
    "E": (40, 50),
}

# T33 例子 1（兩路權重相等，各佔 1/2）
EXAMPLE1_BM25 = ["A", "B", "C", "D"]
EXAMPLE1_VECTOR = ["C", "A", "E", "B"]
EXAMPLE1_ORDER = ["A", "C", "B", "E", "D"]
EXAMPLE1_SCORES = {
    "A": Fraction(123, 7564),
    "C": Fraction(62, 3843),
    "B": Fraction(63, 3968),
    "E": Fraction(1, 126),
    "D": Fraction(1, 128),
}

# T33 例子 2（同分）：A 與 B 同分、C 與 D 同分，以向量那一路優先
EXAMPLE2_BM25 = ["A", "B", "C"]
EXAMPLE2_VECTOR = ["B", "A", "D"]
EXAMPLE2_ORDER = ["B", "A", "D", "C"]
EXAMPLE2_SCORES = {
    "A": Fraction(123, 7564),
    "B": Fraction(123, 7564),
    "C": Fraction(1, 126),
    "D": Fraction(1, 126),
}


def _result(name: str, rank: int) -> dict:
    start, end = SPANS[name]
    return {"rank": rank, "doc": DOC, "spans": [[start, end]], "tokens": 10}


class FakeRoute:
    """依固定名單回傳結果的假檢索器，記下每次被要求的筆數。"""

    def __init__(self, names: list[str]) -> None:
        self.names = names
        self.requested: list[int] = []

    def __call__(self, query: str, n: int) -> list[dict]:
        self.requested.append(n)
        return [_result(name, rank) for rank, name in enumerate(self.names[:n], 1)]


def _names(results: list[dict]) -> list[str]:
    by_span = {span: name for name, span in SPANS.items()}
    return [by_span[tuple(result["spans"][0])] for result in results]


def _scores(results: list[dict]) -> dict[str, float]:
    return dict(zip(_names(results), (r["score"] for r in results), strict=True))


# ---------------------------------------------------------------- rrf_fuse：T33 的手算例子


def test_rrf_fuse_t33_example1() -> None:
    fused = rrf_fuse([EXAMPLE1_BM25, EXAMPLE1_VECTOR], k=60, priority=1)
    assert [item for item, _ in fused] == EXAMPLE1_ORDER
    assert dict(fused) == EXAMPLE1_SCORES


def test_rrf_fuse_t33_example2_ties_follow_vector() -> None:
    fused = rrf_fuse([EXAMPLE2_BM25, EXAMPLE2_VECTOR], k=60, priority=1)
    assert [item for item, _ in fused] == EXAMPLE2_ORDER
    assert dict(fused) == EXAMPLE2_SCORES
    # 同分的確是同分（精確相等），排序靠的是同分規則
    assert fused[0][1] == fused[1][1]
    assert fused[2][1] == fused[3][1]


def test_rrf_fuse_example2_ties_follow_lexical_when_it_has_priority() -> None:
    fused = rrf_fuse([EXAMPLE2_BM25, EXAMPLE2_VECTOR], k=60, priority=0)
    # A 在 BM25 名次較前；C 在 BM25、D 不在 BM25，所以 C 在 D 前面
    assert [item for item, _ in fused] == ["A", "B", "C", "D"]


def test_rrf_fuse_counts_duplicates_once() -> None:
    fused = rrf_fuse([["A", "A", "B"], ["B"]], k=60)
    assert dict(fused) == {
        "A": Fraction(1, 122),
        "B": Fraction(1, 126) + Fraction(1, 122),
    }


# ---------------------------------------------------------------- rrf_fuse：各路權重


def test_rrf_fuse_weights_change_order() -> None:
    # 詞彙：A 第 1、B 第 2；向量：B 第 1、A 第 2。等權時同分，向量優先 → B 在前
    equal = rrf_fuse([["A", "B"], ["B", "A"]], k=60, priority=1)
    assert [item for item, _ in equal] == ["B", "A"]
    assert equal[0][1] == equal[1][1]
    # 詞彙那一路的權重是向量的 3 倍 → A 在前，不再同分
    weighted = rrf_fuse([["A", "B"], ["B", "A"]], k=60, priority=1, weights=[3, 1])
    assert [item for item, _ in weighted] == ["A", "B"]
    assert dict(weighted) == {
        "A": Fraction(3, 4) / 61 + Fraction(1, 4) / 62,
        "B": Fraction(3, 4) / 62 + Fraction(1, 4) / 61,
    }


def test_rrf_fuse_weights_are_normalized() -> None:
    rankings = [["A", "B", "C"], ["C", "A"]]
    assert rrf_fuse(rankings, weights=[1, 2]) == rrf_fuse(rankings, weights=[0.5, 1.0])
    assert rrf_fuse(rankings, weights=[1, 1]) == rrf_fuse(rankings)


def test_rrf_fuse_zero_weight_ignores_that_route() -> None:
    fused = rrf_fuse([["A", "B"], ["C", "B"]], k=60, weights=[1, 0])
    assert dict(fused) == {
        "A": Fraction(1, 61),
        "B": Fraction(1, 62),
        "C": Fraction(0),
    }
    assert [item for item, _ in fused] == ["A", "B", "C"]


@pytest.mark.parametrize("weights", [[1], [1, 2, 3], [1, -1], [0, 0], [1, "2"], "12"])
def test_rrf_fuse_rejects_bad_weights(weights) -> None:
    with pytest.raises(ValueError, match="weights"):
        rrf_fuse([["A"], ["B"]], weights=weights)


@pytest.mark.parametrize("k", [-1, "60", True, None])
def test_rrf_fuse_rejects_bad_k(k) -> None:
    with pytest.raises(ValueError, match="k 必須"):
        rrf_fuse([["A"], ["B"]], k=k)


@pytest.mark.parametrize("priority", [-1, 2, True, "vector"])
def test_rrf_fuse_rejects_bad_priority(priority) -> None:
    with pytest.raises(ValueError, match="priority"):
        rrf_fuse([["A"], ["B"]], priority=priority)


# ---------------------------------------------------------------- HybridRetriever：T33 的手算例子


def test_hybrid_defaults() -> None:
    assert (DEFAULT_RRF_K, DEFAULT_DEPTH, DEFAULT_HYBRID_TOP_K) == (60, 100, 100)
    assert DEFAULT_PRIORITY == "vector"
    retriever = HybridRetriever(FakeRoute([]), FakeRoute([]))
    assert retriever.k == 60
    assert retriever.depth == {"lexical": 100, "vector": 100}
    assert retriever.top_k == 100
    assert retriever.priority == "vector"


def test_hybrid_t33_example1() -> None:
    retriever = HybridRetriever(FakeRoute(EXAMPLE1_BM25), FakeRoute(EXAMPLE1_VECTOR))
    results = retriever("q")
    assert _names(results) == EXAMPLE1_ORDER
    assert _scores(results) == {
        name: pytest.approx(float(score), rel=1e-15)
        for name, score in EXAMPLE1_SCORES.items()
    }
    # 名次從 1 起算、依序不跳號，harness 讀得進去
    parse_results(results)
    assert results[0]["ranks"] == {"lexical": 1, "vector": 2}
    assert results[3]["ranks"] == {"lexical": None, "vector": 3}  # E 不在 BM25


def test_hybrid_t33_example2_ties_follow_vector_by_default() -> None:
    retriever = HybridRetriever(FakeRoute(EXAMPLE2_BM25), FakeRoute(EXAMPLE2_VECTOR))
    results = retriever("q")
    assert _names(results) == EXAMPLE2_ORDER
    assert _scores(results) == {
        name: pytest.approx(float(score), rel=1e-15)
        for name, score in EXAMPLE2_SCORES.items()
    }
    assert results[0]["score"] == results[1]["score"]
    assert results[2]["score"] == results[3]["score"]


# ---------------------------------------------------------------- 參數改變，結果跟著改變


def test_priority_changes_tie_order() -> None:
    lexical, vector = FakeRoute(EXAMPLE2_BM25), FakeRoute(EXAMPLE2_VECTOR)
    by_vector = HybridRetriever(lexical, vector, priority="vector")("q")
    by_lexical = HybridRetriever(lexical, vector, priority="lexical")("q")
    assert _names(by_vector) == ["B", "A", "D", "C"]
    assert _names(by_lexical) == ["A", "B", "C", "D"]


def test_k_changes_scores_and_order() -> None:
    # 詞彙：A 第 1、B 第 2；向量：C 第 1、B 第 2、D 第 3、A 第 4。
    # 兩路等權（各 1/2）
    # k = 60：A = (1/61 + 1/64) / 2 ≈ 0.01601，B = (1/62 + 1/62) / 2 ≈ 0.01613 → B 在前
    # k = 0 ：A = (1/1 + 1/4) / 2 = 0.625，B = (1/2 + 1/2) / 2 = 0.5 → A 在前
    lexical = FakeRoute(["A", "B"])
    vector = FakeRoute(["C", "B", "D", "A"])
    at_60 = HybridRetriever(lexical, vector, k=60)("q")
    at_0 = HybridRetriever(lexical, vector, k=0)("q")
    assert _names(at_60)[0] == "B"
    assert _names(at_0)[0] == "A"
    assert _scores(at_60)["A"] == pytest.approx((1 / 61 + 1 / 64) / 2)
    assert _scores(at_0)["A"] == pytest.approx(0.625)


def test_weights_change_order() -> None:
    # 等權時 A 與 B 同分、向量優先 → B 在前；詞彙那一路加重後 A 在前
    lexical, vector = FakeRoute(EXAMPLE2_BM25), FakeRoute(EXAMPLE2_VECTOR)
    equal = HybridRetriever(lexical, vector)("q")
    heavier = HybridRetriever(lexical, vector, weights={"lexical": 2, "vector": 1})("q")
    assert _names(equal)[:2] == ["B", "A"]
    assert _names(heavier)[:2] == ["A", "B"]
    assert _scores(heavier)["A"] == pytest.approx(2 / 3 / 61 + 1 / 3 / 62)


def test_depth_limits_each_route() -> None:
    lexical, vector = FakeRoute(EXAMPLE1_BM25), FakeRoute(EXAMPLE1_VECTOR)
    shallow = HybridRetriever(lexical, vector, depth=2)("q")
    assert lexical.requested == [2] and vector.requested == [2]
    # 兩路各取前 2 筆：BM25 = A, B；向量 = C, A
    assert _names(shallow) == ["A", "C", "B"]
    deep = HybridRetriever(lexical, vector, depth=4)("q")
    assert _names(deep) == EXAMPLE1_ORDER


def test_depth_per_route() -> None:
    lexical, vector = FakeRoute(EXAMPLE1_BM25), FakeRoute(EXAMPLE1_VECTOR)
    results = HybridRetriever(lexical, vector, depth={"lexical": 1, "vector": 4})("q")
    assert lexical.requested == [1] and vector.requested == [4]
    # BM25 只取 A；向量 = C, A, E, B
    assert _names(results) == ["A", "C", "E", "B"]


def test_depth_truncates_routes_that_return_more() -> None:
    def greedy(query: str, n: int) -> list[dict]:
        return [_result(name, rank) for rank, name in enumerate("ABCDE", 1)]

    results = HybridRetriever(greedy, FakeRoute([]), depth=2)("q")
    assert _names(results) == ["A", "B"]


def test_top_k_and_call_limit() -> None:
    retriever = HybridRetriever(
        FakeRoute(EXAMPLE1_BM25), FakeRoute(EXAMPLE1_VECTOR), top_k=3
    )
    assert _names(retriever("q")) == ["A", "C", "B"]
    assert _names(retriever.retrieve("q", 1)) == ["A"]


# ---------------------------------------------------------------- 同一組 chunk 的判定


def test_same_chunk_is_identified_by_doc_and_spans() -> None:
    def lexical(query: str, n: int) -> list[dict]:
        return [
            {"rank": 1, "doc": DOC, "spans": [[0, 10]], "tokens": 10},
            {
                "rank": 2,
                "doc": "fake:other:1st@2026-01-01",
                "spans": [[0, 10]],
                "tokens": 10,
            },
        ]

    def vector(query: str, n: int) -> list[dict]:
        # 範圍以 tuple 給，仍是同一個 chunk
        return [{"rank": 1, "doc": DOC, "spans": [(0, 10)], "tokens": 10}]

    results = HybridRetriever(lexical, vector)("q")
    assert [(r["doc"], r["spans"]) for r in results] == [
        (DOC, [[0, 10]]),
        ("fake:other:1st@2026-01-01", [[0, 10]]),
    ]
    assert results[0]["ranks"] == {"lexical": 1, "vector": 1}


def test_mismatched_tokens_mean_different_chunk_sets() -> None:
    def lexical(query: str, n: int) -> list[dict]:
        return [{"rank": 1, "doc": DOC, "spans": [[0, 10]], "tokens": 10}]

    def vector(query: str, n: int) -> list[dict]:
        return [{"rank": 1, "doc": DOC, "spans": [[0, 10]], "tokens": 12}]

    with pytest.raises(ValueError, match="同一組 chunk"):
        HybridRetriever(lexical, vector)("q")


def test_empty_routes() -> None:
    assert HybridRetriever(FakeRoute([]), FakeRoute([]))("q") == []
    only_vector = HybridRetriever(FakeRoute([]), FakeRoute(["B", "A"]))("q")
    assert _names(only_vector) == ["B", "A"]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"k": -1}, "k 必須"),
        ({"top_k": 0}, "top_k"),
        ({"depth": 0}, "depth"),
        ({"depth": {"lexical": 5}}, "depth 的鍵"),
        ({"depth": {"lexical": 5, "vector": True}}, "depth"),
        ({"priority": "bm25"}, "priority"),
        ({"weights": {"lexical": 1}}, "weights 的鍵"),
        ({"weights": [1, 1]}, "weights 的鍵"),
        ({"weights": {"lexical": 0, "vector": 0}}, "weights"),
        ({"weights": {"lexical": -1, "vector": 1}}, "weights"),
    ],
)
def test_rejects_bad_parameters(kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        HybridRetriever(FakeRoute([]), FakeRoute([]), **kwargs)


# ---------------------------------------------------------------- 兩路用 tests/eval_harness 的假檢索器


def _chunks(results: list[dict]) -> list[tuple[str, list[list[int]]]]:
    return [(r["doc"], r["spans"]) for r in results]


def test_fake_retrievers_as_two_routes() -> None:
    query = "charge"
    lexical = _chunks(fake.lexical(query, 10))
    assert len(lexical) == len(fake.CHUNKS) == 6
    results = HybridRetriever(fake.lexical, fake.reversed_lexical, depth=10)(query)
    parse_results(results)
    # 第 i 名在另一路是第 7 - i 名，所以 (1, 6)、(2, 5)、(3, 4) 兩兩同分，
    # 而 1/61 + 1/66 > 1/62 + 1/65 > 1/63 + 1/64。同分時依向量那一路（倒過來的那份）排
    l1, l2, l3, l4, l5, l6 = lexical
    assert _chunks(results) == [l6, l1, l5, l2, l4, l3]
    assert results[0]["score"] == results[1]["score"]
    by_lexical = HybridRetriever(
        fake.lexical, fake.reversed_lexical, depth=10, priority="lexical"
    )(query)
    assert _chunks(by_lexical) == [l1, l6, l2, l5, l3, l4]


def test_fake_hybrid_entry_point_params_change_results() -> None:
    query = "charge"
    default = fake.hybrid(query)
    assert default == HybridRetriever(
        fake.lexical, fake.reversed_lexical, depth=10, top_k=10
    )(query)
    assert len(default) == 6
    # depth = 3：兩路都只取 lexical 的前 3 名（reversed_lexical 是前 3 名倒過來）
    assert len(fake.hybrid(query, depth=3)) == 3
    # priority 改成 lexical：同分時改依 lexical 的名次
    assert _chunks(fake.hybrid(query, priority="lexical")) != _chunks(default)
    # k 改變分數
    assert fake.hybrid(query, k=1)[0]["score"] != default[0]["score"]
    # limit 是回傳筆數
    assert len(fake.hybrid(query, 2)) == 2


def test_fake_hybrid_scores_with_harness() -> None:
    dataset = load_dataset(EXAMPLE)
    config = EvalConfig(retriever="tests.eval_harness.retrievers:hybrid")
    report = evaluate(dataset, fake.hybrid, config)
    assert report["summary"]["questions"] == len(dataset.select(split="dev"))
