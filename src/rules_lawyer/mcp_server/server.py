"""MCP server 與 `search_rules` 工具。

`create_server(searcher)` 的 `searcher` 是一個不帶參數、回傳 `rules_lawyer.retrieval.RuleSearcher`
（或有同樣 `search(query, k)` 與 `edition` 的物件）的函式：

- 正式啟動時是 `lazy(load_searcher)`：第一次呼叫工具時才讀資料、切塊、連 pgvector（約 20 秒），
  模型在第一次查詢時載入；之後重用同一個檢索器。
- 測試時傳回假的檢索器（tests/mcp_server/），不需要 GPU 與 pgvector。

依賴方向：只 import `rules_lawyer.retrieval`（與 MCP SDK、標準函式庫）。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from rules_lawyer.retrieval import DEFAULT_SEARCH_K

SERVER_NAME = "rules-lawyer"
log = logging.getLogger(__name__)
# search_rules 一次最多回傳幾筆（C8 的 rerank 輸出 100 筆）
MAX_K = 100

INSTRUCTIONS = (
    "Warhammer 40,000 規則書、勘誤與 datasheet 的檢索。用 search_rules 查詢，"
    "每筆結果附文件 ID、版次與字元範圍，引用時請附上這三項。"
)

SEARCH_RULES_DESCRIPTION = """\
Search the rules corpus (Warhammer 40,000 core rules, rules updates and datasheets) and
return the most relevant passages, best first.

Retrieval: BM25 + bge-m3 dense (100 each), fused with RRF (k=60), reranked by
bge-reranker-v2-m3. Only documents of the current edition are searched.

Each hit has: doc (document ID), edition, spans ([[start, end]] character offsets in the
document's text layer, end exclusive), tokens, score (reranker score, higher is better)
and text (the passage, prefixed with the document title and section heading).
Cite doc, edition and spans when you use a passage."""


class Hit(TypedDict):
    rank: int
    doc: str
    edition: str
    spans: list[list[int]]
    tokens: int
    score: float
    text: str


class SearchRulesResult(TypedDict):
    edition_filter: str | None
    hits: list[Hit]


def lazy(factory: Callable[[], Any]) -> Callable[[], Any]:
    """第一次呼叫時才執行 `factory`，之後回傳同一個結果；多個請求同時進來時只建一次。
    `factory` 失敗時不快取，下一次呼叫會重試。"""
    lock = threading.Lock()
    built: list[Any] = []

    def get() -> Any:
        with lock:
            if not built:
                built.append(factory())
            return built[0]

    return get


def create_server(searcher: Callable[[], Any]) -> MCPServer:
    """建立提供 `search_rules` 的 MCP server。"""
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)

    @server.tool(description=SEARCH_RULES_DESCRIPTION)
    def search_rules(
        query: Annotated[str, Field(min_length=1, description="The rules question.")],
        k: Annotated[
            int, Field(ge=1, le=MAX_K, description="Number of passages to return.")
        ] = DEFAULT_SEARCH_K,
    ) -> SearchRulesResult:
        try:
            found = searcher()
            hits = found.search(query, k)
        except Exception as e:
            # SDK 對非 ToolError 的例外只回「Error executing tool」；轉成 ToolError，client 才看得到
            # 原因（例如索引表不存在、pgvector 沒啟動）。完整的 traceback 寫進 server 的 log（stderr）。
            log.exception("search_rules 失敗")
            raise ToolError(f"{type(e).__name__}: {e}") from e
        return {"edition_filter": found.edition, "hits": hits}

    return server
