"""eval.harness 測試共用的工具。評測集一律用假資料，不讀 eval/dataset/。"""

import copy
import datetime as dt
import tomllib
from pathlib import Path
from typing import Any

from eval.harness.validator import Report

from . import retrievers
from .fakes import DOC_1ST, DOC_2ND

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = Path(__file__).resolve().parent / "fixtures" / "example.toml"

# ADR-0001 第 5 節的配額，測試自己寫一份，不從受測程式取值
QUOTA_TOTALS = {
    "terminology": 6,
    "version": 9,
    "interaction": 9,
    "table": 9,
    "multi_span": 9,
    "unanswerable": 6,
}
_EVIDENCE_COUNT = {
    "terminology": 1,
    "version": 1,
    "interaction": 2,
    "table": 1,
    "multi_span": 2,
    "unanswerable": 0,
}


def example_text() -> str:
    return EXAMPLE.read_text(encoding="utf-8")


def load_raw() -> dict[str, Any]:
    """假評測集解析後的內容；每次回傳新的一份，可以直接修改。"""
    return tomllib.loads(example_text())


def dig(raw: dict[str, Any], path: str) -> Any:
    """依路徑取出巢狀的表，例如 `questions.0.evidence.0.alt.0`；空字串代表最上層。"""
    node: Any = raw
    for part in filter(None, path.split(".")):
        node = node[int(part)] if part.isdigit() else node[part]
    return node


def question(raw: dict[str, Any], question_id: str) -> dict[str, Any]:
    return next(item for item in raw["questions"] if item["id"] == question_id)


def codes(report: Report, severity: str | None = None) -> list[str]:
    return [
        issue.code
        for issue in report.issues
        if severity is None or issue.severity == severity
    ]


def wheres(report: Report, code: str) -> list[str]:
    return [issue.where for issue in report.issues if issue.code == code]


def make_question(
    seq: int, question_type: str, split: str, **overrides: Any
) -> dict[str, Any]:
    """產生一題結構正確的 draft 假題目。"""
    position = {"doc": DOC_2ND, "page": 1, "label": "假位置"}
    item: dict[str, Any] = {
        "id": f"example-{seq:03d}",
        "created": dt.date(2026, 11, 12),
        "status": "draft",
        "type": question_type,
        "split": split,
        "lang": "zh-TW",
        "question_clear": "清楚版的假題目",
        "question_vague": "模糊版的假題目",
        "answer": "假的參考答案",
        "key_points": ["假的判定要點"],
        "source": {"origin": "play", "drafted_by": "human", "reviewed": False},
    }
    evidence = [copy.deepcopy(position) for _ in range(_EVIDENCE_COUNT[question_type])]
    if evidence:
        item["evidence"] = evidence
    if question_type == "version":
        item["old"] = {
            "answer": "假的舊版答案",
            "evidence": [{"doc": DOC_1ST, "page": 1, "label": "假位置"}],
        }
    item.update(overrides)
    return item


def make_questions(counts: dict[str, int]) -> list[dict[str, Any]]:
    """依各類型的題數產生假題目，split 依樣式 dev、dev、test 指定。"""
    items = []
    for question_type, count in counts.items():
        for index in range(count):
            split = ("dev", "dev", "test")[index % 3]
            items.append(make_question(len(items) + 1, question_type, split))
    return items


class Flaky:
    """第 `bad_call` 次呼叫回傳格式不對的結果，其餘照 `lexical`（T46：作答途中中止）。"""

    def __init__(self, bad_call: int = 2) -> None:
        self.bad_call = bad_call
        self.calls = 0

    def __call__(self, query: str) -> list[dict[str, Any]]:
        self.calls += 1
        if self.calls == self.bad_call:
            return [{"bad": 1}]
        return retrievers.lexical(query)


# 給指令列測試用（--retriever tests.eval_harness.support:FLAKY）；用前要把 calls 歸零
FLAKY = Flaky()
FLAKY_SPEC = "tests.eval_harness.support:FLAKY"
