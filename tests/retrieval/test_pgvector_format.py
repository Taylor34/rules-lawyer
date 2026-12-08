"""pgvector 模組裡不需要資料庫的部分：向量的文字格式、連線設定、輸入檢查（CI 跑）。"""

from dataclasses import dataclass

import pytest

from rules_lawyer.retrieval import PgVectorIndex, PgVectorRetriever, connection_settings
from rules_lawyer.retrieval.pgvector import (
    MAX_SPARSE_NNZ,
    dense_literal,
    read_dotenv,
    sparse_literal,
)


@dataclass(frozen=True)
class FakeChunk:
    doc: str
    start: int
    end: int
    tokens: int


# ---------------------------------------------------------------- 文字格式


def test_dense_literal():
    assert dense_literal([1, 0.5, -2.25]) == "[1.0,0.5,-2.25]"


@pytest.mark.parametrize(
    "vec", [[], [[1.0, 2.0]], [0.0, 0.0], [1.0, float("nan")], [float("inf")]]
)
def test_dense_literal_rejects(vec):
    with pytest.raises(ValueError):
        dense_literal(vec)


def test_sparse_literal_is_one_based_and_sorted():
    # token id 從 0 起算，sparsevec 的文字格式從 1 起算；鍵可以是數字字串
    assert sparse_literal({"5": 0.25, 0: 1.0}, 10) == "{1:1.0,6:0.25}/10"


def test_sparse_literal_drops_zero_and_allows_empty():
    assert sparse_literal({3: 0.0}, 10) == "{}/10"
    assert sparse_literal({}, 10) == "{}/10"


@pytest.mark.parametrize(
    "weights",
    [
        {10: 1.0},
        {-1: 1.0},
        {"1.5": 1.0},
        {"x": 1.0},
        {1: float("nan")},
        {1: 1.0, "1": 2.0},
    ],
)
def test_sparse_literal_rejects(weights):
    with pytest.raises(ValueError):
        sparse_literal(weights, 10)


def test_sparse_literal_rejects_too_many_nonzeros():
    with pytest.raises(ValueError):
        sparse_literal({i: 1.0 for i in range(MAX_SPARSE_NNZ + 1)}, MAX_SPARSE_NNZ + 1)


# ---------------------------------------------------------------- 連線設定


def test_read_dotenv(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# 註解\n\nPOSTGRES_USER=alice\nexport POSTGRES_DB = 'db1'\n"
        'POSTGRES_PASSWORD="fake-pw"\nBROKEN_LINE\n',
        encoding="utf-8",
    )
    assert read_dotenv(path) == {
        "POSTGRES_USER": "alice",
        "POSTGRES_DB": "db1",
        "POSTGRES_PASSWORD": "fake-pw",
    }
    assert read_dotenv(tmp_path / "missing") == {}


def test_connection_settings_env_overrides_dotenv(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "POSTGRES_USER=from_file\nPOSTGRES_PASSWORD=fake-pw\nPGVECTOR_PORT=6000\n",
        encoding="utf-8",
    )
    settings = connection_settings({"POSTGRES_USER": "from_env"}, path)
    assert settings["user"] == "from_env"
    assert settings["password"] == "fake-pw"
    assert settings["port"] == 6000
    assert settings["host"] == "127.0.0.1"
    assert settings["dbname"] == "rules_lawyer"


def test_connection_settings_defaults_without_password(tmp_path):
    settings = connection_settings({}, tmp_path / "missing")
    assert settings["port"] == 5432
    assert settings["user"] == "rules_lawyer"
    assert "password" not in settings


# ---------------------------------------------------------------- 輸入檢查（在連資料庫之前就擋下）


@pytest.mark.parametrize("name", ["Chunks", "1chunks", "chunks;drop", "", "a" * 64])
def test_index_rejects_bad_identifier(name):
    with pytest.raises(ValueError):
        PgVectorIndex(None, name)
    with pytest.raises(ValueError):
        PgVectorIndex(None, "chunks", schema=name)


def test_build_rejects_bad_input():
    index = PgVectorIndex(None, "chunks")
    chunks = [FakeChunk("d", 0, 1, 1), FakeChunk("d", 1, 2, 1)]
    with pytest.raises(ValueError, match="至少要給一種"):
        index.build(chunks)
    with pytest.raises(ValueError, match="形狀"):
        index.build(chunks, dense=[[1.0, 0.0]])
    with pytest.raises(ValueError, match="一樣多"):
        index.build(chunks, sparse=[{0: 1.0}])
    with pytest.raises(ValueError, match="範圍"):
        index.build([FakeChunk("d", 2, 2, 1)], dense=[[1.0]])
    with pytest.raises(ValueError, match="doc"):
        index.build([FakeChunk("", 0, 1, 1)], dense=[[1.0]])
    with pytest.raises(ValueError, match="sparse_dim"):
        index.build(chunks, sparse=[{0: 1.0}, {1: 1.0}], sparse_dim=0)


@pytest.mark.parametrize("kwargs", [{"mode": "bm25"}, {"top_k": 0}, {"top_k": True}])
def test_retriever_rejects_invalid(kwargs):
    with pytest.raises(ValueError):
        PgVectorRetriever(PgVectorIndex(None, "chunks"), lambda q: [1.0], **kwargs)


@pytest.mark.parametrize("k", [-1, 1.5, True])
def test_search_rejects_invalid_k(k):
    index = PgVectorIndex(None, "chunks")
    with pytest.raises(ValueError):
        index.search_dense([1.0], k=k)
    with pytest.raises(ValueError):
        index.search_sparse({0: 1.0}, k=k)
