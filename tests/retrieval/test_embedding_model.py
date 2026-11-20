"""embedding 模組的模型整合測試（只在本機跑，需要 FlagEmbedding 與 GPU）。

CI 沒有安裝 FlagEmbedding，也沒有 GPU，整個檔案會 skip。本機執行：

    uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0 pytest -m model -v

比對對象：

- dense：T16 的 golden（tests/golden/cosine_topk.json，由 notebooks/cosine.ipynb 以 FlagEmbedding
  官方輸出產生）。向量與分數容差 = golden 的 atol（1e-3），每個查詢的 top-k 排序要完全相同。
- sparse：golden 沒有 sparse，改和同一個模型的官方 `compute_lexical_matching_score` 比對，
  確認格式轉換（字串 id → int）與 `sparse_scores` 沒有改變分數，且每個查詢的文件排序一致。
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
