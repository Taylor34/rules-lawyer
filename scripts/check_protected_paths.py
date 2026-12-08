"""受保護路徑檢查：擋下 bot 動到受保護路徑，以及混合受保護路徑與其他路徑的 PR。

輸入是一個 PR 的「變更檔案清單」與「commit 作者清單」，規則：

1. 有 bot 的 commit，且動到受保護路徑 → 失敗。
2. 同一個 PR 同時動到受保護路徑與其他路徑 → 失敗（不論作者）。
3. 動到受保護路徑但沒有任何作者資料 → 失敗（無法確認不是 bot）。
4. 其餘（人只動受保護路徑、完全不動受保護路徑）→ 通過。

受保護路徑與 bot 作者列在設定檔（預設 `.github/protected-paths.json`），不寫死在程式裡。
判斷 bot 以作者 email 比對（不分大小寫）；路徑比對以前綴為準，同樣不分大小寫，
避免在大小寫不敏感的檔案系統上用 `Notebooks/` 之類的寫法繞過。

本腳本只用標準函式庫，且須能在 Python 3.9 執行（見 pyproject.toml 的 per-file-target-version）。
用法見 scripts/README.md 的 check_protected_paths.py 一節。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = (
    Path(__file__).resolve().parent.parent / ".github" / "protected-paths.json"
)

REASON_BOT = "bot 的 commit 動到受保護路徑"
REASON_MIXED = "同一個 PR 混合受保護路徑與其他路徑"
REASON_NO_AUTHOR = "動到受保護路徑但沒有 commit 作者資料，無法確認不是 bot"


@dataclass(frozen=True)
class Config:
    protected_paths: tuple[str, ...]
    bot_emails: frozenset[str]


@dataclass(frozen=True)
class Result:
    protected: tuple[str, ...]
    others: tuple[str, ...]
    bot_authors: tuple[str, ...]
    reasons: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.reasons


def normalize_path(path: str) -> str:
    """統一分隔符號並去掉開頭的 `./` 與 `/`。"""
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def parse_email(author: str) -> str:
    """從 `Name <email>` 或單純的 email 取出小寫 email。"""
    author = author.strip()
    start = author.rfind("<")
    if start != -1 and author.endswith(">"):
        author = author[start + 1 : -1]
    return author.strip().lower()


def is_protected(path: str, prefixes: Iterable[str]) -> bool:
    folded = normalize_path(path).casefold()
    for prefix in prefixes:
        prefix = prefix.casefold()
        if folded.startswith(prefix) or folded == prefix.rstrip("/"):
            return True
    return False


def load_config(path: Path) -> Config:
    """讀取設定檔；格式錯誤時丟出 ValueError。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"設定檔不是合法的 JSON：{path}（{e}）") from e
    if not isinstance(data, dict):
        raise ValueError(f"設定檔頂層必須是物件：{path}")

    raw_paths = data.get("protected_paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ValueError("設定檔的 protected_paths 必須是非空的字串陣列")
    prefixes = []
    for p in raw_paths:
        if not isinstance(p, str) or not normalize_path(p).strip("/"):
            raise ValueError(f"protected_paths 含無效項目：{p!r}")
        prefixes.append(normalize_path(p).rstrip("/") + "/")

    raw_bots = data.get("bot_authors")
    if not isinstance(raw_bots, list):
        raise ValueError("設定檔的 bot_authors 必須是陣列")
    emails = set()
    for b in raw_bots:
        email = b.get("email") if isinstance(b, dict) else None
        if not isinstance(email, str) or "@" not in email:
            raise ValueError(f"bot_authors 每一項都要有 email：{b!r}")
        emails.add(parse_email(email))

    return Config(protected_paths=tuple(prefixes), bot_emails=frozenset(emails))


def check(
    changed_files: Iterable[str], authors: Iterable[str], config: Config
) -> Result:
    """依變更檔案清單與 commit 作者判斷是否通過。"""
    files = sorted({normalize_path(f) for f in changed_files if f.strip()})
    author_list = [a for a in authors if a.strip()]

    protected = tuple(f for f in files if is_protected(f, config.protected_paths))
    others = tuple(f for f in files if not is_protected(f, config.protected_paths))
    bot_authors = tuple(
        sorted({a.strip() for a in author_list if parse_email(a) in config.bot_emails})
    )

    reasons = []
    if protected:
        if bot_authors:
            reasons.append(REASON_BOT)
        if others:
            reasons.append(REASON_MIXED)
        if not author_list:
            reasons.append(REASON_NO_AUTHOR)

    return Result(
        protected=protected,
        others=others,
        bot_authors=bot_authors,
        reasons=tuple(reasons),
    )


def read_entries(path: str, null: bool) -> list[str]:
    """讀取清單檔；`-` 代表 stdin。`null=True` 時以 NUL 分隔且不修剪空白。"""
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    if null:
        return [e for e in text.split("\0") if e]
    return [line.strip() for line in text.splitlines() if line.strip()]


def format_report(result: Result) -> str:
    lines = [f"受保護路徑內的變更：{len(result.protected)} 個檔案"]
    lines += [f"  {f}" for f in result.protected]
    lines.append(f"其他路徑的變更：{len(result.others)} 個檔案")
    if result.bot_authors:
        lines.append("bot 作者：" + "、".join(result.bot_authors))
    if result.ok:
        lines.append("結果：通過")
    else:
        lines.append("結果：失敗")
        lines += [f"  - {r}" for r in result.reasons]
        if REASON_MIXED in result.reasons:
            lines.append("  受保護路徑的變更請單獨開 PR，由人提交。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="檢查 PR 是否違反受保護路徑規則。")
    parser.add_argument(
        "--files-from", required=True, help="變更檔案清單（一行一個路徑；- 代表 stdin）"
    )
    parser.add_argument(
        "--authors-from",
        required=True,
        help="commit 作者清單（一行一位，`Name <email>` 或 email；- 代表 stdin）",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"設定檔路徑（預設 {DEFAULT_CONFIG}）",
    )
    parser.add_argument(
        "-z",
        "--null",
        action="store_true",
        help="兩份清單都以 NUL 分隔（搭配 git 的 -z）",
    )
    args = parser.parse_args(argv)

    if args.files_from == "-" and args.authors_from == "-":
        parser.error("--files-from 與 --authors-from 不能同時是 stdin")

    try:
        config = load_config(args.config)
        files = read_entries(args.files_from, args.null)
        authors = read_entries(args.authors_from, args.null)
    except (OSError, ValueError) as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2

    result = check(files, authors, config)
    print(format_report(result))
    if not result.ok and os.environ.get("GITHUB_ACTIONS") == "true":
        print("::error title=受保護路徑檢查::" + "；".join(result.reasons))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
