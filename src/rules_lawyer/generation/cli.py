"""指令列：用指定的 adapter 回答一題，輸出 JSON。手動確認 adapter 能用時使用。

    # 本機 Ollama（預設 qwen3:8b、num_ctx 8192）閉卷作答
    uv run python -m rules_lawyer.generation --adapter ollama "Can a unit shoot after advancing?"

    # 附參考文字（可重複），回答裡的 [n] 會解析成引用
    uv run python -m rules_lawyer.generation --adapter ollama \\
        --context "Units that advanced cannot shoot." "Can a unit shoot after advancing?"

    # 從 JSON 檔讀設定（格式見 registry.py），指令列的 --adapter／--model 會覆蓋檔案裡的值
    uv run python -m rules_lawyer.generation --config my-generator.json "..."

輸出寫到 stdout；加 `--out` 時另存一份（模型輸出放 data/，不進版控）。
連不上推論服務時結束碼 2。
"""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .base import Answer, Context, GenerationError
from .registry import create_generator


def answer_to_dict(answer: Answer) -> dict[str, Any]:
    return {
        "text": answer.text,
        "finish_reason": answer.finish_reason,
        "citations": [
            {"marker": c.marker, **asdict(c.context)} for c in answer.citations
        ],
        "usage": {
            "prompt_tokens": answer.usage.prompt_tokens,
            "completion_tokens": answer.usage.completion_tokens,
            "latency_s": answer.usage.latency_s,
            "detail": dict(answer.usage.detail),
        },
    }


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m rules_lawyer.generation",
        description="用指定的 adapter 回答一題",
    )
    p.add_argument("question", help="問題")
    p.add_argument("--config", type=Path, help="生成器設定的 JSON 檔")
    p.add_argument("--adapter", help="adapter 名稱（anthropic、fake、ollama）")
    p.add_argument("--model", help="模型名稱")
    p.add_argument(
        "--context",
        action="append",
        default=[],
        help="參考文字，可重複；依序編號為 [1]、[2]…",
    )
    p.add_argument("--out", type=Path, help="另存輸出的 JSON 檔")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    config: dict[str, Any] = {}
    if args.config:
        config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.adapter:
        config["adapter"] = args.adapter
    if args.model:
        config["model"] = args.model
    config.setdefault("adapter", "ollama")

    try:
        generator = create_generator(config)
    except ValueError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 1

    contexts = [
        Context(id=f"ctx{i}", text=t) for i, t in enumerate(args.context, start=1)
    ]
    try:
        answer = generator.generate(args.question, contexts)
    except GenerationError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2

    result = {
        "generator": generator.describe(),
        "question": args.question,
        "answer": answer_to_dict(answer),
    }
    output = json.dumps(result, ensure_ascii=False, indent=2)
    print(output)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output + "\n", encoding="utf-8")
    return 0
