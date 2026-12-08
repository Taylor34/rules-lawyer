"""cli.py：`python -m eval.harness validate` 的輸出與結束碼；`e2e` 的引用計分出錯時的結束碼。"""

import subprocess
import sys

import pytest

import eval.harness.cli as cli
from eval.harness.citations import CitationError
from eval.harness.cli import main

from .support import EXAMPLE, ROOT, example_text

PROVIDER = "tests.eval_harness.fakes:provider"

# 給 --text-layers 用的非函式物件
NOT_CALLABLE = "不是函式"


def write_example(tmp_path, old: str, new: str):
    text = example_text()
    assert text.count(old) == 1
    path = tmp_path / "example.toml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


def test_valid_dataset_without_text_layers(capsys) -> None:
    assert main(["validate", str(EXAMPLE)]) == 0
    out = capsys.readouterr().out
    assert "評測集：example 0.1.0（schema 1）" in out
    assert "題數：8（draft 2、ready 5、retired 1）" in out
    assert "version       總數 2/9  dev 1/6  test 1/3" in out
    assert "未對照文字層檢查" in out
    assert "結果：通過（0 個錯誤、0 個警告）" in out


def test_valid_dataset_with_text_layers(capsys) -> None:
    assert main(["validate", str(EXAMPLE), "--text-layers", PROVIDER]) == 0
    out = capsys.readouterr().out
    assert "位置：已對照文字層檢查。" in out
    assert "結果：通過（0 個錯誤、0 個警告）" in out


def test_rule_error_exits_with_1(tmp_path, capsys) -> None:
    path = write_example(tmp_path, 'split = "test"', 'split = "dev"')
    assert main(["validate", str(path)]) == 1
    out = capsys.readouterr().out
    assert "錯誤 [split-mismatch] questions[example-008].split：" in out
    assert "結果：未通過（1 個錯誤、0 個警告）" in out


def test_position_error_needs_text_layers(tmp_path, capsys) -> None:
    path = write_example(tmp_path, 'check = "dffde13248a3"', 'check = "0123456789ab"')
    assert main(["validate", str(path)]) == 0
    capsys.readouterr()
    assert main(["validate", str(path), "--text-layers", PROVIDER]) == 1
    out = capsys.readouterr().out
    assert "錯誤 [check-mismatch] questions[example-001].evidence[#1].check：" in out


def test_structural_error_exits_with_1(tmp_path, capsys) -> None:
    path = write_example(tmp_path, "schema = 1", "schema = 2")
    assert main(["validate", str(path)]) == 1
    out = capsys.readouterr().out
    assert "結構有錯誤" in out
    assert "錯誤 [unsupported-schema] dataset.schema：" in out


def test_warning_only_exits_with_0(tmp_path, capsys) -> None:
    path = write_example(tmp_path, "start = 419\nend = 435", "start = 300\nend = 330")
    assert main(["validate", str(path)]) == 0
    out = capsys.readouterr().out
    assert "警告 [overlap-dev-test] questions[example-008].evidence[#1]：" in out
    assert "結果：通過（0 個錯誤、2 個警告）" in out


def test_full_quota_flag(capsys) -> None:
    assert main(["validate", str(EXAMPLE), "--full-quota"]) == 1
    out = capsys.readouterr().out
    assert "錯誤 [quota-incomplete] questions（version 類）：" in out


def test_missing_file_exits_with_2(tmp_path, capsys) -> None:
    assert main(["validate", str(tmp_path / "missing.toml")]) == 2
    captured = capsys.readouterr()
    assert "無法檢查" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize(
    "spec",
    [
        "tests.eval_harness.fakes",  # 沒有寫函式
        "tests.eval_harness.no_such_module:provider",
        "tests.eval_harness.fakes:no_such_function",
        "tests.eval_harness.test_cli:NOT_CALLABLE",
    ],
)
def test_bad_text_layers_argument_exits_with_2(spec: str, capsys) -> None:
    assert main(["validate", str(EXAMPLE), "--text-layers", spec]) == 2
    assert "--text-layers" in capsys.readouterr().err


def test_command_is_required() -> None:
    with pytest.raises(SystemExit) as caught:
        main([])
    assert caught.value.code == 2


def test_module_entry_point_runs_from_repo_root() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "eval.harness",
            "validate",
            str(EXAMPLE.relative_to(ROOT)),
            "--text-layers",
            PROVIDER,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "位置：已對照文字層檢查。" in result.stdout
    assert "結果：通過（0 個錯誤、0 個警告）" in result.stdout


def test_e2e_citation_error_exits_with_2_and_keeps_answers(
    tmp_path, monkeypatch, capsys
) -> None:
    def broken(*args, **kwargs):
        raise CitationError("壞掉的引用計分")

    monkeypatch.setattr(cli, "score_citations", broken)
    answers = tmp_path / "answers.json"
    e2e = tmp_path / "e2e.json"
    args = ["e2e", str(EXAMPLE), "--adapter", "fake", "--out", str(answers)]
    assert main([*args, "--report", str(e2e)]) == 2
    err = capsys.readouterr().err
    assert "無法計分：壞掉的引用計分" in err
    assert "Traceback" not in err
    # 作答輸出在計分之前已經寫出，保留；計分結果沒有寫
    assert answers.exists()
    assert not e2e.exists()
