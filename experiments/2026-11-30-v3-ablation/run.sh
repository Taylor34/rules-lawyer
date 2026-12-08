#!/usr/bin/env bash
# T39a：v3 消融實驗（dev）的重現指令。在 repo 根目錄執行：
#
#   bash experiments/2026-11-30-v3-ablation/run.sh index    # 建 A1、A2、A3 的索引（GPU，一組約 2 分鐘）
#   bash experiments/2026-11-30-v3-ablation/run.sh score    # 17 個設定各跑一次 score（GPU、pgvector）
#   bash experiments/2026-11-30-v3-ablation/run.sh compare  # 22 組配對比較
#   bash experiments/2026-11-30-v3-ablation/run.sh all      # 依序做上面三步
#
# 也可以在 score 後面接設定代號只跑那幾個，例如 `run.sh score C8 R0`。
# 輸出都在 data/runs/v3/（不進版控）。設定、參數與代號的意思見同目錄的 README.md。
# 換評測集版本重跑時，用環境變數 OUT 指定另一個輸出目錄（例如 OUT=data/runs/v3-1.0.0），
# 不要蓋掉原本的輸出；DATASET 也可以用環境變數換。兩者沒給時和原本相同。
# 前提：文字層在 data/w40k/text、pgvector 在執行且 .env 有連線設定、
# chunks_s1_256 已有 edition 欄位（scripts/build_vector_index.py --chunker s1 --set-editions）。
set -euo pipefail

DATASET=${DATASET:-eval/dataset/w40k.toml}
OUT=${OUT:-data/runs/v3}
R=scripts.experiment_retrievers

# 代號 → 輸出檔名（不含 .json）、進入點、--retriever-params
# 參數照 experiments/2026-11-26-v3/README.md 第 2、3 節：RRF k 60、兩路各取 100 筆、rerank 候選 100 筆
H='"rrf_k": 60, "depth": 100'
declare -A NAME ENTRY PARAMS
add() { NAME[$1]=$2; ENTRY[$1]=$3; PARAMS[$1]=$4; }
add C1 c1-dense          dense  '{"chunker": "s1"}'
add C2 c2-hybrid         hybrid "{\"chunker\": \"s1\", \"lexical\": \"bm25\", $H}"
add C3 c3-dense-rr       rerank '{"chunker": "s1", "upstream": "dense", "candidates": 100}'
add C4 c4-dense-vf       dense  '{"chunker": "s1", "version_filter": true}'
add C5 c5-hybrid-rr      rerank "{\"chunker\": \"s1\", \"upstream\": \"hybrid\", \"lexical\": \"bm25\", $H, \"candidates\": 100}"
add C6 c6-hybrid-vf      hybrid "{\"chunker\": \"s1\", \"lexical\": \"bm25\", $H, \"version_filter\": true}"
add C7 c7-dense-rr-vf    rerank '{"chunker": "s1", "upstream": "dense", "candidates": 100, "version_filter": true}'
add C8 c8-hybrid-rr-vf   rerank "{\"chunker\": \"s1\", \"upstream\": \"hybrid\", \"lexical\": \"bm25\", $H, \"candidates\": 100, \"version_filter\": true}"
add A1 a1-noprefix       rerank "{\"chunker\": \"s1_noprefix\", \"upstream\": \"hybrid\", \"lexical\": \"bm25\", $H, \"candidates\": 100, \"version_filter\": true}"
add A2 a2-noheading      rerank "{\"chunker\": \"s1_noheading\", \"upstream\": \"hybrid\", \"lexical\": \"bm25\", $H, \"candidates\": 100, \"version_filter\": true}"
add A3 a3-merge          rerank "{\"chunker\": \"s1_merge\", \"upstream\": \"hybrid\", \"lexical\": \"bm25\", $H, \"candidates\": 100, \"version_filter\": true}"
add A4 a4-sparse-leg     rerank "{\"chunker\": \"s1\", \"upstream\": \"hybrid\", \"lexical\": \"sparse\", $H, \"candidates\": 100, \"version_filter\": true}"
add B1 b1-noprefix-norr  hybrid "{\"chunker\": \"s1_noprefix\", \"lexical\": \"bm25\", $H, \"version_filter\": true}"
add B2 b2-noheading-norr hybrid "{\"chunker\": \"s1_noheading\", \"lexical\": \"bm25\", $H, \"version_filter\": true}"
add B3 b3-merge-norr     hybrid "{\"chunker\": \"s1_merge\", \"lexical\": \"bm25\", $H, \"version_filter\": true}"
add B4 b4-sparse-leg-norr hybrid "{\"chunker\": \"s1\", \"lexical\": \"sparse\", $H, \"version_filter\": true}"
add R0 s1-bm25           bm25   '{"chunker": "s1"}'
ORDER=(R0 C1 C2 C3 C4 C5 C6 C7 C8 A1 A2 A3 A4 B1 B2 B3 B4)

# T32 第 6 節的 22 組配對比較（A 對 B）
PAIRS=(
  "C2 C1" "C3 C1" "C4 C1" "C8 C7" "C8 C6" "C8 C5"
  "C8 C1" "C5 C3" "C6 C4" "C5 C2" "C7 C4" "C6 C2" "C7 C3"
  "A1 C8" "A2 C8" "A3 C8" "A4 C8" "B1 C6" "B2 C6" "B3 C6" "B4 C6" "C1 R0"
)

do_index() {
  mkdir -p "$OUT/index"
  for c in s1_noprefix s1_noheading s1_merge; do
    uv run --group model python scripts/build_vector_index.py --chunker "$c" \
      --out "$OUT/index/chunks_${c}_256.json"
  done
}

do_score() {
  local codes=("$@")
  [ ${#codes[@]} -eq 0 ] && codes=("${ORDER[@]}")
  mkdir -p "$OUT/trace"
  for code in "${codes[@]}"; do
    local name=${NAME[$code]}
    echo "== $code $name" >&2
    rm -f "$OUT/trace/$name.jsonl"
    # 追蹤紀錄（兩路名次、rerank 耗時與截斷數）寫在 trace/，不進評分輸出
    RULES_LAWYER_TRACE="$OUT/trace/$name.jsonl" \
      uv run --group model python -m eval.harness score "$DATASET" \
      --retriever "$R:${ENTRY[$code]}" --retriever-params "${PARAMS[$code]}" \
      --out "$OUT/$name.json"
  done
}

do_compare() {
  mkdir -p "$OUT/compare"
  for pair in "${PAIRS[@]}"; do
    set -- $pair
    local a=${NAME[$1]} b=${NAME[$2]}
    uv run python -m eval.harness compare "$OUT/$a.json" "$OUT/$b.json" \
      --token-budget 1024 > "$OUT/compare/${a}_vs_${b}.json"
  done
}

step=${1:-all}
shift || true
case "$step" in
  index) do_index ;;
  score) do_score "$@" ;;
  compare) do_compare ;;
  all) do_index; do_score; do_compare ;;
  *) echo "用法：$0 index|score [代號…]|compare|all" >&2; exit 2 ;;
esac
