"""evaluate.py 與 `score`／`sanity`／`compare` 指令：逐題結果 JSON、彙總、健全性檢查、配對比較。

評測集與檢索器都是假資料（fixtures/example.toml、fakes.py、retrievers.py）。
"""

import dataclasses
import json
import re

import pytest

from eval.harness import load_dataset
from eval.harness.cli import main
from eval.harness.evaluate import (
    FORMAT,
    EvalConfig,
    SanityError,
    config_hash,
    evaluate,
    sanity_check,
)
from eval.harness.scoring import Cutoff, ResultError
from eval.harness.validator import validate_raw

from . import fakes, retrievers
from .support import EXAMPLE, load_raw, question

LEXICAL = "tests.eval_harness.retrievers:lexical"
ONLY_CARD = "tests.eval_harness.retrievers:only_card"
PROVIDER = "tests.eval_harness.fakes:provider"

# 輸出不能有語料原文；這幾段是假文字層裡的句子，用來代表「原文」
FAKE_TEXT_SNIPPETS = (
    "can travel up to its Speed",
    "strike first",
    "Shield Wall",
)


def _config(**overrides) -> EvalConfig:
    return EvalConfig(retriever="fake:lexical", **overrides)


@pytest.fixture(scope="module")
def dataset():
    return load_dataset(EXAMPLE)


@pytest.fixture(scope="module")
def report(dataset):
    return evaluate(dataset, retrievers.lexical, _config())


# ---------------------------------------------------------------------------
# 逐題結果 JSON


def test_report_records_dataset_version_and_config_hash(report, dataset) -> None:
    assert report["format"] == FORMAT
    assert report["dataset"] == {
        "name": "example",
        "version": "0.1.0",
        "schema": 1,
        "sha256": dataset.file_sha256,
        "split": "dev",
    }
    assert re.fullmatch(r"[0-9a-f]{64}", report["config_hash"])
    assert report["config_hash"] == config_hash(report["config"])


def test_report_has_one_record_per_ready_dev_question(report) -> None:
    assert [r["id"] for r in report["questions"]] == [
        "example-001",
        "example-003",
        "example-004",
        "example-006",
    ]
    record = report["questions"][0]
    assert set(record["variants"]) == {"clear", "vague"}
    clear = record["variants"]["clear"]
    assert clear["results"][0]["rank"] == 1
    assert set(clear["scores"]) == {
        "k=1",
        "k=3",
        "k=5",
        "k=10",
        "tokens=512",
        "tokens=1024",
        "tokens=2048",
    }
    k1 = clear["scores"]["k=1"]
    assert set(k1) == {
        "cutoff",
        "included_ranks",
        "passages",
        "hit",
        "found_ratio",
        "old",
    }


def test_summary_reports_fixed_k_and_token_budget(report) -> None:
    metrics = report["summary"]["variants"]["clear"]["metrics"]
    assert metrics["k=1"]["cutoff"] == {"k": 1}
    assert metrics["tokens=1024"]["cutoff"] == {"token_budget": 1024}
    for key in metrics:
        for threshold in ("1.0", "0.5"):
            assert set(metrics[key][threshold]) == {
                "hits",
                "recall",
                "mean_found_ratio",
                "old",
            }
    assert report["summary"]["variants"]["clear"]["n"] == 4


def test_recall_matches_per_question_hits(report) -> None:
    for variant in ("clear", "vague"):
        summary = report["summary"]["variants"][variant]
        for key, metric in summary["metrics"].items():
            for threshold in ("1.0", "0.5"):
                hits = [
                    r["variants"][variant]["scores"][key]["hit"][threshold]
                    for r in report["questions"]
                    if r["scored"]
                ]
                assert metric[threshold]["hits"] == sum(hits)
                assert metric[threshold]["recall"] == sum(hits) / len(hits)


def test_token_budget_limits_included_results(dataset) -> None:
    small = evaluate(
        dataset,
        retrievers.lexical,
        _config(variants=("clear",), cutoffs=(Cutoff(token_budget=1),)),
    )
    for record in small["questions"]:
        assert record["variants"]["clear"]["scores"]["tokens=1"]["included_ranks"] == []
    metric = small["summary"]["variants"]["clear"]["metrics"]["tokens=1"]
    assert metric["1.0"]["recall"] == 0.0


def test_old_interference_is_summarized(report) -> None:
    old = report["summary"]["variants"]["clear"]["metrics"]["k=10"]["1.0"]["old"]
    # dev 的 ready 題目中，example-001、example-003 有舊版段落
    assert old["questions"] == 2
    assert old["old_passages"] == 2
    # k=10 時所有假 chunk 都在結果裡，舊版段落一定找得到
    assert old["interfered"] == 2


def test_output_has_no_corpus_text(report) -> None:
    text = json.dumps(report, ensure_ascii=False)
    for snippet in FAKE_TEXT_SNIPPETS:
        assert snippet not in text
    # 題目與答案也不寫進輸出
    assert "Sprint move" not in text


def test_rerun_is_identical(dataset, report) -> None:
    again = evaluate(dataset, retrievers.lexical, _config())
    assert json.dumps(again, sort_keys=True) == json.dumps(report, sort_keys=True)


def test_config_hash_changes_with_settings() -> None:
    base = _config().to_json()
    assert config_hash(base) == config_hash(_config().to_json())
    for changed in (
        _config(retriever_params={"limit": 3}),
        _config(split="test"),
        _config(variants=("clear",)),
        _config(cutoffs=(Cutoff(k=1),)),
        EvalConfig(retriever="fake:other"),
    ):
        assert config_hash(changed.to_json()) != config_hash(base)


def test_unanswerable_questions_are_excluded() -> None:
    raw = load_raw()
    item = question(raw, "example-002")
    item["status"] = "ready"
    item["source"]["reviewed"] = True
    del item["near_miss"]
    validated = validate_raw(raw)
    assert validated.ok, validated.issues
    result = evaluate(validated.dataset, retrievers.lexical, _config())
    record = next(r for r in result["questions"] if r["id"] == "example-002")
    assert record == {
        "id": "example-002",
        "type": "unanswerable",
        "text_gap": False,
        "required_passages": 0,
        "old_passages": 0,
        "scored": False,
        "reason": "unanswerable",
    }
    assert result["summary"]["excluded_unanswerable"] == ["example-002"]
    assert result["summary"]["variants"]["clear"]["n"] == 4


def test_text_gap_questions_are_scored_and_listed() -> None:
    raw = load_raw()
    question(raw, "example-004")["text_gap"] = True
    validated = validate_raw(raw)
    assert validated.ok, validated.issues
    result = evaluate(validated.dataset, retrievers.lexical, _config())
    clear = result["summary"]["variants"]["clear"]
    assert clear["text_gap"] == ["example-004"]
    assert clear["n"] == 4


def test_en_variant_without_question_en_is_excluded(dataset) -> None:
    result = evaluate(dataset, retrievers.lexical, _config(variants=("en",)))
    en = result["summary"]["variants"]["en"]
    with_en = [q.id for q in dataset.select() if q.question_en]
    without_en = [q.id for q in dataset.select() if not q.question_en]
    assert with_en and without_en  # 假評測集兩種都有
    assert en["n"] == len(with_en)
    assert en["excluded_no_query"] == without_en
    for record in result["questions"]:
        assert record["variants"]["en"]["scored"] == (record["id"] in with_en)


def test_variant_without_any_query_reports_none(dataset) -> None:
    def no_en(q):
        return dataclasses.replace(q, question_en=None)

    stripped = dataclasses.replace(
        dataset, all_questions=tuple(no_en(q) for q in dataset.all_questions)
    )
    result = evaluate(stripped, retrievers.lexical, _config(variants=("en",)))
    en = result["summary"]["variants"]["en"]
    assert en["n"] == 0
    assert en["metrics"]["k=1"]["1.0"]["recall"] is None


def test_test_split_must_be_explicit(dataset, report) -> None:
    assert "example-008" not in [r["id"] for r in report["questions"]]
    result = evaluate(dataset, retrievers.lexical, _config(split="test"))
    assert [r["id"] for r in result["questions"]] == ["example-008"]


def test_bad_retriever_output_is_rejected(dataset) -> None:
    with pytest.raises(ResultError):
        evaluate(dataset, retrievers.broken, _config())


# ---------------------------------------------------------------------------
# 健全性檢查


def test_sanity_check_passes_with_lexical(dataset) -> None:
    result = sanity_check(dataset, retrievers.lexical, fakes.provider, _config())
    # dev 的 ready 題目：001、003（兩段）、004、006，共 5 段
    assert result["passages_total"] == 5
    assert result["recall_at_1"] == 1.0
    assert result["passed"] is True
    text = json.dumps(result, ensure_ascii=False)
    for snippet in FAKE_TEXT_SNIPPETS:
        assert snippet not in text


def test_sanity_check_fails_below_minimum(dataset) -> None:
    result = sanity_check(
        dataset, retrievers.reversed_lexical, fakes.provider, _config()
    )
    assert result["recall_at_1"] < 0.95
    assert result["passed"] is False


def test_sanity_check_needs_text_layers(dataset) -> None:
    with pytest.raises(SanityError, match="取不到文件"):
        sanity_check(dataset, retrievers.lexical, lambda doc: None, _config())


def test_sanity_check_detects_wrong_text_layer(dataset) -> None:
    def shifted(doc: str):
        layer = fakes.provider(doc)
        return type(layer)(doc=layer.doc, text="#" + layer.text, pages=None)

    with pytest.raises(SanityError, match="check 與文字層不符"):
        sanity_check(dataset, retrievers.lexical, shifted, _config())


# ---------------------------------------------------------------------------
# 指令列


def test_cli_score_writes_json(tmp_path, capsys) -> None:
    out = tmp_path / "run.json"
    assert main(["score", str(EXAMPLE), "--retriever", LEXICAL, "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["format"] == FORMAT
    assert data["config"]["retriever"] == LEXICAL
    err = capsys.readouterr().err
    assert "recall k=1" in err
    assert "recall tokens=1024" in err


def test_cli_score_to_stdout_and_params(capsys) -> None:
    code = main(
        [
            "score",
            str(EXAMPLE),
            "--retriever",
            LEXICAL,
            "--retriever-params",
            '{"limit": 2}',
            "--variant",
            "clear",
            "--k",
            "1",
            "5",
            "--token-budget",
            "100",
        ]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["config"]["retriever_params"] == {"limit": 2}
    assert data["config"]["cutoffs"] == [{"k": 1}, {"k": 5}, {"token_budget": 100}]
    for record in data["questions"]:
        assert len(record["variants"]["clear"]["results"]) == 2


@pytest.mark.parametrize(
    "extra",
    [
        ["--retriever", "tests.eval_harness.retrievers:missing"],
        ["--retriever", "tests.eval_harness.retrievers:broken"],
        ["--retriever", LEXICAL, "--retriever-params", "[1]"],
        ["--retriever", LEXICAL, "--retriever-params", "{bad"],
    ],
)
def test_cli_score_usage_errors(extra, capsys) -> None:
    assert main(["score", str(EXAMPLE), *extra]) == 2
    assert "無法評測" in capsys.readouterr().err


def test_cli_test_split_prints_reminder(capsys) -> None:
    assert main(["score", str(EXAMPLE), "--retriever", LEXICAL, "--split", "test"]) == 0
    assert "test split" in capsys.readouterr().err


def test_cli_sanity_exit_codes(capsys) -> None:
    args = ["sanity", str(EXAMPLE), "--text-layers", PROVIDER, "--retriever"]
    assert main([*args, LEXICAL]) == 0
    assert "合格" in capsys.readouterr().err
    assert main([*args, "tests.eval_harness.retrievers:reversed_lexical"]) == 1
    assert "不合格" in capsys.readouterr().err
    assert (
        main(
            [
                "sanity",
                str(EXAMPLE),
                "--retriever",
                LEXICAL,
                "--text-layers",
                "tests.eval_harness.fakes:LAYERS",
            ]
        )
        == 2
    )


def test_cli_compare(tmp_path, capsys) -> None:
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    assert main(["score", str(EXAMPLE), "--retriever", LEXICAL, "--out", str(a)]) == 0
    assert main(["score", str(EXAMPLE), "--retriever", ONLY_CARD, "--out", str(b)]) == 0
    capsys.readouterr()
    assert main(["compare", str(a), str(b), "--k", "1"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ids"]["wins"] == ["example-001", "example-003", "example-006"]
    assert data["ids"]["losses"] == []
    assert data["ids"]["ties_both_hit"] == ["example-004"]
    assert (data["wins"], data["losses"], data["ties"]) == (3, 0, 1)
    assert data["mcnemar_exact_p"] == 0.25
    assert data["cutoff"] == {"k": 1}

    assert main(["compare", str(a), str(b), "--token-budget", "1024"]) == 0
    assert json.loads(capsys.readouterr().out)["cutoff"] == {"token_budget": 1024}


def test_cli_compare_rejects_different_datasets(tmp_path, capsys) -> None:
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    assert main(["score", str(EXAMPLE), "--retriever", LEXICAL, "--out", str(a)]) == 0
    data = json.loads(a.read_text(encoding="utf-8"))
    data["dataset"]["sha256"] = "0" * 64
    b.write_text(json.dumps(data), encoding="utf-8")
    assert main(["compare", str(a), str(b), "--k", "1"]) == 2
    assert "sha256 不同" in capsys.readouterr().err


def test_cli_compare_rejects_missing_cutoff(tmp_path, capsys) -> None:
    a = tmp_path / "a.json"
    assert main(["score", str(EXAMPLE), "--retriever", LEXICAL, "--out", str(a)]) == 0
    assert main(["compare", str(a), str(a), "--k", "7"]) == 2
    assert "k=7" in capsys.readouterr().err
