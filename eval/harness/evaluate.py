"""檢索評測：用評測集的題目呼叫檢索器，逐題計分，輸出逐題結果與彙總。

- 計分語意見 scoring.py 與 ADR-0001 第 11 節。
- 檢索器由呼叫端傳入（`Retriever`）：輸入查詢字串，回傳依排名排好的結果，
  每筆有 `rank`、`doc`、`spans`、`tokens`（見 `scoring.parse_results`）。
- 輸出只有題目 ID、文件 ID、偏移、token 數與分數，不含題目、答案或語料原文。
- 輸出不含時間戳記：同一份評測集、同一個設定、同一個檢索器，重跑的輸出逐字相同。
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .schema import Dataset, Passage, Question
from .scoring import (
    THRESHOLDS,
    Cutoff,
    CutoffScore,
    Required,
    Retrieved,
    Span,
    parse_results,
    score_cutoff,
    threshold_key,
)
from .textlayer import TextLayerProvider, span_check

# 輸出格式的版本；格式不相容時才改
FORMAT = "rules-lawyer/retrieval-eval@1"
SANITY_FORMAT = "rules-lawyer/retrieval-sanity@1"

# 題目的查詢版本：清楚版、模糊版、英文清楚版（ADR-0001 第 7 節）。分開跑、分開報。
VARIANTS: dict[str, str] = {
    "clear": "question_clear",
    "vague": "question_vague",
    "en": "question_en",
}
DEFAULT_VARIANTS = ("clear", "vague")
DEFAULT_KS = (1, 3, 5, 10)
DEFAULT_TOKEN_BUDGETS = (512, 1024, 2048)

# 健全性檢查（plan.md T15）：以答案原文為查詢時 recall@1 至少 0.95
SANITY_MINIMUM = 0.95

# 輸入查詢字串，回傳依排名排好的檢索結果
type Retriever = Callable[[str], Iterable[Any]]


def canonical_json(value: Any) -> str:
    """設定雜湊用的正規化 JSON：鍵排序、不縮排、保留非 ASCII 字元。"""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def config_hash(config: Mapping[str, Any]) -> str:
    """設定的 sha256（正規化 JSON 以 UTF-8 編碼後的雜湊）。"""
    return hashlib.sha256(canonical_json(config).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class EvalConfig:
    """一次評測的設定。`to_json()` 的內容決定設定雜湊。

    - `retriever`：檢索器的名稱，CLI 用 `模組:函式`。
    - `retriever_params`：傳給檢索器的參數，會影響結果，所以列入雜湊。
    """

    retriever: str
    retriever_params: Mapping[str, Any] = field(default_factory=dict)
    split: str = "dev"
    variants: tuple[str, ...] = DEFAULT_VARIANTS
    cutoffs: tuple[Cutoff, ...] = tuple(Cutoff(k=k) for k in DEFAULT_KS) + tuple(
        Cutoff(token_budget=b) for b in DEFAULT_TOKEN_BUDGETS
    )
    thresholds: tuple[float, ...] = THRESHOLDS

    def __post_init__(self) -> None:
        unknown = [v for v in self.variants if v not in VARIANTS]
        if unknown:
            raise ValueError(f"不支援的查詢版本：{unknown}")
        if not self.variants:
            raise ValueError("至少要有一個查詢版本")
        if not self.cutoffs:
            raise ValueError("至少要有一種截斷方式")
        keys = [c.key for c in self.cutoffs]
        if len(set(keys)) != len(keys):
            raise ValueError(f"截斷方式重複：{keys}")

    def to_json(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "retriever": self.retriever,
            "retriever_params": dict(self.retriever_params),
            "split": self.split,
            "variants": list(self.variants),
            "cutoffs": [c.to_json() for c in self.cutoffs],
            "thresholds": [float(t) for t in self.thresholds],
        }


def dataset_info(dataset: Dataset, split: str) -> dict[str, Any]:
    meta = dataset.meta
    return {
        "name": meta.name,
        "version": meta.version,
        "schema": meta.schema,
        "sha256": dataset.file_sha256,
        "split": split,
    }


def to_required(passage: Passage) -> Required:
    """評測集的段落轉成計分用的形式。位置必須有範圍（`ready` 的題目一定有）。"""

    def span(position: Any) -> Span:
        if position.start is None or position.end is None:
            raise ValueError(f"位置沒有範圍：{position.doc}")
        return Span(doc=position.doc, start=position.start, end=position.end)

    return Required(
        primary=span(passage.primary), alts=tuple(span(p) for p in passage.alts)
    )


def _old_required(question: Question) -> tuple[Required, ...] | None:
    if question.old is None or not question.old.evidence:
        return None
    return tuple(to_required(p) for p in question.old.evidence)


# ---------------------------------------------------------------------------
# 評測


def evaluate(
    dataset: Dataset,
    retrieve: Retriever,
    config: EvalConfig,
) -> dict[str, Any]:
    """跑一次評測，回傳逐題結果與彙總（可以直接 `json.dump`）。

    只計 `config.split` 裡 `ready` 的題目。無答案題（沒有必要段落）不計分，
    列在彙總的 `excluded`；`text_gap` 的題目計分，另外列出。
    """
    questions = dataset.select(split=config.split)
    records: list[dict[str, Any]] = []
    # 依查詢版本收集計分結果，給彙總用
    scored: dict[str, list[tuple[Question, dict[str, CutoffScore]]]] = {
        v: [] for v in config.variants
    }
    for question in questions:
        record: dict[str, Any] = {
            "id": question.id,
            "type": question.type,
            "text_gap": question.text_gap,
            "required_passages": len(question.evidence),
            "old_passages": len(question.old.evidence) if question.old else 0,
        }
        if not question.evidence:
            record["scored"] = False
            record["reason"] = "unanswerable"
            records.append(record)
            continue
        required = tuple(to_required(p) for p in question.evidence)
        old = _old_required(question)
        variants: dict[str, Any] = {}
        for variant in config.variants:
            query = getattr(question, VARIANTS[variant])
            if not query:
                variants[variant] = {"scored": False, "reason": "no-query"}
                continue
            results = parse_results(retrieve(query))
            scores = {
                c.key: score_cutoff(
                    results, required, c, old=old, thresholds=config.thresholds
                )
                for c in config.cutoffs
            }
            scored[variant].append((question, scores))
            variants[variant] = {
                "scored": True,
                "results": [r.to_json() for r in results],
                "scores": {key: s.to_json() for key, s in scores.items()},
            }
        record["scored"] = True
        record["variants"] = variants
        records.append(record)

    config_json = config.to_json()
    return {
        "format": FORMAT,
        "dataset": dataset_info(dataset, config.split),
        "config": config_json,
        "config_hash": config_hash(config_json),
        "summary": _summarize(questions, scored, config),
        "questions": records,
    }


def _summarize(
    questions: Sequence[Question],
    scored: Mapping[str, list[tuple[Question, dict[str, CutoffScore]]]],
    config: EvalConfig,
) -> dict[str, Any]:
    unanswerable = [q.id for q in questions if not q.evidence]
    summary: dict[str, Any] = {
        "questions": len(questions),
        "excluded_unanswerable": unanswerable,
        "variants": {},
    }
    for variant in config.variants:
        items = scored[variant]
        scored_ids = {q.id for q, _ in items}
        no_query = [q.id for q in questions if q.evidence and q.id not in scored_ids]
        n = len(items)
        metrics: dict[str, Any] = {}
        for cutoff in config.cutoffs:
            per_threshold: dict[str, Any] = {}
            for t in config.thresholds:
                hits = sum(scores[cutoff.key].hit[t] for _, scores in items)
                ratio_sum = sum(
                    scores[cutoff.key].found_ratio[t] for _, scores in items
                )
                with_old = [
                    s[cutoff.key] for _, s in items if s[cutoff.key].old_passages
                ]
                old_total = sum(len(s.old_passages or ()) for s in with_old)
                old_found = sum(s.old_found(t) for s in with_old)
                per_threshold[threshold_key(t)] = {
                    "hits": hits,
                    "recall": hits / n if n else None,
                    "mean_found_ratio": ratio_sum / n if n else None,
                    "old": {
                        "questions": len(with_old),
                        "interfered": sum(s.old_found(t) > 0 for s in with_old),
                        "old_passages_found": old_found,
                        "old_passages": old_total,
                    },
                }
            metrics[cutoff.key] = {"cutoff": cutoff.to_json(), **per_threshold}
        summary["variants"][variant] = {
            "n": n,
            "excluded_no_query": no_query,
            "text_gap": [q.id for q, _ in items if q.text_gap],
            "metrics": metrics,
        }
    return summary


# ---------------------------------------------------------------------------
# 健全性檢查


class SanityError(ValueError):
    """健全性檢查無法執行：取不到文字層，或位置與文字層不符。"""


def sanity_check(
    dataset: Dataset,
    retrieve: Retriever,
    text_layers: TextLayerProvider,
    config: EvalConfig,
    *,
    threshold: float = 1.0,
    minimum: float = SANITY_MINIMUM,
) -> dict[str, Any]:
    """以答案原文為查詢，量 recall@1（plan.md T15）。

    計分單位是必要段落：每個必要段落的主要位置文字（`text[start:end]`）各查一次，
    排名第 1 的結果讓這個段落「找到」（主要位置或替代位置的覆蓋率 >= `threshold`）就算命中。
    查詢文字是語料原文，只在記憶體裡用，不寫進輸出。

    `config` 只用到 `retriever`、`retriever_params`、`split`，用來算設定雜湊。
    """
    questions = dataset.select(split=config.split)
    passages: list[dict[str, Any]] = []
    for question in questions:
        for index, passage in enumerate(question.evidence, start=1):
            required = to_required(passage)
            primary = required.primary
            text = _passage_text(text_layers, question.id, index, passage, primary)
            results = parse_results(retrieve(text))
            score = score_cutoff(
                results, [required], Cutoff(k=1), thresholds=(threshold,)
            )
            passage_score = score.passages[0]
            passages.append(
                {
                    "question": question.id,
                    "passage": index,
                    "doc": primary.doc,
                    "start": primary.start,
                    "end": primary.end,
                    "found": passage_score.found[threshold],
                    "coverage": passage_score.to_json()["coverage"],
                    "rank1": results[0].to_json() if results else None,
                }
            )
    found = sum(p["found"] for p in passages)
    recall = found / len(passages) if passages else None
    config_json = {
        "format": SANITY_FORMAT,
        "retriever": config.retriever,
        "retriever_params": dict(config.retriever_params),
        "split": config.split,
        "threshold": float(threshold),
        "minimum": float(minimum),
    }
    return {
        "format": SANITY_FORMAT,
        "dataset": dataset_info(dataset, config.split),
        "config": config_json,
        "config_hash": config_hash(config_json),
        "passages_total": len(passages),
        "passages_found": found,
        "recall_at_1": recall,
        "passed": recall is not None and recall >= minimum,
        "passages": passages,
    }


def _passage_text(
    text_layers: TextLayerProvider,
    question_id: str,
    index: int,
    passage: Passage,
    primary: Span,
) -> str:
    where = f"questions[{question_id}].evidence[#{index}]"
    layer = text_layers(primary.doc)
    if layer is None:
        raise SanityError(f"{where}：取不到文件 {primary.doc} 的文字層")
    if primary.end > len(layer.text):
        raise SanityError(f"{where}：範圍超出文字層長度 {len(layer.text)}")
    check = passage.primary.check
    if (
        check is not None
        and span_check(layer.text, primary.start, primary.end) != check
    ):
        raise SanityError(f"{where}：check 與文字層不符，文字層可能不是標註時的版本")
    return layer.text[primary.start : primary.end]


# ---------------------------------------------------------------------------
# 從輸出取逐題命中（配對比較用）


def hits_from_report(
    report: Mapping[str, Any], *, variant: str, cutoff: Cutoff, threshold: float
) -> dict[str, bool]:
    """從 `evaluate()` 的輸出取出 題目 ID → 是否命中。只含這個查詢版本有計分的題目。"""
    key = cutoff.key
    t = threshold_key(threshold)
    hits: dict[str, bool] = {}
    for record in report["questions"]:
        entry = record.get("variants", {}).get(variant)
        if not entry or not entry.get("scored"):
            continue
        scores = entry["scores"]
        if key not in scores:
            raise KeyError(f"輸出裡沒有截斷方式 {key}")
        if t not in scores[key]["hit"]:
            raise KeyError(f"輸出裡沒有門檻 {t}")
        hits[record["id"]] = scores[key]["hit"][t]
    return hits


__all__ = [
    "DEFAULT_KS",
    "DEFAULT_TOKEN_BUDGETS",
    "DEFAULT_VARIANTS",
    "FORMAT",
    "SANITY_FORMAT",
    "SANITY_MINIMUM",
    "VARIANTS",
    "EvalConfig",
    "Retrieved",
    "Retriever",
    "SanityError",
    "config_hash",
    "evaluate",
    "hits_from_report",
    "sanity_check",
]
