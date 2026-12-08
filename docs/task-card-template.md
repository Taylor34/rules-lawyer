# 任務卡模板

Asana 任務卡的格式說明與填寫範例。plan.md 2.2 定義欄位，本文件說明怎麼寫，並附範例。

## 正本與同步

- 不使用 Asana 的 task template 功能。避免模板只存在 Asana、無法版控，也不受方案限制。
- 任務卡由 [`scripts/asana_create_tasks.py`](../scripts/README.md) 依本格式產生。固定段落（分支與 PR、禁止事項）寫在腳本的 `BRANCH_PR`、`FORBID` 常數。
- 修改格式時，本文件、plan.md 2.2 與腳本常數要一起改，放在同一個 PR。
- 已建立的任務不會被腳本更新，要改就直接在 Asana 上修改。

## 🤖 agent 任務卡

handler 只看得到卡片內容，verifier 也只依卡片判斷。卡片沒寫的事，就等於沒有要求。

| 欄位 | 寫法 | 常見問題 |
|---|---|---|
| 目標 | 一句話，說明完成後會有什麼 | 寫成做法，例如「用 X 實作 Y」。做法應放在技術選型 |
| 前置 | 前置任務編號。Asana 上同時設 dependency。前置任務的 PR **已合併進 develop** 後，才把本卡指派給 Taylor_bot | pipeline 不看 dependency，提早指派就會提早開跑 |
| 技術選型 | 只寫人已經決定的部分。沒寫的由 handler 在 PR 備註列出替代方案 | 沒決定卻寫「建議用 X」，handler 會當成已經決定 |
| 驗收條件 | 可以執行的指令加上預期輸出，或能客觀判斷的條件。每條都要讓 verifier 能實際執行並貼出輸出 | 寫「程式碼清楚」「效能良好」這類無法判定的條件 |
| 輸出位置 | 檔案或目錄路徑 | 沒寫的話，handler 可能放到意料之外的位置 |
| 分支與 PR | 固定段落，由腳本帶入（見下方範例） | — |
| 禁止事項 | 固定段落，由腳本帶入（見下方範例） | — |
| 參考 | plan.md 對應段落、人的工時估計 | — |

### 寫驗收條件的檢查清單

- 每一條都能回答「verifier 要跑什麼、看到什麼才算通過」。
- 需要測資時，寫明用自己寫的假資料。真實語料不進 CI，也不進 repo。
- 要同時涵蓋該失敗的情況，例如「故意違規的案例會失敗」，不能只測成功的路徑。
- 有文件要同步時寫出來，例如「同步更新 `scripts/README.md`」。
- 「哪個方案比較好」這類沒有標準答案的判斷不寫進驗收條件。這種事由人決定，不派給 agent。

### 範例（虛構任務）

```
Tnn 文字正規化工具

目標：把抽出的文字統一成固定格式，讓後續的字元偏移穩定

前置（PR 已合併進 develop）
  - Txx
技術選型
  - Unicode 正規化用 NFC
  - 全形英數轉半形；中文標點維持全形
驗收條件
  - `uv run pytest tests/ingest/test_normalize.py` 通過；測資是自己寫的假文字，
    涵蓋全形英數、組合字元、連續空白
  - 同一輸入跑兩次，輸出的 sha256 相同
  - 輸入已經正規化過的文字時，輸出與輸入相同（冪等）
  - `uv run ruff check .` 通過
輸出位置
  - `src/rules_lawyer/ingest/normalize.py`
  - `tests/ingest/test_normalize.py`
分支與 PR
  - 從 origin/develop 開分支 <類型>/<本任務 GID>-<簡述>；開始前工作目錄須乾淨
  - PR 的 base 為 develop；commit 加 Asana-Task: <本任務 GID> trailer
  - 交付時在評論附 PR 連結；gh pr checks 全綠（CI 建立後）
  - verifier 必須實際執行驗收指令並貼出輸出
禁止事項
  - 不得修改 eval/dataset/、tests/golden/、notebooks/
  - 語料原文不得寫進 repo：檢索快取與模型輸出放 data/，experiments/ 只寫位置與 ID
  - 卡上未指定的技術選型，在 PR 備註列出替代方案，由人裁決
參考：docs/plan.md 第 5 節 Tnn｜人的工時估計 0.25h
```

## ✋ 🧠 🔍 人的任務卡

人的任務卡用簡版格式：目標、前置（有才寫）、驗收條件、參考。不需要分支與禁止事項段落，但有改 repo 時一樣要遵守 CLAUDE.md 的 Git 工作流程。

手做任務也要有驗收條件，例如與 golden 一致，或能在 ADR 裡解釋參數的影響（plan.md 2.1）。

## Milestone check 與審閱紀錄

以下兩種格式寫在 Asana 的 rules-lawyer 專案說明，不在 repo 裡：

- C1–C5 的 check 評論格式（依 plan.md 4.2）
- 合併 agent PR 時的審閱紀錄評論格式（依 plan.md 2.3）
