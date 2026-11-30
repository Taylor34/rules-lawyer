"""端到端的彙總（T41）：一份作答輸出加上它的引用計分，整理成一組可以並排比較的數字。

`python -m eval.harness e2e` 一個指令跑完檢索、生成、計分，最後用這裡的函式彙總；
已經有作答輸出時，`cite` 只重算引用計分與彙總，不呼叫 API。

- 引用正確率：依查詢版本分開（見 `citations.py`），門檻 1.0 是主要指標。
- 延遲：每題的端到端延遲是模型延遲（`latency_s`）加上檢索耗時（`retrieval_latency_s`，
  沒有檢索的組別是 0）。只算回答成功的題目，報平均與中位數；模型延遲另外列出。
- token 總數：`prompt_tokens + completion_tokens`（thinking 已算在 completion 裡）；
  任何一題拿不到數字就是 `None`，不把缺的當成 0。
- 每題成本：成本（`summary.summarize_run`，單價兩個都給才算）除以回答成功的題數。
  本機推論的單價給 0，成本是 0：只算 API 費用，不含電費與硬體。
"""

import statistics
from collections.abc import Mapping
from typing import Any

from .citations import PRIMARY_THRESHOLD
from .scoring import threshold_key
from .summary import summarize_run

E2E_FORMAT = "rules-lawyer/e2e-run@1"


def _latency_stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "median": None, "max": None}
    return {
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "max": max(values),
    }


def e2e_summary(
    answers: Mapping[str, Any],
    citations: Mapping[str, Any],
    *,
    input_price: float | None = None,
    output_price: float | None = None,
) -> dict[str, Any]:
    """一份作答輸出與它的引用計分的彙總。"""
    row = summarize_run(answers, input_price=input_price, output_price=output_price)
    ok = [r for r in answers["results"] if r["error"] is None]
    model = [r["latency_s"] for r in ok if r["latency_s"] is not None]
    end_to_end = [
        r["latency_s"] + (r.get("retrieval_latency_s") or 0.0)
        for r in ok
        if r["latency_s"] is not None
    ]
    prompt, completion = row["prompt_tokens"], row["completion_tokens"]
    total_tokens = None if prompt is None or completion is None else prompt + completion
    cost = row["cost_usd"]
    per_question = (
        cost / row["answers"] if cost is not None and row["answers"] else None
    )
    return {
        "system": row["system"],
        "model": row["model"],
        "effort": row["effort"],
        "config_hash": row["config_hash"],
        "dataset": row["dataset"],
        "dataset_sha256": row["dataset_sha256"],
        "split": row["split"],
        "questions": row["questions"],
        "answers": row["answers"],
        "errors": row["errors"],
        "refusals": row["refusals"],
        "truncated": row["truncated"],
        "citations": citations["summary"]["variants"],
        "citations_excluded": citations["summary"]["excluded"],
        "latency_s": {
            "end_to_end": _latency_stats(end_to_end),
            "model": _latency_stats(model),
        },
        "retrieval_calls_mean": row["retrieval_calls_mean"],
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "thinking_tokens": row["thinking_tokens"],
        "total_tokens": total_tokens,
        "input_price": input_price,
        "output_price": output_price,
        "cost_usd": cost,
        "cost_per_question_usd": per_question,
    }


def e2e_report(
    answers_path: str,
    answers: Mapping[str, Any],
    citations: Mapping[str, Any],
    *,
    input_price: float | None = None,
    output_price: float | None = None,
) -> dict[str, Any]:
    """`e2e`、`cite` 寫出的 JSON：作答輸出的位置、彙總與逐題的引用計分。"""
    return {
        "format": E2E_FORMAT,
        "answers_path": answers_path,
        "answers_config_hash": answers["config_hash"],
        "dataset": dict(answers["dataset"]),
        "summary": e2e_summary(
            answers, citations, input_price=input_price, output_price=output_price
        ),
        "citations": dict(citations),
    }


TABLE_HEADER = (
    "| 組別 | model | 查詢版本 | 輸出檔 | 設定雜湊 | 引用正確率（1.0／0.5） "
    "| 正確／錯的段落／沒有引用／失敗 | 端到端延遲（秒，平均／中位數） "
    "| 模型延遲（秒，平均／中位數） | token 總數 | 每題成本（美元） |"
)


def _num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:,.{digits}f}"
    return f"{value:,}"


def table_rows(answers_path: str, summary: Mapping[str, Any]) -> list[str]:
    """實驗紀錄結果表（Markdown），每個查詢版本一列。"""
    e2e = summary["latency_s"]["end_to_end"]
    model = summary["latency_s"]["model"]
    rows = []
    variants = summary["citations"] or {"—": None}
    for variant, data in variants.items():
        if data is None:
            accuracy = "—"
            outcomes = "—"
        else:
            acc = data["accuracy"]
            accuracy = (
                f"{data['outcomes']['correct']}/{data['n']}"
                f"（{_num(acc[threshold_key(PRIMARY_THRESHOLD)])}）"
                f"／{_num(acc[threshold_key(0.5)])}"
            )
            o = data["outcomes"]
            outcomes = f"{o['correct']}／{o['wrong']}／{o['none']}／{o['error']}"
        rows.append(
            f"| {summary['system']} | `{summary['model']}` | {variant} "
            f"| `{answers_path}` | `{summary['config_hash'][:12]}` "
            f"| {accuracy} | {outcomes} "
            f"| {_num(e2e['mean'])}／{_num(e2e['median'])} "
            f"| {_num(model['mean'])}／{_num(model['median'])} "
            f"| {_num(summary['total_tokens'])} "
            f"| {_num(summary['cost_per_question_usd'], 4)} |"
        )
    return rows
