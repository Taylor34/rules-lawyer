"""語料設定的 `[corpus] current_edition`（T36 的版本過濾用它決定要留下哪一版）。"""

from pathlib import Path

import pytest

from rules_lawyer.ingest.corpus import CorpusConfigError, load_corpus

REPO = Path(__file__).resolve().parents[2]


def write(tmp_path: Path, extra: str) -> Path:
    path = tmp_path / "corpus.toml"
    path.write_text(
        f'[corpus]\nname = "x"\ndata_root = "data/x"\n{extra}', encoding="utf-8"
    )
    return path


def test_repo_corpus_has_current_edition():
    assert (
        load_corpus(REPO / "corpora" / "w40k" / "corpus.toml").current_edition == "11th"
    )


def test_current_edition_is_optional(tmp_path):
    assert load_corpus(write(tmp_path, "")).current_edition is None


def test_current_edition_is_read(tmp_path):
    assert (
        load_corpus(write(tmp_path, 'current_edition = "2nd"\n')).current_edition
        == "2nd"
    )


@pytest.mark.parametrize("value", ['""', "11"])
def test_current_edition_must_be_non_empty_string(tmp_path, value):
    with pytest.raises(CorpusConfigError, match="current_edition"):
        load_corpus(write(tmp_path, f"current_edition = {value}\n"))
