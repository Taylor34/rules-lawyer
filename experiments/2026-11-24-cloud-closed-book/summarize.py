"""T37 雲端閉卷：從回答檔算出實驗紀錄要填的數字（不呼叫 API、不花錢）。

讀 `python -m eval.harness answer` 的輸出（`rules-lawyer/answer-run@1`），每個檔案印一段：
路徑、model、設定雜湊、effort、評測集版本、題數、回答與失敗數、拒答與到達 max_tokens 的題數、
prompt 與 completion 的 token 總數，以及依單價算出的成本。只讀數字欄位，不印回答原文。

單價（美元／百萬 token）在 2026-11-24 查證官方定價頁
（https://platform.claude.com/docs/en/about-claude/pricing ）。thinking 的 token
算在 output 裡。adapter 不設 cache_control，prompt_tokens 全部以 input 單價計算；
快取 token 不是 0 時會另外印出，提醒人重新核算。

執行：
    uv run python experiments/2026-11-24-cloud-closed-book/summarize.py <回答檔> [<回答檔> ...]
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PRICES_CHECKED_ON = "2026-11-24"
# model → (input, output)，美元／百萬 token
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
}


def summarize(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("format") != "rules-lawyer/answer-run@1":
        raise ValueError(f"{path} 不是 answer 的輸出")
    results = report["results"]
    summary = report["summary"]
    model = report["model"]
    prompt_tokens = summary["prompt_tokens"]
    completion_tokens = summary["completion_tokens"]
    cost = None
    if model in PRICES and prompt_tokens is not None and completion_tokens is not None:
        price_in, price_out = PRICES[model]
        cost = (prompt_tokens * price_in + completion_tokens * price_out) / 1e6
    cache_tokens = sum(
        (r["usage_detail"].get("cache_creation_input_tokens") or 0)
        + (r["usage_detail"].get("cache_read_input_tokens") or 0)
        for r in results
    )
    thinking = [r["usage_detail"].get("thinking_tokens") for r in results]
    return {
        "path": str(path),
        "model": model,
        "config_hash": report["config_hash"],
        "effort": report["generator"].get("params", {}).get("effort"),
        "dataset": f"{report['dataset']['name']} {report['dataset']['version']}",
        "dataset_sha256": report["dataset"]["sha256"],
        "split": report["dataset"]["split"],
        "variants": report["config"]["variants"],
        "questions": summary["questions"],
        "answers": summary["answers"],
        "errors": summary["errors"],
        "refusals": sum(1 for r in results if r["finish_reason"] == "refusal"),
        "max_tokens_reached": summary["truncated"],
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "thinking_tokens": None if any(t is None for t in thinking) else sum(thinking),
        "cache_tokens": cache_tokens,
        "latency_s": summary["latency_s"],
        "cost_usd": cost,
        "prices_checked_on": PRICES_CHECKED_ON,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, help="answer 的輸出檔")
    args = parser.parse_args(argv)
    rows = [summarize(path) for path in args.paths]
    json.dump(rows, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    for row in rows:
        if row["cache_tokens"]:
            print(
                f"注意：{row['path']} 有 {row['cache_tokens']} 個快取 token，"
                "成本要依快取單價重新核算",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
