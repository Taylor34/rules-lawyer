"""用 BM25 的 golden 測 retrieval 的 BM25 模組（CI 跑）。

golden（tests/golden/bm25.json）由 notebooks/bm25.ipynb 產生，有兩組：

- `library_cases`：12 份文件、6 句查詢，分數是 bm25s 的 `get_scores`。
- `hand_cases`：idf、k1、b 三個手算例子，各 4 份文件、1 句查詢。

每個案例都由 `rules_lawyer.retrieval` 的 `BM25Index` 建索引、`search` 檢索，比對：

- 回傳的文件與順序和 golden 的 `ranking` 完全相同（0 分的文件不回傳）。
- 每一筆的分數和 golden 的 `scores` 裡同一份文件的分數相差不超過 golden 的 `atol`。

另外確認模組的預設設定（變體、k1、b、斷詞）和 golden 的 `params`、`tokenizer` 相同，
以及斷詞結果和 golden 記錄的 `query_tokens`、`doc_tokens` 相同。
"""

import json
from importlib.metadata import version
from pathlib import Path

import pytest

from rules_lawyer.retrieval import BM25Config, BM25Index, tokenize

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "golden" / "bm25.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
ATOL = GOLDEN["atol"]
LIBRARY = GOLDEN["library_cases"]
HAND = GOLDEN["hand_cases"]


def _check_search(index: BM25Index, query: str, ranking, scores) -> None:
    hits = index.search(query, k=len(index))
    assert [i for i, _ in hits] == ranking
    for i, score in hits:
        assert score == pytest.approx(scores[i], abs=ATOL, rel=0), f"文件 {i}"


def test_golden_shape():
    assert len(LIBRARY["queries"]) == 6
    assert len(HAND) == 3
    n = len(LIBRARY["docs"])
    assert len(LIBRARY["scores"]) == len(LIBRARY["queries"]) == len(LIBRARY["ranking"])
    assert all(len(row) == n for row in LIBRARY["scores"])


def test_config_matches_golden_params():
    config = BM25Config()
    params = GOLDEN["params"]
    assert config.method == params["method"]
    assert config.k1 == params["k1"]
    assert config.b == params["b"]


def test_config_matches_golden_tokenizer():
    config = BM25Config()
    spec = GOLDEN["tokenizer"]
    assert spec["function"] == "bm25s.tokenize"
    assert config.lower is spec["lower"]
    assert config.token_pattern == spec["token_pattern"]
    assert sorted(config.stopwords) == sorted(spec["stopwords"])
    assert spec["stemmer"] is None  # 模組不做 stemming


def test_library_version_matches_golden():
    assert GOLDEN["library"] == "bm25s"
    assert GOLDEN["package"] == f"bm25s=={version('bm25s')}"


def test_library_tokens():
    assert tokenize(LIBRARY["queries"]) == LIBRARY["query_tokens"]


@pytest.mark.parametrize("q", range(len(LIBRARY["queries"])))
def test_library_case(q):
    index = BM25Index(LIBRARY["docs"])
    _check_search(
        index, LIBRARY["queries"][q], LIBRARY["ranking"][q], LIBRARY["scores"][q]
    )


@pytest.mark.parametrize("case", HAND, ids=[c["id"] for c in HAND])
def test_hand_case(case):
    index = BM25Index(case["docs"])
    assert index.doc_tokens == case["doc_tokens"]
    assert index.query_tokens(case["query"]) == case["query_tokens"]
    _check_search(index, case["query"], case["ranking"], case["scores"])


@pytest.mark.parametrize("case", HAND, ids=[c["id"] for c in HAND])
def test_hand_case_all_scores(case):
    """0 分的文件不回傳，但 `scores` 仍然要和 golden 的每一份文件相同（含 0 分）。"""
    index = BM25Index(case["docs"])
    assert index.scores(case["query"]).tolist() == pytest.approx(
        case["scores"], abs=ATOL, rel=0
    )
