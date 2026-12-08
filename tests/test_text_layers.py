"""scripts/text_layers.py 的單元測試。

文字層用 tests/eval_harness/fakes.py 的假規則書，以 rules_lawyer.ingest 的存放方式寫進
tmp_path，再用 `scripts.text_layers` 讀回來。模組用 `importlib.import_module` 載入，
與 `--text-layers scripts.text_layers:provider` 走同一條路。
"""

import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

from eval.harness.cli import main as validate_main
from eval.harness.textlayer import pages_problem
from rules_lawyer.ingest import TextLayerError, text_layer_paths, write_text_layer
from rules_lawyer.ingest.textlayer import TextLayer as StoredLayer
from rules_lawyer.ingest.textlayer import build_record
from tests.eval_harness import fakes
from tests.eval_harness.support import EXAMPLE

tl = importlib.import_module("scripts.text_layers")

ROOT = Path(__file__).resolve().parent.parent
SPEC = "scripts.text_layers:provider"


def store(root: Path, doc_id: str) -> None:
    """把一份假文字層照 ingest 的存放方式寫進 `root`（.txt 與 .json）。"""
    layer = fakes.LAYERS[doc_id]
    pages = (
        None
        if layer.pages is None
        else [
            {"page": span.page, "start": span.start, "end": span.end}
            for span in layer.pages
        ]
    )
    record = build_record(
        doc_id=doc_id,
        title="假的規則書",
        kind="rules",
        edition="2nd",
        effective_date=None,
        role="base",
        source_type="pdf" if pages is not None else "csv",
        sources=[],
        extractor={"name": "fake"},
        text=layer.text,
        pages=pages,
    )
    write_text_layer(root, StoredLayer(record=record, text=layer.text))


@pytest.fixture
def text_root(tmp_path, monkeypatch) -> Path:
    """寫好三份假文字層的根目錄，並以環境變數指給 `provider`。"""
    root = tmp_path / "text"
    for doc_id in fakes.LAYERS:
        store(root, doc_id)
    monkeypatch.setenv(tl.TEXT_ROOT_ENV, str(root))
    return root


def test_paged_document_round_trips(text_root) -> None:
    layer = tl.provider(fakes.DOC_2ND)
    assert layer == fakes.LAYERS[fakes.DOC_2ND]
    assert layer.pages is not None and len(layer.pages) == 3
    assert pages_problem(layer) is None


def test_unpaged_document_has_no_pages(text_root) -> None:
    layer = tl.provider(fakes.DOC_CARD)
    assert layer == fakes.LAYERS[fakes.DOC_CARD]
    assert layer.pages is None


def test_missing_document_returns_none(text_root) -> None:
    assert tl.provider("example:rulebook:3rd@2027-01-01") is None


def test_missing_record_returns_none(text_root) -> None:
    _, record_path = text_layer_paths(text_root, fakes.DOC_1ST)
    record_path.unlink()
    assert tl.provider(fakes.DOC_1ST) is None


def test_tampered_text_raises(text_root) -> None:
    text_path, _ = text_layer_paths(text_root, fakes.DOC_1ST)
    text_path.write_bytes(text_path.read_bytes() + b"x")
    with pytest.raises(TextLayerError):
        tl.provider(fakes.DOC_1ST)


def test_invalid_doc_id_raises(text_root) -> None:
    with pytest.raises(TextLayerError):
        tl.provider("example:rulebook:2nd")


def test_default_root_is_repo_data(monkeypatch) -> None:
    monkeypatch.delenv(tl.TEXT_ROOT_ENV, raising=False)
    assert tl.text_root() == ROOT / "data" / "w40k" / "text"


def test_make_provider_reads_given_root(tmp_path, monkeypatch) -> None:
    store(tmp_path, fakes.DOC_2ND)
    monkeypatch.setenv(tl.TEXT_ROOT_ENV, str(tmp_path / "elsewhere"))
    provider = tl.make_provider(tmp_path)
    assert provider(fakes.DOC_2ND) == fakes.LAYERS[fakes.DOC_2ND]
    assert tl.provider(fakes.DOC_2ND) is None


def test_validator_cli_accepts_provider(text_root, capsys) -> None:
    """與 tests.eval_harness.fakes:provider 相同的範例評測集，改從存檔讀也通過位置檢查。"""
    assert validate_main(["validate", str(EXAMPLE), "--text-layers", SPEC]) == 0
    out = capsys.readouterr().out
    assert "位置：已對照文字層檢查。" in out
    assert "結果：通過（0 個錯誤、0 個警告）" in out


def test_span_candidates_accepts_provider(text_root, capsys) -> None:
    spec = importlib.util.spec_from_file_location(
        "span_candidates", ROOT / "scripts" / "span_candidates.py"
    )
    sc = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = sc
    spec.loader.exec_module(sc)
    code = sc.main(
        ["--text-layers", SPEC, "--doc", fakes.DOC_2ND, "--page", "1", "--no-preview"]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert f'doc = "{fakes.DOC_2ND}"' in out
