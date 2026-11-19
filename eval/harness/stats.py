"""配對比較：逐題的勝／負／平與 exact McNemar 檢定（ADR-0001 第 11 節、plan.md 3.3）。

exact McNemar 只看結果不同的題目（discordant pairs）：在虛無假設下，A 勝的題數
`b` 服從 Binomial(b + c, 0.5)。雙尾 p 值是

    p = min(1, 2 × P(X <= min(b, c)))，X ~ Binomial(b + c, 0.5)

`b + c = 0` 時 p = 1。與 `statsmodels.stats.contingency_tables.mcnemar(exact=True)`、
`scipy.stats.binomtest(b, b + c, 0.5)` 的雙尾 p 值相同；這裡用標準函式庫的整數運算實作，
不增加依賴。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import comb
from typing import Any


def exact_mcnemar(b: int, c: int) -> float:
    """exact McNemar 的雙尾 p 值。`b`、`c` 是兩邊各自勝的題數。"""
    if b < 0 or c < 0:
        raise ValueError("勝負題數不能是負數")
    n = b + c
    if n == 0:
        return 1.0
    tail = Fraction(sum(comb(n, i) for i in range(min(b, c) + 1)), 2**n)
    return float(min(Fraction(1), 2 * tail))


@dataclass(frozen=True, slots=True)
class PairedComparison:
    """兩個系統在同一批題目上的逐題比較。勝負以 A 的角度記。"""

    wins: tuple[str, ...]  # A 命中、B 未命中
    losses: tuple[str, ...]  # A 未命中、B 命中
    ties_both_hit: tuple[str, ...]
    ties_both_miss: tuple[str, ...]

    @property
    def p_value(self) -> float:
        return exact_mcnemar(len(self.wins), len(self.losses))

    def to_json(self) -> dict[str, Any]:
        return {
            "n": len(self.wins)
            + len(self.losses)
            + len(self.ties_both_hit)
            + len(self.ties_both_miss),
            "wins": len(self.wins),
            "losses": len(self.losses),
            "ties": len(self.ties_both_hit) + len(self.ties_both_miss),
            "mcnemar_exact_p": self.p_value,
            "ids": {
                "wins": list(self.wins),
                "losses": list(self.losses),
                "ties_both_hit": list(self.ties_both_hit),
                "ties_both_miss": list(self.ties_both_miss),
            },
        }


def paired_compare(a: Mapping[str, bool], b: Mapping[str, bool]) -> PairedComparison:
    """逐題比較。`a`、`b` 是題目 ID → 是否命中，兩邊的題目集合必須相同。"""
    if set(a) != set(b):
        only_a = sorted(set(a) - set(b))
        only_b = sorted(set(b) - set(a))
        raise ValueError(f"兩邊的題目不同：只在 A {only_a}，只在 B {only_b}")
    wins, losses, both_hit, both_miss = [], [], [], []
    for qid in sorted(a):
        match a[qid], b[qid]:
            case True, False:
                wins.append(qid)
            case False, True:
                losses.append(qid)
            case True, True:
                both_hit.append(qid)
            case _:
                both_miss.append(qid)
    return PairedComparison(
        wins=tuple(wins),
        losses=tuple(losses),
        ties_both_hit=tuple(both_hit),
        ties_both_miss=tuple(both_miss),
    )
