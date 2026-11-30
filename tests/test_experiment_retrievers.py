"""scripts/experiment_retrievers.py 與 scripts/build_vector_index.py 的測試（T30a）。

不需要 GPU、pgvector 與真實語料：

- 文字層是這裡自編的兩份假文件（一份像 PDF、一份像 datasheet），寫進 tmp 目錄，以
  `RULES_LAWYER_TEXT_ROOT` 指過去。
- token 的算法換成數空白分隔的詞；embedding 換成以詞的雜湊當維度的假向量；pgvector 的索引換成
  在記憶體裡做精確搜尋的假索引。換的是 `make_token_counter`、`make_embedder`、`open_index`、
  `write_index_meta`、`read_index_meta`，其餘（切塊、BM25、PgVectorRetriever、結果格式）都是真的程式。
"""

from __future__ import annotations

import functools
import json
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from eval.harness.scoring import parse_results
from rules_lawyer.ingest import (
    chunk_document,
    chunk_document_structured,
    chunk_set_sha256,
    read_text_layer,
    write_text_layer,
)
from rules_lawyer.ingest.textlayer import TextLayer, build_record
from rules_lawyer.retrieval import EmbeddingResult
from scripts import build_vector_index as bvi
from scripts import experiment_retrievers as er

PDF_DOC = "fake:rulebook:1st@2026-01-01"
SHEET_DOC = "fake:datasheet:1st@2026-01-01"

# 標題行符合 corpora/w40k/corpus.toml 的標題樣式（全大寫加「兩位數.兩位數」的條號）
PDF_TEXT = "\n".join(
    [
        "intro words before any heading",
        "MARSH STRIDE 01.01",
        "glimmer units wade through reeds slowly",
        "each wade costs one tide token",
        "reeds hide the wader from lanterns",
        "TIDE CHECK 01.02",
        "roll a pebble and compare with the moon",
        "a high pebble means the unit holds",
        "LANTERN DUTY 02.01",
        "lantern bearers light the causeway",
    ]
)

SHEET_LINES = [
    "Fenwarden Skiff",
    "Faction: Tidewatch",
    "",
    "Profiles",
    "hull 4 oars 2",
    "",
    "Abilities",
    "Skiff Drift: moves with the current",
    "Bog Anchor: holds against the tide",
]
SHEET_TEXT = "\n".join(SHEET_LINES)


def _offset(lines: list[str], i: int) -> int:
    return sum(len(line) + 1 for line in lines[:i])


SHEET_SECTIONS = [
    {"name": "header", "start": 0, "end": _offset(SHEET_LINES, 2) - 1},
    {
        "name": "profiles",
        "start": _offset(SHEET_LINES, 3),
        "end": _offset(SHEET_LINES, 5) - 1,
    },
    {"name": "abilities", "start": _offset(SHEET_LINES, 6), "end": len(SHEET_TEXT)},
]


def _layer(doc: str, text: str, **kw) -> TextLayer:
    record = build_record(
        doc_id=doc,
        title=kw.pop("title", "Fake Rulebook"),
        kind="core-rules",
        edition="1st",
        effective_date=None,
        role="primary",
        source_type="pdf",
        sources=[],
        extractor={"name": "fake"},
        text=text,
        **kw,
    )
    return TextLayer(record=record, text=text)


def count_words(text: str) -> int:
    return len(text.split())


DIM = 4096


def _buckets(text: str) -> dict[int, float]:
    out: dict[int, float] = {}
    for word in text.lower().split():
        b = zlib.crc32(word.encode("utf-8")) % DIM
        out[b] = out.get(b, 0.0) + 1.0
    return out


class FakeEmbedder:
    """以詞的雜湊當維度：dense 是正規化後的詞頻，sparse 是同一份詞頻。`truncate` 個段落回報為被截斷。"""

    def __init__(self, truncate: int = 0) -> None:
        self.truncate = truncate
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        dense = np.zeros((len(texts), DIM), dtype=np.float32)
        sparse = []
        for i, text in enumerate(texts):
            weights = _buckets(text)
            for b, w in weights.items():
                dense[i, b] = w
            dense[i, DIM - 1] += 0.01  # 避免零向量
            sparse.append(weights)
        dense /= np.linalg.norm(dense, axis=1, keepdims=True)
        truncated = tuple(range(min(self.truncate, len(texts))))
        return EmbeddingResult(dense=dense, sparse=sparse, truncated=truncated)


@dataclass
class FakeHit:
    idx: int
    doc: str
    start: int
    end: int
    tokens: int
    score: float


class FakeIndex:
    """在記憶體裡做精確搜尋的假 pgvector 索引（介面同 PgVectorIndex 用到的部分）。"""

    def __init__(self, name: str) -> None:
        self.name = name
        self.schema = er.DEFAULT_SCHEMA
        self.chunks: list | None = None
        self.meta: dict | None = None
        self.builds = 0

    def build(self, chunks, dense=None, sparse=None, edition_of=None):
        self.builds += 1
        self.chunks = list(chunks)
        self.dense = np.asarray(dense, dtype=np.float64)
        self.sparse = list(sparse)
        self.chunk_editions = [
            None if edition_of is None else edition_of[c.doc] for c in self.chunks
        ]
        return len(self.chunks)

    def set_editions(self, edition_of):
        missing = sorted({c.doc for c in self.chunks} - set(edition_of))
        if missing:
            raise ValueError(
                f"表裡的文件 {missing[0]!r} 不在 edition_of 裡，無法判斷版次"
            )
        self.chunk_editions = [edition_of[c.doc] for c in self.chunks]
        return len(self.chunks)

    def editions(self):
        out: dict = {}
        for chunk, edition in zip(self.chunks, self.chunk_editions, strict=True):
            entry = out.setdefault(edition, {"docs": set(), "chunks": 0})
            entry["docs"].add(chunk.doc)
            entry["chunks"] += 1
        return {
            edition: {"docs": len(entry["docs"]), "chunks": entry["chunks"]}
            for edition, entry in out.items()
        }

    def exists(self) -> bool:
        return self.chunks is not None

    def count(self) -> int:
        return len(self.chunks)

    def search(self, mode, query, k=None):
        if mode == "dense":
            q = np.asarray(query, dtype=np.float64)
            scores = self.dense @ q / np.linalg.norm(q)
            pairs = [(float(s), i) for i, s in enumerate(scores)]
        else:
            pairs = []
            for i, w in enumerate(self.sparse):
                s = sum(w.get(int(t), 0.0) * v for t, v in query.items())
                if s > 0:
                    pairs.append((s, i))
        pairs.sort(key=lambda p: (-p[0], p[1]))
        pairs = pairs[:k] if k is not None else pairs
        return [
            FakeHit(
                i,
                self.chunks[i].doc,
                self.chunks[i].start,
                self.chunks[i].end,
                self.chunks[i].tokens,
                s,
            )
            for s, i in pairs
        ]


@pytest.fixture
def fake_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "text"
    write_text_layer(root, _layer(PDF_DOC, PDF_TEXT))
    write_text_layer(
        root,
        _layer(SHEET_DOC, SHEET_TEXT, title="Fenwarden Skiff", sections=SHEET_SECTIONS),
    )
    monkeypatch.setenv("RULES_LAWYER_TEXT_ROOT", str(root))
    indexes: dict[str, FakeIndex] = {}
    embedder = FakeEmbedder()

    def open_index(name: str) -> FakeIndex:
        return indexes.setdefault(name, FakeIndex(name))

    def write_meta(index, meta):
        index.meta = json.loads(json.dumps(meta))

    monkeypatch.setattr(er, "make_token_counter", lambda: count_words)
    monkeypatch.setattr(er, "make_embedder", lambda: embedder)
    monkeypatch.setattr(er, "open_index", open_index)
    monkeypatch.setattr(er, "write_index_meta", write_meta)
    monkeypatch.setattr(er, "read_index_meta", lambda index: index.meta)
    er.reset()
    yield {"root": root, "indexes": indexes, "embedder": embedder}
    er.reset()


def _layers(root: Path) -> list:
    return [read_text_layer(root, doc) for doc in (SHEET_DOC, PDF_DOC)]


# ---------------------------------------------------------------- 參數與切塊


def test_table_name():
    assert er.table_name("s1", 256) == "chunks_s1_256"
    assert er.table_name("f2", 99) == "chunks_f2_99"


@pytest.mark.parametrize(
    ("chunker", "limit"),
    [("s2", 256), ("S1", 256), ("s1", 0), ("f2", True), ("f2", "9")],
)
def test_invalid_params(chunker, limit):
    with pytest.raises(ValueError):
        er.check_params(chunker, limit)
    with pytest.raises(ValueError):
        er.bm25("tide", chunker=chunker, limit=limit)


def test_default_params():
    assert er.DEFAULT_CHUNKER == "s1"
    assert er.DEFAULT_LIMIT == 256
    assert er.TOP_K == 100


def test_chunk_sets_use_the_t24_t25_chunkers(fake_env):
    layers = _layers(fake_env["root"])
    pattern = er.heading_pattern()
    assert pattern  # 讀自 corpora/w40k/corpus.toml

    s1 = er.chunk_set("s1", 8)
    expected_s1 = [
        c
        for layer in layers
        for c in chunk_document_structured(
            layer, count_tokens=count_words, heading_pattern=pattern, limit=8
        ).chunks
    ]
    assert list(s1.chunks) == expected_s1
    assert s1.sha256 == chunk_set_sha256(expected_s1)
    assert s1.over_limit == 0
    # 假 PDF 有三個標題行，s1 的 chunk 裡有帶條文的
    assert {c.section.label for c in s1.chunks if c.section is not None} >= {
        "MARSH STRIDE 01.01",
        "TIDE CHECK 01.02",
        "LANTERN DUTY 02.01",
    }

    f2 = er.chunk_set("f2", 8)
    expected_f2 = [
        c
        for layer in layers
        for c in chunk_document(layer, count_tokens=count_words, limit=8).chunks
    ]
    assert list(f2.chunks) == expected_f2
    assert all(c.section is None for c in f2.chunks)
    assert s1.sha256 != f2.sha256


# 有合併名單裡的段落（composition 之後接 points、leader）的假 datasheet，給 s1_merge 用
MERGE_DOC = "fake:datasheet:1st@2026-01-02"
MERGE_LINES = [
    "Reedguard Squad",
    "Faction: Tidewatch",
    "",
    "Unit composition",
    "five reedguards with poles",
    "",
    "Points",
    "five models cost forty",
    "",
    "Leader",
    "the marsh captain can lead",
    "",
    "Keywords",
    "infantry reedguard",
]
MERGE_TEXT = "\n".join(MERGE_LINES)


def _section(name: str, first: int, last: int) -> dict:
    return {
        "name": name,
        "start": _offset(MERGE_LINES, first),
        "end": _offset(MERGE_LINES, last) + len(MERGE_LINES[last]),
    }


MERGE_SECTIONS = [
    _section("header", 0, 1),
    _section("composition", 3, 4),
    _section("points", 6, 7),
    _section("leader", 9, 10),
    _section("keywords", 12, 13),
]

ABLATIONS = {
    "s1_noprefix": {"doc_prefix": False},
    "s1_noheading": {"heading_prefix": False},
    "s1_merge": {"merge_sections": ("points", "transport", "leader", "attached_by")},
}


def test_ablation_table_names():
    names = {er.table_name(c, 256) for c in ("s1", *ABLATIONS)}
    assert names == {
        "chunks_s1_256",
        "chunks_s1_noprefix_256",
        "chunks_s1_noheading_256",
        "chunks_s1_merge_256",
    }


@pytest.mark.parametrize(
    "chunker", ["noprefix", "s1-noprefix", "s1_merged", "S1_MERGE", "s1_nohead", ""]
)
def test_unknown_chunkers_are_rejected(chunker):
    with pytest.raises(ValueError):
        er.check_params(chunker, 256)
    with pytest.raises(ValueError):
        er.table_name(chunker, 256)


def test_ablation_chunk_sets(fake_env):
    root = fake_env["root"]
    write_text_layer(
        root,
        _layer(MERGE_DOC, MERGE_TEXT, title="Reedguard Squad", sections=MERGE_SECTIONS),
    )
    er.reset()
    assert er.merge_sections() == ("points", "transport", "leader", "attached_by")
    layers = [read_text_layer(root, doc) for doc in (SHEET_DOC, MERGE_DOC, PDF_DOC)]
    pattern = er.heading_pattern()
    s1 = er.chunk_set("s1", 8)
    hashes = {"s1": s1.sha256}
    for chunker, options in ABLATIONS.items():
        got = er.chunk_set(chunker, 8)
        expected = [
            c
            for layer in layers
            for c in chunk_document_structured(
                layer,
                count_tokens=count_words,
                heading_pattern=pattern,
                limit=8,
                **options,
            ).chunks
        ]
        assert [c.doc for c in got.chunks] == [c.doc for c in expected]
        assert list(got.chunks) == expected
        assert got.sha256 == chunk_set_sha256(expected)
        hashes[chunker] = got.sha256
    # 三個新的 chunker 各自切出和 s1 不同的 chunk 集合
    assert len(set(hashes.values())) == 4
    # 不加前綴、不重複標題行的範圍和 s1 相同
    for chunker in ("s1_noprefix", "s1_noheading"):
        got = er.chunk_set(chunker, 8)
        assert [(c.doc, c.start, c.end) for c in got.chunks] == [
            (c.doc, c.start, c.end) for c in s1.chunks
        ]
    # 合併：假 datasheet 的 points、leader 掛在 composition 底下
    merged = {
        c.section.label
        for c in er.chunk_set("s1_merge", 8).chunks
        if c.doc == MERGE_DOC
    }
    assert merged == {"header", "composition", "keywords"}


def test_s1_merge_requires_a_merge_list(fake_env, monkeypatch, tmp_path):
    corpus = tmp_path / "corpus.toml"
    corpus.write_text('[corpus]\nname = "x"\ndata_root = "data/x"\n', encoding="utf-8")
    monkeypatch.setattr(er, "CORPUS", corpus)
    er.reset()
    with pytest.raises(ValueError):
        er.chunk_set("s1_merge", 8)


def test_build_ablation_index_uses_its_own_table(fake_env, capsys):
    for chunker in ABLATIONS:
        assert bvi.main(["--chunker", chunker, "--limit", "8"]) == 0
    assert set(fake_env["indexes"]) == {
        "chunks_s1_noprefix_8",
        "chunks_s1_noheading_8",
        "chunks_s1_merge_8",
    }
    for chunker in ABLATIONS:
        index = fake_env["indexes"][er.table_name(chunker, 8)]
        assert index.meta["chunker"] == chunker
        assert index.meta["chunk_set_sha256"] == er.chunk_set(chunker, 8).sha256
        assert er.dense("tide", chunker=chunker, limit=8)


def test_build_rejects_unknown_chunker(fake_env):
    with pytest.raises(SystemExit):
        bvi.main(["--chunker", "s1_merged"])


def test_limit_changes_the_chunk_set(fake_env):
    small = er.chunk_set("f2", 6)
    large = er.chunk_set("f2", 30)
    assert len(small.chunks) > len(large.chunks)
    assert all(c.tokens <= 6 for c in small.chunks)
    # 快取依（chunker、limit）分開
    assert er.chunk_set("f2", 6) is small


def test_text_layers_digest_is_stable(fake_env):
    assert er.text_layers_digest() == er.text_layers_digest()
    assert len(er.text_layers_digest()) == 64


# ---------------------------------------------------------------- BM25


def test_bm25_returns_harness_results(fake_env):
    results = er.bm25("pebble", chunker="s1", limit=8)
    parsed = parse_results(results)
    assert [r.rank for r in parsed] == list(range(1, len(parsed) + 1))
    assert 0 < len(results) <= er.TOP_K
    top = results[0]
    text = PDF_TEXT[top["spans"][0][0] : top["spans"][0][1]]
    assert "pebble" in text
    assert top["doc"] == PDF_DOC


def test_bm25_with_cli_style_params(fake_env):
    # harness 的 --retriever-params 以 functools.partial(retrieve, **params) 傳入
    retrieve = functools.partial(er.bm25, **json.loads('{"chunker": "f2", "limit": 6}'))
    results = retrieve("current tide")
    f2 = er.chunk_set("f2", 6)
    spans = {(c.doc, c.start, c.end) for c in f2.chunks}
    assert results
    assert all((r["doc"], *r["spans"][0]) in spans for r in results)
    assert all(
        r["tokens"]
        == next(
            c.tokens
            for c in f2.chunks
            if c.start == r["spans"][0][0] and c.doc == r["doc"]
        )
        for r in results
    )


def test_bm25_is_deterministic(fake_env):
    first = er.bm25("unit holds tide", chunker="s1", limit=8)
    er.reset()
    assert er.bm25("unit holds tide", chunker="s1", limit=8) == first


# ---------------------------------------------------------------- 建索引與 dense／sparse


def test_build_then_dense_and_sparse(fake_env, tmp_path, capsys):
    out = tmp_path / "index.json"
    code = bvi.main(["--chunker", "s1", "--limit", "8", "--out", str(out)])
    assert code == bvi.EXIT_OK
    index = fake_env["indexes"]["chunks_s1_8"]
    chunks = er.chunk_set("s1", 8)
    assert index.builds == 1
    assert index.chunks == list(chunks.chunks)
    assert index.meta["chunks"] == len(chunks.chunks)
    assert index.meta["chunk_set_sha256"] == chunks.sha256
    assert index.meta["chunker"] == "s1" and index.meta["limit"] == 8

    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["chunks"] == len(chunks.chunks)
    assert report["chunk_set_sha256"] == chunks.sha256
    assert report["truncated"] == 0 and report["written"] is True
    printed = capsys.readouterr().out
    assert f"chunk 數：{len(chunks.chunks)}" in printed
    assert chunks.sha256 in printed

    # 查詢與某一塊放進索引的文字完全相同時，dense 的第 1 名就是那一塊
    target = next(c for c in chunks.chunks if "lantern" in c.text.lower())
    dense = er.dense(target.text, chunker="s1", limit=8)
    parse_results(dense)
    assert (dense[0]["doc"], dense[0]["spans"]) == (
        target.doc,
        [[target.start, target.end]],
    )
    assert dense[0]["tokens"] == target.tokens
    assert len(dense) == min(er.TOP_K, len(chunks.chunks))

    sparse = er.sparse("pebble", chunker="s1", limit=8)
    parse_results(sparse)
    assert sparse and all(r["score"] > 0 for r in sparse)
    assert any(
        "pebble" in c.text for c in chunks.chunks if c.start == sparse[0]["spans"][0][0]
    )


def test_dense_requires_a_built_index(fake_env):
    with pytest.raises(RuntimeError, match="build_vector_index"):
        er.dense("tide", chunker="f2", limit=8)


def test_dense_rejects_an_index_built_with_other_settings(fake_env):
    assert bvi.main(["--chunker", "f2", "--limit", "8"]) == bvi.EXIT_OK
    index = fake_env["indexes"]["chunks_f2_8"]
    index.meta = {**index.meta, "max_length": 8192}
    er.reset()
    with pytest.raises(RuntimeError, match="重建"):
        er.dense("tide", chunker="f2", limit=8)


def test_build_stops_when_chunks_are_truncated(fake_env, monkeypatch, capsys):
    monkeypatch.setattr(er, "make_embedder", lambda: FakeEmbedder(truncate=1))
    er.reset()
    assert bvi.main(["--chunker", "s1", "--limit", "8"]) == bvi.EXIT_TRUNCATED
    assert "chunks_s1_8" not in fake_env["indexes"]
    assert "embedding 被截斷的 chunk 數：1" in capsys.readouterr().out


def test_build_rejects_bad_limit(fake_env):
    assert bvi.main(["--chunker", "s1", "--limit", "0"]) == bvi.EXIT_USAGE


def test_embedding_settings_fit_the_chunks():
    # chunk 最多 DEFAULT_LIMIT 個 token（不含特殊 token），加上 CLS、EOS 不超過 max_length
    assert er.DEFAULT_LIMIT + 2 <= er.EMBEDDING.max_length
    assert er.EMBEDDING.model_name == "BAAI/bge-m3"


# ---------------------------------------------------------------- 版次（T36 的版本過濾）


def test_edition_of_comes_from_text_layer_records(fake_env):
    assert er.edition_of() == {PDF_DOC: "1st", SHEET_DOC: "1st"}


def test_current_edition_comes_from_corpus_config():
    """讀的是 repo 裡的語料設定（只有設定，不含語料）。"""
    er.reset()
    assert er.current_edition() == "11th"


def test_build_writes_editions(fake_env, monkeypatch, capsys):
    # 用 functools.cache 包起來：fixture 收尾時 er.reset() 會呼叫它的 cache_clear
    monkeypatch.setattr(er, "current_edition", functools.cache(lambda: "1st"))
    assert bvi.main(["--chunker", "s1", "--limit", "8"]) == bvi.EXIT_OK
    index = fake_env["indexes"]["chunks_s1_8"]
    assert set(index.chunk_editions) == {"1st"}
    printed = capsys.readouterr().out
    assert f"版次 1st：2 份文件、{len(index.chunks)} 個 chunk" in printed
    assert "現行版 1st：留下 2 份文件，排除 0 份" in printed


def test_set_editions_backfills_without_rebuilding(fake_env, capsys):
    """替舊的表補版次：不重建、不重算 embedding。"""
    assert bvi.main(["--chunker", "s1", "--limit", "8"]) == bvi.EXIT_OK
    index = fake_env["indexes"]["chunks_s1_8"]
    index.chunk_editions = [None] * len(index.chunks)  # 模擬 T36 之前建的表
    calls = fake_env["embedder"].calls
    capsys.readouterr()

    code = bvi.main(["--chunker", "s1", "--limit", "8", "--set-editions"])
    assert code == bvi.EXIT_OK
    assert index.builds == 1
    assert fake_env["embedder"].calls == calls
    assert set(index.chunk_editions) == {"1st"}
    printed = capsys.readouterr().out
    assert f"已補上版次（沒有重算向量）：{len(index.chunks)} 個 chunk" in printed
    # 現行版是 repo 語料設定的 11th，假文件都是 1st
    assert "現行版 11th：留下 0 份文件，排除 2 份" in printed


def test_set_editions_needs_an_existing_table(fake_env, capsys):
    code = bvi.main(["--chunker", "s1", "--limit", "8", "--set-editions"])
    assert code == bvi.EXIT_FAILED
    assert "沒有補上版次" in capsys.readouterr().err
