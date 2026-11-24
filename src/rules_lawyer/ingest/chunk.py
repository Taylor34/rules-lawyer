"""切塊：把一份文件的文字層切成 chunk。

切法依 experiments/2026-11-24-chunking/README.md 第 2 節。這裡實作的是共用的依行裝箱（2.1），
也就是切塊器 A（F2）。切塊器 B（S1，T25）在這之上加強制斷點與標題行前綴。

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
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator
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
