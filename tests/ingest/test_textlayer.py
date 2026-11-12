"""文字層與紀錄：文件 ID、存檔格式、讀回後 text[start:end] 不變。"""

import hashlib
import json
from pathlib import Path

import pytest

from rules_lawyer.ingest import (
    TextLayer,
    TextLayerError,
    iter_records,
    read_text_layer,
    text_layer_paths,
    text_sha256,
    write_text_layer,
)
from rules_lawyer.ingest.textlayer import (
    build_record,
    make_doc_id,
    record_bytes,
    split_doc_id,
)

# 存檔時最容易被動到的字元：\r\n、單獨的 \r、\x1e、U+2028、非 ASCII
TRICKY_TEXT = "first\r\nsecond\rthird\x1efourth fifth café ▪\n"


def _layer(doc_id: str = "fake:rulebook:2nd@1.1", text: str = TRICKY_TEXT) -> TextLayer:
    record = build_record(
        doc_id=doc_id,
        title="Fake Rulebook",
        kind="core_rules",
        edition="2nd",
        effective_date="2026-01-01",
        role="primary",
        source_type="official",
        sources=[{"path": "official/fake.pdf", "sha256": "0" * 64}],
        extractor={"name": "fake", "version": "1", "method": "fake-v1"},
        text=text,
        pages=[
            {"page": 1, "start": 0, "end": 14},
            {"page": 2, "start": 14, "end": len(text)},
        ],
    )
    return TextLayer(record=record, text=text)


def test_doc_id_round_trip() -> None:
    doc_id = make_doc_id("fake:datasheet:2nd:000000101", "20260102T030405")
    assert doc_id == "fake:datasheet:2nd:000000101@20260102T030405"
    assert split_doc_id(doc_id) == ("fake:datasheet:2nd:000000101", "20260102T030405")


@pytest.mark.parametrize(
    ("logical_id", "version"),
    [
        ("fake:../../etc", "1"),
        ("fake:a/b", "1"),
        ("fake:..", "1"),
        ("fake::x", "1"),
        ("fake:x", ""),
        ("fake:x", "1/2"),
        ("fake:x y", "1"),
        ("fake:x", "1@2"),
    ],
)
def test_doc_id_rejects_unsafe_parts(logical_id: str, version: str) -> None:
    # datasheet_id 來自語料，文件 ID 又會變成檔案路徑，所以不合法的字元一律拒絕
    with pytest.raises(TextLayerError):
        make_doc_id(logical_id, version)


def test_split_doc_id_requires_version() -> None:
    with pytest.raises(TextLayerError):
        split_doc_id("fake:rulebook:2nd")


def test_paths_follow_doc_id(tmp_path: Path) -> None:
    # 版本含 "."：副檔名要接在後面，不能把 ".1" 當成副檔名換掉
    text_path, record_path = text_layer_paths(tmp_path, "fake:rulebook:2nd@1.1")
    assert text_path == tmp_path / "fake" / "rulebook" / "2nd@1.1.txt"
    assert record_path == tmp_path / "fake" / "rulebook" / "2nd@1.1.json"


def test_record_fields_and_hash() -> None:
    record = _layer().record
    assert list(record) == [
        "schema",
        "doc",
        "logical_id",
        "version",
        "title",
        "kind",
        "edition",
        "effective_date",
        "role",
        "source_type",
        "sources",
        "extractor",
        "text_sha256",
        "chars",
        "pages",
    ]
    assert record["doc"] == "fake:rulebook:2nd@1.1"
    assert record["logical_id"] == "fake:rulebook:2nd"
    assert record["version"] == "1.1"
    # 字元數是 code point 數，不是位元組數
    assert record["chars"] == len(TRICKY_TEXT) != len(TRICKY_TEXT.encode("utf-8"))
    assert (
        record["text_sha256"] == hashlib.sha256(TRICKY_TEXT.encode("utf-8")).hexdigest()
    )
    assert record["text_sha256"] == text_sha256(TRICKY_TEXT)


def test_write_stores_text_verbatim(tmp_path: Path) -> None:
    layer = _layer()
    text_path, record_path = write_text_layer(tmp_path, layer)
    raw = text_path.read_bytes()
    # UTF-8、無 BOM、不轉換換行：檔案位元組就是 text.encode("utf-8")
    assert raw == TRICKY_TEXT.encode("utf-8")
    assert not raw.startswith(b"\xef\xbb\xbf")
    # 檔案的 sha256 就是紀錄裡的 text_sha256，可以用 sha256sum 直接核對
    assert hashlib.sha256(raw).hexdigest() == layer.record["text_sha256"]
    assert json.loads(record_path.read_bytes()) == layer.record
    assert record_path.read_bytes() == record_bytes(layer.record)


def test_read_back_restores_slices(tmp_path: Path) -> None:
    layer = _layer()
    write_text_layer(tmp_path, layer)
    loaded = read_text_layer(tmp_path, layer.doc)
    assert loaded.text == TRICKY_TEXT
    assert loaded.record == layer.record
    first, second = loaded.record["pages"]
    assert loaded.text[first["start"] : first["end"]] == "first\r\nsecond\r"
    assert (
        loaded.text[second["start"] : second["end"]] == "third\x1efourth fifth café ▪\n"
    )


def test_read_detects_modified_text(tmp_path: Path) -> None:
    layer = _layer()
    text_path, _ = write_text_layer(tmp_path, layer)
    text_path.write_bytes(text_path.read_bytes().replace(b"\r\n", b"\n"))
    with pytest.raises(TextLayerError, match="不符"):
        read_text_layer(tmp_path, layer.doc)


def test_read_detects_wrong_record(tmp_path: Path) -> None:
    layer = _layer()
    _, record_path = write_text_layer(tmp_path, layer)
    other = dict(layer.record, doc="fake:rulebook:2nd@9.9")
    record_path.write_bytes(record_bytes(other))
    with pytest.raises(TextLayerError, match="文件 ID"):
        read_text_layer(tmp_path, layer.doc)


def test_iter_records_lists_every_document(tmp_path: Path) -> None:
    for doc_id in (
        "fake:rulebook:2nd@1.1",
        "fake:rulebook:1st@1.0",
        "fake:sheet:2nd:7@s1",
    ):
        write_text_layer(tmp_path, _layer(doc_id))
    assert [record["doc"] for record in iter_records(tmp_path)] == [
        "fake:rulebook:1st@1.0",
        "fake:rulebook:2nd@1.1",
        "fake:sheet:2nd:7@s1",
    ]
