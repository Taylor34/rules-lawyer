#!/usr/bin/env bash
# T43a：標題直查與順著條號展開在 dev 上的量測。在 repo 根目錄執行：
#
#   bash experiments/2026-12-02-rules-vs-datasheet/run.sh score     # 四個設定各跑一次 score（GPU、pgvector）
#   bash experiments/2026-12-02-rules-vs-datasheet/run.sh compare   # 各設定對 C8 基準的配對比較
#   bash experiments/2026-12-02-rules-vs-datasheet/run.sh all       # 依序做上面兩步
#
# 也可以在 score 後面接設定代號只跑那幾個，例如 `run.sh score H`。
# 輸出在 data/runs/t43a/（不進版控）。C8 基準是 data/runs/v3-1.0.0/c8-hybrid-rr-vf.json，
# 沒有時照 experiments/2026-12-01-v3-ablation-1.0.0/README.md 第 16 節重跑（只跑 C8 就好）：
#   OUT=data/runs/v3-1.0.0 bash experiments/2026-11-30-v3-ablation/run.sh score C8
# 前提和 v3 消融相同：文字層在 data/w40k/text、pgvector 在執行、chunks_s1_256 已建好、GPU 可用。
set -euo pipefail

DATASET=${DATASET:-eval/dataset/w40k.toml}
OUT=${OUT:-data/runs/t43a}
BASE=${BASE:-data/runs/v3-1.0.0/c8-hybrid-rr-vf.json}
R=scripts.experiment_retrievers

# C8 的參數（experiments/2026-11-30-v3-ablation/run.sh），只多兩個開關
C8='"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true'
declare -A NAME PARAMS
add() { NAME[$1]=$2; PARAMS[$1]=$3; }
add OFF  off        "{$C8, \"heading_lookup\": false, \"reference_expansion\": false}"
add H    heading    "{$C8, \"heading_lookup\": true, \"reference_expansion\": false}"
add X    reference  "{$C8, \"heading_lookup\": false, \"reference_expansion\": true}"
add HX   both       "{$C8, \"heading_lookup\": true, \"reference_expansion\": true}"
ORDER=(OFF H X HX)

do_score() {
  local codes=("$@")
  [ ${#codes[@]} -eq 0 ] && codes=("${ORDER[@]}")
  mkdir -p "$OUT/trace"
  for code in "${codes[@]}"; do
    local name=${NAME[$code]}
    echo "== $code $name" >&2
    rm -f "$OUT/trace/$name.jsonl"
    RULES_LAWYER_TRACE="$OUT/trace/$name.jsonl" \
      uv run --group model python -m eval.harness score "$DATASET" \
      --retriever "$R:rerank" --retriever-params "${PARAMS[$code]}" \
      --out "$OUT/$name.json"
  done
}

do_compare() {
  mkdir -p "$OUT/compare"
  for code in "${ORDER[@]}"; do
    local name=${NAME[$code]}
    for budget in 1024; do
      uv run python -m eval.harness compare "$OUT/$name.json" "$BASE" \
        --token-budget "$budget" > "$OUT/compare/${name}_vs_c8.json"
    done
  done
}

step=${1:-all}
shift || true
case "$step" in
  score) do_score "$@" ;;
  compare) do_compare ;;
  all) do_score; do_compare ;;
  *) echo "用法：$0 score [代號…]|compare|all" >&2; exit 2 ;;
esac
