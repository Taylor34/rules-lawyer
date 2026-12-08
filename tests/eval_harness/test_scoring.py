"""scoring.py：範圍覆蓋的計分。主要驗收是 T14 的手算 golden（tests/golden/span_coverage.json）。

golden 是人手算的標準答案，只讀不改；這裡的比較一律用 `==`，不放寬容差。
"""

import json
from pathlib import Path

import pytest

from eval.harness.scoring import (
    THRESHOLDS,
    Cutoff,
    Required,
    ResultError,
    Retrieved,
    Span,
    covered_chars,
    parse_results,
    score_cutoff,
    truncate,
)

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "span_coverage.json"
_GOLDEN = json.loads(GOLDEN.read_text(encoding="utf-8"))
CASES = _GOLDEN["cases"]


def _required(raw: dict) -> Required:
    return Required(
        primary=Span(**raw["primary"]), alts=tuple(Span(**alt) for alt in raw["alt"])
    )


def test_golden_has_all_hand_computed_cases() -> None:
    # golden 的題數與門檻是 T14 定的；變了代表 golden 被改過，要重新確認
    assert len(CASES) == 12
    assert _GOLDEN["rules"]["thresholds"] == list(THRESHOLDS)


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_matches_golden(case: dict) -> None:
    given = case["input"]
    score = score_cutoff(
        parse_results(given["results"]),
        [_required(item) for item in given["required"]],
        Cutoff(**given["cutoff"]),
    ).to_json()
    got = {
        key: score[key] for key in ("included_ranks", "passages", "hit", "found_ratio")
    }
    assert got == case["expected"]


# ---------------------------------------------------------------------------
# 截斷


def _results(*tokens: int) -> tuple[Retrieved, ...]:
    return tuple(
        Retrieved(
            rank=rank, doc="fake:A", spans=((rank * 10, rank * 10 + 5),), tokens=t
        )
        for rank, t in enumerate(tokens, start=1)
    )


def test_token_budget_does_not_skip_to_smaller_results() -> None:
    included = truncate(_results(40, 30, 40, 10), Cutoff(token_budget=100))
    assert [r.rank for r in included] == [1, 2]


def test_token_budget_zero_includes_zero_token_results_only() -> None:
    included = truncate(_results(0, 0, 1, 0), Cutoff(token_budget=0))
    assert [r.rank for r in included] == [1, 2]


def test_k_larger_than_results() -> None:
    assert len(truncate(_results(1, 1), Cutoff(k=5))) == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"k": 1, "token_budget": 1},
        {"k": 0},
        {"k": -1},
        {"token_budget": -1},
        {"k": True},
    ],
)
def test_cutoff_rejects_bad_values(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        Cutoff(**kwargs)


def test_cutoff_keys() -> None:
    assert Cutoff(k=5).key == "k=5"
    assert Cutoff(token_budget=1024).key == "tokens=1024"


# ---------------------------------------------------------------------------
# 覆蓋率


def test_covered_chars_merges_overlaps_and_ignores_other_docs() -> None:
    results = (
        Retrieved(1, "fake:A", ((0, 30), (20, 50)), 1),
        Retrieved(2, "fake:B", ((0, 100),), 1),
        Retrieved(3, "fake:A", ((49, 60), (70, 80)), 1),
    )
    # [10, 75) 中：[10, 60) 50 字 + [70, 75) 5 字
    assert covered_chars(Span("fake:A", 10, 75), results) == 55


def test_adjacent_half_open_spans_do_not_overlap() -> None:
    results = (Retrieved(1, "fake:A", ((0, 10),), 1),)
    assert covered_chars(Span("fake:A", 10, 20), results) == 0


def test_threshold_comparison_is_exact() -> None:
    # 1/3 的覆蓋率：浮點的 0.333… 不能被當成 >= 1/3 以外的門檻
    results = (Retrieved(1, "fake:A", ((0, 1),), 1),)
    score = score_cutoff(
        results, [Required(Span("fake:A", 0, 3))], Cutoff(k=1), thresholds=(1 / 3, 0.34)
    )
    assert score.passages[0].found == {1 / 3: True, 0.34: False}


# ---------------------------------------------------------------------------
# 版本干擾


def test_old_passages_interference() -> None:
    results = (
        Retrieved(1, "fake:new", ((0, 100),), 10),
        Retrieved(2, "fake:old", ((0, 40),), 10),
    )
    required = [Required(Span("fake:new", 10, 20))]
    old = [
        Required(Span("fake:old", 0, 50), alts=(Span("fake:old", 200, 210),)),
        Required(Span("fake:old", 300, 310)),
    ]
    k1 = score_cutoff(results, required, Cutoff(k=1), old=old).to_json()
    assert k1["old"]["interfered"] == {"1.0": False, "0.5": False}
    k2 = score_cutoff(results, required, Cutoff(k=2), old=old)
    # 第一個舊版段落覆蓋 40/50 = 0.8：門檻 0.5 找到、1.0 沒找到
    assert k2.old_found(0.5) == 1
    assert k2.old_found(1.0) == 0
    assert k2.to_json()["old"]["interfered"] == {"1.0": False, "0.5": True}


def test_no_old_key_without_old_passages() -> None:
    results = (Retrieved(1, "fake:A", ((0, 10),), 1),)
    score = score_cutoff(results, [Required(Span("fake:A", 0, 5))], Cutoff(k=1))
    assert "old" not in score.to_json()


def test_question_without_required_passages_is_not_scored() -> None:
    with pytest.raises(ValueError):
        score_cutoff((), [], Cutoff(k=1))


# ---------------------------------------------------------------------------
# 檢索結果的格式


def test_parse_results_accepts_mappings_and_dataclasses() -> None:
    parsed = parse_results(
        [
            {"rank": 1, "doc": "fake:A", "spans": [[0, 5]], "tokens": 3},
            Retrieved(2, "fake:A", ((5, 9),), 2),
        ]
    )
    assert parsed[0] == Retrieved(1, "fake:A", ((0, 5),), 3)
    assert parsed[1].rank == 2


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([{"rank": 2, "doc": "d", "spans": [[0, 1]], "tokens": 1}], "應為 1"),
        ([{"rank": 1, "doc": "d", "spans": [[0, 1]]}], "tokens"),
        ([{"rank": 1, "doc": "d", "spans": [[5, 5]], "tokens": 1}], "範圍不合法"),
        ([{"rank": 1, "doc": "d", "spans": [], "tokens": 1}], "沒有範圍"),
        ([{"rank": 1, "doc": "", "spans": [[0, 1]], "tokens": 1}], "doc"),
        ([{"rank": 1, "doc": "d", "spans": [[0, 1]], "tokens": -1}], "tokens"),
        ([{"rank": 1, "doc": "d", "spans": [0, 1], "tokens": 1}], "spans"),
        (["not a result"], "型別"),
    ],
)
def test_parse_results_rejects_bad_input(raw: list, message: str) -> None:
    with pytest.raises(ResultError, match=message):
        parse_results(raw)
