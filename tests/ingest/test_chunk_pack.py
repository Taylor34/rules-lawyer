"""切塊器 A（依行裝箱）與前綴的測試。

編號、輸入與預期值照 experiments/2026-11-24-chunking/README.md 第 6 節（A-01 到 A-12、P-01、P-02）。
測試名稱以編號開頭（test_a01_…），方便和清單對照。所有文字都是自編的，不取自語料。

約定（README 第 6 節）：預期結果寫成 `[start, end) → token 數`，token 數是放進 prompt 的文字
（含前綴）用該算法算出的值；沒有特別說明時算法是 W、不加前綴、文件沒有 `sections`。
"""

import pytest

from rules_lawyer.ingest import (
    Chunk,
    TextLayer,
    chunk_document,
    chunk_record,
    chunk_set_sha256,
    chunk_text,
)

from .chunk_checks import check_limits, check_partition, check_prompt_text


# 假的 token 算法（README 第 6 節「約定」）
def W(s: str) -> int:
    """數以空白分隔的詞。"""
    return len(s.split())


def W1(s: str) -> int:
    """每段文字多算 1：用來抓「把各行的 token 數相加」的實作。"""
    return len(s.split()) + 1


def L(s: str) -> int:
    """數字元。"""
    return len(s)


def run(text, limit, count=W, prefix=None):
    return chunk_text(
        "test:doc:x@1", text, count_tokens=count, limit=limit, prefix=prefix
    )


def spans(result) -> list[tuple[int, int, int]]:
    return [(c.start, c.end, c.tokens) for c in result.chunks]


# A-09 到 A-11 用的自編文字：36 行，含空白行、只有空白字元的行、超過上限的長行（最多 13 個詞）、
# 行首行尾的空白，以及會被 splitlines() 當成換行的 \x1e、\x0c
LONG_TEXT = "\n".join(
    [
        "Marsh Rules Primer",
        "",
        "a1 a2 a3",
        "b1 b2",
        "  c1 c2 c3 c4 c5 c6 c7 c8 c9 c10 c11 c12 c13  ",
        "\t",
        "d1",
        "e1 e2 e3 e4",
        "",
        "",
        "f1\x1ef2 f3\x0cf4",
        "g1 g2 g3 g4 g5 g6 g7 g8 g9",
        "h1",
        "   ",
        "i1 i2 i3 i4 i5",
        "j1 j2",
        "k1 k2 k3 k4 k5 k6 k7 k8 k9 k10 k11",
        "l1",
        "",
        "m1 m2 m3",
        "n1 n2 n3 n4 n5 n6",
        "o1",
        "p1 p2",
        "\t\tq1 q2 q3\t",
        "",
        "r1 r2 r3 r4 r5 r6 r7 r8 r9 r10",
        "s1",
        "t1 t2 t3",
        "u1 u2 u3 u4",
        " ",
        "v1",
        "w1 w2 w3 w4 w5 w6 w7",
        "x1 x2",
        "y1 y2 y3 y4 y5 y6 y7 y8 y9 y10 y11 y12",
        "z1",
        "",
    ]
)
LONG_LIMITS = (3, 5, 8)


def test_long_text_meets_a09_conditions():
    """A-09 到 A-11 的自編文字符合 README 的條件：至少 30 行、含空白行與超長行。"""
    lines = LONG_TEXT.split("\n")
    assert len(lines) >= 30
    assert any(line == "" for line in lines)
    assert any(line and line.isspace() for line in lines)
    # 每個上限都至少有一行單獨就超過上限
    for limit in LONG_LIMITS:
        assert any(W(line) > limit for line in lines)


# ---------------------------------------------------------------------------
# A：依行裝箱
# ---------------------------------------------------------------------------


def test_a01_new_chunk_when_line_does_not_fit():
    result = run("aa bb\ncc dd\nee ff\ngg", 4)
    assert spans(result) == [(0, 11, 4), (12, 20, 3)]


def test_a02_exactly_at_limit_fits():
    result = run("aa bb\ncc dd", 4)
    assert spans(result) == [(0, 11, 4)]


def test_a03_strip_ends_keep_inner_blank_lines():
    result = run("\n\taa bb\n\t\ncc\n\n", 10)
    assert spans(result) == [(2, 12, 3)]


@pytest.mark.parametrize("text", ["", "\n\t\n  \n"])
def test_a04_no_content_no_chunk(text):
    result = run(text, 5)
    assert result.chunks == []
    assert result.over_limit == 0


def test_a05_overlong_line_packs_words_and_tail_takes_next_line():
    result = run("zz\naa bb cc dd ee ff gg\nhh", 3)
    assert spans(result) == [(0, 2, 1), (3, 11, 3), (12, 20, 3), (21, 26, 2)]
    assert result.over_limit == 0


def test_a06_overlong_word_is_own_chunk_and_reported():
    result = run("abcdefgh", 5, count=L)
    assert spans(result) == [(0, 8, 8)]
    assert result.over_limit == 1


def test_a07_tokens_counted_on_whole_candidate():
    result = run("aa bb\ncc dd\nee", 5, count=W1)
    assert spans(result) == [(0, 11, 5), (12, 14, 2)]


def test_a08_does_not_split_with_splitlines():
    result = run("zz\naa\x1ebb\x0ccc", 3)
    assert spans(result) == [(0, 2, 1), (3, 11, 3)]


@pytest.mark.parametrize("limit", LONG_LIMITS)
def test_a09_no_overlap_no_gap(limit):
    result = run(LONG_TEXT, limit)
    assert result.chunks
    check_partition(LONG_TEXT, result.chunks)
    check_prompt_text(LONG_TEXT, result.chunks)


@pytest.mark.parametrize("limit", LONG_LIMITS)
def test_a10_within_limit(limit):
    result = run(LONG_TEXT, limit)
    check_limits(
        result.chunks, limit=limit, count_tokens=W, over_limit=result.over_limit
    )
    # 自編文字沒有單獨超過上限的詞，所以每一塊都不超過上限
    assert result.over_limit == 0
    assert all(c.tokens <= limit for c in result.chunks)


@pytest.mark.parametrize("limit", LONG_LIMITS)
def test_a11_reproducible(limit):
    first = run(LONG_TEXT, limit)
    second = run(LONG_TEXT, limit)
    assert first == second
    assert chunk_set_sha256(first.chunks) == chunk_set_sha256(second.chunks)


def test_a12_chunks_carry_index():
    result = run("aa bb\ncc dd\nee ff\ngg", 4)
    assert [c.index for c in result.chunks] == [0, 1]
    # 切塊器 A 的 section、part、parts 一律是空值，但欄位存在（README 2.5）
    for chunk in result.chunks:
        record = chunk_record(chunk)
        assert {"section", "part", "parts"} <= record.keys()
        assert record["section"] is None
        assert record["part"] is None
        assert record["parts"] is None


# ---------------------------------------------------------------------------
# P：前綴
# ---------------------------------------------------------------------------


def test_p01_prefix_counts_toward_limit_not_range():
    result = run("aa bb\ncc dd\nee", 5, prefix=lambda start: "pp qq")
    assert spans(result) == [(0, 5, 4), (6, 14, 5)]
    assert result.chunks[0].text == "pp qq\naa bb"


# P-02、P-03 用的假 datasheet（README 第 6 節）
DATASHEET_TEXT = (
    "Unit Alpha\nFaction: Test\n\nProfiles\nx1 x2 x3\n\nWargear\ny1 y2\ny3 y4\n"
)
DATASHEET_SECTIONS = [
    {"name": "header", "start": 0, "end": 24},
    {"name": "profiles", "start": 26, "end": 43},
    {"name": "wargear", "start": 45, "end": 64},
]


def fake_layer(text, *, sections=None, title="Fake Rulebook") -> TextLayer:
    """chunk_document 只讀紀錄的 doc、title、sections，其餘欄位省略。"""
    record = {"doc": "test:doc:x@1", "title": title}
    if sections is not None:
        record["sections"] = sections
    return TextLayer(record=record, text=text)


def test_p02_datasheet_header_prefix_except_from_zero():
    layer = fake_layer(DATASHEET_TEXT, sections=DATASHEET_SECTIONS)
    result = chunk_document(layer, count_tokens=W, limit=8)
    assert spans(result) == [(0, 43, 8), (45, 58, 7), (59, 64, 6)]
    header = "Unit Alpha\nFaction: Test"
    assert result.chunks[0].text == DATASHEET_TEXT[0:43]
    assert result.chunks[1].text == header + "\n" + DATASHEET_TEXT[45:58]
    assert result.chunks[2].text == header + "\ny3 y4"


# ---------------------------------------------------------------------------
# 清單以外：文件層前綴的另一半（PDF 每一塊都加標題）與介面
# ---------------------------------------------------------------------------


def test_pdf_title_prefix_on_every_chunk():
    layer = fake_layer("aa bb\ncc dd\nee", title="pp qq")
    result = chunk_document(layer, count_tokens=W, limit=5)
    assert spans(result) == [(0, 5, 4), (6, 14, 5)]
    assert [c.text for c in result.chunks] == ["pp qq\naa bb", "pp qq\ncc dd\nee"]


def test_chunk_carries_doc_id():
    result = run("aa", 5)
    assert result.chunks == [
        Chunk(doc="test:doc:x@1", index=0, start=0, end=2, tokens=1, text="aa")
    ]


def test_limit_must_be_positive():
    with pytest.raises(ValueError):
        run("aa", 0)
