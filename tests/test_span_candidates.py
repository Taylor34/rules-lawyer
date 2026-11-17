"""scripts/span_candidates.py 的單元測試。

scripts/ 不是套件，所以用檔案路徑載入模組。文字層用 tests/eval_harness/fakes.py 的假規則書。
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from eval.harness.textlayer import TextLayer, is_blank, span_check
from tests.eval_harness import fakes

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "span_candidates.py"

_spec = importlib.util.spec_from_file_location("span_candidates", SCRIPT)
sc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = sc  # dataclass 需要能從 sys.modules 找到模組
_spec.loader.exec_module(sc)

PROVIDER = "tests.eval_harness.fakes:provider"


def run(capsys, *args: str) -> tuple[int, str, str]:
    code = sc.main(["--text-layers", PROVIDER, *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def paragraph_texts(doc: str, page: int | None) -> list[str]:
    layer = fakes.LAYERS[doc]
    return [
        layer.text[p.start : p.end]
        for p in sc.split_paragraphs(layer)
        if p.page == page
    ]


# --- 段落 ---


def test_paragraphs_end_at_sentence_end_and_bullets() -> None:
    assert paragraph_texts(fakes.DOC_2ND, 1) == [
        "1 MOVEMENT\n1.1 March move\n"
        "A unit making a march move can travel up to its Speed in inches.",
        "1.2 Sprint move\nA unit making a sprint move can travel up to its Speed "
        "plus 3 inches. No dice are rolled.",
        "▪ A sprinting unit cannot shoot this turn.",
        "Page 1",
    ]


def test_paragraph_edges_trim_control_bullet() -> None:
    # `\x1e` 是空白字元，段落不能以它開頭；但它仍然讓那一行另起一段
    texts = paragraph_texts(fakes.DOC_2ND, 2)
    assert texts[2] == "Roll to hit\t4+"
    assert texts[3].startswith("Roll to wound")


def test_blank_line_ends_paragraph() -> None:
    layer = TextLayer(doc="x", text="Heading\nno period here\n\n  next block\n")
    texts = [layer.text[p.start : p.end] for p in sc.split_paragraphs(layer)]
    assert texts == ["Heading\nno period here", "next block"]


def test_sentence_end_after_closing_quote() -> None:
    layer = TextLayer(doc="x", text='He said "stop."\nNew one\n')
    texts = [layer.text[p.start : p.end] for p in sc.split_paragraphs(layer)]
    assert texts == ['He said "stop."', "New one"]


@pytest.mark.parametrize("doc", sorted(fakes.LAYERS))
def test_every_paragraph_is_a_valid_position(doc: str) -> None:
    layer = fakes.LAYERS[doc]
    paragraphs = sc.split_paragraphs(layer)
    assert paragraphs
    for p in paragraphs:
        assert p.start < p.end
        assert not is_blank(layer.text[p.start])
        assert not is_blank(layer.text[p.end - 1])
        if layer.pages:
            assert layer.page_at(p.start).page == p.page
            assert layer.page_at(p.end - 1).page == p.page  # 不跨頁
        else:
            assert p.page is None


def test_paragraph_numbers_restart_on_each_page() -> None:
    paragraphs = sc.split_paragraphs(fakes.LAYERS[fakes.DOC_2ND])
    firsts = [p for p in paragraphs if p.number == 1]
    assert [p.page for p in firsts] == [1, 2, 3]


# --- 關鍵字 ---


def test_keyword_is_case_insensitive_and_one_candidate_per_paragraph() -> None:
    layer = fakes.LAYERS[fakes.DOC_2ND]
    candidates = sc.find_by_keyword(layer, "sprint move")
    assert len(candidates) == 1
    (candidate,) = candidates
    assert candidate.hits == 2  # 標題的 "Sprint move" 與內文的 "sprint move"
    assert candidate.page == 1
    assert candidate.check == span_check(layer.text, candidate.start, candidate.end)


def test_keyword_matches_across_line_break() -> None:
    layer = TextLayer(doc="x", text="A unit making a sprint\nmove travels far.\n")
    (candidate,) = sc.find_by_keyword(layer, "sprint move")
    assert layer.text[candidate.start : candidate.end].endswith("far.")


def test_keyword_page_filter() -> None:
    layer = fakes.LAYERS[fakes.DOC_2ND]
    assert [c.page for c in sc.find_by_keyword(layer, "sprint")] == [1, 1, 3]
    assert [c.page for c in sc.find_by_keyword(layer, "sprint", page=3)] == [3]


def test_empty_keyword_is_usage_error() -> None:
    with pytest.raises(sc.UsageError):
        sc.keyword_pattern("   ")


# --- 指令列 ---


def test_cli_keyword_toml_output(capsys) -> None:
    code, out, err = run(capsys, "--doc", fakes.DOC_2ND, "--keyword", "sprint move")
    assert code == sc.EXIT_OK
    start, end = fakes.find(
        fakes.DOC_2ND,
        "1.2 Sprint move\nA unit making a sprint move can travel up to its Speed "
        "plus 3 inches. No dice are rolled.",
    )
    check = span_check(fakes.LAYERS[fakes.DOC_2ND].text, start, end)
    assert out == (
        "# 候選 1：第 1 頁第 2 段，關鍵字命中 2 次\n"
        f'doc = "{fakes.DOC_2ND}"\n'
        f"start = {start}\n"
        f"end = {end}\n"
        "page = 1\n"
        f'check = "{check}"\n'
    )
    assert "[候選 1] 1.2 Sprint move" in err
    assert "共 1 筆候選" in err


def test_cli_stdout_has_no_corpus_text(capsys) -> None:
    _, out, _ = run(capsys, "--doc", fakes.DOC_2ND, "--page", "1")
    assert "unit" not in out  # 預覽只在 stderr


def test_cli_page_and_paragraph(capsys) -> None:
    code, out, _ = run(
        capsys,
        "--doc",
        fakes.DOC_2ND,
        "--page",
        "1",
        "--paragraph",
        "3",
        "--format",
        "json",
    )
    assert code == sc.EXIT_OK
    (record,) = [json.loads(line) for line in out.splitlines()]
    start, end = fakes.find(fakes.DOC_2ND, "▪ A sprinting unit cannot shoot this turn.")
    assert record == {
        "doc": fakes.DOC_2ND,
        "start": start,
        "end": end,
        "page": 1,
        "check": span_check(fakes.LAYERS[fakes.DOC_2ND].text, start, end),
        "paragraph": 3,
        "hits": 0,
    }


def test_cli_page_lists_all_paragraphs(capsys) -> None:
    code, out, _ = run(
        capsys, "--doc", fakes.DOC_2ND, "--page", "2", "--format", "json"
    )
    assert code == sc.EXIT_OK
    records = [json.loads(line) for line in out.splitlines()]
    assert [r["paragraph"] for r in records] == [1, 2, 3, 4]
    assert {r["page"] for r in records} == {2}


def test_cli_unpaged_document(capsys) -> None:
    code, out, _ = run(
        capsys, "--doc", fakes.DOC_CARD, "--paragraph", "1", "--format", "json"
    )
    assert code == sc.EXIT_OK
    (record,) = [json.loads(line) for line in out.splitlines()]
    assert record["page"] is None
    code, out, _ = run(capsys, "--doc", fakes.DOC_CARD, "--paragraph", "1")
    assert "page =" not in out


def test_cli_limit(capsys) -> None:
    code, out, err = run(
        capsys, "--doc", fakes.DOC_2ND, "--keyword", "unit", "--limit", "1"
    )
    assert code == sc.EXIT_OK
    assert out.count("check = ") == 1
    assert "只印出前 1 筆" in err


def test_cli_no_preview(capsys) -> None:
    _, _, err = run(
        capsys, "--doc", fakes.DOC_2ND, "--keyword", "sprint", "--no-preview"
    )
    assert "[候選" not in err


@pytest.mark.parametrize(
    "args",
    [
        ["--keyword", "nothing-like-this"],
        ["--page", "1", "--paragraph", "99"],
    ],
)
def test_cli_not_found(capsys, args) -> None:
    code, out, err = run(capsys, "--doc", fakes.DOC_2ND, *args)
    assert code == sc.EXIT_NOT_FOUND
    assert out == ""
    assert "沒有候選" in err


@pytest.mark.parametrize(
    ("doc", "args"),
    [
        (fakes.DOC_2ND, []),  # 沒有指定找什麼
        (fakes.DOC_2ND, ["--keyword", "sprint", "--paragraph", "1"]),
        (fakes.DOC_2ND, ["--paragraph", "1"]),  # 有分頁卻沒給 --page
        (fakes.DOC_2ND, ["--page", "9"]),  # 沒有這一頁
        (fakes.DOC_2ND, ["--page", "1", "--paragraph", "0"]),
        (fakes.DOC_2ND, ["--keyword", "sprint", "--limit", "-1"]),
        (fakes.DOC_CARD, ["--page", "1"]),  # 沒有分頁卻給 --page
        ("example:unknown@1", ["--keyword", "sprint"]),  # 沒有這份文字層
    ],
)
def test_cli_usage_errors(capsys, doc, args) -> None:
    code, out, err = run(capsys, "--doc", doc, *args)
    assert code == sc.EXIT_USAGE
    assert out == ""
    assert "無法執行" in err


def test_cli_bad_provider(capsys) -> None:
    code = sc.main(["--text-layers", "no_such_module:x", "--doc", "d", "--page", "1"])
    assert code == sc.EXIT_USAGE
    assert "載入 --text-layers" in capsys.readouterr().err
