"""ingest 測試共用的假資料。

所有內容（陣營、單位、能力、數值、規則文字）都是自己編的，不取自任何真實語料。
CSV 的檔名與欄位名稱比照 Wahapedia 的匯出格式，因為那是被測程式要處理的格式本身。
"""

from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest

# 假快照的 Last_update 與對應的快照目錄名
LAST_UPDATE = "2026-01-02 03:04:05"
SNAPSHOT_NAME = "20260102T030405"

# 假 PDF 每一頁的內容；第 3 頁是空白頁
PDF_PAGES = (
    "Fake Rulebook\n1.01 Marsh stride\nA Glimmerfen unit moves 5 paces — café rules apply.",
    "1.02 Tide check\nRoll one die. On a 4+, the unit holds.",
    "",
    "Appendix\nNothing follows.",
)


def psv_bytes(
    columns: list[str],
    rows: list[list[str]],
    *,
    bom: bool = True,
    line_end: str = "\r\n",
) -> bytes:
    """照 Wahapedia 匯出檔的格式編碼：每個欄位後面一個 |，列尾換行，檔頭 BOM。"""
    lines = ["".join(f"{cell}|" for cell in row) + line_end for row in [columns, *rows]]
    return (b"\xef\xbb\xbf" if bom else b"") + "".join(lines).encode("utf-8")


def make_pdf(pages: tuple[str, ...] = PDF_PAGES) -> bytes:
    """用 PyMuPDF 產生一份假 PDF，一個字串一頁。"""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=420, height=595)
        if text:
            page.insert_text((40, 60), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


# 假快照的各個檔案：檔名 →（欄位、資料列）
def snapshot_tables() -> dict[str, tuple[list[str], list[list[str]]]]:
    return {
        "Last_update.csv": (["last_update"], [[LAST_UPDATE]]),
        "Factions.csv": (
            ["id", "name", "link"],
            [
                ["TDC", "Tidewatch Combine", "https://example.invalid/tdc"],
                ["EMB", "Emberfold Syndics", "https://example.invalid/emb"],
                ["NUL", "Nullharbor", "https://example.invalid/nul"],
            ],
        ),
        "Source.csv": (
            ["id", "name", "type", "edition", "version", "errata_date", "errata_link"],
            [
                [
                    "000000901",
                    "Tidewatch Field Guide",
                    "Faction Pack",
                    "11",
                    "1.0",
                    "01.02.2026 0:00:00",
                    "",
                ]
            ],
        ),
        "Datasheets.csv": (
            [
                "id",
                "name",
                "faction_id",
                "source_id",
                "legend",
                "role",
                "loadout",
                "transport",
                "virtual",
                "is_support",
                "leader_head",
                "leader_footer",
                "damaged_w",
                "damaged_description",
                "link",
            ],
            [
                [
                    "000000101",
                    "Glimmerfen Lancers",
                    "TDC",
                    "000000901",
                    "They ride the fog.",
                    "Line Infantry",
                    "<b>Every model is equipped with:</b> fen lance; reed knife.",
                    'Carries 6 <span class="kwb">REEDFOLK</span> models.',
                    "false",
                    "false",
                    "",
                    "",
                    "1-3",
                    "While damaged, subtract 1 from the Hit roll.",
                    "https://example.invalid/tdc/Glimmerfen-Lancers",
                ],
                [
                    "000000102",
                    "Fenwarden Captain",
                    "TDC",
                    "",
                    "",
                    "Character",
                    "",
                    "",
                    "false",
                    "false",
                    "",
                    "<i>Only one Fenwarden per unit.</i>",
                    "",
                    "",
                    "https://example.invalid/tdc/Fenwarden-Captain",
                ],
                [
                    "000000201",
                    "Cinder Automaton",
                    "EMB",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "true",
                    "true",
                    "",
                    "",
                    "",
                    "",
                    "",
                ],
            ],
        ),
        "Datasheets_models.csv": (
            [
                "datasheet_id",
                "line",
                "name",
                "M",
                "T",
                "Sv",
                "inv_sv",
                "inv_sv_descr",
                "W",
                "Ld",
                "OC",
                "base_size",
                "base_size_descr",
            ],
            [
                # 檔案順序與 line 相反，用來確認會依 line 排序
                [
                    "000000101",
                    "2",
                    "Lancer",
                    '7"',
                    "3",
                    "5+",
                    "-",
                    "",
                    "1",
                    "7+",
                    "2",
                    "",
                    "",
                ],
                [
                    "000000101",
                    "1",
                    "Lance Prime",
                    '7"',
                    "4",
                    "4+",
                    "5",
                    "against ranged attacks only",
                    "2",
                    "6+",
                    "1",
                    "32mm",
                    "oval",
                ],
                ["000000102", "1", "", '6"', "4", "3+", "", "", "4", "6+", "1", "", ""],
            ],
        ),
        "Datasheets_wargear.csv": (
            [
                "datasheet_id",
                "line",
                "line_in_wargear",
                "dice",
                "name",
                "description",
                "range",
                "type",
                "A",
                "BS_WS",
                "S",
                "AP",
                "D",
            ],
            [
                [
                    "000000101",
                    "1",
                    "1",
                    "",
                    "Fen lance – thrown",
                    "",
                    "18",
                    "Ranged",
                    "1",
                    "4",
                    "5",
                    "-1",
                    "2",
                ],
                [
                    "000000101",
                    "1",
                    "2",
                    "",
                    "Fen lance – braced",
                    "mist-piercing 2",
                    "Melee",
                    "Melee",
                    "2",
                    "3",
                    "6",
                    "-2",
                    "D3",
                ],
                # 沒有武器的佔位列：名稱空白，應該略過
                ["000000201", "", "1", "", "", "", "", "", "0", "-", "-", "0", "-"],
                # 找不到 datasheet 的列：應該略過並計入統計
                [
                    "000000999",
                    "1",
                    "1",
                    "",
                    "Ghost blade",
                    "",
                    "Melee",
                    "Melee",
                    "1",
                    "4",
                    "3",
                    "0",
                    "1",
                ],
            ],
        ),
        "Datasheets_abilities.csv": (
            [
                "datasheet_id",
                "line",
                "ability_id",
                "model",
                "name",
                "description",
                "type",
                "parameter",
            ],
            [
                ["000000101", "1", "000007001", "", "", "", "Core", '6"'],
                ["000000101", "2", "000007002", "", "", "", "Faction", ""],
                [
                    "000000101",
                    "3",
                    "",
                    "",
                    "Reed Wall",
                    "While in marsh, this unit has:<br><ul><li>+1 <b>T</b>.</li>"
                    "<li>A 5+ ward &#124; 6+ in the open.</li></ul>",
                    "Datasheet",
                    "",
                ],
                ["000000201", "1", "000007002", "", "", "", "Faction", ""],
            ],
        ),
        "Abilities.csv": (
            ["id", "name", "legend", "faction_id", "description"],
            [
                # 說明欄位內有不加引號的換行，一筆跨兩個實體行
                [
                    "000007001",
                    "Mistwalk",
                    "",
                    "",
                    "Move through fog.\r\nSecond line of the same field.",
                ],
                # 同一個 id 各陣營各一筆
                ["000007002", "Tide Oath", "", "TDC", "Tidewatch army rule."],
                ["000007002", "Ember Oath", "", "EMB", "Emberfold army rule."],
            ],
        ),
        "Datasheets_options.csv": (
            ["datasheet_id", "line", "button", "description"],
            [
                [
                    "000000101",
                    "1",
                    "•",
                    'The Lance Prime can swap its reed knife for:<ul class="x">'
                    "<li>1 bog hook</li><li>1 marsh lantern</li></ul>",
                ],
                ["000000101", "2", "*", "Lanterns are purely decorative."],
            ],
        ),
        "Datasheets_unit_composition.csv": (
            ["datasheet_id", "line", "description"],
            [["000000101", "1", "1 Lance Prime"], ["000000101", "2", "4-9 Lancers"]],
        ),
        "Datasheets_models_cost.csv": (
            ["datasheet_id", "line", "description", "cost"],
            [
                ["000000101", "1", '<div class="h">UNIT COSTS</div>', ""],
                ["000000101", "2", "5 models", "70"],
                ["000000101", "3", "10 models", " 135"],
            ],
        ),
        "Datasheets_leader.csv": (
            ["leader_id", "attached_id"],
            [["000000102", "000000101"], ["000000102", "000000998"]],
        ),
        "Datasheets_keywords.csv": (
            ["datasheet_id", "keyword", "model", "is_faction_keyword"],
            [
                ["000000101", "Tidewatch Combine", "", "true"],
                ["000000101", "Infantry", "", "false"],
                ["000000101", "Reedfolk", "", "false"],
                ["000000101", "Officer", "LANCE PRIME", "false"],
                ["000000101", "", "", "true"],
            ],
        ),
    }


# 假 datasheet 000000101 排版後的完整文字
LANCERS_TEXT = """\
Glimmerfen Lancers
Faction: Tidewatch Combine
Role: Line Infantry

Profiles
Lance Prime: M 7" | T 4 | Sv 4+ | W 2 | Ld 6+ | OC 1 | Inv Sv 5 (against ranged attacks only) | Base 32mm (oval)
Lancer: M 7" | T 3 | Sv 5+ | W 1 | Ld 7+ | OC 2 | Inv Sv -

Wargear
Fen lance – thrown: Range 18 | A 1 | BS 4 | S 5 | AP -1 | D 2
Fen lance – braced [mist-piercing 2]: Range Melee | A 2 | WS 3 | S 6 | AP -2 | D D3

Abilities
Core: Mistwalk 6"
Faction: Tide Oath
Reed Wall: While in marsh, this unit has:
- +1 T.
- A 5+ ward | 6+ in the open.
Damaged (1-3 wounds remaining): While damaged, subtract 1 from the Hit roll.

Wargear options
• The Lance Prime can swap its reed knife for:
- 1 bog hook
- 1 marsh lantern
* Lanterns are purely decorative.

Unit composition
1 Lance Prime
4-9 Lancers
Every model is equipped with: fen lance; reed knife.

Points
UNIT COSTS
5 models: 70
10 models: 135

Transport
Carries 6 REEDFOLK models.

Units that can be attached to this unit: Fenwarden Captain

Faction keywords: Tidewatch Combine
Keywords: Infantry, Reedfolk
Keywords (LANCE PRIME): Officer

Legend
They ride the fog.
"""


def write_snapshot(
    directory: Path,
    tables: dict[str, tuple[list[str], list[list[str]]]] | None = None,
) -> Path:
    """把假快照寫到 directory，回傳 directory。"""
    directory.mkdir(parents=True, exist_ok=True)
    for name, (columns, rows) in (tables or snapshot_tables()).items():
        (directory / name).write_bytes(psv_bytes(columns, rows))
    return directory


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    """假語料的 data_root，裡面有一個假快照與一份假 PDF。"""
    root = tmp_path / "data" / "fake"
    write_snapshot(root / "export" / "11ed" / SNAPSHOT_NAME)
    (root / "official").mkdir(parents=True)
    (root / "official" / "fake_rules.pdf").write_bytes(make_pdf())
    return root


@pytest.fixture
def snapshot_dir(data_root: Path) -> Path:
    return data_root / "export" / "11ed" / SNAPSHOT_NAME


@pytest.fixture
def fake_pdf() -> Callable[..., bytes]:
    return make_pdf


@pytest.fixture
def encode_psv() -> Callable[..., bytes]:
    return psv_bytes


@pytest.fixture
def tables() -> dict[str, tuple[list[str], list[list[str]]]]:
    """假快照各檔的內容，測試可以修改後再用 save_snapshot 寫出。"""
    return snapshot_tables()


@pytest.fixture
def save_snapshot() -> Callable[..., Path]:
    return write_snapshot


@pytest.fixture
def lancers_text() -> str:
    return LANCERS_TEXT


@pytest.fixture
def pdf_pages() -> tuple[str, ...]:
    return PDF_PAGES
