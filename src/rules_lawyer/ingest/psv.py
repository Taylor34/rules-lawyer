"""Wahapedia 匯出檔的解析：`|` 分隔的 CSV。

格式是對 11th（20261030T221916）與 10th（20260613T120241）兩個快照實測的結果，
官方的 Export Data Specs 只寫了「`|` 分隔、UTF-8」：

- UTF-8，檔頭有 BOM。
- 每一列（含標頭）的每個欄位後面都有一個 `|`，所以列尾是 `|` 加換行（CRLF）。
- 沒有引號機制。欄位裡的 `"` 是字面值（HTML 屬性、吋的符號）。
- 欄位裡可以有換行，而且不加引號；一筆紀錄因此會跨好幾個實體行。
  Python 的 csv 模組會把這種換行當成列尾，所以不能用它。
- 兩個快照都沒有欄位含 `|` 的例子，規格也沒有定義跳脫方式。欄位是 HTML，
  要表示 `|` 只能寫成字元參照（例如 `&#124;`），那是在轉純文字時解碼，不是這一層的事。

做法：以標頭決定欄位數 N，整個檔案用 `|` 切開後每 N 個一筆。每一筆之後必須接著換行，
否則代表欄位數對不上（例如欄位裡有沒跳脫的 `|`），直接報錯，不猜測。
"""

from dataclasses import dataclass

DELIMITER = "|"


class CsvFormatError(ValueError):
    """檔案不是預期的 Wahapedia 匯出格式。"""


@dataclass(frozen=True)
class Table:
    """一個匯出檔的內容。每一筆是「欄位名稱 → 原始字串」，值不做任何處理。"""

    name: str
    columns: tuple[str, ...]
    rows: tuple[dict[str, str], ...]


def _strip_line_end(token: str) -> str | None:
    """去掉開頭的一個換行；開頭不是換行時回傳 None。"""
    if token.startswith("\r\n"):
        return token[2:]
    if token.startswith("\n"):
        return token[1:]
    return None


def parse_table(data: bytes, name: str) -> Table:
    """解析一個匯出檔。`name` 只用在錯誤訊息與回傳的 `Table.name`。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvFormatError(f"{name}：不是合法的 UTF-8（{exc}）") from exc

    header = text.partition("\n")[0].removesuffix("\r")
    if not header.endswith(DELIMITER):
        raise CsvFormatError(
            f"{name}：標頭列的結尾不是 {DELIMITER}，不是預期的匯出格式"
        )
    columns = tuple(header[: -len(DELIMITER)].split(DELIMITER))
    if "" in columns or len(set(columns)) != len(columns):
        raise CsvFormatError(f"{name}：標頭有空白或重複的欄位名稱：{list(columns)}")

    width = len(columns)
    # 前 width 個是標頭；之後每 width 個一筆，最後剩下檔尾的換行（或空字串）
    tokens = text.split(DELIMITER)[width:]
    rows: list[dict[str, str]] = []
    index = 0
    while index + width < len(tokens):
        first = _strip_line_end(tokens[index])
        if first is None:
            raise CsvFormatError(
                f"{name}：第 {len(rows)} 筆資料之後沒有接著換行，欄位數對不上（每筆應有 {width} 欄）。"
                f"可能有欄位含未跳脫的 {DELIMITER}"
            )
        rows.append(
            dict(zip(columns, (first, *tokens[index + 1 : index + width]), strict=True))
        )
        index += width
    tail = tokens[index:]
    if tail not in (["\r\n"], ["\n"], [""]):
        raise CsvFormatError(
            f"{name}：第 {len(rows)} 筆資料之後剩下不完整的一筆（每筆應有 {width} 欄）。"
            f"可能是檔案被截斷，或有欄位含未跳脫的 {DELIMITER}"
        )
    return Table(name=name, columns=columns, rows=tuple(rows))
