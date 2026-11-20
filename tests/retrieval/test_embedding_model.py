"""embedding 模組的模型整合測試（只在本機跑，需要 FlagEmbedding 與 GPU）。

CI 沒有安裝 FlagEmbedding，也沒有 GPU，整個檔案會 skip。本機執行（套件在 dependency group「model」，
版本由 uv.lock 鎖住）：

    uv run --group model pytest -m model -v

比對對象：

- dense：T16 的 golden（tests/golden/cosine_topk.json，由 notebooks/cosine.ipynb 以 FlagEmbedding
  官方輸出產生）。向量與分數容差 = golden 的 atol（1e-3），每個查詢的 top-k 排序要完全相同。
- sparse 有兩種比對：
  - 即時：和同一次執行裡官方的 `compute_lexical_matching_score` 比對，確認格式轉換（字串 id → int）
    與 `sparse_scores` 沒有改變分數，且每個查詢的文件排序一致。
  - 固定基準：sparse golden（tests/golden/bge_m3_sparse.json，由 scripts/make_sparse_golden.py
    以官方輸出產生）。權重與分數容差 = golden 的 atol（1e-3）。不比對完整排序：0 分的文件之間
    是平手，而且有些相鄰名次的分差小於 atol，fp16 誤差就可能對調。分數都在 atol 內時，golden 中
    分差大於 2 × atol 的兩篇文件順序必然不變，所以分數比對已涵蓋有意義的排序。
"""

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip(
    "FlagEmbedding", reason="模型整合測試需要 FlagEmbedding（只在本機跑）"
)
torch = pytest.importorskip("torch")

from rules_lawyer.retrieval import (  # noqa: E402
    BgeM3Embedder,
    EmbeddingConfig,
    dense_scores,
    sparse_scores,
    top_k,
)

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(not torch.cuda.is_available(), reason="需要 GPU（只在本機跑）"),
]

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "golden" / "cosine_topk.json"


@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def embedder(golden):
    # 與 golden 相同的模型、精度與 max_length；batch 照 T16 的上限（512 × 32 = 16,384 token）
    cfg = EmbeddingConfig(
        model_name=golden["model"],
        use_fp16=golden["use_fp16"],
        max_length=golden["max_length"],
        batch_size=32,
    )
    return BgeM3Embedder(cfg)


@pytest.fixture(scope="module")
def encoded(embedder, golden):
    return embedder.encode(golden["docs"]), embedder.encode(golden["queries"])


def test_golden_package_matches_installed(golden):
    import importlib.metadata

    assert (
        golden["package"]
        == f"FlagEmbedding=={importlib.metadata.version('FlagEmbedding')}"
    )


def test_dense_vectors_match_golden(encoded, golden):
    docs, queries = encoded
    atol = golden["atol"]
    assert docs.truncated == () and queries.truncated == ()
    np.testing.assert_allclose(
        docs.dense, np.array(golden["doc_vecs"]), rtol=0, atol=atol
    )
    np.testing.assert_allclose(
        queries.dense, np.array(golden["query_vecs"]), rtol=0, atol=atol
    )
    np.testing.assert_allclose(
        np.linalg.norm(docs.dense, axis=1), 1.0, rtol=0, atol=atol
    )


def test_dense_scores_and_ranking_match_golden(encoded, golden):
    docs, queries = encoded
    scores = dense_scores(queries.dense, docs.dense)
    np.testing.assert_allclose(
        scores, np.array(golden["scores"]), rtol=0, atol=golden["atol"]
    )
    np.testing.assert_array_equal(top_k(scores, golden["k"]), np.array(golden["topk"]))


def test_sparse_scores_match_official(embedder, encoded, golden):
    docs, queries = encoded
    model = embedder.model
    official_docs = model.encode(
        golden["docs"], max_length=golden["max_length"], return_sparse=True
    )
    official_queries = model.encode(
        golden["queries"], max_length=golden["max_length"], return_sparse=True
    )
    official = np.asarray(
        model.compute_lexical_matching_score(
            official_queries["lexical_weights"], official_docs["lexical_weights"]
        ),
        dtype=np.float64,
    )
    ours = sparse_scores(queries.sparse, docs.sparse)

    assert all(docs.sparse) and all(queries.sparse), "每段文字至少要有一個 token 權重"
    np.testing.assert_allclose(ours, official, rtol=0, atol=golden["atol"])
    n = len(golden["docs"])
    np.testing.assert_array_equal(top_k(ours, n), top_k(official, n))


def test_truncation_is_reported(embedder):
    # 遠超過 512 token
    long_text = "The quick brown fox jumps over the lazy dog. " * 200
    result = embedder.encode(["short text", long_text])
    assert result.truncated == (1,)
    assert result.dense.shape[0] == 2


SPARSE_GOLDEN_PATH = (
    Path(__file__).resolve().parents[1] / "golden" / "bge_m3_sparse.json"
)


@pytest.fixture(scope="module")
def sparse_golden():
    return json.loads(SPARSE_GOLDEN_PATH.read_text(encoding="utf-8"))


def _max_weight_diff(ours, golden_weights):
    """sparse 向量與 golden 權重的最大差距；缺少的 token 視為 0，權重很小的 token 出現或消失不會誤報。"""
    diff = 0.0
    for vec, weights in zip(ours, golden_weights, strict=True):
        expected = {int(k): v for k, v in weights.items()}
        for t in vec.keys() | expected.keys():
            diff = max(diff, abs(vec.get(t, 0.0) - expected.get(t, 0.0)))
    return diff


def test_sparse_golden_matches_settings(sparse_golden, golden):
    import importlib.metadata

    # encoded 用的是 dense golden 的文字與設定，兩份 golden 要一致
    for key in ("model", "package", "use_fp16", "max_length", "docs", "queries"):
        assert sparse_golden[key] == golden[key], key
    assert (
        sparse_golden["package"]
        == f"FlagEmbedding=={importlib.metadata.version('FlagEmbedding')}"
    )


def test_sparse_weights_match_golden(encoded, sparse_golden):
    docs, queries = encoded
    atol = sparse_golden["atol"]
    assert _max_weight_diff(docs.sparse, sparse_golden["doc_weights"]) <= atol
    assert _max_weight_diff(queries.sparse, sparse_golden["query_weights"]) <= atol


def test_sparse_scores_match_golden(encoded, sparse_golden):
    docs, queries = encoded
    np.testing.assert_allclose(
        sparse_scores(queries.sparse, docs.sparse),
        np.array(sparse_golden["scores"]),
        rtol=0,
        atol=sparse_golden["atol"],
    )
