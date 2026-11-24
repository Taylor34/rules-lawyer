"""切塊器 A 在真實語料上的檢查（experiments/2026-11-24-chunking/README.md 第 6 節的 R-01 到 R-03）。

需要 data/w40k/text 的文字層與 bge-m3 的 tokenizer（dependency group「model」的 transformers），
只在本機跑，不進 CI。預設的 `pytest` 不會選到（pyproject.toml 的 addopts 是 `-m "not corpus"`）：

    uv run --group model pytest tests/ingest/test_chunk_corpus.py -m corpus -v

- 文字層的根目錄：環境變數 RULES_LAWYER_TEXT_ROOT，沒有設定時是 data/w40k/text（scripts/text_layers.py）。
- token 的算法：bge-m3 的 tokenizer，不含特殊 token；上限 256，前綴照 README 2.4。
- 只輸出統計數字，不輸出語料原文。R-01 的數字用 `-rP` 可以看到（測試通過時 pytest 才會顯示）。
"""

import statistics
import time

import pytest

from rules_lawyer.ingest import (
    DEFAULT_LIMIT,
    ChunkResult,
    chunk_document,
    chunk_set_sha256,
    iter_records,
    read_text_layer,
)
from scripts.text_layers import text_root

from .chunk_checks import check_limits, check_partition, check_prompt_text

pytestmark = pytest.mark.corpus

# 語料的文件數（README 8.1：PDF 3 份、datasheet 1,513 + 1,712 張）
EXPECTED_DOCS = 3228
TOKENIZER = "BAAI/bge-m3"


@pytest.fixture(scope="module")
def count_tokens():
    transformers = pytest.importorskip(
        "transformers",
        reason="需要 dependency group「model」：uv run --group model ...",
    )
    tokenizer = transformers.AutoTokenizer.from_pretrained(TOKENIZER)

    def count(text: str) -> int:
        return len(tokenizer(text, add_special_tokens=False)["input_ids"])

    return count


@pytest.fixture(scope="module")
def layers():
    root = text_root()
    if not root.is_dir():
        pytest.skip(f"找不到文字層目錄：{root}")
    docs = [record["doc"] for record in iter_records(root)]
    return [read_text_layer(root, doc) for doc in docs]


def chunk_all(layers, count_tokens) -> list[ChunkResult]:
    return [chunk_document(layer, count_tokens=count_tokens) for layer in layers]


@pytest.fixture(scope="module")
def first_run(layers, count_tokens):
    started = time.perf_counter()
    results = chunk_all(layers, count_tokens)
    return results, time.perf_counter() - started


def nearest_rank(values: list[int], q: float) -> int:
    """與 experiments/2026-11-24-chunking/probe_text_layers.py 的 pct 相同：排序後取第 int(q·n) 個。"""
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def test_r01_all_documents_chunk(layers, first_run):
    results, seconds = first_run
    assert len(layers) == EXPECTED_DOCS
    assert len(results) == EXPECTED_DOCS
    chunks = [c for r in results for c in r.chunks]
    tokens = [c.tokens for c in chunks]
    assert chunks
    over = sum(r.over_limit for r in results)
    print(f"R-01 文件數：{len(results)}")
    print(f"R-01 chunk 總數：{len(chunks)}")
    print(
        f"R-01 token 長度：平均 {statistics.fmean(tokens):.1f}、"
        f"中位數 {statistics.median(tokens)}、p90 {nearest_rank(tokens, 0.9)}、最大 {max(tokens)}"
    )
    print(f"R-01 超過上限的塊數：{over}")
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


def test_r03_reproducible(layers, first_run, count_tokens):
    results, _ = first_run
    second = chunk_all(layers, count_tokens)
    first_hash = chunk_set_sha256(c for r in results for c in r.chunks)
    second_hash = chunk_set_sha256(c for r in second for c in r.chunks)
    print(f"R-03 兩次的雜湊：{first_hash}、{second_hash}")
    assert first_hash == second_hash
