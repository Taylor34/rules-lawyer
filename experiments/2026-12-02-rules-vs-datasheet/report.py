"""T43a 的報表：必要段落在規則書還是數據卡、C8 的前 5 名，以及標題直查與順著條號展開的結果。

在 repo 根目錄執行（只讀評測集的位置與 score、compare 的輸出，不需要 GPU、不呼叫 API）：

    uv run python experiments/2026-12-02-rules-vs-datasheet/report.py

- 讀 `data/runs/v3-1.0.0/c8-hybrid-rr-vf.json`（C8 基準）與 `data/runs/t43a/` 的四份 score 輸出、
  四份 compare 輸出（同目錄的 run.sh 產生，不進版控）。
- 只看 dev、清楚版、門檻 1.0。輸出只有題號、名次、條號與數字，不含題目、回答或語料原文。
- 「規則書」指文件 ID 以 gw: 開頭的文件（Core Rules 與 Universal Rules Updates）；
  「數據卡」指 wahapedia: 開頭的文件。和 experiments/2026-12-01-w40k-017-diagnosis/ranks.py 相同。
- 「前 5 名湊齊」是前 5 筆完整蓋住全部必要段落（harness 的 k=5 命中）；「預算 1024 命中」是
  固定 token 預算 1,024 的命中。名次是「第一個單獨完整蓋住這個段落的結果」排第幾名。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from eval.harness import load_dataset

DATASET = Path("eval/dataset/w40k.toml")
BASE = Path("data/runs/v3-1.0.0/c8-hybrid-rr-vf.json")
RUNS = Path("data/runs/t43a")
# 代號 → (score 輸出的檔名, 說明)
SETTINGS = {
    "OFF": ("off", "兩種都關閉（對照：應與 C8 相同）"),
    "H": ("heading", "標題直查"),
    "X": ("reference", "順著條號展開"),
    "HX": ("both", "兩種都開（先標題直查、再展開）"),
}
TOP = 5
K5 = "k=5"
BUDGET = "tokens=1024"
TH = "1.0"
TARGET = "w40k-017"


def is_rules(doc: str) -> bool:
    return doc.startswith("gw:")


def source(doc: str) -> str:
    return "規則書" if is_rules(doc) else "數據卡"


def by_id(run: dict) -> dict[str, dict]:
    return {q["id"]: q for q in run["questions"]}


def clear(run_q: dict) -> dict:
    return run_q["variants"]["clear"]


def rank_of(results: list[dict], passage) -> int | None:
    for result in results:
        for position in passage.positions:
            if result["doc"] == position.doc and any(
                s <= position.start and e >= position.end for s, e in result["spans"]
            ):
                return result["rank"]
    return None


def hit(run_q: dict, cutoff: str) -> bool:
    return clear(run_q)["scores"][cutoff]["hit"][TH]


def found(run_q: dict, cutoff: str) -> int:
    return sum(p["found"][TH] for p in clear(run_q)["scores"][cutoff]["passages"])


def yes(value: bool) -> str:
    return "是" if value else "否"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--runs", type=Path, default=RUNS)
    args = parser.parse_args()

    dataset = load_dataset(DATASET)
    questions = [q for q in dataset.select(split="dev") if q.evidence]
    base = json.loads(args.base.read_text(encoding="utf-8"))
    runs = {
        code: json.loads((args.runs / f"{name}.json").read_text(encoding="utf-8"))
        for code, (name, _) in SETTINGS.items()
    }
    compares = {
        code: json.loads(
            (args.runs / "compare" / f"{name}_vs_c8.json").read_text(encoding="utf-8")
        )
        for code, (name, _) in SETTINGS.items()
    }
    for run in [base, *runs.values()]:
        assert run["dataset"]["sha256"] == dataset.file_sha256, "評分輸出和評測集版本不同"
        assert run["dataset"]["split"] == "dev"
    for cmp in compares.values():
        assert cmp["dataset"]["sha256"] == dataset.file_sha256
        assert cmp["b"]["config_hash"] == base["config_hash"], "compare 的 B 不是 C8 基準"
    c8 = by_id(base)
    print(
        f"評測集 {dataset.meta.name} {dataset.meta.version}，sha256 {dataset.file_sha256}；"
        f"dev 可計分 {len(questions)} 題\n"
    )
    print(f"C8 基準：`{args.base}`，config_hash `{base['config_hash']}`\n")

    # ---------------------------------------------------------------- 表 1（AC1）
    print("## 表 1：dev 可計分題目的必要段落來源與 C8 的前 5 名\n")
    print(
        "| 題目 | 必要段落的來源（依評測集順序） | 全部在規則書 | C8 前 5 名：規則書 | "
        "C8 前 5 名：數據卡 | C8 前 5 名湊齊 | C8 預算 1024 命中 |"
    )
    print("|---|---|---|---|---|---|---|")
    rules_only_missing = []
    for q in questions:
        run_q = c8[q.id]
        top = clear(run_q)["results"][:TOP]
        rules = sum(is_rules(r["doc"]) for r in top)
        all_rules = all(is_rules(p.primary.doc) for p in q.evidence)
        k5 = hit(run_q, K5)
        if all_rules and not k5:
            rules_only_missing.append((q.id, rules))
        srcs = "、".join(source(p.primary.doc) for p in q.evidence)
        print(
            f"| {q.id} | {srcs} | {yes(all_rules)} | {rules} | {len(top) - rules} | "
            f"{yes(k5)} | {yes(hit(run_q, BUDGET))} |"
        )
    n_rules_only = sum(all(is_rules(p.primary.doc) for p in q.evidence) for q in questions)
    print(
        f"\n必要段落全部在規則書：{n_rules_only} 題；"
        f"其中 C8 前 5 名沒有湊齊：{len(rules_only_missing)} 題"
    )
    print("、".join(qid for qid, _ in rules_only_missing))
    few = [qid for qid, rules in rules_only_missing if rules < 2]
    print(f"其中前 5 名的規則書不到 2 筆：{len(few)} 題（{'、'.join(few) or '無'}）\n")

    # ---------------------------------------------------------------- 表 2（AC3、AC5）
    print("## 表 2：各做法在預算 1024 的結果與對 C8 的配對比較\n")
    print(
        "| 設定 | 命中題數 | 找到的必要段落數 | 勝 | 負 | 平 | exact McNemar p | "
        "勝的題目 | 負的題目（原本命中、變成沒命中） |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    total = sum(len(q.evidence) for q in questions)
    hits = sum(hit(c8[q.id], BUDGET) for q in questions)
    passages = sum(found(c8[q.id], BUDGET) for q in questions)
    print(f"| C8（基準） | {hits} | {passages}／{total} | — | — | — | — | — | — |")
    for code, (_, label) in SETTINGS.items():
        run = by_id(runs[code])
        cmp = compares[code]
        hits = sum(hit(run[q.id], BUDGET) for q in questions)
        passages = sum(found(run[q.id], BUDGET) for q in questions)
        assert cmp["n"] == len(questions)
        print(
            f"| {code} {label} | {hits} | {passages}／{total} | {cmp['wins']} | "
            f"{cmp['losses']} | {cmp['ties']} | {cmp['mcnemar_exact_p']:.4g} | "
            f"{'、'.join(cmp['ids']['wins']) or '無'} | {'、'.join(cmp['ids']['losses']) or '無'} |"
        )

    # 前 5 名湊齊（給 prompt 的筆數）也列一份，對照診斷紀錄
    print("\n前 5 名湊齊的題數（k=5）：")
    print(
        "、".join(
            [f"C8 {sum(hit(c8[q.id], K5) for q in questions)}"]
            + [
                f"{code} {sum(hit(by_id(runs[code])[q.id], K5) for q in questions)}"
                for code in SETTINGS
            ]
        )
    )

    # ---------------------------------------------------------------- 表 3（AC4）
    target = next(q for q in questions if q.id == TARGET)
    print(f"\n## 表 3：{TARGET} 的必要段落排第幾名\n")
    header = " | ".join(
        f"段落 {i + 1}（{source(p.primary.doc)}）的名次"
        for i, p in enumerate(target.evidence)
    )
    print(f"| 設定 | {header} | 前 5 名湊齊 | 預算 1024 命中 |")
    print("|---|" + "---|" * (len(target.evidence) + 2))
    rows = [("C8（基準）", c8[TARGET])] + [
        (f"{code} {label}", by_id(runs[code])[TARGET])
        for code, (_, label) in SETTINGS.items()
    ]
    for label, run_q in rows:
        ranks = [rank_of(clear(run_q)["results"], p) for p in target.evidence]
        cells = " | ".join("前 100 名以外" if r is None else str(r) for r in ranks)
        print(f"| {label} | {cells} | {yes(hit(run_q, K5))} | {yes(hit(run_q, BUDGET))} |")

    # ---------------------------------------------------------------- AC11
    print("\n## 對照：兩種都關閉時和 C8 基準是否相同\n")
    off = by_id(runs["OFF"])
    same_hits = True
    same_results = True
    for qid, base_q in c8.items():
        off_q = off[qid]
        if base_q != off_q:
            same_results = False
        # 無答案題沒有 variants（不計分）
        for variant, base_v in base_q.get("variants", {}).items():
            off_v = off_q["variants"][variant]
            if not base_v.get("scored"):
                continue
            for cutoff, score in base_v["scores"].items():
                if score["hit"] != off_v["scores"][cutoff]["hit"]:
                    same_hits = False
    print(f"- config_hash：OFF `{runs['OFF']['config_hash']}`，C8 `{base['config_hash']}`")
    print(
        f"- 逐題命中（全部題目、兩種查詢版本、7 種截斷、兩個門檻）和 C8 相同：{yes(same_hits)}"
    )
    print(
        f"- 逐題的輸出（檢索結果的名次、文件、範圍、token 數與全部分數）和 C8 相同：{yes(same_results)}"
    )
    print(
        f"- OFF 對 C8（預算 1024）：勝 {compares['OFF']['wins']}、負 {compares['OFF']['losses']}"
    )

    # ---------------------------------------------------------------- 帶入的統計（trace）
    print("\n## 帶入的 chunk（清楚版，追蹤紀錄）\n")
    print("| 設定 | 有帶入的題數 | 帶入的 chunk 數（合計） | 帶入的條號數（合計） |")
    print("|---|---|---|---|")
    for code, (name, label) in SETTINGS.items():
        trace = args.runs / "trace" / f"{name}.jsonl"
        if code == "OFF" or not trace.exists():
            continue
        # 追蹤紀錄每次查詢一行，清楚版與模糊版都有；這裡只取清楚版的查詢
        clear_sha = clear_query_hashes(questions)
        n_q = n_chunks = n_rules = 0
        for line in trace.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record["query_sha256"] not in clear_sha:
                continue
            injected = record.get("injected", [])
            n_q += bool(injected)
            n_chunks += len(injected)
            n_rules += len({i["rule"] for i in injected})
        print(f"| {code} {label} | {n_q} | {n_chunks} | {n_rules} |")


def clear_query_hashes(questions) -> set[str]:
    import hashlib

    return {hashlib.sha256(q.question_clear.encode("utf-8")).hexdigest() for q in questions}


if __name__ == "__main__":
    main()
