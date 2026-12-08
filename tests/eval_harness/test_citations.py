"""citations.py、e2e.py 與 `python -m eval.harness e2e`、`cite`（T41）。

引用計分依原文位置：回答引用的段落（`citations` 對到 `contexts` 的 `marker`）的範圍聯集，
要覆蓋該題全部的必要段落才算正確（ADR-0001 第 11 節的覆蓋率）。

作答輸出用手寫的假資料（只有計分會讀的欄位），評測集用 fixtures 的假資料；
端到端的部分用假 adapter、假檢索器與假文字層，不需要 GPU、推論服務，也不讀 eval/dataset/。
"""

import json
from typing import Any

import pytest

from eval.harness import AnswerConfig, Dataset, load_dataset, run_answers
from eval.harness.citations import (
    CITATION_FORMAT,
    CORRECT,
    ERROR,
    NONE,
    WRONG,
    CitationError,
    score_citations,
)
from eval.harness.cli import main
from eval.harness.e2e import E2E_FORMAT, e2e_summary
from eval.harness.evaluate import dataset_info
from eval.harness.summary import summarize_run
from rules_lawyer.generation import FakeGenerator

from . import fakes
from .support import EXAMPLE, example_text

V2 = "example:rulebook:2nd@2026-01-01"
V1 = "example:rulebook:1st@2024-03-01"
CARDS = "example:cards:2nd:0001@20260101T000000"
RETRIEVER = "tests.eval_harness.retrievers:lexical"
TEXT_LAYERS = "tests.eval_harness.fakes:provider"

# 假評測集的必要段落（見 fixtures/example.toml）：
# example-001：V2 [107, 196)，替代位置 V2 [460, 495)；舊版 V1 [21, 102)，替代 V1 [103, 133)
# example-003：V2 [273, 315) 與 V2 [325, 399) 兩段；舊版 V1 [161, 211)
# example-004：CARDS [12, 38)
# example-006：V2 [197, 239)


@pytest.fixture
def dataset() -> Dataset:
    return load_dataset(EXAMPLE)


def ctx(marker: int, doc: str, *spans: tuple[int, int]) -> dict[str, Any]:
    return {
        "marker": marker,
        "doc": doc,
        "spans": [list(span) for span in spans],
        "rank": marker,
        "tokens": 10,
        "evidence": None,
    }


def result(
    qid: str,
    contexts: list[dict[str, Any]],
    citations: list[int],
    *,
    variant: str = "clear",
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "id": qid,
        "variant": variant,
        "contexts": contexts,
        "citations": citations,
        "error": error,
    }


def report(
    dataset: Dataset, results: list[dict[str, Any]], **extra: Any
) -> dict[str, Any]:
    return {
        "format": "rules-lawyer/answer-run@1",
        "system": "top-k",
        "model": "fake",
        "config_hash": "0" * 64,
        "dataset": dataset_info(dataset, "dev"),
        "config": {"statuses": extra.pop("statuses", ["ready"])},
        "summary": {"excluded": extra.pop("excluded", [])},
        "results": results,
        **extra,
    }


def score_one(dataset: Dataset, item: dict[str, Any]) -> dict[str, Any]:
    return score_citations(dataset, report(dataset, [item]))["results"][0]


# --- 三種主要情況：引用正確、引用到錯的段落、沒有引用 ---


def test_citation_covering_the_passage_is_correct(dataset: Dataset) -> None:
    scored = score_one(dataset, result("example-001", [ctx(1, V2, (100, 200))], [1]))
    assert scored["outcome"] == CORRECT
    assert scored["hit"] == {"1.0": True, "0.5": True}
    assert scored["precision"] == 1.0
    assert scored["cited"] == [{"doc": V2, "spans": [[100, 200]]}]


def test_citing_the_wrong_passage_is_wrong(dataset: Dataset) -> None:
    """引用了舊版的段落：有引用，但沒有覆蓋必要段落。"""
    scored = score_one(
        dataset,
        result("example-001", [ctx(1, V2, (100, 200)), ctx(2, V1, (0, 110))], [2]),
    )
    assert scored["outcome"] == WRONG
    assert scored["hit"] == {"1.0": False, "0.5": False}
    assert scored["precision"] == 0.0
    assert scored["cited_old"] is True


def test_no_citation_is_none_even_if_the_right_passage_was_given(
    dataset: Dataset,
) -> None:
    """正確段落有放進 prompt，但回答沒有引用：不算對。"""
    scored = score_one(dataset, result("example-001", [ctx(1, V2, (100, 200))], []))
    assert scored["outcome"] == NONE
    assert scored["hit"]["1.0"] is False
    assert scored["precision"] is None
    assert scored["cited"] == []


def test_closed_book_has_no_citation(dataset: Dataset) -> None:
    scored = score_one(dataset, result("example-004", [], []))
    assert scored["outcome"] == NONE


# --- 覆蓋率的細節（與檢索計分相同的語意） ---


def test_same_range_on_another_document_does_not_count(dataset: Dataset) -> None:
    scored = score_one(dataset, result("example-001", [ctx(1, V1, (100, 200))], [1]))
    assert scored["outcome"] == WRONG


def test_alternative_position_counts(dataset: Dataset) -> None:
    scored = score_one(dataset, result("example-001", [ctx(1, V2, (455, 500))], [1]))
    assert scored["outcome"] == CORRECT
    assert scored["passages"][0]["coverage"] == {"primary": 0.0, "alt": [1.0]}


def test_union_of_cited_passages_covers(dataset: Dataset) -> None:
    """必要段落被切成兩塊，兩塊都引用才完整覆蓋。"""
    contexts = [ctx(1, V2, (100, 150)), ctx(2, V2, (150, 200))]
    assert score_one(dataset, result("example-001", contexts, [1, 2]))["outcome"] == (
        CORRECT
    )
    half = score_one(dataset, result("example-001", contexts, [1]))
    # [107, 150) 是 43／89，不到一半
    assert half["outcome"] == WRONG
    assert half["hit"] == {"1.0": False, "0.5": False}
    more = score_one(dataset, result("example-001", contexts, [2]))
    # [150, 196) 是 46／89，超過一半：部分覆蓋的門檻算找到，主要指標不算
    assert more["outcome"] == WRONG
    assert more["hit"] == {"1.0": False, "0.5": True}


def test_every_required_passage_must_be_covered(dataset: Dataset) -> None:
    contexts = [ctx(1, V2, (270, 320)), ctx(2, V2, (320, 400))]
    both = score_one(dataset, result("example-003", contexts, [2, 1]))
    assert both["outcome"] == CORRECT
    one = score_one(dataset, result("example-003", contexts, [1]))
    assert one["outcome"] == WRONG
    assert one["found_ratio"] == {"1.0": 0.5, "0.5": 0.5}


def test_extra_irrelevant_citation_keeps_correct_but_lowers_precision(
    dataset: Dataset,
) -> None:
    contexts = [ctx(1, V2, (100, 200)), ctx(2, CARDS, (0, 50))]
    scored = score_one(dataset, result("example-001", contexts, [1, 2]))
    assert scored["outcome"] == CORRECT
    assert scored["precision"] == 0.5


def test_marker_without_context_is_invalid(dataset: Dataset) -> None:
    scored = score_one(dataset, result("example-004", [ctx(1, CARDS, (0, 50))], [3]))
    assert scored["outcome"] == NONE
    assert scored["invalid_markers"] == [3]
    assert scored["cited_markers"] == []


def test_generation_error_is_scored_as_error(dataset: Dataset) -> None:
    scored = score_one(dataset, result("example-004", [], [], error="boom"))
    assert scored["outcome"] == ERROR
    assert scored["hit"]["1.0"] is False


# --- 彙總 ---


def test_summary_counts_and_accuracy(dataset: Dataset) -> None:
    results = [
        result("example-001", [ctx(1, V2, (100, 200))], [1]),
        result("example-003", [ctx(1, V1, (150, 220))], [1]),
        result("example-004", [ctx(1, CARDS, (0, 50))], []),
        result("example-006", [], [], error="boom"),
    ]
    out = score_citations(dataset, report(dataset, results))
    assert out["format"] == CITATION_FORMAT
    clear = out["summary"]["variants"]["clear"]
    assert clear["n"] == 4
    assert clear["outcomes"] == {"correct": 1, "wrong": 1, "none": 1, "error": 1}
    assert clear["accuracy"] == {"1.0": 0.25, "0.5": 0.25}
    assert clear["ids"]["wrong"] == ["example-003"]
    assert clear["cited_old"] == 1
    assert out["summary"]["excluded"] == []


def test_variants_are_summarized_separately(dataset: Dataset) -> None:
    results = [
        result("example-004", [ctx(1, CARDS, (0, 50))], [1], variant="clear"),
        result("example-004", [ctx(1, CARDS, (0, 50))], [], variant="vague"),
    ]
    variants = score_citations(dataset, report(dataset, results))["summary"]["variants"]
    assert variants["clear"]["accuracy"]["1.0"] == 1.0
    assert variants["vague"]["accuracy"]["1.0"] == 0.0


def test_unanswerable_and_no_range_are_excluded(dataset: Dataset) -> None:
    results = [
        result("example-002", [], []),
        result("example-005", [], []),
        result("example-004", [ctx(1, CARDS, (0, 50))], [1]),
    ]
    out = score_citations(
        dataset, report(dataset, results, statuses=["draft", "ready"])
    )
    assert [r["id"] for r in out["results"]] == ["example-004"]
    assert out["summary"]["excluded"] == [
        {"id": "example-002", "variant": "clear", "reason": "unanswerable"},
        {"id": "example-005", "variant": "clear", "reason": "no-range"},
    ]


# 替代位置只有 label、沒有範圍的 draft 題（T47）：example-001 改成 draft，拿掉指定位置的範圍
_ALT_RANGE = (
    'start = 460\nend = 495\npage = 3\ncheck = "b815ba8c67c6"\n',
    "page = 3\n",
)
_OLD_ALT_RANGE = (
    'start = 103\nend = 133\npage = 1\ncheck = "c1204f985177"\n',
    "page = 1\n",
)


def _draft_without_range(tmp_path, block: tuple[str, str]) -> Dataset:
    old, new = block
    text = example_text()
    assert text.count(old) == 1
    # draft 的位置都要有 label，舊版段落的主要位置原本沒有
    text = (
        text.replace(old, new)
        .replace('status = "ready"', 'status = "draft"', 1)
        .replace('check = "ef816bf41dbd"\n', 'check = "ef816bf41dbd"\nlabel = "舊版"\n')
    )
    path = tmp_path / "draft.toml"
    path.write_text(text, encoding="utf-8")
    return load_dataset(path)


def test_alt_without_range_is_excluded_as_no_range(tmp_path) -> None:
    dataset = _draft_without_range(tmp_path, _ALT_RANGE)
    results = [
        result("example-001", [ctx(1, V2, (100, 200))], [1]),
        result("example-004", [ctx(1, CARDS, (0, 50))], [1]),
    ]
    out = score_citations(
        dataset, report(dataset, results, statuses=["draft", "ready"])
    )
    assert [r["id"] for r in out["results"]] == ["example-004"]
    assert out["summary"]["excluded"] == [
        {"id": "example-001", "variant": "clear", "reason": "no-range"},
    ]


def test_old_alt_without_range_is_skipped_not_raised(tmp_path) -> None:
    dataset = _draft_without_range(tmp_path, _OLD_ALT_RANGE)
    # 引用蓋住舊版段落的主要位置，但這個舊版段落的替代位置沒有範圍：不列入 cited_old 的判斷
    item = result("example-001", [ctx(1, V2, (100, 200)), ctx(2, V1, (0, 110))], [1, 2])
    out = score_citations(dataset, report(dataset, [item], statuses=["draft", "ready"]))
    assert out["summary"]["excluded"] == []
    [scored] = out["results"]
    assert scored["outcome"] == CORRECT
    assert scored["cited_old"] is False


def test_output_has_positions_only(dataset: Dataset) -> None:
    item = result("example-001", [ctx(1, V2, (100, 200))], [1])
    item["answer"] = "SECRET ANSWER TEXT"
    dumped = json.dumps(score_citations(dataset, report(dataset, [item])))
    assert "SECRET ANSWER TEXT" not in dumped


# --- 對不上的輸入 ---


def test_dataset_sha256_mismatch_is_rejected(dataset: Dataset) -> None:
    bad = report(dataset, [])
    bad["dataset"] = {**bad["dataset"], "sha256": "f" * 64}
    with pytest.raises(CitationError, match="sha256"):
        score_citations(dataset, bad)


def test_unknown_question_is_rejected(dataset: Dataset) -> None:
    with pytest.raises(CitationError, match="example-999"):
        score_citations(dataset, report(dataset, [result("example-999", [], [])]))


def test_not_an_answer_output_is_rejected(dataset: Dataset) -> None:
    with pytest.raises(CitationError, match="不是 answer 或 agent"):
        score_citations(dataset, {"format": "rules-lawyer/retrieval-eval@1"})


# --- 和作答 runner 接起來 ---


def test_runner_output_is_scored(dataset: Dataset) -> None:
    """對照組放的是必要段落的主要位置：引用 [1] 就正確，不引用就不算。"""
    provider = fakes.provider
    oracle = AnswerConfig(contexts="oracle", text_layers=TEXT_LAYERS)
    cites = run_answers(
        dataset,
        FakeGenerator(lambda _q, c: " ".join(f"[{i}]" for i in range(1, len(c) + 1))),
        oracle,
        text_layers=provider,
    )
    silent = run_answers(
        dataset, FakeGenerator("No idea."), oracle, text_layers=provider
    )
    assert (
        score_citations(dataset, cites)["summary"]["variants"]["clear"]["accuracy"][
            "1.0"
        ]
        == 1.0
    )
    assert (
        score_citations(dataset, silent)["summary"]["variants"]["clear"]["outcomes"][
            "none"
        ]
        == 4
    )


def test_top_k_records_retrieval_latency(dataset: Dataset) -> None:
    from . import retrievers

    config = AnswerConfig(
        contexts="top-k", retriever=RETRIEVER, top_k=3, text_layers=TEXT_LAYERS
    )
    out = run_answers(
        dataset,
        FakeGenerator(),
        config,
        retrieve=retrievers.lexical,
        text_layers=fakes.provider,
    )
    assert all(r["retrieval_latency_s"] >= 0 for r in out["results"])
    assert out["summary"]["retrieval_latency_s"]["mean"] >= 0
    # summarize 讀得到簡易生成的檢索耗時
    assert summarize_run(out)["retrieval_latency_s"] is not None
    closed = run_answers(dataset, FakeGenerator(), AnswerConfig())
    assert {r["retrieval_latency_s"] for r in closed["results"]} == {None}
    assert closed["summary"]["retrieval_latency_s"] is None


def test_retrieval_latency_uses_the_timer(dataset: Dataset) -> None:
    """每題的檢索耗時是檢索前後兩次計時的差（計時函式可以注入）。"""
    from itertools import count

    from . import retrievers

    ticks = count()
    config = AnswerConfig(
        contexts="top-k", retriever=RETRIEVER, top_k=3, text_layers=TEXT_LAYERS
    )
    out = run_answers(
        dataset,
        FakeGenerator(),
        config,
        retrieve=retrievers.lexical,
        text_layers=fakes.provider,
        timer=lambda: float(next(ticks)),
    )
    assert [r["retrieval_latency_s"] for r in out["results"]] == [1.0] * 4
    assert out["summary"]["retrieval_latency_s"] == {
        "total": 4.0,
        "mean": 1.0,
        "median": 1.0,
        "max": 1.0,
    }


def test_e2e_summary_latency_tokens_and_cost(dataset: Dataset) -> None:
    answers = {
        "format": "rules-lawyer/answer-run@1",
        "system": "top-k",
        "model": "fake",
        "config_hash": "0" * 64,
        "dataset": dataset_info(dataset, "dev"),
        "generator": {"params": {}},
        "config": {"statuses": ["ready"], "contexts": {"mode": "top-k"}},
        "summary": {
            "questions": 2,
            "answers": 2,
            "errors": 0,
            "truncated": 0,
            "prompt_tokens": 1000,
            "completion_tokens": 200,
            "latency_s": {"total": 4.0, "mean": 2.0, "median": 2.0, "max": 3.0},
            "retrieval_latency_s": None,
            "excluded": [],
        },
        "results": [
            {
                **result("example-004", [ctx(1, CARDS, (0, 50))], [1]),
                "finish_reason": "stop",
                "latency_s": 1.0,
                "retrieval_latency_s": 0.5,
                "usage_detail": {},
            },
            {
                **result("example-006", [], []),
                "finish_reason": "stop",
                "latency_s": 3.0,
                "retrieval_latency_s": 1.5,
                "usage_detail": {},
            },
        ],
    }
    citations = score_citations(dataset, answers)
    summary = e2e_summary(answers, citations, input_price=2, output_price=10)
    assert summary["latency_s"]["end_to_end"] == {
        "mean": 3.0,
        "median": 3.0,
        "max": 4.5,
    }
    assert summary["latency_s"]["model"]["mean"] == 2.0
    assert summary["total_tokens"] == 1200
    # (1000 × 2 + 200 × 10) / 1e6 = 0.004 美元，兩題
    assert summary["cost_usd"] == pytest.approx(0.004)
    assert summary["cost_per_question_usd"] == pytest.approx(0.002)
    assert summary["citations"]["clear"]["accuracy"]["1.0"] == 0.5
    no_price = e2e_summary(answers, citations)
    assert no_price["cost_per_question_usd"] is None


# --- 指令列 ---


def _e2e_args(tmp_path, *extra: str) -> list[str]:
    return [
        "e2e",
        str(EXAMPLE),
        "--adapter",
        "fake",
        "--out",
        str(tmp_path / "answers.json"),
        "--report",
        str(tmp_path / "e2e.json"),
        *extra,
    ]


def test_cli_e2e_runs_answer_and_scoring(tmp_path, capsys) -> None:
    args = _e2e_args(
        tmp_path,
        "--retriever",
        RETRIEVER,
        "--top-k",
        "3",
        "--text-layers",
        TEXT_LAYERS,
        "--input-price",
        "0",
        "--output-price",
        "0",
    )
    assert main(args) == 0
    answers = json.loads((tmp_path / "answers.json").read_text(encoding="utf-8"))
    e2e = json.loads((tmp_path / "e2e.json").read_text(encoding="utf-8"))
    assert answers["format"] == "rules-lawyer/answer-run@1"
    assert e2e["format"] == E2E_FORMAT
    assert e2e["answers_path"] == str(tmp_path / "answers.json")
    assert e2e["answers_config_hash"] == answers["config_hash"]
    assert e2e["citations"]["format"] == CITATION_FORMAT
    summary = e2e["summary"]
    assert summary["cost_per_question_usd"] == 0.0
    assert summary["total_tokens"] == (
        answers["summary"]["prompt_tokens"] + answers["summary"]["completion_tokens"]
    )
    assert summary["citations"]["clear"]["n"] == 4
    err = capsys.readouterr().err
    assert "引用正確率" in err
    assert "| top-k | `fake` | clear |" in err


def test_cli_e2e_closed_book_has_no_citations(tmp_path) -> None:
    assert main(_e2e_args(tmp_path)) == 0
    e2e = json.loads((tmp_path / "e2e.json").read_text(encoding="utf-8"))
    clear = e2e["summary"]["citations"]["clear"]
    assert clear["outcomes"]["none"] == clear["n"] == 4
    assert e2e["summary"]["cost_per_question_usd"] is None


def test_cli_e2e_one_price_is_usage_error(tmp_path, capsys) -> None:
    assert main(_e2e_args(tmp_path, "--input-price", "2")) == 2
    assert "要一起給" in capsys.readouterr().err
    assert not (tmp_path / "answers.json").exists()


def test_cli_cite_scores_agent_output(tmp_path, capsys) -> None:
    agent_out = tmp_path / "agent.json"
    assert (
        main(
            [
                "agent",
                str(EXAMPLE),
                "--adapter",
                "fake",
                "--retriever",
                RETRIEVER,
                "--top-k",
                "3",
                "--text-layers",
                TEXT_LAYERS,
                "--out",
                str(agent_out),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["cite", str(EXAMPLE), str(agent_out)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["format"] == E2E_FORMAT
    assert out["summary"]["system"] == "agent"
    assert out["summary"]["citations"]["clear"]["n"] == 4


def test_cli_cite_rejects_non_answer_file(tmp_path, capsys) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"format": "x"}', encoding="utf-8")
    assert main(["cite", str(EXAMPLE), str(bad)]) == 2
    assert "無法計分" in capsys.readouterr().err
