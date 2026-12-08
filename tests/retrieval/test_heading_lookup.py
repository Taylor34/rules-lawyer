"""標題直查（`match_headings`、`inject_headings`，T43a）與條文索引（`parse_rule_sections`、
`RuleIndex`）的測試（CI 跑）。

不需要 GPU 與 pgvector。條文是 `rule_fixtures.py` 自己寫的假規則書，不對應任何語料。
"""

import pytest

from eval.harness.scoring import parse_results
from rules_lawyer.retrieval import (
    RuleIndex,
    inject_headings,
    match_headings,
    normalize_title,
    parse_rule_sections,
)
from tests.retrieval.rule_fixtures import (
    CARD,
    CHUNKS,
    DOC,
    HEADING_PATTERN,
    TEXT,
    build_index,
    name_of,
    results_of,
)

# ---------------------------------------------------------------- 條文索引


def test_parse_rule_sections_finds_numbers_titles_and_ranges():
    sections = parse_rule_sections(DOC, TEXT, HEADING_PATTERN)
    assert [(s.number, s.title) for s in sections] == [
        ("01.01", "RIDING BASICS"),
        ("01.02", "PUNCTURES"),
        # 行尾多一個空白的標題也認得
        ("01.03", "TOUR-DE-FORCE"),
        # 「1. 」這種步驟編號不算標題的一部分
        ("02.01", "PATCH KITS"),
        ("02.02", "KITS"),
        # 不相鄰的重複標題：另一段，條號相同
        ("02.01", "PATCH KITS"),
    ]
    # 範圍首尾相接，最後一條到文件結尾
    for a, b in zip(sections, sections[1:], strict=False):
        assert a.end == b.start
    assert sections[-1].end == len(TEXT)
    assert TEXT[sections[1].start :].startswith("PUNCTURES 01.02")


def test_parse_rule_sections_merges_consecutive_repeats():
    text = "ALPHA 01.01\nbody\nALPHA 01.01\nmore body\nBETA 01.02\nend"
    sections = parse_rule_sections(DOC, text, HEADING_PATTERN)
    assert [(s.number, s.start) for s in sections] == [
        ("01.01", 0),
        ("01.02", text.index("BETA")),
    ]


def test_parse_rule_sections_without_headings_is_empty():
    assert (
        parse_rule_sections(DOC, "no headings here\n01.01 alone", HEADING_PATTERN) == []
    )


def test_parse_rule_sections_requires_named_groups():
    with pytest.raises(ValueError, match="title"):
        parse_rule_sections(DOC, TEXT, r"^(?P<number>\d{2}\.\d{2})$")


def test_rule_index_maps_numbers_to_chunks():
    index = build_index()
    assert "01.02" in index
    assert "09.99" not in index
    assert [c for c in index.chunks_of("01.03")] == [
        CHUNKS["01.03a"],
        CHUNKS["01.03b"],
        CHUNKS["01.03c"],
    ]
    # 不相鄰的重複標題：兩處的 chunk 都算這一條
    assert index.chunks_of("02.01") == (CHUNKS["02.01"], CHUNKS["02.01-repeat"])
    # 另一份文件的 chunk 不屬於任何條文；第一行（書名）也不屬於
    assert index.numbers_of(CARD) == []
    assert index.numbers_of(CHUNKS["title"]) == []
    assert index.numbers_of(results_of(CHUNKS["01.02"])[0]) == ["01.02"]


def test_select_chunks_prefers_upstream_rank_when_section_is_long():
    index = build_index()
    long = index.chunks_of("01.03")
    ranks = {
        (CHUNKS["01.03c"].doc, ((CHUNKS["01.03c"].start, CHUNKS["01.03c"].end),)): 1
    }
    # 上限 2 塊：上游排第 1 的 c，加上不在上游裡、文件順序最前的 a；回傳依文件順序
    assert index.select_chunks("01.03", ranks, 2) == [
        CHUNKS["01.03a"],
        CHUNKS["01.03c"],
    ]
    assert index.select_chunks("01.03", {}, 3) == list(long)
    with pytest.raises(ValueError):
        index.select_chunks("01.03", {}, 0)


def test_normalize_title():
    assert normalize_title("TOUR‑DE-FORCE") == "tour de force"
    assert normalize_title("[PATCH]  Kits’") == "patch kits'"


# ---------------------------------------------------------------- 比對


def test_match_headings_question_contains_title():
    index = build_index()
    assert match_headings("騎到一半遇到 Punctures 時要怎麼處理？", index) == ["01.02"]


def test_match_headings_question_without_any_title():
    index = build_index()
    assert match_headings("騎車的時候可以單手嗎？", index) == []
    # 標題是別的詞的一部分：不算（前後緊接英數字）
    assert match_headings("punctureshop 和 kitsune 有關嗎？", index) == []


def test_match_headings_hyphen_and_space_are_equal():
    index = build_index()
    assert match_headings("tour de force 怎麼算？", index) == ["01.03"]


def test_match_headings_longest_title_wins():
    index = build_index()
    # 「patch kits」包住「kits」：只算較長的 02.01
    assert match_headings("patch kits 有幾片？", index) == ["02.01"]
    # 「kits」單獨出現時對到 02.02；依出現順序
    assert match_headings("kits 和 punctures", index) == ["02.02", "01.02"]


# ---------------------------------------------------------------- 帶入


def test_inject_headings_brings_named_rule_to_the_front():
    index = build_index()
    upstream = results_of(CARD, CHUNKS["01.01"], CHUNKS["02.02"])
    out = inject_headings("遇到 punctures 怎麼辦", upstream, index)
    assert [name_of(r) for r in out] == ["01.02", "card", "01.01"]
    assert out[0]["via"] == "heading" and out[0]["rule"] == "01.02"
    # 名次重新編號、筆數不超過上游；格式是 harness 接受的檢索結果
    assert [r["rank"] for r in out] == [1, 2, 3]
    parse_results(out)


def test_inject_headings_without_title_leaves_results_unchanged():
    index = build_index()
    upstream = results_of(CARD, CHUNKS["01.01"], CHUNKS["02.02"])
    out = inject_headings("可以單手騎車嗎", upstream, index)
    assert out == upstream
    assert all("via" not in r for r in out)


def test_inject_headings_moves_existing_chunk_without_duplicating():
    index = build_index()
    upstream = results_of(CARD, CHUNKS["01.01"], CHUNKS["01.02"])
    out = inject_headings("punctures", upstream, index)
    assert [name_of(r) for r in out] == ["01.02", "card", "01.01"]


def test_inject_headings_orders_sections_by_upstream_rank():
    index = build_index()
    # 題目先提 punctures 再提 riding basics；上游裡 01.01 排得比 01.02 前面
    upstream = results_of(CHUNKS["01.01"], CARD, CHUNKS["01.02"])
    out = inject_headings("punctures 和 riding basics", upstream, index, limit=10)
    assert [name_of(r) for r in out] == ["01.01", "01.02", "card"]


def test_inject_headings_limits_chunks_per_section():
    index = build_index()
    upstream = results_of(CARD, CHUNKS["01.03b"])
    out = inject_headings(
        "tour-de-force", upstream, index, max_chunks_per_section=1, limit=10
    )
    # 01.03 有三塊，只帶上游名次最前的 b
    assert [name_of(r) for r in out] == ["01.03b", "card"]


def test_inject_headings_empty_index():
    empty = RuleIndex([], [])
    upstream = results_of(CARD)
    assert inject_headings("punctures", upstream, empty) == upstream
