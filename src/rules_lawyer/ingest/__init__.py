"""ingest：把語料來源抽成固定、可稽核的文字層。

- PDF（core rules、勘誤）：`pdf.py`，抽取方式 `pdf-text-v1`。
- Wahapedia 匯出 CSV（datasheet）：`psv.py` 解析、`wahapedia.py` 排版，renderer `datasheet-text-v1`。
- 文字層與紀錄的格式、在 data/ 的存放方式：`textlayer.py`。
- 切塊：`chunk.py`，切塊器 A（依行裝箱）與 B（結構切塊），experiments/2026-11-24-chunking/README.md 第 2 節。
- 依語料設定整批執行：`python -m rules_lawyer.ingest --corpus corpora/<名稱>/corpus.toml`。

格式依 docs/adr/0001-eval-dataset-format.md 第 1、2 節。

讀取已經抽好的文字層（評測集 validator、標註工具用）：

    from rules_lawyer.ingest import read_text_layer

    layer = read_text_layer(Path("data/w40k/text"), "gw:core-rules:11th@2026-06-01")
    layer.text[start:end]      # 位置的原文
    layer.record["pages"]      # 逐頁的 page、start、end
"""

from .chunk import (
    DEFAULT_LIMIT,
    Break,
    Chunk,
    ChunkResult,
    Section,
    chunk_document,
    chunk_document_structured,
    chunk_record,
    chunk_set_sha256,
    chunk_text,
    chunk_text_structured,
    document_breaks,
    heading_breaks,
    section_breaks,
)
from .textlayer import (
    TextLayer,
    TextLayerError,
    iter_records,
    read_text_layer,
    text_layer_paths,
    text_sha256,
    write_text_layer,
)

__all__ = [
    "DEFAULT_LIMIT",
    "Break",
    "Chunk",
    "ChunkResult",
    "Section",
    "chunk_document",
    "chunk_document_structured",
    "chunk_record",
    "chunk_set_sha256",
    "chunk_text",
    "chunk_text_structured",
    "document_breaks",
    "heading_breaks",
    "section_breaks",
    "TextLayer",
    "TextLayerError",
    "iter_records",
    "read_text_layer",
    "text_layer_paths",
    "text_sha256",
    "write_text_layer",
]
