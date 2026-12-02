"""順著條號展開（T43a）：檢索到的條文引用了別的條號時，把被引用的條文接在它後面。

做法照 experiments/2026-12-01-w40k-017-diagnosis/README.md 第 8 節，不呼叫 LLM：

1. 種子：上游結果的前 `seeds` 名（預設 5，也就是放進 prompt 的筆數）。
2. 引用：在種子 chunk 的文字（`text_of`，和 rerank 打分用的相同）裡找 `reference_pattern`
   （具名群組 `number`）。這個 chunk 自己所屬的條號不算引用（chunk 開頭的標題行就有自己的條號）；
   索引裡沒有的條號（例如只是章名的 `08.00`）不展開。
3. 帶入：每個被引用的條號最多帶 `max_chunks_per_section` 塊（挑法見 `RuleIndex.select_chunks`），
   緊接在引用它的那一筆後面。已經排在前面的不重複；原本排在後面的移上來，原位置不再出現。
4. 只展開一層：帶進來的條文不再展開。總筆數不超過上游的筆數（`limit` 沒給時）。

帶入的結果多兩個欄位 `via: "reference"` 與 `rule`（條號），harness 不讀，給分析用。

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from .rule_sections import (
    RuleIndex,
    chunk_key,
    chunk_result,
    renumber,
    result_key,
    upstream_ranks,
)

# 種子：上游的前 5 名（v3 放進 prompt 的筆數）
DEFAULT_SEEDS = 5
DEFAULT_MAX_CHUNKS_PER_SECTION = 3


def find_references(text: str, reference_pattern: str | re.Pattern[str]) -> list[str]:
    """文字裡引用的條號，依出現順序、不重複。樣式要有具名群組 `number`。"""
    pattern = (
        re.compile(reference_pattern)
        if isinstance(reference_pattern, str)
        else reference_pattern
    )
    if "number" not in pattern.groupindex:
        raise ValueError("引用樣式缺少具名群組：number")
    out: list[str] = []
    for match in pattern.finditer(text):
        if match["number"] not in out:
            out.append(match["number"])
    return out


def expand_references(
    results: Sequence[Any],
    index: RuleIndex,
    text_of: Callable[[Any], str],
    *,
    reference_pattern: str | re.Pattern[str],
    seeds: int = DEFAULT_SEEDS,
    max_chunks_per_section: int = DEFAULT_MAX_CHUNKS_PER_SECTION,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """把前 `seeds` 名引用的條文接在引用者後面，回傳重新編號的結果。

    沒有任何可以展開的引用時，回傳和 `results` 相同的內容（名次重新編號，筆數不變）。
    """
    if not isinstance(seeds, int) or isinstance(seeds, bool) or seeds < 0:
        raise ValueError(f"seeds 要是非負整數，收到 {seeds!r}")
    limit = len(results) if limit is None else limit
    ranks = upstream_ranks(results)
    out: list[Any] = []
    seen = set()
    for position, result in enumerate(results):
        key = result_key(result)
        if key in seen:
            continue
        seen.add(key)
        out.append(result)
        if position >= seeds:
            continue
        own = set(index.numbers_of(result))
        for number in find_references(text_of(result), reference_pattern):
            if number in own or number not in index:
                continue
            for chunk in index.select_chunks(number, ranks, max_chunks_per_section):
                ckey = chunk_key(chunk)
                if ckey in seen:
                    continue
                seen.add(ckey)
                out.append(chunk_result(chunk, via="reference", rule=number))
    return renumber(out, limit)
