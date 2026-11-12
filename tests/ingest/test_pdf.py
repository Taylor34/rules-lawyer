"""PDF 抽取：用 PyMuPDF 現場產生的假 PDF 測試，不使用真實語料。"""

from collections.abc import Callable

import pymupdf

from rules_lawyer.ingest.pdf import PDF_METHOD, extract_pdf, pdf_extractor
from rules_lawyer.ingest.textlayer import text_sha256


def _page_texts(data: bytes) -> list[str]:
    """不經過被測程式，直接用 ADR-0001 固定的參數逐頁抽取。"""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [
            page.get_text("text", flags=pymupdf.TEXTFLAGS_TEXT, sort=False)
            for page in doc
        ]


def test_pages_cover_text_without_separators(fake_pdf: Callable[..., bytes]) -> None:
    data = fake_pdf()
    text, pages = extract_pdf(data)
    expected = _page_texts(data)

    assert [page["page"] for page in pages] == [1, 2, 3, 4]
    # 各頁直接相接：第一頁從 0 開始，每頁的 start 是上一頁的 end，最後一頁結束在文字結尾
    assert pages[0]["start"] == 0
    assert all(a["end"] == b["start"] for a, b in zip(pages, pages[1:], strict=False))
    assert pages[-1]["end"] == len(text)
    assert text == "".join(expected)
    # text[start:end] 還原每一頁的原文
    assert [text[page["start"] : page["end"]] for page in pages] == expected


def test_slices_contain_the_page_content(
    fake_pdf: Callable[..., bytes], pdf_pages: tuple[str, ...]
) -> None:
    text, pages = extract_pdf(fake_pdf())
    slices = [text[page["start"] : page["end"]] for page in pages]
    assert "1.01 Marsh stride" in slices[0]
    assert "1.02 Tide check" in slices[1]
    assert "1.02 Tide check" not in slices[0]
    assert "Nothing follows." in slices[3]
    # 空白頁沒有字元，start 與 end 相同
    assert slices[2] == ""
    assert pages[2]["start"] == pages[2]["end"]
    # 假 PDF 的每一行都抽得出來
    for source, extracted in zip(pdf_pages, slices, strict=True):
        for line in source.split("\n"):
            assert line.split(" — ")[0] in extracted


def test_text_follows_content_stream_order() -> None:
    # 先寫入頁面下方的文字，再寫入上方的文字：內容流順序與座標順序相反。
    # ADR-0001 固定 sort=False，抽出的順序要跟內容流，不能依座標重排。
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=595)
    page.insert_text((40, 400), "Written first, placed low.", fontsize=11)
    page.insert_text((40, 60), "Written second, placed high.", fontsize=11)
    data = doc.tobytes()
    doc.close()

    text, _ = extract_pdf(data)
    assert text.index("Written first") < text.index("Written second")
    with pymupdf.open(stream=data, filetype="pdf") as check:
        by_position = check[0].get_text("text", flags=pymupdf.TEXTFLAGS_TEXT, sort=True)
    # 確認這份假 PDF 真的分得出兩種順序
    assert by_position.index("Written second") < by_position.index("Written first")


def test_offsets_are_code_points(fake_pdf: Callable[..., bytes]) -> None:
    text, pages = extract_pdf(fake_pdf())
    # 假 PDF 含非 ASCII 字元，字元數與位元組數不同；位置用的是字元數
    assert "café" in text
    assert len(text.encode("utf-8")) > len(text)
    assert pages[-1]["end"] == len(text)


def test_extraction_is_repeatable(fake_pdf: Callable[..., bytes]) -> None:
    data = fake_pdf()
    first = extract_pdf(data)
    second = extract_pdf(data)
    assert first == second
    assert text_sha256(first[0]) == text_sha256(second[0])


def test_extractor_info_comes_from_the_loaded_library() -> None:
    info = pdf_extractor()
    assert info == {
        "name": "pymupdf",
        "version": pymupdf.__version__,
        "mupdf": pymupdf.mupdf_version,
        "method": PDF_METHOD,
        "flags": int(pymupdf.TEXTFLAGS_TEXT),
    }
    assert PDF_METHOD == "pdf-text-v1"
