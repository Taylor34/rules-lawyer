"""建 T30a 的向量索引：把一組 chunk 的 bge-m3 dense 與 sparse 向量寫進 pgvector，一組 chunk 一張表。

用法與參數見 scripts/README.md 的「build_vector_index.py」一節。在 repo 根目錄執行：

    uv run --group model python scripts/build_vector_index.py --chunker s1
    uv run --group model python scripts/build_vector_index.py --chunker f2 --limit 99
    uv run --group model python scripts/build_vector_index.py --chunker s1_merge
    uv run python scripts/build_vector_index.py --chunker s1 --set-editions

- 切塊、token 的算法、embedding 的設定都和 `scripts/experiment_retrievers.py` 共用同一份程式，
  檢索時（`dense`、`sparse`）用的就是這裡建的表：`rules_lawyer.chunks_<chunker>_<limit>`。
- 表用 T28 的 `PgVectorIndex.build`：在一個 transaction 裡 DROP 再 CREATE，重跑會得到同樣的表。
  建完在表的 COMMENT 寫入切塊器、上限、chunk 數、chunk 集合的雜湊與 embedding 設定，檢索時比對。
- 有任何 chunk 被 embedding 截斷時（控制變因 10 要求是 0）不寫入資料庫，以結束碼 1 結束。
- 版本過濾（T36）：建表時把每個 chunk 所屬文件的版次寫進 `edition` 欄位，版次來自文字層紀錄的
  `edition`。T36 之前建的表沒有這個欄位，用 `--set-editions` 補：只補欄位，不重算向量、不需要 GPU。
- 輸出只有統計數字與雜湊，不含語料原文；表裡也不存 chunk 的文字。
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from scripts import experiment_retrievers as er  # noqa: E402

# 一次交給 embedder 的 chunk 數：只用來印進度、控制記憶體，不影響結果（batch 由 EMBEDDING 決定）
ENCODE_SLICE = 4096

EXIT_OK = 0
EXIT_TRUNCATED = 1
EXIT_USAGE = 2
EXIT_FAILED = 3


def nearest_rank(values: Sequence[int], q: float) -> int:
    """與 experiments/2026-11-24-chunking/probe_text_layers.py 相同：排序後取第 int(q·n) 個。"""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def token_stats(chunks: er.ChunkSet) -> dict[str, Any]:
    tokens = [c.tokens for c in chunks.chunks]
    if not tokens:
        return {"mean": None, "median": None, "p90": None, "max": None}
    return {
        "mean": round(statistics.mean(tokens), 2),
        "median": statistics.median(tokens),
        "p90": nearest_rank(tokens, 0.9),
        "max": max(tokens),
    }


def encode_all(embedder: Any, texts: Sequence[str]) -> tuple[np.ndarray, list, int]:
    """全部文字的 dense、sparse 與被截斷的段數，依輸入順序。"""
    dense_parts: list[np.ndarray] = []
    sparse: list = []
    truncated = 0
    for lo in range(0, len(texts), ENCODE_SLICE):
        piece = texts[lo : lo + ENCODE_SLICE]
        result = embedder.encode(piece)
        dense_parts.append(np.asarray(result.dense, dtype=np.float32))
        sparse.extend(result.sparse)
        truncated += len(result.truncated)
        print(
            f"  embedding {min(lo + ENCODE_SLICE, len(texts))}/{len(texts)}",
            file=sys.stderr,
            flush=True,
        )
    dense = np.concatenate(dense_parts) if dense_parts else np.zeros((0, 0))
    return dense, sparse, truncated


def build(chunker: str, limit: int) -> tuple[int, dict[str, Any]]:
    """切塊、embedding、寫入 pgvector。回傳（結束碼、統計）。"""
    started = time.perf_counter()
    chunks = er.chunk_set(chunker, limit)
    name = er.table_name(chunker, limit)
    report: dict[str, Any] = {
        "table": f"{er.DEFAULT_SCHEMA}.{name}",
        "chunker": chunker,
        "limit": limit,
        "chunks": len(chunks.chunks),
        "chunk_set_sha256": chunks.sha256,
        "over_limit": chunks.over_limit,
        "tokens": token_stats(chunks),
        "text_layers_digest": er.text_layers_digest(),
        "embedding": {
            "model": er.EMBEDDING.model_name,
            "max_length": er.EMBEDDING.max_length,
            "batch_size": er.EMBEDDING.batch_size,
            "use_fp16": er.EMBEDDING.use_fp16,
        },
    }
    dense, sparse, truncated = encode_all(
        er.embedder(), [c.text for c in chunks.chunks]
    )
    report["truncated"] = truncated
    if truncated:
        report["written"] = False
        return EXIT_TRUNCATED, report
    index = er.open_index(name)
    index.build(chunks.chunks, dense=dense, sparse=sparse, edition_of=er.edition_of())
    er.write_index_meta(index, er.index_meta(chunks))
    report["written"] = True
    report["editions"] = edition_report(index)
    report["current_edition"] = er.current_edition()
    report["seconds"] = round(time.perf_counter() - started, 1)
    return EXIT_OK, report


def edition_report(index: Any) -> dict[str, dict[str, int]]:
    """每個版次的文件數與 chunk 數；還沒有版次的 chunk 歸在「（沒有版次）」。"""
    return {
        "（沒有版次）" if edition is None else edition: counts
        for edition, counts in index.editions().items()
    }


def set_editions(chunker: str, limit: int) -> dict[str, Any]:
    """替已經建好的表補上版次，不重算向量。表不存在、設定對不上或對照表缺文件時丟出例外。"""
    name = er.table_name(chunker, limit)
    index = er.open_index(name)
    er.check_index(index, chunker, limit)
    written = index.set_editions(er.edition_of())
    return {
        "table": f"{er.DEFAULT_SCHEMA}.{name}",
        "chunker": chunker,
        "limit": limit,
        "chunks": written,
        "editions": edition_report(index),
        "current_edition": er.current_edition(),
    }


def print_editions(report: dict[str, Any]) -> None:
    """印出每個版次的文件數與 chunk 數，以及版本過濾開啟時留下與排除的文件數。"""
    editions = report["editions"]
    for edition in sorted(editions):
        counts = editions[edition]
        print(f"版次 {edition}：{counts['docs']} 份文件、{counts['chunks']} 個 chunk")
    current = report["current_edition"]
    if current is not None:
        kept = editions.get(current, {"docs": 0})["docs"]
        excluded = sum(c["docs"] for e, c in editions.items() if e != current)
        print(f"現行版 {current}：留下 {kept} 份文件，排除 {excluded} 份")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python scripts/build_vector_index.py",
        description="把一組 chunk 的 bge-m3 dense、sparse 向量寫進 pgvector（一組 chunk 一張表）。",
    )
    parser.add_argument(
        "--chunker",
        choices=er.CHUNKERS,
        required=True,
        help="s1（切塊器 B）、f2（切塊器 A），或 S1 的消融選項 s1_noprefix、s1_noheading、s1_merge",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=er.DEFAULT_LIMIT,
        help=f"chunk 的 token 上限，含前綴（預設 {er.DEFAULT_LIMIT}）",
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="另外把統計寫成 JSON 檔（不含語料原文）"
    )
    parser.add_argument(
        "--set-editions",
        action="store_true",
        help="不重建：替已經建好的表補上 edition 欄位（版本過濾用），不重算向量、不需要 GPU",
    )
    args = parser.parse_args(argv)
    try:
        er.check_params(args.chunker, args.limit)
    except ValueError as error:
        print(f"參數錯誤：{error}", file=sys.stderr)
        return EXIT_USAGE

    if args.set_editions:
        try:
            report = set_editions(args.chunker, args.limit)
        except (RuntimeError, ValueError) as error:
            print(f"沒有補上版次：{error}", file=sys.stderr)
            return EXIT_FAILED
        print(f"表：{report['table']}")
        print(f"已補上版次（沒有重算向量）：{report['chunks']} 個 chunk")
        print_editions(report)
        write_report(args.out, report)
        return EXIT_OK

    code, report = build(args.chunker, args.limit)
    print(f"表：{report['table']}")
    print(f"切塊器 {report['chunker']}，上限 {report['limit']}")
    print(f"chunk 數：{report['chunks']}")
    print(f"chunk 集合的雜湊：{report['chunk_set_sha256']}")
    print(f"超過上限的塊數：{report['over_limit']}")
    t = report["tokens"]
    print(
        f"token 數：平均 {t['mean']}、中位數 {t['median']}、p90 {t['p90']}、最大 {t['max']}"
    )
    print(f"文字層的總雜湊：{report['text_layers_digest']}")
    print(f"embedding 被截斷的 chunk 數：{report['truncated']}")
    if code == EXIT_TRUNCATED:
        print("有 chunk 被截斷，沒有寫入資料庫", file=sys.stderr)
    else:
        print_editions(report)
        print(f"已寫入，耗時 {report['seconds']} 秒")
    write_report(args.out, report)
    return code


def write_report(path: Path | None, report: dict[str, Any]) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    sys.exit(main())
