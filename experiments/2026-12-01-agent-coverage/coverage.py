"""T40a：agent 組多次檢索合起來，有沒有湊齊多段落題目的必要段落。

只讀 T40 留下的兩個作答輸出檔（`data/answers/`）與評測集的位置，不重跑檢索、不呼叫 API、
不讀 test（評測集只用 `Dataset.select()` 的預設：dev、`ready`）。在 repo 根目錄執行：

    git show 592c5c5:eval/dataset/w40k.toml > temp/t40a/w40k-0.3.0.toml
    uv run python experiments/2026-12-01-agent-coverage/coverage.py \\
        --dataset temp/t40a/w40k-0.3.0.toml

- 評測集要是兩個輸出檔記錄的那一版（0.3.0，sha256 `8401f42f0292…`），sha256 對不上就停。
  develop 上的 `eval/dataset/w40k.toml` 已經是 1.0.0，所以要先從 git 歷史取出 0.3.0。
- 覆蓋的判定沿用 harness（`eval/harness/scoring.py` 的 `score_passage`）：一個必要段落的
  主要位置或任何替代位置，被結果的範圍聯集覆蓋的比例 >= 門檻（主要門檻 1.0）就算找到；
  一題的必要段落全部找到才算湊齊。
- 固定一次檢索：結果是該題 `contexts` 的 5 個段落（top-k 5）。
- agent 組：結果是該題 `retrieval_trace` 裡每一次有執行的檢索回傳的段落的聯集。
- 輸出只有題目 ID、數字與雜湊，不含題目、回答或段落原文。Markdown 印到 stdout；
  `--json PATH` 另外寫一份 JSON。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.harness import Retrieved, load_dataset  # noqa: E402
from eval.harness.evaluate import to_required  # noqa: E402
from eval.harness.scoring import score_passage  # noqa: E402

FIXED = "data/answers/top-k_w40k-0.3.0_dev_62575e9dc467.json"
AGENT = "data/answers/agent_w40k-0.3.0_dev_657ea50a9b45.json"

# 任務卡指定的多段落題目：dev 裡需要 3 個以上必要段落的 9 題
MULTI = (
    "w40k-005",
    "w40k-008",
    "w40k-011",
    "w40k-016",
    "w40k-020",
    "w40k-021",
    "w40k-022",
    "w40k-024",
    "w40k-027",
)
MULTI_MIN = 3
THRESHOLD = 1.0


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _retrieved(items: list[dict[str, Any]]) -> list[Retrieved]:
    """作答輸出的段落轉成計分用的形式。rank 只是序號，覆蓋率不看排名。"""
    return [
        Retrieved(
            rank=i,
            doc=item["doc"],
            spans=tuple((int(s), int(e)) for s, e in item["spans"]),
            tokens=int(item["tokens"]),
        )
        for i, item in enumerate(items, start=1)
    ]


def _found(required: list[Any], included: list[Retrieved]) -> int:
    return sum(
        score_passage(p, included, (THRESHOLD,)).found[THRESHOLD] for p in required
    )


def _load_run(path: Path, dataset_sha: str) -> dict[str, Any]:
    run = json.loads(path.read_text(encoding="utf-8"))
    ds = run["dataset"]
    if ds["sha256"] != dataset_sha:
        sys.exit(
            f"{path} 的評測集 sha256 是 {ds['sha256']}，和 --dataset 的 {dataset_sha} 不同"
        )
    if ds["split"] != "dev":
        sys.exit(f"{path} 不是 dev 的輸出：{ds['split']}")
    return run


def compute(dataset_path: Path, fixed_path: Path, agent_path: Path) -> dict[str, Any]:
    dataset = load_dataset(dataset_path)
    dataset_sha = _sha256(dataset_path)
    fixed = _load_run(fixed_path, dataset_sha)
    agent = _load_run(agent_path, dataset_sha)
    fixed_by_id = {r["id"]: r for r in fixed["results"]}
    agent_by_id = {r["id"]: r for r in agent["results"]}

    rows = []
    for q in dataset.select():  # 預設只有 dev、ready
        if not q.evidence:
            continue  # 無答案題，不計分（與 harness 相同）
        if any(not p.primary.has_range for p in q.evidence):
            continue  # 沒有範圍，不計分（ready 的題目不會有）
        required = [to_required(p) for p in q.evidence]
        fr, ar = fixed_by_id[q.id], agent_by_id[q.id]
        if fr.get("error") is not None or ar.get("error") is not None:
            sys.exit(f"{q.id} 有生成錯誤，這份腳本沒有處理這種情況")

        fixed_items = fr["contexts"]
        calls = [c for c in ar["retrieval_trace"] if c["executed"]]
        agent_all = [item for c in calls for item in c["results"]]
        # 聯集：同一個段落（文件與範圍相同）只算一次；和輸出檔的 contexts 相同
        seen: dict[tuple[Any, ...], dict[str, Any]] = {}
        for item in agent_all:
            key = (item["doc"], tuple(tuple(s) for s in item["spans"]))
            seen.setdefault(key, item)
        agent_union = list(seen.values())
        first_call = calls[0]["results"] if calls else []

        rows.append(
            {
                "id": q.id,
                "type": q.type,
                "required": len(required),
                "fixed_found": _found(required, _retrieved(fixed_items)),
                "agent_found": _found(required, _retrieved(agent_union)),
                "agent_first_call_found": _found(required, _retrieved(first_call)),
                "agent_calls": len(calls),
                "fixed_chunks": len(fixed_items),
                "agent_chunks_returned": len(agent_all),
                "agent_chunks_unique": len(agent_union),
                "fixed_tokens": sum(int(i["tokens"]) for i in fixed_items),
                "agent_tokens_returned": sum(int(i["tokens"]) for i in agent_all),
                "agent_tokens_unique": sum(int(i["tokens"]) for i in agent_union),
            }
        )

    multi_from_data = sorted(r["id"] for r in rows if r["required"] >= MULTI_MIN)
    if tuple(multi_from_data) != MULTI:
        sys.exit(
            f"評測集裡 {MULTI_MIN} 個以上必要段落的題目是 {multi_from_data}，和任務卡的 9 題不同"
        )

    def summary(subset: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "questions": len(subset),
            "required": sum(r["required"] for r in subset),
            "fixed_complete": sum(r["fixed_found"] == r["required"] for r in subset),
            "agent_complete": sum(r["agent_found"] == r["required"] for r in subset),
            "agent_first_call_complete": sum(
                r["agent_first_call_found"] == r["required"] for r in subset
            ),
            "fixed_found": sum(r["fixed_found"] for r in subset),
            "agent_found": sum(r["agent_found"] for r in subset),
            "agent_first_call_found": sum(r["agent_first_call_found"] for r in subset),
            "agent_calls": sum(r["agent_calls"] for r in subset),
            "fixed_tokens": sum(r["fixed_tokens"] for r in subset),
            "agent_tokens_returned": sum(r["agent_tokens_returned"] for r in subset),
            "agent_tokens_unique": sum(r["agent_tokens_unique"] for r in subset),
        }

    multi_rows = [r for r in rows if r["id"] in MULTI]
    return {
        "dataset": {
            "path": str(dataset_path),
            "version": dataset.meta.version,
            "sha256": dataset_sha,
            "split": "dev",
        },
        "runs": {
            "fixed": {"path": str(fixed_path), "config_hash": fixed["config_hash"]},
            "agent": {"path": str(agent_path), "config_hash": agent["config_hash"]},
        },
        "threshold": THRESHOLD,
        "rows": rows,
        "summary": {"multi": summary(multi_rows), "all": summary(rows)},
    }


def to_markdown(report: dict[str, Any]) -> str:
    out = []
    rows = {r["id"]: r for r in report["rows"]}
    out.append("### 逐題（多段落題目 9 題）\n")
    out.append(
        "| 題目 | 類型 | 必要段落數 | 固定一次檢索找到 | agent 組找到 | agent 檢索次數 "
        "| 固定一次檢索回傳 token | agent 組回傳 token（各次加總） | agent 組回傳 token（去重複） |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|")
    for qid in MULTI:
        r = rows[qid]
        out.append(
            f"| {qid} | {r['type']} | {r['required']} | {r['fixed_found']} | {r['agent_found']} "
            f"| {r['agent_calls']} | {r['fixed_tokens']:,} | {r['agent_tokens_returned']:,} "
            f"| {r['agent_tokens_unique']:,} |"
        )

    out.append("\n### 彙總\n")
    out.append(
        "| 範圍 | 題數 | 必要段落 | 固定一次檢索湊齊 | agent 組湊齊 | 固定一次檢索找到的段落 "
        "| agent 組找到的段落 | agent 檢索次數合計 | 固定一次檢索回傳 token | agent 組回傳 token（各次加總／去重複） |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for key, label in (("multi", "多段落題目"), ("all", "全部可計分題目")):
        s = report["summary"][key]
        out.append(
            f"| {label} | {s['questions']} | {s['required']} | {s['fixed_complete']} "
            f"| {s['agent_complete']} | {s['fixed_found']} | {s['agent_found']} "
            f"| {s['agent_calls']} | {s['fixed_tokens']:,} "
            f"| {s['agent_tokens_returned']:,}／{s['agent_tokens_unique']:,} |"
        )

    out.append("\n### 補充：agent 組只看第 1 次檢索\n")
    out.append("| 範圍 | 湊齊 | 找到的段落 |")
    out.append("|---|---|---|")
    for key, label in (("multi", "多段落題目"), ("all", "全部可計分題目")):
        s = report["summary"][key]
        out.append(
            f"| {label} | {s['agent_first_call_complete']}／{s['questions']} "
            f"| {s['agent_first_call_found']}／{s['required']} |"
        )
    out.append(
        "\n多段落題目逐題（第 1 次檢索找到的段落數）："
        + "、".join(f"{qid} {rows[qid]['agent_first_call_found']}" for qid in MULTI)
    )

    out.append("\n### 全部可計分題目逐題\n")
    out.append(
        "| 題目 | 類型 | 必要段落數 | 固定一次檢索找到 | agent 組找到 | agent 檢索次數 |"
    )
    out.append("|---|---|---|---|---|---|")
    for r in report["rows"]:
        out.append(
            f"| {r['id']} | {r['type']} | {r['required']} | {r['fixed_found']} "
            f"| {r['agent_found']} | {r['agent_calls']} |"
        )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dataset", required=True, type=Path, help="評測集 0.3.0 的檔案"
    )
    parser.add_argument(
        "--fixed", default=FIXED, type=Path, help="固定一次檢索的作答輸出"
    )
    parser.add_argument("--agent", default=AGENT, type=Path, help="agent 組的作答輸出")
    parser.add_argument("--json", type=Path, help="另外寫一份 JSON")
    args = parser.parse_args(argv)

    report = compute(args.dataset, args.fixed, args.agent)
    if args.json:
        args.json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    sys.stdout.write(to_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
