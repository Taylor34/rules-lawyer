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
    SANITY_FORMAT,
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


CHUNKS = "tests.eval_harness.retrievers:chunks"
REVERSED = "tests.eval_harness.retrievers:reversed_lexical"
OLD_SANITY_FORMAT = "rules-lawyer/retrieval-sanity@1"


def _sanity(dataset, retrieve, chunks=retrievers.chunks, **kwargs):
    return sanity_check(
        dataset,
        retrieve,
        fakes.provider,
        chunks,
        _config(),
        chunks_spec="fake:chunks",
        **kwargs,
    )


def _by_id(result) -> dict[str, dict]:
    return {f"{p['question']}#{p['passage']}": p for p in result["passages"]}


def _chunk_texts() -> set[str]:
    return {text for _, _, _, text in retrievers.CHUNKS}


def _self_only(query: str, limit: int = 10) -> list[dict]:
    """查詢剛好是某個 chunk 的文字時，那個 chunk 排第 1；其餘查詢（段落原文）排序倒過來。"""
    if query in _chunk_texts():
        return retrievers.lexical(query, limit)
    return retrievers.reversed_lexical(query, limit)


def _paragraph_only(query: str, limit: int = 10) -> list[dict]:
    """段落原文照 lexical 排；查詢是 chunk 的文字時，那個 chunk 排到最後。"""
    if query in _chunk_texts():
        return retrievers.reversed_lexical(query, limit)
    return retrievers.lexical(query, limit)


def test_sanity_passes_when_every_target_chunk_ranks_first(dataset) -> None:
    result = _sanity(dataset, retrievers.lexical)
    # dev 的 ready 題目：001、003（兩段）、004、006，共 5 段
    assert result["passages_total"] == 5
    assert result["self_retrieval"]["hits"] == 5
    assert result["self_retrieval"]["hit_rate"] == 1.0
    assert result["self_retrieval"]["misses"] == []
    assert result["passed"] is True
    for record in result["passages"]:
        own = record["self_retrieval"]
        assert own["hit"] is True
        assert own["via"] == "target"
        assert own["target_rank"] == 1
        assert own["target"]["full"] is True


def test_sanity_fails_when_rank1_is_not_the_target_chunk(dataset) -> None:
    result = _sanity(dataset, retrievers.reversed_lexical)
    assert result["self_retrieval"]["hits"] == 0
    assert result["passed"] is False
    # 沒命中的段落列出第 1 名的位置與目標 chunk 的名次，讓人判斷是不是重複的 chunk
    misses = result["self_retrieval"]["misses"]
    assert len(misses) == 5
    first = misses[0]
    assert (first["question"], first["passage"]) == ("example-001", 1)
    assert first["rank1"]["doc"] == fakes.DOC_1ST
    assert first["target_rank"] == 6
    diff = first["rank1_word_diff"]
    assert diff["target_only"] > 0 and diff["rank1_only"] > 0


def test_sanity_passes_on_self_retrieval_even_if_paragraph_recall_is_low(
    dataset,
) -> None:
    result = _sanity(dataset, _self_only)
    assert result["paragraph"]["recall_at_1"] < 0.95
    assert result["paragraph"]["found"] == 0
    assert result["self_retrieval"]["hits"] == 5
    assert result["passed"] is True


def test_sanity_passed_ignores_paragraph_recall(dataset) -> None:
    """段落級 recall@1 全對、自我檢索全錯：仍然不合格。"""
    result = _sanity(dataset, _paragraph_only)
    assert result["paragraph"]["recall_at_1"] == 1.0
    assert result["self_retrieval"]["hits"] == 0
    assert result["passed"] is False


def test_sanity_target_is_the_chunk_covering_most_when_passage_is_cut(
    dataset,
) -> None:
    # 把第 2 版第 2 頁切成兩塊，切點落在 example-003 第 1 段（273–315）裡面
    cut = 280
    split_chunks = []
    for doc, start, end, text in retrievers.CHUNKS:
        layer_text = fakes.LAYERS[doc].text
        if doc == fakes.DOC_2ND and start < cut < end:
            split_chunks.append((doc, start, cut, layer_text[start:cut]))
            split_chunks.append((doc, cut, end, layer_text[cut:end]))
        else:
            split_chunks.append((doc, start, end, text))

    def provider(doc_id: str):
        return [
            {"start": start, "end": end, "text": text}
            for doc, start, end, text in split_chunks
            if doc == doc_id
        ]

    result = _sanity(dataset, retrievers.lexical_over(split_chunks), chunks=provider)
    record = _by_id(result)["example-003#1"]
    target = record["self_retrieval"]["target"]
    # 前一塊覆蓋 273–280（7 字元），後一塊覆蓋 280–315（35 字元）：取後一塊
    assert (target["start"], target["full"]) == (cut, False)
    assert target["passage_coverage"] == pytest.approx(35 / 42)
    assert record["self_retrieval"]["hit"] is True
    # 段落被切斷，段落級（門檻 1.0）一定找不到
    assert record["paragraph"]["found"] is False
    assert result["passed"] is True


def test_sanity_counts_alt_location_at_rank1_as_hit(dataset) -> None:
    # example-001 的必要段落在第 2 版第 1 頁，替代位置在第 3 頁（速查表）
    page3 = next(
        c for c in retrievers.CHUNKS if c[0] == fakes.DOC_2ND and "QUICK" in c[3]
    )

    def alt_first(query: str, limit: int = 10) -> list[dict]:
        rest = [c for c in retrievers._ranked(query, limit) if c != page3]
        return retrievers._as_results([page3, *rest][:limit])

    result = _sanity(dataset, alt_first)
    record = _by_id(result)["example-001#1"]
    assert record["self_retrieval"]["hit"] is True
    assert record["self_retrieval"]["via"] == "alt"
    assert record["self_retrieval"]["target_rank"] == 2
    assert result["self_retrieval"]["via_alt"] == 1
    # 其餘段落沒有替代位置，第 1 名是第 3 頁就不算命中
    assert result["self_retrieval"]["hits"] == 1


def test_sanity_output_has_both_numbers_new_format_and_no_query_text(dataset) -> None:
    result = _sanity(dataset, _self_only)
    assert result["format"] == SANITY_FORMAT
    assert result["format"] != OLD_SANITY_FORMAT
    assert result["config"]["format"] == SANITY_FORMAT
    # 自我檢索的命中數與段落級 recall@1 都在輸出裡
    assert result["self_retrieval"]["hits"] == 5
    assert result["paragraph"]["found"] == 0
    assert result["paragraph"]["recall_at_1"] == 0.0
    # chunk provider 的名稱與參數列入設定雜湊
    assert result["config"]["chunks"] == "fake:chunks"
    assert result["config"]["chunks_params"] == {}
    assert result["config_hash"] == config_hash(result["config"])
    # 輸出不含查詢文字：段落原文與 chunk 的文字都不在
    text = json.dumps(result, ensure_ascii=False)
    for snippet in FAKE_TEXT_SNIPPETS:
        assert snippet not in text
    for chunk_text in _chunk_texts():
        assert chunk_text not in text


def test_sanity_reports_word_diff_of_near_duplicate_rank1(dataset) -> None:
    """第 1 名的 chunk 和目標 chunk 近乎逐字（只差標點與一個單字元詞）：列出字詞差異，但不算命中。"""
    copy_doc = "example:rulebook:copy@2026-01-01"
    page1 = next(c for c in retrievers.CHUNKS if c[0] == fakes.DOC_2ND and c[1] == 0)
    twin_text = page1[3].replace(".", "!") + " x"
    twin = (copy_doc, 0, len(twin_text), twin_text)
    chunk_list = [twin, *retrievers.CHUNKS]

    def provider(doc_id: str):
        found = [
            {"start": s, "end": e, "text": t}
            for d, s, e, t in chunk_list
            if d == doc_id
        ]
        return found or None

    def twin_first(query: str, limit: int = 10) -> list[dict]:
        rest = [c for c in retrievers._ranked(query, limit) if c != twin]
        return retrievers._as_results([twin, *rest][:limit])

    result = _sanity(dataset, twin_first, chunks=provider)
    own = _by_id(result)["example-001#1"]["self_retrieval"]
    assert own["hit"] is False
    assert own["rank1"]["doc"] == copy_doc
    words = len(re.findall(r"\w+", page1[3]))
    assert own["rank1_word_diff"] == {
        "target_words": words,
        "target_only": 0,
        "rank1_only": 1,
    }
    assert own["target_rank"] == 2


def test_sanity_check_needs_text_layers(dataset) -> None:
    with pytest.raises(SanityError, match="取不到文件"):
        sanity_check(
            dataset,
            retrievers.lexical,
            lambda doc: None,
            retrievers.chunks,
            _config(),
            chunks_spec="fake:chunks",
        )


def test_sanity_check_needs_chunks(dataset) -> None:
    with pytest.raises(SanityError, match="chunk provider 取不到文件"):
        _sanity(dataset, retrievers.lexical, chunks=lambda doc: None)
    with pytest.raises(SanityError, match="缺少 text"):
        _sanity(
            dataset,
            retrievers.lexical,
            chunks=lambda doc: [{"start": 0, "end": 1}],
        )


def test_sanity_check_detects_wrong_text_layer(dataset) -> None:
    def shifted(doc: str):
        layer = fakes.provider(doc)
        return type(layer)(doc=layer.doc, text="#" + layer.text, pages=None)

    with pytest.raises(SanityError, match="check 與文字層不符"):
        sanity_check(
            dataset,
            retrievers.lexical,
            shifted,
            retrievers.chunks,
            _config(),
            chunks_spec="fake:chunks",
        )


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
    args = [
        "sanity",
        str(EXAMPLE),
        "--text-layers",
        PROVIDER,
        "--chunks",
        CHUNKS,
        "--retriever",
    ]
    assert main([*args, LEXICAL]) == 0
    err = capsys.readouterr().err
    assert "合格" in err
    assert "段落級 recall@1" in err
    # 第 1 名不是目標 chunk：不合格，結束碼 1，並列出沒命中的段落
    assert main([*args, REVERSED]) == 1
    err = capsys.readouterr().err
    assert "不合格" in err
    assert "沒命中 example-001#1" in err
    # 文字層的函式不對：無法檢查，結束碼 2
    bad_layers = ["sanity", str(EXAMPLE), "--retriever", LEXICAL, "--chunks", CHUNKS]
    assert main([*bad_layers, "--text-layers", "tests.eval_harness.fakes:LAYERS"]) == 2


def test_cli_sanity_requires_chunks(capsys) -> None:
    with pytest.raises(SystemExit) as raised:
        main(
            ["sanity", str(EXAMPLE), "--retriever", LEXICAL, "--text-layers", PROVIDER]
        )
    assert raised.value.code == 2
    assert "--chunks" in capsys.readouterr().err


def test_cli_sanity_chunks_params(tmp_path, capsys) -> None:
    out = tmp_path / "sanity.json"
    base = [
        "sanity",
        str(EXAMPLE),
        "--retriever",
        LEXICAL,
        "--text-layers",
        PROVIDER,
        "--chunks",
        "tests.eval_harness.test_evaluate:_chunks_with_params",
        "--out",
        str(out),
    ]
    assert main([*base, "--chunks-params", '{"shift": 0}']) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert (
        data["config"]["chunks"]
        == "tests.eval_harness.test_evaluate:_chunks_with_params"
    )
    assert data["config"]["chunks_params"] == {"shift": 0}
    assert main([*base, "--chunks-params", "[1]"]) == 2
    assert "--chunks-params 要是 JSON 物件" in capsys.readouterr().err


def _chunks_with_params(doc_id: str, *, shift: int):
    """測試 --chunks-params 有傳進 chunk provider 用。"""
    return [
        {**c, "start": c["start"] + shift, "end": c["end"] + shift}
        for c in retrievers.chunks(doc_id) or []
    ]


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
