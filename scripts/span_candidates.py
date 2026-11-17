"""標註輔助：在文字層上找出候選的字元範圍，印出可以貼進評測集的位置欄位。

用法與參數見 scripts/README.md 的「span_candidates.py」一節。在 repo 根目錄執行：

    uv run python scripts/span_candidates.py --text-layers 模組:函式 --doc <文件 ID> \\
        (--keyword <關鍵字> | --page <頁> [--paragraph <段>])

- 只讀文字層，不寫任何檔案；不會動 `eval/dataset/`。
- 候選一律是一個「段落」，頭尾已去掉空白字元、不跨頁，`check` 用
  `eval.harness.span_check` 算，與 validator 一致（ADR-0001 第 3 節）。
- 段落的切法見 `split_paragraphs()`。它是啟發式的，人工標註時要依預覽再縮小範圍：
  評測集只標回答所需的最少文字。
- stdout 只有可以貼上的欄位；文字預覽印在 stderr（`--no-preview` 關掉），
  所以把 stdout 導到檔案或剪貼簿時不會混進語料原文。
"""

from __future__ import annotations

import argparse
import bisect
import importlib
import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

# scripts/ 不是套件：以 `python scripts/span_candidates.py` 執行時 sys.path[0] 是 scripts/，
# 要把 repo 根目錄加進去，才能 import eval.harness 與 tests.eval_harness.fakes 這類模組。
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.harness.textlayer import (  # noqa: E402
    TextLayer,
    is_blank,
    pages_problem,
    span_check,
)

EXIT_OK = 0
EXIT_NOT_FOUND = 1
EXIT_USAGE = 2

DEFAULT_LIMIT = 20

# 一行（去掉結尾的空白與右引號、右括號後）以這些字元結尾，就視為段落結束。
SENTENCE_END = (".", "!", "?", ":", "。", "！", "？", "：")
_TRAILING_CLOSERS = "\"')]}”’」』）"

# 一行以這些字元開頭（不先去掉空白），就從這一行另起一段：條列的每一項各自是一段。
# `\x1e` 是官方 PDF 文字層裡清單每列開頭的箭頭符號（見 ADR-0001「文字層（T08）」）。
BULLETS = ("\x1e", "▪", "■", "•", "●", "◦", "‣", "–", "—", "-", "*")

# 預覽的長度：段落超過 PREVIEW_HEAD + PREVIEW_TAIL 個字元時，只顯示頭尾。
PREVIEW_HEAD = 60
PREVIEW_TAIL = 30


class UsageError(Exception):
    """參數或輸入有問題，無法開始找候選。"""


@dataclass(frozen=True)
class Paragraph:
    """文字層上的一個段落 `[start, end)`。頭尾不是空白字元。

    `page` 是 PDF 頁序，沒有分頁的文件是 None；`number` 是頁內（沒有分頁時是全文）
    從 1 起算的段落序號。
    """

    page: int | None
    number: int
    start: int
    end: int


@dataclass(frozen=True)
class Candidate:
    """一筆候選：可以直接當評測集的位置用。`hits` 是關鍵字在這個段落命中的次數。"""

    doc: str
    paragraph: Paragraph
    check: str
    hits: int = 0

    @property
    def start(self) -> int:
        return self.paragraph.start

    @property
    def end(self) -> int:
        return self.paragraph.end

    @property
    def page(self) -> int | None:
        return self.paragraph.page


# --- 段落 ---


def split_paragraphs(layer: TextLayer) -> list[Paragraph]:
    """把文字層切成段落，依出現順序回傳。

    規則（啟發式，給人挑選用，不是規則書的真實段落）：

    - 有分頁的文件逐頁切，段落不跨頁；沒有分頁的文件整份當成一頁。
    - 行以 `\\n` 分隔（不用 `str.splitlines()`，見 rules_lawyer.ingest.textlayer）。
    - 空白行（只有空白字元，`is_blank()` 為準）結束目前的段落。
    - 以 `BULLETS` 的字元開頭的行另起一段（條列的每一項各自是一段）。
    - 一行去掉結尾的空白與右引號、右括號後，以 `SENTENCE_END` 的字元結尾，
      這一行就是段落的最後一行。PDF 的文字層一行是版面上的一行，句子會折行，
      所以不能一行當一段。
    - 段落的頭尾去掉空白字元，與 validator 的 `blank-edge` 規則一致。
    """
    text = layer.text
    if layer.pages:
        regions = [(span.page, span.start, span.end) for span in layer.pages]
    else:
        regions = [(None, 0, len(text))]

    paragraphs: list[Paragraph] = []
    for page, region_start, region_end in regions:
        number = 0
        for start, end in _raw_ranges(text, region_start, region_end):
            while start < end and is_blank(text[start]):
                start += 1
            while end > start and is_blank(text[end - 1]):
                end -= 1
            if start < end:
                number += 1
                paragraphs.append(Paragraph(page, number, start, end))
    return paragraphs


def _raw_ranges(text: str, region_start: int, region_end: int) -> list[tuple[int, int]]:
    """一頁內各段落還沒去掉頭尾空白的範圍，規則見 `split_paragraphs()`。"""
    ranges: list[tuple[int, int]] = []
    open_start: int | None = None
    position = region_start
    for line in text[region_start:region_end].split("\n"):
        line_end = position + len(line)
        blank = all(is_blank(char) for char in line)
        if open_start is not None and (blank or line.startswith(BULLETS)):
            ranges.append((open_start, position))
            open_start = None
        if not blank:
            if open_start is None:
                open_start = position
            if _ends_sentence(line):
                ranges.append((open_start, line_end))
                open_start = None
        position = line_end + 1  # 跳過 "\n"
    if open_start is not None:
        ranges.append((open_start, region_end))
    return ranges


def _ends_sentence(line: str) -> bool:
    stripped = line
    while stripped and (is_blank(stripped[-1]) or stripped[-1] in _TRAILING_CLOSERS):
        stripped = stripped[:-1]
    return stripped.endswith(SENTENCE_END)


# --- 找候選 ---


def keyword_pattern(keyword: str) -> re.Pattern[str]:
    """關鍵字轉成正規表達式：不分大小寫，字與字之間可以是任何空白（含換行）。

    PDF 的文字層會在句中折行，所以「sprint move」也要找得到「sprint\\nmove」。
    """
    words = keyword.split()
    if not words:
        raise UsageError("--keyword 不能是空的")
    return re.compile(r"\s+".join(re.escape(word) for word in words), re.IGNORECASE)


def find_by_keyword(
    layer: TextLayer, keyword: str, page: int | None = None
) -> list[Candidate]:
    """含有關鍵字的段落，依出現順序；同一段命中多次只算一筆。給 `page` 時只找那一頁。"""
    pattern = keyword_pattern(keyword)
    paragraphs = split_paragraphs(layer)
    starts = [paragraph.start for paragraph in paragraphs]
    hits: dict[int, int] = {}
    for match in pattern.finditer(layer.text):
        index = bisect.bisect_right(starts, match.start()) - 1
        if index < 0 or match.start() >= paragraphs[index].end:
            continue  # 不會發生：關鍵字不以空白開頭，一定落在某個段落裡
        hits[index] = hits.get(index, 0) + 1
    return [
        _candidate(layer, paragraphs[index], hits=count)
        for index, count in hits.items()
        if page is None or paragraphs[index].page == page
    ]


def find_by_page(
    layer: TextLayer, page: int | None, paragraph: int | None = None
) -> list[Candidate]:
    """某一頁（沒有分頁的文件給 None）的第 `paragraph` 段；不給 `paragraph` 時列出整頁。"""
    paragraphs = [p for p in split_paragraphs(layer) if p.page == page]
    if paragraph is not None:
        paragraphs = [p for p in paragraphs if p.number == paragraph]
    return [_candidate(layer, p) for p in paragraphs]


def _candidate(layer: TextLayer, paragraph: Paragraph, hits: int = 0) -> Candidate:
    check = span_check(layer.text, paragraph.start, paragraph.end)
    return Candidate(doc=layer.doc, paragraph=paragraph, check=check, hits=hits)


# --- 輸出 ---


def format_toml(candidate: Candidate, index: int) -> str:
    """一筆候選的 TOML 欄位，可以貼在 `[[questions.evidence]]` 這類表格底下。

    第一行是註解，標出候選序號、頁與段；不含語料原文。
    """
    where = _where(candidate.paragraph)
    hits = f"，關鍵字命中 {candidate.hits} 次" if candidate.hits else ""
    lines = [
        f"# 候選 {index}：{where}{hits}",
        f"doc = {json.dumps(candidate.doc, ensure_ascii=False)}",
        f"start = {candidate.start}",
        f"end = {candidate.end}",
    ]
    if candidate.page is not None:
        lines.append(f"page = {candidate.page}")
    lines.append(f'check = "{candidate.check}"')
    return "\n".join(lines)


def format_json(candidate: Candidate) -> str:
    """一筆候選一行 JSON。沒有分頁的文件 `page` 是 null。"""
    record = {
        "doc": candidate.doc,
        "start": candidate.start,
        "end": candidate.end,
        "page": candidate.page,
        "check": candidate.check,
        "paragraph": candidate.paragraph.number,
        "hits": candidate.hits,
    }
    return json.dumps(record, ensure_ascii=False)


def preview(text: str, start: int, end: int) -> str:
    """段落的單行預覽：空白字元（含換行、tab、`\\x1e`）合併成一個空格，其他不可列印的字元換成 `·`。"""
    raw = text[start:end]
    cleaned = "".join(
        " " if is_blank(char) else (char if char.isprintable() else "·") for char in raw
    )
    cleaned = re.sub(" +", " ", cleaned)
    if len(cleaned) > PREVIEW_HEAD + PREVIEW_TAIL:
        head = cleaned[:PREVIEW_HEAD].rstrip()
        tail = cleaned[-PREVIEW_TAIL:].lstrip()
        cleaned = f"{head} … {tail}"
    return f"{cleaned}（{end - start} 字元）"


def _where(paragraph: Paragraph) -> str:
    if paragraph.page is None:
        return f"第 {paragraph.number} 段"
    return f"第 {paragraph.page} 頁第 {paragraph.number} 段"


# --- 指令列 ---


def load_provider(spec: str) -> Callable[[str], TextLayer | None]:
    """載入 `模組:函式` 指定的文字層函式（與 `python -m eval.harness validate` 相同）。"""
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise UsageError(f"--text-layers 的格式是「模組:函式」：{spec!r}")
    try:
        provider = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as error:
        raise UsageError(f"載入 --text-layers {spec!r} 失敗：{error}") from error
    if not callable(provider):
        raise UsageError(f"--text-layers {spec!r} 不是可呼叫的函式")
    return provider


def load_layer(provider: Callable[[str], TextLayer | None], doc: str) -> TextLayer:
    layer = provider(doc)
    if layer is None:
        raise UsageError(f"--text-layers 沒有這份文件的文字層：{doc}")
    if layer.doc != doc:
        raise UsageError(f"文字層的文件 ID 是 {layer.doc}，不是 {doc}")
    problem = pages_problem(layer)
    if problem:
        raise UsageError(f"文字層的逐頁範圍有問題：{problem}")
    return layer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="span_candidates.py",
        description="在文字層上找候選的字元範圍，印出評測集位置的 doc、start、end、page、check。"
        "只讀，不寫任何檔案。",
    )
    parser.add_argument(
        "--text-layers",
        required=True,
        metavar="模組:函式",
        help="提供文字層的函式（輸入完整文件 ID，回傳 TextLayer 或 None），"
        "例如 tests.eval_harness.fakes:provider",
    )
    parser.add_argument("--doc", required=True, help="完整文件 ID")
    parser.add_argument(
        "--keyword",
        help="找含有這個關鍵字的段落：不分大小寫，字與字之間可以跨行",
    )
    parser.add_argument(
        "--page",
        type=int,
        help="頁序（從 1 起算）。搭配 --keyword 時只找這一頁；"
        "單獨使用時列出這一頁的所有段落",
    )
    parser.add_argument(
        "--paragraph",
        type=int,
        help="段落序號（頁內從 1 起算；沒有分頁的文件是全文）。不能和 --keyword 一起用",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"最多印出幾筆，0 表示不限（預設 {DEFAULT_LIMIT}）",
    )
    parser.add_argument(
        "--format",
        choices=("toml", "json"),
        default="toml",
        help="toml：可以直接貼進評測集的欄位（預設）；json：一筆一行",
    )
    parser.add_argument(
        "--no-preview",
        action="store_true",
        help="不在 stderr 印出段落的文字預覽",
    )
    return parser


def collect(args: argparse.Namespace, layer: TextLayer) -> list[Candidate]:
    """依參數找出候選；參數組合不合法時丟出 UsageError。"""
    if args.keyword is not None and args.paragraph is not None:
        raise UsageError("--keyword 與 --paragraph 不能一起用")
    if args.keyword is None and args.page is None and args.paragraph is None:
        raise UsageError("要指定 --keyword，或 --page（可再加 --paragraph）")
    if args.paragraph is not None and args.paragraph < 1:
        raise UsageError("--paragraph 從 1 起算")

    if layer.pages:
        if args.page is not None and layer.page_by_number(args.page) is None:
            last = layer.pages[-1].page
            raise UsageError(f"{layer.doc} 沒有第 {args.page} 頁（共 {last} 頁）")
        if args.keyword is None and args.page is None:
            raise UsageError(f"{layer.doc} 有分頁，--paragraph 要搭配 --page")
    elif args.page is not None:
        raise UsageError(f"{layer.doc} 沒有分頁，不能用 --page")

    if args.keyword is not None:
        return find_by_keyword(layer, args.keyword, page=args.page)
    return find_by_page(layer, args.page, args.paragraph)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.limit < 0:
        print("無法執行：--limit 不能是負數", file=sys.stderr)
        return EXIT_USAGE
    try:
        layer = load_layer(load_provider(args.text_layers), args.doc)
        candidates = collect(args, layer)
    except UsageError as error:
        print(f"無法執行：{error}", file=sys.stderr)
        return EXIT_USAGE

    if not candidates:
        print("沒有候選：" + _not_found_reason(args, layer), file=sys.stderr)
        return EXIT_NOT_FOUND

    shown = candidates if args.limit == 0 else candidates[: args.limit]
    for index, candidate in enumerate(shown, start=1):
        if args.format == "toml":
            if index > 1:
                print()
            print(format_toml(candidate, index), flush=True)
        else:
            print(format_json(candidate), flush=True)
        if not args.no_preview:
            text = preview(layer.text, candidate.start, candidate.end)
            print(f"[候選 {index}] {text}", file=sys.stderr, flush=True)

    summary = f"共 {len(candidates)} 筆候選"
    if len(shown) < len(candidates):
        summary += f"，只印出前 {len(shown)} 筆（用 --limit 調整）"
    print(summary, file=sys.stderr)
    return EXIT_OK


def _not_found_reason(args: argparse.Namespace, layer: TextLayer) -> str:
    if args.keyword is not None:
        scope = f"第 {args.page} 頁" if args.page is not None else "全文"
        return f"{scope}沒有關鍵字 {args.keyword!r}"
    count = len([p for p in split_paragraphs(layer) if p.page == args.page])
    scope = f"第 {args.page} 頁" if args.page is not None else "全文"
    if args.paragraph is not None:
        return f"{scope}只有 {count} 段，沒有第 {args.paragraph} 段"
    return f"{scope}沒有任何段落"


if __name__ == "__main__":
    sys.exit(main())
