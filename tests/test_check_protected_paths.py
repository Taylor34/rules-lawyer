"""scripts/check_protected_paths.py 的單元測試。

scripts/ 不是套件，所以用檔案路徑載入模組。測試用的作者與路徑都是假資料。
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_protected_paths.py"

_spec = importlib.util.spec_from_file_location("check_protected_paths", SCRIPT)
cpp = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = cpp  # dataclass 需要能從 sys.modules 找到模組
_spec.loader.exec_module(cpp)

BOT = "Example Bot <bot@example.com>"
HUMAN = "Example Human <human@example.com>"


@pytest.fixture
def config() -> cpp.Config:
    return cpp.Config(
        protected_paths=("eval/dataset/", "tests/golden/", "notebooks/"),
        bot_emails=frozenset({"bot@example.com"}),
    )


# --- 卡上驗收條件的四種情境 ---


def test_bot_touching_protected_path_fails(config) -> None:
    result = cpp.check(["eval/dataset/questions.jsonl"], [BOT], config)
    assert not result.ok
    assert cpp.REASON_BOT in result.reasons


def test_mixed_protected_and_other_paths_fails(config) -> None:
    result = cpp.check(
        ["notebooks/intro.ipynb", "src/rules_lawyer/__init__.py"], [HUMAN], config
    )
    assert not result.ok
    assert result.reasons == (cpp.REASON_MIXED,)


def test_human_only_protected_paths_passes(config) -> None:
    result = cpp.check(
        ["tests/golden/case1.json", "eval/dataset/q.jsonl"], [HUMAN], config
    )
    assert result.ok
    assert result.protected == ("eval/dataset/q.jsonl", "tests/golden/case1.json")


def test_no_protected_paths_passes(config) -> None:
    result = cpp.check(
        ["src/rules_lawyer/__init__.py", "README.md"], [BOT, HUMAN], config
    )
    assert result.ok
    assert result.protected == ()


# --- 邊界情況 ---


def test_bot_and_mixed_reports_both_reasons(config) -> None:
    result = cpp.check(["notebooks/a.ipynb", "docs/x.md"], [HUMAN, BOT], config)
    assert set(result.reasons) == {cpp.REASON_BOT, cpp.REASON_MIXED}
    assert result.bot_authors == (BOT,)


def test_human_and_bot_commits_on_protected_only_fails(config) -> None:
    result = cpp.check(["eval/dataset/q.jsonl"], [HUMAN, BOT], config)
    assert result.reasons == (cpp.REASON_BOT,)


def test_empty_change_list_passes(config) -> None:
    assert cpp.check([], [], config).ok


def test_protected_without_author_info_fails(config) -> None:
    result = cpp.check(["eval/dataset/q.jsonl"], [], config)
    assert result.reasons == (cpp.REASON_NO_AUTHOR,)


@pytest.mark.parametrize(
    "path",
    [
        "eval/dataset_v2/q.jsonl",
        "eval/datasets.md",
        "notebooks.md",
        "src/notebooks/a.py",
        "tests/golden_test.py",
    ],
)
def test_similar_names_are_not_protected(config, path) -> None:
    assert cpp.check([path], [BOT], config).ok


@pytest.mark.parametrize(
    "path",
    [
        "./notebooks/a.ipynb",
        "Notebooks/a.ipynb",
        "EVAL/Dataset/q.jsonl",
        "eval\\dataset\\q.jsonl",
        "notebooks",
    ],
)
def test_path_variants_are_protected(config, path) -> None:
    assert not cpp.check([path], [BOT], config).ok


@pytest.mark.parametrize(
    "author",
    [
        "bot@example.com",
        "BOT@Example.com",
        "Another Name <bot@example.com>",
        "  Example Bot <bot@example.com>  ",
    ],
)
def test_bot_matched_by_email_case_insensitive(config, author) -> None:
    assert cpp.REASON_BOT in cpp.check(["notebooks/a.ipynb"], [author], config).reasons


def test_bot_name_without_bot_email_is_human(config) -> None:
    # 只比對 email；名稱相同但 email 不同視為人
    assert cpp.check(
        ["notebooks/a.ipynb"], ["Example Bot <someone@example.com>"], config
    ).ok


# --- 設定檔 ---


def _write_config(tmp_path: Path, data) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_load_config_normalizes(tmp_path) -> None:
    path = _write_config(
        tmp_path,
        {
            "protected_paths": ["eval/dataset", "./notebooks/"],
            "bot_authors": [{"name": "B", "email": "Bot@Example.com"}],
        },
    )
    config = cpp.load_config(path)
    assert config.protected_paths == ("eval/dataset/", "notebooks/")
    assert config.bot_emails == frozenset({"bot@example.com"})


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"bot_authors": []},
        {"protected_paths": [], "bot_authors": []},
        {"protected_paths": ["/"], "bot_authors": []},
        {"protected_paths": ["notebooks/"]},
        {"protected_paths": ["notebooks/"], "bot_authors": [{"name": "no email"}]},
        {"protected_paths": ["notebooks/"], "bot_authors": ["bot@example.com"]},
    ],
)
def test_load_config_rejects_invalid(tmp_path, data) -> None:
    with pytest.raises(ValueError):
        cpp.load_config(_write_config(tmp_path, data))


def test_repo_config_lists_card_paths() -> None:
    config = cpp.load_config(cpp.DEFAULT_CONFIG)
    assert set(config.protected_paths) == {
        "eval/dataset/",
        "tests/golden/",
        "notebooks/",
    }
    assert config.bot_emails


# --- CLI ---


def _cli(tmp_path, files: str, authors: str, *extra: str) -> int:
    cfg = _write_config(
        tmp_path,
        {
            "protected_paths": ["eval/dataset/", "notebooks/"],
            "bot_authors": [{"email": "bot@example.com"}],
        },
    )
    (tmp_path / "files").write_text(files, encoding="utf-8")
    (tmp_path / "authors").write_text(authors, encoding="utf-8")
    return cpp.main(
        [
            "--config",
            str(cfg),
            "--files-from",
            str(tmp_path / "files"),
            "--authors-from",
            str(tmp_path / "authors"),
            *extra,
        ]
    )


def test_cli_exit_codes(tmp_path, capsys) -> None:
    assert _cli(tmp_path, "notebooks/a.ipynb\n", f"{HUMAN}\n") == 0
    assert "結果：通過" in capsys.readouterr().out
    assert _cli(tmp_path, "notebooks/a.ipynb\n", f"{BOT}\n") == 1
    assert cpp.REASON_BOT in capsys.readouterr().out


def test_cli_null_separated(tmp_path) -> None:
    assert (
        _cli(tmp_path, "notebooks/a b.ipynb\0src/x.py\0", f"{HUMAN}\0", "--null") == 1
    )
    assert _cli(tmp_path, "notebooks/a b.ipynb\0", f"{HUMAN}\0", "--null") == 0


def test_cli_github_annotation(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert _cli(tmp_path, "notebooks/a.ipynb\nsrc/x.py\n", f"{HUMAN}\n") == 1
    assert "::error title=受保護路徑檢查::" in capsys.readouterr().out


def test_cli_missing_config_returns_2(tmp_path, capsys) -> None:
    (tmp_path / "f").write_text("", encoding="utf-8")
    code = cpp.main(
        [
            "--config",
            str(tmp_path / "nope.json"),
            "--files-from",
            str(tmp_path / "f"),
            "--authors-from",
            str(tmp_path / "f"),
        ]
    )
    assert code == 2
    assert "錯誤" in capsys.readouterr().err
