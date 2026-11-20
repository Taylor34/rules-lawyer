"""用 sparse golden 測 sparse 的格式轉換與打分數學（CI 跑，不載入模型）。

golden（tests/golden/bge_m3_sparse.json）由 scripts/make_sparse_golden.py 以 FlagEmbedding 官方
輸出產生：官方的 lexical weights，以及官方 `compute_lexical_matching_score` 算出的分數。這裡把官方
權重交給 `to_sparse_vector` 與 `sparse_scores`，分數要和官方一致。

模型輸出和 golden 的比對在 test_embedding_model.py（只在本機跑）。
"""

import json
from pathlib import Path

import numpy as np
import pytest

from rules_lawyer.retrieval import sparse_scores, to_sparse_vector

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "golden" / "bge_m3_sparse.json"

# 權重相同，差距只來自累加精度（官方以 float32 累加，sparse_scores 以 float64）。
# 實測最大差距 2.88e-5；這裡比 golden 的 atol（1e-3，留給模型輸出的 fp16 誤差）嚴格。
SCORE_ATOL = 1e-4


@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def vectors(golden):
    docs = [to_sparse_vector(w) for w in golden["doc_weights"]]
    queries = [to_sparse_vector(w) for w in golden["query_weights"]]
    return docs, queries


def test_golden_shape(golden, vectors):
    docs, queries = vectors
    assert len(docs) == len(golden["docs"])
    assert len(queries) == len(golden["queries"])
    assert np.array(golden["scores"]).shape == (len(queries), len(docs))
    for vec in docs + queries:
        assert vec, "每段文字至少要有一個 token 權重"
        assert all(w > 0 for w in vec.values())
        assert all(str(t) in golden["tokens"] for t in vec)


def test_sparse_scores_reproduce_official(golden, vectors):
    docs, queries = vectors
    np.testing.assert_allclose(
        sparse_scores(queries, docs),
        np.array(golden["scores"]),
        rtol=0,
        atol=SCORE_ATOL,
    )
