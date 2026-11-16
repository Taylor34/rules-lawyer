"""Wahapedia 快照 → datasheet 文字層：跨檔連結、排版、段落範圍、紀錄欄位。"""

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from rules_lawyer.ingest.psv import CsvFormatError
from rules_lawyer.ingest.textlayer import TextLayer, TextLayerError, record_bytes
from rules_lawyer.ingest.wahapedia import (
    DATASHEET_METHOD,
    RENDERER_NAME,
    RENDERER_VERSION,
    SNAPSHOT_FILES,
    SnapshotError,
    load_snapshot,
    render_datasheets,
)

Tables = dict[str, tuple[list[str], list[list[str]]]]

META = {
    "id_prefix": "fake:11th",
    "kind": "datasheet",
    "edition": "11th",
    "effective_date": None,
    "role": "primary",
    "source_type": "unofficial",
}


def _render(
    snapshot_dir: Path, data_root: Path
) -> tuple[dict[str, TextLayer], dict[str, Any]]:
    layers, stats = render_datasheets(load_snapshot(snapshot_dir, data_root), **META)
    return {layer.doc: layer for layer in layers}, stats


def _section(layer: TextLayer, name: str) -> str:
    (section,) = [s for s in layer.record["sections"] if s["name"] == name]
    return layer.text[section["start"] : section["end"]]


def test_one_document_per_datasheet(snapshot_dir: Path, data_root: Path) -> None:
    layers, stats = _render(snapshot_dir, data_root)
    # 文件 ID：<id_prefix>:<datasheet_id>@<由 Last_update 換算的快照版本>
    assert list(layers) == [
        "fake:11th:000000101@20260102T030405",
        "fake:11th:000000102@20260102T030405",
        "fake:11th:000000201@20260102T030405",
    ]
    assert stats["datasheets"] == 3
    assert stats["factions"] == 3
    assert stats["factions_with_datasheets"] == 2
    assert stats["chars"] == sum(len(layer.text) for layer in layers.values())


def test_full_layout(snapshot_dir: Path, data_root: Path, lancers_text: str) -> None:
    layers, _ = _render(snapshot_dir, data_root)
    assert layers["fake:11th:000000101@20260102T030405"].text == lancers_text


def test_sections_restore_their_text(
    snapshot_dir: Path, data_root: Path, lancers_text: str
) -> None:
    layers, _ = _render(snapshot_dir, data_root)
    layer = layers["fake:11th:000000101@20260102T030405"]
    sections = layer.record["sections"]
    assert [section["name"] for section in sections] == [
        "header",
        "profiles",
        "wargear",
        "abilities",
        "options",
        "composition",
        "points",
        "transport",
        "attached_by",
        "keywords",
        "legend",
    ]
    # 段落之間空一行，文件以一個換行結尾：依序取出每段再接回去就是全文
    restored = [layer.text[s["start"] : s["end"]] for s in sections]
    assert "\n\n".join(restored) + "\n" == lancers_text
    assert _section(layer, "header") == (
        "Glimmerfen Lancers\nFaction: Tidewatch Combine\nRole: Line Infantry"
    )
    assert (
        _section(layer, "points") == "Points\nUNIT COSTS\n5 models: 70\n10 models: 135"
    )
    assert _section(layer, "legend") == "Legend\nThey ride the fog."
    # 段落頭尾不含空白，彼此不重疊
    assert all(text == text.strip() for text in restored)
    assert all(
        a["end"] < b["start"] for a, b in zip(sections, sections[1:], strict=False)
    )


def test_links_across_files(snapshot_dir: Path, data_root: Path) -> None:
    layers, _ = _render(snapshot_dir, data_root)
    lancers = layers["fake:11th:000000101@20260102T030405"]
    captain = layers["fake:11th:000000102@20260102T030405"]
    automaton = layers["fake:11th:000000201@20260102T030405"]

    # Factions.csv：faction_id → 陣營名稱
    assert "Faction: Tidewatch Combine" in _section(lancers, "header")
    assert "Faction: Emberfold Syndics" in _section(automaton, "header")
    # Abilities.csv：ability_id → 能力名稱與參數；同一個 id 依 datasheet 的陣營取對應的那一筆
    assert 'Core: Mistwalk 6"' in _section(lancers, "abilities")
    assert "Faction: Tide Oath" in _section(lancers, "abilities")
    assert _section(automaton, "abilities") == "Abilities\nFaction: Ember Oath"
    # Datasheets_leader.csv：兩個方向都列出對方的名稱
    assert _section(captain, "leader") == (
        "Leader\nCan be attached to: Glimmerfen Lancers\nOnly one Fenwarden per unit."
    )
    assert _section(lancers, "attached_by") == (
        "Units that can be attached to this unit: Fenwarden Captain"
    )
    # 連到 Abilities.csv 的能力只列名稱，不展開說明
    assert "Move through fog" not in lancers.text


def test_sparse_datasheets(snapshot_dir: Path, data_root: Path) -> None:
    layers, _ = _render(snapshot_dir, data_root)
    # 數值列沒有名稱時不加標題；空的欄位連同標籤省略
    assert layers["fake:11th:000000102@20260102T030405"].text == (
        "Fenwarden Captain\n"
        "Faction: Tidewatch Combine\n"
        "Role: Character\n"
        "\n"
        "Profiles\n"
        'M 6" | T 4 | Sv 3+ | W 4 | Ld 6+ | OC 1\n'
        "\n"
        "Leader\n"
        "Can be attached to: Glimmerfen Lancers\n"
        "Only one Fenwarden per unit.\n"
    )
    # 沒有內容的段落整段省略；名稱空白的武器佔位列略過
    assert layers["fake:11th:000000201@20260102T030405"].text == (
        "Cinder Automaton\nFaction: Emberfold Syndics\n\nAbilities\nFaction: Ember Oath\n"
    )


def test_escaped_delimiter_and_embedded_newline(
    snapshot_dir: Path, data_root: Path
) -> None:
    # 來源檔裡 | 寫成 &#124;，文字層裡是 |
    raw = (snapshot_dir / "Datasheets_abilities.csv").read_bytes()
    assert b"&#124;" in raw
    layers, _ = _render(snapshot_dir, data_root)
    assert (
        "- A 5+ ward | 6+ in the open."
        in layers["fake:11th:000000101@20260102T030405"].text
    )
    # Abilities.csv 有欄位內換行（不加引號），整個快照仍然解析得對
    assert b"fog.\r\nSecond line" in (snapshot_dir / "Abilities.csv").read_bytes()
    table = load_snapshot(snapshot_dir, data_root).tables["Abilities.csv"]
    assert len(table.rows) == 3
    assert (
        table.rows[0]["description"]
        == "Move through fog.\r\nSecond line of the same field."
    )


def test_record_fields(snapshot_dir: Path, data_root: Path) -> None:
    layers, _ = _render(snapshot_dir, data_root)
    record = layers["fake:11th:000000101@20260102T030405"].record
    text = layers["fake:11th:000000101@20260102T030405"].text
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
        "last_update",
        "faction",
        "publication",
        "virtual",
        "url",
        "sources",
        "extractor",
        "text_sha256",
        "chars",
        "sections",
    ]
    assert record["logical_id"] == "fake:11th:000000101"
    assert record["version"] == "20260102T030405"
    assert record["last_update"] == "2026-01-02 03:04:05"
    assert record["title"] == "Glimmerfen Lancers"
    assert record["kind"] == "datasheet"
    assert record["edition"] == "11th"
    assert record["effective_date"] is None
    assert record["role"] == "primary"
    assert record["source_type"] == "unofficial"
    assert record["faction"] == {"id": "TDC", "name": "Tidewatch Combine"}
    assert record["publication"] == {
        "id": "000000901",
        "name": "Tidewatch Field Guide",
        "type": "Faction Pack",
        "edition": "11",
        "version": "1.0",
        "errata_date": "01.02.2026 0:00:00",
    }
    assert record["virtual"] is False
    assert record["url"] == "https://example.invalid/tdc/Glimmerfen-Lancers"
    assert record["extractor"] == {
        "name": RENDERER_NAME,
        "version": RENDERER_VERSION,
        "method": DATASHEET_METHOD,
    }
    assert DATASHEET_METHOD == "datasheet-text-v1"
    assert record["chars"] == len(text)
    assert record["text_sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert "pages" not in record

    automaton = layers["fake:11th:000000201@20260102T030405"].record
    assert automaton["virtual"] is True
    assert automaton["publication"] is None


def test_sources_list_every_csv_with_its_sha256(
    snapshot_dir: Path, data_root: Path
) -> None:
    layers, _ = _render(snapshot_dir, data_root)
    sources = layers["fake:11th:000000101@20260102T030405"].record["sources"]
    assert [source["path"] for source in sources] == [
        f"export/11ed/20260102T030405/{name}" for name in SNAPSHOT_FILES
    ]
    for source in sources:
        raw = (data_root / source["path"]).read_bytes()
        assert source["sha256"] == hashlib.sha256(raw).hexdigest()
    # 同一個快照的每張 datasheet 來源相同
    assert all(layer.record["sources"] == sources for layer in layers.values())


def test_orphan_rows_are_skipped_and_counted(
    snapshot_dir: Path, data_root: Path
) -> None:
    layers, stats = _render(snapshot_dir, data_root)
    assert stats["orphan_rows"] == {
        "Datasheets_leader.csv": 1,
        "Datasheets_wargear.csv": 1,
    }
    assert all("Ghost blade" not in layer.text for layer in layers.values())
    assert stats["unknown_factions"] == 0
    assert stats["unresolved_abilities"] == 0
    assert stats["unknown_html_tags"] == {}


def test_anomalies_are_counted(
    tmp_path: Path, tables: Tables, save_snapshot: Callable[..., Path]
) -> None:
    tables["Datasheets.csv"][1][2][2] = "XXX"  # 第三張 datasheet 的陣營不存在
    tables["Datasheets_abilities.csv"][1].append(
        ["000000201", "2", "000009999", "", "", "", "Core", ""]  # 連結目標不存在
    )
    tables["Datasheets_abilities.csv"][1].append(
        ["000000201", "3", "", "", "Odd", "<zz>kept</zz> text", "Datasheet", ""]
    )
    snapshot_dir = save_snapshot(
        tmp_path / "data" / "export" / "20260102T030405", tables
    )
    layers, stats = _render(snapshot_dir, tmp_path / "data")
    assert stats["unknown_factions"] == 1
    assert stats["unresolved_abilities"] == 1
    assert stats["unknown_html_tags"] == {"zz": 1}
    automaton = layers["fake:11th:000000201@20260102T030405"]
    assert automaton.record["faction"] is None
    # 陣營對不上時，同一個 id 取 Abilities.csv 裡的第一筆
    assert automaton.text == (
        "Cinder Automaton\n\nAbilities\nFaction: Tide Oath\nOdd: kept text\n"
    )


def test_rendering_is_repeatable(snapshot_dir: Path, data_root: Path) -> None:
    first, _ = _render(snapshot_dir, data_root)
    second, _ = _render(snapshot_dir, data_root)
    assert list(first) == list(second)
    for doc_id, layer in first.items():
        assert layer.text == second[doc_id].text
        assert record_bytes(layer.record) == record_bytes(second[doc_id].record)


def test_older_export_without_is_support_column(
    tmp_path: Path, tables: Tables, save_snapshot: Callable[..., Path]
) -> None:
    # 10th 的 Datasheets.csv 沒有 is_support 欄；少了非連結用的欄位不影響其他內容
    columns, rows = tables["Datasheets.csv"]
    index = columns.index("is_support")
    tables["Datasheets.csv"] = (
        [c for c in columns if c != "is_support"],
        [row[:index] + row[index + 1 :] for row in rows],
    )
    snapshot_dir = save_snapshot(
        tmp_path / "data" / "export" / "20260102T030405", tables
    )
    layers, _ = _render(snapshot_dir, tmp_path / "data")
    assert "\nLeader\n" in layers["fake:11th:000000102@20260102T030405"].text


def test_support_heading(
    tmp_path: Path, tables: Tables, save_snapshot: Callable[..., Path]
) -> None:
    columns, rows = tables["Datasheets.csv"]
    rows[1][columns.index("is_support")] = "true"
    snapshot_dir = save_snapshot(
        tmp_path / "data" / "export" / "20260102T030405", tables
    )
    layers, _ = _render(snapshot_dir, tmp_path / "data")
    text = layers["fake:11th:000000102@20260102T030405"].text
    assert "\nSupport\nCan be attached to: Glimmerfen Lancers\n" in text


def test_missing_file_is_an_error(snapshot_dir: Path, data_root: Path) -> None:
    (snapshot_dir / "Datasheets_keywords.csv").unlink()
    with pytest.raises(SnapshotError, match="Datasheets_keywords.csv"):
        load_snapshot(snapshot_dir, data_root)


def test_missing_key_column_is_an_error(
    tmp_path: Path, tables: Tables, save_snapshot: Callable[..., Path]
) -> None:
    tables["Datasheets_leader.csv"] = (["leader_id", "other"], [])
    snapshot_dir = save_snapshot(tmp_path / "data" / "snap", tables)
    with pytest.raises(SnapshotError, match="attached_id"):
        load_snapshot(snapshot_dir, tmp_path / "data")


@pytest.mark.parametrize(
    "rows", [[], [["not a timestamp"]], [["2026-01-02 03:04:05"]] * 2]
)
def test_last_update_must_be_one_timestamp(
    tmp_path: Path,
    tables: Tables,
    save_snapshot: Callable[..., Path],
    rows: list[list[str]],
) -> None:
    tables["Last_update.csv"] = (["last_update"], rows)
    snapshot_dir = save_snapshot(tmp_path / "data" / "snap", tables)
    with pytest.raises(SnapshotError, match="Last_update"):
        load_snapshot(snapshot_dir, tmp_path / "data")


def test_malformed_csv_is_an_error(snapshot_dir: Path, data_root: Path) -> None:
    path = snapshot_dir / "Datasheets_options.csv"
    path.write_bytes(
        path.read_bytes().replace(b"purely decorative", b"purely | decorative")
    )
    with pytest.raises(CsvFormatError, match="Datasheets_options.csv"):
        load_snapshot(snapshot_dir, data_root)


def test_unsafe_datasheet_id_is_an_error(
    tmp_path: Path, tables: Tables, save_snapshot: Callable[..., Path]
) -> None:
    # datasheet_id 會變成檔案路徑的一部分，含路徑字元時不產生任何文件
    tables["Datasheets.csv"][1][0][0] = "../../escape"
    snapshot_dir = save_snapshot(tmp_path / "data" / "snap", tables)
    with pytest.raises(TextLayerError, match="不允許的字元"):
        _render(snapshot_dir, tmp_path / "data")


def test_duplicate_datasheet_id_is_an_error(
    tmp_path: Path, tables: Tables, save_snapshot: Callable[..., Path]
) -> None:
    tables["Datasheets.csv"][1][1][0] = "000000101"
    snapshot_dir = save_snapshot(tmp_path / "data" / "snap", tables)
    with pytest.raises(SnapshotError, match="重複"):
        _render(snapshot_dir, tmp_path / "data")
