"""測試用的假檢索器。搜尋的對象是 fakes.py 的假文字層，不是任何真實語料。

chunk 的切法：有分頁的文件一頁一個 chunk，沒有分頁的文件整份一個 chunk。
token 數用空白分隔的字數代替。

- `lexical`：查詢整段出現在 chunk 裡的排最前面，其餘依共同字數排序，同分依文件與頁序。
- `reversed_lexical`：`lexical` 的排名倒過來，用來讓健全性檢查不合格。
- `only_card`：只回傳數據卡，用來製造與 `lexical` 勝負不同的題目。
- `broken`：rank 從 2 開始，用來測試格式錯誤。
- `chunks`：假的 chunk provider（給 `sanity --chunks`），回傳一份文件上面那種切法的 chunk。
- `lexical_over(chunks)`：和 `lexical` 同樣的排序，但搜尋的是另外給的一組 chunk，
  讓健全性檢查的測試可以換切法（例如把段落切斷）。
- `hybrid`：以 `lexical` 當詞彙那一路、`reversed_lexical` 當向量那一路組成的
  `rules_lawyer.retrieval.HybridRetriever`（T34），不需要 GPU 與 pgvector。
  RRF 的 k、每一路取幾筆與同分時優先的那一路可以用 `--retriever-params` 指定，
  例如 `'{"k": 10, "depth": 3, "priority": "lexical"}'`。

指令列用法（在 repo 根目錄）：

    uv run python -m eval.harness score tests/eval_harness/fixtures/example.toml \\
        --retriever tests.eval_harness.retrievers:lexical

    uv run python -m eval.harness score tests/eval_harness/fixtures/example.toml \\
        --retriever tests.eval_harness.retrievers:hybrid

    uv run python -m eval.harness sanity tests/eval_harness/fixtures/example.toml \\
        --retriever tests.eval_harness.retrievers:lexical \\
        --text-layers tests.eval_harness.fakes:provider \\
        --chunks tests.eval_harness.retrievers:chunks
"""

import re
from typing import Any

from rules_lawyer.retrieval import (
    DEFAULT_PRIORITY,
    DEFAULT_RRF_K,
    HybridRetriever,
)

from .fakes import LAYERS


def _chunks() -> list[tuple[str, int, int, str]]:
    chunks = []
    for doc, layer in LAYERS.items():
        if layer.pages is None:
            chunks.append((doc, 0, len(layer.text), layer.text))
            continue
        for page in layer.pages:
            chunks.append(
                (doc, page.start, page.end, layer.text[page.start : page.end])
            )
    return chunks


CHUNKS = _chunks()


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


type FakeChunk = tuple[str, int, int, str]


def _ranked(
    query: str, limit: int, chunks: list[FakeChunk] | None = None
) -> list[FakeChunk]:
    query_words = _words(query)

    def key(item: tuple[int, FakeChunk]) -> tuple[int, int, int]:
        order, (_, _, _, text) = item
        contains = 1 if query in text else 0
        return (-contains, -len(query_words & _words(text)), order)

    ordered = sorted(enumerate(CHUNKS if chunks is None else chunks), key=key)
    return [chunk for _, chunk in ordered][:limit]


def chunks(doc_id: str) -> list[dict[str, Any]] | None:
    """假的 chunk provider：`CHUNKS` 裡這份文件的 chunk；沒有這份文件時回傳 None。"""
    found = [
        {"doc": doc, "start": start, "end": end, "text": text}
        for doc, start, end, text in CHUNKS
        if doc == doc_id
    ]
    return found or None


def lexical_over(chunk_list: list[FakeChunk]):
    """和 `lexical` 同樣排序、但搜尋 `chunk_list` 的檢索器。"""

    def retrieve(query: str, limit: int = 10) -> list[dict[str, Any]]:
        return _as_results(_ranked(query, limit, chunk_list))

    return retrieve


def _as_results(chunks: list[tuple[str, int, int, str]]) -> list[dict[str, Any]]:
    return [
        {
            "rank": rank,
            "doc": doc,
            "spans": [[start, end]],
            "tokens": len(text.split()),
        }
        for rank, (doc, start, end, text) in enumerate(chunks, start=1)
    ]


def lexical(query: str, limit: int = 10) -> list[dict[str, Any]]:
    return _as_results(_ranked(query, limit))


def reversed_lexical(query: str, limit: int = 10) -> list[dict[str, Any]]:
    return _as_results(list(reversed(_ranked(query, limit))))


def only_card(query: str) -> list[dict[str, Any]]:
    return _as_results(
        [chunk for chunk in CHUNKS if chunk[1] == 0 and "cards" in chunk[0]]
    )


def broken(query: str) -> list[dict[str, Any]]:
    results = lexical(query)
    for result in results:
        result["rank"] += 1
    return results


def hybrid(
    query: str,
    limit: int = 10,
    *,
    k: int | float = DEFAULT_RRF_K,
    depth: int | dict[str, int] = 10,
    priority: str = DEFAULT_PRIORITY,
) -> list[dict[str, Any]]:
    """`lexical` 與 `reversed_lexical` 兩路以 RRF 融合，回傳前 `limit` 筆。"""
    retriever = HybridRetriever(
        lexical, reversed_lexical, k=k, depth=depth, top_k=limit, priority=priority
    )
    return retriever(query)
