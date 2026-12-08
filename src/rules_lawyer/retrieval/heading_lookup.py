"""標題直查（T43a）：題目裡出現條文標題時，把那一條直接帶進檢索結果的最前面。

做法照 experiments/2026-12-01-w40k-017-diagnosis/README.md 第 8 節，不呼叫 LLM：

1. 比對：題目與每個條文標題都先 `normalize_title`，標題在題目裡以完整詞出現就算對到
   （前後不能緊接英數字；中文字不算，因為題目是中文夾英文術語）。
   對到的範圍互相重疊時，留較長的標題（例如「normal move」被包在更長的標題裡就不算）。
2. 帶入：每一條最多帶 `max_chunks_per_section` 塊（超過時挑上游名次最前的，見
   `RuleIndex.select_chunks`）。對到的幾條依「這一條的 chunk 在上游結果的最佳名次」排，
   上游結果裡沒有的排在後面，依標題在題目裡出現的順序。
3. 組合：帶入的 chunk 放在最前面，接著是上游結果；上游裡已經帶入的 chunk 不重複。
   總筆數不超過上游的筆數（`limit` 沒給時），所以和上游一樣回傳 100 筆。

帶入的結果多一個欄位 `via: "heading"` 與 `rule`（條號），harness 不讀，給分析用。

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from .rule_sections import (
    RuleIndex,
    chunk_key,
    chunk_result,
    normalize_title,
    renumber,
    result_key,
    upstream_ranks,
)

# 每一條最多帶入幾塊：dev 的 11 版規則書 156 條裡有 152 條不超過 3 塊（T43a 的實驗紀錄）
DEFAULT_MAX_CHUNKS_PER_SECTION = 3


def match_headings(query: str, index: RuleIndex) -> list[str]:
    """題目裡出現的條文標題對到的條號，依標題在題目裡第一次出現的位置排，不重複。"""
    text = normalize_title(query)
    found: list[tuple[int, int, list[str]]] = []
    for title, numbers in index.titles.items():
        pattern = re.compile(
            r"(?<![A-Za-z0-9])" + re.escape(title) + r"(?![A-Za-z0-9])"
        )
        for match in pattern.finditer(text):
            found.append((match.start(), match.end(), numbers))
    # 長的先挑；和已挑的範圍重疊就丟掉
    found.sort(key=lambda f: (-(f[1] - f[0]), f[0]))
    taken: list[tuple[int, int, list[str]]] = []
    for start, end, numbers in found:
        if all(end <= s or start >= e for s, e, _ in taken):
            taken.append((start, end, numbers))
    taken.sort(key=lambda f: f[0])
    out: list[str] = []
    for _, _, numbers in taken:
        for number in numbers:
            if number not in out:
                out.append(number)
    return out


def inject_headings(
    query: str,
    results: Sequence[Any],
    index: RuleIndex,
    *,
    max_chunks_per_section: int = DEFAULT_MAX_CHUNKS_PER_SECTION,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """在上游結果 `results` 前面帶入題目點名的條文，回傳重新編號的結果。

    題目沒有對到任何標題時，回傳和 `results` 相同的內容（名次重新編號，筆數不變）。
    `limit` 是回傳的筆數上限，沒給就是 `len(results)`。
    """
    limit = len(results) if limit is None else limit
    numbers = match_headings(query, index)
    if not numbers:
        return renumber(results, limit)
    ranks = upstream_ranks(results)

    def best_rank(number: str) -> float:
        return min(
            (ranks.get(chunk_key(c), float("inf")) for c in index.chunks_of(number)),
            default=float("inf"),
        )

    order = sorted(range(len(numbers)), key=lambda i: (best_rank(numbers[i]), i))
    injected: list[dict[str, Any]] = []
    seen = set()
    for i in order:
        number = numbers[i]
        for chunk in index.select_chunks(number, ranks, max_chunks_per_section):
            key = chunk_key(chunk)
            if key in seen:
                continue
            seen.add(key)
            injected.append(chunk_result(chunk, via="heading", rule=number))
    rest = [r for r in results if result_key(r) not in seen]
    return renumber(injected + rest, limit)
