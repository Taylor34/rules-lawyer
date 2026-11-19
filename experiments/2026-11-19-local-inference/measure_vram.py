"""T16 VRAM 實測：bge-m3 在不同 max_length 與 batch 下的用量，以及 reranker、兩者同時載入。

輸入是腳本內自己撰寫的假英文句子，重複串接到超過 max_length，再由 tokenizer 截斷，
所以每筆輸入的 token 數都等於 max_length（最壞情況）。不讀語料。

量測方式（每個組合各自重設峰值統計）：
- torch 峰值 allocated／reserved：`torch.cuda.max_memory_allocated`／`max_memory_reserved`，
  只算這個程序經 PyTorch 配置的記憶體，不含 CUDA context。
- 程序增量：`torch.cuda.mem_get_info` 算出的「整張卡已用」減去 CUDA context 建立後的已用量，
  包含 PyTorch 快取但不含 CUDA context；context 另外由執行前後的 nvidia-smi 換算。
  WSL 的 nvidia-smi 看不到個別程序，所以用整張卡的差值；Windows 桌面的用量會浮動，誤差約數十 MiB。

執行（需另外安裝，不屬於專案依賴）：
    uv run --python 3.14 --with FlagEmbedding==1.4.2 --with torch==2.15.0 \
        python experiments/2026-11-19-local-inference/measure_vram.py --out <json>
"""

from __future__ import annotations

import argparse
import gc
import json
import platform
import time
from pathlib import Path

import torch

MIB = 1024 * 1024

# 自己撰寫的假句子，與任何規則書無關。
FAKE_SENTENCES = [
    "The quick courier crossed the muddy field before the evening bell rang twice.",
    "Each lantern on the old bridge was painted a different shade of green.",
    "A patient gardener counted seventeen snails beneath the broad cabbage leaves.",
    "When the river froze, the miller stored his grain in the empty chapel.",
    "Seven brass keys hung on a hook that nobody remembered installing.",
    "The cartographer argued that the northern hills were drawn one inch too wide.",
]


def card_used_mib() -> float:
    free, total = torch.cuda.mem_get_info()
    return (total - free) / MIB


def make_inputs(n: int, offset: int = 0) -> list[str]:
    """產生 n 筆長文本；每筆起點不同，避免完全相同的輸入。"""
    texts = []
    for i in range(n):
        k = (i + offset) % len(FAKE_SENTENCES)
        sents = FAKE_SENTENCES[k:] + FAKE_SENTENCES[:k]
        # 約 15 token／句，重複到遠超過 8192 token，交給 max_length 截斷。
        texts.append(" ".join(sents * 120))
    return texts


def reset_peak() -> None:
    gc.collect()
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()


def peak_record(base_used: float) -> dict:
    torch.cuda.synchronize()
    return {
        "peak_allocated_mib": round(torch.cuda.max_memory_allocated() / MIB),
        "peak_reserved_mib": round(torch.cuda.max_memory_reserved() / MIB),
        "process_total_mib": round(card_used_mib() - base_used),
    }


def measure_bge_m3(model, base_used: float, max_lengths, batches) -> list[dict]:
    rows = []
    for max_length in max_lengths:
        for batch in batches:
            reset_peak()
            texts = make_inputs(batch)  # 剛好一個 batch
            row = {"max_length": max_length, "batch": batch}
            t0 = time.perf_counter()
            try:
                out = model.encode(
                    texts,
                    batch_size=batch,
                    max_length=max_length,
                    return_dense=True,
                    return_sparse=True,
                    return_colbert_vecs=False,
                )
                row.update(peak_record(base_used))
                row["seconds"] = round(time.perf_counter() - t0, 3)
                row["dense_shape"] = list(out["dense_vecs"].shape)
                row["status"] = "ok"
            except torch.OutOfMemoryError:
                row.update(peak_record(base_used))
                row["status"] = "OOM"
            print(json.dumps(row), flush=True)
            rows.append(row)
            del texts
    reset_peak()
    return rows


def measure_reranker(reranker, base_used: float, max_length: int, batch: int) -> dict:
    reset_peak()
    q = "Which lantern on the bridge was painted green?"
    pairs = [[q, t] for t in make_inputs(batch, offset=1)]
    t0 = time.perf_counter()
    reranker.compute_score(pairs, batch_size=batch, max_length=max_length)
    row = {"max_length": max_length, "batch": batch, **peak_record(base_used)}
    row["seconds"] = round(time.perf_counter() - t0, 3)
    print(json.dumps({"reranker": row}), flush=True)
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="結果 JSON 路徑")
    ap.add_argument("--max-lengths", default="512,2048,8192")
    ap.add_argument("--batches", default="1,8,32")
    ap.add_argument("--rerank-max-length", type=int, default=1024)
    ap.add_argument("--rerank-batch", type=int, default=16)
    ap.add_argument(
        "--hold",
        type=float,
        default=0,
        help="量完後讓兩個模型常駐的秒數，供同時載入 LLM 時量測",
    )
    args = ap.parse_args()

    from importlib.metadata import version

    import transformers
    from FlagEmbedding import BGEM3FlagModel, FlagReranker

    max_lengths = [int(x) for x in args.max_lengths.split(",")]
    batches = [int(x) for x in args.batches.split(",")]

    torch.cuda.init()
    torch.zeros(1, device="cuda")  # 建立 CUDA context
    ctx_used = card_used_mib()
    result: dict = {
        "env": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
            "transformers": transformers.__version__,
            "FlagEmbedding": version("FlagEmbedding"),
            "gpu": torch.cuda.get_device_name(0),
            "card_total_mib": round(torch.cuda.mem_get_info()[1] / MIB),
        }
    }
    # 程序啟動前的用量無法在 import torch 前取得，改以「CUDA context 建立後」為基準，
    # 另外記下 context 建立後整張卡的已用量，供 README 換算。
    result["card_used_after_context_mib"] = round(ctx_used)
    base_used = ctx_used

    m3 = BGEM3FlagModel("BAAI/bge-m3", use_fp16=True, devices=["cuda:0"])
    # FlagEmbedding 會延遲把模型搬上 GPU，先跑一筆短輸入讓權重就位。
    m3.encode(["warm up"], batch_size=1, max_length=16)
    reset_peak()
    result["bge_m3_weights"] = {
        "allocated_mib": round(torch.cuda.memory_allocated() / MIB),
        "process_total_mib": round(card_used_mib() - base_used),
    }
    print(json.dumps({"bge_m3_weights": result["bge_m3_weights"]}), flush=True)
    # 確認假文本夠長：截斷前的 token 數要超過最大的 max_length。
    result["input_tokens_untruncated"] = len(
        m3.tokenizer(make_inputs(1)[0])["input_ids"]
    )
    print(
        json.dumps({"input_tokens_untruncated": result["input_tokens_untruncated"]}),
        flush=True,
    )
    result["bge_m3"] = measure_bge_m3(m3, base_used, max_lengths, batches)

    rr = FlagReranker("BAAI/bge-reranker-v2-m3", use_fp16=True, devices=["cuda:0"])
    rr.compute_score([["warm", "up"]], batch_size=1, max_length=16)
    reset_peak()
    result["both_weights"] = {
        "allocated_mib": round(torch.cuda.memory_allocated() / MIB),
        "process_total_mib": round(card_used_mib() - base_used),
    }
    print(json.dumps({"both_weights": result["both_weights"]}), flush=True)
    result["reranker"] = measure_reranker(
        rr, base_used, args.rerank_max_length, args.rerank_batch
    )

    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    if args.hold > 0:
        print(f"holding {args.hold}s, card used {card_used_mib():.0f} MiB", flush=True)
        time.sleep(args.hold)


if __name__ == "__main__":
    main()
