"""T43：把各組的回答整理成盲測的評分材料（不含組別、模型、題號與任何標籤）。

在 repo 根目錄執行：

    uv run python experiments/2026-12-01-test-eval-rehearsal/make_packet.py \\
        --groups experiments/2026-12-01-test-eval-rehearsal/groups.dev.json \\
        --split dev --out-dir temp/t43/rehearsal --parts 3

- 只用每一組都有的題目；題目的文字必須和現在的評測集相同，split 必須和 --split 相同。
- 作答失敗（error 不是空的）或沒有回答的，不放進材料，在對照表記成「作答失敗」。
- 分成 --parts 份，每一份交給一個評分者。預設（--assign question）同一題的所有回答分在同一份，
  由同一個評分者評，份內的順序用固定的亂數種子打亂；--assign item 則是全部回答打亂後平均分。
  dev 預演用的是 item，結果同一題的同一個判定要點被不同的評分者判得不一樣，所以改成預設 question。
- 輸出（在 temp/，不進版控，因為含題目與模型的回答）：
    <out-dir>/packet-<n>.json   給評分者的材料
    <out-dir>/key/key.json      代號對回組別與題號，評分者不讀這一份
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import tomllib
from pathlib import Path

DATASET = Path("eval/dataset/w40k.toml")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--groups", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "test"), required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--parts", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--assign", choices=("question", "item"), default="question")
    args = parser.parse_args()

    spec = json.loads(args.groups.read_text(encoding="utf-8"))
    dataset_bytes = DATASET.read_bytes()
    dataset = tomllib.loads(dataset_bytes.decode("utf-8"))
    by_id = {q["id"]: q for q in dataset["questions"]}

    runs = {}
    for group in spec["groups"]:
        path = Path(group["answers"])
        runs[group["code"]] = (path, json.loads(path.read_text(encoding="utf-8")))
    common = set.intersection(
        *({r["id"] for r in run["results"]} for _, run in runs.values())
    )
    assert common, "各組沒有共同的題目"

    rows, failed = [], []
    for code, (_path, run) in runs.items():
        for result in run["results"]:
            qid = result["id"]
            if qid not in common:
                continue
            question = by_id[qid]
            assert question["split"] == args.split, (code, qid, "split 不符")
            assert result["variant"] == "clear", (code, qid)
            assert result["question"] == question["question_clear"], (
                code,
                qid,
                "題目和現在的評測集不同",
            )
            if result.get("error") or not (result.get("answer") or "").strip():
                failed.append({"group": code, "question_id": qid})
                continue
            item = {
                "type": question["type"],
                "question": question["question_clear"],
                "answer": result["answer"],
                "reference_answer": question["answer"],
                "key_points": question["key_points"],
                "must_not": question.get("must_not", []),
            }
            if "old" in question:
                item["old_answer"] = question["old"]["answer"]
            rows.append((code, qid, item))

    rows.sort(key=lambda r: (r[0], r[1]))
    rng = random.Random(args.seed)
    rng.shuffle(rows)
    if args.assign == "question":
        order = sorted(common)
        rng.shuffle(order)
        part_of_question = {qid: index % args.parts for index, qid in enumerate(order)}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "key").mkdir(exist_ok=True)
    key_items = []
    parts: list[list[dict]] = [[] for _ in range(args.parts)]
    for index, (code, qid, item) in enumerate(rows, start=1):
        item_id = f"r{index:03d}"
        part = (
            part_of_question[qid]
            if args.assign == "question"
            else (index - 1) % args.parts
        )
        parts[part].append({"item_id": item_id, **item})
        key_items.append(
            {"item_id": item_id, "part": part + 1, "group": code, "question_id": qid}
        )
    for number, items in enumerate(parts, start=1):
        (args.out_dir / f"packet-{number}.json").write_text(
            json.dumps({"items": items}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
    key = {
        "split": args.split,
        "dataset_version": dataset["dataset"]["version"],
        "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "seed": args.seed,
        "assign": args.assign,
        "questions": sorted(common),
        "groups": {
            code: {
                "answers": str(path),
                "answers_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "config_hash": run["config_hash"],
                "answers_dataset_version": run["dataset"]["version"],
            }
            for code, (path, run) in runs.items()
        },
        "failed": failed,
        "items": key_items,
    }
    (args.out_dir / "key" / "key.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    sizes = "、".join(str(len(p)) for p in parts)
    print(
        f"共同題目 {len(common)} 題 × {len(runs)} 組；要評 {len(rows)} 筆（各份 {sizes}），作答失敗 {len(failed)} 筆"
    )
    print(
        f"已寫入 {args.out_dir}/packet-1..{args.parts}.json 與 {args.out_dir}/key/key.json"
    )


if __name__ == "__main__":
    main()
