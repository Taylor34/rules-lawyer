"""雲端 adapter（`anthropic`）：送出的請求、回應的轉換、錯誤處理，以及 eval harness 的整合。

一律用假的 client（有 `messages.create(**kwargs)` 的物件），不連網路，
不需要 ANTHROPIC_API_KEY。回應用 SDK 的 `Message` 型別組出來，欄位與真的回應相同。
問題與參考文字都是自己撰寫的假資料。
"""

import json
from typing import Any

import anthropic
import pytest
from anthropic.types import Message

from eval.harness import AnswerConfig, AnswerError, load_dataset, run_answers
from eval.harness.answer import check_generator
from eval.harness.cli import main
from rules_lawyer.generation import (
    ADAPTERS,
    PROMPT_VERSION,
    AnthropicGenerator,
    Context,
    GenerationError,
    Generator,
    create_generator,
    supports_custom_sampling,
)
from rules_lawyer.generation.prompt import SYSTEM_PROMPT
from tests.eval_harness.support import EXAMPLE

CTX = (
    Context(id="c1", text="Blue units may hop twice per turn."),
    Context(id="c2", text="Red units never hop."),
)

SAMPLING_KEYS = ("temperature", "top_p", "top_k", "seed")


def message(
    text: str = "Blue units may hop twice [1].",
    *,
    stop_reason: str = "end_turn",
    stop_details: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
    thinking: bool = True,
) -> Message:
    content: list[dict[str, Any]] = []
    if thinking:
        # display 預設是 omitted：thinking 區塊的文字是空的
        content.append({"type": "thinking", "thinking": "", "signature": "sig"})
    if text:
        content.append({"type": "text", "text": text})
    return Message.model_validate(
        {
            "id": "msg_fake",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "stop_details": stop_details,
            "usage": usage
            or {
                "input_tokens": 120,
                "output_tokens": 45,
                "output_tokens_details": {"thinking_tokens": 30},
            },
        }
    )


class FakeMessages:
    def __init__(self, reply: Message | Exception) -> None:
        self.reply = reply
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Message:
        self.calls.append(kwargs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class FakeClient:
    def __init__(self, reply: Message | Exception | None = None) -> None:
        self.messages = FakeMessages(reply if reply is not None else message())


def generator(
    reply: Message | Exception | None = None, **options: Any
) -> tuple[AnthropicGenerator, FakeClient]:
    client = FakeClient(reply)
    return AnthropicGenerator(client=client, **options), client


# ---- 送出的請求 ----


def test_request_has_no_sampling_params():
    gen, client = generator()
    gen.generate("Can blue units hop?", CTX)
    (request,) = client.messages.calls
    for key in SAMPLING_KEYS:
        assert key not in request


def test_request_sends_effort_in_output_config():
    gen, client = generator()
    gen.generate("Can blue units hop?")
    assert client.messages.calls[0]["output_config"] == {"effort": "high"}

    gen, client = generator(effort="medium")
    gen.generate("Can blue units hop?")
    assert client.messages.calls[0]["output_config"] == {"effort": "medium"}


def test_system_prompt_is_top_level_not_in_messages():
    gen, client = generator()
    gen.generate("Can blue units hop?", CTX)
    request = client.messages.calls[0]
    assert request["system"] == SYSTEM_PROMPT
    assert [m["role"] for m in request["messages"]] == ["user"]
    assert "Can blue units hop?" in request["messages"][0]["content"]
    assert "[1] Blue units may hop twice per turn." in request["messages"][0]["content"]


def test_request_defaults_model_max_tokens_and_thinking():
    gen, client = generator()
    gen.generate("Can blue units hop?")
    request = client.messages.calls[0]
    assert request["model"] == "claude-opus-5-5"
    assert request["max_tokens"] == 16000
    assert request["thinking"] == {"type": "adaptive"}
    # 不啟用 fallback，不用 streaming
    assert "fallbacks" not in request and "betas" not in request
    assert "stream" not in request


def test_closed_book_request_uses_closed_book_prompt():
    gen, client = generator(model="claude-sonnet-5-5")
    gen.generate("Can blue units hop?")
    request = client.messages.calls[0]
    assert request["model"] == "claude-sonnet-5-5"
    assert request["messages"][0]["content"].startswith(
        "Answer the question from your own knowledge."
    )


# ---- 回應的轉換 ----


def test_end_turn_answer_usage_and_citations():
    gen, _ = generator()
    answer = gen.generate("Can blue units hop?", CTX)
    assert answer.text == "Blue units may hop twice [1]."
    assert answer.finish_reason == "stop"
    assert [c.marker for c in answer.citations] == [1]
    assert answer.usage.prompt_tokens == 120
    assert answer.usage.completion_tokens == 45
    assert answer.usage.latency_s >= 0
    assert answer.usage.detail["thinking_tokens"] == 30
    assert answer.usage.detail["stop_reason"] == "end_turn"
    assert answer.usage.detail["model"] == "claude-sonnet-5-5"
    # thinking 的摘要不存
    assert "thinking" not in answer.usage.detail


def test_refusal_is_an_answer_with_finish_reason_refusal():
    reply = message(
        "",
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber", "explanation": "fake"},
    )
    gen, _ = generator(reply)
    answer = gen.generate("Can blue units hop?")  # 不丟 GenerationError
    assert answer.finish_reason == "refusal"
    assert answer.text == ""
    assert answer.usage.detail["refusal_category"] == "cyber"
    assert answer.usage.detail["refusal_explanation"] == "fake"
    assert answer.usage.completion_tokens == 45


def test_max_tokens_is_recorded_as_length():
    gen, _ = generator(message("Blue units may", stop_reason="max_tokens"))
    answer = gen.generate("Can blue units hop?")
    assert answer.finish_reason == "length"
    assert answer.text == "Blue units may"
    assert answer.usage.detail["stop_reason"] == "max_tokens"


def test_other_stop_reasons_are_kept_as_is():
    gen, _ = generator(message("x", stop_reason="stop_sequence"))
    assert gen.generate("q").finish_reason == "stop_sequence"


def test_prompt_tokens_include_cache_tokens():
    usage = {
        "input_tokens": 100,
        "output_tokens": 10,
        "cache_creation_input_tokens": 7,
        "cache_read_input_tokens": 3,
    }
    gen, _ = generator(message(usage=usage))
    answer = gen.generate("q")
    assert answer.usage.prompt_tokens == 110
    assert answer.usage.detail["input_tokens"] == 100
    assert answer.usage.detail["thinking_tokens"] is None


# ---- 錯誤 ----


def test_api_errors_become_generation_error():
    error = anthropic.AnthropicError("假的連線失敗")
    gen, _ = generator(error)
    with pytest.raises(GenerationError, match="Anthropic API 錯誤.*假的連線失敗"):
        gen.generate("q")


def test_missing_credentials_become_generation_error():
    error = TypeError("Could not resolve authentication method. Expected one of ...")
    gen, _ = generator(error)
    with pytest.raises(GenerationError, match="ANTHROPIC_API_KEY"):
        gen.generate("q")


def test_other_type_errors_are_not_swallowed():
    gen, _ = generator(TypeError("unexpected keyword"))
    with pytest.raises(TypeError):
        gen.generate("q")


@pytest.mark.parametrize(
    "options",
    [{"effort": "extreme"}, {"max_tokens": 0}, {"max_tokens": True}, {"model": ""}],
)
def test_invalid_options_are_rejected(options: dict[str, Any]):
    with pytest.raises(ValueError):
        AnthropicGenerator(client=FakeClient(), **options)


# ---- describe 與 registry ----


def test_describe_reports_sent_settings_without_sampling():
    gen = AnthropicGenerator(model="claude-sonnet-5-5", client=FakeClient())
    description = gen.describe()
    assert description == {
        "adapter": "anthropic",
        "model": "claude-sonnet-5-5",
        "custom_sampling": False,
        "params": {
            "effort": "high",
            "max_tokens": 16000,
            "thinking": {"type": "adaptive"},
        },
        "prompt_version": PROMPT_VERSION,
    }
    json.dumps(description)
    assert isinstance(gen, Generator)


def test_describe_does_not_need_credentials():
    # 沒有 client 也能 describe()：client 在第一次生成時才建立
    assert AnthropicGenerator().describe()["model"] == "claude-opus-5-5"


def test_registry_creates_anthropic_and_rejects_sampling_options():
    assert "anthropic" in ADAPTERS
    gen = create_generator(
        {"adapter": "anthropic", "model": "claude-sonnet-5-5", "effort": "low"}
    )
    assert gen.describe()["params"]["effort"] == "low"
    with pytest.raises(ValueError, match="anthropic"):
        create_generator({"adapter": "anthropic", "temperature": 0.0})
    assert supports_custom_sampling("anthropic") is False
    assert supports_custom_sampling("ollama") is True
    assert supports_custom_sampling("fake") is True
    with pytest.raises(ValueError, match="未知的 adapter"):
        supports_custom_sampling("nope")


# ---- eval harness 的整合（runner 與指令列） ----


def test_runner_accepts_generator_declaring_no_custom_sampling():
    gen, client = generator(model="claude-sonnet-5-5")
    report = run_answers(load_dataset(EXAMPLE), gen, AnswerConfig())
    assert report["sampling"] == {"custom_sampling": False}
    assert report["model"] == "claude-sonnet-5-5"
    params = report["generator"]["params"]
    assert params["effort"] == "high"
    assert not set(SAMPLING_KEYS) & set(params)
    assert report["summary"]["answers"] == 4 and report["summary"]["errors"] == 0
    assert len(client.messages.calls) == 4
    for result in report["results"]:
        assert result["prompt_tokens"] is not None
        assert result["completion_tokens"] is not None
        assert result["latency_s"] is not None


def test_runner_counts_refusal_as_answer_and_max_tokens_as_truncated():
    replies = iter(
        [
            message("", stop_reason="refusal"),
            message("cut", stop_reason="max_tokens"),
            message("ok"),
            message("ok"),
        ]
    )

    class Rotating(FakeMessages):
        def create(self, **kwargs: Any) -> Message:
            self.calls.append(kwargs)
            return next(replies)

    client = FakeClient()
    client.messages = Rotating(message())
    report = run_answers(
        load_dataset(EXAMPLE), AnthropicGenerator(client=client), AnswerConfig()
    )
    summary = report["summary"]
    assert summary["answers"] == 4 and summary["errors"] == 0
    assert summary["truncated"] == 1
    reasons = [r["finish_reason"] for r in report["results"]]
    assert reasons == ["refusal", "length", "stop", "stop"]


def test_declared_no_sampling_but_reporting_sampling_is_rejected():
    with pytest.raises(AnswerError, match="temperature"):
        check_generator(
            {
                "model": "m",
                "custom_sampling": False,
                "params": {"effort": "high", "temperature": 0.0},
            }
        )


@pytest.mark.parametrize(
    "extra",
    [["--temperature", "0.5"], ["--seed", "1"], ["--temperature", "0", "--seed", "0"]],
)
def test_cli_rejects_sampling_options_for_anthropic(tmp_path, capsys, extra):
    out = tmp_path / "reject.json"
    code = main(
        ["answer", str(EXAMPLE), "--adapter", "anthropic", "--out", str(out), *extra]
    )
    assert code == 2
    assert "不支援自訂取樣" in capsys.readouterr().err
    assert not out.exists()


def test_cli_rejects_sampling_in_generator_config_for_anthropic(tmp_path, capsys):
    config = tmp_path / "generator.json"
    config.write_text(
        json.dumps({"adapter": "anthropic", "top_p": 0.9}), encoding="utf-8"
    )
    out = tmp_path / "reject.json"
    code = main(
        ["answer", str(EXAMPLE), "--generator-config", str(config), "--out", str(out)]
    )
    assert code == 2
    assert "top_p" in capsys.readouterr().err
    assert not out.exists()


def test_cli_runs_anthropic_without_sampling_defaults(tmp_path, capsys, monkeypatch):
    """指令列不替 anthropic 補 temperature 與 seed；effort 由 --generator-config 覆蓋。"""
    created: list[dict[str, Any]] = []
    replies = iter(
        [
            message("", stop_reason="refusal"),
            message("ok"),
            message("ok"),
            message("ok"),
        ]
    )

    class Recording(FakeMessages):
        def create(self, **kwargs: Any) -> Message:
            self.calls.append(kwargs)
            return next(replies)

    def factory(**options: Any) -> AnthropicGenerator:
        created.append(options)
        client = FakeClient()
        client.messages = Recording(message())
        return AnthropicGenerator(client=client, **options)

    factory.custom_sampling = False  # type: ignore[attr-defined]
    monkeypatch.setitem(ADAPTERS, "anthropic", factory)
    config = tmp_path / "generator.json"
    config.write_text(json.dumps({"effort": "medium"}), encoding="utf-8")
    out = tmp_path / "a.json"
    code = main(
        [
            "answer",
            str(EXAMPLE),
            "--adapter",
            "anthropic",
            "--model",
            "claude-sonnet-5-5",
            "--generator-config",
            str(config),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    assert created == [{"model": "claude-sonnet-5-5", "effort": "medium"}]
    err = capsys.readouterr().err
    assert "題數：4，回答 4，失敗 0" in err
    assert "不支援自訂取樣" in err
    assert "拒答 1 題" in err
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["sampling"] == {"custom_sampling": False}
    assert report["generator"]["params"]["effort"] == "medium"
