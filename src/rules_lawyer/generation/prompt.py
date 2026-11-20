"""組 prompt 與解析引用。各 adapter 共用，回答的引用格式才會一致。

引用格式：context 依序編號 `[1]`、`[2]`…，要求模型在用到的句子後面標上編號。
解析時接受 `[1]`、`[1][3]`、`[1, 3]`、`[1,3]`；超出範圍的編號忽略。

prompt 文字有變動時把 `PROMPT_VERSION` 加一：實驗記錄靠它分辨用的是哪一版 prompt。
"""

import re
from collections.abc import Sequence

from .base import Citation, Context

PROMPT_VERSION = 1

SYSTEM_PROMPT = (
    "You are a rules judge for a tabletop wargame. "
    "Give a direct ruling first, then a short explanation. "
    "If the rules provided are not enough to decide, say so instead of guessing."
)

_WITH_CONTEXT = (
    "Answer the question using only the numbered rule excerpts below. "
    "After each sentence that relies on an excerpt, cite it with its number "
    "in square brackets, for example [1] or [2][3].\n\n"
    "{excerpts}\n\n"
    "Question: {question}"
)

_CLOSED_BOOK = "Answer the question from your own knowledge.\n\nQuestion: {question}"

# 方括號裡是一個或多個以逗號分隔的數字
_MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def build_messages(question: str, contexts: Sequence[Context]) -> list[dict[str, str]]:
    """組成 chat 格式的訊息：system 一則、user 一則。"""
    if contexts:
        excerpts = "\n\n".join(
            f"[{i}] {c.text}" for i, c in enumerate(contexts, start=1)
        )
        user = _WITH_CONTEXT.format(excerpts=excerpts, question=question)
    else:
        user = _CLOSED_BOOK.format(question=question)
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def parse_citations(text: str, contexts: Sequence[Context]) -> tuple[Citation, ...]:
    """找出回答裡的引用編號，依第一次出現的順序回傳，同一編號只算一次。"""
    seen: set[int] = set()
    citations: list[Citation] = []
    for match in _MARKER.finditer(text):
        for part in match.group(1).split(","):
            n = int(part)
            if n in seen or not 1 <= n <= len(contexts):
                continue
            seen.add(n)
            citations.append(Citation(marker=n, context=contexts[n - 1]))
    return tuple(citations)
