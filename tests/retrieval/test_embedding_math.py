"""embedding 模組的純數學與設定檢查（CI 跑，不載入模型）。

期望值都是手算的小例子；`BgeM3Embedder` 用假的模型物件測格式轉換與參數傳遞。
文字都是自己撰寫的假資料。
"""

import math

import numpy as np
import pytest

from rules_lawyer.retrieval import (
    DEFAULT_MAX_TOKENS_PER_BATCH,
    BgeM3Embedder,
    Embedder,
    EmbeddingConfig,
    EmbeddingError,
    cosine_matrix,
    dense_scores,
    normalize_rows,
    sparse_dot,
    sparse_scores,
    to_sparse_vector,
    top_k,
)

# ---------------------------------------------------------------------------
# dense
# ---------------------------------------------------------------------------


def test_normalize_rows_hand_computed():
    out = normalize_rows(np.array([[3.0, 4.0], [0.0, -2.0]]))
    np.testing.assert_allclose(out, [[0.6, 0.8], [0.0, -1.0]])


def test_normalize_rows_rejects_zero_row():
    with pytest.raises(ValueError, match="零向量"):
        normalize_rows(np.array([[1.0, 0.0], [0.0, 0.0]]))


def test_normalize_rows_rejects_1d():
    with pytest.raises(ValueError, match="二維"):
        normalize_rows(np.array([1.0, 2.0]))


def test_cosine_matrix_hand_computed():
    a = np.array([[1.0, 0.0], [1.0, 1.0]])
    b = np.array([[2.0, 0.0], [0.0, 5.0], [-1.0, 0.0]])
    r = 1 / math.sqrt(2)
    np.testing.assert_allclose(cosine_matrix(a, b), [[1.0, 0.0, -1.0], [r, r, -r]])


def test_cosine_matrix_ignores_length():
    a = np.array([[1.0, 2.0, 3.0]])
    np.testing.assert_allclose(cosine_matrix(a, 10 * a), [[1.0]])


def test_dense_scores_is_inner_product_of_unit_vectors():
    q = np.array([[0.6, 0.8]])
    d = np.array([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]])
    np.testing.assert_allclose(dense_scores(q, d), [[0.6, 0.8, 1.0]])
    # 單位向量時與 cosine_matrix 相同
    np.testing.assert_allclose(dense_scores(q, d), cosine_matrix(q, d))


def test_dense_scores_rejects_dim_mismatch():
    with pytest.raises(ValueError, match="維度不同"):
        dense_scores(np.ones((1, 2)), np.ones((1, 3)))


# ---------------------------------------------------------------------------
# sparse
# ---------------------------------------------------------------------------


def test_sparse_dot_hand_computed():
    a = {1: 0.5, 2: 0.25, 7: 1.0}
    b = {2: 0.4, 7: 0.3, 9: 9.0}
    # 共同 token：2 → 0.25 × 0.4 = 0.1；7 → 1.0 × 0.3 = 0.3
    assert sparse_dot(a, b) == pytest.approx(0.4)
    assert sparse_dot(b, a) == pytest.approx(0.4)


def test_sparse_dot_no_overlap_and_empty():
    assert sparse_dot({1: 1.0}, {2: 1.0}) == 0.0
    assert sparse_dot({}, {2: 1.0}) == 0.0


def test_sparse_scores_matrix():
    queries = [{1: 1.0}, {2: 2.0, 3: 1.0}]
    docs = [{1: 0.5}, {2: 0.5, 3: 0.5}, {}]
    np.testing.assert_allclose(
        sparse_scores(queries, docs), [[0.5, 0.0, 0.0], [0.0, 1.5, 0.0]]
    )


def test_to_sparse_vector_converts_string_ids():
    out = to_sparse_vector({"12": np.float32(0.5), "7": 0.25})
    assert out == {12: 0.5, 7: 0.25}
    assert all(type(k) is int and type(v) is float for k, v in out.items())


def test_to_sparse_vector_rejects_token_strings():
    with pytest.raises(EmbeddingError, match="token id"):
        to_sparse_vector({"hello": 0.5})


# ---------------------------------------------------------------------------
# top_k
# ---------------------------------------------------------------------------


def test_top_k_orders_by_score_and_breaks_ties_by_index():
    scores = np.array([[0.1, 0.9, 0.5, 0.9], [0.0, 0.0, 0.0, 0.0]])
    np.testing.assert_array_equal(top_k(scores, 3), [[1, 3, 2], [0, 1, 2]])


def test_top_k_larger_than_n_returns_all():
    np.testing.assert_array_equal(top_k(np.array([[0.2, 0.8]]), 5), [[1, 0]])


@pytest.mark.parametrize("k", [0, -1, True, 1.5])
def test_top_k_rejects_bad_k(k):
    with pytest.raises(ValueError):
        top_k(np.zeros((1, 2)), k)


# ---------------------------------------------------------------------------
# 設定（max_length 上限與 batch）
# ---------------------------------------------------------------------------


def test_default_config_within_t16_budget():
    cfg = EmbeddingConfig()
    assert cfg.max_length * cfg.batch_size <= DEFAULT_MAX_TOKENS_PER_BATCH == 16_384
    assert cfg.model_name == "BAAI/bge-m3"
    assert cfg.use_fp16 is True


@pytest.mark.parametrize(
    ("max_length", "batch_size"), [(512, 32), (2048, 8), (8192, 2)]
)
def test_config_accepts_t16_budget_combinations(max_length, batch_size):
    EmbeddingConfig(max_length=max_length, batch_size=batch_size)


def test_config_rejects_batch_over_token_budget():
    with pytest.raises(ValueError, match="max_tokens_per_batch"):
        EmbeddingConfig(max_length=2048, batch_size=9)


def test_config_budget_can_be_raised_explicitly():
    cfg = EmbeddingConfig(max_length=8192, batch_size=8, max_tokens_per_batch=65_536)
    assert cfg.batch_size == 8


def test_config_rejects_max_length_over_model_limit():
    with pytest.raises(ValueError, match="8192"):
        EmbeddingConfig(max_length=8193, batch_size=1)


@pytest.mark.parametrize("field", ["max_length", "batch_size", "max_tokens_per_batch"])
@pytest.mark.parametrize("value", [0, -1, True, 2.0])
def test_config_rejects_non_positive_int(field, value):
    with pytest.raises(ValueError, match=field):
        EmbeddingConfig(**{field: value})


# ---------------------------------------------------------------------------
# BgeM3Embedder（假模型）
# ---------------------------------------------------------------------------


class FakeTokenizer:
    """每個空白分隔的詞算一個 token，前後各加一個特殊 token。"""

    def __call__(self, texts, add_special_tokens=True, truncation=False):
        assert add_special_tokens is True and truncation is False
        return {"input_ids": [[0, *range(len(t.split())), 2] for t in texts]}


class FakeM3Model:
    """模仿 BGEM3FlagModel.encode 的輸出格式：dense 是 float16，sparse 的鍵是字串。"""

    def __init__(self):
        self.tokenizer = FakeTokenizer()
        self.calls = []

    def encode(self, sentences, **kwargs):
        self.calls.append((list(sentences), kwargs))
        n = len(sentences)
        dense = np.tile(np.array([0.6, 0.8], dtype=np.float16), (n, 1))
        lexical = [{str(i + 10): 0.5, "3": 0.25} for i in range(n)]
        return {"dense_vecs": dense, "lexical_weights": lexical}


def test_embedder_converts_output_and_passes_config():
    model = FakeM3Model()
    embedder = BgeM3Embedder(EmbeddingConfig(max_length=4, batch_size=2), model=model)
    assert isinstance(embedder, Embedder)

    result = embedder.encode(["a b", "a b c d e", "x"])

    assert result.dense.dtype == np.float32
    assert result.dense.shape == (3, 2)
    assert result.sparse == [{10: 0.5, 3: 0.25}, {11: 0.5, 3: 0.25}, {12: 0.5, 3: 0.25}]
    # 第 1 段有 5 個詞 + 2 個特殊 token = 7 > max_length 4
    assert result.truncated == (1,)

    [(sentences, kwargs)] = model.calls
    assert sentences == ["a b", "a b c d e", "x"]
    assert kwargs == {
        "batch_size": 2,
        "max_length": 4,
        "return_dense": True,
        "return_sparse": True,
        "return_colbert_vecs": False,
    }


def test_embedder_single_text_1d_output():
    class OneDim(FakeM3Model):
        def encode(self, sentences, **kwargs):
            return {"dense_vecs": np.array([1.0, 0.0]), "lexical_weights": {"5": 1.0}}

    result = BgeM3Embedder(model=OneDim()).encode(["only"])
    assert result.dense.shape == (1, 2)
    assert result.sparse == [{5: 1.0}]


def test_embedder_rejects_count_mismatch():
    class Short(FakeM3Model):
        def encode(self, sentences, **kwargs):
            return {"dense_vecs": np.ones((1, 2)), "lexical_weights": [{}]}

    with pytest.raises(EmbeddingError, match="數量不符"):
        BgeM3Embedder(model=Short()).encode(["a", "b"])


def test_embedder_empty_input_does_not_call_model():
    model = FakeM3Model()
    result = BgeM3Embedder(model=model).encode([])
    assert result.sparse == [] and result.dense.shape[0] == 0
    assert model.calls == []


def test_embedder_rejects_bare_string():
    with pytest.raises(TypeError):
        BgeM3Embedder(model=FakeM3Model()).encode("not a list")
