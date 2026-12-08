"""彙總作答輸出（T40）：把 `answer` 與 `agent` 的輸出檔整理成同一組欄位，三組才能並排比較。

只讀輸出檔的數字欄位，不印回答原文，也不呼叫任何 API。

- 檢索次數：閉卷是 0，簡易生成（固定一次檢索）是 1，agent 是逐題實際執行的次數；
  正確段落對照組不檢索也不算 0（段落是直接給的），記成 `None`。
- 延遲：`latency_s` 一律只含模型請求（agent 是各回合加總）。檢索耗時另記在 `retrieval_latency_s`：
  agent 與 T41 之後的簡易生成（`answer --retriever`）有；閉卷、對照組與 T41 之前的 `answer` 輸出是 `None`。
- 成本：有給單價（美元／百萬 token）時才算，`prompt_tokens × input + completion_tokens × output`。
  thinking 的 token 已算在 `completion_tokens`。快取 token 不是 0 時要依快取單價另外核算，
  所以另外列出 `cache_tokens`。
- 作答途中中止的輸出（`aborted` 不是 null，T46）不彙總，丟 `SummaryError`：題目不齊，
  和完整的輸出並排會誤導。已花的 token 直接看那份輸出的 `summary`。
"""

from collections.abc import Mapping
from typing import Any

from .agent_runs import AGENT_FORMAT
from .answer import ANSWER_FORMAT, CLOSED_BOOK, ORACLE, TOP_K
from .citations import aborted_reason

FORMATS = (ANSWER_FORMAT, AGENT_FORMAT)


class SummaryError(ValueError):
    """不是 `answer` 或 `agent` 的輸出，或是作答途中中止的輸出。"""


def _sum_detail(results: list[Mapping[str, Any]], key: str) -> int | None:
    values = [r["usage_detail"].get(key) for r in results if r["error"] is None]
    if not values or any(v is None for v in values):
        return None
    return sum(values)


def _retrieval_calls_mean(report: Mapping[str, Any]) -> float | None:
    if report["format"] == AGENT_FORMAT:
        return report["summary"]["retrieval_calls"]["mean"]
    contexts = report["config"].get("contexts")
    mode = CLOSED_BOOK if contexts is None else contexts["mode"]
    if report["summary"]["answers"] == 0:
        return None
    return {CLOSED_BOOK: 0.0, TOP_K: 1.0, ORACLE: None}[mode]


def summarize_run(
    report: Mapping[str, Any],
    *,
    input_price: float | None = None,
    output_price: float | None = None,
) -> dict[str, Any]:
    """一份輸出檔的彙總。單價（美元／百萬 token）兩個都給才算成本。"""
    if report.get("format") not in FORMATS:
        raise SummaryError(
            f"不是 answer 或 agent 的輸出（format 應為 {'、'.join(FORMATS)}）"
        )
    reason = aborted_reason(report)
    if reason is not None:
        raise SummaryError(reason)
    summary = report["summary"]
    results = report["results"]
    ok = [r for r in results if r["error"] is None]
    params = report["generator"].get("params", {})
    prompt_tokens = summary["prompt_tokens"]
    completion_tokens = summary["completion_tokens"]
    cost = None
    if (
        input_price is not None
        and output_price is not None
        and prompt_tokens is not None
        and completion_tokens is not None
    ):
        cost = (prompt_tokens * input_price + completion_tokens * output_price) / 1e6
    is_agent = report["format"] == AGENT_FORMAT
    # T41 之前的 answer 輸出沒有這個欄位
    retrieval_latency = summary.get("retrieval_latency_s")
    cache_creation = _sum_detail(results, "cache_creation_input_tokens")
    cache_read = _sum_detail(results, "cache_read_input_tokens")
    return {
        "format": report["format"],
        "system": report["system"],
        "model": report["model"],
        "effort": params.get("effort"),
        "max_tool_calls": params.get("max_tool_calls"),
        "dataset": f"{report['dataset']['name']} {report['dataset']['version']}",
        "dataset_sha256": report["dataset"]["sha256"],
        "split": report["dataset"]["split"],
        "config_hash": report["config_hash"],
        "questions": summary["questions"],
        "answers": summary["answers"],
        "errors": summary["errors"],
        "refusals": sum(1 for r in ok if r["finish_reason"] == "refusal"),
        "truncated": summary["truncated"],
        "tool_limit_reached": summary["tool_limit_reached"] if is_agent else None,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "thinking_tokens": _sum_detail(results, "thinking_tokens"),
        "cache_tokens": (
            None
            if cache_creation is None and cache_read is None
            else (cache_creation or 0) + (cache_read or 0)
        ),
        "latency_s": summary["latency_s"],
        "retrieval_latency_s": retrieval_latency,
        "retrieval_calls_mean": _retrieval_calls_mean(report),
        "input_price": input_price,
        "output_price": output_price,
        "cost_usd": cost,
    }


TABLE_HEADER = (
    "| 組別 | 輸出檔 | 設定雜湊 | 回答／失敗 | prompt token | completion token "
    "| 模型延遲（秒，平均／總和） | 檢索耗時（秒，平均） | 平均檢索次數 | 達上限題數 | 成本（美元） |"
)


def _num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:,.{digits}f}"
    return f"{value:,}"


def table_row(path: str, row: Mapping[str, Any]) -> str:
    """實驗紀錄結果表的一列（Markdown）。"""
    latency = row["latency_s"]
    retrieval = row["retrieval_latency_s"]
    return (
        f"| {row['system']} | `{path}` | `{row['config_hash'][:12]}` "
        f"| {row['answers']}／{row['errors']} "
        f"| {_num(row['prompt_tokens'])} | {_num(row['completion_tokens'])} "
        f"| {_num(latency['mean'])}／{_num(latency['total'])} "
        f"| {_num(None if retrieval is None else retrieval['mean'], 3)} "
        f"| {_num(row['retrieval_calls_mean'])} "
        f"| {_num(row['tool_limit_reached'])} "
        f"| {_num(row['cost_usd'], 4)} |"
    )
