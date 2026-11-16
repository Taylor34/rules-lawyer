"""文字層的介面：validator 檢查位置時，由呼叫端傳入。

文字層的定義見 docs/adr/0001-eval-dataset-format.md「評測集格式」第 1 節。
這裡只定義 validator 需要的最小資料（文字與逐頁範圍），不規定文字層存在哪裡、
怎麼讀出來；呼叫端自己準備一個 `TextLayerProvider`。

座標單位是 Unicode code point，也就是 Python `str` 的索引，`text[start:end]` 直接可用。
"""

import bisect
import hashlib
from collections.abc import Callable
from dataclasses import dataclass

# `check` 的長度：sha256 的前 12 個十六進位字元（ADR-0001 第 3 節）
CHECK_LENGTH = 12


@dataclass(frozen=True, slots=True)
class PageSpan:
    """一頁在文字層上的範圍 `[start, end)`。`page` 是從 1 起算的 PDF 頁序。"""

    page: int
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class TextLayer:
    """一份文件的文字層。沒有分頁的文件（例如 datasheet），`pages` 是 None。"""

    doc: str
    text: str
    pages: tuple[PageSpan, ...] | None = None

    def page_by_number(self, page: int) -> PageSpan | None:
        """回傳頁序是 `page` 的那一頁；沒有這一頁或文件沒有分頁時回傳 None。"""
        for span in self.pages or ():
            if span.page == page:
                return span
        return None

    def page_at(self, offset: int) -> PageSpan | None:
        """回傳含有 `offset` 這個字元的那一頁；找不到或文件沒有分頁時回傳 None。"""
        if not self.pages:
            return None
        index = bisect.bisect_right(self.pages, offset, key=lambda span: span.start) - 1
        if index < 0:
            return None
        span = self.pages[index]
        return span if span.start <= offset < span.end else None


# 輸入完整文件 ID，回傳那份文件的文字層；本機沒有這份文字層時回傳 None。
type TextLayerProvider = Callable[[str], TextLayer | None]


def text_sha256(text: str) -> str:
    """文字的 sha256：`text.encode("utf-8")` 的雜湊。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def span_check(text: str, start: int, end: int) -> str:
    """位置的 `check`：`text[start:end]` 以 UTF-8 編碼後，sha256 的前 12 個十六進位字元。"""
    return text_sha256(text[start:end])[:CHECK_LENGTH]


def is_blank(char: str) -> bool:
    """位置的頭尾不得是空白字元；這裡的空白字元以 `str.isspace()` 為準。

    注意 `\\x1c`–`\\x1f` 也算空白（與 `str.strip()` 的行為相同），
    所以位置不能以文字層裡的 `\\x1e` 開頭或結尾。
    """
    return char.isspace()


def pages_problem(layer: TextLayer) -> str | None:
    """檢查逐頁範圍是否依頁序直接相接並涵蓋整份文字；有問題時回傳說明。"""
    if layer.pages is None:
        return None
    if not layer.pages:
        return "pages 是空的；沒有分頁的文件請用 None"
    expected_start = 0
    previous_page = 0
    for span in layer.pages:
        if span.page <= previous_page:
            return f"頁序沒有遞增：第 {previous_page} 頁之後是第 {span.page} 頁"
        if span.start != expected_start or span.end < span.start:
            return (
                f"第 {span.page} 頁的範圍 [{span.start}:{span.end}) "
                f"沒有接在前一頁之後（應從 {expected_start} 開始）"
            )
        expected_start = span.end
        previous_page = span.page
    if expected_start != len(layer.text):
        return f"最後一頁結束在 {expected_start}，文字長度是 {len(layer.text)}"
    return None
