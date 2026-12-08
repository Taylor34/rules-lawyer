"""以 stdio 傳輸啟動 rules-lawyer 的 MCP server。

    uv run --group model python -m rules_lawyer.mcp_server [--corpus PATH] [--text-root PATH] [--preload]

- `--corpus`：語料設定，預設 corpora/w40k/corpus.toml。
- `--text-root`：文字層根目錄，預設環境變數 `RULES_LAWYER_TEXT_ROOT`，再來是 <data_root>/text。
- `--preload`：啟動後立刻在背景讀資料、切塊、連 pgvector，不等第一次查詢（模型仍在第一次查詢時載入）。

前提：pgvector 在執行且已有 chunks_s1_256、data/ 有文字層、GPU。用法、Claude Code 的設定與 VRAM 見 docs/mcp-server.md。
stdout 是 MCP 協定用的，訊息一律寫到 stderr。
"""

from __future__ import annotations

import argparse
import threading
from collections.abc import Sequence
from pathlib import Path

from rules_lawyer.retrieval import load_searcher

from .server import create_server, lazy


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m rules_lawyer.mcp_server",
        description="rules-lawyer 的 MCP server（stdio），提供 search_rules。",
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        default=None,
        help="語料設定，預設 corpora/w40k/corpus.toml",
    )
    parser.add_argument(
        "--text-root",
        type=Path,
        default=None,
        help="文字層根目錄，預設 RULES_LAWYER_TEXT_ROOT，再來是 <data_root>/text",
    )
    parser.add_argument(
        "--preload",
        action="store_true",
        help="啟動後立刻在背景讀資料與切塊，不等第一次查詢",
    )
    args = parser.parse_args(argv)

    searcher = lazy(lambda: load_searcher(args.corpus, text_root=args.text_root))
    if args.preload:
        threading.Thread(target=searcher, daemon=True).start()
    create_server(searcher).run("stdio")


if __name__ == "__main__":
    main()
