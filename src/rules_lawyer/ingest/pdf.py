"""PDF → 文字層。

抽取方式由 docs/adr/0001-eval-dataset-format.md「文字層（T08）」固定，代號 `pdf-text-v1`：
PyMuPDF、`TEXTFLAGS_TEXT`、`sort=False`，各頁的結果直接相接，頁與頁之間不加分隔字元，
輸出原樣保留（不做任何正規化）。參數或相接方式一改就要換代號。
"""

from typing import Any

import pymupdf

PDF_METHOD = "pdf-text-v1"


def extract_pdf(data: bytes) -> tuple[str, list[dict[str, int]]]:
    """從 PDF 的位元組抽出文字層。

    回傳（文字、逐頁範圍）。逐頁範圍每筆是 `page`（從 1 起算的 PDF 頁序）、`start`、`end`，
    `text[start:end]` 就是該頁抽出的文字。
    """
    parts: list[str] = []
    pages: list[dict[str, int]] = []
    offset = 0
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for number, page in enumerate(doc, start=1):
            text = page.get_text("text", flags=pymupdf.TEXTFLAGS_TEXT, sort=False)
            parts.append(text)
            pages.append({"page": number, "start": offset, "end": offset + len(text)})
            offset += len(text)
    return "".join(parts), pages


def pdf_extractor() -> dict[str, Any]:
    """紀錄用的解析器資訊。版本與旗標值取自實際載入的 PyMuPDF，不寫死。"""
    return {
        "name": "pymupdf",
        "version": pymupdf.__version__,
        "mupdf": pymupdf.mupdf_version,
        "method": PDF_METHOD,
        "flags": int(pymupdf.TEXTFLAGS_TEXT),
    }
