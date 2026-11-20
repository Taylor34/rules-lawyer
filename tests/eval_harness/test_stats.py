"""stats.py：exact McNemar 與逐題的勝負平。

已知值取自 ADR-0001 第 11 節的檢定力說明（6 勝 0 負 0.031、5 勝 0 負 0.063、8 勝 1 負 0.039），
以及二項分布的手算：p = 2 × Σ_{i<=min(b,c)} C(n, i) / 2^n。
"""

import pytest

from eval.harness.stats import exact_mcnemar, paired_compare


@pytest.mark.parametrize(
    ("b", "c", "expected"),
    [
        (6, 0, 2 / 64),  # 0.03125
        (5, 0, 2 / 32),  # 0.0625
        (8, 1, 2 * (1 + 9) / 512),  # 0.0390625
        (0, 0, 1.0),
        (3, 3, 1.0),  # 2 × P(X <= 3) > 1，上限 1
        (1, 0, 1.0),
        (2, 7, 2 * (1 + 9 + 36) / 512),  # 0.1796875
    ],
)
def test_exact_mcnemar_known_values(b: int, c: int, expected: float) -> None:
    assert exact_mcnemar(b, c) == pytest.approx(expected, abs=1e-15)


def test_exact_mcnemar_is_symmetric() -> None:
    for b in range(12):
        for c in range(12):
            assert exact_mcnemar(b, c) == exact_mcnemar(c, b)


def test_exact_mcnemar_rejects_negative() -> None:
    with pytest.raises(ValueError):
        exact_mcnemar(-1, 2)


def test_paired_compare_lists_ids() -> None:
    a = {"q1": True, "q2": False, "q3": True, "q4": False, "q5": True}
    b = {"q1": False, "q2": True, "q3": True, "q4": False, "q5": False}
    result = paired_compare(a, b)
    assert result.wins == ("q1", "q5")
    assert result.losses == ("q2",)
    assert result.ties_both_hit == ("q3",)
    assert result.ties_both_miss == ("q4",)
    data = result.to_json()
    assert (data["n"], data["wins"], data["losses"], data["ties"]) == (5, 2, 1, 2)
    assert data["mcnemar_exact_p"] == 1.0


def test_paired_compare_requires_same_questions() -> None:
    with pytest.raises(ValueError, match="兩邊的題目不同"):
        paired_compare({"q1": True}, {"q2": True})
