"""把 Wahapedia 欄位裡的 HTML 轉成純文字行。

Wahapedia 的 description 類欄位是網站上的 HTML 片段。轉換規則（屬於 renderer 的一部分，
規則一改 renderer 代號就要換）：

- `<br>` 與區塊標籤（p、div、ul、li、table、tr…）斷行。
- `<li>` 的第一行前面加 `- `。
- 同一行裡的表格儲存格（td、th）用 ` | ` 相接。
- 其他標籤只去掉標籤、保留文字；`<script>`、`<style>` 的內容整段丟掉。
- 字元參照解碼（`&amp;`、`&nbsp;`、`&#124;`…）。
- 每一行的連續空白收成一個半形空白，頭尾去掉，空行丟掉。
  空白依 Python `str.split()` 的定義，包含 tab、換行、不換行空白（U+00A0）與 U+001C–U+001F，
  所以轉出來的每一行都不含換行類字元。

不認得的標籤一樣只去掉標籤，但會記到 `unknown_tags`，讓人檢查有沒有文字被當成標籤吃掉。
"""

from collections import Counter
from html.parser import HTMLParser

_BLOCK_TAGS = frozenset(
    {
        "p", "div", "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr",
        "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "hr", "dl", "dt", "dd",
    }
)  # fmt: skip
_CELL_TAGS = frozenset({"td", "th"})
_INLINE_TAGS = frozenset(
    {
        "a",
        "b",
        "i",
        "u",
        "s",
        "em",
        "strong",
        "span",
        "sub",
        "sup",
        "small",
        "font",
        "img",
    }
)
_SKIPPED_TAGS = frozenset({"script", "style"})


class _LineBuilder(HTMLParser):
    def __init__(self, unknown_tags: Counter[str] | None) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._cells: list[list[str]] = [[]]
        self._bullet = False
        self._skipping = 0
        self._unknown_tags = unknown_tags

    def flush(self) -> None:
        cells = (" ".join("".join(cell).split()) for cell in self._cells)
        text = " | ".join(cell for cell in cells if cell)
        if text:
            self.lines.append(f"- {text}" if self._bullet else text)
            self._bullet = False
        self._cells = [[]]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED_TAGS:
            self._skipping += 1
        elif tag == "br" or tag in _BLOCK_TAGS:
            self.flush()
            if tag == "li":
                self._bullet = True
        elif tag in _CELL_TAGS:
            self._cells.append([])
        elif tag not in _INLINE_TAGS and self._unknown_tags is not None:
            self._unknown_tags[tag] += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS:
            self._skipping = max(0, self._skipping - 1)
        elif tag in _BLOCK_TAGS:
            self.flush()
            if tag == "li":
                self._bullet = False

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._cells[-1].append(data)


def html_to_lines(value: str, unknown_tags: Counter[str] | None = None) -> list[str]:
    """把一個欄位的值轉成純文字行；沒有內容時回傳空清單。"""
    if "<" not in value and "&" not in value:
        # 沒有標籤也沒有字元參照：結果與走完整解析相同，只是比較快
        text = " ".join(value.split())
        return [text] if text else []
    builder = _LineBuilder(unknown_tags)
    builder.feed(value)
    builder.close()
    builder.flush()
    return builder.lines


def html_to_text(value: str, unknown_tags: Counter[str] | None = None) -> str:
    """把一個欄位的值轉成單行純文字（多行時用一個空白相接）。"""
    return " ".join(html_to_lines(value, unknown_tags))
