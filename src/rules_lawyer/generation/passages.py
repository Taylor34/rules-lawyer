"""把原文位置組成交給生成器的參考文字（`Context`）。

簡易生成（T29）的兩種來源都先變成「文件 ID 加上一個或多個 `[start, end)`」，
再由這裡從文字層取出原文、依序編號：

- 檢索的前 k 名：每一筆檢索結果是一段。
- 正確段落對照組（oracle）：每個必要段落的主要位置是一段。

文字層由呼叫端提供（`TextLookup`：輸入完整文件 ID，回傳整份文字或 None），
這裡不認得任何語料，也不 import 評測框架。座標單位是 Unicode code point，
與 ADR-0001 的位置相同，`text[start:end]` 直接可用。

- 一段有多個範圍時，各範圍的原文依序以換行相接；`Context.start`、`end` 只在
  剛好一個範圍時填入（多個範圍沒有單一的起訖），文件 ID 一律填入。
- 取不到文字層、範圍超出文字長度或不合法時丟 `PassageError`，不靜默略過：
  少了一段參考文字，回答就不能和其他設定比較。
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .base import Context

# 輸入完整文件 ID，回傳那份文件的整份文字；本機沒有這份文件時回傳 None。
type TextLookup = Callable[[str], str | None]

# 一段有多個範圍時，範圍之間的分隔
SPAN_SEPARATOR = "\n"


class PassageError(ValueError):
    """段落組不起來：取不到文字層，或範圍不合法。"""


@dataclass(frozen=True)
class SourcePassage:
    """一段參考文字的原文位置：文件 ID 與一個或多個 `[start, end)`。"""

    doc: str
    spans: tuple[tuple[int, int], ...]

    def __post_init__(self) -> None:
        if not self.doc:
            raise PassageError("段落的 doc 不能是空字串")
        if not self.spans:
            raise PassageError(f"段落沒有範圍：{self.doc}")
        for start, end in self.spans:
            if start < 0 or end <= start:
                raise PassageError(f"{self.doc} 的範圍不合法：[{start}, {end})")

    @property
    def id(self) -> str:
        """段落的識別字，例如 `doc#10-42` 或 `doc#10-42,50-60`。"""
        return self.doc + "#" + ",".join(f"{s}-{e}" for s, e in self.spans)


def build_contexts(
    passages: Sequence[SourcePassage], text_of: TextLookup
) -> tuple[Context, ...]:
    """依序把段落轉成 `Context`；第 n 段就是 prompt 裡的 `[n]`。"""
    texts: dict[str, str] = {}
    contexts: list[Context] = []
    for index, passage in enumerate(passages, start=1):
        if passage.doc not in texts:
            text = text_of(passage.doc)
            if text is None:
                raise PassageError(f"第 {index} 段：取不到文件 {passage.doc} 的文字層")
            texts[passage.doc] = text
        text = texts[passage.doc]
        pieces = []
        for start, end in passage.spans:
            if end > len(text):
                raise PassageError(
                    f"第 {index} 段：範圍 [{start}, {end}) 超出 {passage.doc} "
                    f"的文字長度 {len(text)}"
                )
            pieces.append(text[start:end])
        single = passage.spans[0] if len(passage.spans) == 1 else None
        contexts.append(
            Context(
                id=passage.id,
                text=SPAN_SEPARATOR.join(pieces),
                doc=passage.doc,
                start=single[0] if single else None,
                end=single[1] if single else None,
            )
        )
    return tuple(contexts)
