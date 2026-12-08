"""Wahapedia 匯出格式的解析：BOM、列尾的 |、欄位內換行、欄位數對不上時報錯。"""

from collections.abc import Callable

import pytest

from rules_lawyer.ingest.psv import CsvFormatError, parse_table


def test_basic_table(encode_psv: Callable[..., bytes]) -> None:
    data = encode_psv(["id", "name"], [["7", "Reed Wall"], ["8", ""]])
    table = parse_table(data, "Fake.csv")
    assert table.name == "Fake.csv"
    assert table.columns == ("id", "name")
    assert table.rows == ({"id": "7", "name": "Reed Wall"}, {"id": "8", "name": ""})


def test_bom_is_not_part_of_the_first_column(encode_psv: Callable[..., bytes]) -> None:
    data = encode_psv(["id", "name"], [["7", "x"]])
    assert data.startswith(b"\xef\xbb\xbf")
    assert parse_table(data, "Fake.csv").columns[0] == "id"
    # 沒有 BOM 的檔案也讀得進來，結果相同
    without_bom = encode_psv(["id", "name"], [["7", "x"]], bom=False)
    assert parse_table(without_bom, "Fake.csv") == parse_table(data, "Fake.csv")


def test_newline_inside_a_field_stays_in_the_field(
    encode_psv: Callable[..., bytes],
) -> None:
    # Wahapedia 的欄位內換行不加引號：一筆跨多個實體行
    data = encode_psv(
        ["id", "description", "note"],
        [["7", "line one\r\nline two\r\n\r\nline four", "a"], ["8", "plain", "b"]],
    )
    assert data.count(b"\r\n") == 6
    table = parse_table(data, "Fake.csv")
    assert len(table.rows) == 2
    assert table.rows[0] == {
        "id": "7",
        "description": "line one\r\nline two\r\n\r\nline four",
        "note": "a",
    }
    assert table.rows[1] == {"id": "8", "description": "plain", "note": "b"}


def test_quotes_are_literal(encode_psv: Callable[..., bytes]) -> None:
    # 沒有引號機制：開頭是引號的欄位、欄位中間的引號都是字面值
    data = encode_psv(
        ["id", "name"],
        [["7", '"Quoted" name'], ["8", '6" range, class="x"'], ["9", '"']],
    )
    names = [row["name"] for row in parse_table(data, "Fake.csv").rows]
    assert names == ['"Quoted" name', '6" range, class="x"', '"']


def test_escaped_delimiter_is_kept_for_the_renderer(
    encode_psv: Callable[..., bytes],
) -> None:
    # 欄位是 HTML，| 寫成字元參照就不會被當成分隔符；解碼是轉純文字時的事
    data = encode_psv(["id", "description"], [["7", "5+ &#124; 6+"]])
    assert parse_table(data, "Fake.csv").rows == (
        {"id": "7", "description": "5+ &#124; 6+"},
    )


def test_unescaped_delimiter_is_an_error(encode_psv: Callable[..., bytes]) -> None:
    # 第 2 筆的欄位裡有沒跳脫的 |，欄位數對不上：報錯並指出是哪一筆
    data = encode_psv(
        ["id", "description"], [["7", "fine"], ["8", "5+ | 6+"], ["9", "fine"]]
    )
    with pytest.raises(CsvFormatError, match=r"Fake\.csv：第 2 筆.*未跳脫"):
        parse_table(data, "Fake.csv")


def test_unescaped_delimiter_in_last_row_is_an_error(
    encode_psv: Callable[..., bytes],
) -> None:
    data = encode_psv(["id", "description"], [["7", "fine"], ["8", "5+ | 6+"]])
    with pytest.raises(CsvFormatError, match=r"第 2 筆"):
        parse_table(data, "Fake.csv")


def test_truncated_file_is_an_error(encode_psv: Callable[..., bytes]) -> None:
    data = encode_psv(["id", "name", "note"], [["7", "x", "y"], ["8", "x", "y"]])
    with pytest.raises(CsvFormatError, match="不完整"):
        parse_table(data[:-6], "Fake.csv")


def test_header_must_end_with_delimiter() -> None:
    with pytest.raises(CsvFormatError, match="標頭"):
        parse_table(b"id,name\r\n7,x\r\n", "Fake.csv")
    with pytest.raises(CsvFormatError, match="標頭"):
        parse_table(b"", "Fake.csv")


def test_header_names_must_be_unique_and_non_empty(
    encode_psv: Callable[..., bytes],
) -> None:
    with pytest.raises(CsvFormatError, match="重複"):
        parse_table(encode_psv(["id", "id"], []), "Fake.csv")
    with pytest.raises(CsvFormatError, match="空白"):
        parse_table(encode_psv(["id", ""], []), "Fake.csv")


def test_header_only_and_line_endings(encode_psv: Callable[..., bytes]) -> None:
    assert parse_table(encode_psv(["id", "name"], []), "Fake.csv").rows == ()
    # 只有 LF 的檔案、最後一列沒有換行的檔案也接受
    lf = encode_psv(["id", "name"], [["7", "x"], ["8", "y"]], line_end="\n")
    crlf = encode_psv(["id", "name"], [["7", "x"], ["8", "y"]])
    assert parse_table(lf, "Fake.csv") == parse_table(crlf, "Fake.csv")
    assert parse_table(crlf[:-2], "Fake.csv") == parse_table(crlf, "Fake.csv")


def test_single_column_table(encode_psv: Callable[..., bytes]) -> None:
    data = encode_psv(["last_update"], [["2026-01-02 03:04:05"]])
    assert parse_table(data, "Last_update.csv").rows == (
        {"last_update": "2026-01-02 03:04:05"},
    )


def test_invalid_utf8_is_an_error() -> None:
    with pytest.raises(CsvFormatError, match="UTF-8"):
        parse_table(b"id|\r\n\xff|\r\n", "Fake.csv")
