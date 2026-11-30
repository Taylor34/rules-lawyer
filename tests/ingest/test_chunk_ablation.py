"""切塊器 B 的消融選項（T32a）：不加前綴、不重複標題行、合併 datasheet 的相鄰小區段。

定義照 experiments/2026-11-26-v3/README.md 第 8 節（8.1–8.3）。所有文字都是自編的，不取自語料；
token 的算法是數空白分隔的詞（`W`），不需要 GPU 與模型。真實語料的檢查在 test_chunk_corpus_ablation.py。
"""

from pathlib import Path

import pytest

from rules_lawyer.ingest import (
    chunk_document_structured,
    document_breaks,
)
from rules_lawyer.ingest.corpus import CorpusConfigError, load_corpus

from .chunk_checks import check_limits, check_partition, check_prompt_text
from .test_chunk_pack import W, fake_layer

REPO = Path(__file__).resolve().parents[2]
CORPUS = REPO / "corpora" / "w40k" / "corpus.toml"
HEADING = load_corpus(CORPUS).heading_pattern
MERGE = ("points", "transport", "leader", "attached_by")

TITLE = "Fake Rulebook"

# 像 PDF 的文件：兩個標題行；上限 9 時第一個條文切成 3 塊（有接續的塊）
PDF_TEXT = "\n".join(
    [
        "MARSH STRIDE 01.01",
        "a1 a2 a3",
        "b1 b2 b3",
        "c1 c2",
        "TIDE CHECK 01.02",
        "d1 d2",
    ]
)
PDF_LIMIT = 9


def _sheet(lines: list[tuple[str | None, str]]) -> tuple[str, list[dict]]:
    """由（段落名稱、行）組出 datasheet 的文字與 sections。名稱是 None 的行接在前一個段落後面。

    段落的 `end` 是最後一個非空行的終點，與 ingest 的排版相同（段落之間隔一個空行）。
    """
    text = "\n".join(line for _, line in lines)
    sections: list[dict] = []
    pos = 0
    for name, line in lines:
        if name is not None:
            sections.append({"name": name, "start": pos, "end": pos + len(line)})
        elif line:
            sections[-1]["end"] = pos + len(line)
        pos += len(line) + 1
    return text, sections


# 有 composition 的 datasheet：上限 12 時 composition、points、leader 併起來超過上限，在組內切開
SHEET_TEXT, SHEET_SECTIONS = _sheet(
    [
        ("header", "Unit Alpha"),
        (None, "Faction: Test"),
        (None, ""),
        ("profiles", "Profiles"),
        (None, "x1 x2"),
        (None, ""),
        ("composition", "Unit composition"),
        (None, "c1 c2 c3"),
        (None, ""),
        ("points", "Points"),
        (None, "p1 p2"),
        (None, ""),
        ("leader", "Leader"),
        (None, "l1 l2 l3"),
        (None, ""),
        ("keywords", "Keywords"),
        (None, "k1 k2"),
    ]
)
SHEET_LIMIT = 12
# 不加前綴、不重複標題行用的上限：composition 切成多塊，有接續的塊
SHEET_CASE_LIMIT = 7
HEADER = "Unit Alpha\nFaction: Test"

# 沒有 composition 的 datasheet：points、attached_by 接在 abilities 後面
SHEET2_TEXT, SHEET2_SECTIONS = _sheet(
    [
        ("header", "Unit Beta"),
        (None, ""),
        ("abilities", "Abilities"),
        (None, "s1 s2"),
        (None, ""),
        ("points", "Points"),
        (None, "p1"),
        (None, ""),
        ("attached_by", "Attached by"),
        (None, "u1 u2"),
        (None, ""),
        ("keywords", "Keywords"),
        (None, "k1"),
    ]
)


def pdf():
    return fake_layer(PDF_TEXT, title=TITLE)


def sheet():
    return fake_layer(SHEET_TEXT, sections=SHEET_SECTIONS)


def sheet2():
    return fake_layer(SHEET2_TEXT, sections=SHEET2_SECTIONS)


def run(layer, limit, **options):
    return chunk_document_structured(
        layer, count_tokens=W, heading_pattern=HEADING, limit=limit, **options
    )


def ranges(result):
    """每一塊的文件 ID、index、範圍、section、part、parts（不含 text 與 tokens）。"""
    return [
        (c.doc, c.index, c.start, c.end, c.section, c.part, c.parts)
        for c in result.chunks
    ]


def body(layer, chunk) -> str:
    return layer.text[chunk.start : chunk.end]


def heading_line(layer, chunk) -> str:
    """開啟這一塊所屬條文或段落的那一行原文。"""
    start = chunk.section.start
    end = layer.text.find("\n", start)
    return layer.text[start : len(layer.text) if end < 0 else end]


CASES = [
    pytest.param(pdf, PDF_LIMIT, TITLE, id="pdf"),
    pytest.param(sheet, SHEET_CASE_LIMIT, HEADER, id="datasheet"),
]


def test_fake_documents_have_continuation_chunks():
    """自編文件符合測試的前提：S1 有接續的塊，datasheet 有不從 0 開始的塊。"""
    s1 = run(pdf(), PDF_LIMIT)
    assert [(c.part, c.parts) for c in s1.chunks] == [(1, 3), (2, 3), (3, 3), (1, 1)]
    assert all(c.text.startswith(TITLE + "\n") for c in s1.chunks)
    s1 = run(sheet(), SHEET_CASE_LIMIT)
    assert any(c.part >= 2 for c in s1.chunks)
    assert any(c.start > 0 for c in s1.chunks)


# ---------------------------------------------------------------- 8.1 不加前綴


@pytest.mark.parametrize(("make", "limit", "prefix"), CASES)
def test_noprefix_same_ranges_without_document_prefix(make, limit, prefix):
    layer = make()
    s1 = run(layer, limit)
    a1 = run(layer, limit, doc_prefix=False)
    # 範圍、section、part、parts 與 S1 相同
    assert ranges(a1) == ranges(s1)
    assert a1.over_limit == s1.over_limit
    for c in a1.chunks:
        # 文字不含文件層的前綴（datasheet 從 0 開始的那一塊本身就是 header 段落，原文不算前綴）
        assert not c.text.startswith(prefix + "\n")
        if c.start > 0:
            assert prefix not in c.text
        continued = c.section is not None and c.start > _segment_first(layer, c)
        if continued:
            # 接續的塊仍然有標題行
            assert c.text == f"{heading_line(layer, c)}\n{body(layer, c)}"
        else:
            assert c.text == body(layer, c)
        # token 數等於用改過的文字重算的值
        assert c.tokens == W(c.text)
    # 每一塊的 token 數不大於 S1 的同一塊
    for a, b in zip(a1.chunks, s1.chunks, strict=True):
        assert a.tokens <= b.tokens
    check_partition(layer.text, a1.chunks)
    check_prompt_text(layer.text, a1.chunks)
    check_limits(a1.chunks, limit=limit, count_tokens=W, over_limit=a1.over_limit)


def test_noprefix_pdf_values():
    a1 = run(pdf(), PDF_LIMIT, doc_prefix=False)
    assert [(c.start, c.end, c.tokens) for c in a1.chunks] == [
        (0, 27, 6),
        (28, 36, 6),
        (37, 42, 5),
        (43, 65, 5),
    ]
    assert a1.chunks[1].text == "MARSH STRIDE 01.01\nb1 b2 b3"


def test_noprefix_datasheet_chunk_from_zero_unchanged():
    """datasheet 從 0 開始的塊在 S1 本來就沒有前綴，文字不變。"""
    s1 = run(sheet(), SHEET_LIMIT)
    a1 = run(sheet(), SHEET_LIMIT, doc_prefix=False)
    assert s1.chunks[0].start == 0
    assert a1.chunks[0] == s1.chunks[0]
    changed = [a for a, b in zip(a1.chunks, s1.chunks, strict=True) if a != b]
    assert len(changed) == len(s1.chunks) - 1


# ---------------------------------------------------------------- 8.2 不重複標題行


@pytest.mark.parametrize(("make", "limit", "prefix"), CASES)
def test_noheading_only_continuations_change(make, limit, prefix):
    layer = make()
    s1 = run(layer, limit)
    a2 = run(layer, limit, heading_prefix=False)
    assert ranges(a2) == ranges(s1)
    for a, b in zip(a2.chunks, s1.chunks, strict=True):
        continued = a.part is not None and a.part >= 2
        if not continued:
            assert a == b
            continue
        # 只有 part 2 以上的塊不同，而且不含標題行
        assert a.text != b.text
        assert heading_line(layer, a) not in a.text
        # 文件層的前綴仍然在
        assert a.text == f"{prefix}\n{body(layer, a)}"
        assert a.tokens == W(a.text)
    check_partition(layer.text, a2.chunks)
    check_prompt_text(layer.text, a2.chunks)
    check_limits(a2.chunks, limit=limit, count_tokens=W, over_limit=a2.over_limit)


def test_noheading_pdf_values():
    s1 = run(pdf(), PDF_LIMIT)
    a2 = run(pdf(), PDF_LIMIT, heading_prefix=False)
    changed = [a for a, b in zip(a2.chunks, s1.chunks, strict=True) if a != b]
    assert [(c.index, c.part, c.text, c.tokens) for c in changed] == [
        (1, 2, f"{TITLE}\nb1 b2 b3", 5),
        (2, 3, f"{TITLE}\nc1 c2", 4),
    ]


# ---------------------------------------------------------------- 8.3 合併 datasheet 的相鄰小區段


def test_merge_listed_sections_join_the_previous_one():
    layer = sheet()
    s1 = run(layer, SHEET_LIMIT)
    a3 = run(layer, SHEET_LIMIT, merge_sections=MERGE)
    starts = {s["name"]: s["start"] for s in SHEET_SECTIONS}

    # S1：每個段落各自從斷點開始
    assert [c.section.label for c in s1.chunks if c.part == 1] == [
        "header",
        "profiles",
        "composition",
        "points",
        "leader",
        "keywords",
    ]
    # 合併：points、leader 不另起一塊，接在 composition 後面
    assert [c.section.label for c in a3.chunks] == [
        "header",
        "profiles",
        "composition",
        "composition",
        "keywords",
    ]
    # points 的第一行不是斷點：沒有塊從它開始（leader 那一塊是組內超過上限切開的，見下面）
    assert not any(c.start == starts["points"] for c in a3.chunks)
    # 名單外的段落照舊各自從斷點開始
    for name in ("header", "profiles", "composition", "keywords"):
        first = [c for c in a3.chunks if c.section.label == name][0]
        assert first.start == starts[name]
        assert first.section.start == starts[name]
        assert first.part == 1

    # 合併後超過上限：在組內切開；section 是開啟這一組的段落，part／parts 以整組計算
    group = [c for c in a3.chunks if c.section.label == "composition"]
    assert [(c.section.start, c.part, c.parts) for c in group] == [
        (starts["composition"], 1, 2),
        (starts["composition"], 2, 2),
    ]
    # 第一塊跨過 points 的第一行
    assert group[0].start == starts["composition"]
    assert group[0].start < starts["points"] < group[0].end
    assert group[0].text == f"{HEADER}\n{body(layer, group[0])}"
    # 接續的塊重複這一組第一行的原文（composition 的標題行），不是 leader 的
    assert group[1].start == starts["leader"]
    assert group[1].text == f"{HEADER}\nUnit composition\n{body(layer, group[1])}"
    assert [c.tokens for c in group] == [12, 10]

    assert len(a3.chunks) < len(s1.chunks)
    check_partition(layer.text, a3.chunks)
    check_prompt_text(layer.text, a3.chunks)
    check_limits(a3.chunks, limit=SHEET_LIMIT, count_tokens=W, over_limit=a3.over_limit)


def test_merge_without_composition_joins_nearest_break():
    """沒有 composition 時，名單裡的段落接在它們前面最近的有斷點的段落（這裡是 abilities）。"""
    layer = sheet2()
    a3 = run(layer, 50, merge_sections=MERGE)
    assert [(c.section.label, c.part, c.parts) for c in a3.chunks] == [
        ("header", 1, 1),
        ("abilities", 1, 1),
        ("keywords", 1, 1),
    ]
    abilities = a3.chunks[1]
    points = next(s for s in SHEET2_SECTIONS if s["name"] == "points")
    attached = next(s for s in SHEET2_SECTIONS if s["name"] == "attached_by")
    assert abilities.start < points["start"] < attached["end"] == abilities.end
    check_partition(layer.text, a3.chunks)


def test_merge_break_count():
    """強制斷點數等於段落數減掉名單裡實際出現的段落數（名單裡的 transport 沒出現，不扣）。"""
    for layer in (sheet(), sheet2()):
        sections = layer.record["sections"]
        present = sum(s["name"] in MERGE for s in sections)
        breaks = document_breaks(layer, HEADING, merge_sections=MERGE)
        assert len(breaks) == len(sections) - present
        assert len(document_breaks(layer, HEADING)) == len(sections)


@pytest.mark.parametrize("limit", [3, 5, PDF_LIMIT, 50])
def test_merge_documents_without_sections_same_as_s1(limit):
    assert run(pdf(), limit, merge_sections=MERGE) == run(pdf(), limit)


def test_merge_with_empty_list_is_s1():
    assert run(sheet(), SHEET_LIMIT, merge_sections=()) == run(sheet(), SHEET_LIMIT)


# ---------------------------------------------------------------- 介面


@pytest.mark.parametrize(
    "options",
    [
        {"doc_prefix": False, "heading_prefix": False},
        {"doc_prefix": False, "merge_sections": MERGE},
        {"heading_prefix": False, "merge_sections": MERGE},
    ],
)
def test_only_one_option_at_a_time(options):
    with pytest.raises(ValueError):
        run(sheet(), SHEET_LIMIT, **options)


def test_merge_sections_must_not_be_a_string():
    with pytest.raises(TypeError):
        run(sheet(), SHEET_LIMIT, merge_sections="points")


def test_defaults_are_s1():
    for make, limit, _ in (p.values for p in CASES):
        layer = make()
        assert run(
            layer, limit, doc_prefix=True, heading_prefix=True, merge_sections=()
        ) == run(layer, limit)


# ---------------------------------------------------------------- 語料設定


def test_corpus_merge_sections():
    assert load_corpus(CORPUS).merge_sections == MERGE


CORPUS_HEAD = '[corpus]\nname = "x"\ndata_root = "data/x"\n'


def test_corpus_without_merge_sections(tmp_path):
    path = tmp_path / "corpus.toml"
    path.write_text(CORPUS_HEAD, encoding="utf-8")
    assert load_corpus(path).merge_sections == ()


@pytest.mark.parametrize(
    "value",
    ['"points"', "[1, 2]", '["points", ""]', '["points", "points"]', "true"],
)
def test_corpus_merge_sections_type_checked(tmp_path, value):
    path = tmp_path / "corpus.toml"
    path.write_text(
        CORPUS_HEAD + f"[chunking]\nmerge_sections = {value}\n", encoding="utf-8"
    )
    with pytest.raises(CorpusConfigError):
        load_corpus(path)


def _segment_first(layer, chunk) -> int:
    """這一塊所屬段的第一個非空白字元的位置（段從斷點的行起點開始）。"""
    pos = chunk.section.start
    while layer.text[pos].isspace():
        pos += 1
    return pos
