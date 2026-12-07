# T46 answer／e2e／agent 作答途中中止時保留已完成題目的輸出（來自 Python 講義整理）

- 任務：https://app.asana.com/0/0/1221234743880293
- GID：1221234743880293
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（首次處理） — 2026-12-07 22:56

- branch：fix/1221234743880293-abort-keep-outputs（從 origin/develop 1f04cec 開出）
- 結果：送驗證

### 摘要
answer、e2e、agent 作答途中遇到設定問題時，改成停止作答、照常寫出已完成題目的輸出（最上層 `aborted` 記下中止的位置），結束碼維持 2；cite、summarize 拒絕中止的輸出。AC1–AC11 自己照字面跑過都成立，PR #118 的 CI 全綠。

### 決策紀錄
- runner 把不完整的結果交給 cli 的方式：丟 `AnswerAborted`（`AnswerError` 的子類別），例外的 `report` 是已完成題目的輸出；cli 在 `_ANSWER_ERRORS` 之前先接住並寫檔 — 程式裡直接呼叫 runner、沒處理中止的人仍然會停下來（和以前一樣），不會把不完整的結果誤當成完整的；既有測試 `pytest.raises(AnswerError)` 不必改 — 替代：正常回傳 report、由呼叫端檢查 `report["aborted"]` — 要換的話改 `answer.py` 的 `run_answers` 結尾、`agent_runs.py` 的 `run_agent` 結尾與 `cli.py` 三個呼叫點，不必重跑實驗（卡上指定寫進 PR 備註，已寫）
- 「中止的那一題」的粒度是「題目＋查詢版本」：同一題前面已答完的版本留在 `results` — 那些版本已經花了 token，目的就是記下已花的用量；`aborted` 有 `variant` 鍵也表示粒度到版本 — 替代：同一題的所有版本都拿掉 — 改 `_answer_question` 與 `run_agent` 的迴圈
- 對照組在作答前檢查段落時中止：`aborted.variant` 記成這題第一個有題目文字的版本（都沒有時是 null） — 段落對所有版本共用，記「下一個要作答的版本」最貼近實際 — 替代：記 null — 改 `answer.py` 的 `_answer_question`
- cite／summarize 的拒絕放在函式層（`score_citations` 丟 `CitationError`、`summarize_run` 丟 `SummaryError`，共用 `citations.aborted_reason`） — 程式裡呼叫也一樣會拒絕；citations.py 原本就刻意不 import answer（它依賴 rules_lawyer.generation），所以讀取端的判斷放 citations.py、summary.py 從那裡 import — 替代：只在 cli 檢查 — 改 citations.py、summary.py、cli.py
- 拒絕訊息用「作答中止於 <ID>（<版本>），輸出只有中止前完成的題目：<原因>」 — 讓「中止」出現在題目 ID 前面，對得上 AC2 的 grep，也讀得通 — 只是措辭
- 測試用的 `Flaky` 假檢索器放在 `tests/eval_harness/support.py`（answer 與 agent 的測試共用，指令列測試用 `tests.eval_harness.support:FLAKY`），不加到 `retrievers.py` — 卡上禁止改 `retrievers.py` 的 lexical，放 support.py 避免碰到 — 只是測試的位置
- `_ANSWER_ERRORS` 的註解照實寫出「作答途中丟出的其他 OSError、ValueError 仍會落到這裡、不寫輸出檔」 — 這些不是卡上點名的三種原因，屬於 IceBox 既有的「檢索器環境錯誤」那張（1221006875642374），不擴大這張卡；註解不再宣稱這組錯誤都是「一題都還沒問」（AC10）
- agent 中止那一題已送出回合的 token：照卡上定案不記錄，寫進 README 已知限制；日後補記的做法開成 IceBox 建議 — https://app.asana.com/0/0/1221238552479804 

### IceBox 建議
- [建議] agent 作答途中中止時記下中止那一題已送出回合的 token（來自 T46） — 推薦：B，agent 迴圈在 search 丟例外時帶出已完成的回合，記在 aborted 裡 — https://app.asana.com/0/0/1221238552479804 

### 交付內容
- 程式與測試 — commit 5a74d79（branch fix/1221234743880293-abort-keep-outputs）
  - `eval/harness/answer.py`：`AnswerAborted`、`aborted_json`；作答迴圈拆成 `_answer_question`，途中的 `AnswerError` 轉成內部的 `_Stopped`，`run_answers` 收尾時組好 report（`aborted` 欄位放在 `config_hash` 與 `summary` 之間）再丟 `AnswerAborted`
  - `eval/harness/agent_runs.py`：`run_agent` 接住 `agent.run` 途中的 `AnswerError`，同樣丟 `AnswerAborted`
  - `eval/harness/cli.py`：`_write_aborted`；answer、e2e、agent 先接 `AnswerAborted` 寫檔、印中止原因、結束碼 2；e2e 不計分、不寫報告；`_ANSWER_ERRORS` 註解改寫
  - `eval/harness/citations.py`：`aborted_reason`；`score_citations` 拒絕中止的輸出
  - `eval/harness/summary.py`：`summarize_run` 拒絕中止的輸出
  - `eval/harness/__init__.py`：匯出 `AnswerAborted`
  - `eval/harness/README.md`：answer（結束碼 2 的兩種、`aborted` 欄位、summary 的算法、程式介面）、agent（同 answer、已知限制）、summarize、cite、e2e 各節
  - 測試：`tests/eval_harness/test_answer.py` 新增 12 個（名稱含 aborted 的 10 個＋cite／summarize 拒絕、舊輸出相容）、`test_agent_runs.py` 新增 4 個、`support.py` 加 `Flaky`
- PR：https://github.com/Taylor34/rules-lawyer/pull/118 （base develop；備註列了卡上未指定的選型與替代方案）

### 驗證方式
前提：在 repo 根目錄、branch fix/1221234743880293-abort-keep-outputs。AC1 會建立 `temp/t46/ac_probe.py`，AC2、AC4、AC5、AC6 依賴 AC1／AC3 的產出，照卡上順序跑。全部用 `--adapter fake`，不花錢。`temp/` 不進版控。

1. AC1：`exit=2`；最後一行 `['example-001'] example-003 ['id', 'reason', 'variant'] True`
2. AC2：印出 `1`、`1`。stderr 原文例：「無法計分：作答中止於 example-003（clear），輸出只有中止前完成的題目：questions[example-003] 的檢索結果格式不對：…」
3. AC3：`exit=0`；最後一行 `4 None rules-lawyer/answer-run@1`
4. AC4：`cite=0`、`summarize=0`
5. AC5：`exit=2`、`answers=0`、`report=1`
6. AC6：`exit=2`；最後一行 `['example-001'] example-003 rules-lawyer/agent-run@1`
7. AC7：`16 passed, 86 deselected`（answer 的三種原因：`test_aborted_bad_retriever_results_keep_completed`、`test_aborted_top_k_missing_text_layer_keeps_completed`、`test_aborted_oracle_text_layer_mismatch_keeps_completed[missing-layer|out-of-range|check-mismatch]`；agent：`test_aborted_agent_*` 4 個）
8. AC8：`467 passed`（開工前 451）
9. AC9：`eval/harness/README.md` 第 226–229 行（answer 的結束碼 2 兩種、cite／summarize 不接受）、輸出表的 `aborted` 列與表下兩段（summary 算法、`AnswerAborted`）、agent 一節「結束碼 `2` 的設定問題」與「已知限制：中止的那一題已花的 token 不記錄」兩項及結束碼那一行、summarize 一節「不接受作答途中中止的輸出」、cite 一節同名項目、e2e 一節結束碼那一項
10. AC10：`eval/harness/cli.py` 的 `_ANSWER_ERRORS` 上方 5 行註解：寫「大多是…一題都還沒問。不全是：…」
11. AC11：`uv run ruff check .` → `All checks passed!`，結束碼 0

### 過程與證據
開工前（develop 1f04cec，套上卡上的 AC 指令）：

```
AC1: 無法作答：questions[example-003] 的檢索結果格式不對：第 1 筆結果缺少欄位：rank, doc, spans, tokens
     exit=2，temp/t46/ 沒有 ac1.json
AC3: exit=0，接著 KeyError: 'aborted'
AC7: 86 deselected（沒有 aborted 的測試）
AC8: 451 passed
AC11: All checks passed!（開工前已通過：ruff 是回歸守門，分不出做了與沒做；不另開 IceBox，這類條件本來就是防退步用）
```

送驗前（commit 5a74d79，清空 temp/t46 後從 AC1 依序重跑）：

```
---AC1  exit=2
['example-001'] example-003 ['id', 'reason', 'variant'] True
---AC2  1
1
---AC3  exit=0
4 None rules-lawyer/answer-run@1
---AC4  cite=0
summarize=0
---AC5  exit=2
answers=0
report=1
---AC6  exit=2
['example-001'] example-003 rules-lawyer/agent-run@1
---AC7  16 passed, 86 deselected in 1.41s
---AC8  467 passed in 3.76s
---AC11 All checks passed!  ruff=0
```

answer 中止時 stderr（AC1）：

```
題數：4，回答 1，失敗 0，略過 0，不作答 0，到達生成上限 0
延遲（秒）：平均 0.00，中位數 0.00，最大 0.00；token：prompt 191，completion 9
作答中止於 example-003（clear）：questions[example-003] 的檢索結果格式不對：第 1 筆結果缺少欄位：rank, doc, spans, tokens
已完成題目的輸出照常寫出（aborted 欄位記下中止的位置）；cite 與 summarize 不接受這份輸出，已花的 token 看它的 summary。
```

PR #118 的 CI：`pytest 與 ruff` pass、`受保護路徑檢查` pass。

未動：`eval/dataset/`、`tests/golden/`、`notebooks/`、`tests/eval_harness/fixtures/example.toml`、`tests/eval_harness/retrievers.py`（`git diff --stat origin/develop` 只有上面列的 10 個檔）。

### 未完成與假設
- 無未完成項目。
- 本機另跑了整個 repo 的 `uv run pytest -q`（不在 AC 範圍）：`1367 passed, 17 deselected in 202.95s`。

## 2. 🔍 Verifier — 2026-12-07 22:59

- branch：fix/1221234743880293-abort-keep-outputs
- 驗證的 commit：f8ee37a8778ba23e66e3d6adf13086fbf93ee028（程式的 commit 是 5a74d79）
- RESULT：PASS

### 摘要
通過 12/12 項，⚠️ 0 項，❌ 0 項。LOG 與 AC1–AC11 都照卡上字面執行或檢視過，全部成立。

### 情境判定
Context B：首次提交 — 任務上只有一則 🤖 Handling Agent 的交付評論，沒有先前的驗證報告。首次送驗，全部驗收條件與固定驗證項目都驗。

### 驗證報告
LOG ✅ 任務 log 連結
   - 驗證方式：process — 評論的【詳細紀錄】是 GitHub 網址（commit f8ee37a）＋「第 1 段」；`git cat-file -e f8ee37a…:<log 檔>` 成功；檔裡第 1 段是「🤖 Handler（首次處理）」。

AC1 ✅
   - 證據（照卡上指令，工作目錄乾淨、temp/t46 重新產生）：
     ```
     作答中止於 example-003（clear）：questions[example-003] 的檢索結果格式不對：第 1 筆結果缺少欄位：rank, doc, spans, tokens
     exit=2
     ['example-001'] example-003 ['id', 'reason', 'variant'] True
     ```
   - 補查：ac1.json 的 summary 是 questions 4、answers 1、prompt_tokens 191、completion_tokens 9。

AC2 ✅
   - 證據：兩行都是 `1`。實際訊息：「無法計分：作答中止於 example-003（clear），輸出只有中止前完成的題目：…」（結束碼 2）、「無法彙總：temp/t46/ac1.json：作答中止於 example-003（clear），…」（結束碼 2）。

AC3 ✅
   - 證據：`exit=0`，最後一行 `4 None rules-lawyer/answer-run@1`。

AC4 ✅
   - 證據：`cite=0`、`summarize=0`。

AC5 ✅
   - 證據：`exit=2`、`answers=0`、`report=1`。e.json 的 aborted.id 是 example-003。

AC6 ✅
   - 證據：`exit=2`，最後一行 `['example-001'] example-003 rules-lawyer/agent-run@1`。

AC7 ✅
   - 證據：`16 passed, 86 deselected in 1.36s`。`--collect-only` 列出 answer 的三種原因：`test_aborted_bad_retriever_results_keep_completed`（檢索結果格式）、`test_aborted_top_k_missing_text_layer_keeps_completed`（取不到文字層）、`test_aborted_oracle_text_layer_mismatch_keeps_completed[missing-layer|out-of-range|check-mismatch]`（範圍或 check 不符）；agent 4 個（`test_aborted_agent_*`、`test_aborted_output_is_rejected_by_summarize_run`）。

AC8 ✅
   - 證據：`467 passed in 3.33s`（大於 451，沒有 failed）。

AC9 ✅
   - 驗證方式：doc — 讀 `git diff origin/develop...HEAD -- eval/harness/README.md`，並與程式、實際輸出比對。
   - 四件事的位置：
     - aborted 欄位（null／三個鍵）：第 256 行（answer 輸出表），agent 第 350 行「含 aborted」。對照 `answer.py` 的 `aborted_json` 回傳 id、variant、reason；AC1、AC3 的實際輸出相符。
     - 結束碼 2 的兩種：answer 第 226–228 行、agent 第 330 與 348 行、e2e 第 452 行（三種：多一種計分出錯）。對照 `cli.py` 的 `_run_answer`、`_run_e2e`、`_run_agent` 先接 `AnswerAborted` 寫檔再回 `EXIT_USAGE`；AC1、AC5、AC6 的實際結果相符。
     - cite 與 summarize 不接受：第 229、378–379、412–413 行。README 寫的 stderr 字樣（「無法計分：作答中止於 <ID>（<版本>）…」「無法彙總：<檔案>：作答中止於…」）與 AC2 補查的實際輸出一致。
     - agent 中止那一題的 token 不記錄：第 331 行。對照 `agent_runs.py` 的 `except AnswerError` 只記 `aborted_json`、直接 break，不把該題加進 results。
   - 其他改到的敘述：第 263 行「summary 只統計已完成的題目，questions 仍是選到的總題數」與 ac1.json（questions 4、answers 1）相符；第 265 行「`run_answers` 丟 `AnswerAborted`（`AnswerError` 的子類別），例外的 report…」與 `answer.py` 相符。沒有發現與程式不符的敘述。

AC10 ✅
   - 證據：`eval/harness/cli.py` 第 758–762 行，`_ANSWER_ERRORS` 上方的註解寫「大多是作答開始前的…，這時一題都還沒問。不全是：作答途中的設定問題…由 runner 轉成 AnswerAborted…；…其他 OSError、ValueError 仍會落到這裡，那時前面的題目已經問過，但不寫輸出檔」。與程式相符：`_ANSWER_ERRORS` 含 OSError、ValueError，三個指令都在它之前先接 `AnswerAborted`。

AC11 ✅
   - 證據：`uv run ruff check .` → `All checks passed!`，結束碼 0。

卡上其他要求的補查（不另列項目）：
- `gh pr checks 118`：「pytest 與 ruff」pass、「受保護路徑檢查」pass；PR base 是 develop、狀態 OPEN。
- `git diff --name-only origin/develop...HEAD` 沒有 eval/dataset/、tests/golden/、notebooks/、temp/、retrievers.py、example.toml。
- commit 5a74d79 有 `Asana-Task: 1221234743880293` trailer。
- 驗證全程用 `--adapter fake`，沒有呼叫付費 API。

### 結論
驗收條件全部成立，沒有要修正的項目。卡上未指定的選型（例外帶出 report、中止的粒度到查詢版本等 5 項）都是可逆的，列在第 1 段的決策紀錄與 PR 備註，請審 PR 時一併看。

### IceBox 建議
無（這一輪沒有新的發現；Handler 開的那一個見第 1 段）
