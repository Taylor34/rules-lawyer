"""HTML 欄位轉純文字行。"""

from collections import Counter

import pytest

from rules_lawyer.ingest.htmltext import html_to_lines, html_to_text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", []),
        ("   ", []),
        ("plain text", ["plain text"]),
        # 行內標籤只去掉標籤
        (
            '<b>Bold:</b> then <span class="kw">KEY</span> <i>word</i>.',
            ["Bold: then KEY word."],
        ),
        # br 與區塊標籤斷行，空行丟掉
        ("one<br>two<br><br>three", ["one", "two", "three"]),
        ("<p>one</p><div>two</div>three", ["one", "two", "three"]),
        # 清單：每個 li 一行，前面加 "- "
        (
            "Has:<ul><li>+1 <b>T</b>.</li><li>Fog.</li></ul>",
            ["Has:", "- +1 T.", "- Fog."],
        ),
        ("<ul><li>outer<ul><li>inner</li></ul></li></ul>", ["- outer", "- inner"]),
        ("<ul><li></li><li>only</li></ul>after", ["- only", "after"]),
        ("<li>first<br>second</li>", ["- first", "second"]),
        # 表格：一列一行，儲存格用 " | " 相接
        (
            "<table><tr><th>Roll</th><th>Result</th></tr><tr><td>1</td><td>Miss</td></tr></table>",
            ["Roll | Result", "1 | Miss"],
        ),
        # 字元參照解碼；| 的字元參照變回 |
        ("5+ &#124; 6+ &amp; more&nbsp;text &vert; end", ["5+ | 6+ & more text | end"]),
        # 連續空白（含換行、tab、不換行空白、U+001E）收成一個半形空白
        ("a \r\n b\t\tc d\x1ee", ["a b c d e"]),
        ("<b>x</b>\r\ny", ["x y"]),
        # script、style 的內容丟掉
        ("keep<style>.a{b:c}</style><script>var x = 1;</script> this", ["keep this"]),
        # 不成對或多餘的結束標籤不影響文字
        ("<b>x</b></b> y</span>", ["x y"]),
        # 不是標籤的 < 與單獨的 & 保留
        ("S < 5 & T > 3", ["S < 5 & T > 3"]),
    ],
)
def test_html_to_lines(value: str, expected: list[str]) -> None:
    assert html_to_lines(value) == expected


def test_lines_never_contain_line_break_characters() -> None:
    value = "a\x0bb\x0cc\x1cd\x1de\x85f g h<br>i"
    lines = html_to_lines(value)
    assert lines == ["a b c d e f g h", "i"]
    # 轉出來的每一行用 splitlines() 也不會被再切開
    assert all(line.splitlines() == [line] for line in lines)


def test_fast_path_matches_full_parse() -> None:
    plain = "  no  markup\there \r\n at all  "
    # 加上一個空的行內標籤會走完整解析，結果應該相同
    assert (
        html_to_lines(plain)
        == html_to_lines(plain + "<b></b>")
        == ["no markup here at all"]
    )


def test_html_to_text_joins_lines() -> None:
    assert html_to_text("one<br>two<ul><li>three</li></ul>") == "one two - three"
    assert html_to_text("") == ""


def test_unknown_tags_are_counted_but_text_is_kept() -> None:
    unknown: Counter[str] = Counter()
    lines = html_to_lines("<ky>Key</ky> word <FooBar>x</FooBar> <b>y</b>", unknown)
    assert lines == ["Key word x y"]
    assert unknown == {"ky": 1, "foobar": 1}
