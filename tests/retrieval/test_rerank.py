"""rerank（`RerankRetriever`、`text_lookup`、`RerankerConfig`、`BgeReranker`，T35）的測試（CI 跑）。

不需要模型與 GPU：打分函式、長度算法與上游檢索器一律是假的。

- 假打分函式（`FakeScorer`）：分數由測試指定（chunk 文字 → 分數），沒指定的用 chunk 文字裡
  與題目共同的字數；長度算法是「題目字數 + chunk 字數 + 2」（以空白分隔）。
- `BgeReranker` 用假的模型物件測：確認送進 FlagReranker 的參數與 token 數的算法，不載入模型。
- chunk 是這裡自己寫的假資料，或 `tests/eval_harness/retrievers.py` 的假檢索器，不對應任何語料。
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from eval.harness import EvalConfig, evaluate, load_dataset
from eval.harness.scoring import parse_results
from rules_lawyer.retrieval import (
    DEFAULT_CANDIDATES,
    DEFAULT_RERANK_BATCH_SIZE,
    DEFAULT_RERANK_MAX_LENGTH,
    HybridRetriever,
    RerankerConfig,
    RerankError,
    RerankRetriever,
    Scorer,
    text_lookup,
)
from rules_lawyer.retrieval.rerank import BgeReranker
from tests.eval_harness import retrievers as fake

EXAMPLE = (
    Path(__file__).resolve().parents[1] / "eval_harness" / "fixtures" / "example.toml"
)

DOC = "fake:doc:1st@2026-01-01"
# 假 chunk：名稱 → （範圍、放進 prompt 的文字）。文字是這裡自己寫的，不對應任何語料
CHUNKS = {
    "A": ((0, 10), "Fake Rules\nalpha bravo charlie"),
    "B": ((10, 20), "Fake Rules\ndelta echo"),
    "C": ((20, 30), "Fake Rules\nfoxtrot golf hotel india"),
    "D": ((30, 40), "Fake Rules\njuliet kilo"),
    "E": ((40, 50), "Fake Rules\nlima mike november"),
}
TEXT = {name: text for name, (_, text) in CHUNKS.items()}
NAME_OF_TEXT = {text: name for name, text in TEXT.items()}


def result(name: str, rank: int = 1, score: float | None = None) -> dict[str, Any]:
    (start, end), text = CHUNKS[name]
    out: dict[str, Any] = {
        "rank": rank,
        "doc": DOC,
        "spans": [[start, end]],
        "tokens": len(text.split()),
    }
    if score is not None:
        out["score"] = score
    return out


class FakeUpstream:
    """依固定順序回傳假 chunk 的檢索器，記下每次被要求的筆數。"""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = list(names)
        self.calls: list[tuple[str, int]] = []

    def __call__(self, query: str, n: int) -> list[dict[str, Any]]:
        self.calls.append((query, n))
        return [
            result(name, rank, score=1.0 / rank)
            for rank, name in enumerate(self.names[:n], start=1)
        ]


class FakeScorer:
    """假的打分函式與長度算法，記下收到的每一組（題目，文字）。"""

    def __init__(
        self, scores: dict[str, float] | None = None, *, max_length: int = 512
    ) -> None:
        self.scores = scores or {}
        self.max_length = max_length
        self.scored: list[tuple[str, str]] = []
        self.counted: list[tuple[str, str]] = []

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        self.scored.extend(pairs)
        out = []
        for query, text in pairs:
            if text in self.scores:
                out.append(self.scores[text])
            else:
                out.append(float(len(set(query.split()) & set(text.split()))))
        return out

    def count_tokens(self, pairs: Sequence[tuple[str, str]]) -> list[int]:
        self.counted.extend(pairs)
        return [len(q.split()) + len(t.split()) + 2 for q, t in pairs]


def by_name(scores: dict[str, float]) -> dict[str, float]:
    return {TEXT[name]: score for name, score in scores.items()}


def text_of(r: dict[str, Any]) -> str:
    return text_lookup(
        [{"doc": DOC, "start": s, "end": e, "text": t} for (s, e), t in CHUNKS.values()]
    )(r)


def names(results: Sequence[dict[str, Any]]) -> list[str]:
    starts = {span[0]: name for name, (span, _) in CHUNKS.items()}
    return [starts[r["spans"][0][0]] for r in results]


# ---------------------------------------------------------------------------
# 排序：集合不增不減、分數由高到低、同分維持上游順序、候選數
# ---------------------------------------------------------------------------


def test_fake_scorer_satisfies_protocol() -> None:
    assert isinstance(FakeScorer(), Scorer)


def test_defaults_follow_t32() -> None:
    reranker = RerankRetriever(FakeUpstream("AB"), text_of, FakeScorer())
    assert reranker.candidates == DEFAULT_CANDIDATES == 100


def test_returned_chunks_are_exactly_the_upstream_candidates() -> None:
    upstream = FakeUpstream("ABCDE")
    scorer = FakeScorer(by_name({"A": 0.1, "B": 0.5, "C": -2.0, "D": 3.0, "E": 0.0}))
    out = RerankRetriever(upstream, text_of, scorer, candidates=5)("q")

    candidates = upstream("q", 5)
    key = lambda r: (r["doc"], tuple(map(tuple, r["spans"])), r["tokens"])  # noqa: E731
    assert sorted(map(key, out)) == sorted(map(key, candidates))
    assert len(out) == len(candidates)  # 不增不減，也沒有重複


def test_sorted_by_score_descending() -> None:
    scorer = FakeScorer(by_name({"A": 0.1, "B": 0.5, "C": -2.0, "D": 3.0, "E": 0.0}))
    out = RerankRetriever(FakeUpstream("ABCDE"), text_of, scorer)("q")

    assert names(out) == ["D", "B", "A", "E", "C"]
    assert [r["score"] for r in out] == [3.0, 0.5, 0.1, 0.0, -2.0]
    assert [r["rank"] for r in out] == [1, 2, 3, 4, 5]
    assert [r["upstream_rank"] for r in out] == [4, 2, 1, 5, 3]
    parse_results(out)  # 符合 eval.harness 的檢索結果格式


def test_ties_keep_upstream_order() -> None:
    # B、D、E 同分（1.0），A、C 同分（0.0）：各自維持上游的順序
    scorer = FakeScorer(by_name({"A": 0.0, "B": 1.0, "C": 0.0, "D": 1.0, "E": 1.0}))
    out = RerankRetriever(FakeUpstream("EBDCA"), text_of, scorer)("q")
    assert names(out) == ["E", "B", "D", "C", "A"]

    # 上游的順序換了，同分的順序跟著換
    out = RerankRetriever(FakeUpstream("DABEC"), text_of, scorer)("q")
    assert names(out) == ["D", "B", "E", "A", "C"]


def test_all_ties_return_upstream_order() -> None:
    scorer = FakeScorer(by_name(dict.fromkeys("ABCDE", 0.25)))
    out = RerankRetriever(FakeUpstream("CAEBD"), text_of, scorer)("q")
    assert names(out) == list("CAEBD")


@pytest.mark.parametrize("candidates", [1, 3, 5, 100])
def test_candidates_sets_how_many_upstream_returns(candidates: int) -> None:
    upstream = FakeUpstream("ABCDE")
    scorer = FakeScorer()
    out = RerankRetriever(upstream, text_of, scorer, candidates=candidates)("q")

    assert upstream.calls == [("q", candidates)]
    assert len(out) == min(candidates, 5)
    assert len(scorer.scored) == min(candidates, 5)


def test_upstream_that_returns_too_many_is_cut_to_candidates() -> None:
    upstream = FakeUpstream("ABCDE")
    out = RerankRetriever(
        lambda q, n: upstream(q, 5), text_of, FakeScorer(), candidates=2
    )("q")
    assert sorted(names(out)) == ["A", "B"]


def test_call_limit_only_cuts_the_output() -> None:
    upstream = FakeUpstream("ABCDE")
    scorer = FakeScorer(by_name({"A": 0.1, "B": 0.5, "C": -2.0, "D": 3.0, "E": 0.0}))
    reranker = RerankRetriever(upstream, text_of, scorer, candidates=5)
    out = reranker("q", 2)
    assert names(out) == ["D", "B"]
    assert upstream.calls == [("q", 5)]  # 仍然向上游要 candidates 筆、全部打分
    assert len(scorer.scored) == 5


def test_upstream_score_is_kept_for_analysis() -> None:
    out = RerankRetriever(FakeUpstream("AB"), text_of, FakeScorer())("q")
    assert {r["upstream_rank"]: r["upstream_score"] for r in out} == {1: 1.0, 2: 0.5}

    # 上游沒有給 score（例如 tests/eval_harness 的假檢索器）時是 None
    out = RerankRetriever(
        lambda q, n: [{"rank": 1, "doc": DOC, "spans": [[0, 10]], "tokens": 4}],
        text_of,
        FakeScorer(),
    )("q")
    assert out[0]["upstream_score"] is None


def test_empty_upstream() -> None:
    scorer = FakeScorer()
    reranker = RerankRetriever(lambda q, n: [], text_of, scorer)
    assert reranker("q") == []
    assert scorer.scored == []
    assert reranker.truncated_pairs == 0


# ---------------------------------------------------------------------------
# 打分函式的輸入：題目原文與取文字函式回傳的文字
# ---------------------------------------------------------------------------


def test_scorer_receives_query_and_text_of_output() -> None:
    seen: list[dict[str, Any]] = []

    def custom_text_of(r: dict[str, Any]) -> str:
        seen.append(r)
        return f"TEXT<{r['spans'][0][0]}>"

    query = "  Can a unit  move twice?  "  # 原文照送，不去空白、不改寫
    scorer = FakeScorer()
    RerankRetriever(FakeUpstream("CAB"), custom_text_of, scorer)(query)

    assert scorer.scored == [
        (query, "TEXT<20>"),
        (query, "TEXT<0>"),
        (query, "TEXT<10>"),
    ]
    assert scorer.counted == scorer.scored  # 長度算的也是同樣的組
    assert [r["spans"] for r in seen] == [[[20, 30]], [[0, 10]], [[10, 20]]]


def test_text_lookup_returns_chunk_text_with_prefix() -> None:
    scorer = FakeScorer()
    RerankRetriever(FakeUpstream("BA"), text_of, scorer)("bravo")
    assert scorer.scored == [("bravo", TEXT["B"]), ("bravo", TEXT["A"])]


def test_text_lookup_accepts_chunk_objects() -> None:
    from rules_lawyer.ingest import Chunk

    chunk = Chunk(doc=DOC, index=0, start=0, end=10, tokens=4, text=TEXT["A"])
    assert text_lookup([chunk])(result("A")) == TEXT["A"]


def test_text_lookup_unknown_chunk() -> None:
    lookup = text_lookup([])
    with pytest.raises(KeyError, match="同一組"):
        lookup(result("A"))


def test_text_of_must_return_str() -> None:
    reranker = RerankRetriever(FakeUpstream("A"), lambda r: None, FakeScorer())
    with pytest.raises(TypeError, match="字串"):
        reranker("q")


# ---------------------------------------------------------------------------
# 截斷計數（假的長度算法：題目字數 + chunk 字數 + 2）
# ---------------------------------------------------------------------------


def test_truncated_pairs_are_reported() -> None:
    # 題目 2 個字；A 5 字、B 4 字、C 6 字、D 4 字、E 5 字（含前綴的 2 字）→ 長度 9、8、10、8、9
    scorer = FakeScorer(max_length=8)
    reranker = RerankRetriever(FakeUpstream("ABCDE"), text_of, scorer)

    reranker("two words")
    assert reranker.last_truncated == 3  # A、C、E 超過 8
    assert reranker.truncated_pairs == 3
    assert reranker.scored_pairs == 5

    reranker("one")  # 長度 8、7、9、7、8 → 只有 C 超過
    assert reranker.last_truncated == 1
    assert reranker.truncated_pairs == 4  # 累計
    assert reranker.scored_pairs == 10

    reranker.reset_counts()
    assert (reranker.truncated_pairs, reranker.scored_pairs) == (0, 0)


def test_no_truncation_when_max_length_is_large_enough() -> None:
    reranker = RerankRetriever(
        FakeUpstream("ABCDE"), text_of, FakeScorer(max_length=10)
    )
    reranker("two words")  # 最長 10，等於 max_length 不算截斷
    assert reranker.truncated_pairs == 0


# ---------------------------------------------------------------------------
# 錯誤處理
# ---------------------------------------------------------------------------


class WrongCountScorer(FakeScorer):
    def score(self, pairs):
        return [0.0]


class NanScorer(FakeScorer):
    def score(self, pairs):
        return [float("nan")] * len(pairs)


class WrongLengthScorer(FakeScorer):
    def count_tokens(self, pairs):
        return []


@pytest.mark.parametrize(
    ("scorer", "message"),
    [
        (WrongCountScorer(), "分數"),
        (NanScorer(), "NaN"),
        (WrongLengthScorer(), "count_tokens"),
    ],
)
def test_bad_scorer_output(scorer, message) -> None:
    with pytest.raises(RerankError, match=message):
        RerankRetriever(FakeUpstream("AB"), text_of, scorer)("q")


def test_single_number_score_is_accepted() -> None:
    class SingleScorer(FakeScorer):
        def score(self, pairs):
            return 0.5

    out = RerankRetriever(FakeUpstream("A"), text_of, SingleScorer())("q")
    assert out[0]["score"] == 0.5


@pytest.mark.parametrize("candidates", [0, -1, 1.5, True, None])
def test_rejects_bad_candidates(candidates) -> None:
    with pytest.raises(ValueError, match="candidates"):
        RerankRetriever(FakeUpstream("A"), text_of, FakeScorer(), candidates=candidates)


def test_rejects_scorer_without_max_length() -> None:
    with pytest.raises(ValueError, match="max_length"):
        RerankRetriever(FakeUpstream("A"), text_of, FakeScorer(max_length=0))


@pytest.mark.parametrize("k", [0, -1, 1.5, True])
def test_rejects_bad_call_limit(k) -> None:
    with pytest.raises(ValueError, match="回傳筆數"):
        RerankRetriever(FakeUpstream("A"), text_of, FakeScorer())("q", k)


# ---------------------------------------------------------------------------
# 上游是 HybridRetriever 或 tests/eval_harness 的假檢索器
# ---------------------------------------------------------------------------


def test_wraps_hybrid_retriever() -> None:
    lexical = FakeUpstream("ABCDE")
    vector = FakeUpstream("EDCBA")
    hybrid = HybridRetriever(lexical, vector, depth=5)
    scorer = FakeScorer(by_name({"A": 0.1, "B": 0.5, "C": -2.0, "D": 3.0, "E": 0.0}))
    out = RerankRetriever(hybrid, text_of, scorer, candidates=3)("q")

    # HybridRetriever 的第二個參數是回傳筆數：只取融合後的前 3 筆來 rerank
    fused = hybrid("q", 3)
    assert sorted(names(out)) == sorted(names(fused))
    assert [r["score"] for r in out] == sorted((r["score"] for r in out), reverse=True)
    parse_results(out)


def fake_chunk_text(r: dict[str, Any]) -> str:
    doc = r["doc"]
    (start, end) = r["spans"][0]
    for chunk_doc, chunk_start, chunk_end, text in fake.CHUNKS:
        if (chunk_doc, chunk_start, chunk_end) == (doc, start, end):
            return text
    raise KeyError(r)


def test_scores_with_harness() -> None:
    dataset = load_dataset(EXAMPLE)
    reranker = RerankRetriever(fake.lexical, fake_chunk_text, FakeScorer())
    report = evaluate(dataset, reranker, EvalConfig(retriever="test:rerank"))
    assert report["summary"]["questions"] == len(dataset.select(split="dev"))
    assert reranker.truncated_pairs == 0


# ---------------------------------------------------------------------------
# RerankerConfig 與 BgeReranker（假的模型物件，不載入模型）
# ---------------------------------------------------------------------------


def test_config_defaults_match_t16_measurement() -> None:
    cfg = RerankerConfig()
    assert cfg.model_name == "BAAI/bge-reranker-v2-m3"
    assert cfg.use_fp16 is True
    assert (cfg.max_length, cfg.batch_size) == (1024, 16)
    assert (DEFAULT_RERANK_MAX_LENGTH, DEFAULT_RERANK_BATCH_SIZE) == (1024, 16)
    assert cfg.max_length * cfg.batch_size <= cfg.max_tokens_per_batch == 16_384


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"max_length": 0}, "max_length"),
        ({"batch_size": True}, "batch_size"),
        ({"max_length": 9000, "max_tokens_per_batch": 10**6}, "上限"),
        ({"max_length": 2048, "batch_size": 16}, "max_tokens_per_batch"),
    ],
)
def test_config_rejects_bad_values(kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        RerankerConfig(**kwargs)


class FakeTokenizer:
    """以空白分隔的字數當 token 數：一組 = <s> 題目 </s></s> 文字 </s>，特殊 token 4 個。"""

    def __call__(self, queries, passages, *, add_special_tokens, truncation):
        assert add_special_tokens is True and truncation is False
        return {
            "input_ids": [
                [0] * (len(q.split()) + len(p.split()) + 4)
                for q, p in zip(queries, passages, strict=True)
            ]
        }


class FakeFlagReranker:
    def __init__(self) -> None:
        self.tokenizer = FakeTokenizer()
        self.calls: list[tuple[list[tuple[str, str]], dict[str, Any]]] = []

    def compute_score(self, pairs, **kwargs):
        self.calls.append((pairs, kwargs))
        if len(pairs) == 1:
            return 0.75  # FlagEmbedding 的舊版本只有一組時回傳單一數字
        return [float(i) for i in range(len(pairs))]


def test_bge_reranker_passes_limits_to_model() -> None:
    model = FakeFlagReranker()
    reranker = BgeReranker(RerankerConfig(max_length=512, batch_size=8), model=model)
    assert isinstance(reranker, Scorer)
    assert reranker.max_length == 512

    pairs = [("q one", "alpha bravo"), ("q one", "charlie")]
    assert reranker.score(pairs) == [0.0, 1.0]
    assert model.calls == [
        (pairs, {"batch_size": 8, "max_length": 512, "normalize": False})
    ]
    assert reranker.score(pairs[:1]) == [0.75]
    assert reranker.score([]) == []


def test_bge_reranker_counts_pair_tokens_without_truncation() -> None:
    reranker = BgeReranker(model=FakeFlagReranker())
    assert reranker.count_tokens([("q one", "alpha bravo"), ("q", "c")]) == [8, 6]
    assert reranker.count_tokens([]) == []


def test_bge_reranker_in_retriever_reports_truncation() -> None:
    # FakeTokenizer：題目 2 字、A 5 字 → 11；B 4 字 → 10
    reranker = RerankRetriever(
        FakeUpstream("AB"),
        text_of,
        BgeReranker(
            RerankerConfig(max_length=10, batch_size=1), model=FakeFlagReranker()
        ),
    )
    reranker("two words")
    assert reranker.truncated_pairs == 1
