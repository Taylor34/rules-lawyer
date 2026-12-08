"""T22 切塊實驗設計：理想情況下，每題最少需要幾個 chunk 才能蓋住全部必要段落。

假設 chunk 是同一文件內長度不超過 C 字元的連續範圍，而且邊界可以任意對齊（最有利的情況），
用貪婪法算蓋住一題全部主要位置所需的最少 chunk 數。這是上限分析：真實的切塊器邊界不會剛好
對齊，檢索也不會剛好把需要的 chunk 排在最前面。

另外算「一頁一個 chunk、一張 datasheet 一個 chunk」時每題需要的 chunk 數。

只讀 eval/dataset/ 的 dev、ready 題目，只印數字與 ID。
在 repo 根目錄執行：PYTHONPATH=. uv run python experiments/2026-11-24-chunking/chunk_ceiling.py
"""

from collections import Counter, defaultdict

from eval.harness import load_dataset

SIZES = (300, 400, 600, 800, 1000, 1200, 1600, 2400)


def min_windows(spans: list[tuple[int, int]], size: int) -> int:
    """同一文件內，用長度 <= size 的視窗蓋住所有範圍的聯集，最少要幾個。

    比視窗長的範圍由相鄰的幾個視窗接起來蓋（計分看的是範圍聯集，ADR-0001 第 11 節）。
    """
    spans = sorted(spans)
    count = 0
    i = 0
    point = spans[0][0]  # 還沒被蓋住的最左邊字元
    while i < len(spans):
        count += 1
        right = point + size
        while i < len(spans) and spans[i][1] <= right:
            i += 1
        if i < len(spans):
            point = max(spans[i][0], right)
    return count


def main() -> None:
    ds = load_dataset("eval/dataset/w40k.toml")
    qs = [q for q in ds.select() if q.evidence]
    print(f"評測集 {ds.meta.version}；dev、ready、有必要段落：{len(qs)} 題")
    print()
    print(
        "理想對齊時每題最少需要的 chunk 數（列：chunk 上限字元數；欄：需要 1、2、3、4 個的題數）"
    )
    print(f"  {'上限':>6s}  1個  2個  3個  4個  5個以上")
    for size in SIZES:
        dist = Counter()
        for q in qs:
            by_doc: dict[str, list[tuple[int, int]]] = defaultdict(list)
            for p in q.evidence:
                by_doc[p.primary.doc].append((p.primary.start, p.primary.end))
            dist[sum(min_windows(v, size) for v in by_doc.values())] += 1
        more = sum(v for k, v in dist.items() if k >= 5)
        print(
            f"  {size:6d}  {dist[1]:3d}  {dist[2]:3d}  {dist[3]:3d}  {dist[4]:3d}  {more:3d}"
        )

    print()
    dist = Counter()
    for q in qs:
        units = {(p.primary.doc, p.primary.page) for p in q.evidence}
        dist[len(units)] += 1
    print(
        "一頁（或一張 datasheet）一個 chunk 時，每題需要的 chunk 數：",
        dict(sorted(dist.items())),
    )

    print()
    print("必要段落所在文件（主要位置）：")
    src = Counter()
    for q in qs:
        for p in q.evidence:
            logical = p.primary.doc.split("@")[0].split(":")
            src[":".join(logical[:3])] += 1
    for k, v in sorted(src.items()):
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
