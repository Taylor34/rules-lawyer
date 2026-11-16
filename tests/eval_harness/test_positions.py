"""validator.py 的位置層：位置能不能在傳入的文字層上還原。

文字層一律用 fakes.py 的假資料，由測試傳給 validator。
"""

import dataclasses

import pytest

from eval.harness.textlayer import (
    PageSpan,
    TextLayer,
    is_blank,
    pages_problem,
    span_check,
    text_sha256,
)
from eval.harness.validator import validate_raw

from .fakes import DOC_1ST, DOC_2ND, DOC_CARD, LAYERS, find, make_layer, provider
from .support import codes, load_raw, make_question, question, wheres


def validate(raw, text_layers=provider):
    return validate_raw(raw, text_layers=text_layers)


def set_span(position: dict, doc: str, start: int, end: int) -> None:
    """把位置改成指定範圍，並填上正確的 check，讓測試只觸發想看的那條規則。"""
    position.update(
        doc=doc, start=start, end=end, check=span_check(LAYERS[doc].text, start, end)
    )


def only_issue(report):
    assert len(report.issues) == 1, [str(issue) for issue in report.issues]
    return report.issues[0]


# --- 文字層的工具 ---


def test_span_check_is_first_12_hex_of_sha256() -> None:
    # "abc" 的 sha256 開頭是 ba7816bf8f01cfea…
    assert span_check("xxabcxx", 2, 5) == "ba7816bf8f01"
    assert text_sha256("abc").startswith("ba7816bf8f01cfea")


def test_page_lookup() -> None:
    layer = LAYERS[DOC_2ND]
    assert [(span.start, span.end) for span in layer.pages] == [
        (0, 247),
        (247, 444),
        (444, 580),
    ]
    assert layer.page_at(0).page == 1
    assert layer.page_at(246).page == 1
    assert layer.page_at(247).page == 2
    assert layer.page_at(579).page == 3
    assert layer.page_at(580) is None
    assert layer.page_by_number(2) == PageSpan(page=2, start=247, end=444)
    assert layer.page_by_number(4) is None
    assert LAYERS[DOC_CARD].page_at(0) is None


def test_page_lookup_skips_empty_page() -> None:
    pages = (PageSpan(1, 0, 3), PageSpan(2, 3, 3), PageSpan(3, 3, 6))
    layer = TextLayer(doc="a:b:c@1", text="abcdef", pages=pages)
    assert pages_problem(layer) is None
    assert layer.page_at(3).page == 3


@pytest.mark.parametrize(
    "pages",
    [
        (),
        (PageSpan(1, 0, 3), PageSpan(2, 4, 6)),  # 中間有空隙
        (PageSpan(1, 0, 4), PageSpan(2, 3, 6)),  # 重疊
        (PageSpan(1, 1, 6),),  # 不是從 0 開始
        (PageSpan(1, 0, 5),),  # 沒有涵蓋到結尾
        (PageSpan(2, 0, 3), PageSpan(1, 3, 6)),  # 頁序沒有遞增
    ],
)
def test_pages_problem_detects_broken_page_table(pages) -> None:
    layer = TextLayer(doc="a:b:c@1", text="abcdef", pages=pages)
    assert pages_problem(layer) is not None


def test_blank_follows_str_isspace() -> None:
    assert all(is_blank(char) for char in " \t\n\r\x1e 　")
    assert not any(is_blank(char) for char in "a▪■\x07\x08")


# --- 正確的假評測集 ---


def test_example_passes_with_text_layers() -> None:
    report = validate(load_raw())
    assert report.issues == ()
    assert report.positions_checked is True


def test_offsets_are_code_points_not_bytes() -> None:
    layer = LAYERS[DOC_2ND]
    snippet = "Sprint: Speed + 3 inches — no roll."
    start, end = find(DOC_2ND, snippet)
    # example-001 的替代位置就是這一段；它前面有 UTF-8 佔 3 個位元組的 ▪
    assert (start, end) == (460, 495)
    assert layer.text.encode("utf-8").index(snippet.encode("utf-8")) == 462
    assert layer.text[start:end] == snippet
    assert span_check(layer.text, start, end) == "b815ba8c67c6"


def test_position_with_tab_inside_is_allowed() -> None:
    layer = LAYERS[DOC_CARD]
    start, end = find(DOC_CARD, "Speed 6\tArmour 3+\tWounds 4")
    position = question(load_raw(), "example-004")["evidence"][0]
    assert (position["start"], position["end"]) == (start, end)
    assert "\t" in layer.text[start:end]


# --- 文字層與 [[documents]] 不符 ---


def test_missing_text_layer_is_reported() -> None:
    def partial(doc_id: str) -> TextLayer | None:
        return None if doc_id == DOC_1ST else provider(doc_id)

    raw = load_raw()
    # 這份文件的位置檢查不到，所以錯的 check 不會被報出來
    question(raw, "example-001")["old"]["evidence"][0]["check"] = "0" * 12
    issue = only_issue(validate(raw, partial))
    assert (issue.code, issue.where) == ("text-layer-missing", f"documents[{DOC_1ST}]")


@pytest.mark.parametrize(("key", "value"), [("text_sha256", "0" * 64), ("chars", 581)])
def test_text_layer_differs_from_document_record(key: str, value: object) -> None:
    raw = load_raw()
    raw["documents"][0][key] = value
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == ("text-layer-mismatch", f"documents[{DOC_2ND}]")


def test_text_layer_with_wrong_document_id_is_reported() -> None:
    def wrong(doc_id: str) -> TextLayer | None:
        return LAYERS[DOC_CARD] if doc_id == DOC_2ND else provider(doc_id)

    issue = only_issue(validate(load_raw(), wrong))
    assert (issue.code, issue.where) == ("text-layer-mismatch", f"documents[{DOC_2ND}]")


def test_text_layer_with_broken_page_table_is_reported() -> None:
    def broken(doc_id: str) -> TextLayer | None:
        layer = provider(doc_id)
        if doc_id != DOC_2ND:
            return layer
        return dataclasses.replace(layer, pages=layer.pages[:2])

    issue = only_issue(validate(load_raw(), broken))
    assert (issue.code, issue.where) == ("text-layer-pages", f"documents[{DOC_2ND}]")


# --- check ---


def test_wrong_check_is_reported() -> None:
    raw = load_raw()
    question(raw, "example-003")["evidence"][0]["check"] = "0123456789ab"
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "check-mismatch",
        "questions[example-003].evidence[#1].check",
    )
    assert "767bfa2f56d2" in issue.message  # 訊息附上依文字層算出的值


def test_shifted_range_no_longer_matches_check() -> None:
    raw = load_raw()
    question(raw, "example-001")["evidence"][0]["end"] = 195  # 原本是 196
    assert codes(validate(raw)) == ["check-mismatch"]


@pytest.mark.parametrize(
    ("question_id", "path", "field"),
    [
        ("example-001", ("evidence", 0, "alt", 0), "evidence[#1].alt[#1]"),
        ("example-001", ("old", "evidence", 0), "old.evidence[#1]"),
        ("example-001", ("old", "evidence", 0, "alt", 0), "old.evidence[#1].alt[#1]"),
    ],
)
def test_every_kind_of_position_is_checked(
    question_id: str, path: tuple, field: str
) -> None:
    raw = load_raw()
    position = question(raw, question_id)
    for part in path:
        position = position[part]
    position["check"] = "0123456789ab"
    assert wheres(validate(raw), "check-mismatch") == [
        f"questions[{question_id}].{field}.check"
    ]


def test_near_miss_position_is_checked() -> None:
    raw = load_raw()
    start, end = find(DOC_2ND, "Ambuscade: a unit with this ability")
    near_miss = {"doc": DOC_2ND, "page": 3}
    set_span(near_miss, DOC_2ND, start, end)
    question(raw, "example-006")["near_miss"] = [near_miss]
    assert validate(raw).issues == ()
    near_miss["check"] = "0123456789ab"
    assert wheres(validate(raw), "check-mismatch") == [
        "questions[example-006].near_miss[#1].check"
    ]


def test_messages_do_not_contain_text_layer_content() -> None:
    raw = load_raw()
    question(raw, "example-001")["evidence"][0]["check"] = "0123456789ab"
    question(raw, "example-003")["evidence"][0]["start"] = 272
    report = validate(raw)
    assert not report.ok
    for issue in report.issues:
        assert "sprint" not in issue.message.lower()
        assert "strike" not in issue.message.lower()


# --- page ---


def test_page_must_match_start() -> None:
    raw = load_raw()
    question(raw, "example-001")["evidence"][0]["page"] = 2  # 實際在第 1 頁
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "page-mismatch",
        "questions[example-001].evidence[#1].page",
    )
    assert "第 1 頁" in issue.message


@pytest.mark.parametrize("question_id", ["example-001", "example-005"])
def test_page_must_exist_in_text_layer(question_id: str) -> None:
    raw = load_raw()
    question(raw, question_id)["evidence"][0]["page"] = 9  # 文件只有 3 頁
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "page-mismatch",
        f"questions[{question_id}].evidence[#1].page",
    )


@pytest.mark.parametrize("question_id", ["example-001", "example-005"])
def test_page_is_required_for_paged_document(question_id: str) -> None:
    raw = load_raw()
    del question(raw, question_id)["evidence"][0]["page"]
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "page-required",
        f"questions[{question_id}].evidence[#1].page",
    )
    # 沒有文字層時，無從得知文件有沒有分頁
    assert validate_raw(raw).issues == ()


def test_page_is_rejected_for_unpaged_document() -> None:
    raw = load_raw()
    question(raw, "example-004")["evidence"][0]["page"] = 1
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "page-unexpected",
        "questions[example-004].evidence[#1].page",
    )


# --- 不跨頁、頭尾不是空白 ---


def test_position_must_not_cross_page() -> None:
    raw = load_raw()
    # 第 1 頁到 247 為止；[240:248) 從第 1 頁的頁尾跨到第 2 頁的第一個字元
    set_span(question(raw, "example-006")["evidence"][0], DOC_2ND, 240, 248)
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "cross-page",
        "questions[example-006].evidence[#1]",
    )


def test_position_may_end_exactly_at_page_end() -> None:
    # 另外做一份兩頁的假文字層，頁尾不是空白：第 1 頁是 [0:10)
    layer = make_layer(DOC_2ND, ("first page", "second page"))
    position = {"doc": DOC_2ND, "page": 1, "label": "假位置"}
    raw = load_raw()
    raw["documents"] = [
        {
            "id": DOC_2ND,
            "text_sha256": text_sha256(layer.text),
            "chars": len(layer.text),
        }
    ]
    raw["questions"] = [make_question(1, "terminology", "dev", evidence=[position])]
    layers = {DOC_2ND: layer}

    position.update(start=0, end=10, check=span_check(layer.text, 0, 10))
    assert validate(raw, layers.get).issues == ()
    position.update(start=0, end=11, check=span_check(layer.text, 0, 11))
    assert codes(validate(raw, layers.get)) == ["cross-page"]


@pytest.mark.parametrize(
    ("start", "end", "edge"),
    [(106, 196, "start"), (107, 197, "end")],  # 正確的範圍是 [107:196)
)
def test_position_must_not_start_or_end_with_blank(
    start: int, end: int, edge: str
) -> None:
    raw = load_raw()
    set_span(question(raw, "example-001")["evidence"][0], DOC_2ND, start, end)
    issue = only_issue(validate(raw))
    assert (issue.code, issue.where) == (
        "blank-edge",
        f"questions[example-001].evidence[#1].{edge}",
    )


def test_position_must_not_start_with_record_separator() -> None:
    raw = load_raw()
    start, end = find(DOC_2ND, "\x1e Roll to wound\t5+")
    set_span(question(raw, "example-008")["evidence"][0], DOC_2ND, start, end)
    assert wheres(validate(raw), "blank-edge") == [
        "questions[example-008].evidence[#1].start"
    ]


def test_position_may_start_with_non_blank_control_character() -> None:
    raw = load_raw()
    start, end = find(DOC_2ND, "\x07Page 2")
    set_span(question(raw, "example-008")["evidence"][0], DOC_2ND, start, end)
    assert validate(raw).issues == ()


# --- 其他 ---


def test_out_of_range_position_is_reported_once() -> None:
    raw = load_raw()
    # 第 1 版的文件長 238 字元。超出範圍的位置不再對照文字層，所以不會另外報 check 不符
    question(raw, "example-003")["old"]["evidence"][0]["end"] = 300
    assert codes(validate(raw)) == ["out-of-range"]


def test_retired_question_positions_are_not_checked() -> None:
    raw = load_raw()
    question(raw, "example-007")["evidence"][0].update(
        page=99, start=0, end=5, check="0" * 12
    )
    assert validate(raw).issues == ()


def test_draft_position_with_range_is_checked() -> None:
    raw = load_raw()
    position = question(raw, "example-005")["evidence"][0]
    position.update(start=107, end=196, check="0123456789ab")
    assert wheres(validate(raw), "check-mismatch") == [
        "questions[example-005].evidence[#1].check"
    ]
