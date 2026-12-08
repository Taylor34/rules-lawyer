"""切塊器 B 的消融選項（T32a）在真實語料上的檢查。

定義與「可以檢查的性質」照 experiments/2026-11-26-v3/README.md 第 8 節。沿用 test_chunk_corpus.py 的
文字層與 tokenizer fixture。需要 data/w40k/text 的文字層與 bge-m3 的 tokenizer（dependency group「model」），
不需要 GPU，只在本機跑，不進 CI。預設的 `pytest` 不會選到（pyproject.toml 的 addopts 是 `-m "not corpus"`）：

    uv run --group model pytest tests/ingest/test_chunk_corpus_ablation.py -m corpus -q -rP

- 標題樣式與合併名單讀自 corpora/w40k/corpus.toml 的 `[chunking]`。
- 只輸出統計數字與雜湊，不輸出語料原文。
"""

# count_tokens、layers 是 test_chunk_corpus.py 的 fixture，import 進來 pytest 才找得到。
# ruff: noqa: F401, F811

from pathlib import Path

import pytest

from rules_lawyer.ingest import (
    DEFAULT_LIMIT,
    chunk_document_structured,
    chunk_set_sha256,
    document_breaks,
)
from rules_lawyer.ingest.corpus import load_corpus

from .chunk_checks import check_limits, check_partition, check_prompt_text
from .test_chunk_corpus import EXPECTED_DOCS, count_tokens, layers

pytestmark = pytest.mark.corpus

REPO = Path(__file__).resolve().parents[2]
CORPUS = load_corpus(REPO / "corpora" / "w40k" / "corpus.toml")
HEADING = CORPUS.heading_pattern
MERGE = CORPUS.merge_sections

# T25／T30a 的 S1：chunk 數與 chunk 集合的雜湊（v3 README 第 8 節）
S1_CHUNKS = 30631
S1_SHA256 = "fca36a131383bab6c1ee2c0ffebeb7d402955e346793c14ac07cda59f12cd8b2"
# S1 的接續塊數（T30a 紀錄 5.6；v3 README 8.2）
S1_CONTINUATIONS = 1342
# 沒有 sections 的文件（PDF）
NO_SECTION_DOCS = 3


def chunk_all(layers, count_tokens, **options):
    return [
        chunk_document_structured(
            layer, count_tokens=count_tokens, heading_pattern=HEADING, **options
        )
        for layer in layers
    ]


@pytest.fixture(scope="module")
def s1(layers, count_tokens):
    return chunk_all(layers, count_tokens)


@pytest.fixture(scope="module")
def noprefix(layers, count_tokens):
    return chunk_all(layers, count_tokens, doc_prefix=False)


@pytest.fixture(scope="module")
def noheading(layers, count_tokens):
    return chunk_all(layers, count_tokens, heading_prefix=False)


@pytest.fixture(scope="module")
def merge(layers, count_tokens):
    return chunk_all(layers, count_tokens, merge_sections=MERGE)


def flat(results):
    return [c for r in results for c in r.chunks]


def ranges(chunks):
    return [(c.doc, c.start, c.end, c.section, c.part, c.parts) for c in chunks]


def has_document_prefix(layer, chunk) -> bool:
    """S1 的這一塊有沒有文件層的前綴（README 2.4）：PDF 每一塊都有；datasheet 範圍不從 0 開始的塊有。

    照定義從紀錄判斷，再確認 S1 的文字確實以那個前綴開頭。
    """
    sections = layer.record.get("sections")
    if sections is None:
        prefix = layer.record["title"]
    else:
        header = next((s for s in sections if s["name"] == "header"), None)
        if header is None or chunk.start == 0:
            return False
        prefix = layer.text[header["start"] : header["end"]]
    assert chunk.text.startswith(prefix + "\n"), chunk.doc
    return True


def test_s1_is_unchanged(s1):
    chunks = flat(s1)
    print(f"S1 chunk 數：{len(chunks)}，雜湊 {chunk_set_sha256(chunks)}")
    assert len(chunks) == S1_CHUNKS
    assert chunk_set_sha256(chunks) == S1_SHA256


def test_merge_list_from_corpus():
    assert MERGE == ("points", "transport", "leader", "attached_by")


# ---------------------------------------------------------------- 8.1 不加前綴


def test_noprefix(layers, s1, noprefix, count_tokens):
    a, b = flat(noprefix), flat(s1)
    assert len(a) == S1_CHUNKS
    assert ranges(a) == ranges(b)
    by_doc = {layer.doc: layer for layer in layers}
    prefixed = 0
    changed = 0
    for x, y in zip(a, b, strict=True):
        assert x.tokens <= y.tokens, x.doc
        prefixed += has_document_prefix(by_doc[x.doc], y)
        changed += x.text != y.text
    print(
        f"不加前綴：chunk 數 {len(a)}，文字不同 {changed} 塊，"
        f"S1 帶文件層前綴 {prefixed} 塊，雜湊 {chunk_set_sha256(a)}"
    )
    assert changed == prefixed
    assert chunk_set_sha256(a) != S1_SHA256
    for layer, result in zip(layers, noprefix, strict=True):
        check_partition(layer.text, result.chunks)
        check_prompt_text(layer.text, result.chunks)
        check_limits(
            result.chunks,
            limit=DEFAULT_LIMIT,
            count_tokens=count_tokens,
            over_limit=result.over_limit,
        )


# ---------------------------------------------------------------- 8.2 不重複標題行


def test_noheading(layers, s1, noheading, count_tokens):
    a, b = flat(noheading), flat(s1)
    assert len(a) == S1_CHUNKS
    assert ranges(a) == ranges(b)
    changed = [x for x, y in zip(a, b, strict=True) if x.text != y.text]
    print(f"不重複標題行：文字不同 {len(changed)} 塊，雜湊 {chunk_set_sha256(a)}")
    assert len(changed) == S1_CONTINUATIONS
    assert all(c.part is not None and c.part >= 2 for c in changed)
    assert chunk_set_sha256(a) != S1_SHA256
    for layer, result in zip(layers, noheading, strict=True):
        check_partition(layer.text, result.chunks)
        check_prompt_text(layer.text, result.chunks)
        check_limits(
            result.chunks,
            limit=DEFAULT_LIMIT,
            count_tokens=count_tokens,
            over_limit=result.over_limit,
        )


# ---------------------------------------------------------------- 8.3 合併


def test_merge_documents_without_sections_same_as_s1(layers, s1, merge):
    same = 0
    for layer, x, y in zip(layers, merge, s1, strict=True):
        if layer.record.get("sections") is None:
            assert x == y, layer.doc
            same += 1
    assert same == NO_SECTION_DOCS


def test_merge_break_count(layers, merge):
    datasheets = 0
    for layer, result in zip(layers, merge, strict=True):
        sections = layer.record.get("sections")
        if sections is None:
            continue
        datasheets += 1
        present = sum(s["name"] in MERGE for s in sections)
        breaks = document_breaks(layer, HEADING, merge_sections=MERGE)
        assert len(breaks) == len(sections) - present, layer.doc
        # 切出來的塊也只從這些斷點開段：每個斷點剛好開啟一段
        opened = {c.section.start for c in result.chunks if c.section is not None}
        assert opened == {br.start for br in breaks}, layer.doc
    assert datasheets == EXPECTED_DOCS - NO_SECTION_DOCS


def test_merge_partition_and_limits(layers, merge, count_tokens):
    chunks = flat(merge)
    for layer, result in zip(layers, merge, strict=True):
        check_partition(layer.text, result.chunks)
        check_prompt_text(layer.text, result.chunks)
        check_limits(
            result.chunks,
            limit=DEFAULT_LIMIT,
            count_tokens=count_tokens,
            over_limit=result.over_limit,
        )
        assert result.over_limit == 0, layer.doc
    print(f"合併：chunk 數 {len(chunks)}，雜湊 {chunk_set_sha256(chunks)}")
    assert len(chunks) < S1_CHUNKS
