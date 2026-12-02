"""T43：把 agent 的評分整理成實驗紀錄用的表，並產生人要抽查的清單。

在 repo 根目錄執行：

    PYTHONPATH=. uv run python experiments/2026-12-01-test-eval-rehearsal/tabulate.py \\
        --groups experiments/2026-12-01-test-eval-rehearsal/groups.dev.json \\
        --key temp/t43/rehearsal/key/key.json \\
        --judgments temp/t43/rehearsal/judgments-*.json \\
        --packets temp/t43/rehearsal/packet-*.json \\
        --review-dir temp/t43/rehearsal/review

- 表格印到 stdout，只有組別、題號與數字，不含題目與回答。
- --review-dir 會寫兩個檔案（含題目與回答，放 temp/，不進版控）：
    review-sheet.md      人要看的回答，不寫組別，也不寫 agent 的判斷
    review-judgments.md  同一批回答的 agent 判斷，人評完才對照
- 「答錯」與「虛構規則」合併成一類（校準紀錄第 9、11 節）。
- --overrides 套用人工抽查的標籤（事前定案第 6 節：人和 agent 不同時以人為準）。
  檔案格式是 {"labels": {代號: 標籤}}，由 experiments/2026-12-01-test-eval/compare_review.py 產生。
  有給的時候，各表用人工的標籤，答對題數另外列出 agent 初評的數字；
  「人要看的回答」仍然照 agent 的初評產生，所以清單不會因為改判而變。
  這個參數是 test 執行之後（2026-12-02）才加的，沒有給的時候輸出和原本相同。
- 規則都在 experiments/2026-12-01-test-eval-prereg/README.md。
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from eval.harness import Retrieved, load_dataset
from eval.harness.evaluate import to_required
from eval.harness.scoring import score_passage
from eval.harness.stats import paired_compare

DATASET = Path("eval/dataset/w40k.toml")
THRESHOLD = 1.0
CORRECT = "答對"
MERGED = {"答錯": "答錯（含虛構規則）", "虛構規則": "答錯（含虛構規則）"}
FAILED = "作答失敗"
LABEL_ORDER = (CORRECT, "答錯（含虛構規則）", "用錯版本", "拒答", FAILED)


def ids(values: list[str]) -> str:
    return (
        "、".join(v.removeprefix("w40k-") for v in sorted(values)) if values else "無"
    )


def retrieved(items: list[dict[str, Any]]) -> list[Retrieved]:
    return [
        Retrieved(
            rank=i,
            doc=item["doc"],
            spans=tuple((int(s), int(e)) for s, e in item["spans"]),
            tokens=int(item["tokens"]),
        )
        for i, item in enumerate(items, start=1)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--groups", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--judgments", type=Path, nargs="+", required=True)
    parser.add_argument("--packets", type=Path, nargs="*", default=[])
    parser.add_argument("--review-dir", type=Path)
    parser.add_argument("--sample-per-group", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--overrides", type=Path)
    args = parser.parse_args()

    spec = json.loads(args.groups.read_text(encoding="utf-8"))
    key = json.loads(args.key.read_text(encoding="utf-8"))
    groups = {g["code"]: g for g in spec["groups"]}
    judged: dict[str, dict] = {}
    versions = set()
    for path in args.judgments:
        data = json.loads(path.read_text(encoding="utf-8"))
        versions.add(data.get("instructions_version"))
        for item in data["items"]:
            assert item["item_id"] not in judged, f"重複的代號 {item['item_id']}"
            judged[item["item_id"]] = item
    expected = {k["item_id"] for k in key["items"]}
    assert set(judged) == expected, (
        f"評分和材料的代號對不上：缺 {sorted(expected - set(judged))[:5]}，多 {sorted(set(judged) - expected)[:5]}"
    )

    dataset = load_dataset(DATASET)
    assert dataset.file_sha256 == key["dataset_sha256"], (
        "評測集和產生材料時不是同一個版本"
    )
    questions = {q.id: q for q in dataset.select(split=key["split"])}
    qids = key["questions"]
    assert set(qids) <= set(questions), "材料裡有不在這個 split 的題目"
    answerable = [q for q in qids if questions[q].evidence]
    unanswerable = [q for q in qids if not questions[q].evidence]

    overrides: dict[str, str] = {}
    if args.overrides:
        overrides = json.loads(args.overrides.read_text(encoding="utf-8"))["labels"]
        assert set(overrides) <= expected, "改判檔裡有材料沒有的代號"
        bad = sorted(set(overrides.values()) - {CORRECT, "答錯", "用錯版本", "拒答"})
        assert not bad, f"改判檔裡有不認得的標籤：{bad}"

    label_of: dict[tuple[str, str], str] = {}
    agent_label_of: dict[tuple[str, str], str] = {}
    item_of: dict[tuple[str, str], str] = {}
    for k in key["items"]:
        raw = judged[k["item_id"]]["label"]
        final = overrides.get(k["item_id"], raw)
        agent_label_of[(k["group"], k["question_id"])] = MERGED.get(raw, raw)
        label_of[(k["group"], k["question_id"])] = MERGED.get(final, final)
        item_of[(k["group"], k["question_id"])] = k["item_id"]
    for f in key["failed"]:
        label_of[(f["group"], f["question_id"])] = FAILED
        agent_label_of[(f["group"], f["question_id"])] = FAILED
    for code in groups:
        assert all((code, q) in label_of for q in qids), f"{code} 有題目沒有標籤"
    correct = {
        code: {q: label_of[(code, q)] == CORRECT for q in qids} for code in groups
    }
    agent_correct = {
        code: {q: agent_label_of[(code, q)] == CORRECT for q in qids} for code in groups
    }

    runs = {
        code: json.loads(Path(g["answers"]).read_text(encoding="utf-8"))
        for code, g in groups.items()
    }
    results = {
        code: {r["id"]: r for r in run["results"] if r["id"] in qids}
        for code, run in runs.items()
    }

    w = print
    w(
        f"split：{key['split']}；評測集 {key['dataset_version']}（sha256 `{key['dataset_sha256'][:12]}…`）；題目 {len(qids)} 題（有答案 {len(answerable)}、無答案 {len(unanswerable)}）"
    )
    w(
        f"評分指示版本：{'、'.join(sorted(v or '未註明' for v in versions))}；agent 評了 {len(judged)} 筆，作答失敗 {len(key['failed'])} 筆\n"
    )
    if overrides:
        changed = [k for k in label_of if label_of[k] != agent_label_of[k]]
        flipped = [
            k
            for k in changed
            if (label_of[k] == CORRECT) != (agent_label_of[k] == CORRECT)
        ]
        w(
            f"已套用人工抽查的標籤（`{args.overrides}`）：{len(overrides)} 筆有人工標籤，其中 {len(changed)} 筆和 agent 的標籤不同，"
            f"「答對／不是答對」不同的 {len(flipped)} 筆。以下各表用人工的標籤。\n"
        )

    w("## 各組的回答檔\n")
    w("| 代號 | 組別 | 回答檔 | 設定雜湊 | 回答檔的評測集版本 |")
    w("|---|---|---|---|---|")
    for code, g in groups.items():
        info = key["groups"][code]
        w(
            f"| {code} | {g['label']} | `{Path(g['answers']).name}` | `{info['config_hash'][:12]}` | {info['answers_dataset_version']} |"
        )

    w("\n## 答對題數\n")
    w(
        "| 代號 | 組別 | 答對／全部 | 有答案的題目 | 無答案題 | "
        + " | ".join(LABEL_ORDER[1:])
        + " | agent 標「不確定」 |"
        + (" agent 初評的答對題數 |" if overrides else "")
    )
    w(
        "|---|---|---|---|---|"
        + "---|" * len(LABEL_ORDER[1:])
        + "---|"
        + ("---|" if overrides else "")
    )
    for code, g in groups.items():
        counts = Counter(label_of[(code, q)] for q in qids)
        unsure = sum(
            judged[item_of[(code, q)]]["confidence"] != "確定"
            for q in qids
            if (code, q) in item_of
        )
        w(
            f"| {code} | {g['label']} | {sum(correct[code].values())}／{len(qids)} | "
            f"{sum(correct[code][q] for q in answerable)}／{len(answerable)} | {sum(correct[code][q] for q in unanswerable)}／{len(unanswerable)} | "
            + " | ".join(str(counts[label]) for label in LABEL_ORDER[1:])
            + f" | {unsure} |"
            + (
                f" {sum(agent_correct[code].values())}／{len(qids)} |"
                if overrides
                else ""
            )
        )

    types = sorted({questions[q].type for q in qids})
    w("\n## 依題目類型的答對題數\n")
    w(
        "| 代號 | "
        + " | ".join(
            f"{t}（{sum(questions[q].type == t for q in qids)}）" for t in types
        )
        + " |"
    )
    w("|---|" + "---|" * len(types))
    for code in groups:
        w(
            f"| {code} | "
            + " | ".join(
                str(sum(correct[code][q] for q in qids if questions[q].type == t))
                for t in types
            )
            + " |"
        )

    w("\n## 逐題配對比較\n")
    w("「A 對 B」的勝是 A 答對而 B 沒有答對。p 值是 exact McNemar（雙尾）。\n")
    w("| 比較 | 勝 | 負 | 平（都答對） | 平（都沒答對） | p | 勝的題目 | 負的題目 |")
    w("|---|---|---|---|---|---|---|---|")
    discordant: set[tuple[str, str]] = set()
    for comp in spec["comparisons"]:
        pair = paired_compare(correct[comp["a"]], correct[comp["b"]])
        w(
            f"| {comp['label']} | {len(pair.wins)} | {len(pair.losses)} | {len(pair.ties_both_hit)} | {len(pair.ties_both_miss)} | "
            f"{pair.p_value:.4g} | {ids(list(pair.wins))} | {ids(list(pair.losses))} |"
        )
        if comp.get("main"):
            # 抽查清單照 agent 的初評產生，套用人工標籤之後清單也不變
            first = paired_compare(agent_correct[comp["a"]], agent_correct[comp["b"]])
            for q in (*first.wins, *first.losses):
                discordant.update({(comp["a"], q), (comp["b"], q)})

    w("\n## 延遲與成本（每題）\n")
    w(
        "延遲是模型的延遲加檢索耗時；本機與雲端的條件不同，不能直接比。成本是 token 數乘單價（美元／百萬 token）。\n"
    )
    w(
        "| 代號 | 端到端延遲：平均（秒） | 中位數 | prompt token：平均 | completion token：平均 | 每題成本（美元） | 單價（input／output） |"
    )
    w("|---|---|---|---|---|---|---|")
    for code, g in groups.items():
        rows = [results[code][q] for q in qids if not results[code][q].get("error")]
        latency = [r["latency_s"] + (r.get("retrieval_latency_s") or 0.0) for r in rows]
        prompt = statistics.mean(r["prompt_tokens"] for r in rows)
        completion = statistics.mean(r["completion_tokens"] for r in rows)
        cost = (prompt * g["input_price"] + completion * g["output_price"]) / 1e6
        w(
            f"| {code} | {statistics.mean(latency):.2f} | {statistics.median(latency):.2f} | {prompt:.0f} | {completion:.0f} | {cost:.4f} | {g['input_price']}／{g['output_price']} |"
        )

    fixed = [code for code, g in groups.items() if g["retrieval"] == "fixed"]
    for code in fixed:
        hit = {}
        for q in answerable:
            required = [to_required(p) for p in questions[q].evidence]
            included = retrieved(results[code][q].get("contexts") or [])
            hit[q] = all(
                score_passage(p, included, (THRESHOLD,)).found[THRESHOLD]
                for p in required
            )
        cells = {
            (h, c): [q for q in answerable if hit[q] == h and correct[code][q] == c]
            for h in (True, False)
            for c in (True, False)
        }
        w(f"\n## 「檢索命中 × 答對」2×2 表：{code} {groups[code]['label']}\n")
        w(
            f"只算有答案的 {len(answerable)} 題。檢索命中是放進 prompt 的段落完整蓋住全部必要段落（門檻 1.0）。\n"
        )
        w("| | 答對 | 沒答對 |")
        w("|---|---|---|")
        w(
            f"| 檢索命中 | {len(cells[(True, True)])}（{ids(cells[(True, True)])}） | {len(cells[(True, False)])}（{ids(cells[(True, False)])}） |"
        )
        w(
            f"| 檢索未命中 | {len(cells[(False, True)])}（{ids(cells[(False, True)])}） | {len(cells[(False, False)])}（{ids(cells[(False, False)])}） |"
        )
        w(f"\n失敗分類（{code}，全部 {len(qids)} 題裡沒答對的）：\n")
        w("| 類別 | 題數 | 題號 |")
        w("|---|---|---|")
        wrong = [q for q in qids if not correct[code][q]]
        buckets: dict[str, list[str]] = {}
        for q in wrong:
            label = label_of[(code, q)]
            if q in unanswerable:
                name = f"無答案題：{label}"
            elif not hit[q]:
                name = f"檢索沒有湊齊必要段落：{label}"
            else:
                name = f"檢索湊齊但沒答對：{label}"
            buckets.setdefault(name, []).append(q)
        for name in sorted(buckets):
            w(f"| {name} | {len(buckets[name])} | {ids(buckets[name])} |")

    # 人要看的清單
    reasons: dict[str, list[str]] = {}
    for (code, q), item_id in item_of.items():
        if judged[item_id]["confidence"] != "確定":
            reasons.setdefault(item_id, []).append("agent 標不確定")
        if (code, q) in discordant:
            reasons.setdefault(item_id, []).append("主要比較裡勝負不同")
    rng = random.Random(args.seed)
    for code in groups:
        pool = sorted(item_of[(code, q)] for q in qids if (code, q) in item_of)
        for item_id in rng.sample(pool, min(args.sample_per_group, len(pool))):
            reasons.setdefault(item_id, []).append("每組隨機抽樣")
    counts = Counter(r for rs in reasons.values() for r in rs)
    w("\n## 人要看的回答\n")
    w(
        f"共 {len(reasons)} 筆（同一筆可能有多個原因）：agent 標不確定 {counts['agent 標不確定']}、主要比較裡勝負不同 {counts['主要比較裡勝負不同']}、每組隨機抽樣 {counts['每組隨機抽樣']}（每組 {args.sample_per_group} 筆，亂數種子 {args.seed}）。"
    )

    if args.review_dir:
        content = {}
        for path in args.packets:
            for item in json.loads(path.read_text(encoding="utf-8"))["items"]:
                content[item["item_id"]] = item
        missing = [i for i in reasons if i not in content]
        assert not missing, f"--packets 裡找不到這些代號：{missing[:5]}"
        args.review_dir.mkdir(parents=True, exist_ok=True)
        sheet, verdicts = (
            ["# 人工抽查表（不含組別與 agent 的判斷）\n"],
            ["# agent 的判斷（評完才對照）\n"],
        )
        question_of = {k["item_id"]: k["question_id"] for k in key["items"]}
        previous = None
        # 同一題的回答排在一起，人看的時候參考答案只要讀一次；仍然不寫組別
        for item_id in sorted(reasons, key=lambda i: (question_of[i], i)):
            if question_of[item_id] != previous:
                previous = question_of[item_id]
                sheet.append(f"---\n\n# 題目 {previous}\n")
            item = content[item_id]
            sheet.append(
                f"## {item_id}（{item['type']}）\n\n**題目**：{item['question']}\n\n**回答**：\n\n{item['answer']}\n\n**參考答案**：{item['reference_answer']}\n"
            )
            if "old_answer" in item:
                sheet.append(f"**舊版答案**：{item['old_answer']}\n")
            sheet.append(
                "判定要點：\n\n"
                + "\n".join(f"- [ ] {p}" for p in item["key_points"])
                + "\n"
            )
            sheet.append(
                "不能出現的說法：\n\n"
                + ("\n".join(f"- [ ] {p}" for p in item["must_not"]) or "（無）")
                + "\n"
            )
            sheet.append("- 標籤（答對／答錯／用錯版本／拒答）：\n- 備註：\n")
            j = judged[item_id]
            verdicts.append(
                f"## {item_id}\n\n- 抽查原因：{'、'.join(reasons[item_id])}\n- 標籤：{j['label']}（{j['confidence']}）\n"
                f"- 判定要點：{['成立' if x else '不成立' for x in j['key_points']]}\n- 不能出現的說法：{['出現' if x else '沒出現' for x in j['must_not']]}\n"
                f"- 拿不定的地方：{j.get('unsure') or '無'}\n- 理由：{j['reason']}\n"
            )
        (args.review_dir / "review-sheet.md").write_text(
            "\n".join(sheet), encoding="utf-8"
        )
        (args.review_dir / "review-judgments.md").write_text(
            "\n".join(verdicts), encoding="utf-8"
        )
        w(
            f"\n抽查表已寫入 `{args.review_dir}/review-sheet.md`，agent 的判斷在 `{args.review_dir}/review-judgments.md`。"
        )


if __name__ == "__main__":
    main()
