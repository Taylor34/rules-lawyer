"""T16 本機 LLM 實測：不同 num_ctx 下的 prompt 處理速度、生成速度與 VRAM。

對 Ollama 的 HTTP API 發請求（只用標準函式庫），每個 num_ctx 各跑一輪：

1. 先卸載模型（keep_alive=0），讓這一輪的載入用到指定的 num_ctx。
2. 送一段長度約為 num_ctx × fill 的假文本，`raw=True` 不套 chat template，
   `num_predict` 固定，temperature 0，所以每輪生成的 token 數相同。
3. 記錄 API 回傳的 prompt_eval_count／prompt_eval_duration、eval_count／eval_duration、
   load_duration，`/api/ps` 的 size／size_vram（size_vram 等於 size 才是 100% GPU），
   以及 nvidia-smi 的整卡已用量。

同一個 num_ctx 會重複 `--repeat` 次；第 2 次起模型已載入，每次的前綴不同，
避免 Ollama 重用上一次的 prompt cache。

假文本是腳本內自己撰寫的句子，不讀語料。

執行（需要 Ollama 服務在 127.0.0.1:11434，且已 `ollama pull qwen3:8b`）：
    uv run python experiments/2026-11-19-local-inference/measure_llm.py --out <json>
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

# 自己撰寫的假句子，與任何規則書無關。
FAKE_SENTENCES = [
    "The quick courier crossed the muddy field before the evening bell rang twice.",
    "Each lantern on the old bridge was painted a different shade of green.",
    "A patient gardener counted seventeen snails beneath the broad cabbage leaves.",
    "When the river froze, the miller stored his grain in the empty chapel.",
    "Seven brass keys hung on a hook that nobody remembered installing.",
    "The cartographer argued that the northern hills were drawn one inch too wide.",
]
BLOCK = " ".join(FAKE_SENTENCES)


def api(base: str, path: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        base + path, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=900) as resp:
        return json.loads(resp.read())


def smi_used_mib() -> int | None:
    exe = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except OSError, subprocess.CalledProcessError:
        return None
    return int(out.strip().splitlines()[0])


def unload(base: str, model: str) -> None:
    api(base, "/api/generate", {"model": model, "keep_alive": 0})
    for _ in range(60):
        if not any(m["name"] == model for m in api(base, "/api/ps")["models"]):
            return
        time.sleep(0.5)
    raise RuntimeError("模型沒有在 30 秒內卸載")


def ps_record(base: str, model: str) -> dict:
    for m in api(base, "/api/ps")["models"]:
        if m["name"] == model:
            size, vram = m.get("size", 0), m.get("size_vram", 0)
            return {
                "ps_size_mib": round(size / 2**20),
                "ps_size_vram_mib": round(vram / 2**20),
                "ps_gpu_percent": round(100 * vram / size) if size else None,
                "ps_context_length": m.get("context_length"),
            }
    return {"ps": "not loaded"}


def generate(base, model, prompt, num_ctx, num_predict, keep_alive) -> dict:
    r = api(
        base,
        "/api/generate",
        {
            "model": model,
            "prompt": prompt,
            "raw": True,
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "num_ctx": num_ctx,
                "num_predict": num_predict,
                "temperature": 0,
                "seed": 0,
            },
        },
    )
    ns = 1e9
    return {
        "prompt_eval_count": r.get("prompt_eval_count"),
        "eval_count": r.get("eval_count"),
        "load_s": round(r.get("load_duration", 0) / ns, 3),
        "prompt_eval_s": round(r.get("prompt_eval_duration", 0) / ns, 3),
        "eval_s": round(r.get("eval_duration", 0) / ns, 3),
        "total_s": round(r.get("total_duration", 0) / ns, 3),
        "prompt_tok_per_s": round(
            r["prompt_eval_count"] / (r["prompt_eval_duration"] / ns), 1
        )
        if r.get("prompt_eval_duration")
        else None,
        "gen_tok_per_s": round(r["eval_count"] / (r["eval_duration"] / ns), 1)
        if r.get("eval_duration")
        else None,
        "done_reason": r.get("done_reason"),
    }


def make_prompt(n_blocks: int, tag: str) -> str:
    return f"[{tag}] " + " ".join([BLOCK] * n_blocks)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="結果 JSON 路徑")
    ap.add_argument("--base", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--ctx", default="4096,8192,16384,32768")
    ap.add_argument("--num-predict", type=int, default=256)
    ap.add_argument(
        "--fill", type=float, default=0.9, help="prompt 佔 num_ctx 的比例（上限）"
    )
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--keep-alive", default="10m", help="最後一輪的模型保留時間")
    ap.add_argument(
        "--no-unload",
        action="store_true",
        help="不先卸載，沿用已載入的模型（用來測已常駐時的速度）",
    )
    args = ap.parse_args()

    ctxs = [int(x) for x in args.ctx.split(",")]
    result: dict = {
        "model": args.model,
        "version": api(args.base, "/api/version")["version"],
        "num_predict": args.num_predict,
        "runs": [],
    }

    # 校正：一個 BLOCK 約多少 token（raw 模式不含 template）。
    if not args.no_unload:
        unload(args.base, args.model)
    one = generate(args.base, args.model, make_prompt(1, "c1"), 2048, 1, "10m")
    ten = generate(args.base, args.model, make_prompt(10, "c10"), 2048, 1, "10m")
    per_block = (ten["prompt_eval_count"] - one["prompt_eval_count"]) / 9
    overhead = one["prompt_eval_count"] - per_block
    result["tokens_per_block"] = round(per_block, 2)
    print(json.dumps({"tokens_per_block": per_block, "overhead": overhead}), flush=True)

    for num_ctx in ctxs:
        target = int(num_ctx * args.fill) - args.num_predict
        n_blocks = max(1, int((target - overhead) // per_block))
        if not args.no_unload:
            unload(args.base, args.model)
        smi_before = smi_used_mib()
        for i in range(args.repeat):
            row = {"num_ctx": num_ctx, "repeat": i + 1, "smi_before_mib": smi_before}
            row.update(
                generate(
                    args.base,
                    args.model,
                    make_prompt(n_blocks, f"r{num_ctx}-{i}-{time.time_ns()}"),
                    num_ctx,
                    args.num_predict,
                    args.keep_alive,
                )
            )
            row.update(ps_record(args.base, args.model))
            row["smi_loaded_mib"] = smi_used_mib()
            print(json.dumps(row), flush=True)
            result["runs"].append(row)

    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
