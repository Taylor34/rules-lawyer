"""引用計分（T41）：回答引用的段落有沒有覆蓋到該題的必要段落。

計分依原文位置，不看 chunk ID（ADR-0001 第 11 節）：

1. **引用的段落**：回答裡的 `[n]`（作答輸出的 `citations`）對到 `contexts` 裡 `marker` 為 n 的段落，
   取它的文件 ID 與範圍。沒有對應段落的編號（例如閉卷卻寫了 `[1]`）不算引用，列在 `invalid_markers`。
2. **覆蓋率、找到**：把引用的段落當成「截斷後的結果」，套用檢索計分的覆蓋率與找到（`scoring.py`）。
   一個必要段落的主要位置或任何替代位置的覆蓋率 >= 門檻，就算找到。
3. **引用正確**：所有必要段落都找到。門檻 1.0 是主要指標，0.5 用來診斷引用只蓋到一部分。

每題分成四種結果（`outcome`，以門檻 1.0 判定）：

- `correct`：引用正確。
- `wrong`：有引用，但沒有覆蓋到全部的必要段落（引用到錯的段落，或只引用了一部分）。
- `none`：回答沒有引用任何段落（閉卷一定是這個）。
- `error`：生成失敗，沒有回答。

- 無答案題（沒有必要段落）不計入引用正確率，列在 `summary` 的 `excluded`，原因 `unanswerable`；
  必要段落的主要位置或任一替代位置沒有範圍的 draft 題同樣排除，原因 `no-range`。
- 引用正確率的分母是計分的題數（含 `error`、`none`）：生成失敗或不引用都不算對。
- 另外報**引用精確度**（診斷用）：引用的段落中，和任何一個必要段落的主要或替代位置有重疊的比例。
  一題引用了正確段落、又多引用了無關段落時，引用照樣算正確，精確度會反映出來。
- 有舊版段落的題目另外記 `cited_old`：引用的段落找到了任何一個舊版段落（門檻 1.0）。
  主要位置或任一替代位置沒有範圍的舊版段落不列入判斷，題目照常計分。

- 作答途中中止的輸出（`aborted` 不是 null，T46）不計分，丟 `CitationError`：題目不齊。
  已花的 token 從那份輸出的 `summary` 查。

只有純函式：讀作答輸出（`answer` 或 `agent`）與評測集，不讀檔、不呼叫 API。輸出只有位置與分數，
不含回答與段落原文。
"""

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from .evaluate import to_required
from .schema import Dataset, Passage, Question
from .scoring import THRESHOLDS, Retrieved, Span, score_passage, threshold_key

CITATION_FORMAT = "rules-lawyer/citation-score@1"

CORRECT = "correct"
WRONG = "wrong"
NONE = "none"
ERROR = "error"
OUTCOMES = (CORRECT, WRONG, NONE, ERROR)

# 判定 outcome 的門檻（主要指標）
PRIMARY_THRESHOLD = 1.0

# 作答輸出的格式：避免 import answer、agent_runs（它們依賴 rules_lawyer.generation）
_ANSWER_FORMATS = ("rules-lawyer/answer-run@1", "rules-lawyer/agent-run@1")


class CitationError(ValueError):
    """作答輸出和評測集對不上、不是 `answer`／`agent` 的輸出，或是作答途中中止的輸出。"""


def aborted_reason(report: Mapping[str, Any]) -> str | None:
    """作答途中中止的輸出（T46）回傳原因；正常跑完的回傳 None。

    沒有 `aborted` 欄位的舊輸出（T46 之前）當成正常跑完。`summarize` 也用這個函式。
    """
    aborted = report.get("aborted")
    if aborted is None:
        return None
    return (
        f"作答中止於 {aborted['id']}（{aborted['variant']}），"
        f"輸出只有中止前完成的題目：{aborted['reason']}"
    )


def cited_contexts(result: Mapping[str, Any]) -> tuple[list[Retrieved], list[int]]:
    """一題的引用：回傳 (引用到的段落, 對不到段落的編號)。

    段落依引用的順序排列，`rank` 依序編成 1、2、3…（只是給覆蓋率計算用的序號）。
    """
    by_marker = {context["marker"]: context for context in result.get("contexts", [])}
    cited: list[Retrieved] = []
    invalid: list[int] = []
    for marker in result.get("citations", []):
        context = by_marker.get(marker)
        if context is None:
            invalid.append(marker)
            continue
        cited.append(
            Retrieved(
                rank=len(cited) + 1,
                doc=context["doc"],
                spans=tuple((int(s), int(e)) for s, e in context["spans"]),
                tokens=0,
            )
        )
    return cited, invalid


def _overlaps(item: Retrieved, span: Span) -> bool:
    return item.doc == span.doc and any(
        start < span.end and end > span.start for start, end in item.spans
    )


def _has_range(passage: Passage) -> bool:
    """段落的主要位置與每一個替代位置都有範圍（draft 的題目可以只有 label）。"""
    return all(position.has_range for position in passage.positions)


def _excluded_reason(question: Question) -> str | None:
    if not question.evidence:
        return "unanswerable"
    if not all(_has_range(passage) for passage in question.evidence):
        return "no-range"
    return None


def score_result(
    question: Question,
    result: Mapping[str, Any],
    thresholds: Sequence[float] = THRESHOLDS,
) -> dict[str, Any]:
    """一題的引用計分。題目要有必要段落而且都有範圍（呼叫端先排除無答案題）。"""
    if PRIMARY_THRESHOLD not in thresholds:
        raise ValueError(f"thresholds 要包含主要門檻 {PRIMARY_THRESHOLD}")
    required = tuple(to_required(passage) for passage in question.evidence)
    cited, invalid = cited_contexts(result)
    passages = [score_passage(p, cited, thresholds) for p in required]
    hit = {t: all(p.found[t] for p in passages) for t in thresholds}
    found_ratio = {
        t: sum(p.found[t] for p in passages) / len(passages) for t in thresholds
    }
    targets = [span for p in required for span in (p.primary, *p.alts)]
    relevant = sum(1 for item in cited if any(_overlaps(item, s) for s in targets))
    precision = relevant / len(cited) if cited else None

    if result.get("error") is not None:
        outcome = ERROR
    elif not cited:
        outcome = NONE
    elif hit[PRIMARY_THRESHOLD]:
        outcome = CORRECT
    else:
        outcome = WRONG

    cited_old = None
    if question.old is not None and question.old.evidence:
        old = [
            score_passage(to_required(p), cited, (PRIMARY_THRESHOLD,))
            for p in question.old.evidence
            if _has_range(p)
        ]
        cited_old = any(p.found[PRIMARY_THRESHOLD] for p in old)

    return {
        "id": result["id"],
        "variant": result["variant"],
        "type": question.type,
        "outcome": outcome,
        "cited_markers": [m for m in result.get("citations", []) if m not in invalid],
        "invalid_markers": invalid,
        "cited": [
            {"doc": item.doc, "spans": [list(span) for span in item.spans]}
            for item in cited
        ],
        "passages": [p.to_json() for p in passages],
        "hit": {threshold_key(t): v for t, v in hit.items()},
        "found_ratio": {threshold_key(t): v for t, v in found_ratio.items()},
        "precision": precision,
        "cited_old": cited_old,
    }


def score_citations(
    dataset: Dataset,
    report: Mapping[str, Any],
    thresholds: Sequence[float] = THRESHOLDS,
) -> dict[str, Any]:
    """一份作答輸出（`answer` 或 `agent`）的引用計分。

    評測集的 sha256 要和作答輸出記錄的相同（ADR-0001 第 10 節：sha256 才是比對依據），
    題目依作答輸出的 split 與狀態選取。
    """
    if report.get("format") not in _ANSWER_FORMATS:
        raise CitationError(
            f"不是 answer 或 agent 的輸出（format 應為 {'、'.join(_ANSWER_FORMATS)}）"
        )
    reason = aborted_reason(report)
    if reason is not None:
        # 題目不齊，算出來的正確率會和完整的輸出混在一起比較
        raise CitationError(reason)
    info = report["dataset"]
    if info["sha256"] != dataset.file_sha256:
        raise CitationError(
            "評測集的 sha256 和作答輸出記錄的不同："
            f"輸出是 {info['sha256'][:12]}…（{info['name']} {info['version']}），"
            f"評測集是 {dataset.file_sha256[:12]}…（{dataset.meta.version}）"
        )
    statuses = tuple(report["config"].get("statuses", ("ready",)))
    questions = {
        q.id: q for q in dataset.select(split=info["split"], statuses=statuses)
    }

    scored: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    for result in report["results"]:
        question = questions.get(result["id"])
        if question is None:
            raise CitationError(
                f"作答輸出的題目 {result['id']} 不在評測集的 {info['split']} 裡"
            )
        reason = _excluded_reason(question)
        if reason is not None:
            excluded.append(
                {"id": result["id"], "variant": result["variant"], "reason": reason}
            )
            continue
        scored.append(score_result(question, result, thresholds))
    # 對照組（oracle）本來就不作答的題目，也列進排除，題數才對得起來
    for item in report["summary"].get("excluded", []):
        excluded.append({"id": item["id"], "variant": None, "reason": item["reason"]})

    return {
        "format": CITATION_FORMAT,
        "answers": {
            "format": report["format"],
            "system": report["system"],
            "model": report["model"],
            "config_hash": report["config_hash"],
        },
        "dataset": dict(info),
        "thresholds": [threshold_key(t) for t in thresholds],
        "summary": summarize_citations(scored, excluded, thresholds),
        "results": scored,
    }


def summarize_citations(
    scored: Sequence[Mapping[str, Any]],
    excluded: Sequence[Mapping[str, Any]],
    thresholds: Sequence[float] = THRESHOLDS,
) -> dict[str, Any]:
    """依查詢版本分開彙總（清楚版與模糊版不合併，ADR-0001 第 11 節）。"""
    variants: dict[str, Any] = {}
    for variant in dict.fromkeys(r["variant"] for r in scored):
        rows = [r for r in scored if r["variant"] == variant]
        n = len(rows)
        precisions = [r["precision"] for r in rows if r["precision"] is not None]
        old = [r["cited_old"] for r in rows if r["cited_old"] is not None]
        variants[variant] = {
            "n": n,
            "outcomes": {
                o: sum(1 for r in rows if r["outcome"] == o) for o in OUTCOMES
            },
            "accuracy": {
                threshold_key(t): sum(r["hit"][threshold_key(t)] for r in rows) / n
                for t in thresholds
            },
            "mean_found_ratio": {
                threshold_key(t): statistics.fmean(
                    r["found_ratio"][threshold_key(t)] for r in rows
                )
                for t in thresholds
            },
            "mean_precision": statistics.fmean(precisions) if precisions else None,
            "invalid_markers": sum(len(r["invalid_markers"]) for r in rows),
            "cited_old": sum(old) if old else None,
            "ids": {o: [r["id"] for r in rows if r["outcome"] == o] for o in OUTCOMES},
        }
    return {"variants": variants, "excluded": list(excluded)}
