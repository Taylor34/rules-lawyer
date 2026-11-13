"""schema.py：結構檢查（必填欄位、未知欄位、型別、列舉值、格式）與物件轉換。"""

import datetime as dt

import pytest

from eval.harness.schema import QUOTAS, parse_dataset
from eval.harness.validator import validate_file

from .fakes import DOC_1ST, DOC_2ND
from .support import QUOTA_TOTALS, dig, load_raw


def parse_one_issue(raw):
    """解析後應該剛好有一筆問題，而且不回傳 Dataset。"""
    dataset, issues = parse_dataset(raw)
    assert dataset is None
    assert len(issues) == 1, [str(issue) for issue in issues]
    return issues[0]


# --- 正確的假評測集 ---


def test_example_parses_without_issue() -> None:
    dataset, issues = parse_dataset(load_raw())
    assert issues == []
    assert dataset is not None
    assert [document.id for document in dataset.documents][:2] == [DOC_2ND, DOC_1ST]
    assert [item.id for item in dataset.all_questions] == [
        f"example-00{n}" for n in range(1, 9)
    ]


def test_fields_are_converted_to_objects() -> None:
    dataset, _ = parse_dataset(load_raw(), file_sha256="abc")
    assert dataset.file_sha256 == "abc"
    assert dataset.meta.name == "example"
    assert dataset.meta.schema == 1
    assert dataset.meta.as_of == dt.date(2026, 11, 12)

    first = dataset.all_questions[0]
    assert first.created == dt.date(2026, 11, 12)
    assert first.seq == 1
    assert first.key_points == ("距離是 Speed 加 3 吋", "不需要擲骰")
    assert first.must_not == ("Speed 加一顆 D6",)
    assert first.annotation_minutes == 12
    assert first.source.drafted_by == "human"
    assert first.source.model is None

    passage = first.evidence[0]
    assert (passage.primary.start, passage.primary.end) == (107, 196)
    assert passage.primary.page == 1
    assert passage.primary.check == "dffde13248a3"
    assert [alt.label for alt in passage.alts] == ["速查表"]
    assert len(passage.positions) == 2
    assert first.old.answer == "Speed 加一顆 D6 的結果。"
    assert first.old.evidence[0].alts[0].start == 103


def test_optional_fields_have_defaults() -> None:
    dataset, _ = parse_dataset(load_raw())
    draft = dataset.all_questions[1]
    assert draft.question_en is None
    assert draft.must_not == ()
    assert draft.text_gap is False
    assert draft.annotation_minutes is None
    assert draft.evidence == ()
    assert draft.old is None
    near_miss = draft.near_miss[0]
    assert (near_miss.page, near_miss.start, near_miss.has_range) == (3, None, False)


def test_iter_positions_covers_every_kind_of_position() -> None:
    dataset, _ = parse_dataset(load_raw())
    first, draft = dataset.all_questions[:2]
    assert [field for field, _ in first.iter_positions()] == [
        "evidence[#1]",
        "evidence[#1].alt[#1]",
        "old.evidence[#1]",
        "old.evidence[#1].alt[#1]",
    ]
    assert [field for field, _ in draft.iter_positions()] == ["near_miss[#1]"]


def test_quota_table_matches_adr() -> None:
    assert {name: quota.total for name, quota in QUOTAS.items()} == QUOTA_TOTALS
    assert sum(quota.total for quota in QUOTAS.values()) == 60
    assert sum(quota.dev for quota in QUOTAS.values()) == 40
    assert sum(quota.test for quota in QUOTAS.values()) == 20
    assert all(quota.dev == 2 * quota.test for quota in QUOTAS.values())


# --- 必填欄位 ---

_QUESTION_REQUIRED = [
    "id",
    "created",
    "status",
    "type",
    "split",
    "lang",
    "question_clear",
    "question_vague",
    "answer",
    "key_points",
    "source",
]
REQUIRED_FIELDS = [
    ("", "dataset"),
    *[
        ("dataset", key)
        for key in ("name", "version", "schema", "current_edition", "as_of")
    ],
    *[("documents.0", key) for key in ("id", "text_sha256", "chars")],
    *[("questions.0", key) for key in _QUESTION_REQUIRED],
    *[("questions.0.source", key) for key in ("origin", "drafted_by", "reviewed")],
    ("questions.0.old", "answer"),
    ("questions.0.evidence.0", "doc"),
    ("questions.0.evidence.0.alt.0", "doc"),
    ("questions.0.old.evidence.0", "doc"),
    ("questions.0.old.evidence.0.alt.0", "doc"),
    ("questions.1.near_miss.0", "doc"),
]


@pytest.mark.parametrize(("table", "key"), REQUIRED_FIELDS)
def test_missing_required_field_is_reported(table: str, key: str) -> None:
    raw = load_raw()
    del dig(raw, table)[key]
    issue = parse_one_issue(raw)
    assert issue.code == "missing-field"
    assert issue.severity == "error"
    assert issue.where.split(".")[-1] == key


def test_llm_drafted_question_requires_model() -> None:
    raw = load_raw()
    del dig(raw, "questions.1.source")["model"]
    issue = parse_one_issue(raw)
    assert (issue.code, issue.where) == (
        "missing-field",
        "questions[example-002].source.model",
    )


@pytest.mark.parametrize(("present", "missing"), [("start", "end"), ("end", "start")])
def test_start_and_end_must_come_together(present: str, missing: str) -> None:
    raw = load_raw()
    del dig(raw, "questions.0.evidence.0")[missing]
    dataset, issues = parse_dataset(raw)
    assert dataset is None
    assert ("missing-field", f"questions[example-001].evidence[#1].{missing}") in [
        (issue.code, issue.where) for issue in issues
    ]


def test_check_without_range_is_rejected() -> None:
    raw = load_raw()
    dig(raw, "questions.1.near_miss.0")["check"] = "0123456789ab"
    issue = parse_one_issue(raw)
    assert (issue.code, issue.where) == (
        "bad-value",
        "questions[example-002].near_miss[#1].check",
    )


# --- 未知欄位 ---

TABLES = [
    "",
    "dataset",
    "documents.0",
    "questions.0",
    "questions.0.source",
    "questions.0.old",
    "questions.0.evidence.0",
    "questions.0.evidence.0.alt.0",
    "questions.0.old.evidence.0",
    "questions.0.old.evidence.0.alt.0",
    "questions.1.near_miss.0",
]


@pytest.mark.parametrize("table", TABLES)
def test_unknown_field_is_reported(table: str) -> None:
    raw = load_raw()
    dig(raw, table)["bogus"] = 1
    issue = parse_one_issue(raw)
    assert issue.code == "unknown-field"
    assert issue.where.split(".")[-1] == "bogus"


@pytest.mark.parametrize(
    "table", ["questions.0.evidence.0.alt.0", "questions.1.near_miss.0"]
)
def test_alt_is_only_allowed_directly_under_evidence(table: str) -> None:
    raw = load_raw()
    dig(raw, table)["alt"] = [{"doc": DOC_2ND, "page": 1, "label": "假位置"}]
    issue = parse_one_issue(raw)
    assert issue.code == "unknown-field"
    assert issue.where.endswith(".alt")


SCALAR_AFTER_SUBTABLE = """
[dataset]
name = "example"
version = "0.1.0"
schema = 1
current_edition = "2nd"
as_of = 2026-11-12

[[questions]]
id = "example-001"
created = 2026-11-12
status = "draft"
type = "unanswerable"
split = "dev"
lang = "zh-TW"
question_clear = "清楚版的假題目"
question_vague = "模糊版的假題目"
answer = "假的參考答案"
key_points = ["假的判定要點"]

[questions.source]
origin = "play"
drafted_by = "human"
reviewed = false
notes = "這一行寫在子表之後，TOML 會把它當成 source 的欄位"
"""


def test_scalar_written_after_subtable_is_caught(tmp_path) -> None:
    path = tmp_path / "example.toml"
    path.write_text(SCALAR_AFTER_SUBTABLE, encoding="utf-8")
    report = validate_file(path)
    assert not report.ok
    assert report.dataset is None
    (issue,) = report.issues
    assert (issue.code, issue.where) == (
        "unknown-field",
        "questions[example-001].source.notes",
    )
    assert "子表" in issue.message


# --- 型別 ---

WRONG_TYPES = [
    ("dataset", "name", 3),
    ("dataset", "schema", "1"),
    ("dataset", "schema", True),
    ("dataset", "as_of", "2026-11-12"),
    ("dataset", "as_of", dt.datetime(2026, 11, 12, 0, 0)),
    ("", "dataset", []),
    ("", "documents", {}),
    ("", "questions", "x"),
    ("documents.0", "chars", 580.0),
    ("documents.0", "chars", True),
    ("questions.0", "created", "2026-11-12"),
    ("questions.0", "key_points", "要點"),
    ("questions.0", "key_points", [1, 2]),
    ("questions.0", "must_not", "說法"),
    ("questions.0", "text_gap", "true"),
    ("questions.0", "text_gap", 1),
    ("questions.0", "annotation_minutes", "12"),
    ("questions.0", "annotation_minutes", True),
    ("questions.0", "notes", 5),
    ("questions.0", "source", "human"),
    ("questions.0", "evidence", "p1"),
    ("questions.0", "evidence", ["p1"]),
    ("questions.0", "old", []),
    ("questions.0.source", "reviewed", "true"),
    ("questions.0.evidence.0", "start", 107.0),
    ("questions.0.evidence.0", "start", True),
    ("questions.0.evidence.0", "page", "1"),
    ("questions.0.evidence.0", "check", 123456789012),
    ("questions.0.evidence.0", "alt", {}),
]


@pytest.mark.parametrize(("table", "key", "value"), WRONG_TYPES)
def test_wrong_type_is_reported(table: str, key: str, value: object) -> None:
    raw = load_raw()
    dig(raw, table)[key] = value
    dataset, issues = parse_dataset(raw)
    assert dataset is None
    assert "wrong-type" in [issue.code for issue in issues]
    assert all(issue.code in {"wrong-type", "missing-field"} for issue in issues)


# --- 列舉值與格式 ---

BAD_VALUES = [
    ("dataset", "version", "1.0"),
    ("dataset", "version", "v1.0.0"),
    ("dataset", "current_edition", ""),
    ("documents.0", "id", "example:rulebook@2026-01-01"),
    ("documents.0", "id", "example:rulebook:2nd"),
    ("documents.0", "id", "example:rulebook:2nd@2026/01/01"),
    ("documents.0", "id", "a:b:c:d:e@1"),
    ("documents.0", "id", "example:rule book:2nd@1"),
    ("documents.0", "text_sha256", "ABCDEF" + "0" * 58),
    ("documents.0", "text_sha256", "0" * 63),
    ("documents.0", "chars", 0),
    ("questions.0", "id", "example-1"),
    ("questions.0", "id", "example001"),
    ("questions.0", "status", "done"),
    ("questions.0", "type", "multi-span"),
    ("questions.0", "split", "train"),
    ("questions.0", "lang", "en"),
    ("questions.0", "question_clear", ""),
    ("questions.0", "question_vague", "   "),
    ("questions.0", "answer", ""),
    ("questions.0", "key_points", []),
    ("questions.0", "key_points", ["1", "2", "3", "4", "5", "6"]),
    ("questions.0", "key_points", ["要點", ""]),
    ("questions.0", "annotation_minutes", -1),
    ("questions.0", "annotation_minutes", float("inf")),
    ("questions.0.source", "origin", "forum"),
    ("questions.0.source", "drafted_by", "bot"),
    ("questions.0.evidence.0", "doc", "rulebook"),
    ("questions.0.evidence.0", "start", -1),
    ("questions.0.evidence.0", "start", 196),
    ("questions.0.evidence.0", "start", 200),
    ("questions.0.evidence.0", "page", 0),
    ("questions.0.evidence.0", "check", "DFFDE13248A3"),
    ("questions.0.evidence.0", "check", "dffde1"),
    ("questions.0.evidence.0", "label", ""),
]


@pytest.mark.parametrize(("table", "key", "value"), BAD_VALUES)
def test_bad_value_is_reported(table: str, key: str, value: object) -> None:
    raw = load_raw()
    dig(raw, table)[key] = value
    dataset, issues = parse_dataset(raw)
    assert dataset is None
    assert "bad-value" in [issue.code for issue in issues]


@pytest.mark.parametrize("count", [1, 5])
def test_key_points_accepts_one_to_five_items(count: int) -> None:
    raw = load_raw()
    dig(raw, "questions.0")["key_points"] = [f"要點 {n}" for n in range(count)]
    dataset, issues = parse_dataset(raw)
    assert issues == []
    assert len(dataset.all_questions[0].key_points) == count


def test_unsupported_schema_is_reported() -> None:
    raw = load_raw()
    raw["dataset"]["schema"] = 2
    issue = parse_one_issue(raw)
    assert (issue.code, issue.where) == ("unsupported-schema", "dataset.schema")


@pytest.mark.parametrize("key", ["documents", "questions"])
def test_duplicate_id_is_reported(key: str) -> None:
    raw = load_raw()
    raw[key][1]["id"] = raw[key][0]["id"]
    dataset, issues = parse_dataset(raw)
    assert dataset is None
    assert "duplicate-id" in [issue.code for issue in issues]


# --- 欄位路徑 ---


def test_issue_path_uses_id_and_one_based_index() -> None:
    raw = load_raw()
    dig(raw, "questions.0.evidence.0.alt.0")["page"] = 0
    assert parse_one_issue(raw).where == (
        "questions[example-001].evidence[#1].alt[#1].page"
    )

    raw = load_raw()
    dig(raw, "documents.0")["chars"] = "580"
    assert parse_one_issue(raw).where == f"documents[{DOC_2ND}].chars"


def test_issue_path_falls_back_to_order_without_id() -> None:
    raw = load_raw()
    del dig(raw, "questions.2")["id"]
    assert parse_one_issue(raw).where == "questions[#3].id"


def test_every_structural_problem_is_reported_at_once() -> None:
    raw = load_raw()
    del raw["dataset"]["name"]
    dig(raw, "questions.0")["status"] = "done"
    dig(raw, "questions.3.source")["bogus"] = 1
    dataset, issues = parse_dataset(raw)
    assert dataset is None
    assert sorted(issue.code for issue in issues) == [
        "bad-value",
        "missing-field",
        "unknown-field",
    ]
