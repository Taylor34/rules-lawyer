"""answer.py 與 `python -m eval.harness answer`：v0 runner（不檢索直接作答），
以及 T29 的簡易生成（檢索前 k 名）與正確段落對照組（oracle）。

生成器一律用假 adapter（`FakeGenerator`），評測集用 fixtures 的假資料，
檢索器與文字層用 tests/eval_harness 的假檢索器與假文字層，
不需要 GPU、推論服務，也不讀 eval/dataset/。
"""

import datetime as dt
import hashlib
import json
from typing import Any

import pytest

from eval.harness import (
    AnswerAborted,
    AnswerConfig,
    AnswerError,
    Dataset,
    load_dataset,
    run_answers,
)
from eval.harness.answer import ANSWER_FORMAT, default_out_name
from eval.harness.cli import main
from eval.harness.textlayer import TextLayer
from rules_lawyer.generation import (
    PROMPT_VERSION,
    Answer,
    FakeGenerator,
    GenerationError,
    Usage,
)

from . import fakes, retrievers
from .fakes import DOC_2ND
from .support import EXAMPLE, FLAKY, FLAKY_SPEC, Flaky

# 假評測集裡 dev、ready 的題目（與 test_loader.py 的預設選取相同）
DEV_READY = ["example-001", "example-003", "example-004", "example-006"]
DEV_DRAFT = ["example-002", "example-005"]
FIXED_NOW = dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=dt.UTC)


@pytest.fixture
def dataset() -> Dataset:
    return load_dataset(EXAMPLE)


def run(dataset: Dataset, generator: Any = None, **config: Any) -> dict[str, Any]:
    return run_answers(
        dataset,
        generator or FakeGenerator(),
        AnswerConfig(**config),
        now=lambda: FIXED_NOW,
    )


def ids(report: dict[str, Any]) -> list[str]:
    return [item["id"] for item in report["results"]]


# --- 預設只跑 dev 題 ---


def test_default_runs_only_dev_ready_questions(dataset: Dataset) -> None:
    report = run(dataset)
    assert ids(report) == DEV_READY
    assert report["dataset"]["split"] == "dev"
    assert report["config"]["split"] == "dev"
    assert {item["variant"] for item in report["results"]} == {"clear"}
    assert report["summary"]["questions"] == 4
    assert report["summary"]["answers"] == 4


def test_test_split_must_be_explicit(dataset: Dataset) -> None:
    report = run(dataset, split="test")
    assert ids(report) == ["example-008"]
    assert report["dataset"]["split"] == "test"


def test_statuses_can_include_draft(dataset: Dataset) -> None:
    report = run(dataset, statuses=("ready", "draft"))
    assert sorted(ids(report)) == sorted(DEV_READY + DEV_DRAFT)
    assert {item["status"] for item in report["results"]} == {"ready", "draft"}


# --- 不檢索：只把題目交給生成器 ---


def test_generator_gets_question_without_contexts(dataset: Dataset) -> None:
    generator = FakeGenerator()
    report = run(dataset, generator)
    expected = [q.question_clear for q in dataset.select()]
    assert [question for question, _ in generator.calls] == expected
    assert all(contexts == () for _, contexts in generator.calls)
    assert [item["question"] for item in report["results"]] == expected
    assert report["system"] == "v0-closed-book"


def test_variants_run_separately_and_missing_text_is_skipped(dataset: Dataset) -> None:
    report = run(dataset, variants=("clear", "en"))
    with_en = [q.id for q in dataset.select() if q.question_en]
    assert with_en  # 假評測集至少有一題有英文版
    assert [i["id"] for i in report["results"] if i["variant"] == "en"] == with_en
    assert [i["id"] for i in report["results"] if i["variant"] == "clear"] == DEV_READY
    skipped = report["summary"]["skipped"]
    assert skipped == [
        {"id": qid, "variant": "en"} for qid in DEV_READY if qid not in with_en
    ]


# --- 輸出含回答、model ID、參數、評測集版本、延遲、token ---


def test_output_has_required_fields(dataset: Dataset) -> None:
    generator = FakeGenerator(reply="假的回答 一共 四個 字", model="fake-x", seed=7)
    report = run(dataset, generator)

    assert report["format"] == ANSWER_FORMAT
    assert report["created_at"] == "2026-11-20T12:00:00+00:00"
    # model ID 與參數
    assert report["model"] == "fake-x"
    assert report["sampling"] == {"temperature": 0.0, "seed": 7}
    assert report["generator"] == {
        "adapter": "fake",
        "model": "fake-x",
        "params": {"temperature": 0.0, "seed": 7},
        "prompt_version": PROMPT_VERSION,
    }
    # 評測集版本
    assert report["dataset"] == {
        "name": "example",
        "version": "0.1.0",
        "schema": 1,
        "sha256": hashlib.sha256(EXAMPLE.read_bytes()).hexdigest(),
        "split": "dev",
    }
    # 逐題：回答、延遲、token
    first = report["results"][0]
    assert first["id"] == "example-001"
    assert first["answer"] == "假的回答 一共 四個 字"
    assert first["finish_reason"] == "stop"
    assert first["completion_tokens"] == 4
    assert first["prompt_tokens"] > 0
    assert first["latency_s"] == 0.0
    assert first["error"] is None
    # 彙總
    summary = report["summary"]
    assert summary["completion_tokens"] == 16
    assert summary["prompt_tokens"] == sum(
        i["prompt_tokens"] for i in report["results"]
    )
    assert summary["latency_s"] == {
        "total": 0.0,
        "mean": 0.0,
        "median": 0.0,
        "max": 0.0,
    }
    assert summary["errors"] == 0
    json.dumps(report)


def test_output_has_no_reference_answer(dataset: Dataset) -> None:
    """輸出給盲測評分用，不能帶出參考答案與判定要點。"""
    dumped = json.dumps(run(dataset), ensure_ascii=False)
    for question in dataset.select():
        assert question.answer not in dumped
        for point in question.key_points:
            assert point not in dumped


def test_same_input_gives_same_output(dataset: Dataset) -> None:
    assert run(dataset) == run(dataset)


# --- 固定 temperature 與 seed ---


def test_config_hash_changes_with_seed_and_temperature(dataset: Dataset) -> None:
    base = run(dataset)["config_hash"]
    assert run(dataset, FakeGenerator())["config_hash"] == base
    assert run(dataset, FakeGenerator(seed=1))["config_hash"] != base
    assert run(dataset, FakeGenerator(temperature=0.7))["config_hash"] != base
    assert run(dataset, split="test")["config_hash"] != base
    # 狀態是集合，指定順序不影響雜湊
    assert (
        run(dataset, statuses=("ready", "draft"))["config_hash"]
        == run(dataset, statuses=("draft", "ready"))["config_hash"]
    )


class _NoSeed(FakeGenerator):
    """沒有回報 seed 的生成器。"""

    def describe(self) -> dict[str, Any]:
        description = super().describe()
        description["params"] = {"temperature": 0.0}
        return description


class _NoParams(FakeGenerator):
    def describe(self) -> dict[str, Any]:
        return {"adapter": "fake", "model": "fake"}


@pytest.mark.parametrize(
    ("generator", "message"),
    [(_NoSeed(), "seed"), (_NoParams(), "params")],
)
def test_generator_without_fixed_sampling_is_rejected(
    dataset: Dataset, generator: FakeGenerator, message: str
) -> None:
    with pytest.raises(AnswerError, match=message):
        run(dataset, generator)
    assert generator.calls == []  # 一題都還沒問就拒絕


def test_invalid_config_is_rejected() -> None:
    with pytest.raises(AnswerError, match="查詢版本"):
        AnswerConfig(variants=("nope",))
    with pytest.raises(AnswerError, match="查詢版本"):
        AnswerConfig(variants=())
    with pytest.raises(AnswerError, match="statuses"):
        AnswerConfig(statuses=("done",))


# --- 單題失敗、拿不到的數字 ---


def test_generation_error_is_recorded_and_run_continues(dataset: Dataset) -> None:
    def reply(question: str, _contexts: Any) -> str:
        if question == dataset.select()[1].question_clear:
            raise GenerationError("假的連線失敗")
        return "ok"

    report = run(dataset, FakeGenerator(reply=reply))
    assert ids(report) == DEV_READY
    failed = report["results"][1]
    assert failed["error"] == "假的連線失敗"
    assert failed["answer"] is None
    assert failed["latency_s"] is None
    assert report["summary"]["answers"] == 3
    assert report["summary"]["errors"] == 1
    assert report["summary"]["completion_tokens"] == 3


class _NoTokens(FakeGenerator):
    """拿不到 token 數、而且回答被截斷的生成器。"""

    def generate(self, question: str, contexts: Any = ()) -> Answer:
        return Answer(
            text="x",
            citations=(),
            usage=Usage(prompt_tokens=None, completion_tokens=None, latency_s=1.5),
            finish_reason="length",
        )


def test_missing_token_counts_are_not_summed_as_zero(dataset: Dataset) -> None:
    summary = run(dataset, _NoTokens())["summary"]
    assert summary["prompt_tokens"] is None
    assert summary["completion_tokens"] is None
    assert summary["truncated"] == 4
    assert summary["latency_s"] == {
        "total": 6.0,
        "mean": 1.5,
        "median": 1.5,
        "max": 1.5,
    }


def test_no_matching_questions_gives_empty_result(dataset: Dataset) -> None:
    report = run(dataset, statuses=("retired",), split="test")
    assert report["results"] == []
    assert report["summary"]["questions"] == 0
    assert report["summary"]["latency_s"]["mean"] is None
    assert report["summary"]["prompt_tokens"] is None


# --- 指令列 ---


def test_cli_writes_json_with_fake_adapter(tmp_path, capsys) -> None:
    out = tmp_path / "answers.json"
    code = main(["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out)])
    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert ids(report) == DEV_READY
    assert report["sampling"] == {"temperature": 0.0, "seed": 0}
    assert report["dataset"]["version"] == "0.1.0"
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "temperature 0.0，seed 0" in captured.err
    assert "題數：4，回答 4，失敗 0" in captured.err


def test_cli_default_out_is_under_data_answers(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["answer", str(EXAMPLE), "--adapter", "fake"]) == 0
    files = list((tmp_path / "data" / "answers").iterdir())
    assert len(files) == 1
    report = json.loads(files[0].read_text(encoding="utf-8"))
    assert files[0].name == default_out_name(report)
    assert files[0].name == (
        f"v0-closed-book_example-0.1.0_dev_{report['config_hash'][:12]}.json"
    )


def test_cli_overrides_generator_config_file(tmp_path) -> None:
    config = tmp_path / "generator.json"
    config.write_text(
        json.dumps({"adapter": "fake", "model": "from-file", "seed": 3}),
        encoding="utf-8",
    )
    out = tmp_path / "a.json"
    base = [
        "answer",
        str(EXAMPLE),
        "--generator-config",
        str(config),
        "--out",
        str(out),
    ]

    assert main(base) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["model"] == "from-file"
    assert report["sampling"] == {"temperature": 0.0, "seed": 3}

    assert main([*base, "--seed", "9", "--temperature", "0.5", "--model", "cli"]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["model"] == "cli"
    assert report["sampling"] == {"temperature": 0.5, "seed": 9}


def test_cli_split_variant_and_status_options(tmp_path, capsys) -> None:
    out = tmp_path / "a.json"
    args = ["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out)]
    assert main([*args, "--split", "test"]) == 0
    assert "test split" in capsys.readouterr().err
    assert ids(json.loads(out.read_text(encoding="utf-8"))) == ["example-008"]

    assert main([*args, "--status", "draft", "--variant", "vague"]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert ids(report) == DEV_DRAFT
    assert {item["variant"] for item in report["results"]} == {"vague"}


@pytest.mark.parametrize(
    "extra",
    [
        ["--adapter", "nope"],
        ["--adapter", "fake", "--generator-config", "不存在.json"],
    ],
)
def test_cli_usage_errors_exit_with_2(tmp_path, capsys, extra: list[str]) -> None:
    out = tmp_path / "a.json"
    assert main(["answer", str(EXAMPLE), "--out", str(out), *extra]) == 2
    assert "無法作答" in capsys.readouterr().err
    assert not out.exists()


def test_cli_bad_generator_config_exits_with_2(tmp_path, capsys) -> None:
    config = tmp_path / "generator.json"
    config.write_text("[1, 2]", encoding="utf-8")
    code = main(["answer", str(EXAMPLE), "--generator-config", str(config)])
    assert code == 2
    assert "JSON 物件" in capsys.readouterr().err


def test_cli_generation_failure_exits_with_1(tmp_path, capsys) -> None:
    """推論服務連不上：每題記下錯誤，輸出照寫，結束碼 1。"""
    config = tmp_path / "generator.json"
    # 連到本機一個沒有服務的 port，立刻被拒絕
    config.write_text(
        json.dumps({"adapter": "ollama", "host": "http://127.0.0.1:9", "timeout": 2}),
        encoding="utf-8",
    )
    out = tmp_path / "a.json"
    code = main(
        ["answer", str(EXAMPLE), "--generator-config", str(config), "--out", str(out)]
    )
    assert code == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["summary"]["errors"] == 4
    assert report["sampling"] == {"temperature": 0.0, "seed": 0}
    assert "失敗 example-001（clear）" in capsys.readouterr().err


# --- T29：簡易生成（檢索前 k 名） ---

LEXICAL = "tests.eval_harness.retrievers:lexical"
PROVIDER = "tests.eval_harness.fakes:provider"


def top_k_config(k: int = 3, **config: Any) -> dict[str, Any]:
    return {
        "contexts": "top-k",
        "retriever": LEXICAL,
        "top_k": k,
        "text_layers": PROVIDER,
        **config,
    }


def run_top_k(
    dataset: Dataset, generator: Any = None, k: int = 3, retrieve: Any = None
) -> dict[str, Any]:
    return run_answers(
        dataset,
        generator or FakeGenerator(),
        AnswerConfig(**top_k_config(k)),
        retrieve=retrieve or retrievers.lexical,
        text_layers=fakes.provider,
        now=lambda: FIXED_NOW,
        # 檢索耗時是牆鐘時間，固定下來才能比較兩次的輸出（T41）
        timer=lambda: 0.0,
    )


def run_oracle(
    dataset: Dataset, generator: Any = None, text_layers: Any = None, **config: Any
) -> dict[str, Any]:
    return run_answers(
        dataset,
        generator or FakeGenerator(),
        AnswerConfig(contexts="oracle", text_layers=PROVIDER, **config),
        text_layers=text_layers or fakes.provider,
        now=lambda: FIXED_NOW,
    )


def layer_text(doc: str, start: int, end: int) -> str:
    return fakes.LAYERS[doc].text[start:end]


@pytest.mark.parametrize("k", [1, 2, 3])
def test_top_k_puts_at_most_k_passages_in_prompt(dataset: Dataset, k: int) -> None:
    generator = FakeGenerator()
    report = run_top_k(dataset, generator, k=k)
    assert ids(report) == DEV_READY
    assert report["system"] == "top-k"
    # 假檢索器每題都回傳 k 段以上，所以剛好 k 段
    assert all(len(contexts) == k for _, contexts in generator.calls)
    for item, (question, contexts) in zip(
        report["results"], generator.calls, strict=True
    ):
        expected = retrievers.lexical(question)[:k]
        # 記錄的段落：依排名、文件 ID、範圍、token 數，與檢索器的前 k 名相同
        assert [
            (c["marker"], c["rank"], c["doc"], c["spans"], c["tokens"])
            for c in item["contexts"]
        ] == [
            (n, r["rank"], r["doc"], r["spans"], r["tokens"])
            for n, r in enumerate(expected, start=1)
        ]
        assert all(c["evidence"] is None for c in item["contexts"])
        # 放進 prompt 的就是那幾個範圍的原文
        assert [(c.doc, c.start, c.end) for c in contexts] == [
            (r["doc"], *r["spans"][0]) for r in expected
        ]
        assert [c.text for c in contexts] == [
            layer_text(r["doc"], *r["spans"][0]) for r in expected
        ]
        # 假 adapter 依序引用每一段
        assert item["citations"] == list(range(1, k + 1))


def test_top_k_with_fewer_results_than_k(dataset: Dataset) -> None:
    """檢索器回傳的結果比 k 少時，有幾段放幾段，不補。"""
    generator = FakeGenerator()
    report = run_top_k(
        dataset, generator, k=3, retrieve=lambda q: retrievers.lexical(q, limit=2)
    )
    assert all(len(contexts) == 2 for _, contexts in generator.calls)
    assert all(len(item["contexts"]) == 2 for item in report["results"])


def test_top_k_retrieves_with_each_variant_text(dataset: Dataset) -> None:
    queries: list[str] = []

    def retrieve(query: str) -> list[dict[str, Any]]:
        queries.append(query)
        return retrievers.lexical(query)

    run_answers(
        dataset,
        FakeGenerator(),
        AnswerConfig(**top_k_config(variants=("clear", "vague"))),
        retrieve=retrieve,
        text_layers=fakes.provider,
    )
    expected = []
    for question in dataset.select():
        expected += [question.question_clear, question.question_vague]
    assert queries == expected


def test_top_k_config_hash_depends_on_retrieval_settings(dataset: Dataset) -> None:
    base = run_top_k(dataset)
    assert base["config"]["contexts"] == {
        "mode": "top-k",
        "retriever": LEXICAL,
        "retriever_params": {},
        "k": 3,
        "text_layers": PROVIDER,
    }
    assert run_top_k(dataset)["config_hash"] == base["config_hash"]
    assert run_top_k(dataset, k=2)["config_hash"] != base["config_hash"]
    assert run(dataset)["config_hash"] != base["config_hash"]


def test_top_k_rerun_gives_same_output(dataset: Dataset) -> None:
    assert run_top_k(dataset) == run_top_k(dataset)


def test_top_k_output_has_no_passage_text(dataset: Dataset) -> None:
    """輸出只記位置，不記原文（原文由文字層重現）。"""
    dumped = json.dumps(run_top_k(dataset), ensure_ascii=False)
    for _, _, _, text in retrievers.CHUNKS:
        assert text not in dumped


def test_top_k_bad_retriever_results_are_rejected(dataset: Dataset) -> None:
    with pytest.raises(AnswerError, match="檢索結果格式不對"):
        run_top_k(dataset, retrieve=retrievers.broken)


def test_top_k_missing_text_layer_is_rejected(dataset: Dataset) -> None:
    def only_card_layer(doc: str) -> TextLayer | None:
        return fakes.LAYERS[doc] if "cards" in doc else None

    with pytest.raises(AnswerError, match="取不到文件"):
        run_answers(
            dataset,
            FakeGenerator(),
            AnswerConfig(**top_k_config()),
            retrieve=retrievers.lexical,
            text_layers=only_card_layer,
        )


# --- T29：正確段落對照組（oracle） ---


def test_oracle_puts_primary_positions_of_required_passages(dataset: Dataset) -> None:
    generator = FakeGenerator()
    report = run_oracle(dataset, generator)
    assert ids(report) == DEV_READY
    assert report["system"] == "oracle-passages"
    assert report["summary"]["excluded"] == []
    for question, item, (_, contexts) in zip(
        dataset.select(), report["results"], generator.calls, strict=True
    ):
        primaries = [passage.primary for passage in question.evidence]
        assert primaries  # ready 的 dev 題都有必要段落
        # 記錄的段落：依評測集順序，就是每個必要段落的主要位置（不是替代位置）
        assert [
            (c["marker"], c["evidence"], c["doc"], c["spans"]) for c in item["contexts"]
        ] == [
            (n, n, p.doc, [[p.start, p.end]]) for n, p in enumerate(primaries, start=1)
        ]
        assert all(c["rank"] is None for c in item["contexts"])
        # 放進 prompt 的是主要位置的原文
        assert [(c.doc, c.start, c.end, c.text) for c in contexts] == [
            (p.doc, p.start, p.end, layer_text(p.doc, p.start, p.end))
            for p in primaries
        ]


def test_oracle_two_passages_in_evidence_order(dataset: Dataset) -> None:
    item = next(i for i in run_oracle(dataset)["results"] if i["id"] == "example-003")
    assert [(c["doc"], c["spans"]) for c in item["contexts"]] == [
        (DOC_2ND, [[273, 315]]),
        (DOC_2ND, [[325, 399]]),
    ]


def test_oracle_excludes_questions_without_usable_passages(dataset: Dataset) -> None:
    """無答案題與位置沒有範圍的 draft 題不作答，列在 summary.excluded。"""
    generator = FakeGenerator()
    report = run_oracle(dataset, generator, statuses=("ready", "draft"))
    assert report["summary"]["excluded"] == [
        {"id": "example-002", "reason": "unanswerable"},
        {"id": "example-005", "reason": "no-range"},
    ]
    assert sorted(ids(report)) == sorted(DEV_READY)
    assert len(generator.calls) == len(DEV_READY)
    assert all(contexts for _, contexts in generator.calls)


def test_oracle_rejects_text_layer_that_does_not_match_check(dataset: Dataset) -> None:
    def shifted(doc: str) -> TextLayer | None:
        layer = fakes.LAYERS.get(doc)
        if layer is None:
            return None
        return TextLayer(doc=doc, text="x" + layer.text, pages=None)

    generator = FakeGenerator()
    with pytest.raises(AnswerError, match="check 與文字層不符"):
        run_oracle(dataset, generator, text_layers=shifted)


def test_oracle_rerun_and_hash(dataset: Dataset) -> None:
    report = run_oracle(dataset)
    assert report == run_oracle(dataset)
    assert report["config"]["contexts"] == {"mode": "oracle", "text_layers": PROVIDER}
    assert report["config_hash"] not in {
        run(dataset)["config_hash"],
        run_top_k(dataset)["config_hash"],
    }


def test_oracle_output_has_no_reference_answer(dataset: Dataset) -> None:
    dumped = json.dumps(run_oracle(dataset), ensure_ascii=False)
    for question in dataset.select():
        assert question.answer not in dumped
        for point in question.key_points:
            assert point not in dumped


# --- T29：設定檢查與 v0 不變 ---


def test_closed_book_has_no_contexts_and_unchanged_settings(dataset: Dataset) -> None:
    report = run(dataset)
    assert all(item["contexts"] == [] for item in report["results"])
    assert all(item["citations"] == [] for item in report["results"])
    assert "contexts" not in report["config"]
    assert report["summary"]["excluded"] == []


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"contexts": "nope"}, "參考文字來源"),
        ({"contexts": "top-k", "top_k": 3, "text_layers": PROVIDER}, "檢索器"),
        ({"contexts": "top-k", "retriever": LEXICAL, "text_layers": PROVIDER}, "k"),
        (top_k_config(k=0), "正整數"),
        ({"contexts": "top-k", "retriever": LEXICAL, "top_k": 3}, "文字層"),
        ({"contexts": "oracle"}, "文字層"),
        ({"contexts": "oracle", "text_layers": PROVIDER, "top_k": 3}, "top_k"),
        ({"retriever": LEXICAL}, "retriever"),
        ({"text_layers": PROVIDER}, "text_layers"),
    ],
)
def test_invalid_context_config_is_rejected(
    config: dict[str, Any], message: str
) -> None:
    with pytest.raises(AnswerError, match=message):
        AnswerConfig(**config)


def test_run_requires_retriever_and_text_layers(dataset: Dataset) -> None:
    with pytest.raises(AnswerError, match="檢索器"):
        run_answers(dataset, FakeGenerator(), AnswerConfig(**top_k_config()))
    with pytest.raises(AnswerError, match="文字層"):
        run_answers(
            dataset,
            FakeGenerator(),
            AnswerConfig(contexts="oracle", text_layers=PROVIDER),
        )


# --- T29：指令列 ---

TOP_K_ARGS = ["--retriever", LEXICAL, "--top-k", "3", "--text-layers", PROVIDER]
ORACLE_ARGS = ["--oracle", "--text-layers", PROVIDER]


def test_cli_top_k_and_oracle(tmp_path, capsys) -> None:
    out = tmp_path / "a.json"
    base = ["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out)]

    assert main([*base, *TOP_K_ARGS]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["system"] == "top-k"
    assert all(1 <= len(i["contexts"]) <= 3 for i in report["results"])
    assert "前 3 名" in capsys.readouterr().err

    assert main([*base, *ORACLE_ARGS]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["system"] == "oracle-passages"
    assert "正確段落對照組" in capsys.readouterr().err


def test_cli_retriever_params_are_passed_and_hashed(tmp_path) -> None:
    out = tmp_path / "a.json"
    base = ["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out)]
    assert main([*base, *TOP_K_ARGS, "--retriever-params", '{"limit": 1}']) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["config"]["contexts"]["retriever_params"] == {"limit": 1}
    assert all(len(i["contexts"]) == 1 for i in report["results"])


def test_cli_default_out_name_for_top_k(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["answer", str(EXAMPLE), "--adapter", "fake", *TOP_K_ARGS]) == 0
    files = list((tmp_path / "data" / "answers").iterdir())
    assert len(files) == 1
    assert files[0].name.startswith("top-k_example-0.1.0_dev_")


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--retriever", LEXICAL, "--text-layers", PROVIDER], "--top-k"),
        (["--retriever", LEXICAL, "--top-k", "3"], "--text-layers"),
        (["--oracle"], "--text-layers"),
        (["--top-k", "3"], "--top-k"),
        (["--text-layers", PROVIDER], "--text-layers"),
        (["--oracle", "--text-layers", PROVIDER, "--top-k", "3"], "--top-k"),
        ([*ORACLE_ARGS, "--retriever-params", "{}x"], "--retriever-params"),
        ([*TOP_K_ARGS, "--retriever-params", "[1]"], "JSON 物件"),
        (
            ["--retriever", "nope:nope", "--top-k", "3", "--text-layers", PROVIDER],
            "載入",
        ),
    ],
)
def test_cli_context_usage_errors_exit_with_2(
    tmp_path, capsys, extra: list[str], message: str
) -> None:
    out = tmp_path / "a.json"
    code = main(
        ["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out), *extra]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "無法作答" in err
    assert message in err
    assert not out.exists()


def test_cli_retriever_and_oracle_are_exclusive(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["answer", str(EXAMPLE), "--adapter", "fake", *TOP_K_ARGS, "--oracle"])
    assert exc.value.code == 2


# --- T46：作答途中中止時保留已完成題目的輸出 ---


@pytest.fixture
def flaky() -> Flaky:
    FLAKY.calls = 0
    return FLAKY


class LayerSwitch:
    """第一題作答之後，文字層換成 `after`：模擬作答途中取不到文字層、或文字層換了版本。"""

    def __init__(self, after: Any) -> None:
        self.after = after
        self.answered = False
        self.generator = FakeGenerator(self._reply)

    def _reply(self, question: str, contexts: Any) -> str:
        self.answered = True
        return "Fake answer [1]."

    def provider(self, doc: str) -> TextLayer | None:
        return self.after(doc) if self.answered else fakes.provider(doc)


def aborted_report(call: Any) -> dict[str, Any]:
    with pytest.raises(AnswerAborted) as exc:
        call()
    report = exc.value.report
    # 寫得成 JSON；格式字串不升版
    json.dumps(report, ensure_ascii=False)
    assert report["format"] == ANSWER_FORMAT
    assert str(exc.value) == report["aborted"]["reason"]
    return report


def assert_only_first_completed(report: dict[str, Any]) -> None:
    assert ids(report) == ["example-001"]
    assert sorted(report["aborted"]) == ["id", "reason", "variant"]
    assert report["aborted"]["id"] == "example-003"
    assert report["aborted"]["variant"] == "clear"
    summary = report["summary"]
    # questions 維持選到的總題數；其餘只統計已完成的題目
    assert summary["questions"] == len(DEV_READY)
    assert (summary["answers"], summary["errors"]) == (1, 0)
    assert summary["prompt_tokens"] == report["results"][0]["prompt_tokens"] > 0


def test_aborted_bad_retriever_results_keep_completed(
    dataset: Dataset, flaky: Flaky
) -> None:
    generator = FakeGenerator()
    report = aborted_report(lambda: run_top_k(dataset, generator, retrieve=flaky))
    assert_only_first_completed(report)
    assert "檢索結果格式不對" in report["aborted"]["reason"]
    # 中止的那一題沒有送出請求
    assert len(generator.calls) == 1


def test_aborted_top_k_missing_text_layer_keeps_completed(dataset: Dataset) -> None:
    switch = LayerSwitch(lambda doc: None)
    report = aborted_report(
        lambda: run_answers(
            dataset,
            switch.generator,
            AnswerConfig(**top_k_config()),
            retrieve=retrievers.lexical,
            text_layers=switch.provider,
            now=lambda: FIXED_NOW,
        )
    )
    assert_only_first_completed(report)
    assert "取不到文件" in report["aborted"]["reason"]
    assert len(switch.generator.calls) == 1


def _shifted(doc: str) -> TextLayer | None:
    layer = fakes.LAYERS.get(doc)
    return None if layer is None else TextLayer(doc=doc, text="x" + layer.text)


def _short(doc: str) -> TextLayer | None:
    layer = fakes.LAYERS.get(doc)
    return None if layer is None else TextLayer(doc=doc, text=layer.text[:300])


@pytest.mark.parametrize(
    ("after", "message"),
    [
        (lambda doc: None, "取不到文件"),
        (_short, "範圍超出文字層長度"),
        (_shifted, "check 與文字層不符"),
    ],
    ids=["missing-layer", "out-of-range", "check-mismatch"],
)
def test_aborted_oracle_text_layer_mismatch_keeps_completed(
    dataset: Dataset, after: Any, message: str
) -> None:
    switch = LayerSwitch(after)
    report = aborted_report(
        lambda: run_oracle(dataset, switch.generator, text_layers=switch.provider)
    )
    assert_only_first_completed(report)
    assert message in report["aborted"]["reason"]
    assert len(switch.generator.calls) == 1


def test_aborted_records_the_variant_being_answered(
    dataset: Dataset, flaky: Flaky
) -> None:
    """同一題的前一個查詢版本已經作答，照樣留在 results。"""
    report = aborted_report(
        lambda: run_answers(
            dataset,
            FakeGenerator(),
            AnswerConfig(**top_k_config(variants=("clear", "vague"))),
            retrieve=flaky,
            text_layers=fakes.provider,
            now=lambda: FIXED_NOW,
        )
    )
    assert [(r["id"], r["variant"]) for r in report["results"]] == [
        ("example-001", "clear")
    ]
    assert report["aborted"]["id"] == "example-001"
    assert report["aborted"]["variant"] == "vague"


def test_aborted_is_none_when_run_completes(dataset: Dataset) -> None:
    assert run(dataset)["aborted"] is None
    assert run_top_k(dataset)["aborted"] is None
    assert run_oracle(dataset)["aborted"] is None


def test_aborted_on_first_question_has_no_results(dataset: Dataset) -> None:
    report = aborted_report(lambda: run_top_k(dataset, retrieve=Flaky(bad_call=1)))
    assert report["results"] == []
    assert report["aborted"]["id"] == "example-001"
    summary = report["summary"]
    assert (summary["questions"], summary["answers"]) == (len(DEV_READY), 0)
    assert summary["prompt_tokens"] is None


def test_cli_answer_aborted_writes_completed_and_exits_2(
    tmp_path, capsys, flaky: Flaky
) -> None:
    out = tmp_path / "a.json"
    args = ["--retriever", FLAKY_SPEC, "--top-k", "3", "--text-layers", PROVIDER]
    code = main(["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out), *args])
    assert code == 2
    report = json.loads(out.read_text(encoding="utf-8"))
    assert ids(report) == ["example-001"]
    assert report["aborted"]["id"] == "example-003"
    err = capsys.readouterr().err
    assert "作答中止於 example-003（clear）" in err
    assert "無法作答" not in err


def test_cli_e2e_aborted_writes_answers_but_no_report(
    tmp_path, capsys, flaky: Flaky
) -> None:
    out = tmp_path / "a.json"
    e2e = tmp_path / "e2e.json"
    args = ["--retriever", FLAKY_SPEC, "--top-k", "3", "--text-layers", PROVIDER]
    code = main(
        [
            "e2e",
            str(EXAMPLE),
            "--adapter",
            "fake",
            "--out",
            str(out),
            "--report",
            str(e2e),
            *args,
        ]
    )
    assert code == 2
    assert json.loads(out.read_text(encoding="utf-8"))["aborted"]["id"] == "example-003"
    assert not e2e.exists()
    assert "不做引用計分" in capsys.readouterr().err


def test_cli_cite_and_summarize_reject_aborted_output(
    tmp_path, capsys, flaky: Flaky
) -> None:
    out = tmp_path / "a.json"
    args = ["--retriever", FLAKY_SPEC, "--top-k", "3", "--text-layers", PROVIDER]
    assert (
        main(["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out), *args])
        == 2
    )
    capsys.readouterr()

    assert main(["cite", str(EXAMPLE), str(out)]) == 2
    err = capsys.readouterr().err
    assert "無法計分" in err and "中止於 example-003" in err

    assert main(["summarize", str(out)]) == 2
    err = capsys.readouterr().err
    assert "無法彙總" in err and "中止於 example-003" in err


def test_cli_accepts_old_output_without_aborted(tmp_path) -> None:
    """T46 之前的輸出沒有 aborted 欄位，當成正常跑完。"""
    out = tmp_path / "a.json"
    base = ["answer", str(EXAMPLE), "--adapter", "fake", "--out", str(out)]
    assert main([*base, *TOP_K_ARGS]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    del report["aborted"]
    out.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    assert main(["cite", str(EXAMPLE), str(out)]) == 0
    assert main(["summarize", str(out)]) == 0
