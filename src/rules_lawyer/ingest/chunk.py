"""切塊：把一份文件的文字層切成 chunk。

切法依 experiments/2026-11-24-chunking/README.md 第 2 節。這裡實作共用的依行裝箱（2.1，
也就是切塊器 A／F2），以及在它之上加強制斷點與標題行前綴的切塊器 B（S1，2.3–2.5）。

- 每份文件各自切，chunk 不跨文件。
- 分行用 `text.split("\\n")`，不用 `splitlines()`（ADR-0001 第 1 節）。
- 行依序裝進目前的 chunk；「目前 chunk 的第一行起點到這一行終點」的原文去掉頭尾空白、
  加上前綴之後，token 數不超過上限就裝進去，否則目前的 chunk 結束，這一行成為下一塊的第一行。
- 一行單獨就超過上限時，這一行改以空白字元為界切成詞，詞依同樣的規則裝箱；
  最後沒滿的一塊可以接後面的行。一個詞單獨就超過上限時自成一塊，計入 `over_limit`。
- token 數一律以完整的候選文字（含前綴）計算，不用各行相加。怎麼算 token 由呼叫端傳入，
  這個模組不依賴任何模型。
- 範圍 `[start, end)` 只指向原文，不含前綴；`text` 是放進 prompt 與索引的文字：
  「前綴、換行、範圍內的原文」，沒有前綴時就是範圍內的原文。

文件層的前綴（2.4）：

- datasheet（紀錄有 `sections`）：範圍不是從 0 開始的 chunk 加上 `header` 段落的全文。
- 其他文件（PDF）：每一塊都加紀錄的 `title`（ingest 從 corpus.toml 的 `title` 抄過來）。

切塊器 B（`chunk_text_structured`、`chunk_document_structured`）：

- 強制斷點（2.3）：datasheet 是每個段落的第一行（`sections[i].start` 所在的行），
  其他文件是符合標題樣式的行。樣式是語料設定（corpus.toml 的 `[chunking] heading_pattern`），
  由呼叫端傳入，這個模組不寫死。樣式以 `re.search` 對每一行（不含換行字元）比對，
  所以要整行符合時樣式自己帶 `^`、`$`。
- 不論目前的 chunk 還剩多少空間，都在強制斷點之前結束：文字在每個斷點切開，各段各自依行裝箱。
  很短的塊不合併。
- 接續的塊（同一個條文或段落的第 2 塊以後）在文件層的前綴後面再加上開啟它的那一行原文（2.4）。
- 每一塊帶 `section`（斷點的行起點與標籤）與 `part`／`parts`（2.5）。第一個斷點之前的文字
  不屬於任何條文，三個欄位都是空值。PDF 的標籤是標題行的原文，datasheet 的標籤是段落的 `name`。
- 沒有任何強制斷點的文件，輸出和切塊器 A 完全相同。

切塊器 B 的消融選項（experiments/2026-11-26-v3/README.md 第 8 節）：預設都關閉，一次只開一個；
全部關閉時就是 S1。

- 不加前綴（8.1，`doc_prefix=False`）、不重複標題行（8.2，`heading_prefix=False`）：
  範圍照 S1 決定（前綴照樣算進上限），再把文件層的前綴或接續塊的標題行從 `text` 拿掉，
  `tokens` 用拿掉之後的文字重算。範圍、`section`、`part`、`parts` 和 S1 相同。
- 合併 datasheet 的相鄰小區段（8.3，`merge_sections`）：名單裡的段落第一行不當強制斷點，
  接在前一個有斷點的段落後面一起裝箱。名單是語料設定（corpus.toml 的
  `[chunking] merge_sections`），只作用在有 `sections` 的文件。
"""

from __future__ import annotations

import bisect
import hashlib
import json
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from .textlayer import TextLayer

# 實驗的 token 上限（README 第 3 節控制變因 6），含前綴
DEFAULT_LIMIT = 256

# 以空白字元為界切詞：連續的非空白字元是一個詞（與 str.split() 的分法相同）
_WORD = re.compile(r"\S+")

TokenCounter = Callable[[str], int]
# 依 chunk 範圍的起點（已去掉頭尾空白）決定前綴；回傳 None 表示不加
PrefixFn = Callable[[int], str | None]


@dataclass(frozen=True)
class Section:
    """chunk 所屬的條文或段落（README 2.5）：開啟它的強制斷點的行起點與標籤。"""

    start: int
    label: str


@dataclass(frozen=True)
class Chunk:
    """一個 chunk。`section`、`part`、`parts` 一定存在；切塊器 A 一律是空值（None）。"""

    doc: str
    index: int
    start: int
    end: int
    tokens: int
    text: str
    section: Section | None = None
    part: int | None = None
    parts: int | None = None


@dataclass(frozen=True)
class ChunkResult:
    """一份文件（或多份文件合起來）的切塊結果。

    `over_limit` 是 token 數超過上限的塊數，也就是單獨一個詞就超過上限、自成一塊的情況。
    """

    chunks: list[Chunk]
    over_limit: int


@dataclass(frozen=True)
class Span:
    """裝箱的結果：範圍、token 數與放進 prompt 的文字，還沒有文件 ID 與順序。"""

    start: int
    end: int
    tokens: int
    text: str


def _strip(text: str, start: int, end: int) -> tuple[int, int]:
    """把 `[start, end)` 頭尾的空白字元（`str.isspace()`）去掉。全是空白時回傳空範圍。"""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _lines(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """`text[start:end]` 以 `split("\\n")` 分出的每一行的 `[start, end)`，不含換行字元。"""
    pos = start
    for line in text[start:end].split("\n"):
        yield pos, pos + len(line)
        pos += len(line) + 1


def pack(
    text: str,
    *,
    limit: int,
    count_tokens: TokenCounter,
    prefix: PrefixFn | None = None,
    start: int = 0,
    end: int | None = None,
) -> tuple[list[Span], int]:
    """依行裝箱（README 2.1），回傳依原文順序排列的範圍與超過上限的塊數。

    只切 `text[start:end]`，範圍仍以整份 `text` 的位置表示。`start` 要是一行的起點
    （0 或緊接在換行字元之後），`end` 要是一行的終點（`len(text)` 或換行字元的位置）。
    這是給切塊器 B 在強制斷點之間分段裝箱用的；切塊器 A 切整份文件，用預設值即可。
    """
    end = len(text) if end is None else end
    if limit < 1:
        raise ValueError(f"token 上限要是正整數：{limit}")

    def render(lo: int, hi: int) -> tuple[int, int, str]:
        lo, hi = _strip(text, lo, hi)
        body = text[lo:hi]
        pre = prefix(lo) if prefix is not None else None
        return lo, hi, body if pre is None else f"{pre}\n{body}"

    spans: list[Span] = []
    over_limit = 0
    # 目前 chunk 的第一行（或第一個詞）的起點、最後一行的終點；cur is None 表示目前沒有 chunk
    cur: tuple[int, int] | None = None

    def close() -> None:
        nonlocal cur
        if cur is None:
            return
        lo, hi, prompt = render(*cur)
        if lo < hi:
            spans.append(Span(lo, hi, count_tokens(prompt), prompt))
        cur = None

    def fits(lo: int, hi: int) -> bool:
        return count_tokens(render(lo, hi)[2]) <= limit

    for line_start, line_end in _lines(text, start, end):
        if cur is not None and fits(cur[0], line_end):
            cur = (cur[0], line_end)
            continue
        close()
        if fits(line_start, line_end):
            cur = (line_start, line_end)
            continue
        # 一行單獨就超過上限：以空白為界切成詞，詞依同樣的規則裝箱
        for word in _WORD.finditer(text, line_start, line_end):
            if cur is not None and fits(cur[0], word.end()):
                cur = (cur[0], word.end())
                continue
            close()
            if fits(word.start(), word.end()):
                cur = (word.start(), word.end())
                continue
            # 一個詞單獨就超過上限：自成一塊
            cur = (word.start(), word.end())
            close()
            over_limit += 1
        # 這一行的最後一塊沒有滿時留著（cur），後面的行可以繼續裝進去
    close()
    return spans, over_limit


def document_prefix(layer: TextLayer) -> PrefixFn:
    """文件層的前綴（README 2.4）：datasheet 用 `header` 段落，PDF 用文件標題。"""
    sections = layer.record.get("sections")
    if sections is not None:
        header = next((s for s in sections if s["name"] == "header"), None)
        if header is None:
            return lambda start: None
        header_text = layer.text[header["start"] : header["end"]]
        return lambda start: None if start == 0 else header_text
    title = layer.record["title"]
    return lambda start: title


def chunk_text(
    doc: str,
    text: str,
    *,
    count_tokens: TokenCounter,
    limit: int = DEFAULT_LIMIT,
    prefix: PrefixFn | None = None,
) -> ChunkResult:
    """切塊器 A（F2）：整份文字依行裝箱，`index` 依原文順序從 0 起算。"""
    spans, over_limit = pack(
        text, limit=limit, count_tokens=count_tokens, prefix=prefix
    )
    chunks = [
        Chunk(doc=doc, index=i, start=s.start, end=s.end, tokens=s.tokens, text=s.text)
        for i, s in enumerate(spans)
    ]
    return ChunkResult(chunks=chunks, over_limit=over_limit)


def chunk_document(
    layer: TextLayer,
    *,
    count_tokens: TokenCounter,
    limit: int = DEFAULT_LIMIT,
) -> ChunkResult:
    """切塊器 A（F2）切一份文件：依行裝箱，加上文件層的前綴（README 2.4）。"""
    return chunk_text(
        layer.doc,
        layer.text,
        count_tokens=count_tokens,
        limit=limit,
        prefix=document_prefix(layer),
    )


@dataclass(frozen=True)
class Break:
    """強制斷點（README 2.3）：這一行的起點與它開啟的條文或段落的標籤。

    `line` 是這一行的原文（不含換行字元），接續的塊用它當標題行前綴（2.4）。
    """

    start: int
    label: str
    line: str


def heading_breaks(text: str, pattern: str | re.Pattern[str]) -> list[Break]:
    """PDF 的強制斷點：符合標題樣式的行。標籤是標題行的原文。

    分行用 `split("\\n")`，樣式以 `re.search` 對每一行比對（樣式自己帶 `^`、`$`）。
    """
    regex = re.compile(pattern) if isinstance(pattern, str) else pattern
    breaks = []
    for lo, hi in _lines(text, 0, len(text)):
        # 比對切出來的這一行（不是在整份文字上指定 pos），`^`、`$` 才會對齊這一行的頭尾
        line = text[lo:hi]
        if regex.search(line) is not None:
            breaks.append(Break(lo, line, line))
    return breaks


def section_breaks(text: str, sections: Sequence[dict[str, Any]]) -> list[Break]:
    """datasheet 的強制斷點：每個段落的第一行（`sections[i].start` 所在的行）。標籤是段落的 `name`。

    兩個段落從同一行開始時只算一個斷點，標籤用前一個段落的；依原文順序回傳。
    """
    starts = [lo for lo, _ in _lines(text, 0, len(text))]
    found: dict[int, Break] = {}
    for section in sorted(sections, key=lambda s: s["start"]):
        offset = section["start"]
        if not 0 <= offset <= len(text):
            raise ValueError(f"段落的起點不在文字範圍內：{section}")
        lo = starts[bisect.bisect_right(starts, offset) - 1]
        hi = text.find("\n", lo)
        hi = len(text) if hi < 0 else hi
        found.setdefault(lo, Break(lo, section["name"], text[lo:hi]))
    return [found[lo] for lo in sorted(found)]


def document_breaks(
    layer: TextLayer,
    heading_pattern: str | None,
    *,
    merge_sections: Collection[str] = (),
) -> list[Break]:
    """一份文件的強制斷點：紀錄有 `sections` 用段落，否則用標題樣式；沒有樣式就沒有斷點。

    `merge_sections` 是消融選項「合併 datasheet 的相鄰小區段」（v3 README 8.3）的段落名單：
    名單裡的段落不當強制斷點，只看名稱、不看大小。只作用在有 `sections` 的文件。
    """
    sections = layer.record.get("sections")
    if sections is not None:
        merged = set(merge_sections)
        return section_breaks(
            layer.text, [s for s in sections if s["name"] not in merged]
        )
    if heading_pattern is None:
        return []
    return heading_breaks(layer.text, heading_pattern)


def chunk_text_structured(
    doc: str,
    text: str,
    *,
    breaks: Sequence[Break],
    count_tokens: TokenCounter,
    limit: int = DEFAULT_LIMIT,
    prefix: PrefixFn | None = None,
    doc_prefix: bool = True,
    heading_prefix: bool = True,
) -> ChunkResult:
    """切塊器 B（S1）：在每個強制斷點切開，各段依行裝箱（README 2.3–2.5）。

    - `breaks` 是強制斷點，起點要是一行的起點；依原文順序排列、不重複。
    - `prefix` 是文件層的前綴（與切塊器 A 相同）。接續的塊在它後面再加上斷點那一行的原文。
    - 第一個斷點之前的一段沒有 `section`，照 2.1 裝箱。
    - `index` 依原文順序從 0 起算；`part`／`parts` 是這一塊在所屬段的第幾塊、共幾塊。
    - 消融選項（v3 README 8.1、8.2）：`doc_prefix=False` 時 `text` 不含文件層的前綴，
      `heading_prefix=False` 時接續塊的 `text` 不含標題行。範圍一律照 S1（兩種前綴都算進上限）
      決定，`tokens` 用拿掉之後的文字重算。
    """
    starts = [b.start for b in breaks]
    if starts != sorted(set(starts)):
        raise ValueError("強制斷點要依原文順序排列、不重複")
    for b in breaks:
        if not (
            b.start == 0 or (0 < b.start <= len(text) and text[b.start - 1] == "\n")
        ):
            raise ValueError(f"強制斷點不是一行的起點：{b.start}")

    # 段：每一段從一行的起點開始，到下一段起點前的換行字元為止。
    # 第一個斷點之前的文字（沒有就略過）是不屬於任何條文的一段。
    ends = [b.start - 1 for b in breaks[1:]] + [len(text)] * bool(breaks)
    bounds: list[tuple[int, int, Break | None]] = []
    if not breaks or breaks[0].start > 0:
        bounds.append((0, breaks[0].start - 1 if breaks else len(text), None))
    bounds.extend((b.start, end, b) for b, end in zip(breaks, ends, strict=True))

    chunks: list[Chunk] = []
    over_limit = 0
    for lo, hi, owner in bounds:
        seg_prefix = prefix
        out_prefix = prefix if doc_prefix else None
        if owner is not None:
            first = _strip(text, lo, hi)[0]
            seg_prefix = _continuation_prefix(prefix, owner.line, first)
            out_prefix = _continuation_prefix(
                out_prefix, owner.line if heading_prefix else None, first
            )
        spans, over = pack(
            text,
            limit=limit,
            count_tokens=count_tokens,
            prefix=seg_prefix,
            start=lo,
            end=hi,
        )
        over_limit += over
        if not (doc_prefix and heading_prefix):
            spans = [_retext(text, s, out_prefix, count_tokens) for s in spans]
        section = None if owner is None else Section(owner.start, owner.label)
        for part, s in enumerate(spans, start=1):
            chunks.append(
                Chunk(
                    doc=doc,
                    index=len(chunks),
                    start=s.start,
                    end=s.end,
                    tokens=s.tokens,
                    text=s.text,
                    section=section,
                    part=None if owner is None else part,
                    parts=None if owner is None else len(spans),
                )
            )
    return ChunkResult(chunks=chunks, over_limit=over_limit)


def _continuation_prefix(
    doc_prefix: PrefixFn | None, line: str | None, first: int
) -> PrefixFn:
    """段內的前綴：文件層的前綴在前；範圍不是從這一段的第一個字開始的塊（接續的塊）再加標題行。

    `line` 是 None 時不加標題行（消融選項「不重複標題行」）。
    """

    def prefix(start: int) -> str | None:
        parts = []
        if doc_prefix is not None and (pre := doc_prefix(start)) is not None:
            parts.append(pre)
        if line is not None and start > first:
            parts.append(line)
        return "\n".join(parts) if parts else None

    return prefix


def _retext(
    text: str, span: Span, prefix: PrefixFn | None, count_tokens: TokenCounter
) -> Span:
    """範圍不動，`text` 改用 `prefix` 重組（與 `pack` 的 render 相同的組法），token 數重算。"""
    body = text[span.start : span.end]
    pre = prefix(span.start) if prefix is not None else None
    prompt = body if pre is None else f"{pre}\n{body}"
    return Span(span.start, span.end, count_tokens(prompt), prompt)


def chunk_document_structured(
    layer: TextLayer,
    *,
    count_tokens: TokenCounter,
    heading_pattern: str | None,
    limit: int = DEFAULT_LIMIT,
    doc_prefix: bool = True,
    heading_prefix: bool = True,
    merge_sections: Collection[str] = (),
) -> ChunkResult:
    """切塊器 B（S1）切一份文件：強制斷點、文件層的前綴與標題行前綴（README 2.3–2.5）。

    `heading_pattern` 是語料設定的標題樣式（`Corpus.heading_pattern`），只用在沒有 `sections` 的文件。

    消融選項（v3 README 第 8 節），預設都關閉（就是 S1），一次只能開一個，同時開兩個以上是 ValueError：

    - `doc_prefix=False`：不加前綴（8.1）。
    - `heading_prefix=False`：不重複標題行（8.2）。
    - `merge_sections` 非空：合併名單裡的 datasheet 段落（8.3），名單用 `Corpus.merge_sections`。
    """
    if isinstance(merge_sections, str):
        raise TypeError("merge_sections 要是段落名稱的集合，不是單一字串")
    enabled = (not doc_prefix) + (not heading_prefix) + bool(merge_sections)
    if enabled > 1:
        raise ValueError("切塊器 B 的消融選項一次只能開一個")
    return chunk_text_structured(
        layer.doc,
        layer.text,
        breaks=document_breaks(layer, heading_pattern, merge_sections=merge_sections),
        count_tokens=count_tokens,
        limit=limit,
        prefix=document_prefix(layer),
        doc_prefix=doc_prefix,
        heading_prefix=heading_prefix,
    )


def chunk_record(chunk: Chunk) -> dict[str, Any]:
    """chunk 轉成 JSON 可以存的 dict，欄位順序固定。"""
    section = chunk.section
    return {
        "doc": chunk.doc,
        "index": chunk.index,
        "start": chunk.start,
        "end": chunk.end,
        "tokens": chunk.tokens,
        "section": None
        if section is None
        else {"start": section.start, "label": section.label},
        "part": chunk.part,
        "parts": chunk.parts,
        "text": chunk.text,
    }


def chunk_set_sha256(chunks: Iterable[Chunk]) -> str:
    """chunk 集合的雜湊（README 第 3 節控制變因 13）。

    每個 chunk 是一行 `chunk_record` 的 JSON（鍵依字母排序、非 ASCII 不跳脫），依傳入的順序串起來。
    範圍、順序、token 數、放進 prompt 的文字或欄位有任何不同，雜湊就不同。
    """
    digest = hashlib.sha256()
    for chunk in chunks:
        line = json.dumps(
            chunk_record(chunk),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()
