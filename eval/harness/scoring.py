"""範圍覆蓋的計分：截斷、覆蓋率、找到、命中、找到比例、版本干擾。

語意依 docs/adr/0001-eval-dataset-format.md 第 11 節，數值案例由
tests/golden/span_coverage.json（T14 的手算 golden）定案：

1. 截斷：前 k 名，或固定 token 預算（依排名累加，第一個會超過預算的結果與之後的全部不納入）。
2. 覆蓋率：位置的字元中，落在截斷後結果的範圍聯集內的比例；只算同一份文件，重疊只算一次。
3. 找到：主要位置或任何一個替代位置的覆蓋率大於或等於門檻。
4. 命中：所有必要段落都找到；另外報找到比例。

這裡只有純函式，不讀檔、不呼叫檢索器。門檻的比較用整數運算，避免浮點誤差
（例如 49/100 與 0.5 的比較）。
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

# 找到的門檻：完全覆蓋（主要指標）與部分覆蓋（診斷答案被切斷），ADR-0001 第 11 節
THRESHOLDS: tuple[float, ...] = (1.0, 0.5)


class ResultError(ValueError):
    """檢索結果的格式不對（缺欄位、排名不連續、範圍不合法）。"""


@dataclass(frozen=True, slots=True)
class Retrieved:
    """一筆檢索結果（一個 chunk）。

    - `rank`：從 1 起算的排名。
    - `doc`：完整文件 ID。
    - `spans`：chunk 在文字層的一個或多個 `[start, end)`。
    - `tokens`：chunk 實際放進 prompt 的 token 數（ADR-0001 第 11 節，2026-11-19 修訂）。
    """

    rank: int
    doc: str
    spans: tuple[tuple[int, int], ...]
    tokens: int

    def to_json(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "doc": self.doc,
            "spans": [list(span) for span in self.spans],
            "tokens": self.tokens,
        }


@dataclass(frozen=True, slots=True)
class Span:
    """評測集裡的一個位置：文件 ID 加上 `[start, end)`。"""

    doc: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Required:
    """一個必要段落（或舊版段落）：主要位置與替代位置。"""

    primary: Span
    alts: tuple[Span, ...] = ()


@dataclass(frozen=True, slots=True)
class Cutoff:
    """截斷方式：`k`（前 k 名）與 `token_budget`（固定 token 預算）恰好給一個。"""

    k: int | None = None
    token_budget: int | None = None

    def __post_init__(self) -> None:
        if (self.k is None) == (self.token_budget is None):
            raise ValueError("Cutoff 的 k 與 token_budget 要恰好給一個")
        value = self.k if self.k is not None else self.token_budget
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Cutoff 的值要是非負整數：{value!r}")
        if self.k == 0:
            raise ValueError("k 至少是 1")

    @property
    def key(self) -> str:
        """給輸出用的名稱，例如 `k=5`、`tokens=1024`。"""
        return f"k={self.k}" if self.k is not None else f"tokens={self.token_budget}"

    def to_json(self) -> dict[str, int]:
        if self.k is not None:
            return {"k": self.k}
        assert self.token_budget is not None
        return {"token_budget": self.token_budget}


def threshold_key(threshold: float) -> str:
    """門檻在輸出裡的鍵，與 golden 相同：`"1.0"`、`"0.5"`。"""
    return repr(float(threshold))


# ---------------------------------------------------------------------------
# 檢索結果的檢查與轉換


def parse_results(raw: Iterable[Any]) -> tuple[Retrieved, ...]:
    """把檢索器的輸出轉成 `Retrieved`，並檢查格式。

    每一項可以是 `Retrieved`，或有 `rank`、`doc`、`spans`、`tokens` 的 mapping。
    排名必須依序是 1、2、3…（不能重複、不能跳號），範圍必須 `0 <= start < end`。
    """
    results: list[Retrieved] = []
    for index, item in enumerate(raw, start=1):
        where = f"第 {index} 筆結果"
        if isinstance(item, Retrieved):
            result = item
        elif isinstance(item, Mapping):
            missing = [
                key for key in ("rank", "doc", "spans", "tokens") if key not in item
            ]
            if missing:
                raise ResultError(f"{where}缺少欄位：{', '.join(missing)}")
            try:
                spans = tuple((int(s), int(e)) for s, e in item["spans"])
            except (TypeError, ValueError) as error:
                raise ResultError(f"{where}的 spans 要是 [[start, end], …]") from error
            result = Retrieved(
                rank=item["rank"], doc=item["doc"], spans=spans, tokens=item["tokens"]
            )
        else:
            raise ResultError(f"{where}的型別不支援：{type(item).__name__}")
        _check_result(result, index, where)
        results.append(result)
    return tuple(results)


def _check_result(result: Retrieved, expected_rank: int, where: str) -> None:
    if not _is_int(result.rank) or result.rank != expected_rank:
        raise ResultError(f"{where}的 rank 是 {result.rank!r}，應為 {expected_rank}")
    if not isinstance(result.doc, str) or not result.doc:
        raise ResultError(f"{where}的 doc 要是非空字串")
    if not _is_int(result.tokens) or result.tokens < 0:
        raise ResultError(f"{where}的 tokens 要是非負整數：{result.tokens!r}")
    if not result.spans:
        raise ResultError(f"{where}沒有範圍")
    for start, end in result.spans:
        if start < 0 or end <= start:
            raise ResultError(f"{where}的範圍不合法：[{start}, {end})")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# 計分


def truncate(results: Sequence[Retrieved], cutoff: Cutoff) -> tuple[Retrieved, ...]:
    """依截斷方式取出算數的結果。`results` 要已依排名排好（`parse_results` 的輸出）。"""
    if cutoff.k is not None:
        return tuple(results[: cutoff.k])
    assert cutoff.token_budget is not None
    included: list[Retrieved] = []
    total = 0
    for result in results:
        total += result.tokens
        if total > cutoff.token_budget:
            break
        included.append(result)
    return tuple(included)


def covered_chars(position: Span, included: Sequence[Retrieved]) -> int:
    """位置的字元中，落在結果的範圍聯集內的字元數。只算同一份文件，重疊只算一次。"""
    clipped = sorted(
        (max(start, position.start), min(end, position.end))
        for result in included
        if result.doc == position.doc
        for start, end in result.spans
        if start < position.end and end > position.start
    )
    covered = 0
    current_start = current_end = None
    for start, end in clipped:
        if current_end is None or start > current_end:
            if current_end is not None:
                covered += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_end is not None:
        covered += current_end - current_start
    return covered


def coverage(position: Span, included: Sequence[Retrieved]) -> Fraction:
    """覆蓋率（精確分數）。位置長度是 0 時視為 0。"""
    length = position.end - position.start
    if length <= 0:
        return Fraction(0)
    return Fraction(covered_chars(position, included), length)


@dataclass(frozen=True, slots=True)
class PassageScore:
    """一個段落的計分：主要位置與每個替代位置的覆蓋率，與各門檻下是否找到。"""

    primary: Fraction
    alts: tuple[Fraction, ...]
    found: Mapping[float, bool]

    @property
    def best(self) -> Fraction:
        return max((self.primary, *self.alts))

    def to_json(self) -> dict[str, Any]:
        return {
            "coverage": {
                "primary": float(self.primary),
                "alt": [float(value) for value in self.alts],
            },
            "found": {threshold_key(t): found for t, found in self.found.items()},
        }


def score_passage(
    passage: Required,
    included: Sequence[Retrieved],
    thresholds: Sequence[float] = THRESHOLDS,
) -> PassageScore:
    primary = coverage(passage.primary, included)
    alts = tuple(coverage(alt, included) for alt in passage.alts)
    best = max((primary, *alts))
    found = {t: best >= Fraction(t).limit_denominator() for t in thresholds}
    return PassageScore(primary=primary, alts=alts, found=found)


@dataclass(frozen=True, slots=True)
class CutoffScore:
    """一題在一種截斷方式下的計分。"""

    cutoff: Cutoff
    included_ranks: tuple[int, ...]
    passages: tuple[PassageScore, ...]
    hit: Mapping[float, bool]
    found_ratio: Mapping[float, float]
    # 有舊版段落時才有：各門檻下找到的舊版段落數與是否受干擾
    old_passages: tuple[PassageScore, ...] | None = None

    def old_found(self, threshold: float) -> int:
        return sum(p.found[threshold] for p in self.old_passages or ())

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "cutoff": self.cutoff.to_json(),
            "included_ranks": list(self.included_ranks),
            "passages": [p.to_json() for p in self.passages],
            "hit": {threshold_key(t): v for t, v in self.hit.items()},
            "found_ratio": {threshold_key(t): v for t, v in self.found_ratio.items()},
        }
        if self.old_passages is not None:
            data["old"] = {
                "passages": [p.to_json() for p in self.old_passages],
                "interfered": {
                    threshold_key(t): self.old_found(t) > 0 for t in self.hit
                },
            }
        return data


def score_cutoff(
    results: Sequence[Retrieved],
    required: Sequence[Required],
    cutoff: Cutoff,
    *,
    old: Sequence[Required] | None = None,
    thresholds: Sequence[float] = THRESHOLDS,
) -> CutoffScore:
    """一題在一種截斷方式下的計分。`required` 不能是空的（無答案題不計分）。"""
    if not required:
        raise ValueError("沒有必要段落的題目不計分")
    included = truncate(results, cutoff)
    passages = tuple(score_passage(p, included, thresholds) for p in required)
    hit = {t: all(p.found[t] for p in passages) for t in thresholds}
    found_ratio = {
        t: sum(p.found[t] for p in passages) / len(passages) for t in thresholds
    }
    old_passages = (
        tuple(score_passage(p, included, thresholds) for p in old)
        if old is not None
        else None
    )
    return CutoffScore(
        cutoff=cutoff,
        included_ranks=tuple(r.rank for r in included),
        passages=passages,
        hit=hit,
        found_ratio=found_ratio,
        old_passages=old_passages,
    )
