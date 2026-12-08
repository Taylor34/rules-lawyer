"""生成模組：假 adapter、prompt 與引用解析、Ollama adapter（不連服務）、依設定建立、CLI。

所有問題與參考文字都是自己撰寫的假資料。
"""

import json

import pytest

from rules_lawyer.generation import (
    PROMPT_VERSION,
    Answer,
    Context,
    FakeGenerator,
    GenerationError,
    Generator,
    OllamaGenerator,
    create_generator,
)
from rules_lawyer.generation.cli import main
from rules_lawyer.generation.prompt import build_messages, parse_citations

CTX = (
    Context(
        id="c1",
        text="Blue units may hop twice per turn.",
        doc="fake:rules@1",
        start=0,
        end=34,
    ),
    Context(id="c2", text="Red units never hop."),
    Context(id="c3", text="Hopping ends the movement phase."),
)


# ---- 假 adapter ----


def test_fake_default_reply_cites_every_context():
    gen = FakeGenerator()
    answer = gen.generate("Can blue units hop?", CTX)
    assert isinstance(answer, Answer)
    assert answer.text == "Fake answer: Can blue units hop? [1][2][3]"
    assert [c.marker for c in answer.citations] == [1, 2, 3]
    assert [c.context for c in answer.citations] == list(CTX)
    assert answer.finish_reason == "stop"


def test_fake_closed_book_has_no_citations():
    answer = FakeGenerator().generate("Can blue units hop?")
    assert answer.text == "Fake answer: Can blue units hop?"
    assert answer.citations == ()


def test_fake_is_deterministic():
    a = FakeGenerator().generate("Q?", CTX)
    b = FakeGenerator().generate("Q?", CTX)
    assert a == b


def test_fake_fixed_reply_is_parsed_for_citations():
    answer = FakeGenerator(reply="No [2]. See also [9].").generate(
        "Can red units hop?", CTX
    )
    assert answer.text == "No [2]. See also [9]."
    assert [(c.marker, c.context.id) for c in answer.citations] == [(2, "c2")]


def test_fake_callable_reply_receives_inputs():
    gen = FakeGenerator(reply=lambda q, ctx: f"{len(ctx)} contexts for {q} [1]")
    answer = gen.generate("Q?", CTX[:2])
    assert answer.text == "2 contexts for Q? [1]"
    assert answer.citations[0].context.doc == "fake:rules@1"


def test_fake_records_calls():
    gen = FakeGenerator()
    gen.generate("first", CTX[:1])
    gen.generate("second", [])
    assert gen.calls == [("first", CTX[:1]), ("second", ())]


def test_fake_usage_counts_are_predictable():
    answer = FakeGenerator(reply="one two three").generate("Q?")
    assert answer.usage.completion_tokens == 3
    assert answer.usage.prompt_tokens > 0
    assert answer.usage.latency_s == 0.0


def test_fake_satisfies_protocol_and_describe_is_json():
    gen = FakeGenerator(model="fake-x")
    assert isinstance(gen, Generator)
    desc = gen.describe()
    assert desc == {
        "adapter": "fake",
        "model": "fake-x",
        "params": {"temperature": 0.0, "seed": 0},
        "prompt_version": PROMPT_VERSION,
    }
    json.dumps(desc)


# ---- prompt 與引用解析 ----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("No citations here.", []),
        ("Yes [1].", [1]),
        ("Yes [1][3], because [1].", [1, 3]),
        ("Yes [3, 1] and [2,3].", [3, 1, 2]),
        ("Out of range [0] [4] [12].", []),
        ("Not a marker: [a] [1a] [ 1 ].", []),
    ],
)
def test_parse_citations(text, expected):
    assert [c.marker for c in parse_citations(text, CTX)] == expected


def test_build_messages_numbers_contexts_in_order():
    messages = build_messages("Can blue units hop?", CTX)
    assert [m["role"] for m in messages] == ["system", "user"]
    user = messages[1]["content"]
    positions = [user.index(f"[{i}] {c.text}") for i, c in enumerate(CTX, start=1)]
    assert positions == sorted(positions)
    assert user.endswith("Question: Can blue units hop?")


def test_build_messages_closed_book_has_no_excerpts():
    user = build_messages("Can blue units hop?", [])[1]["content"]
    assert "[1]" not in user
    assert user.endswith("Question: Can blue units hop?")


# ---- Ollama adapter（以假的 post 取代 HTTP） ----


class FakePost:
    def __init__(self, response):
        self.response = response
        self.requests = []

    def __call__(self, url, payload, timeout):
        self.requests.append((url, payload, timeout))
        return self.response


OLLAMA_RESPONSE = {
    "model": "qwen3:8b",
    "message": {"role": "assistant", "content": "  Yes, twice [1].  "},
    "done": True,
    "done_reason": "stop",
    "total_duration": 2_000_000_000,
    "load_duration": 500_000_000,
    "prompt_eval_count": 120,
    "prompt_eval_duration": 100_000_000,
    "eval_count": 7,
    "eval_duration": 140_000_000,
}


def test_ollama_request_payload():
    post = FakePost(OLLAMA_RESPONSE)
    gen = OllamaGenerator(host="http://localhost:9999/", seed=7, post=post)
    gen.generate("Can blue units hop?", CTX)
    [(url, payload, timeout)] = post.requests
    assert url == "http://localhost:9999/api/chat"
    assert timeout == 600.0
    assert payload["model"] == "qwen3:8b"
    assert payload["stream"] is False
    assert payload["think"] is False
    assert payload["options"] == {
        "num_ctx": 8192,
        "num_predict": 1024,
        "temperature": 0.0,
        "seed": 7,
    }
    assert payload["messages"] == build_messages("Can blue units hop?", CTX)


def test_ollama_parses_answer_and_usage():
    gen = OllamaGenerator(post=FakePost(OLLAMA_RESPONSE))
    answer = gen.generate("Can blue units hop?", CTX)
    assert answer.text == "Yes, twice [1]."
    assert [c.context.id for c in answer.citations] == ["c1"]
    assert answer.finish_reason == "stop"
    assert answer.usage.prompt_tokens == 120
    assert answer.usage.completion_tokens == 7
    assert answer.usage.latency_s >= 0
    assert answer.usage.detail["load_duration_s"] == pytest.approx(0.5)
    assert answer.usage.detail["eval_duration_s"] == pytest.approx(0.14)
    assert "thinking_chars" not in answer.usage.detail


def test_ollama_thinking_is_kept_out_of_answer():
    response = {
        **OLLAMA_RESPONSE,
        "message": {"role": "assistant", "content": "No.", "thinking": "hmm..."},
    }
    answer = OllamaGenerator(think=True, post=FakePost(response)).generate("Q?")
    assert answer.text == "No."
    assert answer.usage.detail["thinking_chars"] == 6


def test_ollama_missing_counts_are_none():
    response = {"message": {"role": "assistant", "content": "ok"}, "done": True}
    answer = OllamaGenerator(post=FakePost(response)).generate("Q?")
    assert answer.usage.prompt_tokens is None
    assert answer.usage.completion_tokens is None
    assert answer.finish_reason is None


@pytest.mark.parametrize(
    "response",
    [{"error": "model not found"}, {"done": True}, {"message": {"role": "assistant"}}],
)
def test_ollama_bad_response_raises(response):
    with pytest.raises(GenerationError):
        OllamaGenerator(post=FakePost(response)).generate("Q?")


def test_ollama_connection_error_raises_generation_error():
    # 連接埠 9 (discard) 在本機通常沒有服務；連不上應包成 GenerationError
    gen = OllamaGenerator(host="http://127.0.0.1:9", timeout=2)
    with pytest.raises(GenerationError):
        gen.generate("Q?")


def test_ollama_rejects_non_positive_limits():
    with pytest.raises(ValueError):
        OllamaGenerator(num_ctx=0)
    with pytest.raises(ValueError):
        OllamaGenerator(num_predict=-1)


def test_ollama_describe():
    desc = OllamaGenerator(model="m", num_ctx=4096, seed=3, think=True).describe()
    assert desc == {
        "adapter": "ollama",
        "model": "m",
        "params": {
            "num_ctx": 4096,
            "num_predict": 1024,
            "temperature": 0.0,
            "seed": 3,
            "think": True,
        },
        "prompt_version": PROMPT_VERSION,
    }


# ---- 依設定建立 ----


def test_create_generator_by_config():
    gen = create_generator({"adapter": "fake", "reply": "Yes [1]."})
    assert isinstance(gen, FakeGenerator)
    assert gen.generate("Q?", CTX).text == "Yes [1]."

    gen = create_generator({"adapter": "ollama", "model": "other:7b", "num_ctx": 4096})
    assert isinstance(gen, OllamaGenerator)
    assert gen.describe()["model"] == "other:7b"
    assert gen.describe()["params"]["num_ctx"] == 4096


@pytest.mark.parametrize(
    "config",
    [{}, {"adapter": "nope"}, {"adapter": "ollama", "no_such_option": 1}],
)
def test_create_generator_rejects_bad_config(config):
    with pytest.raises(ValueError):
        create_generator(config)


# ---- CLI ----


def test_cli_with_fake_adapter(tmp_path, capsys):
    out = tmp_path / "sub" / "answer.json"
    code = main(
        [
            "--adapter",
            "fake",
            "--context",
            "Blue hops.",
            "--out",
            str(out),
            "Can blue hop?",
        ]
    )
    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(out.read_text(encoding="utf-8"))
    assert printed["generator"]["adapter"] == "fake"
    assert printed["answer"]["text"] == "Fake answer: Can blue hop? [1]"
    assert printed["answer"]["citations"] == [
        {
            "marker": 1,
            "id": "ctx1",
            "text": "Blue hops.",
            "doc": None,
            "start": None,
            "end": None,
        }
    ]


def test_cli_config_file_and_override(tmp_path, capsys):
    cfg = tmp_path / "gen.json"
    cfg.write_text(
        json.dumps({"adapter": "fake", "reply": "From file."}), encoding="utf-8"
    )
    assert main(["--config", str(cfg), "--model", "fake-y", "Q?"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["answer"]["text"] == "From file."
    assert printed["generator"]["model"] == "fake-y"


def test_cli_bad_adapter_exit_1(capsys):
    assert main(["--adapter", "nope", "Q?"]) == 1
    assert "未知的 adapter" in capsys.readouterr().err


def test_cli_unreachable_service_exit_2(tmp_path, capsys):
    cfg = tmp_path / "gen.json"
    cfg.write_text(
        json.dumps({"adapter": "ollama", "host": "http://127.0.0.1:9", "timeout": 2}),
        encoding="utf-8",
    )
    assert main(["--config", str(cfg), "Q?"]) == 2
    assert "連不上 Ollama" in capsys.readouterr().err
