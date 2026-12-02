"""T43a 測試共用的假條文：一本自己寫的「腳踏車規則書」，不對應任何語料。

條文的標題樣式與 w40k 相同（全大寫標題 + 空白 + 兩位數.兩位數），但內容全是虛構的。
chunk 以「一條條文一塊」切，只有 01.03 切成三塊，用來測每條最多帶幾塊。
"""

from __future__ import annotations

from dataclasses import dataclass

from rules_lawyer.retrieval import RuleIndex, parse_rule_sections

DOC = "fake:bike-rules:1st@2026-01-01"
OTHER = "fake:bike-cards:1st@2026-01-01"

HEADING_PATTERN = (
    r"^(?:\d+\. )?(?P<title>[A-Z\[][A-Z0-9 \-‑\[\]'’,/&+:!?()]*?)"
    r"\s+(?P<number>\d{2}\.\d{2})[\x08\s]*$"
)
REFERENCE_PATTERN = r"(?<![\d.])(?P<number>\d{2}\.\d{2})(?!\.?\d)"

LINES = [
    "FAKE BICYCLE RULEBOOK",
    "RIDING BASICS 01.01",
    "Keep both hands on the bars unless a rule says otherwise.",
    "PUNCTURES 01.02",
    "A rider with a flat tyre stops at once and follows 02.01. See also 09.99.",
    "TOUR-DE-FORCE 01.03 ",
    "First part of a long rule.",
    "Second part of a long rule.",
    "Third part of a long rule.",
    "1. PATCH KITS 02.01",
    "Apply the patch in two steps: clean the tube, then press the patch (02.01).",
    "KITS 02.02",
    "A kit holds three patches.",
    "PATCH KITS 02.01",
    "Repeated heading on the next page; still the same rule.",
]
TEXT = "\n".join(LINES)


@dataclass(frozen=True)
class FakeChunk:
    doc: str
    start: int
    end: int
    tokens: int
    text: str


def line_span(first: int, last: int) -> tuple[int, int]:
    """第 `first` 到第 `last` 行（含）的範圍，行號從 0 起算。"""
    starts = [0]
    for line in LINES:
        starts.append(starts[-1] + len(line) + 1)
    return starts[first], starts[last] + len(LINES[last])


def make_chunk(first: int, last: int, tokens: int = 10) -> FakeChunk:
    start, end = line_span(first, last)
    return FakeChunk(DOC, start, end, tokens, TEXT[start:end])


# 名稱 → chunk
CHUNKS = {
    "title": make_chunk(0, 0),
    "01.01": make_chunk(1, 2),
    "01.02": make_chunk(3, 4),
    "01.03a": make_chunk(5, 6),
    "01.03b": make_chunk(7, 7),
    "01.03c": make_chunk(8, 8),
    "02.01": make_chunk(9, 10),
    "02.02": make_chunk(11, 12),
    "02.01-repeat": make_chunk(13, 14),
}
# 另一份文件（例如數據卡）的 chunk：不屬於任何條文
CARD = FakeChunk(OTHER, 0, 40, 10, "A card that mentions punctures and 01.02.")


def build_index() -> RuleIndex:
    sections = parse_rule_sections(DOC, TEXT, HEADING_PATTERN)
    return RuleIndex(sections, [*CHUNKS.values(), CARD])


def result(chunk: FakeChunk, rank: int) -> dict:
    return {
        "rank": rank,
        "doc": chunk.doc,
        "spans": [[chunk.start, chunk.end]],
        "tokens": chunk.tokens,
        "score": 1.0 / rank,
    }


def results_of(*chunks: FakeChunk) -> list[dict]:
    return [result(c, i) for i, c in enumerate(chunks, start=1)]


def name_of(item: dict) -> str:
    """結果對回 `CHUNKS` 的名稱（`CARD` 是 "card"）。"""
    key = (item["doc"], tuple(tuple(s) for s in item["spans"]))
    for name, chunk in CHUNKS.items():
        if key == (chunk.doc, ((chunk.start, chunk.end),)):
            return name
    if key == (CARD.doc, ((CARD.start, CARD.end),)):
        return "card"
    raise AssertionError(f"不認得的結果 {item}")


def text_of(item: dict) -> str:
    name = name_of(item)
    return CARD.text if name == "card" else CHUNKS[name].text
