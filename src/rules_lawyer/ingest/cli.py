"""ingest 的命令列介面。

用法（在 repo 根目錄）：

    uv run python -m rules_lawyer.ingest --corpus corpora/w40k/corpus.toml

輸出只有統計（頁數、字元數、雜湊、datasheet 數），不含語料原文。
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .run import ingest_corpus


def _print_report(report: dict[str, Any]) -> None:
    print(f"語料：{report['corpus']}")
    print(f"文字層目錄：{report['text_root']}")
    for item in report["pdf"]:
        print(f"[pdf] {item['doc']}")
        print(f"    頁數 {item['pages']}，字元數 {item['chars']}")
        print(f"    文字 sha256 {item['text_sha256']}")
    for item in report["csv"]:
        print(f"[csv] {item['id_prefix']}@{item['version']}（{item['edition']}）")
        print(f"    Last_update {item['last_update']}")
        print(
            f"    datasheet {item['datasheets']} 張，陣營 {item['factions']} 個"
            f"（其中有 datasheet 的 {item['factions_with_datasheets']} 個），"
            f"字元數合計 {item['chars']}"
        )
        print(f"    子表中找不到 datasheet 而略過的列：{item['orphan_rows'] or '無'}")
        print(
            f"    找不到陣營的 datasheet {item['unknown_factions']} 張，"
            f"找不到連結目標的能力 {item['unresolved_abilities']} 筆"
        )
        print(f"    不認得的 HTML 標籤：{item['unknown_html_tags'] or '無'}")
        print(f"    這一組文字層的總雜湊 {item['digest']}")
    print(f"共 {report['documents']} 份文件，總雜湊 {report['digest']}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rules_lawyer.ingest",
        description="依語料設定抽出固定的文字層與紀錄，寫到 <data_root>/text/。",
    )
    parser.add_argument(
        "--corpus", type=Path, required=True, help="語料設定檔（corpus.toml）"
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="repo 根目錄；設定檔裡的 data_root、manifest 以它為基準（預設：目前目錄）",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="文字層的根目錄（預設：<data_root>/text）",
    )
    parser.add_argument(
        "--only", choices=("pdf", "csv"), default=None, help="只處理 PDF 或只處理 CSV"
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 輸出統計")
    args = parser.parse_args(argv)

    only = frozenset({args.only}) if args.only else frozenset({"pdf", "csv"})
    try:
        report = ingest_corpus(
            args.corpus, repo_root=args.repo_root, out=args.out, only=only
        )
    except (ValueError, OSError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)
    return 0
