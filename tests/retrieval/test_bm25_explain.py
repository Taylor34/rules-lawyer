"""`BM25Index.explain` 的測試（CI 跑）：查詢的每個詞對一份文件分數的貢獻。

期望值用 BM25 的 golden（tests/golden/bm25.json）的三個手算例子（idf、k1、b）：
每份文件各詞貢獻的加總要等於 golden 的分數，容差用 golden 的 `atol`。
golden 只讀不改。其餘案例的文件與查詢是這裡自己寫的假資料，不對應任何語料。
"""

import json
from pathlib import Path

import pytest

from rules_lawyer.retrieval import BM25Index

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "golden" / "bm25.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
ATOL = GOLDEN["atol"]
HAND = GOLDEN["hand_cases"]


@pytest.mark.parametrize("case", HAND, ids=[c["id"] for c in HAND])
def test_contributions_sum_to_golden_scores(case):
    index = BM25Index(case["docs"])
    for doc, expected in enumerate(case["scores"]):
        parts = index.explain(case["query"], doc)
        assert [token for token, _ in parts] == case["query_tokens"]
        assert sum(value for _, value in parts) == pytest.approx(
            expected, abs=ATOL, rel=0
        ), f"文件 {doc}"


def test_idf_case_rare_token_contributes_more():
    # golden 的 idf 例子：查詢 jasmine tea，文件 2 兩個詞都有；jasmine 只出現在一份文件，權重較高
    case = next(c for c in HAND if c["id"] == "idf")
    parts = dict(BM25Index(case["docs"]).explain(case["query"], 2))
    assert parts["jasmine"] > parts["tea"] > 0


def test_token_missing_from_document_contributes_zero():
    case = next(c for c in HAND if c["id"] == "idf")
    # 文件 0 沒有 jasmine
    parts = dict(BM25Index(case["docs"]).explain(case["query"], 0))
    assert parts["jasmine"] == 0.0
    assert parts["tea"] > 0


def test_tokens_keep_query_order_and_duplicates_listed_once():
    index = BM25Index(["Copper kettle whistles.", "Kettle and copper pan."])
    parts = index.explain("kettle copper kettle", 0)
    assert [token for token, _ in parts] == ["kettle", "copper"]


def test_query_without_tokens_returns_empty():
    index = BM25Index(["Copper kettle whistles."])
    assert index.explain("the a", 0) == []


def test_unknown_token_contributes_zero():
    index = BM25Index(["Copper kettle whistles.", "Iron pan sizzles."])
    assert index.explain("zeppelin", 0) == [("zeppelin", 0.0)]


@pytest.mark.parametrize("doc", [-1, 2, True, "0", 1.0])
def test_rejects_bad_document_index(doc):
    index = BM25Index(["Copper kettle whistles.", "Iron pan sizzles."])
    with pytest.raises(ValueError, match="doc 要是"):
        index.explain("kettle", doc)
