"""T22 切塊實驗設計：dev、ready 題目的必要段落統計（長度、文件、同題各段的距離）。

只讀 eval/dataset/，只印數字與 ID，不含題目或語料原文。只看 dev，不看 test。
在 repo 根目錄執行：PYTHONPATH=. uv run python experiments/2026-11-24-chunking/evidence_stats.py
"""

import statistics as st
from collections import Counter, defaultdict

from eval.harness import load_dataset


def kind(doc: str) -> str:
    logical = doc.split("@")[0]
    parts = logical.split(":")
    return ":".join(parts[:3])


def pct(values: list[int], q: float) -> int:
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def main() -> None:
    ds = load_dataset("eval/dataset/w40k.toml")
    qs = ds.select()
    print(
        f"評測集 {ds.meta.version} sha256 {ds.file_sha256[:12]}；dev、ready：{len(qs)} 題"
    )
    print("類型：", dict(Counter(q.type for q in qs)))

    lengths: dict[str, list[int]] = defaultdict(list)
    n_passages = Counter()
    alts = 0
    windows = []  # 同一題、同一文件內所有必要段落的 [min start, max end) 長度
    cross_doc = 0
    for q in qs:
        n_passages[len(q.evidence)] += 1
        by_doc: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for p in q.evidence:
            pos = p.primary
            lengths[kind(pos.doc)].append(pos.end - pos.start)
            by_doc[pos.doc].append((pos.start, pos.end))
            alts += len(p.alts)
        if len(by_doc) > 1:
            cross_doc += 1
        for doc, spans in by_doc.items():
            if len(spans) > 1:
                lo = min(s for s, _ in spans)
                hi = max(e for _, e in spans)
                pages = sorted(
                    {p.primary.page for p in q.evidence if p.primary.doc == doc}
                )
                windows.append((q.id, q.type, kind(doc), len(spans), hi - lo, pages))

    print("每題必要段落數：", dict(sorted(n_passages.items())))
    print("跨文件的題數：", cross_doc, "；替代位置總數：", alts)
    print()
    print("必要段落（主要位置）長度，單位字元：")
    allv: list[int] = []
    for k, v in sorted(lengths.items()):
        allv += v
        print(
            f"  {k:24s} n={len(v):3d} min={min(v):4d} 中位數={int(st.median(v)):4d} "
            f"p90={pct(v, 0.9):4d} max={max(v):4d}"
        )
    print(
        f"  {'全部':24s} n={len(allv):3d} min={min(allv):4d} 中位數={int(st.median(allv)):4d} "
        f"p90={pct(allv, 0.9):4d} max={max(allv):4d}"
    )
    print()
    print("同一題在同一文件有 2 個以上必要段落時，涵蓋全部段落所需的連續範圍：")
    for qid, typ, k, n, w, pages in sorted(windows, key=lambda x: x[4]):
        print(f"  {qid:10s} {typ:12s} {k:22s} 段落數={n} 範圍={w:6d} 字元 頁={pages}")

    # old（舊版）段落所在文件
    old_docs = Counter()
    for q in qs:
        if q.old:
            for p in q.old.evidence:
                old_docs[kind(p.primary.doc)] += 1
    print()
    print("舊版段落所在文件：", dict(old_docs))


if __name__ == "__main__":
    main()
