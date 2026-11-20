"""作答 runner：用評測集的題目呼叫生成器，輸出逐題的回答與用量。

v0（純 LLM baseline）是「不檢索直接作答」：每一題只把題目交給生成器，
不附任何參考文字（`contexts` 為空）。之後有檢索的版本沿用同一份輸出格式，
才能逐題比較。

- 生成器由呼叫端傳入（`rules_lawyer.generation.Generator`），runner 不認得任何模型。
- **temperature 與 seed 必須固定**：`describe()["params"]` 沒有回報這兩個值的生成器
  一律拒絕（`AnswerError`），避免留下一份說不出取樣設定的回答。
- 預設只跑 dev、只跑 `ready` 的題目；test 必須明確指定（ADR-0001 第 6 節）。
- 輸出含模型的回答，一律放 `data/`（不進版控）；`experiments/` 只寫位置與設定雜湊。
- 輸出不含參考答案與判定要點：T20 的評分另外對照評測集。
- 單題生成失敗（`GenerationError`）不中斷：該題記下錯誤訊息，其餘照跑。
"""

import datetime as dt
import statistics
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from rules_lawyer.generation import Answer, GenerationError, Generator

from .evaluate import VARIANTS, config_hash, dataset_info
from .schema import STATUSES, Dataset

# 輸出格式的版本；格式不相容時才改
ANSWER_FORMAT = "rules-lawyer/answer-run@1"

# 系統名稱：v0 是不檢索的閉卷作答
SYSTEM_V0 = "v0-closed-book"

DEFAULT_ANSWER_VARIANTS = ("clear",)
DEFAULT_STATUSES = ("ready",)

# 生成器一定要回報的取樣參數
REQUIRED_PARAMS = ("temperature", "seed")


class AnswerError(ValueError):
    """無法開始作答：設定不對，或生成器沒有固定的取樣參數。"""


@dataclass(frozen=True)
class AnswerConfig:
    """一次作答的設定。`to_json()` 加上生成器的 `describe()` 決定設定雜湊。"""

    system: str = SYSTEM_V0
    split: str = "dev"
    variants: tuple[str, ...] = DEFAULT_ANSWER_VARIANTS
    statuses: tuple[str, ...] = DEFAULT_STATUSES

    def __post_init__(self) -> None:
        unknown = [v for v in self.variants if v not in VARIANTS]
        if unknown:
            raise AnswerError(f"不支援的查詢版本：{unknown}")
        if not self.variants:
            raise AnswerError("至少要有一個查詢版本")
        if len(set(self.variants)) != len(self.variants):
            raise AnswerError(f"查詢版本重複：{list(self.variants)}")
        bad = [s for s in self.statuses if s not in STATUSES]
        if bad or not self.statuses:
            raise AnswerError(
                f"statuses 要是狀態的集合（{'、'.join(STATUSES)}）：{list(self.statuses)}"
            )

    def to_json(self, generator: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "format": ANSWER_FORMAT,
            "system": self.system,
            "generator": dict(generator),
            "split": self.split,
            "variants": list(self.variants),
            # 排序：狀態的集合與指定順序無關，不該影響設定雜湊
            "statuses": sorted(self.statuses),
        }


def check_generator(description: Mapping[str, Any]) -> dict[str, Any]:
    """確認生成器回報了 model 與固定的 temperature、seed，回傳這兩個取樣參數。"""
    model = description.get("model")
    if not isinstance(model, str) or not model:
        raise AnswerError("生成器的 describe() 沒有回報 model")
    params = description.get("params")
    if not isinstance(params, Mapping):
        raise AnswerError("生成器的 describe() 沒有回報 params")
    missing = [key for key in REQUIRED_PARAMS if params.get(key) is None]
    if missing:
        raise AnswerError(
            f"生成器沒有固定的取樣參數：{'、'.join(missing)}"
            "（describe()['params'] 要有 temperature 與 seed）"
        )
    return {key: params[key] for key in REQUIRED_PARAMS}


def _answer_json(answer: Answer) -> dict[str, Any]:
    usage = answer.usage
    return {
        "answer": answer.text,
        "finish_reason": answer.finish_reason,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "latency_s": usage.latency_s,
        "usage_detail": dict(usage.detail),
        "error": None,
    }


def _failed_json(error: GenerationError) -> dict[str, Any]:
    return {
        "answer": None,
        "finish_reason": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "latency_s": None,
        "usage_detail": {},
        "error": str(error),
    }


def run_answers(
    dataset: Dataset,
    generator: Generator,
    config: AnswerConfig | None = None,
    *,
    now: Callable[[], dt.datetime] | None = None,
) -> dict[str, Any]:
    """逐題閉卷作答，回傳可序列化成 JSON 的結果。

    `now` 只用來產生 `created_at`，測試可以傳入固定的時間。
    """
    config = config or AnswerConfig()
    description = generator.describe()
    sampling = check_generator(description)
    settings = config.to_json(description)
    questions = dataset.select(split=config.split, statuses=config.statuses)

    results: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for question in questions:
        for variant in config.variants:
            text = getattr(question, VARIANTS[variant])
            if not text:
                # 例如沒有英文版的題目：不計入，但列出來，題數才對得起來
                skipped.append({"id": question.id, "variant": variant})
                continue
            try:
                outcome = _answer_json(generator.generate(text))
            except GenerationError as error:
                outcome = _failed_json(error)
            results.append(
                {
                    "id": question.id,
                    "type": question.type,
                    "status": question.status,
                    "variant": variant,
                    "question": text,
                    **outcome,
                }
            )

    clock = now or (lambda: dt.datetime.now(dt.UTC))
    return {
        "format": ANSWER_FORMAT,
        "created_at": clock().isoformat(timespec="seconds"),
        "system": config.system,
        "dataset": dataset_info(dataset, config.split),
        "model": description["model"],
        "sampling": sampling,
        "generator": dict(description),
        "config": settings,
        "config_hash": config_hash(settings),
        "summary": _summarize(len(questions), results, skipped),
        "results": results,
    }


def _summarize(
    questions: int, results: list[dict[str, Any]], skipped: list[dict[str, str]]
) -> dict[str, Any]:
    ok = [r for r in results if r["error"] is None]
    latencies = [r["latency_s"] for r in ok]

    def total(key: str) -> int | None:
        # 有任何一題拿不到數字就不加總，免得把缺的當成 0
        values = [r[key] for r in ok]
        if not values or any(v is None for v in values):
            return None
        return sum(values)

    return {
        "questions": questions,
        "answers": len(ok),
        "errors": len(results) - len(ok),
        "skipped": skipped,
        "truncated": sum(1 for r in ok if r["finish_reason"] == "length"),
        "prompt_tokens": total("prompt_tokens"),
        "completion_tokens": total("completion_tokens"),
        "latency_s": {
            "total": sum(latencies) if latencies else None,
            "mean": statistics.fmean(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
        },
    }


def default_out_name(report: Mapping[str, Any]) -> str:
    """預設的輸出檔名：系統、評測集版本、split、設定雜湊前 12 碼。"""
    dataset = report["dataset"]
    return (
        f"{report['system']}_{dataset['name']}-{dataset['version']}"
        f"_{dataset['split']}_{report['config_hash'][:12]}.json"
    )
