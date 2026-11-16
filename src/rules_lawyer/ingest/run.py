"""依語料設定抽出所有文字層，寫到 data/，並回報統計。

只讀 `data_root` 裡已有的檔案，不下載任何東西。來源檔與設定檔記錄的 sha256、頁數、
datasheet 數不符時直接報錯：設定檔指定的是哪一份檔案，抽出來的就必須是那一份。
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from .corpus import Corpus, CsvSource, PdfSource, load_corpus
from .textlayer import (
    TextLayer,
    build_record,
    make_doc_id,
    record_bytes,
    sha256_hex,
    write_text_layer,
)
from .wahapedia import load_snapshot, render_datasheets

# 文字層放在 <data_root>/<TEXT_DIR>/
TEXT_DIR = "text"


class IngestError(ValueError):
    """來源檔與語料設定對不上。"""


def ingest_pdf(source: PdfSource, data_root: Path) -> TextLayer:
    """抽出一份 PDF 的文字層。"""
    # PyMuPDF 只在處理 PDF 時才需要載入
    from .pdf import extract_pdf, pdf_extractor

    data = (data_root / source.path).read_bytes()
    digest = sha256_hex(data)
    if source.sha256 and digest != source.sha256:
        raise IngestError(
            f"{source.path} 的 sha256 是 {digest}，語料設定記錄的是 {source.sha256}"
        )
    text, pages = extract_pdf(data)
    if source.pages is not None and len(pages) != source.pages:
        raise IngestError(
            f"{source.path} 有 {len(pages)} 頁，語料設定記錄的是 {source.pages} 頁"
        )
    record = build_record(
        doc_id=make_doc_id(source.id, source.version),
        title=source.title,
        kind=source.kind,
        edition=source.edition,
        effective_date=source.effective_date,
        role=source.role,
        source_type=source.source_type,
        sources=[{"path": source.path, "sha256": digest}],
        extractor=pdf_extractor(),
        text=text,
        pages=pages,
    )
    return TextLayer(record=record, text=text)


def _check_manifest(manifest_path: Path, sources: tuple[dict[str, str], ...]) -> None:
    """確認讀到的每個檔案都與快照 manifest 記錄的 sha256 相同。"""
    manifest = json.loads(manifest_path.read_bytes())
    expected = {entry["name"]: entry["sha256"] for entry in manifest["files"]}
    for source in sources:
        name = Path(source["path"]).name
        if expected.get(name) != source["sha256"]:
            raise IngestError(
                f"{source['path']} 的 sha256 是 {source['sha256']}，"
                f"{manifest_path} 記錄的是 {expected.get(name)}"
            )


def ingest_csv_source(
    source: CsvSource, data_root: Path, repo_root: Path
) -> tuple[list[TextLayer], dict[str, Any]]:
    """把一個 Wahapedia 快照的每張 datasheet 轉成文字層。回傳（文字層清單、統計）。"""
    snapshot_dir = data_root / source.path
    snapshot = load_snapshot(snapshot_dir, data_root)
    if source.manifest:
        _check_manifest(repo_root / source.manifest, snapshot.sources)
    # 文件 ID 的版本是快照目錄名（ADR-0001 第 2 節），它必須與 Last_update.csv 的時間戳一致
    if snapshot.version != snapshot_dir.name:
        raise IngestError(
            f"{source.path}：Last_update.csv 是 {snapshot.last_update}（{snapshot.version}），"
            f"與快照目錄名 {snapshot_dir.name} 不符"
        )
    if source.last_update and source.last_update != snapshot.last_update:
        raise IngestError(
            f"{source.path}：Last_update.csv 是 {snapshot.last_update}，"
            f"語料設定記錄的是 {source.last_update}"
        )
    layers, stats = render_datasheets(
        snapshot,
        id_prefix=source.id_prefix,
        kind=source.kind,
        edition=source.edition,
        effective_date=source.effective_date,
        role=source.role,
        source_type=source.source_type,
    )
    for key, expected in (
        ("factions", source.factions),
        ("datasheets", source.datasheets),
    ):
        if expected is not None and stats[key] != expected:
            raise IngestError(
                f"{source.path}：{key} 是 {stats[key]}，語料設定記錄的是 {expected}"
            )
    stats = {
        "id_prefix": source.id_prefix,
        "edition": source.edition,
        "version": snapshot.version,
        "last_update": snapshot.last_update,
        **stats,
    }
    return layers, stats


def layers_digest(layers: list[TextLayer]) -> str:
    """一組文字層的總雜湊：依文件 ID 排序後，逐筆串接文件 ID、文字 sha256、紀錄 sha256。

    用來比對兩次執行的輸出是否完全相同。
    """
    digest = hashlib.sha256()
    for layer in sorted(layers, key=lambda layer: layer.doc):
        line = f"{layer.doc}\t{layer.record['text_sha256']}\t{sha256_hex(record_bytes(layer.record))}\n"
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def ingest_corpus(
    corpus_path: Path,
    *,
    repo_root: Path,
    out: Path | None = None,
    only: frozenset[str] = frozenset({"pdf", "csv"}),
) -> dict[str, Any]:
    """依語料設定抽出文字層並寫檔，回傳統計。

    `out` 是文字層的根目錄，預設 `<repo_root>/<data_root>/text`。
    `only` 可以限制只處理 `pdf` 或 `csv`。
    """
    corpus: Corpus = load_corpus(corpus_path)
    data_root = repo_root / corpus.data_root
    text_root = out if out is not None else data_root / TEXT_DIR
    report: dict[str, Any] = {
        "corpus": corpus.name,
        "text_root": str(text_root),
        "pdf": [],
        "csv": [],
    }
    written: list[TextLayer] = []

    if "pdf" in only:
        for document in corpus.documents:
            layer = ingest_pdf(document, data_root)
            write_text_layer(text_root, layer)
            written.append(layer)
            report["pdf"].append(
                {
                    "doc": layer.doc,
                    "pages": len(layer.record["pages"]),
                    "chars": layer.record["chars"],
                    "text_sha256": layer.record["text_sha256"],
                }
            )

    if "csv" in only:
        for source in corpus.csv_sources:
            layers, stats = ingest_csv_source(source, data_root, repo_root)
            for layer in layers:
                write_text_layer(text_root, layer)
            written.extend(layers)
            report["csv"].append({**stats, "digest": layers_digest(layers)})

    if len({layer.doc for layer in written}) != len(written):
        raise IngestError("語料設定產生了重複的文件 ID")
    report["documents"] = len(written)
    report["digest"] = layers_digest(written)
    return report
