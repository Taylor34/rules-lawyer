"""T43：test 執行的輸出檔清單、檢索指標、引用正確率與 agent 組的覆蓋（不需要評分的部分）。

在 repo 根目錄執行（只讀 data/runs/test/ 的輸出與評測集的位置，不呼叫 API）：

    PYTHONPATH=. uv run python experiments/2026-12-01-test-eval/tables.py

輸出只有檔名、雜湊、題號與數字，不含題目與回答。
"""

from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path

from eval.harness import Retrieved, load_dataset
from eval.harness.evaluate import to_required
from eval.harness.scoring import score_passage

DATASET = Path("eval/dataset/w40k.toml")
RUNS = Path("data/runs/test")
GROUPS = Path("experiments/2026-12-01-test-eval-prereg/groups.test.json")
RETRIEVAL = {
    "R1": ("v1：BM25", "s1-bm25"),
    "R2": ("v2：dense", "c1-dense"),
    "R3": ("v3：C8", "c8-hybrid-rr-vf"),
    "R4": ("C7（C8 拿掉 hybrid）", "c7-dense-rr-vf"),
}
THRESHOLD = 1.0


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ids(values) -> str:
    values = sorted(values)
    return "、".join(v.removeprefix("w40k-") for v in values) if values else "無"


def retrieved(items) -> list[Retrieved]:
    return [
        Retrieved(
            rank=i,
            doc=x["doc"],
            spans=tuple((int(s), int(e)) for s, e in x["spans"]),
            tokens=int(x["tokens"]),
        )
        for i, x in enumerate(items, start=1)
    ]


def main() -> None:
    dataset = load_dataset(DATASET)
    questions = {q.id: q for q in dataset.select(split="test")}
    answerable = [q for q in questions.values() if q.evidence]
    spec = json.loads(GROUPS.read_text(encoding="utf-8"))
    w = print

    w(
        f"評測集 {dataset.meta.version}，sha256 `{dataset.file_sha256}`；test {len(questions)} 題（有答案 {len(answerable)}、無答案 {len(questions) - len(answerable)}）\n"
    )

    w("## 作答的輸出檔\n")
    w(
        "| 代號 | 組別 | 模型 | 輸出檔 | 設定雜湊 | 檔案 sha256 | 題數／失敗／拒絕／截斷 | prompt token | completion token | 成本（美元） |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|")
    total = 0.0
    runs = {}
    for g in spec["groups"]:
        path = Path(g["answers"])
        run = json.loads(path.read_text(encoding="utf-8"))
        runs[g["code"]] = run
        assert (
            run["dataset"]["sha256"] == dataset.file_sha256
            and run["dataset"]["split"] == "test"
        ), g["code"]
        results = run["results"]
        generator = run["config"]["generator"]
        prompt = sum(r["prompt_tokens"] for r in results)
        completion = sum(r["completion_tokens"] for r in results)
        cost = (prompt * g["input_price"] + completion * g["output_price"]) / 1e6
        total += cost
        finish = [r.get("finish_reason") for r in results]
        w(
            f"| {g['code']} | {g['label']} | `{generator.get('model') or generator.get('adapter')}` | `{path}` | `{run['config_hash'][:12]}` | "
            f"`{sha(path)[:12]}` | {len(results)}／{sum(1 for r in results if r.get('error'))}／{finish.count('refusal')}／{finish.count('length')} | "
            f"{prompt:,} | {completion:,} | {cost:.4f} |"
        )
    w(f"\n雲端四組合計：{total:.4f} 美元。\n")

    w("## 檢索指標（清楚版，門檻 1.0，有答案的 14 題）\n")
    w(
        "| 代號 | 設定 | 輸出檔 | 設定雜湊 | 預算 512 | 預算 1024 | 預算 2048 | 前 5 名 | 前 10 名 | 預算 1024 找到的必要段落 | 模糊版：預算 1024 |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    n_passages = sum(len(q.evidence) for q in answerable)
    scores = {}
    for code, (label, name) in RETRIEVAL.items():
        path = RUNS / f"{name}.json"
        run = json.loads(path.read_text(encoding="utf-8"))
        scores[code] = run
        assert (
            run["dataset"]["sha256"] == dataset.file_sha256
            and run["dataset"]["split"] == "test"
        ), code
        metrics = run["summary"]["variants"]["clear"]["metrics"]
        vague = run["summary"]["variants"]["vague"]["metrics"]
        found = 0
        for q in run["questions"]:
            if not q["scored"]:
                continue
            score = q["variants"]["clear"]["scores"]["tokens=1024"]
            found += sum(1 for p in score["passages"] if p["found"]["1.0"])
        cells = [
            str(metrics[k]["1.0"]["hits"])
            for k in ("tokens=512", "tokens=1024", "tokens=2048", "k=5", "k=10")
        ]
        w(
            f"| {code} | {label} | `{path}` | `{run['config_hash'][:12]}` | "
            + " | ".join(cells)
            + f" | {found}／{n_passages} | {vague['tokens=1024']['1.0']['hits']} |"
        )

    compare = json.loads((RUNS / "c7_vs_c8.json").read_text(encoding="utf-8"))
    w("\n## C7 對 C8（預算 1024、門檻 1.0、清楚版）\n")
    w(
        f"C7 勝 {compare['wins']}（{ids(compare['ids']['wins'])}）、負 {compare['losses']}（{ids(compare['ids']['losses'])}）、都命中 {len(compare['ids']['ties_both_hit'])}、都未命中 {len(compare['ids']['ties_both_miss'])}（{ids(compare['ids']['ties_both_miss'])}）；exact McNemar p = {compare['mcnemar_exact_p']:.4g}。"
    )

    w("\n## 引用正確率（有答案的 14 題，門檻 1.0）\n")
    w(
        "| 代號 | 引用正確／錯的段落／沒有引用 | 引用正確率 | 引用精確度（平均） | 引用了舊版段落的題數 | 引用錯的題目 |"
    )
    w("|---|---|---|---|---|---|")
    for g in spec["groups"]:
        report = json.loads(
            (RUNS / f"{g['code'].lower()}-e2e.json").read_text(encoding="utf-8")
        )
        c = report["summary"]["citations"]["clear"]
        o = c["outcomes"]
        precision = c.get("mean_precision")
        w(
            f"| {g['code']} | {o['correct']}／{o['wrong']}／{o['none']} | {c['accuracy']['1.0']:.2f} | "
            f"{'—' if precision is None else f'{precision:.2f}'} | {c.get('cited_old', 0)} | {ids(c['ids']['wrong'])} |"
        )

    w("\n## 放進 prompt 的段落有沒有湊齊必要段落（有答案的 14 題）\n")
    w("G4、G5 是固定一次檢索的前 5 筆；G6 是各次檢索回傳段落的聯集（算法同 T40a）。\n")
    w(
        "| 代號 | 湊齊的題數 | 找到的必要段落 | 沒有湊齊的題目 | 檢索次數：平均／最多 | 達到工具呼叫上限的題數 |"
    )
    w("|---|---|---|---|---|---|")
    for code in ("G4", "G5", "G6"):
        by_id = {r["id"]: r for r in runs[code]["results"]}
        hit, found, missed, calls = 0, 0, [], []
        for q in answerable:
            result = by_id[q.id]
            if code == "G6":
                seen, items = set(), []
                for trace in result["retrieval_trace"]:
                    if not trace["executed"]:
                        continue
                    for x in trace["results"]:
                        key = (x["doc"], tuple(map(tuple, x["spans"])))
                        if key not in seen:
                            seen.add(key)
                            items.append(x)
                calls.append(result["retrieval_calls"])
            else:
                items = result["contexts"]
            included = retrieved(items)
            flags = [
                score_passage(to_required(p), included, (THRESHOLD,)).found[THRESHOLD]
                for p in q.evidence
            ]
            found += sum(flags)
            if all(flags):
                hit += 1
            else:
                missed.append(q.id)
        call_cell = f"{statistics.mean(calls):.2f}／{max(calls)}" if calls else "1／1"
        limit = (
            sum(1 for r in runs[code]["results"] if r.get("tool_limit_reached"))
            if code == "G6"
            else "—"
        )
        w(
            f"| {code} | {hit}／{len(answerable)} | {found}／{n_passages} | {ids(missed)} | {call_cell} | {limit} |"
        )


if __name__ == "__main__":
    main()
