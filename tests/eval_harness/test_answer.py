"""answer.py 與 `python -m eval.harness answer`：v0 runner（不檢索直接作答）。

生成器一律用假 adapter（`FakeGenerator`），評測集用 fixtures 的假資料，
不需要 GPU、推論服務，也不讀 eval/dataset/。
"""

import datetime as dt
import hashlib
import json
from typing import Any

import pytest

from eval.harness import AnswerConfig, AnswerError, Dataset, load_dataset, run_answers
from eval.harness.answer import ANSWER_FORMAT, default_out_name
from eval.harness.cli import main
from rules_lawyer.generation import (
    PROMPT_VERSION,
    Answer,
    FakeGenerator,
    GenerationError,
    Usage,
)

from .support import EXAMPLE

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
