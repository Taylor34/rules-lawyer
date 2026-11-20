# T14 notebook：recall@k、MRR、固定 token 預算 recall

- 任務：https://app.asana.com/0/0/1220413792578205
- GID：1220413792578205
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🔍 Verifier — 2026-11-19 18:10

- branch：chore/1220413792578205-verification-log（從 origin/develop 2e734ab 開出，只放這份 log）
- 驗證的 commit：2e734ab（origin/develop，含 PR #39 merge 627eadd、PR #40 merge 2e734ab）
- RESULT：PASS

### 摘要
通過 4/4 項，⚠️ 0 項，❌ 0 項。notebook 存檔輸出顯示手寫版與 ranx 一致，golden 12 題涵蓋 AC2 的五種案例與 3 題 token 預算案例。

### 情境判定
Context B：首次提交。評論裡沒有 🤖 Handling Agent、🔍 Verification Agent 署名的評論，是使用者自己完成送驗（「T14 完成紀錄」「ADR-0001 修訂」兩則無署名評論等同 assignee 的交付說明）。所以不驗 LOG 固定項目（人不需要寫任務 log），驗證項目取自任務描述的 AC1–AC4。

交付物已合併進 develop（PR #37、#39、#40），原分支已刪除，所以在 origin/develop 2e734ab 的獨立 worktree 驗證。

### 驗證報告
AC1 ✅ notebooks/metrics.ipynb 同一格算出手寫版與 ranx，存檔輸出相等
- 驗證方式：inspect — 用 python 讀 ipynb 的 cells 與 outputs
- 證據：cell 6（第 3 節「和 ranx 對照（AC1）」）同一格裡算出 `hand = {recall@1, recall@3, mrr}`（手寫的 `mean_over_queries`），也用 `evaluate(Qrels(qrels), Run(run), list(hand))` 算出 ranx 的結果，存檔輸出：
  ```
  recall@1  手寫 0.333333   ranx 0.333333   相等
  recall@3  手寫 0.541667   ranx 0.541667   相等
  mrr       手寫 0.625000   ranx 0.625000   相等
  手寫版與 ranx 一致
  ```
- 另外用假資料手算對照：recall@1=(1+0+0+1/3)/4=0.3333，recall@3=(1+0.5+0+2/3)/4=0.5417，MRR=(1+0.5+0+1)/4=0.625，與輸出相同。
- Doc 邏輯：開頭 markdown 的執行指令是 `uv run --group notebook jupyter nbconvert ...`，pyproject.toml 第 18–22 行的 notebook 群組有 ipykernel、nbconvert、ranx，兩邊一致。第 2 節對 recall@k、RR 的定義與 cell 4 的程式一致。

AC2 ✅ tests/golden/span_coverage.json 五種案例各至少一筆，有輸入與預期值
- 驗證方式：inspect — 讀 JSON，依 kind 計數，並確認每題都有 input、expected
- 證據：`Counter(kind)` → full_coverage 1（full-1）、partial_coverage 2（partial-1、partial-2-overlap）、no_coverage 1（none-1）、multi_passage 1（multi-1）、partial_threshold 2（threshold-at、threshold-below），另有 alternative_position 1、cross_document 1、token_budget 3；`all('input' in c and 'expected' in c)` → True。
- 抽查手算值：partial-1 聯集 [0,120)∪[150,260) 落在 [100,200) 的字元是 20+50=70 → 0.7 ✓；partial-2-overlap [0,80) → 0.8 ✓；threshold-below [51,100) → 0.49 ✓、threshold-at [50,100) → 0.5，found@0.5=true ✓；multi-1 第二段 [550,600) → 0.5 ✓；cross-doc-1 的 fake:B [0,30)+[70,100) → 0.6 ✓；alt-1 主要位置 0.4、替代位置 [200,250) 全蓋 → found ✓。
- 「預期值由人手算」是交付說明的聲明，Verifier 無從驗證是誰算的；這裡驗的是預期值存在而且抽查正確。

AC3 ✅ ls tests/golden/ 結束碼 0
- 驗證方式：cmd — 在 worktree 照字面執行
- 證據：
  ```
  $ ls tests/golden/; echo "exit=$?"
  span_coverage.json
  exit=0
  ```

AC4 ✅ 至少一筆固定 token 預算 recall 的手算案例
- 驗證方式：inspect — 讀 JSON 的 token_budget 案例
- 證據：3 題，`input.cutoff` 是 `{"token_budget": N}`：
  - budget-stop（預算 100）：40+30=70，加 rank 3 的 40 變成 110>100 → 停；rank 4（10）不納入；included_ranks [1,2]；覆蓋 [100,150) → 0.5 ✓
  - budget-exact（預算 70）：40+30=70 <= 70 → [1,2]，覆蓋 1.0 ✓
  - budget-first-too-big（預算 30）：第一名 50>30 → []，覆蓋 0.0 ✓

### Doc 邏輯驗證（本輪改動的 ADR-0001 第 11 節，PR #40）
`git diff 627eadd 2e734ab -- docs/adr/0001-eval-dataset-format.md`，逐項對照 golden 的 rules 與案例：
- 「固定 token 預算：依排名累加，累計不超過預算的納入；第一個超過的與之後全部不納入；不截斷、不跳過；第一名就超過時沒有結果」↔ rules.token_budget 及 budget-stop、budget-first-too-big ✓
- 「範圍重疊的部分只算一次」↔ rules.coverage、partial-2-overlap ✓
- 「大於或等於門檻」↔ threshold-at 的 found@0.5=true ✓
- 「影響」列的案例 ID（budget-stop、budget-exact、budget-first-too-big、threshold-at、threshold-below）都存在於 golden ✓
- 「T14 golden 沒有版本干擾案例」↔ golden 12 題沒有 old 欄位 ✓
沒有不一致的地方，不列 X 項目。

### 結論
AC1–AC4 全部成立，本輪 ADR 的敘述與 golden 一致，PASS。

### 決策紀錄
- log 放在新開的 chore/1220413792578205-verification-log 分支（從 origin/develop 開出）— 交付分支都已合併刪除，規則不允許直接 commit 到 develop — 考慮過重建已刪除的 test/1220413792578205-metrics-golden（名稱會誤導成交付物還沒合併）— 要搬的話把這個檔 cherry-pick 到別的分支，不必重跑
- golden 預期值只抽查，沒有另寫程式全部重算 — AC 是 [inspect]，要求的是案例存在、有輸入與預期值；交付說明提到已用獨立程式核對 12/12 — 考慮過寫一支程式全部重算（屬於任務卡沒要求的重型驗證）— 要補的話在 T15 的 harness 跑 golden 時就會全部核對

### IceBox 建議
- [建議] span_coverage golden 補版本干擾（舊版段落）的手算案例（來自 T14） — 推薦：由人補 2–3 題，在 T15 前完成 — https://app.asana.com/0/0/1220698666477060 
