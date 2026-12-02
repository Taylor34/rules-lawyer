"""條文索引：從文字層認出有條號的條文標題，對應到 chunk（T43a 的標題直查與順著條號展開共用）。

規則書的條文有一行標題，標題後面接條號（例如 w40k 11 版的「全大寫標題 + 空白 + 兩位數.兩位數」）。
這裡只做三件事，不檢索、不排序：

- `parse_rule_sections`：用呼叫端給的正規表達式逐行認標題，切出每一條的範圍。
  標題樣式是語料相依的，所以不寫預設值；樣式要有兩個具名群組 `title`（標題文字）與 `number`（條號）。
  一條的範圍是標題行的起點到下一個「條號不同」的標題行起點；最後一條到文件結尾。
  同一個條號緊接著重複出現（例如換頁重印標題）時併成一條。
- `normalize_title`：標題直查用的正規化（小寫、連字號與空白視為相同、拿掉方括號）。
- `RuleIndex`：條號 → 條文範圍 → 和範圍重疊的 chunk；也能反查一個檢索結果屬於哪幾條。

chunk 只要求有 `doc`、`start`、`end`、`tokens`（ingest 的 `Chunk` 符合）。檢索結果以
`doc` 與 `spans` 判定是不是同一個 chunk，和 hybrid、rerank 相同。

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .hybrid import _chunk_key, _field

ChunkKey = tuple[str, tuple[tuple[int, int], ...]]

# 正規化：這些字元都當成連字號，連字號再當成空白（「fall-back」與「fall back」相同）
_DASHES = re.compile(r"[\-‐‑‒–—]")
_BRACKETS = re.compile(r"[\[\]]")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class RuleSection:
    """一條條文：所在文件、條號、標題原文與在文字層的範圍 `[start, end)`。"""

    doc: str
    number: str
    title: str
    start: int
    end: int


def normalize_title(text: str) -> str:
    """標題直查用的正規化：小寫、連字號換成空白、拿掉方括號、彎引號換成直引號、空白合併。"""
    text = text.lower().replace("’", "'")
    text = _DASHES.sub(" ", text)
    text = _BRACKETS.sub("", text)
    return _SPACES.sub(" ", text).strip()


def _compile(pattern: str | re.Pattern[str]) -> re.Pattern[str]:
    compiled = re.compile(pattern) if isinstance(pattern, str) else pattern
    missing = {"title", "number"} - set(compiled.groupindex)
    if missing:
        raise ValueError(f"標題樣式缺少具名群組：{'、'.join(sorted(missing))}")
    return compiled


def parse_rule_sections(
    doc: str, text: str, heading_pattern: str | re.Pattern[str]
) -> list[RuleSection]:
    """逐行比對 `heading_pattern`（`re.search`，不含換行字元），切出 `doc` 的每一條條文。

    沒有任何標題時回傳空清單。標題文字頭尾的空白會去掉。
    """
    pattern = _compile(heading_pattern)
    heads: list[tuple[int, str, str]] = []
    offset = 0
    for line in text.split("\n"):
        match = pattern.search(line)
        if match:
            number = match["number"]
            # 同一個條號緊接著重複：不當成新的一條
            if not heads or heads[-1][1] != number:
                heads.append((offset, number, match["title"].strip()))
        offset += len(line) + 1
    sections = []
    for i, (start, number, title) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        sections.append(RuleSection(doc, number, title, start, end))
    return sections


def chunk_key(chunk: Any) -> ChunkKey:
    """chunk 的識別：文件 ID 與範圍，和檢索結果的 `doc`、`spans` 對得上。"""
    return (chunk.doc, ((int(chunk.start), int(chunk.end)),))


def result_key(result: Any) -> ChunkKey:
    """檢索結果的識別（與 hybrid、rerank 判定同一個 chunk 的方式相同）。"""
    return _chunk_key(result)


class RuleIndex:
    """條號 → 條文 → chunk 的對照。

    - `sections`：`parse_rule_sections` 的結果，可以來自多份文件。同一個條號出現在不只一處時
      （例如不相鄰的重複標題），那幾處都算這一條。
    - `chunks`：要對照的 chunk。和某一條的範圍有重疊（同一份文件、`start < 條文結尾` 而且
      `end > 條文起點`）就算屬於那一條；一個 chunk 可以屬於幾條（跨過標題的時候）。
    """

    def __init__(self, sections: Iterable[RuleSection], chunks: Iterable[Any]) -> None:
        self.sections: tuple[RuleSection, ...] = tuple(sections)
        by_doc: dict[str, list[Any]] = {}
        for chunk in chunks:
            by_doc.setdefault(chunk.doc, []).append(chunk)
        for items in by_doc.values():
            items.sort(key=lambda c: (c.start, c.end))
        self._by_number: dict[str, list[RuleSection]] = {}
        self._chunks: dict[str, list[Any]] = {}
        self._numbers_of: dict[ChunkKey, list[str]] = {}
        for section in self.sections:
            self._by_number.setdefault(section.number, []).append(section)
            members = self._chunks.setdefault(section.number, [])
            for chunk in by_doc.get(section.doc, ()):
                if chunk.start < section.end and chunk.end > section.start:
                    if all(chunk_key(chunk) != chunk_key(m) for m in members):
                        members.append(chunk)
                    numbers = self._numbers_of.setdefault(chunk_key(chunk), [])
                    if section.number not in numbers:
                        numbers.append(section.number)
        # 標題直查用：正規化的標題 → 條號（同一個標題對到幾條時都留著，依出現順序）
        self.titles: dict[str, list[str]] = {}
        for section in self.sections:
            title = normalize_title(section.title)
            if not title:
                continue
            numbers = self.titles.setdefault(title, [])
            if section.number not in numbers:
                numbers.append(section.number)

    def __contains__(self, number: object) -> bool:
        return number in self._by_number

    def numbers(self) -> list[str]:
        return list(self._by_number)

    def chunks_of(self, number: str) -> tuple[Any, ...]:
        """屬於條號 `number` 的 chunk，依文件內的位置排；沒有這一條時是空的。"""
        return tuple(self._chunks.get(number, ()))

    def numbers_of(self, result: Any) -> list[str]:
        """檢索結果（或 chunk）屬於哪幾條；不在任何一條裡時是空的。"""
        if isinstance(result, Mapping) or not hasattr(result, "start"):
            key = result_key(result)
        else:
            key = chunk_key(result)
        return list(self._numbers_of.get(key, ()))

    def select_chunks(
        self, number: str, upstream_rank: Mapping[ChunkKey, int], max_chunks: int
    ) -> list[Any]:
        """要帶入的 chunk：條文不超過 `max_chunks` 塊就全部帶入；超過時挑在上游名次最前的
        `max_chunks` 塊（不在上游結果裡的排在後面，依文件內的位置）。回傳依文件內的位置排。"""
        if (
            not isinstance(max_chunks, int)
            or isinstance(max_chunks, bool)
            or max_chunks < 1
        ):
            raise ValueError(f"max_chunks 要是正整數，收到 {max_chunks!r}")
        members = list(self.chunks_of(number))
        if len(members) <= max_chunks:
            return members
        order = sorted(
            range(len(members)),
            key=lambda i: (upstream_rank.get(chunk_key(members[i]), float("inf")), i),
        )
        keep = sorted(order[:max_chunks])
        return [members[i] for i in keep]


def chunk_result(chunk: Any, **extra: Any) -> dict[str, Any]:
    """把 chunk 轉成 eval.harness 的檢索結果（`rank` 之後由呼叫端重新編號）。"""
    return {
        "rank": 0,
        "doc": chunk.doc,
        "spans": [[int(chunk.start), int(chunk.end)]],
        "tokens": int(chunk.tokens),
        **extra,
    }


def renumber(results: Sequence[Any], limit: int | None) -> list[dict[str, Any]]:
    """重新編名次（1 起算），最多留 `limit` 筆（None 不限）。結果一律複製成 dict。"""
    out = []
    for result in results[: len(results) if limit is None else limit]:
        if isinstance(result, Mapping):
            item = dict(result)
        else:
            item = {
                "doc": _field(result, "doc"),
                "spans": [list(s) for s in _field(result, "spans")],
                "tokens": _field(result, "tokens"),
            }
        item["rank"] = len(out) + 1
        out.append(item)
    return out


def upstream_ranks(results: Sequence[Any]) -> dict[ChunkKey, int]:
    """上游結果的 chunk → 名次（依清單位置，1 起算；重複時留第一次）。"""
    ranks: dict[ChunkKey, int] = {}
    for i, result in enumerate(results, start=1):
        ranks.setdefault(result_key(result), i)
    return ranks
