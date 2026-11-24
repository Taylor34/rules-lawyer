"""s1 sanity 不合格的原因分析：逐段分類 BM25、dense、sparse 沒找到的必要段落。

在 repo 根目錄執行（要切 s1、跑 bge-m3，需要 GPU 與 pgvector，和 T30a 的 sanity 相同前提）：

    PYTHONPATH=. uv run --group model python experiments/2026-11-24-s1-sanity-diagnosis/diagnose.py

- 讀 T30a 的 sanity 輸出 `data/runs/v1v2/sanity/s1-<檢索器>.json`，以同樣的查詢（必要段落主要位置的原文）
  重跑三個檢索器，取完整的前 100 名，用來看「應該排第 1 的 chunk」排在第幾名。
- 不改切塊、檢索器與評測集，參數照 T30a（`scripts.experiment_retrievers` 的預設值）。
- 逐段的結果寫到 `data/runs/v1v2/sanity-diagnosis/diagnosis.json`（不進版控）；標準輸出只有 ID、位置、數字，
  不含語料原文。分類的定義見同目錄的 README.md 第 2 節。
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.harness import load_dataset  # noqa: E402
from scripts import experiment_retrievers as er  # noqa: E402

DATASET = ROOT / "eval" / "dataset" / "w40k.toml"
SANITY = ROOT / "data" / "runs" / "v1v2" / "sanity"
OUT = ROOT / "data" / "runs" / "v1v2" / "sanity-diagnosis"
RETRIEVERS = ("bm25", "dense", "sparse")
WORD = re.compile(r"\w+", re.UNICODE)


def base(doc: str) -> str:
    """文件 ID 去掉 `@版本`。"""
    return doc.split("@", 1)[0]


def edition(doc: str) -> str:
    """文件的版次：ID 裡含 `:10th` 就是 10th，否則 11th（這個語料只有這兩種）。"""
    return "10th" if ":10th" in doc else "11th"


def norm(text: str) -> str:
    """比對逐字重複用：小寫、連續空白合併成一個空白。"""
    return " ".join(text.lower().split())


def words(text: str) -> Counter[str]:
    return Counter(w.lower() for w in WORD.findall(text))


def containment(query: Counter[str], chunk: Counter[str]) -> float:
    """查詢的詞（多重集合）出現在 chunk 裡的比例。"""
    total = sum(query.values())
    if not total:
        return 0.0
    return sum((query & chunk).values()) / total


def overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def main() -> int:
    chunks = er.chunk_set("s1", 256).chunks
    layers = {layer.doc: layer for layer in er.layers()}
    norm_docs = {doc: norm(layer.text) for doc, layer in layers.items()}
    by_doc: dict[str, list[Any]] = {}
    for chunk in chunks:
        by_doc.setdefault(chunk.doc, []).append(chunk)
    key_of = {(c.doc, c.start, c.end): c for c in chunks}
    count_tokens = er.token_counter()

    def raw(chunk: Any) -> str:
        return layers[chunk.doc].text[chunk.start : chunk.end]

    dataset = load_dataset(DATASET)
    stored = {
        r: json.loads((SANITY / f"s1-{r}.json").read_text(encoding="utf-8"))
        for r in RETRIEVERS
    }
    if stored["bm25"]["dataset"]["sha256"] != dataset.file_sha256:
        print("評測集的雜湊和 sanity 輸出不同", file=sys.stderr)
        return 1

    records: list[dict[str, Any]] = []
    for i, p in enumerate(stored["bm25"]["passages"]):
        doc, start, end = p["doc"], p["start"], p["end"]
        text = layers[doc].text[start:end]
        qwords = words(text)
        length = end - start
        # 和段落重疊的 s1 chunk 與單一 chunk 能達到的最大覆蓋率
        over = [c for c in by_doc[doc] if overlap(c.start, c.end, start, end)]
        best_cov = max(overlap(c.start, c.end, start, end) for c in over) / length
        full = [c for c in over if c.start <= start and c.end >= end]
        # 沒被覆蓋的字元是不是只有空白（段落邊界含空白、chunk 去掉頭尾空白造成）
        best = max(over, key=lambda c: overlap(c.start, c.end, start, end))
        uncovered = (
            text[: max(0, best.start - start)] + text[max(0, best.end - start) :]
        )
        target = full[0] if full else best
        # 逐字重複：正規化後的段落原文出現在哪些文件（含自己）
        needle = norm(text)
        dup_docs = sorted(d for d, t in norm_docs.items() if needle in t)
        rec: dict[str, Any] = {
            "question": p["question"],
            "passage": p["passage"],
            "doc": doc,
            "start": start,
            "end": end,
            "chars": length,
            "tokens": count_tokens(text),
            "overlapping_chunks": len(over),
            "best_single_coverage": best_cov,
            "full_chunk": bool(full),
            "uncovered_only_whitespace": (not full) and uncovered.strip() == "",
            "target_chunk": {
                "start": target.start,
                "end": target.end,
                "tokens": target.tokens,
                "part": target.part,
                "parts": target.parts,
                "query_share": count_tokens(text) / target.tokens
                if target.tokens
                else None,
            },
            "verbatim_in_docs": dup_docs,
            "retrievers": {},
        }
        for r in RETRIEVERS:
            sp = stored[r]["passages"][i]
            assert (sp["question"], sp["passage"]) == (p["question"], p["passage"])
            results = getattr(er, r)(text)
            first = results[0] if results else None
            same_as_stored = (
                first is not None
                and sp["rank1"] is not None
                and first["doc"] == sp["rank1"]["doc"]
                and first["spans"] == sp["rank1"]["spans"]
            )
            target_rank = next(
                (
                    x["rank"]
                    for x in results
                    if x["doc"] == doc and x["spans"] == [[target.start, target.end]]
                ),
                None,
            )
            info: dict[str, Any] = {
                "found": sp["found"],
                "rerun_rank1_same": same_as_stored,
                "target_rank": target_rank,
                "returned": len(results),
                # 對照：查詢改成目標 chunk 放進索引的文字（前綴加原文），目標 chunk 排第幾名
                "chunk_query_rank": next(
                    (
                        x["rank"]
                        for x in getattr(er, r)(target.text)
                        if x["doc"] == doc
                        and x["spans"] == [[target.start, target.end]]
                    ),
                    None,
                ),
            }
            if first is not None:
                s0, s1 = first["spans"][0]
                c = key_of.get((first["doc"], s0, s1))
                rank1_words = words(raw(c)) if c else Counter()
                target_score = next(
                    (x["score"] for x in results if x["rank"] == target_rank), None
                )
                info["rank1"] = {
                    "doc": first["doc"],
                    "same_doc": first["doc"] == doc,
                    "edition": edition(first["doc"]),
                    "overlaps_passage": first["doc"] == doc
                    and overlap(s0, s1, start, end) > 0,
                    "query_containment": containment(qwords, rank1_words),
                    "verbatim": norm(raw(c)).find(needle) >= 0 if c else False,
                    "tokens": first["tokens"],
                    "score": first["score"],
                    "part": c.part if c else None,
                }
                info["target_score"] = target_score
            info["category"] = categorize(rec, info) if not sp["found"] else None
            rec["retrievers"][r] = info
        records.append(rec)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "diagnosis.json").write_text(
        json.dumps(
            {
                "format": "rules-lawyer/s1-sanity-diagnosis@1",
                "dataset_sha256": dataset.file_sha256,
                "chunk_set_sha256": er.chunk_set("s1", 256).sha256,
                "passages": records,
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    report(records)
    return 0


def categorize(rec: dict[str, Any], info: dict[str, Any]) -> str:
    """沒找到的段落分到一類（依序判斷，先符合的先算）。定義見 README 第 2 節。"""
    rank1 = info.get("rank1")
    if rank1 is None:
        return "0 沒有回傳結果"
    if not rec["full_chunk"]:
        return "1 切斷"
    if len(rec["verbatim_in_docs"]) > 1:
        return "2 原文逐字重複"
    if rank1["edition"] == "10th":
        return "3 第 1 名是 10th"
    if rank1["same_doc"]:
        return "4 第 1 名是同一份文件別處"
    return "5 第 1 名是其他 11th 文件"


def report(records: list[dict[str, Any]]) -> None:
    n = len(records)
    print(f"必要段落 {n} 個")
    print(f"- 有單一 chunk 完整覆蓋的：{sum(r['full_chunk'] for r in records)}")
    nf = [r for r in records if not r["full_chunk"]]
    print(
        f"- 沒有的：{len(nf)}（其中沒覆蓋的只有空白：{sum(r['uncovered_only_whitespace'] for r in nf)}）"
    )
    for r in nf:
        print(
            f"  - {r['question']}#{r['passage']} {base(r['doc'])} chars={r['chars']} "
            f"tokens={r['tokens']} 重疊 chunk={r['overlapping_chunks']} "
            f"最大單一覆蓋={r['best_single_coverage']:.4f}"
        )
    print(
        f"- 原文逐字出現在 2 份以上文件的：{sum(len(r['verbatim_in_docs']) > 1 for r in records)}"
    )
    print()
    for name in RETRIEVERS:
        misses = [r for r in records if not r["retrievers"][name]["found"]]
        same = sum(r["retrievers"][name]["rerun_rank1_same"] for r in records)
        print(f"## {name}：沒找到 {len(misses)}，重跑後第 1 名和 T30a 相同 {same}/{n}")
        full = [r for r in records if r["full_chunk"]]
        ranks = [r["retrievers"][name]["target_rank"] or 10**9 for r in full]
        print(
            f"  有完整覆蓋 chunk 的 {len(full)} 段：目標 chunk 排第 1 {sum(x == 1 for x in ranks)}、"
            f"前 3 {sum(x <= 3 for x in ranks)}、前 10 {sum(x <= 10 for x in ranks)}、"
            f"不在前 100 {sum(x == 10**9 for x in ranks)}"
        )
        cq = [r["retrievers"][name]["chunk_query_rank"] for r in records]
        print(
            f"  對照（查詢 = 目標 chunk 的文字）：目標 chunk 排第 1 {sum(x == 1 for x in cq)}/{n}，名次 {sorted(x or 10**9 for x in cq if x != 1)}"
        )
        miss_ed = Counter(r["retrievers"][name]["rank1"]["edition"] for r in misses)
        miss_same = sum(r["retrievers"][name]["rank1"]["same_doc"] for r in misses)
        print(
            f"  沒找到的段落，第 1 名的版次 {dict(miss_ed)}，和段落同一份文件 {miss_same}"
        )
        for cat, k in sorted(
            Counter(r["retrievers"][name]["category"] for r in misses).items()
        ):
            print(f"  {cat}: {k}")
        for r in misses:
            info = r["retrievers"][name]
            rk = info.get("rank1") or {}
            print(
                f"  - {r['question']}#{r['passage']} {base(r['doc'])} "
                f"tokens={r['tokens']}/{r['target_chunk']['tokens']} "
                f"目標名次={info['target_rank']} 第1名={base(rk.get('doc', '-'))} "
                f"part={rk.get('part')} 含查詢詞={rk.get('query_containment', 0):.2f} "
                f"逐字={rk.get('verbatim')} 分數 {rk.get('score', 0):.4f} vs 目標 "
                f"{(info.get('target_score') or 0):.4f} | {info['category']}"
            )
        print()


if __name__ == "__main__":
    raise SystemExit(main())
