"""validator.py 的規則層：不需要文字層的檢查。

狀態與類型的必要條件、split 樣式、配額、text_gap 上限、位置的文件與範圍、
dev 與 test 的必要段落重疊。
"""

import pytest

from eval.harness.validator import count_by_type, validate_raw

from .fakes import DOC_1ST, DOC_2ND
from .support import (
    QUOTA_TOTALS,
    codes,
    dig,
    load_raw,
    make_question,
    make_questions,
    question,
    wheres,
)

UNKNOWN_DOC = "example:rulebook:3rd@2030-01-01"


def test_example_passes_without_text_layers() -> None:
    report = validate_raw(load_raw())
    assert report.issues == ()
    assert report.ok
    assert report.dataset is not None
    assert report.positions_checked is False


def test_structural_error_stops_later_checks() -> None:
    raw = load_raw()
    question(raw, "example-001")["bogus"] = 1
    question(raw, "example-008")["split"] = "dev"  # 規則層才會發現的錯誤
    report = validate_raw(raw)
    assert codes(report) == ["unknown-field"]
    assert report.dataset is None
    assert not report.ok


# --- 狀態的必要條件 ---


def test_question_id_must_start_with_dataset_name() -> None:
    raw = load_raw()
    question(raw, "example-004")["id"] = "sample-004"
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("bad-value", "questions[sample-004].id")
    ]


def test_retired_question_requires_reason() -> None:
    raw = load_raw()
    del question(raw, "example-007")["retired_reason"]
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("missing-field", "questions[example-007].retired_reason")
    ]


def test_ready_question_must_be_reviewed() -> None:
    raw = load_raw()
    question(raw, "example-001")["source"]["reviewed"] = False
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("not-reviewed", "questions[example-001].source.reviewed")
    ]


def test_draft_question_may_be_unreviewed() -> None:
    raw = load_raw()
    assert question(raw, "example-002")["source"]["reviewed"] is False
    assert validate_raw(raw).ok


POSITIONS_OF_READY_QUESTION = [
    ("evidence.0", "evidence[#1]"),
    ("evidence.0.alt.0", "evidence[#1].alt[#1]"),
    ("old.evidence.0", "old.evidence[#1]"),
    ("old.evidence.0.alt.0", "old.evidence[#1].alt[#1]"),
]


@pytest.mark.parametrize(("path", "field"), POSITIONS_OF_READY_QUESTION)
def test_ready_position_requires_range_and_check(path: str, field: str) -> None:
    raw = load_raw()
    position = dig(question(raw, "example-001"), path)
    for key in ("start", "end", "check"):
        del position[key]
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("missing-field", f"questions[example-001].{field}.{key}")
        for key in ("start", "end", "check")
    ]


def test_ready_position_requires_check_even_with_range() -> None:
    raw = load_raw()
    del question(raw, "example-006")["evidence"][0]["check"]
    report = validate_raw(raw)
    assert wheres(report, "missing-field") == [
        "questions[example-006].evidence[#1].check"
    ]


def test_ready_near_miss_also_requires_range() -> None:
    raw = load_raw()
    question(raw, "example-006")["near_miss"] = [
        {"doc": DOC_2ND, "page": 3, "label": "假的誤導位置"}
    ]
    report = validate_raw(raw)
    assert wheres(report, "missing-field") == [
        f"questions[example-006].near_miss[#1].{key}"
        for key in ("start", "end", "check")
    ]


@pytest.mark.parametrize(
    ("question_id", "path", "field"),
    [
        ("example-002", "near_miss.0", "near_miss[#1]"),
        ("example-005", "evidence.1", "evidence[#2]"),
    ],
)
def test_draft_position_requires_label(question_id: str, path: str, field: str) -> None:
    raw = load_raw()
    del dig(question(raw, question_id), path)["label"]
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("missing-field", f"questions[{question_id}].{field}.label")
    ]


def test_draft_position_may_already_have_range() -> None:
    raw = load_raw()
    question(raw, "example-005")["evidence"][0].update(
        start=107, end=196, check="dffde13248a3"
    )
    assert validate_raw(raw).ok


# --- 類型的必要條件 ---


def _two_positions() -> list[dict]:
    return [
        {"doc": DOC_2ND, "page": 1, "label": "假位置 A"},
        {"doc": DOC_2ND, "page": 2, "label": "假位置 B"},
    ]


TYPE_VIOLATIONS = [
    ("terminology", {"evidence": []}, "evidence"),
    ("table", {"evidence": []}, "evidence"),
    ("version", {"evidence": []}, "evidence"),
    ("interaction", {"evidence": _two_positions()[:1]}, "evidence"),
    ("multi_span", {"evidence": _two_positions()[:1]}, "evidence"),
    ("unanswerable", {"evidence": _two_positions()[:1]}, "evidence"),
    ("version", {"old": None}, "old"),
    ("version", {"old": {"answer": "假的舊版答案"}}, "old.evidence"),
]


@pytest.mark.parametrize(("question_type", "change", "field"), TYPE_VIOLATIONS)
def test_type_requirement_is_enforced(
    question_type: str, change: dict, field: str
) -> None:
    raw = load_raw()
    item = make_question(1, question_type, "dev")
    for key, value in change.items():
        if value is None:
            del item[key]
        else:
            item[key] = value
    raw["questions"] = [item]
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("type-requirement", f"questions[example-001].{field}")
    ]


@pytest.mark.parametrize("question_type", list(QUOTA_TOTALS))
def test_minimal_question_of_each_type_passes(question_type: str) -> None:
    raw = load_raw()
    raw["questions"] = [make_question(1, question_type, "dev")]
    assert validate_raw(raw).issues == ()


def test_more_evidence_than_minimum_is_allowed() -> None:
    raw = load_raw()
    raw["questions"] = [
        make_question(1, "terminology", "dev", evidence=_two_positions())
    ]
    assert validate_raw(raw).ok


def test_non_version_question_may_have_old_answer_without_evidence() -> None:
    raw = load_raw()
    raw["questions"] = [
        make_question(1, "unanswerable", "dev", old={"answer": "舊版有這條規則"})
    ]
    assert validate_raw(raw).ok


def test_retired_question_skips_rule_checks() -> None:
    raw = load_raw()
    retired = question(raw, "example-007")
    assert retired["type"] == "version" and "old" not in retired
    retired["evidence"] = [{"doc": UNKNOWN_DOC, "start": 0, "end": 99999}]
    retired["text_gap"] = True
    assert validate_raw(raw).issues == ()


# --- 位置：文件與範圍 ---


def test_position_document_must_be_listed() -> None:
    raw = load_raw()
    question(raw, "example-003")["evidence"][1]["doc"] = UNKNOWN_DOC
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("unknown-document", "questions[example-003].evidence[#2].doc")
    ]


def test_position_end_must_not_exceed_document_length() -> None:
    raw = load_raw()
    # 用舊版位置來測：它不參與 dev 與 test 的重疊檢查，不會多出警告
    position = question(raw, "example-003")["old"]["evidence"][0]
    position["end"] = 239  # 第 1 版的文件長 238 字元
    report = validate_raw(raw)
    assert [(issue.code, issue.where) for issue in report.issues] == [
        ("out-of-range", "questions[example-003].old.evidence[#1].end")
    ]
    position["end"] = 238
    assert validate_raw(raw).issues == ()


@pytest.mark.parametrize(("length", "warned"), [(1000, False), (1001, True)])
def test_long_position_gets_warning(length: int, warned: bool) -> None:
    raw = load_raw()
    raw["documents"][0]["chars"] = 5000
    position = question(raw, "example-006")["evidence"][0]
    position.update(start=2000, end=2000 + length)
    report = validate_raw(raw)
    assert report.ok
    assert codes(report, "warning") == (["long-position"] if warned else [])
    assert codes(report, "error") == []


# --- split 樣式 ---


def test_split_follows_dev_dev_test_within_each_type() -> None:
    raw = load_raw()
    raw["questions"] = make_questions({"version": 7, "table": 4})
    report = validate_raw(raw)
    assert report.ok
    splits = [(item.type, item.split) for item in report.dataset.all_questions]
    assert splits == [
        ("version", "dev"),
        ("version", "dev"),
        ("version", "test"),
        ("version", "dev"),
        ("version", "dev"),
        ("version", "test"),
        ("version", "dev"),
        ("table", "dev"),
        ("table", "dev"),
        ("table", "test"),
        ("table", "dev"),
    ]


@pytest.mark.parametrize(
    ("question_id", "written", "expected"),
    [("example-008", "dev", "test"), ("example-001", "test", "dev")],
)
def test_split_mismatch_is_reported(
    question_id: str, written: str, expected: str
) -> None:
    raw = load_raw()
    question(raw, question_id)["split"] = written
    report = validate_raw(raw)
    (issue,) = report.errors
    assert (issue.code, issue.where) == (
        "split-mismatch",
        f"questions[{question_id}].split",
    )
    assert f"應為 {expected}" in issue.message


def test_retired_question_counts_in_split_pattern() -> None:
    raw = load_raw()
    # example-007 是退役的 version 題。拿掉它，example-008 就變成 version 類的第 2 題
    raw["questions"] = [
        item for item in raw["questions"] if item["id"] != "example-007"
    ]
    report = validate_raw(raw)
    assert wheres(report, "split-mismatch") == ["questions[example-008].split"]


def test_split_uses_id_order_not_file_order() -> None:
    raw = load_raw()
    raw["questions"].reverse()
    assert validate_raw(raw).issues == ()


# --- 配額 ---


def test_full_dataset_matches_quota() -> None:
    raw = load_raw()
    raw["questions"] = make_questions(QUOTA_TOTALS)
    for require_full_quota in (False, True):
        report = validate_raw(raw, require_full_quota=require_full_quota)
        assert report.issues == ()
    counts = count_by_type(report.dataset)
    assert sum(count.total for count in counts) == 60
    assert sum(count.dev for count in counts) == 40
    assert sum(count.test for count in counts) == 20


def test_partial_dataset_passes_unless_full_quota_is_required() -> None:
    raw = load_raw()
    assert validate_raw(raw).ok
    report = validate_raw(raw, require_full_quota=True)
    assert not report.ok
    assert set(codes(report)) == {"quota-incomplete"}
    assert set(wheres(report, "quota-incomplete")) == {
        f"questions（{name} 類）" for name in QUOTA_TOTALS
    }


def test_exceeding_quota_is_reported() -> None:
    raw = load_raw()
    raw["questions"] = make_questions({"terminology": 10})  # 配額 9（dev 6、test 3）
    report = validate_raw(raw)
    assert codes(report) == ["quota-exceeded", "quota-exceeded"]
    messages = [issue.message for issue in report.issues]
    assert "總數 10 題，超過配額 9 題" in messages[0]
    assert "dev 7 題，超過配額 6 題" in messages[1]


def test_retired_question_does_not_count_toward_quota() -> None:
    raw = load_raw()
    raw["questions"] = make_questions({"terminology": 10})
    raw["questions"][9].update(status="retired", retired_reason="假的退役原因")
    report = validate_raw(raw)
    assert report.issues == ()
    (terminology,) = [
        c for c in count_by_type(report.dataset) if c.type == "terminology"
    ]
    assert (terminology.total, terminology.dev, terminology.test) == (9, 6, 3)


def test_count_by_type_of_example() -> None:
    report = validate_raw(load_raw())
    counts = {
        count.type: (count.total, count.dev, count.test)
        for count in count_by_type(report.dataset)
    }
    assert counts == {
        "terminology": (1, 1, 0),
        "version": (2, 1, 1),  # 退役的 example-007 不計
        "interaction": (1, 1, 0),
        "table": (1, 1, 0),
        "multi_span": (1, 1, 0),
        "unanswerable": (1, 1, 0),
    }


# --- text_gap 上限 ---


@pytest.mark.parametrize(("count", "ok"), [(2, True), (3, False)])
def test_text_gap_is_limited_to_two_questions(count: int, ok: bool) -> None:
    raw = load_raw()
    for item in raw["questions"][:count]:
        item["text_gap"] = True
    report = validate_raw(raw)
    assert report.ok is ok
    assert codes(report) == ([] if ok else ["text-gap-limit"])


# --- dev 與 test 的必要段落重疊 ---


def _set_range(position: dict, start: int, end: int) -> None:
    position.update(start=start, end=end)


def test_overlap_between_dev_and_test_evidence_gets_warning() -> None:
    raw = load_raw()
    # example-003（dev）的必要段落是 [273:315) 與 [325:399)
    _set_range(question(raw, "example-008")["evidence"][0], 300, 330)
    report = validate_raw(raw)
    assert report.ok
    assert codes(report) == ["overlap-dev-test", "overlap-dev-test"]
    assert set(wheres(report, "overlap-dev-test")) == {
        "questions[example-008].evidence[#1]"
    }
    assert "questions[example-003].evidence[#1]" in report.issues[0].message
    assert "questions[example-003].evidence[#2]" in report.issues[1].message


def test_adjacent_ranges_do_not_overlap() -> None:
    raw = load_raw()
    _set_range(question(raw, "example-008")["evidence"][0], 315, 325)
    assert validate_raw(raw).issues == ()


def test_overlap_with_alt_position_gets_warning() -> None:
    raw = load_raw()
    # example-001（dev）的替代位置是 [460:495)
    _set_range(question(raw, "example-008")["evidence"][0], 490, 500)
    report = validate_raw(raw)
    assert codes(report) == ["overlap-dev-test"]
    assert "questions[example-001].evidence[#1].alt[#1]" in report.issues[0].message


def test_same_range_in_another_document_is_not_overlap() -> None:
    raw = load_raw()
    position = question(raw, "example-008")["evidence"][0]
    position["doc"] = DOC_1ST
    _set_range(position, 110, 120)  # 與 example-001 在第 2 版的 [107:196) 數字重疊
    assert validate_raw(raw).issues == ()


def test_overlap_between_two_dev_questions_is_not_reported() -> None:
    raw = load_raw()
    _set_range(question(raw, "example-006")["evidence"][0], 150, 239)
    assert validate_raw(raw).issues == ()


def test_overlap_of_old_evidence_is_not_reported() -> None:
    raw = load_raw()
    # example-003（dev）的舊版位置是 [161:211)
    _set_range(question(raw, "example-008")["old"]["evidence"][0], 200, 230)
    assert validate_raw(raw).issues == ()
