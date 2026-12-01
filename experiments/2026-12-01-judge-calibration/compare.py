"""T43 評分者校準：把 agent 的評分和 Taylor 的人工標籤（T20）比對，印出 README 用的表。

在 repo 根目錄執行：

    uv run python experiments/2026-12-01-judge-calibration/compare.py --judgments temp/t43/calibration/judgments-v2.json

- 讀 --judgments 指定的檔案（agent 的評分；v1 那一次是 judgments-v1.json）、temp/t43/calibration-key/key.json（代號對回題號）
  與 experiments/2026-11-23-v0-closed-book/scores.md（人工標籤與逐項勾選）。
- 輸出只有題號、標籤與數字，不含題目與回答。
"""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from collections import Counter
from pathlib import Path

KEY = Path("temp/t43/calibration-key/key.json")
SCORES = Path("experiments/2026-11-23-v0-closed-book/scores.md")
DATASET = Path("eval/dataset/w40k.toml")
LABELS = ("答對", "答錯", "虛構規則", "用錯版本", "拒答")
# Taylor 於 2026-12-01 的裁決（README 第 8 節）：從嚴的標準下，這一題的回答沒有講出依據的實質內容。
# 原始的人工標籤（scores.md）不改，比對時兩種都報。
ADJUDICATED = {"w40k-017": "答錯"}


def parse_scores(text: str) -> dict[str, dict]:
    """scores.md → {題號: {label, key_points: [bool], must_not: [bool]}}。"""
    out: dict[str, dict] = {}
    current = None
    bucket = None
    for line in text.splitlines():
        heading = re.match(r"^## \d+\. (w40k-\d+)", line)
        if heading:
            current = {"label": None, "key_points": [], "must_not": []}
            out[heading.group(1)] = current
            bucket = None
            continue
        if current is None:
            continue
        label = re.match(r"^- 標籤：\*\*(.+?)\*\*", line)
        if label:
            current["label"] = label.group(1)
        elif line.startswith("判定要點"):
            bucket = "key_points"
        elif line.startswith("不能出現的說法"):
            bucket = "must_not"
        else:
            check = re.match(r"^- \[( |x)\] ", line)
            if check and bucket:
                current[bucket].append(check.group(1) == "x")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--judgments", type=Path, required=True, help="agent 的評分檔")
    args = parser.parse_args()
    human = parse_scores(SCORES.read_text(encoding="utf-8"))
    key = json.loads(KEY.read_text(encoding="utf-8"))
    judged = json.loads(args.judgments.read_text(encoding="utf-8"))
    dataset = tomllib.loads(DATASET.read_text(encoding="utf-8"))
    types = {q["id"]: q["type"] for q in dataset["questions"]}
    by_item = {j["item_id"]: j for j in judged["items"]}
    assert len(by_item) == len(key["items"]), "筆數和材料不同"
    assert all(j["label"] in LABELS for j in by_item.values()), "有不在清單裡的標籤"

    t20 = [k for k in key["items"] if k["source"] == "t20"]
    controls = [k for k in key["items"] if k["source"] == "control"]
    assert {k["question_id"] for k in t20} == set(human), "T20 的題號和人工標籤對不上"

    print(
        f"評分指示版本：{judged.get('instructions_version')}；材料 {len(key['items'])} 筆（T20 {len(t20)}、對照組 {len(controls)}）\n"
    )

    # 逐題
    print("## 逐題（T20 的 19 題）\n")
    print(
        "| 題號 | 類型 | 人工標籤 | agent 標籤 | 標籤一致 | 答對與否一致 | agent 的把握 | 判定要點：一致／總數 | 不能出現的說法：一致／總數 |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    same_label = same_binary = 0
    kp_same = kp_total = mn_same = mn_total = 0
    confusion: Counter = Counter()
    disagreements = []
    for k in sorted(t20, key=lambda x: x["question_id"]):
        qid = k["question_id"]
        h, a = human[qid], by_item[k["item_id"]]
        assert len(h["key_points"]) == len(a["key_points"]), (qid, "判定要點數量不同")
        assert len(h["must_not"]) == len(a["must_not"]), (qid, "不能出現的說法數量不同")
        label_ok = h["label"] == a["label"]
        binary_ok = (h["label"] == "答對") == (a["label"] == "答對")
        same_label += label_ok
        same_binary += binary_ok
        confusion[(h["label"], a["label"])] += 1
        kp = sum(x == y for x, y in zip(h["key_points"], a["key_points"], strict=True))
        mn = sum(x == y for x, y in zip(h["must_not"], a["must_not"], strict=True))
        kp_same += kp
        kp_total += len(h["key_points"])
        mn_same += mn
        mn_total += len(h["must_not"])
        if not label_ok:
            disagreements.append((qid, h["label"], a["label"]))
        print(
            f"| {qid} | {types[qid]} | {h['label']} | {a['label']} | {'是' if label_ok else '否'} | "
            f"{'是' if binary_ok else '否'} | {a['confidence']} | {kp}／{len(h['key_points'])} | {mn}／{len(h['must_not'])} |"
        )

    n = len(t20)
    print("\n## 彙總（T20 的 19 題）\n")
    print("| 項目 | 一致／總數 |")
    print("|---|---|")
    print(f"| 五個標籤完全相同 | {same_label}／{n} |")
    print(f"| 「答對／不是答對」二分 | {same_binary}／{n} |")
    print(f"| 判定要點逐項勾選 | {kp_same}／{kp_total} |")
    print(f"| 不能出現的說法逐項勾選 | {mn_same}／{mn_total} |")
    adj_label = adj_binary = 0
    for k in t20:
        qid = k["question_id"]
        target = ADJUDICATED.get(qid, human[qid]["label"])
        got = by_item[k["item_id"]]["label"]
        adj_label += target == got
        adj_binary += (target == "答對") == (got == "答對")
    changed = "、".join(f"{q} 改為{v}" for q, v in ADJUDICATED.items())
    print(f"| 裁決後（{changed}）：五個標籤完全相同 | {adj_label}／{n} |")
    print(f"| 裁決後：「答對／不是答對」二分 | {adj_binary}／{n} |")

    print("\n## 標籤對照（列是人工，欄是 agent）\n")
    print("| 人工＼agent | " + " | ".join(LABELS) + " |")
    print("|---|" + "---|" * len(LABELS))
    for h_label in LABELS:
        if not any(confusion[(h_label, a_label)] for a_label in LABELS):
            continue
        print(
            f"| {h_label} | "
            + " | ".join(str(confusion[(h_label, a_label)]) for a_label in LABELS)
            + " |"
        )

    print("\n## 標籤不一致的題目\n")
    if disagreements:
        print("| 題號 | 人工 | agent |")
        print("|---|---|---|")
        for qid, h_label, a_label in disagreements:
            print(f"| {qid} | {h_label} | {a_label} |")
    else:
        print("無。")

    print("\n## 正向對照組（參考答案當回答，預期全部答對）\n")
    print(
        "| 題號 | 類型 | agent 標籤 | agent 的把握 | 判定要點：成立／總數 | 不能出現的說法：出現的條數 |"
    )
    print("|---|---|---|---|---|---|")
    passed = 0
    for k in sorted(controls, key=lambda x: x["question_id"]):
        a = by_item[k["item_id"]]
        passed += a["label"] == "答對"
        print(
            f"| {k['question_id']} | {types[k['question_id']]} | {a['label']} | {a['confidence']} | "
            f"{sum(a['key_points'])}／{len(a['key_points'])} | {sum(a['must_not'])} |"
        )
    print(f"\n判答對：{passed}／{len(controls)}")

    unsure = sorted(
        k["question_id"] + ("（對照組）" if k["source"] == "control" else "")
        for k in key["items"]
        if by_item[k["item_id"]]["confidence"] != "確定"
    )
    print(f"\nagent 標「不確定」的：{'、'.join(unsure) if unsure else '無'}")
    noted = sorted(
        k["question_id"] + ("（對照組）" if k["source"] == "control" else "")
        for k in key["items"]
        if by_item[k["item_id"]].get("unsure")
    )
    print(f"agent 在 unsure 欄位寫了內容的：{'、'.join(noted) if noted else '無'}")


if __name__ == "__main__":
    main()
