"""切塊器 B（結構切塊）的測試。

編號、輸入與預期值照 experiments/2026-11-24-chunking/README.md 第 6 節（P-03、B-01 到 B-13）。
A-01 到 A-12、P-01、P-02 在 test_chunk_pack.py，B-06 沿用那裡的輸入。
測試名稱以編號開頭（test_b01_…），方便和清單對照。所有文字都是自編的，不取自語料。

約定（README 第 6 節）：預期結果寫成 `[start, end) → token 數`；沒有特別說明時算法是 W、
不加前綴、文件沒有 `sections`；標題樣式用 2.3 的預設值（HEADING）。
"""

from pathlib import Path

import pytest

from rules_lawyer.ingest import (
    Break,
    Section,
    chunk_document_structured,
    chunk_record,
    chunk_set_sha256,
    chunk_text,
    chunk_text_structured,
    heading_breaks,
    section_breaks,
)
from rules_lawyer.ingest.corpus import CorpusConfigError, load_corpus

from .chunk_checks import check_limits, check_partition, check_prompt_text
from .test_chunk_pack import (
    DATASHEET_SECTIONS,
    DATASHEET_TEXT,
    LONG_LIMITS,
    LONG_TEXT,
    W1,
    L,
    W,
    fake_layer,
)

REPO = Path(__file__).resolve().parents[2]

# README 2.3 的標題樣式，逐字抄自 README（test_heading_pattern_in_corpus_config 確認 corpus.toml 與它相同）
HEADING = r"^(?:\d+\. )?[A-Z\[][A-Z0-9 \-‑\[\]'’,/&+:!?()]* \d{2}\.\d{2}\x08?$"


def run_b(text, limit, count=W, prefix=None, pattern=HEADING):
    return chunk_text_structured(
        "test:doc:x@1",
        text,
        breaks=heading_breaks(text, pattern),
        count_tokens=count,
        limit=limit,
        prefix=prefix,
    )


def run_a(text, limit, count=W, prefix=None):
    return chunk_text(
        "test:doc:x@1", text, count_tokens=count, limit=limit, prefix=prefix
    )


def spans(result) -> list[tuple[int, int, int]]:
    return [(c.start, c.end, c.tokens) for c in result.chunks]


def links(result) -> list[tuple[int | None, str | None, int | None, int | None]]:
    """每一塊的 section 行起點、標籤、part、parts（空值是 None）。"""
    out = []
    for c in result.chunks:
        s = c.section
        out.append(
            (
                None if s is None else s.start,
                None if s is None else s.label,
                c.part,
                c.parts,
            )
        )
    return out


# ---------------------------------------------------------------------------
# 語料設定：標題樣式放在 corpus.toml，不寫死在切塊器
# ---------------------------------------------------------------------------


def test_heading_pattern_in_corpus_config():
    corpus = load_corpus(REPO / "corpora" / "w40k" / "corpus.toml")
    assert corpus.heading_pattern == HEADING


def test_heading_pattern_matches_readme():
    """HEADING 與 README 2.3 的程式碼區塊逐字相同。"""
    readme = (REPO / "experiments" / "2026-11-24-chunking" / "README.md").read_text(
        encoding="utf-8"
    )
    block = readme.split("標題樣式（Python `re`，對整行比對）：")[1].split("```")[1]
    assert block.strip("\n") == HEADING


def _write_corpus(tmp_path, chunking: str) -> Path:
    path = tmp_path / "corpus.toml"
    path.write_text(
        '[corpus]\nname = "x"\ndata_root = "data/x"\n' + chunking, encoding="utf-8"
    )
    return path


def test_corpus_without_chunking_has_no_pattern(tmp_path):
    assert load_corpus(_write_corpus(tmp_path, "")).heading_pattern is None


def test_corpus_rejects_invalid_pattern(tmp_path):
    path = _write_corpus(tmp_path, "[chunking]\nheading_pattern = '''^(abc'''\n")
    with pytest.raises(CorpusConfigError):
        load_corpus(path)


# ---------------------------------------------------------------------------
# P-03：datasheet 的前綴（切塊器 B）
# ---------------------------------------------------------------------------


def run_datasheet_b():
    layer = fake_layer(DATASHEET_TEXT, sections=DATASHEET_SECTIONS)
    # 樣式只用在沒有 sections 的文件；這裡傳預設樣式，確認 datasheet 不受它影響
    return chunk_document_structured(
        layer, count_tokens=W, limit=8, heading_pattern=HEADING
    )


def test_p03_datasheet_continuation_adds_section_first_line():
    result = run_datasheet_b()
    assert spans(result) == [(0, 24, 4), (26, 43, 8), (45, 58, 7), (59, 64, 7)]
    header = "Unit Alpha\nFaction: Test"
    assert result.chunks[0].text == DATASHEET_TEXT[0:24]
    assert result.chunks[1].text == header + "\n" + DATASHEET_TEXT[26:43]
    assert result.chunks[2].text == header + "\n" + DATASHEET_TEXT[45:58]
    assert result.chunks[3].text == "Unit Alpha\nFaction: Test\nWargear\ny3 y4"


# ---------------------------------------------------------------------------
# B：強制斷點
# ---------------------------------------------------------------------------


B01_TEXT = "intro aa\nALPHA STEP 01.01\nbb cc\nBETA 01.02\ndd"
B02_TEXT = "ALPHA 01.01\naa bb\ncc dd\nBETA 01.02\nee"


def test_b01_break_before_heading_and_intro_packs_normally():
    assert spans(run_b(B01_TEXT, 20)) == [(0, 8, 2), (9, 31, 5), (32, 45, 3)]
    assert spans(run_a(B01_TEXT, 20)) == [(0, 45, 10)]


def test_b02_break_even_if_fits_and_continuation_repeats_heading():
    result = run_b(B02_TEXT, 4)
    assert spans(result) == [(0, 17, 4), (18, 23, 4), (24, 37, 3)]
    assert result.chunks[1].text == "ALPHA 01.01\ncc dd"
    assert B02_TEXT[18:23] == "cc dd"  # 範圍不含標題行
    assert spans(run_a(B02_TEXT, 4)) == [(0, 17, 4), (18, 34, 4), (35, 37, 1)]


B03_TEXT = (
    "ALPHA STEP 01.01\na\n[BETA] 02.03\x08\nb\n1. GAMMA PHASE 03.04\nc\n"
    "DELTA‑EPSILON 04.05\nd\nZETA'S TURN 05.06\ne"
)


def test_b03_recognises_heading_variants():
    result = run_b(B03_TEXT, 50)
    assert [c.start for c in result.chunks] == [0, 19, 35, 58, 80]


B04_TEXT = (
    "aa\n▪Alpha Step 01.01\nsee the rule (01.01).\nAlpha step 01.01\n"
    "ALPHA STEP 01.01 extra\nALPHA STEP 1.01\nALPHA STEP 01.01 \nbb"
)


def test_b04_non_heading_lines_do_not_break():
    assert spans(run_b(B04_TEXT, 50)) == [(0, 119, 22)]


def test_b05_heading_must_match_whole_line_without_splitlines():
    assert spans(run_b("aa\x1eALPHA 01.01\nbb", 20)) == [(0, 17, 4)]


# A-01 到 A-11 的輸入：(文字, 上限, 算法)
A_INPUTS = [
    ("aa bb\ncc dd\nee ff\ngg", 4, W),  # A-01
    ("aa bb\ncc dd", 4, W),  # A-02
    ("\n\taa bb\n\t\ncc\n\n", 10, W),  # A-03
    ("", 5, W),  # A-04
    ("\n\t\n  \n", 5, W),  # A-04
    ("zz\naa bb cc dd ee ff gg\nhh", 3, W),  # A-05
    ("abcdefgh", 5, L),  # A-06
    ("aa bb\ncc dd\nee", 5, W1),  # A-07
    ("zz\naa\x1ebb\x0ccc", 3, W),  # A-08
    *[(LONG_TEXT, limit, W) for limit in LONG_LIMITS],  # A-09 到 A-11
]


@pytest.mark.parametrize(("text", "limit", "count"), A_INPUTS)
def test_b06_without_breaks_same_as_a(text, limit, count):
    assert heading_breaks(text, HEADING) == []  # 前提：這些輸入沒有強制斷點
    b = run_b(text, limit, count=count)
    a = run_a(text, limit, count=count)
    assert b == a
    assert chunk_set_sha256(b.chunks) == chunk_set_sha256(a.chunks)


def test_b07_pattern_comes_from_config():
    result = run_b("aa\n## Alpha\nbb\nALPHA 01.01\ncc", 20, pattern=r"^## ")
    assert spans(result) == [(0, 2, 1), (3, 29, 6)]


# B-08 用的自編文字：第一個標題之前有文字，6 個標題行，其中一個條文有空白行與行首空白
B08_TEXT = "\n".join(
    [
        "Field Manual Preface",
        "pre1 pre2",
        "",
        "MOVE PHASE 01.01",
        "m1 m2 m3",
        "m4",
        "SHOOT PHASE 01.02",
        "",
        "  s1 s2 s3 s4 s5  ",
        "s6",
        "[CHARGE] 02.01\x08",
        "c1",
        "1. FIGHT PHASE 02.02",
        "f1 f2 f3 f4",
        "ZETA'S TURN 03.01",
        "z1 z2",
        "",
        "END STEP 03.02",
        "e1",
        "",
    ]
)


def test_b08_no_split_equals_a_on_each_segment():
    breaks = heading_breaks(B08_TEXT, HEADING)
    assert len(breaks) >= 5
    limit = 100
    b = run_b(B08_TEXT, limit)
    # 每個條文都裝得進一塊
    assert all(c.parts in (None, 1) for c in b.chunks)
    # 在每個強制斷點切開，各段交給 A，位移加回去
    edges = [0, *(br.start for br in breaks), len(B08_TEXT)]
    expected = []
    for lo, hi in zip(edges, edges[1:], strict=False):
        for c in run_a(B08_TEXT[lo:hi], limit).chunks:
            expected.append((c.start + lo, c.end + lo, c.tokens))
    assert spans(b) == expected


def test_b09_datasheet_breaks_at_section_first_line():
    result = run_datasheet_b()
    assert spans(result) == [(0, 24, 4), (26, 43, 8), (45, 58, 7), (59, 64, 7)]


def test_b10_chunks_of_same_section_are_linked():
    result = run_b(B02_TEXT, 4)
    assert links(result) == [
        (0, "ALPHA 01.01", 1, 2),
        (0, "ALPHA 01.01", 2, 2),
        (24, "BETA 01.02", 1, 1),
    ]


def test_b11_text_before_first_heading_has_no_section():
    result = run_b(B01_TEXT, 20)
    first = result.chunks[0]
    assert (first.start, first.end) == (0, 8)
    record = chunk_record(first)
    assert {"section", "part", "parts"} <= record.keys()
    assert record["section"] is None
    assert record["part"] is None
    assert record["parts"] is None
    assert first.text == "intro aa"
    assert links(result)[1:] == [
        (9, "ALPHA STEP 01.01", 1, 1),
        (32, "BETA 01.02", 1, 1),
    ]


def test_b12_document_prefix_before_heading_line():
    result = run_b(B02_TEXT, 5, prefix=lambda start: "pp")
    assert spans(result) == [(0, 17, 5), (18, 23, 5), (24, 37, 4)]
    assert result.chunks[1].text == "pp\nALPHA 01.01\ncc dd"


def test_b13_datasheet_sections_are_linked():
    result = run_datasheet_b()
    assert links(result) == [
        (0, "header", 1, 1),
        (26, "profiles", 1, 1),
        (45, "wargear", 1, 2),
        (45, "wargear", 2, 2),
    ]


# ---------------------------------------------------------------------------
# 清單以外：A-09、A-10 的檢查套用到 B、PDF 的文件層前綴、斷點的邊界情況與介面
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("limit", (2, 3, 5, 8))
def test_b_no_overlap_no_gap_within_limit(limit):
    """B 也要不重不漏、不超過上限（R-02 在真實語料上檢查同樣的條件）。"""
    result = run_b(B08_TEXT, limit, prefix=lambda start: "pp")
    check_partition(B08_TEXT, result.chunks)
    check_prompt_text(B08_TEXT, result.chunks)
    check_limits(
        result.chunks, limit=limit, count_tokens=W, over_limit=result.over_limit
    )
    for c in result.chunks:
        assert (c.section is None) == (c.part is None) == (c.parts is None)


def test_pdf_title_and_heading_line_prefix():
    layer = fake_layer(B02_TEXT, title="pp")
    result = chunk_document_structured(
        layer, count_tokens=W, limit=5, heading_pattern=HEADING
    )
    assert spans(result) == [(0, 17, 5), (18, 23, 5), (24, 37, 4)]
    assert [c.text for c in result.chunks] == [
        "pp\nALPHA 01.01\naa bb",
        "pp\nALPHA 01.01\ncc dd",
        "pp\nBETA 01.02\nee",
    ]


def test_pdf_without_pattern_has_no_breaks():
    layer = fake_layer(B02_TEXT, title="pp")
    result = chunk_document_structured(
        layer, count_tokens=W, limit=5, heading_pattern=None
    )
    assert all(c.section is None for c in result.chunks)


def test_heading_line_keeps_raw_text_as_label():
    """標籤與標題行前綴都是這一行的原文，行尾的 \\x08 也保留。"""
    assert heading_breaks("[BETA] 02.03\x08\nb", HEADING) == [
        Break(0, "[BETA] 02.03\x08", "[BETA] 02.03\x08")
    ]


def test_section_breaks_use_line_of_section_start():
    text = "aa\nbb cc\ndd"
    sections = [
        {"name": "one", "start": 0, "end": 2},
        {"name": "two", "start": 6, "end": 8},  # 從一行的中間開始：斷點是這一行的起點
        {"name": "three", "start": 9, "end": 11},
    ]
    assert section_breaks(text, sections) == [
        Break(0, "one", "aa"),
        Break(3, "two", "bb cc"),
        Break(9, "three", "dd"),
    ]


def test_section_breaks_on_same_line_counted_once():
    text = "aa bb\ncc"
    sections = [
        {"name": "one", "start": 0, "end": 2},
        {"name": "two", "start": 3, "end": 5},
        {"name": "three", "start": 6, "end": 8},
    ]
    assert [b.start for b in section_breaks(text, sections)] == [0, 6]


def test_overlong_heading_line_continuation():
    """標題行本身超過上限時，標題行切出來的第 2 塊以後也是接續的塊。"""
    text = "AA BB CC DD 01.01\nee"
    result = run_b(text, 6)
    assert result.chunks[0].section == Section(0, "AA BB CC DD 01.01")
    assert [c.part for c in result.chunks] == list(range(1, len(result.chunks) + 1))
    assert result.chunks[0].text == text[result.chunks[0].start : result.chunks[0].end]
    for c in result.chunks[1:]:
        assert c.text.startswith("AA BB CC DD 01.01\n")
    check_limits(result.chunks, limit=6, count_tokens=W, over_limit=result.over_limit)


@pytest.mark.parametrize(
    "breaks",
    [
        [Break(3, "x", "bb"), Break(0, "y", "aa")],  # 順序錯
        [Break(0, "x", "aa"), Break(0, "y", "aa")],  # 重複
        [Break(1, "x", "a")],  # 不是一行的起點
    ],
)
def test_invalid_breaks_rejected(breaks):
    with pytest.raises(ValueError):
        chunk_text_structured("test:doc:x@1", "aa\nbb", breaks=breaks, count_tokens=W)
