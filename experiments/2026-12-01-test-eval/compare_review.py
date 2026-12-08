"""T43：比對人工抽查表與 agent 的判斷，並產生給 tabulate.py 用的改判檔。

在 repo 根目錄執行：

    uv run python experiments/2026-12-01-test-eval/compare_review.py \\
        --sheet temp/t43/test/review/review-sheet.md \\
        --verdicts temp/t43/test/review/review-judgments.md \\
        --key temp/t43/test/key/key.json \\
        --judgments temp/t43/test/judgments-*.json \\
        --first-pass temp/t43/test/review/first-pass-labels.json \\
        --write-overrides temp/t43/test/review/overrides.json

- 印到 stdout 的只有代號、題號、組別與標籤，不含題目與回答。
- 人工標籤有四種（答對／答錯／用錯版本／拒答）；agent 的「虛構規則」併入「答錯」再比。
- --first-pass 是人第一次填完、還沒看 agent 判斷時的標籤（{"labels": {代號: 標籤}}）。
  有給的時候，另外列出第一次的一致筆數，以及對照之後才改的筆數。
- --write-overrides 寫出 {"labels": {代號: 人工標籤}}，涵蓋抽查表的每一筆。
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

CORRECT = "答對"
LABELS = (CORRECT, "答錯", "用錯版本", "拒答")
MERGED = {"虛構規則": "答錯"}


def read_sheet(path: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^## (r\d+)（", line):
            current = rows.setdefault(m.group(1), {"label": "", "note": ""})
        elif current is not None and (
            m := re.match(r"^- 標籤（[^）]*）[：:]\s*(.*)$", line)
        ):
            current["label"] = m.group(1).strip()
        elif current is not None and (m := re.match(r"^- 備註[：:]\s*(.*)$", line)):
            current["note"] = m.group(1).strip()
    return rows


def read_reasons(path: Path) -> dict[str, list[str]]:
    text = path.read_text(encoding="utf-8")
    return {
        m.group(1): m.group(2).split("、")
        for m in re.finditer(r"^## (r\d+)\n\n- 抽查原因：(.*)$", text, re.M)
    }


def short(qid: str) -> str:
    return qid.removeprefix("w40k-")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sheet", type=Path, required=True)
    parser.add_argument("--verdicts", type=Path)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--judgments", type=Path, nargs="+", required=True)
    parser.add_argument("--first-pass", type=Path)
    parser.add_argument("--write-overrides", type=Path)
    args = parser.parse_args()

    key = json.loads(args.key.read_text(encoding="utf-8"))
    info = {k["item_id"]: k for k in key["items"]}
    judged: dict[str, dict] = {}
    for path in args.judgments:
        for item in json.loads(path.read_text(encoding="utf-8"))["items"]:
            judged[item["item_id"]] = item

    sheet = read_sheet(args.sheet)
    bad = sorted(c for c, r in sheet.items() if r["label"] not in LABELS)
    assert not bad, f"這些代號的標籤沒填或不是四個標籤之一：{bad}"
    assert set(sheet) <= set(judged), "抽查表裡有 agent 沒評過的代號"
    human = {c: r["label"] for c, r in sheet.items()}
    agent = {c: MERGED.get(judged[c]["label"], judged[c]["label"]) for c in human}
    order = sorted(human, key=lambda c: (info[c]["question_id"], c))

    def row(c: str, labels: dict[str, str]) -> str:
        return f"| {c} | {short(info[c]['question_id'])} | {info[c]['group']} | {labels[c]} | {agent[c]}（{judged[c]['confidence']}） |"

    def summarize(labels: dict[str, str], title: str) -> list[str]:
        flips = [c for c in order if (labels[c] == CORRECT) != (agent[c] == CORRECT)]
        fine = [c for c in order if c not in flips and labels[c] != agent[c]]
        print(f"## {title}\n")
        print(
            f"抽查 {len(labels)} 筆，涵蓋 {len({info[c]['question_id'] for c in labels})} 個題目。"
            f"「答對／不是答對」和 agent 一致 {len(labels) - len(flips)}／{len(labels)}，不同 {len(flips)} 筆；"
            f"四個標籤完全相同 {len(labels) - len(flips) - len(fine)}／{len(labels)}。\n"
        )
        print("人工的標籤（列）對 agent 的標籤（欄）：\n")
        print("| 人工＼agent | " + " | ".join(LABELS) + " |")
        print("|---|" + "---|" * len(LABELS))
        table = Counter((labels[c], agent[c]) for c in labels)
        for h in LABELS:
            print(f"| {h} | " + " | ".join(str(table[(h, a)]) for a in LABELS) + " |")
        print()
        if flips:
            print("「答對／不是答對」不同的：\n")
            print("| 代號 | 題號 | 組別 | 人工 | agent（把握） |")
            print("|---|---|---|---|---|")
            for c in flips:
                print(row(c, labels))
            print()
        if fine:
            print("都不是答對、但細分的標籤不同（不影響答對題數）：\n")
            print("| 代號 | 題號 | 組別 | 人工 | agent（把握） |")
            print("|---|---|---|---|---|")
            for c in fine:
                print(row(c, labels))
            print()
        return flips

    first: dict[str, str] = {}
    if args.first_pass:
        first = json.loads(args.first_pass.read_text(encoding="utf-8"))["labels"]
        assert set(first) == set(human), "第一次的標籤和抽查表的代號對不上"
        first_flips = summarize(first, "第一次填表（還沒看 agent 的判斷）")
        if args.verdicts:
            reasons = read_reasons(args.verdicts)
            print(
                "第一次填表時，依抽查原因看「答對／不是答對」的一致情況（同一筆可能有多個原因）：\n"
            )
            print("| 抽查原因 | 筆數 | 一致 | 不同 |")
            print("|---|---|---|---|")
            names = sorted({r for rs in reasons.values() for r in rs})
            for name in names:
                codes = [c for c in order if name in reasons.get(c, [])]
                diff = sum(c in first_flips for c in codes)
                print(f"| {name} | {len(codes)} | {len(codes) - diff} | {diff} |")
            print()

    summarize(human, "定稿的標籤")

    if first:
        revised = [c for c in order if first[c] != human[c]]
        print("## 對照 agent 的判斷之後才改的\n")
        print(f"共 {len(revised)} 筆。這些不是盲測下的判斷。\n")
        if revised:
            print(
                "| 代號 | 題號 | 組別 | 第一次 | 定稿 | agent（把握） | 定稿和 agent |"
            )
            print("|---|---|---|---|---|---|---|")
            for c in revised:
                same = "相同" if human[c] == agent[c] else "不同"
                print(
                    f"| {c} | {short(info[c]['question_id'])} | {info[c]['group']} | {first[c]} | {human[c]} | {agent[c]}（{judged[c]['confidence']}） | {same} |"
                )
            print()

    if args.write_overrides:
        args.write_overrides.write_text(
            json.dumps(
                {"labels": {c: human[c] for c in order}}, ensure_ascii=False, indent=1
            ),
            encoding="utf-8",
        )
        print(f"改判檔已寫入 `{args.write_overrides}`（{len(human)} 筆）。")


if __name__ == "__main__":
    main()
