"""w40k-017 的診斷：必要段落在各檢索設定排第幾名，以及前 5 名來自規則書還是數據卡。

在 repo 根目錄執行（只讀評測集的位置與 v3 消融重跑的評分輸出，不需要 GPU、不呼叫 API）：

    uv run python experiments/2026-12-01-w40k-017-diagnosis/ranks.py

- 評分輸出在 data/runs/v3-1.0.0/（不進版控），是 experiments/2026-12-01-v3-ablation-1.0.0/ 那一次的結果。
- 只看 dev、清楚版。輸出只有題號、名次與數字，不含題目、回答或語料原文。
- 「規則書」指文件 ID 以 gw: 開頭的文件（Core Rules 與 Universal Rules Updates）；
  「數據卡」指 wahapedia: 開頭的文件。
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from eval.harness import load_dataset

DATASET = Path("eval/dataset/w40k.toml")
SETTINGS = {
    "R0": "s1-bm25",
    "C1": "c1-dense",
    "C2": "c2-hybrid",
    "C3": "c3-dense-rr",
    "C4": "c4-dense-vf",
    "C5": "c5-hybrid-rr",
    "C6": "c6-hybrid-vf",
    "C7": "c7-dense-rr-vf",
    "C8": "c8-hybrid-rr-vf",
}
TOP = 5


def is_rules(doc: str) -> bool:
    return doc.startswith("gw:")


def clear_results(run: dict, qid: str) -> list[dict]:
    question = next(q for q in run["questions"] if q["id"] == qid)
    return question["variants"]["clear"]["results"]


def rank_of(results: list[dict], passage) -> int | None:
    """第一個單獨完整蓋住這個必要段落（主要位置或任何一個替代位置）的結果排第幾名；沒有就回傳 None。"""
    for result in results:
        for position in passage.positions:
            if result["doc"] == position.doc and any(
                s <= position.start and e >= position.end for s, e in result["spans"]
            ):
                return result["rank"]
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=Path("data/runs/v3-1.0.0"))
    parser.add_argument("--question", default="w40k-017")
    args = parser.parse_args()

    dataset = load_dataset(DATASET)
    questions = [q for q in dataset.select(split="dev") if q.evidence]
    runs = {
        code: json.loads((args.runs / f"{name}.json").read_text(encoding="utf-8"))
        for code, name in SETTINGS.items()
    }
    shas = {run["dataset"]["sha256"] for run in runs.values()}
    assert shas == {dataset.file_sha256}, "評分輸出和現在的評測集不是同一個版本"
    print(
        f"評測集 {dataset.meta.version}，sha256 {dataset.file_sha256}；dev 可計分 {len(questions)} 題\n"
    )

    target = next(q for q in questions if q.id == args.question)
    print(f"## {args.question}：必要段落的名次與前 {TOP} 名的來源\n")
    header = " | ".join(f"段落 {i + 1} 的名次" for i in range(len(target.evidence)))
    print(f"| 設定 | {header} | 前 {TOP} 名：規則書 | 前 {TOP} 名：數據卡 |")
    print("|---|" + "---|" * (len(target.evidence) + 2))
    for code, run in runs.items():
        results = clear_results(run, target.id)
        ranks = [rank_of(results, p) for p in target.evidence]
        top = results[:TOP]
        rules = sum(is_rules(r["doc"]) for r in top)
        cells = " | ".join("前 100 名以外" if r is None else str(r) for r in ranks)
        print(f"| {code} | {cells} | {rules} | {len(top) - rules} |")
    print(
        "\n段落依評測集 evidence 的順序："
        + "；".join(
            f"段落 {i + 1} 在 {'規則書' if is_rules(p.primary.doc) else '數據卡'}"
            for i, p in enumerate(target.evidence)
        )
    )

    groups = {
        "必要段落全部在規則書": [
            q for q in questions if all(is_rules(p.primary.doc) for p in q.evidence)
        ],
        "至少一個必要段落在數據卡": [
            q for q in questions if any(not is_rules(p.primary.doc) for p in q.evidence)
        ],
    }
    print(f"\n## dev 全部可計分題目：前 {TOP} 名裡規則書的筆數\n")
    print(
        f"| 題目分組 | 題數 | 設定 | 平均 | 中位數 | 前 {TOP} 名沒有任何規則書的題數 | 前 {TOP} 名全是規則書的題數 |"
    )
    print("|---|---|---|---|---|---|---|")
    for label, members in groups.items():
        for code in ("C1", "C4", "C7", "C8"):
            counts = [
                sum(is_rules(r["doc"]) for r in clear_results(runs[code], q.id)[:TOP])
                for q in members
            ]
            print(
                f"| {label} | {len(members)} | {code} | {statistics.mean(counts):.2f} | {statistics.median(counts)} | "
                f"{sum(c == 0 for c in counts)} | {sum(c == TOP for c in counts)} |"
            )

    rules_only = groups["必要段落全部在規則書"]
    print("\n## 必要段落全部在規則書的題目：C8 前 5 名的規則書筆數（逐題）\n")
    print("| 題目 | 必要段落數 | C4 | C7 | C8 |")
    print("|---|---|---|---|---|")
    for q in rules_only:
        cells = [
            sum(is_rules(r["doc"]) for r in clear_results(runs[code], q.id)[:TOP])
            for code in ("C4", "C7", "C8")
        ]
        print(f"| {q.id} | {len(q.evidence)} | " + " | ".join(map(str, cells)) + " |")


if __name__ == "__main__":
    main()
