"""Wahapedia 匯出快照 → 每張 datasheet 一份文字層。

一個快照是一個目錄，裡面是以 ID 互相連結的匯出檔（格式見 `psv.py`）。
這裡把每張 datasheet 連同它在其他檔案裡的資料排成一份純文字文件。

renderer 代號 `datasheet-text-v1`。版面（欄位順序、表格排法）一改就要換代號，
因為文字層是評測集位置的座標系（docs/adr/0001-eval-dataset-format.md）。

版面：

- 一份文件由數個段落組成，段落之間空一行，文件以一個換行結尾。
  段落依固定順序輸出，沒有內容的段落省略。每個段落的 `[start, end)` 記在紀錄的 `sections`。
- 表格（數值、武器）一列排成一行，每個值前面帶欄位標籤，用 ` | ` 相接。
  每一行都能單獨讀懂，切塊時把表格切開也不會掉標頭。
- 儲存格的值照原樣輸出，只做 HTML 轉純文字（見 `htmltext.py`）；空的儲存格連同標籤省略。
- 連到 Abilities.csv 的能力（Core、Faction）只列名稱與參數，不展開說明；
  datasheet 自己的能力列名稱與說明。
- 子表的列依 `line`、`line_in_wargear` 排序；沒有這兩欄的值時維持檔案裡的順序。
- 子表裡找不到對應 datasheet 的列略過，筆數記在統計裡。
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .htmltext import html_to_lines, html_to_text
from .psv import Table, parse_table
from .textlayer import TextLayer, build_record, make_doc_id, sha256_hex

RENDERER_NAME = "rules_lawyer.ingest.wahapedia"
RENDERER_VERSION = "1"
DATASHEET_METHOD = "datasheet-text-v1"

# renderer 會讀的檔案。每張 datasheet 的紀錄都把這些檔案列為來源。
SNAPSHOT_FILES = (
    "Last_update.csv",
    "Factions.csv",
    "Source.csv",
    "Datasheets.csv",
    "Datasheets_models.csv",
    "Datasheets_wargear.csv",
    "Datasheets_abilities.csv",
    "Abilities.csv",
    "Datasheets_options.csv",
    "Datasheets_unit_composition.csv",
    "Datasheets_models_cost.csv",
    "Datasheets_leader.csv",
    "Datasheets_keywords.csv",
)

# 以 datasheet_id 連回 Datasheets.csv 的子表
_CHILD_FILES = (
    "Datasheets_models.csv",
    "Datasheets_wargear.csv",
    "Datasheets_abilities.csv",
    "Datasheets_options.csv",
    "Datasheets_unit_composition.csv",
    "Datasheets_models_cost.csv",
    "Datasheets_keywords.csv",
)

# 連結用的欄位，缺了就無法處理
_KEY_COLUMNS = {
    "Last_update.csv": ("last_update",),
    "Factions.csv": ("id",),
    "Source.csv": ("id",),
    "Datasheets.csv": ("id",),
    "Abilities.csv": ("id",),
    "Datasheets_leader.csv": ("leader_id", "attached_id"),
    **{name: ("datasheet_id",) for name in _CHILD_FILES},
}

_LAST_UPDATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Datasheets_models.csv 裡直接拿欄位名稱當標籤的數值欄，依卡片上的順序
_PROFILE_COLUMNS = ("M", "T", "Sv", "W", "Ld", "OC")


class SnapshotError(ValueError):
    """快照缺檔、缺欄位，或內容與預期不符。"""


@dataclass(frozen=True)
class Snapshot:
    """讀進記憶體的一個快照。"""

    tables: dict[str, Table]
    # 來源檔清單：path（相對於語料的 data_root）與 sha256
    sources: tuple[dict[str, str], ...]
    # Last_update.csv 的時間戳原文，例如 2026-10-30 22:19:16
    last_update: str

    @property
    def version(self) -> str:
        """由 Last_update 換算的版本字串，例如 20261030T221916（與快照目錄名相同）。"""
        return datetime.strptime(self.last_update, _LAST_UPDATE_FORMAT).strftime(
            "%Y%m%dT%H%M%S"
        )


def load_snapshot(snapshot_dir: Path, data_root: Path) -> Snapshot:
    """讀入快照目錄裡 renderer 需要的檔案，並算出每個檔案的 sha256。"""
    tables: dict[str, Table] = {}
    sources: list[dict[str, str]] = []
    for name in SNAPSHOT_FILES:
        path = snapshot_dir / name
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise SnapshotError(f"快照缺少 {name}：{snapshot_dir}") from None
        table = parse_table(data, name)
        missing = [
            column for column in _KEY_COLUMNS[name] if column not in table.columns
        ]
        if missing:
            raise SnapshotError(f"{name} 缺少欄位 {missing}")
        tables[name] = table
        sources.append(
            {"path": path.relative_to(data_root).as_posix(), "sha256": sha256_hex(data)}
        )

    rows = tables["Last_update.csv"].rows
    last_update = rows[0]["last_update"].strip() if len(rows) == 1 else ""
    try:
        datetime.strptime(last_update, _LAST_UPDATE_FORMAT)
    except ValueError:
        raise SnapshotError(
            f"Last_update.csv 應該只有一筆 yyyy-MM-dd HH:mm:ss 的時間戳：{snapshot_dir}"
        ) from None
    return Snapshot(tables=tables, sources=tuple(sources), last_update=last_update)


def _number(value: str) -> int:
    value = value.strip()
    return int(value) if value.isascii() and value.isdigit() else 0


def _line_order(row: dict[str, str]) -> tuple[int, int]:
    return _number(row.get("line", "")), _number(row.get("line_in_wargear", ""))


def _join(items: list[str], separator: str) -> str:
    """把非空的項目相接。"""
    return separator.join(item for item in items if item)


def _unique(items: list[str]) -> list[str]:
    """去掉空的與重複的項目，保留第一次出現的順序。"""
    return list(dict.fromkeys(item for item in items if item))


def _labelled(label: str, value: str, note: str = "") -> str:
    """`標籤 值 (附註)`；值與附註都空時回傳空字串。"""
    parts = [value] if value else []
    if note:
        parts.append(f"({note})")
    return f"{label} {' '.join(parts)}" if parts else ""


def _titled(title: str, lines: list[str]) -> list[str]:
    """把標題接到第一行前面：`標題: 第一行`，其餘各行照舊。"""
    if title and lines:
        return [f"{title}: {lines[0]}", *lines[1:]]
    return [title] if title else lines


def _assemble(
    sections: list[tuple[str, list[str]]],
) -> tuple[str, list[dict[str, Any]]]:
    """把各段落接成一份文件，回傳（文字、各段落的範圍）。"""
    parts: list[str] = []
    spans: list[dict[str, Any]] = []
    offset = 0
    for name, lines in sections:
        body = "\n".join(lines)
        if not body:
            continue
        if parts:
            parts.append("\n\n")
            offset += 2
        spans.append({"name": name, "start": offset, "end": offset + len(body)})
        parts.append(body)
        offset += len(body)
    return ("".join(parts) + "\n" if parts else ""), spans


class _Renderer:
    """持有一個快照的索引，逐張 datasheet 排版。"""

    def __init__(self, snapshot: Snapshot) -> None:
        tables = snapshot.tables
        self.unknown_tags: Counter[str] = Counter()
        self.unresolved_abilities = 0
        self.unknown_factions = 0

        self.datasheets = tables["Datasheets.csv"].rows
        ids = [row["id"] for row in self.datasheets]
        if len(set(ids)) != len(ids):
            raise SnapshotError("Datasheets.csv 有重複的 id")
        self.names = {
            row["id"]: self.text(row.get("name", "")) for row in self.datasheets
        }

        self.factions = {row["id"]: row for row in tables["Factions.csv"].rows}
        self.publications = {row["id"]: row for row in tables["Source.csv"].rows}
        self.abilities: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in tables["Abilities.csv"].rows:
            self.abilities[row["id"]].append(row)

        self.orphan_rows: dict[str, int] = {}
        self.children: dict[str, dict[str, list[dict[str, str]]]] = {}
        for name in _CHILD_FILES:
            grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
            for row in tables[name].rows:
                grouped[row["datasheet_id"]].append(row)
            orphans = sum(
                len(rows) for key, rows in grouped.items() if key not in self.names
            )
            if orphans:
                self.orphan_rows[name] = orphans
            self.children[name] = grouped

        # Datasheets_leader.csv：leader_id 可以加入 attached_id
        self.attaches_to: dict[str, list[str]] = defaultdict(list)
        self.attached_by: dict[str, list[str]] = defaultdict(list)
        orphans = 0
        for row in tables["Datasheets_leader.csv"].rows:
            leader, attached = row["leader_id"], row["attached_id"]
            if leader in self.names and attached in self.names:
                self.attaches_to[leader].append(attached)
                self.attached_by[attached].append(leader)
            else:
                orphans += 1
        if orphans:
            self.orphan_rows["Datasheets_leader.csv"] = orphans

    # --- 儲存格轉純文字 ---

    def lines(self, value: str) -> list[str]:
        return html_to_lines(value, self.unknown_tags)

    def text(self, value: str) -> str:
        return html_to_text(value, self.unknown_tags)

    def cell(self, row: dict[str, str], column: str) -> str:
        return self.text(row.get(column, ""))

    def rows(self, name: str, datasheet_id: str) -> list[dict[str, str]]:
        return sorted(self.children[name].get(datasheet_id, []), key=_line_order)

    # --- 各段落 ---

    def header(self, sheet: dict[str, str]) -> list[str]:
        faction = self.factions.get(sheet.get("faction_id", ""))
        return [
            self.names[sheet["id"]],
            _labelled("Faction:", self.cell(faction, "name") if faction else ""),
            _labelled("Role:", self.cell(sheet, "role")),
        ]

    def profiles(self, sheet: dict[str, str]) -> list[str]:
        lines = []
        for row in self.rows("Datasheets_models.csv", sheet["id"]):
            stats = [
                *(
                    _labelled(label, self.cell(row, label))
                    for label in _PROFILE_COLUMNS
                ),
                _labelled(
                    "Inv Sv", self.cell(row, "inv_sv"), self.cell(row, "inv_sv_descr")
                ),
                _labelled(
                    "Base",
                    self.cell(row, "base_size"),
                    self.cell(row, "base_size_descr"),
                ),
            ]
            lines += _titled(self.cell(row, "name"), _unique([_join(stats, " | ")]))
        return lines

    def wargear(self, sheet: dict[str, str]) -> list[str]:
        lines = []
        for row in self.rows("Datasheets_wargear.csv", sheet["id"]):
            name = self.cell(row, "name")
            if not name:
                # 沒有武器的 datasheet 會有一列名稱空白、數值全是 - 的佔位列
                continue
            if rules := self.cell(row, "description"):
                name = f"{name} [{rules}]"
            skill = {"Ranged": "BS", "Melee": "WS"}.get(self.cell(row, "type"), "BS/WS")
            stats = [
                _labelled("Dice", self.cell(row, "dice")),
                _labelled("Range", self.cell(row, "range")),
                _labelled("A", self.cell(row, "A")),
                _labelled(skill, self.cell(row, "BS_WS")),
                _labelled("S", self.cell(row, "S")),
                _labelled("AP", self.cell(row, "AP")),
                _labelled("D", self.cell(row, "D")),
            ]
            lines += _titled(name, _unique([_join(stats, " | ")]))
        return lines

    def _linked_ability_name(self, row: dict[str, str], faction_id: str) -> str:
        """連到 Abilities.csv 的能力名稱。Abilities.csv 的 id 會重複（各陣營各一筆），先找同陣營的。"""
        if own := self.cell(row, "name"):
            return own
        candidates = self.abilities.get(row["ability_id"], [])
        for candidate in candidates:
            if candidate.get("faction_id", "") == faction_id:
                return self.cell(candidate, "name")
        if candidates:
            return self.cell(candidates[0], "name")
        self.unresolved_abilities += 1
        return ""

    def abilities_section(self, sheet: dict[str, str]) -> list[str]:
        linked: dict[str, list[str]] = {}
        own: list[str] = []
        for row in self.rows("Datasheets_abilities.csv", sheet["id"]):
            parameter = self.cell(row, "parameter")
            if row.get("ability_id", ""):
                name = self._linked_ability_name(row, sheet.get("faction_id", ""))
                if name:
                    group = self.cell(row, "type") or "Abilities"
                    linked.setdefault(group, []).append(_join([name, parameter], " "))
                continue
            model = self.cell(row, "model")
            name = _join(
                [self.cell(row, "name"), parameter, f"({model})" if model else ""], " "
            )
            own += _titled(name, self.lines(row.get("description", "")))
        lines = [
            f"{group}: {', '.join(_unique(names))}" for group, names in linked.items()
        ] + own

        damaged = self.lines(sheet.get("damaged_description", ""))
        if damaged:
            wounds = self.cell(sheet, "damaged_w")
            title = f"Damaged ({wounds} wounds remaining)" if wounds else "Damaged"
            lines += _titled(title, damaged)
        return lines

    def options(self, sheet: dict[str, str]) -> list[str]:
        lines = []
        for row in self.rows("Datasheets_options.csv", sheet["id"]):
            body = self.lines(row.get("description", ""))
            button = self.cell(row, "button")
            if body and button:
                body[0] = f"{button} {body[0]}"
            lines += body
        return lines

    def composition(self, sheet: dict[str, str]) -> list[str]:
        lines = []
        for row in self.rows("Datasheets_unit_composition.csv", sheet["id"]):
            lines += self.lines(row.get("description", ""))
        return lines + self.lines(sheet.get("loadout", ""))

    def points(self, sheet: dict[str, str]) -> list[str]:
        lines = []
        for row in self.rows("Datasheets_models_cost.csv", sheet["id"]):
            # 沒有 cost 的列是小標題（例如適用條件），照原樣列出
            lines.append(
                _join([self.cell(row, "description"), self.cell(row, "cost")], ": ")
            )
        return lines

    def leader(self, sheet: dict[str, str]) -> list[str]:
        targets = "; ".join(
            _unique([self.names[i] for i in self.attaches_to.get(sheet["id"], [])])
        )
        return [
            *self.lines(sheet.get("leader_head", "")),
            _labelled("Can be attached to:", targets),
            *self.lines(sheet.get("leader_footer", "")),
        ]

    def attached_by_section(self, sheet: dict[str, str]) -> list[str]:
        leaders = "; ".join(
            _unique([self.names[i] for i in self.attached_by.get(sheet["id"], [])])
        )
        return [_labelled("Units that can be attached to this unit:", leaders)]

    def keywords(self, sheet: dict[str, str]) -> list[str]:
        groups: dict[str, list[str]] = {}
        for row in self.children["Datasheets_keywords.csv"].get(sheet["id"], []):
            keyword = self.cell(row, "keyword")
            if not keyword:
                continue
            label = (
                "Faction keywords"
                if row.get("is_faction_keyword") == "true"
                else "Keywords"
            )
            if model := self.cell(row, "model"):
                label = f"{label} ({model})"
            groups.setdefault(label, []).append(keyword)
        return [
            f"{label}: {', '.join(_unique(keywords))}"
            for label, keywords in groups.items()
        ]

    # --- 一張 datasheet ---

    def render(self, sheet: dict[str, str]) -> tuple[str, list[dict[str, Any]]]:
        def headed(heading: str, lines: list[str]) -> list[str]:
            lines = [line for line in lines if line]
            return [heading, *lines] if lines else []

        leader_heading = "Support" if sheet.get("is_support") == "true" else "Leader"
        return _assemble(
            [
                ("header", [line for line in self.header(sheet) if line]),
                ("profiles", headed("Profiles", self.profiles(sheet))),
                ("wargear", headed("Wargear", self.wargear(sheet))),
                ("abilities", headed("Abilities", self.abilities_section(sheet))),
                ("options", headed("Wargear options", self.options(sheet))),
                ("composition", headed("Unit composition", self.composition(sheet))),
                ("points", headed("Points", self.points(sheet))),
                (
                    "transport",
                    headed("Transport", self.lines(sheet.get("transport", ""))),
                ),
                ("leader", headed(leader_heading, self.leader(sheet))),
                (
                    "attached_by",
                    [line for line in self.attached_by_section(sheet) if line],
                ),
                ("keywords", self.keywords(sheet)),
                ("legend", headed("Legend", self.lines(sheet.get("legend", "")))),
            ]
        )

    def metadata(self, sheet: dict[str, str]) -> dict[str, Any]:
        """紀錄裡 datasheet 專屬的 metadata。"""
        faction_id = sheet.get("faction_id", "")
        faction = self.factions.get(faction_id)
        if faction is None:
            self.unknown_factions += 1
        publication = self.publications.get(sheet.get("source_id", ""))
        return {
            "faction": {"id": faction_id, "name": self.cell(faction, "name")}
            if faction
            else None,
            # 這張 datasheet 出自哪一份出版品（Source.csv），欄位照原樣記錄
            "publication": {
                key: publication.get(key, "").strip()
                for key in ("id", "name", "type", "edition", "version", "errata_date")
            }
            if publication
            else None,
            "virtual": sheet.get("virtual") == "true",
            "url": sheet.get("link", "").strip(),
        }


def render_datasheets(
    snapshot: Snapshot,
    *,
    id_prefix: str,
    kind: str,
    edition: str,
    effective_date: str | None,
    role: str,
    source_type: str,
) -> tuple[list[TextLayer], dict[str, Any]]:
    """把快照裡的每張 datasheet 轉成一份文字層。

    回傳（文字層清單、統計）。文件 ID 是 `<id_prefix>:<datasheet_id>@<快照版本>`，
    清單依 Datasheets.csv 的順序。
    """
    renderer = _Renderer(snapshot)
    extractor = {
        "name": RENDERER_NAME,
        "version": RENDERER_VERSION,
        "method": DATASHEET_METHOD,
    }
    layers: list[TextLayer] = []
    for sheet in renderer.datasheets:
        text, sections = renderer.render(sheet)
        record = build_record(
            doc_id=make_doc_id(f"{id_prefix}:{sheet['id']}", snapshot.version),
            title=renderer.names[sheet["id"]],
            kind=kind,
            edition=edition,
            effective_date=effective_date,
            role=role,
            source_type=source_type,
            extra={"last_update": snapshot.last_update, **renderer.metadata(sheet)},
            sources=[dict(source) for source in snapshot.sources],
            extractor=dict(extractor),
            text=text,
            sections=sections,
        )
        layers.append(TextLayer(record=record, text=text))

    stats = {
        "datasheets": len(layers),
        "factions": len(renderer.factions),
        "factions_with_datasheets": len(
            {sheet.get("faction_id", "") for sheet in renderer.datasheets}
        ),
        "chars": sum(len(layer.text) for layer in layers),
        "orphan_rows": dict(sorted(renderer.orphan_rows.items())),
        "unknown_factions": renderer.unknown_factions,
        "unresolved_abilities": renderer.unresolved_abilities,
        "unknown_html_tags": dict(sorted(renderer.unknown_tags.items())),
    }
    return layers, stats
