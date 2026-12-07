"""T40 的 agent 組：`rules_lawyer.generation.agent` 的 tool use 迴圈、
`eval/harness/agent_runs.py` 的 runner、`summary.py` 的彙總，以及 CLI 的 `agent`、`summarize`。

模型一律用假的 Anthropic client（`FakeMessagesClient`，或本檔自己寫的會丟錯的 client），
評測集用 fixtures 的假資料，檢索器與文字層用 tests/eval_harness 的假檢索器與假文字層。
不連網路、不需要 ANTHROPIC_API_KEY、GPU 與 pgvector。
"""

import datetime as dt
import json
import time
from typing import Any

import anthropic
import httpx2
import pytest

from eval.harness import AnswerConfig, Dataset, load_dataset, run_answers
from eval.harness.agent_runs import AGENT_FORMAT, AgentRunConfig, run_agent
from eval.harness.answer import AnswerAborted, AnswerError, default_out_name
from eval.harness.cli import main
from eval.harness.summary import SummaryError, summarize_run
from rules_lawyer.generation import (
    AnthropicAgent,
    FakeGenerator,
    FakeMessagesClient,
    create_agent,
)
from rules_lawyer.generation.agent import (
    FINISH_TOOL_LIMIT,
    LIMIT_MESSAGE,
    TOOL_NAME,
)
from rules_lawyer.generation.fake import FAKE_OUTPUT_TOKENS, FAKE_THINKING_TOKENS

from . import fakes, retrievers
from .support import EXAMPLE, FLAKY, FLAKY_SPEC, Flaky

DEV_READY = ["example-001", "example-003", "example-004", "example-006"]
FIXED_NOW = dt.datetime(2026, 11, 30, 12, 0, 0, tzinfo=dt.UTC)
RETRIEVER = "tests.eval_harness.retrievers:lexical"
TEXT_LAYERS = "tests.eval_harness.fakes:provider"

SEARCH_THEN_ANSWER = [{"search": ["{question}"]}, {"text": "Fake answer [1]."}]
NO_SEARCH = [{"text": "Answered from memory."}]
ALWAYS_SEARCH = [{"search": ["sprint move"]}]


@pytest.fixture
def dataset() -> Dataset:
    return load_dataset(EXAMPLE)


def make_agent(
    script: list[dict[str, Any]] | None = None, **options: Any
) -> tuple[AnthropicAgent, FakeMessagesClient]:
    client = FakeMessagesClient(script or SEARCH_THEN_ANSWER)
    return AnthropicAgent("fake-model", client=client, **options), client


def run(
    dataset: Dataset,
    agent: Any,
    *,
    retrieve: Any = retrievers.lexical,
    top_k: int = 3,
    **config: Any,
) -> dict[str, Any]:
    return run_agent(
        dataset,
        agent,
        AgentRunConfig(
            retriever=RETRIEVER, text_layers=TEXT_LAYERS, top_k=top_k, **config
        ),
        retrieve=retrieve,
        text_layers=fakes.provider,
        now=lambda: FIXED_NOW,
    )


def ids(report: dict[str, Any]) -> list[str]:
    return [item["id"] for item in report["results"]]


# --- 檢索軌跡：每次呼叫的查詢字串與回傳的 doc、spans ---


def test_trace_records_query_and_returned_doc_and_spans(dataset: Dataset) -> None:
    script = [{"search": ["sprint move", "strike order"]}, {"text": "Done [1][4]."}]
    agent, _ = make_agent(script)
    report = run(dataset, agent, top_k=3)
    result = report["results"][0]

    trace = result["retrieval_trace"]
    assert [call["query"] for call in trace] == ["sprint move", "strike order"]
    assert all(call["executed"] and call["error"] is None for call in trace)
    for call in trace:
        expected = retrievers.lexical(call["query"])[:3]
        assert [(r["doc"], r["spans"]) for r in call["results"]] == [
            (e["doc"], e["spans"]) for e in expected
        ]
        assert [r["rank"] for r in call["results"]] == [1, 2, 3]
        assert call["latency_s"] is not None
    assert result["retrieval_calls"] == 2
    assert result["tool_calls"] == 2
    assert result["tool_limit_reached"] is False


def test_contexts_are_unique_passages_numbered_by_first_retrieval(
    dataset: Dataset,
) -> None:
    # 同一個查詢查兩次：第二次回傳的段落沿用第一次的編號，contexts 不重複
    script = [{"search": ["sprint move"]}, {"search": ["sprint move"]}, {"text": "[2]"}]
    agent, client = make_agent(script)
    result = run(dataset, agent, top_k=3)["results"][0]

    first, second = result["retrieval_trace"]
    assert [r["marker"] for r in first["results"]] == [1, 2, 3]
    assert [r["marker"] for r in second["results"]] == [1, 2, 3]
    assert [c["marker"] for c in result["contexts"]] == [1, 2, 3]
    assert {c["call"] for c in result["contexts"]} == {1}
    assert result["citations"] == [2]
    # 第二次的 tool_result 用同樣的編號
    tool_result = client.requests[2]["messages"][-1]["content"][0]
    assert tool_result["content"].startswith("[1] ")


def test_output_has_no_passage_text(dataset: Dataset) -> None:
    agent, _ = make_agent()
    text = json.dumps(run(dataset, agent), ensure_ascii=False)
    layer = fakes.LAYERS[fakes.DOC_2ND].text
    assert "Speed plus 3 inches" in layer
    assert "Speed plus 3 inches" not in text


# --- 模型一次都不呼叫工具 ---


def test_no_tool_call_means_zero_retrievals(dataset: Dataset) -> None:
    agent, client = make_agent(NO_SEARCH)
    report = run(dataset, agent)
    for result in report["results"]:
        assert result["retrieval_calls"] == 0
        assert result["tool_calls"] == 0
        assert result["retrieval_trace"] == []
        assert result["contexts"] == []
        assert result["citations"] == []
        assert result["retrieval_latency_s"] == 0
        assert len(result["turns"]) == 1
        assert result["answer"] == "Answered from memory."
        assert result["finish_reason"] == "stop"
    summary = report["summary"]
    assert summary["retrieval_calls"] == {
        "total": 0,
        "mean": 0.0,
        "max": 0,
        "zero": 4,
    }
    # 每題只有一次模型請求
    assert len(client.requests) == 4


# --- 工具呼叫上限 ---


def test_tool_limit_refuses_extra_calls_and_stops_if_model_keeps_asking(
    dataset: Dataset,
) -> None:
    agent, client = make_agent(ALWAYS_SEARCH, max_tool_calls=2)
    report = run(dataset, agent)
    result = report["results"][0]

    trace = result["retrieval_trace"]
    assert [(c["executed"], c["error"]) for c in trace] == [
        (True, None),
        (True, None),
        (False, "limit"),
    ]
    assert trace[2]["results"] == [] and trace[2]["latency_s"] is None
    assert result["retrieval_calls"] == 2
    assert result["tool_calls"] == 3
    assert result["tool_limit_reached"] is True
    # 第 3 回合被拒，第 4 回合仍要求工具 → 結束
    assert [t["stop_reason"] for t in result["turns"]] == ["tool_use"] * 4
    assert result["finish_reason"] == FINISH_TOOL_LIMIT
    assert result["error"] is None
    # 被拒的呼叫以 is_error 的 tool_result 告知模型
    refused = client.requests[3]["messages"][-1]["content"][0]
    assert refused["is_error"] is True
    assert refused["content"] == LIMIT_MESSAGE.format(limit=2)
    assert report["summary"]["tool_limit_reached"] == 4


def test_tool_limit_then_model_answers(dataset: Dataset) -> None:
    script = [
        {"search": ["sprint move"]},
        {"search": ["strike order", "ties"]},
        {"text": "Final [1]."},
    ]
    agent, _ = make_agent(script, max_tool_calls=2)
    result = run(dataset, agent)["results"][0]

    # 第 2 回合要求兩次，只執行得了一次
    assert [(c["turn"], c["executed"]) for c in result["retrieval_trace"]] == [
        (1, True),
        (2, True),
        (2, False),
    ]
    assert result["tool_limit_reached"] is True
    assert result["finish_reason"] == "stop"
    assert result["answer"] == "Final [1]."
    assert result["retrieval_calls"] == 2


def test_reaching_limit_without_extra_calls_is_not_flagged(dataset: Dataset) -> None:
    script = [{"search": ["a"]}, {"search": ["b"]}, {"text": "ok"}]
    agent, _ = make_agent(script, max_tool_calls=2)
    result = run(dataset, agent)["results"][0]
    assert result["retrieval_calls"] == 2
    assert result["tool_limit_reached"] is False


def test_max_tool_calls_is_in_config_hash(dataset: Dataset) -> None:
    a, _ = make_agent(max_tool_calls=5)
    b, _ = make_agent(max_tool_calls=3)
    ra, rb = run(dataset, a), run(dataset, b)
    assert ra["generator"]["params"]["max_tool_calls"] == 5
    assert ra["config_hash"] != rb["config_hash"]


# --- token 是各回合加總；模型延遲與檢索耗時分開記 ---


def test_tokens_are_summed_over_turns(dataset: Dataset) -> None:
    script = [{"search": ["a"]}, {"search": ["b"]}, {"text": "done"}]
    agent, _ = make_agent(script)
    report = run(dataset, agent)
    result = report["results"][0]

    turns = result["turns"]
    assert len(turns) == 3
    # 假 client：input 是 100 + 10 × 訊息數（1、3、5 則）
    assert [t["prompt_tokens"] for t in turns] == [110, 130, 150]
    assert result["prompt_tokens"] == 110 + 130 + 150
    assert result["completion_tokens"] == 3 * FAKE_OUTPUT_TOKENS
    assert result["usage_detail"]["thinking_tokens"] == 3 * FAKE_THINKING_TOKENS
    assert result["usage_detail"]["turns"] == 3
    summary = report["summary"]
    assert summary["prompt_tokens"] == 4 * 390
    assert summary["completion_tokens"] == 4 * 3 * FAKE_OUTPUT_TOKENS


def test_model_latency_and_retrieval_latency_are_separate(dataset: Dataset) -> None:
    def slow(query: str) -> list[dict[str, Any]]:
        time.sleep(0.02)
        return retrievers.lexical(query)

    agent, _ = make_agent()
    result = run(dataset, agent, retrieve=slow)["results"][0]
    assert result["latency_s"] == pytest.approx(
        sum(t["latency_s"] for t in result["turns"])
    )
    assert result["retrieval_latency_s"] == pytest.approx(
        sum(c["latency_s"] for c in result["retrieval_trace"])
    )
    assert result["retrieval_latency_s"] >= 0.02
    assert result["latency_s"] < 0.02


# --- 請求的內容 ---


def test_request_settings_follow_t37_and_auto_tool_choice(dataset: Dataset) -> None:
    agent, client = make_agent(effort="high", max_tokens=16000)
    run(dataset, agent)
    request = client.requests[0]
    assert request["model"] == "fake-model"
    assert request["max_tokens"] == 16000
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "high"}
    assert request["tool_choice"] == {"type": "auto"}
    assert [tool["name"] for tool in request["tools"]] == [TOOL_NAME]
    assert request["tools"][0]["strict"] is True
    for key in ("temperature", "top_p", "top_k", "seed", "fallbacks"):
        assert key not in request
    assert agent.describe()["custom_sampling"] is False


def test_thinking_blocks_are_passed_back_unchanged(dataset: Dataset) -> None:
    agent, client = make_agent()
    run(dataset, agent)
    second = client.requests[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert second[1]["content"][0] == {
        "type": "thinking",
        "thinking": "",
        "signature": "sig-1",
    }
    assert second[1]["content"][1]["type"] == "tool_use"
    assert second[2]["content"][0]["type"] == "tool_result"


def test_parallel_tool_results_go_in_one_message(dataset: Dataset) -> None:
    agent, client = make_agent([{"search": ["a", "b"]}, {"text": "x"}])
    run(dataset, agent)
    results = client.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["toolu_1_1", "toolu_1_2"]


# --- split、停止原因與錯誤 ---


def test_default_runs_only_dev_ready_questions(dataset: Dataset) -> None:
    agent, _ = make_agent()
    report = run(dataset, agent)
    assert ids(report) == DEV_READY
    assert report["dataset"]["split"] == "dev"
    assert report["format"] == AGENT_FORMAT
    assert report["system"] == "agent"


def test_test_split_must_be_explicit(dataset: Dataset) -> None:
    agent, _ = make_agent()
    report = run(dataset, agent, split="test")
    assert ids(report) == ["example-008"]
    assert report["dataset"]["split"] == "test"
    assert report["config"]["split"] == "test"


def test_cli_runs_dev_unless_test_is_given(tmp_path, capsys) -> None:
    base = [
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
    ]
    assert main([*base, "--out", str(tmp_path / "dev.json")]) == 0
    dev = json.loads((tmp_path / "dev.json").read_text(encoding="utf-8"))
    assert ids(dev) == DEV_READY
    assert "test split" not in capsys.readouterr().err

    assert main([*base, "--split", "test", "--out", str(tmp_path / "t.json")]) == 0
    test = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    assert ids(test) == ["example-008"]
    assert "test split" in capsys.readouterr().err


def test_refusal_and_max_tokens_are_answers(dataset: Dataset) -> None:
    refused, _ = make_agent([{"text": "", "stop_reason": "refusal"}])
    result = run(dataset, refused)["results"][0]
    assert result["finish_reason"] == "refusal"
    assert result["error"] is None
    assert result["usage_detail"]["refusal_category"] == "fake"

    cut, _ = make_agent([{"text": "partial", "stop_reason": "max_tokens"}])
    report = run(dataset, cut)
    assert report["results"][0]["finish_reason"] == "length"
    assert report["summary"]["truncated"] == 4


class _FailingClient:
    """第一回合正常（要求檢索），第二回合丟 API 錯誤。"""

    def __init__(self) -> None:
        self.fake = FakeMessagesClient([{"search": ["sprint move"]}])
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        if len(kwargs["messages"]) > 1:
            request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            raise anthropic.APIConnectionError(request=request)
        return self.fake.create(**kwargs)


def test_api_error_is_recorded_with_partial_trace(dataset: Dataset) -> None:
    agent = AnthropicAgent("fake-model", client=_FailingClient())
    report = run(dataset, agent)
    result = report["results"][0]
    assert "APIConnectionError" in result["error"]
    assert result["answer"] is None and result["prompt_tokens"] is None
    assert result["retrieval_calls"] == 1
    assert [c["query"] for c in result["retrieval_trace"]] == ["sprint move"]
    assert len(result["turns"]) == 1
    assert report["summary"]["errors"] == 4
    assert report["summary"]["answers"] == 0


def test_bad_retriever_results_stop_the_run(dataset: Dataset) -> None:
    agent, _ = make_agent()
    with pytest.raises(AnswerError, match="格式不對"):
        run(dataset, agent, retrieve=retrievers.broken)


def test_invalid_config_is_rejected() -> None:
    with pytest.raises(AnswerError):
        AgentRunConfig(retriever=RETRIEVER, text_layers=TEXT_LAYERS, top_k=0)
    with pytest.raises(ValueError):
        create_agent({"adapter": "fake", "temperature": 0})
    with pytest.raises(ValueError):
        create_agent({"adapter": "ollama"})
    with pytest.raises(ValueError):
        AnthropicAgent(max_tool_calls=0)


def test_cli_sampling_in_config_exits_with_2(tmp_path, capsys) -> None:
    config = tmp_path / "agent.json"
    config.write_text('{"adapter": "fake", "seed": 0}', encoding="utf-8")
    code = main(
        [
            "agent",
            str(EXAMPLE),
            "--generator-config",
            str(config),
            "--retriever",
            RETRIEVER,
            "--top-k",
            "3",
            "--text-layers",
            TEXT_LAYERS,
            "--out",
            str(tmp_path / "out.json"),
        ]
    )
    assert code == 2
    assert "不支援自訂取樣" in capsys.readouterr().err


def test_cli_default_out_name(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    args = ["agent", str(EXAMPLE), "--adapter", "fake", "--retriever", RETRIEVER]
    args += ["--top-k", "3", "--text-layers", TEXT_LAYERS]
    assert main(args) == 0
    (path,) = (tmp_path / "data" / "answers").iterdir()
    report = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == default_out_name(report)
    assert path.name.startswith("agent_example-")


# --- 彙總：三組並排 ---


def test_summarize_three_groups(dataset: Dataset, tmp_path, capsys) -> None:
    closed = run_answers(dataset, FakeGenerator(), AnswerConfig())
    fixed = run_answers(
        dataset,
        FakeGenerator(),
        AnswerConfig(
            contexts="top-k",
            retriever=RETRIEVER,
            top_k=3,
            text_layers=TEXT_LAYERS,
        ),
        retrieve=retrievers.lexical,
        text_layers=fakes.provider,
    )
    agent, _ = make_agent([{"search": ["a"]}, {"search": ["b"]}, {"text": "x"}])
    agentic = run(dataset, agent)

    assert summarize_run(closed)["retrieval_calls_mean"] == 0.0
    assert summarize_run(fixed)["retrieval_calls_mean"] == 1.0
    row = summarize_run(agentic, input_price=2, output_price=10)
    assert row["retrieval_calls_mean"] == 2.0
    assert row["retrieval_latency_s"]["mean"] is not None
    assert row["cost_usd"] == pytest.approx(
        (row["prompt_tokens"] * 2 + row["completion_tokens"] * 10) / 1e6
    )
    # T41 起簡易生成也記錄檢索耗時（之前的輸出沒有這個欄位，是 None）
    assert summarize_run(fixed)["retrieval_latency_s"]["mean"] is not None

    paths = []
    for name, report in (("c", closed), ("f", fixed), ("a", agentic)):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        paths.append(str(path))
    capsys.readouterr()
    assert main(["summarize", *paths]) == 0
    captured = capsys.readouterr()
    rows = json.loads(captured.out)
    assert [r["system"] for r in rows] == ["v0-closed-book", "top-k", "agent"]
    assert captured.err.count("\n| ") == 3
    assert main(["summarize", paths[0], "--input-price", "2"]) == 2


# --- T46：作答途中中止時保留已完成題目的輸出 ---


@pytest.fixture
def flaky() -> Flaky:
    FLAKY.calls = 0
    return FLAKY


def test_aborted_agent_keeps_completed_questions(
    dataset: Dataset, flaky: Flaky
) -> None:
    agent, _ = make_agent()
    with pytest.raises(AnswerAborted) as exc:
        run(dataset, agent, retrieve=flaky)
    assert isinstance(exc.value, AnswerError)
    report = exc.value.report
    json.dumps(report, ensure_ascii=False)
    assert report["format"] == AGENT_FORMAT
    assert [r["id"] for r in report["results"]] == ["example-001"]
    assert report["aborted"]["id"] == "example-003"
    assert report["aborted"]["variant"] == "clear"
    assert "格式不對" in report["aborted"]["reason"]
    summary = report["summary"]
    assert summary["questions"] == len(DEV_READY)
    assert (summary["answers"], summary["errors"]) == (1, 0)
    # 中止那一題已送出的回合不記錄：token 只有第一題的
    assert summary["prompt_tokens"] == report["results"][0]["prompt_tokens"] > 0
    assert summary["retrieval_calls"]["total"] == 1


def test_aborted_agent_is_none_when_run_completes(dataset: Dataset) -> None:
    agent, _ = make_agent()
    assert run(dataset, agent)["aborted"] is None


def test_aborted_agent_cli_writes_completed_and_exits_2(
    tmp_path, capsys, flaky: Flaky
) -> None:
    out = tmp_path / "ag.json"
    code = main(
        [
            "agent",
            str(EXAMPLE),
            "--adapter",
            "fake",
            "--retriever",
            FLAKY_SPEC,
            "--top-k",
            "3",
            "--text-layers",
            TEXT_LAYERS,
            "--out",
            str(out),
        ]
    )
    assert code == 2
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["format"] == AGENT_FORMAT
    assert [r["id"] for r in report["results"]] == ["example-001"]
    assert report["aborted"]["id"] == "example-003"
    assert "作答中止於 example-003（clear）" in capsys.readouterr().err


def test_aborted_output_is_rejected_by_summarize_run(
    dataset: Dataset, flaky: Flaky
) -> None:
    agent, _ = make_agent()
    with pytest.raises(AnswerAborted) as exc:
        run(dataset, agent, retrieve=flaky)
    with pytest.raises(SummaryError, match="中止於 example-003"):
        summarize_run(exc.value.report)
    # 沒有 aborted 欄位的舊輸出當成正常跑完
    old = run(dataset, make_agent()[0])
    del old["aborted"]
    assert summarize_run(old)["answers"] == len(DEV_READY)
