"""retrieval/search.py 的測試（T42）：組裝函式 `build_searcher` 與 `RuleSearcher`。

不需要 GPU、pgvector 與真實語料：

- 文字層是這裡自編的三份假文件（舊版、新版的規則書各一份，加一份新版的 datasheet），
  切塊用真的切塊器 B（`make_chunks`），token 數換成數空白分隔的詞。
- embedder 換成以詞的雜湊當維度的假向量，pgvector 索引換成在記憶體裡做精確搜尋的假索引，
  reranker 換成數查詢與 chunk 共有幾個詞的假打分器。BM25、RRF、rerank 的排序、版本過濾
  與結果的組裝都是真的程式。
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np
import pytest

from rules_lawyer.ingest import chunk_set_sha256
from rules_lawyer.ingest.textlayer import TextLayer, build_record
from rules_lawyer.retrieval import (
    EmbeddingResult,
    RuleSearcher,
    SearchSettings,
    build_searcher,
)
from rules_lawyer.retrieval.search import check_index, default_text_root, make_chunks

OLD_DOC = "fake:rulebook:1st@2025-01-01"
NEW_DOC = "fake:rulebook:2nd@2026-01-01"
SHEET_DOC = "fake:datasheet:2nd@2026-01-01"
CURRENT = "2nd"

# 標題樣式：整行大寫加「兩位數.兩位數」的條號（和 corpora/w40k/corpus.toml 的樣式同一類）
HEADING = r"^[A-Z][A-Z ]* \d{2}\.\d{2}$"

# 舊版與新版的同一條規則用了相同的詞，關掉版本過濾時兩版都會被查到
OLD_TEXT = "\n".join(
    [
        "MARSH STRIDE 01.01",
        "glimmer units wade through reeds and pay two tide tokens",
        "TIDE CHECK 01.02",
        "roll a pebble against the moon to hold the causeway",
    ]
)
NEW_TEXT = "\n".join(
    [
        "MARSH STRIDE 01.01",
        "glimmer units wade through reeds and pay one tide token",
        "TIDE CHECK 01.02",
        "roll two pebbles against the moon to hold the causeway",
        "LANTERN DUTY 02.01",
        "lantern bearers light the causeway at dusk",
    ]
)
SHEET_LINES = [
    "Fenwarden Skiff",
    "",
    "Abilities",
    "Skiff Drift: the skiff wades through reeds with the tide",
]
SHEET_TEXT = "\n".join(SHEET_LINES)
SHEET_SECTIONS = [
    {"name": "header", "start": 0, "end": len(SHEET_LINES[0])},
    {
        "name": "abilities",
        "start": len(SHEET_LINES[0]) + 2,
        "end": len(SHEET_TEXT),
    },
]

EDITION_OF = {OLD_DOC: "1st", NEW_DOC: CURRENT, SHEET_DOC: CURRENT}


def _layer(doc: str, text: str, edition: str, **kw) -> TextLayer:
    record = build_record(
        doc_id=doc,
        title=kw.pop("title", "Fake Rulebook"),
        kind="core-rules",
        edition=edition,
        effective_date=None,
        role="primary" if edition == CURRENT else "superseded",
        source_type="pdf",
        sources=[],
        extractor={"name": "fake"},
        text=text,
        **kw,
    )
    return TextLayer(record=record, text=text)


LAYERS = [
    _layer(OLD_DOC, OLD_TEXT, "1st"),
    _layer(NEW_DOC, NEW_TEXT, CURRENT),
    _layer(
        SHEET_DOC, SHEET_TEXT, CURRENT, title="Fenwarden Skiff", sections=SHEET_SECTIONS
    ),
]
TEXTS = {layer.doc: layer.text for layer in LAYERS}


def count_words(text: str) -> int:
    return len(text.split())


DIM = 2048


def _vector(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float64)
    for word in text.lower().split():
        v[zlib.crc32(word.encode("utf-8")) % DIM] += 1.0
    v[DIM - 1] += 0.01  # 避免零向量
    return v / np.linalg.norm(v)


class FakeEmbedder:
    def encode(self, texts):
        dense = np.stack([_vector(t) for t in texts])
        return EmbeddingResult(dense=dense, sparse=[{} for _ in texts])


@dataclass
class FakeHit:
    idx: int
    doc: str
    start: int
    end: int
    tokens: int
    score: float


class FakeIndex:
    """在記憶體裡做 dense 精確搜尋的假索引（介面同 PgVectorIndex 用到的部分）。"""

    schema = "rules_lawyer"
    name = "chunks_s1_256"

    def __init__(self, chunks, edition_of) -> None:
        self.chunks = list(chunks)
        self.chunk_editions = [edition_of[c.doc] for c in self.chunks]
        self.dense = np.stack([_vector(c.text) for c in self.chunks])
        self.present = True

    def editions(self):
        out: dict = {}
        for chunk, edition in zip(self.chunks, self.chunk_editions, strict=True):
            entry = out.setdefault(edition, {"docs": set(), "chunks": 0})
            entry["docs"].add(chunk.doc)
            entry["chunks"] += 1
        return {
            e: {"docs": len(v["docs"]), "chunks": v["chunks"]} for e, v in out.items()
        }

    def exists(self) -> bool:
        return self.present

    def count(self) -> int:
        return len(self.chunks)

    def search(self, mode, query, k=None, *, edition=None):
        assert mode == "dense"
        scores = self.dense @ np.asarray(query, dtype=np.float64)
        pairs = [(float(s), i) for i, s in enumerate(scores)]
        if edition is not None:  # 和 PgVectorIndex 一樣在取前 k 筆之前過濾
            pairs = [(s, i) for s, i in pairs if self.chunk_editions[i] == edition]
        pairs.sort(key=lambda p: (-p[0], p[1]))
        pairs = pairs[:k] if k is not None else pairs
        return [
            FakeHit(i, c.doc, c.start, c.end, c.tokens, s)
            for s, i in pairs
            for c in [self.chunks[i]]
        ]


class FakeScorer:
    """分數是查詢與 chunk 共有的詞數。"""

    max_length = 10_000

    def score(self, pairs):
        return [
            float(len(set(q.lower().split()) & set(t.lower().split())))
            for q, t in pairs
        ]

    def count_tokens(self, pairs):
        return [count_words(q) + count_words(t) for q, t in pairs]


@pytest.fixture(scope="module")
def chunks():
    return make_chunks(LAYERS, count_words, heading_pattern=HEADING, limit=12)


def _searcher(chunks, **settings) -> RuleSearcher:
    return build_searcher(
        chunks,
        EDITION_OF,
        index=FakeIndex(chunks, EDITION_OF),
        embedder=FakeEmbedder(),
        scorer=FakeScorer(),
        current_edition=CURRENT,
        settings=SearchSettings(**settings),
    )


QUERY = "glimmer units wade through reeds tide token"


def test_chunks_cover_all_docs(chunks):
    assert {c.doc for c in chunks} == set(EDITION_OF)
    assert len(chunks) >= 5


def test_hits_have_doc_edition_position_and_text(chunks):
    searcher = _searcher(chunks)
    hits = searcher.search(QUERY, 3)
    assert [h["rank"] for h in hits] == [1, 2, 3]
    by_key = {(c.doc, c.start, c.end): c for c in chunks}
    for hit in hits:
        assert set(hit) == {
            "rank",
            "doc",
            "edition",
            "spans",
            "tokens",
            "score",
            "text",
        }
        assert hit["edition"] == EDITION_OF[hit["doc"]]
        [[start, end]] = hit["spans"]
        assert 0 <= start < end <= len(TEXTS[hit["doc"]])
        chunk = by_key[(hit["doc"], start, end)]
        # 文字是 chunk 的文字（前綴加範圍內的原文），範圍內的原文一定在裡面
        assert hit["text"] == chunk.text
        assert TEXTS[hit["doc"]][start:end] in hit["text"]
        assert hit["tokens"] == chunk.tokens
        assert isinstance(hit["score"], float)
    # 最相關的是新版規則書裡「涉水」那一段
    assert hits[0]["doc"] == NEW_DOC
    assert "wade" in hits[0]["text"]
    # 依 rerank 分數由高到低
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_version_filter_on_returns_only_current_edition(chunks):
    searcher = _searcher(chunks)
    assert searcher.edition == CURRENT
    hits = searcher.search(QUERY, 100)
    assert hits
    assert {h["edition"] for h in hits} == {CURRENT}
    assert OLD_DOC not in {h["doc"] for h in hits}


def test_version_filter_off_includes_other_editions(chunks):
    # 對照組：同一個查詢在過濾關閉時會查到舊版，上一個測試的結果才代表過濾有作用
    searcher = _searcher(chunks, version_filter=False)
    assert searcher.edition is None
    hits = searcher.search(QUERY, 100)
    assert OLD_DOC in {h["doc"] for h in hits}
    assert {h["edition"] for h in hits} == {"1st", CURRENT}


def test_version_filter_needs_current_edition(chunks):
    with pytest.raises(ValueError, match="current_edition"):
        build_searcher(
            chunks,
            EDITION_OF,
            index=FakeIndex(chunks, EDITION_OF),
            embedder=FakeEmbedder(),
            scorer=FakeScorer(),
            current_edition=None,
        )


def test_unknown_document_edition_is_an_error(chunks):
    partial = {NEW_DOC: CURRENT, SHEET_DOC: CURRENT}
    with pytest.raises(ValueError, match="不在 edition_of 裡"):
        build_searcher(
            chunks,
            partial,
            index=FakeIndex(chunks, EDITION_OF),
            embedder=FakeEmbedder(),
            scorer=FakeScorer(),
            current_edition=CURRENT,
        )


@pytest.mark.parametrize("k", [0, -1, 101, True, 2.0])
def test_search_rejects_bad_k(chunks, k):
    with pytest.raises(ValueError, match="k 要是"):
        _searcher(chunks).search(QUERY, k)


def test_max_k_is_min_of_settings_and_tool_limit(chunks):
    # 設定的筆數比 search_rules 宣告的上限（100）大時，k 的上限以工具為準
    large = _searcher(chunks, depth=200, fused=200, candidates=200)
    assert large.max_k == 100
    with pytest.raises(ValueError, match="k 要是 1 到 100 的整數"):
        large.search(QUERY, 101)
    # 設定比較小時照設定
    small = _searcher(chunks, fused=40, candidates=20)
    assert small.max_k == 20


@pytest.mark.parametrize("query", ["", "   ", None])
def test_search_rejects_empty_query(chunks, query):
    with pytest.raises(ValueError, match="query"):
        _searcher(chunks).search(query, 3)


def test_settings_default_is_c8():
    s = SearchSettings()
    assert (s.chunker, s.limit, s.table) == ("s1", 256, "chunks_s1_256")
    assert (s.rrf_k, s.depth, s.fused, s.candidates) == (60, 100, 100, 100)
    assert s.version_filter is True
    assert (s.embedding.model_name, s.embedding.max_length) == ("BAAI/bge-m3", 512)
    with pytest.raises(ValueError, match="s1"):
        SearchSettings(chunker="f2")


def _meta(chunks, **override):
    meta = {
        "chunker": "s1",
        "limit": 256,
        "chunks": len(chunks),
        "chunk_set_sha256": chunk_set_sha256(chunks),
        "model": "BAAI/bge-m3",
        "max_length": 512,
    }
    meta.update(override)
    return meta


def test_check_index_accepts_matching_table(chunks):
    check_index(FakeIndex(chunks, EDITION_OF), _meta(chunks), chunks, SearchSettings())


@pytest.mark.parametrize(
    "override",
    [{"chunk_set_sha256": "0" * 64}, {"limit": 512}, {"max_length": 2048}],
)
def test_check_index_rejects_other_settings(chunks, override):
    with pytest.raises(RuntimeError, match="重建"):
        check_index(
            FakeIndex(chunks, EDITION_OF),
            _meta(chunks, **override),
            chunks,
            SearchSettings(),
        )


def test_check_index_rejects_missing_table_and_meta(chunks):
    index = FakeIndex(chunks, EDITION_OF)
    with pytest.raises(RuntimeError, match="重建"):
        check_index(index, None, chunks, SearchSettings())
    index.present = False
    with pytest.raises(RuntimeError, match="不存在"):
        check_index(index, _meta(chunks), chunks, SearchSettings())


def test_default_text_root(monkeypatch, tmp_path):
    monkeypatch.setenv("RULES_LAWYER_TEXT_ROOT", str(tmp_path))
    assert default_text_root("data/w40k") == tmp_path
    monkeypatch.delenv("RULES_LAWYER_TEXT_ROOT")
    root = default_text_root("data/w40k")
    assert root.parts[-3:] == ("data", "w40k", "text")
    assert root.is_absolute()
