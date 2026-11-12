"""T08 PDF 解析器比較腳本。

對指定頁以多個解析器抽取文字，計算耗時、重現性、詞覆蓋率、段落連續率。
抽出的原文只寫到 --out 目錄（應放在 data/ 或 repo 外），不進版控。

執行（需另外安裝解析器，不屬於專案依賴）：
    uv run --python 3.14 --with pymupdf==2.1 --with pymupdf4llm==2.1 \
        --with pdfplumber==0.11.10 --with pypdf==7.0.1 \
        python experiments/2026-11-12-pdf-parser/compare.py <pdf> 9,14,18,33,57,67,86,87 --out <dir>
    # Docling 依賴較重，另開環境並加上 --with docling==2.150.0，再傳 --methods docling
"""

import argparse
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from statistics import mean

import pymupdf


def ex_pymupdf(pdf: str, page: int, sort: bool = False) -> str:
    with pymupdf.open(pdf) as doc:
        return doc[page - 1].get_text("text", sort=sort)


def ex_pymupdf4llm(pdf: str, page: int) -> str:
    import pymupdf4llm

    return pymupdf4llm.to_markdown(pdf, pages=[page - 1], show_progress=False)


def ex_pdfplumber(pdf: str, page: int) -> str:
    import pdfplumber

    with pdfplumber.open(pdf) as doc:
        return doc.pages[page - 1].extract_text() or ""


def ex_pypdf(pdf: str, page: int, mode: str = "plain") -> str:
    import pypdf

    return pypdf.PdfReader(pdf).pages[page - 1].extract_text(extraction_mode=mode)


def ex_pypdfium2(pdf: str, page: int) -> str:
    import pypdfium2

    doc = pypdfium2.PdfDocument(pdf)
    try:
        return doc[page - 1].get_textpage().get_text_range()
    finally:
        doc.close()


_docling_converter = None


def ex_docling(pdf: str, page: int) -> str:
    global _docling_converter
    if _docling_converter is None:
        from docling.document_converter import DocumentConverter

        _docling_converter = DocumentConverter()
    result = _docling_converter.convert(pdf, page_range=(page, page))
    return result.document.export_to_markdown()


METHODS = {
    "pymupdf": ex_pymupdf,
    "pymupdf_sort": lambda pdf, p: ex_pymupdf(pdf, p, sort=True),
    "pymupdf4llm": ex_pymupdf4llm,
    "pdfplumber": ex_pdfplumber,
    "pypdf": ex_pypdf,
    "pypdf_layout": lambda pdf, p: ex_pypdf(pdf, p, mode="layout"),
    "pypdfium2": ex_pypdfium2,
    "docling": ex_docling,
}


def norm(s: str) -> str:
    """只留英數小寫，用來比對段落是否連續出現（忽略空白與換行差異）。"""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def words(s: str) -> Counter:
    return Counter(w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 1)


def reference(pdf: str, pages: list[int]) -> dict:
    """參考資料取自 PDF 的幾何資訊：詞（與順序無關）與原生文字區塊（段落）。"""
    ref = {}
    with pymupdf.open(pdf) as doc:
        for p in pages:
            page = doc[p - 1]
            blocks = [norm(b[4]) for b in page.get_text("blocks") if b[6] == 0]
            ref[p] = {
                "words": words(" ".join(w[4] for w in page.get_text("words"))),
                "blocks": [b for b in blocks if len(b) >= 30],
            }
    return ref


def word_recall(ref: Counter, got: Counter) -> float:
    total = sum(ref.values())
    return sum(min(c, got[w]) for w, c in ref.items()) / total if total else 1.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("pages", help="逗號分隔的頁碼（從 1 開始）")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--methods", default=",".join(k for k in METHODS if k != "docling"))
    args = ap.parse_args()

    pages = [int(x) for x in args.pages.split(",")]
    methods = args.methods.split(",")
    args.out.mkdir(parents=True, exist_ok=True)
    ref = reference(args.pdf, pages)

    rows = []
    for name in methods:
        fn = METHODS[name]
        fn(args.pdf, pages[0])  # 暖身：排除模型載入等一次性成本
        for p in pages:
            t0 = time.perf_counter()
            first = fn(args.pdf, p)
            sec = time.perf_counter() - t0
            second = fn(args.pdf, p)
            (args.out / f"{name}_p{p}.txt").write_text(first, encoding="utf-8")
            blocks = ref[p]["blocks"]
            flat = norm(first)
            rows.append(
                {
                    "method": name,
                    "page": p,
                    "sec": round(sec, 4),
                    "chars": len(first),
                    "sha256": hashlib.sha256(first.encode()).hexdigest(),
                    "deterministic": first == second,
                    "word_recall": round(word_recall(ref[p]["words"], words(first)), 4),
                    "block_contiguity": round(
                        sum(b in flat for b in blocks) / len(blocks), 4
                    ),
                }
            )
    (args.out / "metrics.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")

    print(
        f"{'method':14} {'sec/page':>9} {'determ':>7} {'word_rec':>9} {'blk_cont':>9}"
    )
    for name in methods:
        r = [x for x in rows if x["method"] == name]
        print(
            f"{name:14} {mean(x['sec'] for x in r):9.4f} {all(x['deterministic'] for x in r)!s:>7} "
            f"{mean(x['word_recall'] for x in r):9.3f} {mean(x['block_contiguity'] for x in r):9.3f}"
        )


if __name__ == "__main__":
    main()
