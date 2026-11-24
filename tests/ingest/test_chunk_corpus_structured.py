"""切塊器 B 在真實語料上的檢查（experiments/2026-11-24-chunking/README.md 第 6 節的 R-01 到 R-06）。

切塊器 A 的 R-01 到 R-03 在 test_chunk_corpus.py；這裡沿用它的文字層與 tokenizer fixture。
需要 data/w40k/text 的文字層與 bge-m3 的 tokenizer（dependency group「model」的 transformers），
只在本機跑，不進 CI。預設的 `pytest` 不會選到（pyproject.toml 的 addopts 是 `-m "not corpus"`）：

    uv run --group model pytest tests/ingest/test_chunk_corpus_structured.py -m corpus -v -rP

- 標題樣式讀自 corpora/w40k/corpus.toml 的 `[chunking] heading_pattern`。
- 只輸出統計數字，不輸出語料原文。R-01 的數字用 `-rP` 可以看到。
"""

# count_tokens、layers 是 test_chunk_corpus.py 的 fixture，import 進來 pytest 才找得到。
# 測試函式以同名參數接收 fixture，ruff 會把它當成未使用的 import（F401）與重新定義（F811）。
# ruff: noqa: F401, F811

import statistics
import time
from pathlib import Path

import pytest

from rules_lawyer.ingest import (
    DEFAULT_LIMIT,
    ChunkResult,
    chunk_document,
    chunk_document_structured,
    chunk_set_sha256,
    document_breaks,
)
from rules_lawyer.ingest.corpus import load_corpus

from .chunk_checks import check_limits, check_partition, check_prompt_text
from .test_chunk_corpus import (
    EXPECTED_DOCS,
    count_tokens,
    layers,
    nearest_rank,
)

pytestmark = pytest.mark.corpus

REPO = Path(__file__).resolve().parents[2]
HEADING = load_corpus(REPO / "corpora" / "w40k" / "corpus.toml").heading_pattern

CORE_11TH = "gw:core-rules:11th@2026-06-01"
# 沒有標題行的文件（README 2.3、8.4）
NO_HEADING_DOCS = ("gw:core-rules:10th@2023-05-31", "gw:rules-updates:11th@1.1")
# README 8.4：11th Core Rules 的標題行數
EXPECTED_CORE_BREAKS = 152


def chunk_all(layers, count_tokens) -> list[ChunkResult]:
    return [
        chunk_document_structured(
            layer, count_tokens=count_tokens, heading_pattern=HEADING
        )
        for layer in layers
    ]


@pytest.fixture(scope="module")
def first_run(layers, count_tokens):
    started = time.perf_counter()
    results = chunk_all(layers, count_tokens)
    return results, time.perf_counter() - started


def by_doc(layers):
    return {layer.doc: layer for layer in layers}


def test_r01_all_documents_chunk(layers, first_run):
    results, seconds = first_run
    assert len(layers) == EXPECTED_DOCS
    assert len(results) == EXPECTED_DOCS
    chunks = [c for r in results for c in r.chunks]
    tokens = [c.tokens for c in chunks]
    assert chunks
    over = sum(r.over_limit for r in results)
    continued = [c for c in chunks if c.part is not None and c.part >= 2]
    split_sections = {
        (c.doc, c.section.start)
        for c in chunks
        if c.section is not None and c.parts is not None and c.parts >= 2
    }
    print(f"R-01 文件數：{len(results)}")
    print(f"R-01 chunk 總數：{len(chunks)}")
    print(
        f"R-01 token 長度：平均 {statistics.fmean(tokens):.1f}、"
        f"中位數 {statistics.median(tokens)}、p90 {nearest_rank(tokens, 0.9)}、最大 {max(tokens)}"
    )
    print(f"R-01 超過上限的塊數：{over}")
    print(f"R-01 在條文或段落內部又切開的條文數：{len(split_sections)}")
    print(f"R-01 接續的塊（part ≥ 2）數：{len(continued)}")
    print(f"R-01 不屬於任何條文的塊數：{sum(c.section is None for c in chunks)}")
    print(f"R-01 chunk 集合的雜湊：{chunk_set_sha256(chunks)}")
    print(f"R-01 切塊耗時：{seconds:.1f} 秒")


def test_r02_no_overlap_no_gap_within_limit(layers, first_run, count_tokens):
    results, _ = first_run
    for layer, result in zip(layers, results, strict=True):
        check_partition(layer.text, result.chunks)
        check_prompt_text(layer.text, result.chunks)
        check_limits(
            result.chunks,
            limit=DEFAULT_LIMIT,
            count_tokens=count_tokens,
            over_limit=result.over_limit,
        )
        assert result.over_limit == 0, f"{layer.doc} 有超過上限的塊"
        for c in result.chunks:
            assert (c.section is None) == (c.part is None) == (c.parts is None), c


def test_r03_reproducible(layers, first_run, count_tokens):
    results, _ = first_run
    second = chunk_all(layers, count_tokens)
    first_hash = chunk_set_sha256(c for r in results for c in r.chunks)
    second_hash = chunk_set_sha256(c for r in second for c in r.chunks)
    print(f"R-03 兩次的雜湊：{first_hash}、{second_hash}")
    assert first_hash == second_hash


def test_r04_core_rules_break_count(layers):
    layer = by_doc(layers)[CORE_11TH]
    breaks = document_breaks(layer, HEADING)
    print(f"R-04 11th Core Rules 的強制斷點數：{len(breaks)}")
    assert len(breaks) == EXPECTED_CORE_BREAKS


@pytest.mark.parametrize("doc", NO_HEADING_DOCS)
def test_r05_no_heading_documents_same_as_a(layers, first_run, count_tokens, doc):
    results, _ = first_run
    index = [layer.doc for layer in layers].index(doc)
    layer = layers[index]
    assert document_breaks(layer, HEADING) == []
    a = chunk_document(layer, count_tokens=count_tokens)
    b = results[index]
    assert b == a
    print(f"R-05 {doc}：{len(b.chunks)} 塊，雜湊 {chunk_set_sha256(b.chunks)}")


def test_r06_datasheet_breaks_equal_sections(layers):
    datasheets = 0
    for layer in layers:
        sections = layer.record.get("sections")
        if sections is None:
            continue
        datasheets += 1
        breaks = document_breaks(layer, HEADING)
        assert len(breaks) == len(sections), layer.doc
    print(f"R-06 檢查的 datasheet 張數：{datasheets}")
    assert datasheets == EXPECTED_DOCS - 3
