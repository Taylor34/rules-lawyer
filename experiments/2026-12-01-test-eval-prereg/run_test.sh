#!/usr/bin/env bash
# T43：test 的唯一一次執行。規則見同目錄的 README.md；這支腳本只執行，不評分。
#
#   bash experiments/2026-12-01-test-eval-prereg/run_test.sh --dry-run   # 只印出會做什麼，不執行、不花錢
#   bash experiments/2026-12-01-test-eval-prereg/run_test.sh             # 執行（由 Taylor 啟動）
#
# 會做的事，依序：
#   0. 執行前檢查（git、評測集、pgvector、Ollama、key 檔在不在）
#   1. 雲端閉卷 e2e 的確認：Sonnet 5.5 在示範評測集（假資料，dev 4 題）上跑一次。會花錢，約 0.04 美元
#   2. test：檢索四組（R1 到 R4，不花錢）→ 本機兩組（G3、G4，不花錢）→ 雲端四組（G2、G5、G6、G1，會花錢，約 1.2 美元）
#
# 失敗時的規則（README 第 9 節第 2 項）：
#   - 任何一步失敗就停。已經完成的組別不會重跑：重新執行腳本時會跳過輸出檔已經存在的組別。
#   - 作答的組別有題目失敗（輸出檔裡 error 不是空的）時，那一組只能重跑一次：
#     第一次失敗的輸出改名成 *.attempt1.json 保留，重新執行腳本會重跑那一組；
#     第二次仍有題目失敗就照樣保留，那些題目記成作答失敗。
#   - 回答內容不滿意不算失敗，不得重跑。
#
# key 只放在會花錢的那幾個指令前面（repo 根目錄 CLAUDE.md「雲端 API」），不會印出來。
set -euo pipefail

DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

DATASET=eval/dataset/w40k.toml
EXPECTED_SHA=3996f4d37eafbdb0af04bf21a0bfb8f565c442add9df0d04c394ad21aec1b585
OUT=data/runs/test
LOG=$OUT/run.log
KEY_FILE=$HOME/.config/rules-lawyer/anthropic.key
SMOKE_DATASET=tests/eval_harness/fixtures/example.toml
SMOKE_DIR=data/runs/test-smoke
R=scripts.experiment_retrievers
C8='{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}'
C7='{"chunker": "s1", "upstream": "dense", "candidates": 100, "version_filter": true}'
# 單價（美元／百萬 token）：2026-12-01 查證自 https://platform.claude.com/docs/en/about-claude/pricing
OPUS_IN=4; OPUS_OUT=20; SONNET_IN=2; SONNET_OUT=10
TEST_QUESTIONS=16

say() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG_TARGET" >&2; }

# 檢查作答輸出：題數要對；回傳 0 表示沒有失敗的題目，1 表示有。
check_answers() {
  python3 - "$1" "$2" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
results = data["results"]
expected = int(sys.argv[2])
errors = [r["id"] for r in results if r.get("error")]
empty = [r["id"] for r in results if not r.get("error") and not (r.get("answer") or "").strip()]
print(f"  題數 {len(results)}（預期 {expected}），失敗 {len(errors)}，沒有回答 {len(empty)}", file=sys.stderr)
if len(results) != expected:
    sys.exit(2)
sys.exit(1 if errors else 0)
PY
}

# run_step <代號> <輸出檔> <paid|free> <指令…>：輸出檔已經存在就跳過。
run_step() {
  local code=$1 out=$2 paid=$3
  shift 3
  if [ -e "$out" ]; then
    say "$code：輸出已經存在，跳過（$out）"
    return 0
  fi
  say "$code：$*"
  if [ "$DRY" = 1 ]; then
    return 0
  fi
  if [ "$paid" = paid ]; then
    ANTHROPIC_API_KEY="$(cat "$KEY_FILE")" "$@" 2>> "$LOG"
  else
    "$@" 2>> "$LOG"
  fi
}

# answer_step <代號> <輸出檔> <paid|free> <指令…>：作答的組別，跑完檢查有沒有失敗的題目。
answer_step() {
  local code=$1 out=$2
  if [ -e "$out" ]; then
    say "$code：輸出已經存在，跳過（$out）"
    return 0
  fi
  run_step "$@"
  [ "$DRY" = 1 ] && return 0
  local status=0
  check_answers "$out" "$TEST_QUESTIONS" 2>> "$LOG" || status=$?
  tail -1 "$LOG" >&2
  if [ "$status" = 2 ]; then
    say "$code：題數不對，停止。輸出留在 $out，不要刪除，先回報。"
    exit 1
  fi
  if [ "$status" = 1 ]; then
    if [ -e "${out%.json}.attempt1.json" ]; then
      say "$code：重跑之後仍有題目失敗。依規則保留這一份，那些題目記成作答失敗。"
    else
      mv "$out" "${out%.json}.attempt1.json"
      local report=${out%-answers.json}-e2e.json
      [ -e "$report" ] && mv "$report" "${report%.json}.attempt1.json"
      say "$code：有題目失敗。第一次的輸出改名保留；重新執行腳本會重跑這一組（只有這一次）。"
      exit 1
    fi
  fi
}

# ---------------------------------------------------------------- 0. 執行前檢查
if [ "$DRY" = 1 ]; then
  LOG_TARGET=/dev/null
else
  mkdir -p "$OUT"
  LOG_TARGET=$LOG
fi
say "===== run_test.sh 開始（dry-run=$DRY），commit $(git rev-parse --short HEAD)，分支 $(git branch --show-current)"

fail=0
check() { if eval "$2"; then say "  通過：$1"; else say "  不通過：$1"; fail=1; fi; }
check "在 develop 分支" '[ "$(git branch --show-current)" = develop ]'
check "工作目錄乾淨" '[ -z "$(git status --porcelain)" ]'
check "評測集的 sha256 和事前定案相同" '[ "$(sha256sum "$DATASET" | cut -d" " -f1)" = "$EXPECTED_SHA" ]'
check "pgvector 容器在執行" 'docker ps --format "{{.Names}} {{.Status}}" | grep -q "rules-lawyer-pgvector-1 Up"'
check "Ollama 有回應而且有 qwen3:8b" 'curl -s -m 5 http://127.0.0.1:11434/api/tags | grep -q "qwen3:8b"'
check "key 檔存在而且權限是 600" '[ -f "$KEY_FILE" ] && [ "$(stat -c %a "$KEY_FILE")" = 600 ]'
check "環境變數裡沒有 ANTHROPIC_API_KEY" '[ -z "${ANTHROPIC_API_KEY:-}" ]'
check "文字層在 data/w40k/text" '[ -d data/w40k/text/gw ] && [ -d data/w40k/text/wahapedia ]'
if [ "$fail" = 1 ]; then
  if [ "$DRY" = 1 ]; then
    say "執行前檢查不通過（dry-run：繼續列出會執行的指令）"
  else
    say "執行前檢查不通過，停止。沒有對 test 做任何事。"
    exit 1
  fi
fi

# ---------------------------------------------------------------- 1. 雲端閉卷 e2e 的確認（dev 的假資料，會花錢）
[ "$DRY" = 1 ] || mkdir -p "$SMOKE_DIR"
if [ -e "$SMOKE_DIR/answers.json" ]; then
  say "確認：已經做過，跳過"
else
  say "確認：Sonnet 5.5 閉卷 e2e 跑示範評測集（假資料，dev）"
  if [ "$DRY" = 0 ]; then
    ANTHROPIC_API_KEY="$(cat "$KEY_FILE")" uv run python -m eval.harness e2e "$SMOKE_DATASET" \
      --adapter anthropic --model claude-sonnet-5-5 --input-price $SONNET_IN --output-price $SONNET_OUT \
      --out "$SMOKE_DIR/answers.json" --report "$SMOKE_DIR/e2e.json" 2>> "$LOG"
    smoke_n=$(python3 -c "import json;print(len(json.load(open('$SMOKE_DIR/answers.json'))['results']))")
    if ! check_answers "$SMOKE_DIR/answers.json" "$smoke_n" 2>> "$LOG"; then
      tail -1 "$LOG" >&2
      say "確認沒有通過，停止。沒有對 test 做任何事。"
      exit 1
    fi
    tail -1 "$LOG" >&2
    say "確認通過，開始執行 test"
  fi
fi

# ---------------------------------------------------------------- 2. test
say "----- 檢索四組（不花錢）"
run_step R1 $OUT/s1-bm25.json free uv run python -m eval.harness score $DATASET --split test \
  --retriever $R:bm25 --retriever-params '{"chunker": "s1"}' --out $OUT/s1-bm25.json
run_step R2 $OUT/c1-dense.json free uv run --group model python -m eval.harness score $DATASET --split test \
  --retriever $R:dense --retriever-params '{"chunker": "s1"}' --out $OUT/c1-dense.json
run_step R3 $OUT/c8-hybrid-rr-vf.json free uv run --group model python -m eval.harness score $DATASET --split test \
  --retriever $R:rerank --retriever-params "$C8" --out $OUT/c8-hybrid-rr-vf.json
run_step R4 $OUT/c7-dense-rr-vf.json free uv run --group model python -m eval.harness score $DATASET --split test \
  --retriever $R:rerank --retriever-params "$C7" --out $OUT/c7-dense-rr-vf.json
if [ "$DRY" = 0 ] && [ ! -e $OUT/c7_vs_c8.json ]; then
  uv run python -m eval.harness compare $OUT/c7-dense-rr-vf.json $OUT/c8-hybrid-rr-vf.json --token-budget 1024 > $OUT/c7_vs_c8.json
fi

say "----- 本機兩組（不花錢）"
answer_step G3 $OUT/g3-answers.json free uv run python -m eval.harness e2e $DATASET --split test \
  --adapter ollama --input-price 0 --output-price 0 --out $OUT/g3-answers.json --report $OUT/g3-e2e.json
answer_step G4 $OUT/g4-answers.json free uv run --group model python -m eval.harness e2e $DATASET --split test \
  --adapter ollama --retriever $R:rerank --retriever-params "$C8" --top-k 5 --text-layers scripts.text_layers:provider \
  --input-price 0 --output-price 0 --out $OUT/g4-answers.json --report $OUT/g4-e2e.json

say "----- 雲端四組（會花錢）"
answer_step G2 $OUT/g2-answers.json paid uv run python -m eval.harness e2e $DATASET --split test \
  --adapter anthropic --model claude-sonnet-5-5 --input-price $SONNET_IN --output-price $SONNET_OUT \
  --out $OUT/g2-answers.json --report $OUT/g2-e2e.json
answer_step G5 $OUT/g5-answers.json paid uv run --group model python -m eval.harness e2e $DATASET --split test \
  --adapter anthropic --model claude-sonnet-5-5 --retriever $R:rerank --retriever-params "$C8" --top-k 5 \
  --text-layers scripts.text_layers:provider --input-price $SONNET_IN --output-price $SONNET_OUT \
  --out $OUT/g5-answers.json --report $OUT/g5-e2e.json
answer_step G6 $OUT/g6-answers.json paid uv run --group model python -m eval.harness agent $DATASET --split test \
  --adapter anthropic --model claude-sonnet-5-5 --max-tool-calls 5 --retriever $R:rerank --retriever-params "$C8" --top-k 5 \
  --text-layers scripts.text_layers:provider --out $OUT/g6-answers.json
answer_step G1 $OUT/g1-answers.json paid uv run python -m eval.harness e2e $DATASET --split test \
  --adapter anthropic --model claude-opus-5-5 --input-price $OPUS_IN --output-price $OPUS_OUT \
  --out $OUT/g1-answers.json --report $OUT/g1-e2e.json

# G6 的引用計分（不呼叫 API）
if [ "$DRY" = 0 ] && [ ! -e $OUT/g6-e2e.json ]; then
  uv run python -m eval.harness cite $DATASET $OUT/g6-answers.json --input-price $SONNET_IN --output-price $SONNET_OUT \
    --report $OUT/g6-e2e.json 2>> "$LOG"
fi

say "===== 全部完成。輸出在 $OUT/，紀錄在 $LOG。接下來是盲測評分，不要重跑這支腳本。"
