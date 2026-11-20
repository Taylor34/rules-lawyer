"""產生 bge-m3 sparse（lexical weights）的 golden：tests/golden/bge_m3_sparse.json。

只用官方套件 FlagEmbedding 的輸出，不 import rules_lawyer。golden 是 rules_lawyer 的驗收標準，
受測的程式不能參與產生答案（docs/plan.md 2.1）。

輸入沿用 tests/golden/cosine_topk.json 的 docs、queries（自己撰寫的假句子），模型、精度與
max_length 也照它的設定，讓 dense 與 sparse 兩份 golden 在同一個條件下產生。

用法（本機，需要 GPU）：

    HF_HUB_OFFLINE=1 uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0 \\
        python scripts/make_sparse_golden.py [--out PATH] [--force]

輸出檔已存在時不覆寫，除非加 --force；覆寫時先印出新舊分數與權重的最大差距，作為升級時的漂移紀錄。
"""

import argparse
import importlib.metadata
import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
DENSE_GOLDEN = REPO_ROOT / "tests" / "golden" / "cosine_topk.json"
DEFAULT_OUT = REPO_ROOT / "tests" / "golden" / "bge_m3_sparse.json"


def official_sparse(model, texts, max_length):
    """官方的 lexical weights，轉成 {token id 字串: 權重}，依 token id 排序，方便看 diff。"""
    out = model.encode(texts, max_length=max_length, return_sparse=True)
    weights = out["lexical_weights"]
    return [
        {str(k): float(v) for k, v in sorted(w.items(), key=lambda kv: int(kv[0]))}
        for w in weights
    ], weights


def max_weight_diff(old, new):
    """兩組 sparse 權重的最大差距，缺少的 token 視為 0。"""
    diff = 0.0
    for a, b in zip(old, new, strict=True):
        for key in a.keys() | b.keys():
            diff = max(diff, abs(a.get(key, 0.0) - b.get(key, 0.0)))
    return diff


def main() -> int:
    parser = argparse.ArgumentParser(description="產生 bge-m3 sparse golden")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="輸出路徑")
    parser.add_argument("--force", action="store_true", help="輸出檔已存在時覆寫")
    args = parser.parse_args()

    if args.out.exists() and not args.force:
        print(f"錯誤：{args.out} 已存在；要覆寫請加 --force", file=sys.stderr)
        return 1

    from FlagEmbedding import BGEM3FlagModel
    from huggingface_hub import snapshot_download

    dense = json.loads(DENSE_GOLDEN.read_text(encoding="utf-8"))
    package = f"FlagEmbedding=={importlib.metadata.version('FlagEmbedding')}"
    if package != dense["package"]:
        print(
            f"錯誤：安裝的是 {package}，dense golden 是 {dense['package']}；"
            "兩份 golden 要用同一版產生",
            file=sys.stderr,
        )
        return 1

    # 先解析出本機快取的 snapshot，從那個目錄載入，記下的 revision 才確定是實際用到的權重
    model_dir = Path(snapshot_download(dense["model"]))
    model = BGEM3FlagModel(str(model_dir), use_fp16=dense["use_fp16"])

    doc_weights, doc_raw = official_sparse(model, dense["docs"], dense["max_length"])
    query_weights, query_raw = official_sparse(
        model, dense["queries"], dense["max_length"]
    )
    scores = np.asarray(
        model.compute_lexical_matching_score(query_raw, doc_raw), dtype=np.float64
    )

    token_ids = sorted({int(k) for w in doc_weights + query_weights for k in w})
    tokens = dict(
        zip(
            map(str, token_ids),
            model.tokenizer.convert_ids_to_tokens(token_ids),
            strict=True,
        )
    )

    golden = {
        "model": dense["model"],
        "model_revision": model_dir.name,
        "package": package,
        "torch": importlib.metadata.version("torch"),
        "transformers": importlib.metadata.version("transformers"),
        "use_fp16": dense["use_fp16"],
        "max_length": dense["max_length"],
        "atol": dense["atol"],
        "inputs_from": DENSE_GOLDEN.relative_to(REPO_ROOT).as_posix(),
        "docs": dense["docs"],
        "queries": dense["queries"],
        "doc_weights": doc_weights,
        "query_weights": query_weights,
        "tokens": tokens,
        "scores": scores.tolist(),
    }

    if args.out.exists():
        old = json.loads(args.out.read_text(encoding="utf-8"))
        print("與既有 golden 的差距（覆寫前）：")
        print(f"  分數最大差距：{np.abs(np.array(old['scores']) - scores).max():.2e}")
        print(
            f"  文件權重最大差距：{max_weight_diff(old['doc_weights'], doc_weights):.2e}"
        )
        print(
            f"  查詢權重最大差距：{max_weight_diff(old['query_weights'], query_weights):.2e}"
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(golden, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    nnz = [len(w) for w in doc_weights]
    print(
        f"已寫入 {args.out}（文件 {len(doc_weights)} 段、查詢 {len(query_weights)} 句，文件 token 數 {nnz}）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
