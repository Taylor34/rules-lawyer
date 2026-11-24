"""切塊器輸出的共同檢查：A-09（不重不漏）、A-10（不超過上限）。

test_chunk_pack.py 用自編的文字，test_chunk_corpus.py 用真實語料（R-02），兩邊共用這裡的檢查。
檢查是照 experiments/2026-11-24-chunking/README.md 第 6 節的字面寫的，不呼叫切塊器自己的程式。
"""

from collections.abc import Callable, Sequence

from rules_lawyer.ingest import Chunk


def check_partition(text: str, chunks: Sequence[Chunk]) -> None:
    """A-09：依原文順序、互不重疊、都在文件範圍內；每個非空白字元剛好落在一個 chunk 內。"""
    prev_end = 0
    for i, chunk in enumerate(chunks):
        assert chunk.index == i, f"index 不連續：第 {i} 塊是 {chunk.index}"
        assert 0 <= chunk.start < chunk.end <= len(text), f"範圍不合法：{chunk}"
        assert chunk.start >= prev_end, f"第 {i} 塊與前一塊重疊或順序錯誤"
        prev_end = chunk.end
    covered = [0] * len(text)
    for chunk in chunks:
        for pos in range(chunk.start, chunk.end):
            covered[pos] += 1
    for pos, ch in enumerate(text):
        if not ch.isspace():
            assert covered[pos] == 1, (
                f"位置 {pos} 的非空白字元落在 {covered[pos]} 個 chunk 內"
            )


def check_limits(
    chunks: Sequence[Chunk],
    *,
    limit: int,
    count_tokens: Callable[[str], int],
    over_limit: int,
) -> None:
    """A-10：除了回報為超過上限的塊，token 數都不超過上限，而且等於用同一個算法重算的值。"""
    over = 0
    for chunk in chunks:
        assert chunk.tokens == count_tokens(chunk.text), (
            f"token 數與重算的值不同：{chunk}"
        )
        if chunk.tokens > limit:
            over += 1
    assert over == over_limit, f"超過上限的塊有 {over} 個，回報的是 {over_limit}"


def check_prompt_text(text: str, chunks: Sequence[Chunk]) -> None:
    """放進 prompt 的文字以範圍內的原文結尾；有前綴時是「前綴、換行、原文」。"""
    for chunk in chunks:
        body = text[chunk.start : chunk.end]
        assert chunk.text == body or chunk.text.endswith("\n" + body), chunk
