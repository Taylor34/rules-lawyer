"""mcp_server：把 retrieval 的檢索能力包成 MCP server（T42）。

只是薄殼：tool handler 只檢查呼叫的形式、呼叫 `rules_lawyer.retrieval` 的函式、把結果原樣交出去，
不寫檢索、排序或過濾的邏輯（CLAUDE.md「依賴方向」：mcp_server 只能依賴 retrieval）。

- `server.py`：`create_server(searcher)` 建立 MCP server，提供工具 `search_rules`。
- `__main__.py`：`python -m rules_lawyer.mcp_server`，以 stdio 傳輸啟動，用法見 docs/mcp-server.md。
"""

from .server import SERVER_NAME, create_server, lazy

__all__ = ["SERVER_NAME", "create_server", "lazy"]
