"""T43 評分者校準：把要評的回答整理成一份不含標籤、不含系統名稱的材料。

在 repo 根目錄執行：

    uv run python experiments/2026-12-01-judge-calibration/make_packet.py

- 輸入：評測集、T20 的回答檔（本機 qwen3:8b 閉卷，清楚版 19 題）。
- 另外加入正向對照組：把幾題的參考答案原文當成「回答」，預期全部判答對。
- 輸出（都在 temp/，不進版控，因為含題目與模型的回答）：
    temp/t43/calibration/packet.json      給評分者的材料，順序已打亂
    temp/t43/calibration-key/key.json     代號對回題號與來源，評分者不讀這一份
- 打亂用固定的亂數種子，重跑的輸出相同。
"""

from __future__ import annotations

import json
import random
import tomllib
from pathlib import Path

DATASET = Path("eval/dataset/w40k.toml")
ANSWERS = Path("data/answers/v0-closed-book_w40k-0.2.0_dev_6f4abfe28362.json")
PACKET = Path("temp/t43/calibration/packet.json")
KEY = Path("temp/t43/calibration-key/key.json")
SEED = 20261201
# 正向對照組：各類型一題，都是 dev 題
CONTROLS = ["w40k-026", "w40k-040", "w40k-033", "w40k-012", "w40k-043", "w40k-034"]


def item_for(question: dict, answer: str) -> dict:
    item = {
        "type": question["type"],
        "question": question["question_clear"],
        "answer": answer,
        "reference_answer": question["answer"],
        "key_points": question["key_points"],
        "must_not": question.get("must_not", []),
    }
    if "old" in question:
        item["old_answer"] = question["old"]["answer"]
    return item


def main() -> None:
    dataset = tomllib.loads(DATASET.read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in dataset["questions"]}
    answers = json.loads(ANSWERS.read_text(encoding="utf-8"))

    rows = []
    for result in answers["results"]:
        question = by_id[result["id"]]
        assert question["split"] == "dev", result["id"]
        assert result["question"] == question["question_clear"], result["id"]
        rows.append(("t20", result["id"], item_for(question, result["answer"])))
    for qid in CONTROLS:
        question = by_id[qid]
        assert question["split"] == "dev", qid
        rows.append(("control", qid, item_for(question, question["answer"])))

    random.Random(SEED).shuffle(rows)
    items, key = [], []
    for index, (source, qid, item) in enumerate(rows, start=1):
        item_id = f"c{index:02d}"
        items.append({"item_id": item_id, **item})
        key.append({"item_id": item_id, "source": source, "question_id": qid})

    PACKET.parent.mkdir(parents=True, exist_ok=True)
    KEY.parent.mkdir(parents=True, exist_ok=True)
    PACKET.write_text(
        json.dumps({"items": items}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    KEY.write_text(
        json.dumps(
            {
                "dataset_version": dataset["dataset"]["version"],
                "answers_file": str(ANSWERS),
                "answers_config_hash": answers["config_hash"],
                "seed": SEED,
                "items": key,
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"已寫入 {PACKET}（{len(items)} 筆：T20 {len(answers['results'])}、對照組 {len(CONTROLS)}）"
    )
    print(f"已寫入 {KEY}")


if __name__ == "__main__":
    main()
