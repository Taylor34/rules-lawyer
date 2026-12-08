"""讀取語料設定 `corpora/<名稱>/corpus.toml`。

設定檔只記錄語料「在哪裡、是哪一版」。ingest 用到的欄位：

- `[corpus]`：`name`、`data_root`（相對於 repo 根目錄）。
- `[[documents]]`（PDF）：`id`、`title`、`kind`、`edition`、`version`、`effective_date`、
  `role`、`source_type`、`format`、`path`；有 `sha256`、`pages` 時用來核對來源檔。
- `[[csv_sources]]`（Wahapedia 快照）：`id_prefix`、`title`、`kind`、`edition`、
  `effective_date`、`role`、`source_type`、`format`、`delimiter`、`encoding`、`path`；
  有 `version`（Last_update）、`manifest`、`factions`、`datasheets` 時用來核對快照。
- `[chunking]`（可省略）：`heading_pattern`，切塊器 B 認 PDF 強制斷點的標題樣式（Python re）。
  ingest 本身不切塊，只在讀設定時確認樣式編譯得過。
  `merge_sections`，切塊器 B 的消融選項「合併 datasheet 的相鄰小區段」用的段落名單
  （experiments/2026-11-26-v3/README.md 8.3）：非空字串的陣列、不重複。只在切塊時開啟這個選項才生效。

其餘欄位（`notes`、`source_url` 等）是給人看的，ingest 不讀。
"""

import re
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any


class CorpusConfigError(ValueError):
    """語料設定缺欄位，或寫了 ingest 不支援的值。"""


@dataclass(frozen=True)
class PdfSource:
    id: str
    title: str
    kind: str
    edition: str
    version: str
    effective_date: str | None
    role: str
    source_type: str
    path: str
    sha256: str | None
    pages: int | None


@dataclass(frozen=True)
class CsvSource:
    id_prefix: str
    title: str
    kind: str
    edition: str
    effective_date: str | None
    role: str
    source_type: str
    path: str
    # Last_update.csv 的時間戳原文，用來核對快照
    last_update: str | None
    # 快照 manifest 的路徑（相對於 repo 根目錄），用來核對各檔的 sha256
    manifest: str | None
    factions: int | None
    datasheets: int | None


@dataclass(frozen=True)
class Corpus:
    name: str
    data_root: str
    documents: tuple[PdfSource, ...]
    csv_sources: tuple[CsvSource, ...]
    # 切塊器 B 的標題樣式（[chunking] heading_pattern）；沒有設定時是 None，PDF 就沒有強制斷點
    heading_pattern: str | None = None
    # 消融選項「合併 datasheet 的相鄰小區段」的段落名單（[chunking] merge_sections）；沒有設定時是空的
    merge_sections: tuple[str, ...] = ()
    # 現行版的版次（[corpus] current_edition），版本過濾用它決定要留下哪一版；沒有設定時是 None
    current_edition: str | None = None


def _required(table: dict[str, Any], key: str, where: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value:
        raise CorpusConfigError(f"{where} 缺少 {key}")
    return value


def _effective_date(table: dict[str, Any], where: str) -> str | None:
    """生效日：空字串代表未確認或不適用，轉成 None；其餘必須是 YYYY-MM-DD。"""
    value = table.get("effective_date", "")
    if isinstance(value, date):
        return value.isoformat()
    if value == "":
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except TypeError, ValueError:
        raise CorpusConfigError(
            f"{where} 的 effective_date 不是 YYYY-MM-DD：{value!r}"
        ) from None


def _expect(table: dict[str, Any], key: str, expected: str, where: str) -> None:
    if table.get(key) != expected:
        raise CorpusConfigError(
            f"{where} 的 {key} 是 {table.get(key)!r}，ingest 只支援 {expected!r}"
        )


def load_corpus(path: Path) -> Corpus:
    """讀入語料設定並檢查 ingest 需要的欄位。"""
    with path.open("rb") as file:
        config = tomllib.load(file)
    corpus = config.get("corpus", {})

    documents = []
    for index, table in enumerate(config.get("documents", []), start=1):
        where = f"{path} 的第 {index} 筆 [[documents]]"
        _expect(table, "format", "pdf", where)
        documents.append(
            PdfSource(
                id=_required(table, "id", where),
                title=_required(table, "title", where),
                kind=_required(table, "kind", where),
                edition=_required(table, "edition", where),
                version=_required(table, "version", where),
                effective_date=_effective_date(table, where),
                role=_required(table, "role", where),
                source_type=_required(table, "source_type", where),
                path=_required(table, "path", where),
                sha256=table.get("sha256") or None,
                pages=table.get("pages"),
            )
        )

    csv_sources = []
    for index, table in enumerate(config.get("csv_sources", []), start=1):
        where = f"{path} 的第 {index} 筆 [[csv_sources]]"
        _expect(table, "format", "csv", where)
        _expect(table, "delimiter", "|", where)
        _expect(table, "encoding", "utf-8-sig", where)
        csv_sources.append(
            CsvSource(
                id_prefix=_required(table, "id_prefix", where),
                title=_required(table, "title", where),
                kind=_required(table, "kind", where),
                edition=_required(table, "edition", where),
                effective_date=_effective_date(table, where),
                role=_required(table, "role", where),
                source_type=_required(table, "source_type", where),
                path=_required(table, "path", where),
                last_update=table.get("version") or None,
                manifest=table.get("manifest") or None,
                factions=table.get("factions"),
                datasheets=table.get("datasheets"),
            )
        )

    chunking = config.get("chunking", {})
    heading_pattern = chunking.get("heading_pattern")
    if heading_pattern is not None:
        where = f"{path} 的 [chunking] heading_pattern"
        if not isinstance(heading_pattern, str) or not heading_pattern:
            raise CorpusConfigError(f"{where} 要是非空字串")
        try:
            re.compile(heading_pattern)
        except re.error as error:
            raise CorpusConfigError(f"{where} 不是合法的 Python re：{error}") from None

    merge_sections = chunking.get("merge_sections", [])
    where = f"{path} 的 [chunking] merge_sections"
    if not isinstance(merge_sections, list) or not all(
        isinstance(name, str) and name for name in merge_sections
    ):
        raise CorpusConfigError(f"{where} 要是非空字串的陣列")
    if len(set(merge_sections)) != len(merge_sections):
        raise CorpusConfigError(f"{where} 有重複的段落名稱")

    current_edition = corpus.get("current_edition")
    if current_edition is not None and (
        not isinstance(current_edition, str) or not current_edition
    ):
        raise CorpusConfigError(f"{path} 的 [corpus] current_edition 要是非空字串")

    return Corpus(
        name=_required(corpus, "name", f"{path} 的 [corpus]"),
        data_root=_required(corpus, "data_root", f"{path} 的 [corpus]"),
        documents=tuple(documents),
        csv_sources=tuple(csv_sources),
        heading_pattern=heading_pattern,
        merge_sections=tuple(merge_sections),
        current_edition=current_edition,
    )
