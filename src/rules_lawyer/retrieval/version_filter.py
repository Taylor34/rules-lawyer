"""版本過濾（T36）：檢索前依文件的版次排除舊版內容，只留指定版次的 chunk。

規則照 `experiments/2026-11-26-v3/README.md` 2.4 節：

- 每一路在取前 k 筆**之前**過濾，所以開啟時每一路回傳的都是指定版次的 chunk。
- 分數不變。索引裡仍然是全部的文件，只是取前 k 筆時跳過其他版次。
- 過濾在最前面，之後才是融合（hybrid）與 rerank。

chunk 本身沒有版次，只有文件 ID（`doc`）。版次由呼叫端給一份「文件 ID → 版次」的對照表
（`edition_of`），通常從文字層紀錄的 `edition` 欄位建出來。這裡只放各路共用的查表與檢查；
實際的過濾寫在各路的檢索器裡（`BM25Retriever`、`PgVectorIndex`）。
"""

from collections.abc import Iterable, Mapping
from typing import Any


def check_edition(edition: Any) -> str:
    """要留下的版次必須是非空字串。"""
    if not isinstance(edition, str) or not edition:
        raise ValueError(f"edition 要是非空字串，收到 {edition!r}")
    return edition


def chunk_editions(chunks: Iterable[Any], edition_of: Mapping[str, str]) -> list[str]:
    """每個 chunk 所屬文件的版次，順序同 `chunks`。

    對照表裡查不到某個 chunk 的文件時丟出 `ValueError`：查不到就當成要留或要丟，
    都會讓過濾在沒有人發現的情況下出錯。
    """
    editions = []
    for i, chunk in enumerate(chunks):
        try:
            editions.append(check_edition(edition_of[chunk.doc]))
        except KeyError:
            raise ValueError(
                f"第 {i} 個 chunk 的文件 {chunk.doc!r} 不在 edition_of 裡，無法判斷版次"
            ) from None
    return editions
