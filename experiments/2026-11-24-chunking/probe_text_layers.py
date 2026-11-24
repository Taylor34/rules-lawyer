"""T22 切塊實驗設計：量文字層的三件事，是 chunk 的 token 上限與結構切塊可行性的依據。

1. 字元／token 比（每個文件群組）。
2. PDF：編號標題行（預設樣式是整行全大寫的標題、空白、行尾「兩位數.兩位數」）有幾行，
   以及相鄰兩個標題之間的長度分布，也就是「一個條文一個 chunk」時的 chunk 大小。
3. datasheet：紀錄裡每種段落（sections）的長度分布，也就是「一個段落一個 chunk」時的 chunk 大小。

只用 bge-m3 的 tokenizer（CPU，不載入模型權重），token 數不含特殊 token。
只印統計數字，不印語料原文。要在有文字層的那份 clone 執行，在 repo 根目錄：

    PYTHONPATH=. uv run --group model python experiments/2026-11-24-chunking/probe_text_layers.py

datasheet 預設每個版次依檔名順序每 25 張取 1 張（--every）；標題樣式可用 --heading 換。
"""

import argparse
import itertools
import json
import re
import statistics as st
from collections import defaultdict
from pathlib import Path

from scripts.text_layers import text_root

DEFAULT_HEADING = (
    r"^(?:\d+\. )?[A-Z\[][A-Z0-9 \-\u2011\[\]'’,/&+:!?()]* \d{2}\.\d{2}\x08?$"
)


def pct(values: list[int], q: float) -> int:
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def dist(values: list[int]) -> str:
    if not values:
        return "n=0"
    return (
        f"n={len(values):5d} 中位數={int(st.median(values)):5d} "
        f"p90={pct(values, 0.9):5d} 最大={max(values):5d}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--every", type=int, default=25, help="datasheet 每幾張取 1 張")
    parser.add_argument("--tokenizer", default="BAAI/bge-m3")
    parser.add_argument("--heading", default=DEFAULT_HEADING, help="PDF 標題行的 regex")
    args = parser.parse_args()

    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer)

    def count(texts: list[str]) -> list[int]:
        if not texts:
            return []
        out = tokenizer(texts, add_special_tokens=False, truncation=False)
        return [len(ids) for ids in out["input_ids"]]

    root: Path = text_root()
    if not root.is_dir():
        raise SystemExit(f"找不到文字層目錄：{root}")
    groups: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(root.rglob("*.txt")):
        groups[str(path.parent.relative_to(root))].append(path)
    if not groups:
        raise SystemExit(f"{root} 底下沒有 .txt")
    heading = re.compile(args.heading)

    for group, paths in sorted(groups.items()):
        is_datasheet = group.startswith("wahapedia")
        if is_datasheet:
            paths = paths[:: args.every]
        docs = [(p, p.read_text(encoding="utf-8", newline="")) for p in paths]
        docs = [(p, t) for p, t in docs if t]
        if not docs:
            continue
        chars = sum(len(t) for _, t in docs)
        doc_tokens = count([t for _, t in docs])
        print(f"== {group}（{len(docs)} 份）")
        print(
            f"  字元={chars} token={sum(doc_tokens)} 字元/token={chars / sum(doc_tokens):.2f}"
            f"；每份 token：{dist(doc_tokens)}"
        )
        if is_datasheet:
            by_name: dict[str, list[str]] = defaultdict(list)
            for path, text in docs:
                record = json.loads(
                    path.with_suffix(".json").read_text(encoding="utf-8")
                )
                for sec in record.get("sections", []):
                    by_name[sec["name"]].append(text[sec["start"] : sec["end"]])
            for name, parts in by_name.items():
                print(f"  段落 {name:12s} token：{dist(count(parts))}")
            continue
        for path, text in docs:
            starts = []
            offset = 0
            for line in text.split("\n"):
                if heading.search(line):
                    starts.append(offset)
                offset += len(line) + 1
            name = path.name
            if not starts:
                print(f"  {name}：沒有符合樣式的標題行")
                continue
            bounds = starts + [len(text)]
            parts = [text[a:b] for a, b in itertools.pairwise(bounds)]
            tok = count(parts)
            print(
                f"  {name}：標題行 {len(starts)} 行；第一個標題之前 {starts[0]} 字元"
                f"（占 {starts[0] / len(text):.1%}）"
            )
            print(f"    條文長度（字元）：{dist([len(p) for p in parts])}")
            print(f"    條文長度（token）：{dist(tok)}")
            for limit in (128, 256, 384, 512):
                over = sum(1 for n in tok if n > limit)
                print(f"    超過 {limit} token 的條文：{over}／{len(tok)}")


if __name__ == "__main__":
    main()
