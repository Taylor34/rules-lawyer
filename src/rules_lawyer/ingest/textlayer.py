"""文字層與紀錄：文件 ID、雜湊，以及在 data/ 的存放方式。

格式依 docs/adr/0001-eval-dataset-format.md 第 1、2 節。

存放方式（`text_root` 預設是 `<data_root>/text`）：

    <text_root>/<文件 ID 的 ":" 換成 "/">.txt    文字層
    <text_root>/<文件 ID 的 ":" 換成 "/">.json   紀錄

例如 `gw:core-rules:11th@2026-06-01` 存成 `gw/core-rules/11th@2026-06-01.txt`。

- 文字層：UTF-8、無 BOM、不轉換換行。檔案內容的 sha256 就是紀錄裡的 `text_sha256`。
- 紀錄：UTF-8 的 JSON，欄位順序固定，不含時間戳與絕對路徑，所以同一輸入重跑時逐位元組相同。
- 座標單位是 Unicode code point（Python `str` 的索引），`text[start:end]` 直接可用。
- 不得用 `str.splitlines()` 處理文字層，要分行就用 `split("\\n")`。
"""

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 紀錄格式的版本。欄位有不相容的變動時加一。
RECORD_SCHEMA = 1

# 文件 ID 每一段允許的字元。版本依 ADR-0001 第 2 節；邏輯 ID 的每一段比照辦理，
# 因為 ID 會直接變成檔案路徑（datasheet_id 來自語料，不能讓它帶出路徑分隔字元）。
_ID_PART = re.compile(r"[0-9A-Za-z._-]+")


class TextLayerError(ValueError):
    """文件 ID 不合法，或存檔的文字層與紀錄對不上。"""


@dataclass(frozen=True)
class TextLayer:
    """一份文件的文字層與它的紀錄。"""

    record: dict[str, Any]
    text: str

    @property
    def doc(self) -> str:
        return self.record["doc"]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_sha256(text: str) -> str:
    """文字的 sha256：`text.encode("utf-8")` 的雜湊（ADR-0001 第 1 節）。"""
    return sha256_hex(text.encode("utf-8"))


def make_doc_id(logical_id: str, version: str) -> str:
    """組出完整文件 ID `<邏輯 ID>@<版本>`，並檢查每一段的字元。"""
    parts = logical_id.split(":")
    for part in (*parts, version):
        if not _ID_PART.fullmatch(part) or part in {".", ".."}:
            raise TextLayerError(
                f"文件 ID 含不允許的字元（只能用 0-9A-Za-z._-）：{logical_id}@{version}"
            )
    return f"{logical_id}@{version}"


def split_doc_id(doc_id: str) -> tuple[str, str]:
    """把完整文件 ID 拆成（邏輯 ID、版本），並檢查格式。"""
    logical_id, sep, version = doc_id.rpartition("@")
    if not sep:
        raise TextLayerError(f"文件 ID 缺少 @<版本>：{doc_id}")
    make_doc_id(logical_id, version)
    return logical_id, version


def text_layer_paths(text_root: Path, doc_id: str) -> tuple[Path, Path]:
    """回傳一份文件的（文字層路徑、紀錄路徑）。"""
    logical_id, version = split_doc_id(doc_id)
    *dirs, last = logical_id.split(":")
    # 版本可能含 "."（例如 1.1），所以用字串相接，不用 with_suffix
    stem = text_root.joinpath(*dirs, f"{last}@{version}")
    return stem.with_name(stem.name + ".txt"), stem.with_name(stem.name + ".json")


def build_record(
    *,
    doc_id: str,
    title: str,
    kind: str,
    edition: str,
    effective_date: str | None,
    role: str,
    source_type: str,
    sources: list[dict[str, str]],
    extractor: dict[str, Any],
    text: str,
    pages: list[dict[str, int]] | None = None,
    sections: list[dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """組出一筆紀錄。欄位順序固定，雜湊與字元數由 `text` 算出。

    `pages` 只給有分頁的文件（PDF）；`sections` 只給 datasheet。
    `extra` 是各來源自己的 metadata，放在共同欄位之後。
    """
    logical_id, version = split_doc_id(doc_id)
    record: dict[str, Any] = {
        "schema": RECORD_SCHEMA,
        "doc": doc_id,
        "logical_id": logical_id,
        "version": version,
        "title": title,
        "kind": kind,
        "edition": edition,
        "effective_date": effective_date,
        "role": role,
        "source_type": source_type,
    }
    record.update(extra or {})
    record["sources"] = sources
    record["extractor"] = extractor
    record["text_sha256"] = text_sha256(text)
    record["chars"] = len(text)
    if pages is not None:
        record["pages"] = pages
    if sections is not None:
        record["sections"] = sections
    return record


def record_bytes(record: dict[str, Any]) -> bytes:
    """紀錄存檔時的位元組：縮排 2 格的 JSON，非 ASCII 字元不跳脫，結尾一個換行。"""
    return (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_text_layer(text_root: Path, layer: TextLayer) -> tuple[Path, Path]:
    """把文字層與紀錄寫到 `text_root`，已存在就覆蓋。回傳兩個檔案的路徑。"""
    text_path, record_path = text_layer_paths(text_root, layer.doc)
    text_path.parent.mkdir(parents=True, exist_ok=True)
    # 以位元組寫入：不加 BOM，也不會轉換文字裡的 \r、\n
    text_path.write_bytes(layer.text.encode("utf-8"))
    record_path.write_bytes(record_bytes(layer.record))
    return text_path, record_path


def read_text_layer(text_root: Path, doc_id: str) -> TextLayer:
    """讀出一份文件的文字層與紀錄，並確認兩者相符（文件 ID、字元數、sha256）。"""
    text_path, record_path = text_layer_paths(text_root, doc_id)
    record = json.loads(record_path.read_bytes())
    # 以位元組讀入再解碼：不轉換換行
    text = text_path.read_bytes().decode("utf-8")
    if record.get("doc") != doc_id:
        raise TextLayerError(
            f"紀錄的文件 ID 是 {record.get('doc')}，不是 {doc_id}：{record_path}"
        )
    if record.get("chars") != len(text) or record.get("text_sha256") != text_sha256(
        text
    ):
        raise TextLayerError(f"文字層與紀錄的字元數或 sha256 不符：{text_path}")
    return TextLayer(record=record, text=text)


def iter_records(text_root: Path) -> Iterator[dict[str, Any]]:
    """依檔案路徑順序，逐一讀出 `text_root` 下所有文件的紀錄（不讀文字層）。"""
    for path in sorted(text_root.rglob("*.json")):
        yield json.loads(path.read_bytes())
