#!/usr/bin/env bash
# s1 的 BM25、dense、sparse 用新版 sanity（chunk 自我檢索）在 dev 各跑一次。
# 在 repo 根目錄執行：bash experiments/2026-11-30-sanity-self-retrieval/run.sh
# 前提：文字層在 data/w40k/text、pgvector 有 rules_lawyer.chunks_s1_256（dense、sparse 用）、GPU 可用。
# 輸出寫到 data/runs/sanity-self-retrieval/（不進版控）；結束碼另存成 .exit。
set -u
D=eval/dataset/w40k.toml
R=scripts.experiment_retrievers
O=data/runs/sanity-self-retrieval
mkdir -p "$O"
for fn in bm25 dense sparse; do
  uv run --group model python -m eval.harness sanity "$D" \
      --retriever "$R:$fn" --retriever-params '{"chunker": "s1"}' \
      --text-layers scripts.text_layers:provider \
      --chunks "$R:chunks" --chunks-params '{"chunker": "s1"}' \
      --out "$O/s1-$fn.json" 2> "$O/s1-$fn.stderr"
  echo $? > "$O/s1-$fn.exit"
  echo "== s1-$fn 結束碼 $(cat "$O/s1-$fn.exit")"
  grep -E '健全性檢查|段落級|沒命中' "$O/s1-$fn.stderr"
done
