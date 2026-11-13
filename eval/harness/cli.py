"""評測框架的指令列工具。在 repo 根目錄執行：

    uv run python -m eval.harness validate <評測集檔案>

用法與結束碼見 README.md。
"""

import argparse
import importlib
import sys
from collections.abc import Sequence
from pathlib import Path

from .textlayer import TextLayerProvider
from .validator import Report, count_by_type, validate_file

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


class _UsageError(Exception):
    """參數或輸入有問題，無法開始檢查。"""


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m eval.harness", description="評測框架的指令列工具"
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="指令")
    validate = commands.add_parser(
        "validate",
        help="檢查評測集檔案",
        description="檢查評測集檔案。沒有 --text-layers 時只做結構與規則檢查。",
    )
    validate.add_argument("path", type=Path, help="評測集檔案（TOML）")
    validate.add_argument(
        "--text-layers",
        metavar="模組:函式",
        help="提供文字層的函式（輸入完整文件 ID，回傳 TextLayer 或 None），"
        "例如 tests.eval_harness.fakes:provider；有給才檢查位置",
    )
    validate.add_argument(
        "--full-quota",
        action="store_true",
        help="每個類型的總數、dev、test 都要剛好等於配額（1.0.0 定版時用）",
    )
    args = parser.parse_args(argv)

    try:
        provider = _load_provider(args.text_layers) if args.text_layers else None
        report = validate_file(
            args.path, text_layers=provider, require_full_quota=args.full_quota
        )
    except (_UsageError, OSError) as error:
        print(f"無法檢查：{error}", file=sys.stderr)
        return EXIT_USAGE

    _print_report(args.path, report)
    return EXIT_OK if report.ok else EXIT_INVALID


def _load_provider(spec: str) -> TextLayerProvider:
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise _UsageError(f"--text-layers 的格式是「模組:函式」：{spec!r}")
    try:
        provider = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as error:
        raise _UsageError(f"載入 --text-layers {spec!r} 失敗：{error}") from error
    if not callable(provider):
        raise _UsageError(f"--text-layers {spec!r} 不是可呼叫的函式")
    return provider


def _print_report(path: Path, report: Report) -> None:
    print(f"檔案：{path}")
    if report.file_sha256:
        print(f"sha256：{report.file_sha256}")

    dataset = report.dataset
    if dataset is None:
        print("結構有錯誤，split、配額與位置都沒有檢查。")
    else:
        meta = dataset.meta
        print(f"評測集：{meta.name} {meta.version}（schema {meta.schema}）")
        statuses = [question.status for question in dataset.all_questions]
        print(
            f"題數：{len(statuses)}（draft {statuses.count('draft')}、"
            f"ready {statuses.count('ready')}、retired {statuses.count('retired')}）"
        )
        print("各類型的題數／配額（不含 retired）：")
        for count in count_by_type(dataset):
            quota = count.quota
            print(
                f"  {count.type:<13} 總數 {count.total}/{quota.total}"
                f"  dev {count.dev}/{quota.dev}  test {count.test}/{quota.test}"
            )
        if report.positions_checked:
            print("位置：已對照文字層檢查。")
        else:
            print("位置：沒有提供文字層（--text-layers），未對照文字層檢查。")

    if report.issues:
        print()
    for issue in report.issues:
        print(issue)
    print()
    verdict = "通過" if report.ok else "未通過"
    print(
        f"結果：{verdict}（{len(report.errors)} 個錯誤、{len(report.warnings)} 個警告）"
    )
