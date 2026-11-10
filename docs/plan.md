# 開發計畫 v1（10 個工作天）

- 狀態：執行中

期間 2026-11-11（D1）～ 2026-11-24（D10），每天投入 4–6 小時，共約 40–60 小時。

- **第 1 週（D5）**：可 demo 的版本，v0 → v1 → v2 的數據。
- **第 2 週（D10）**：面試版本，下方「面試五問」都要有證據。

每 2 個工作天做一次 milestone check，進度落後時依「刪減順序」調整。

## 1. 目標

1. **RAG 理解**：每個環節（切塊、embedding、索引、hybrid、rerank、生成）的取捨都有實驗數據與 ADR。
2. **Agentic 開發**：產品由 Asana pipeline（handler／verifier）開發，pipeline 的行為數據從第一張任務開始記錄。
3. **熟悉度**：核心演算法自己手寫過一次，關鍵決策由自己做，不只是叫 AI 做事。

## 2. 工作分類

每張任務只屬於一種類型，對應一個 Asana tag。同時需要判斷和實作的工作拆成兩張，用 dependency 串起來。

| 標記 | tag | 類型 | 指派給 | 列入 pipeline 統計 |
|---|---|---|---|---|
| 🤖 | `agent` | 派工：驗收條件可客觀判斷的實作 | Taylor_bot（前置任務完成後才指派） | 是 |
| ✋ | `hands-on` | 手做：notebook 手寫、自己寫的正式程式 | 自己 | 否 |
| 🧠 | `decision` | 決策／標註：評測集、實驗設計、ADR、check | 自己 | 否 |
| 🔍 | `review` | 審閱：解讀數據、PR 審閱、回顧 | 自己 | 否 |

### 2.1 手做的四個機制

1. **先手做，再派工**：核心演算法（cosine、BM25、recall@k、RRF）先在 `notebooks/` 手寫。之後的 🤖 正式版以手寫版的輸出當 golden test，verifier 依此客觀驗收。
2. **先預測，再量測**：`experiments/` 的每份紀錄在執行前先寫預期結果與理由，跑完再對照。
3. **PR 審閱筆記**：合併 agent 的 PR 前，在 PR 留言寫三五句：它做了什麼、有沒有沒想到的寫法、有沒有不同意的地方。失敗分類（規格不清／實作錯誤／測試不足／環境問題）也在這一步填寫。
4. **自己寫正式程式**：版本過濾由自己寫，走 PR 交給 verifier 驗收。切塊器 A「人與 agent 各寫一次」，比較兩版的差異、測試結果與花費時間。

手做任務也要有驗收條件，例如結果與 library 一致到小數點後 6 位，或能在 ADR 中解釋參數的影響。

## 3. 已定案的決策（2026-11-10）

| # | 問題 | 決定 |
|---|---|---|
| 1 | 分支命名 | `<類型>/<gid>-<簡述>`，無對應任務時省略 GID；commit 加 `Asana-Task: <gid>` trailer（見 CLAUDE.md「Git 工作流程」） |
| 2 | 派工標記與行為數據 | 派工 = 指派給 Taylor_bot 且在 To Do；類型用 tag；行為數據以 Asana 評論加本機 pipeline log 為原始資料，匯出成 `experiments/pipeline-log/*.jsonl` |
| 3 | 生成用 LLM | 先用本機 7–8B（C 方案），M6 前評估是否移到雲端（B 方案：主力固定一個模型，v0 跑多個知識截止日不同的模型對照） |
| 4 | 評測集規模 | D4 試標 20 題 → D8 擴充到 60 題（dev 40／test 20）→ 兩週後加 15–20 題多跳；test 凍結，只在版本定版時跑 |
| 5 | 手做比例 | 中強度，加「人與 agent 各寫一次」對照 |
| 6 | Asana 上傳粒度 | D1–6 的任務完整建立；D7–10 先建粗粒度任務，D6 check 時細化；check 建成 milestone |

### 3.1 保留彈性的設計

原則是先求有、再求好，但之後換模型、調參數、擴充題目時不必重寫。

- **生成器介面**：`generate(question, contexts) -> Answer`，分本機、Claude、假三種 adapter，換模型只改設定。
- **檢索與生成分兩段**：檢索結果先存檔，換生成模型只重跑生成；也避開 VRAM 衝突，bge-m3 與本機 LLM 不必同時常駐。
- **評測集**：有版本號與 `split` 欄位，類型標記是可擴充的清單，答案記錄原文位置而不是 chunk ID。
- **實驗紀錄**：寫明評測集版本、model ID、參數與 prompt 版本。
- **切塊大小只用 recall@k 決定**，不遷就本機 LLM 的 context 上限；context 組裝留到 M6 再決定。

## 4. 時程

| 區段 | 日期 | 重點 | Check 過關條件 |
|---|---|---|---|
| D1–2 | 11/11–11/12 | M0 地基、ADR-001、試標 10 題、手算 cosine | 至少 3 張 🤖 任務走完 pipeline；ADR-001 定案；10 題 |
| D3–4 | 11/13、11/16 | ingest、harness、本機 LLM、v0 | v0 數據出來；ingest 能處理真實 PDF；20 題 |
| D5–6 | 11/17–11/18 | v1 BM25、切塊實驗、v2 向量檢索 | **1 週 demo**：v0 → v1 → v2 數據加 2–3 份 ADR；30 題 |
| D7–8 | 11/19–11/20 | v3：hybrid、rerank、版本過濾 | v3 的 dev 數據出來；60 題且 test 凍結 |
| D9–10 | 11/23–11/24 | 引用、端到端、MCP 薄殼、回顧 | **面試版**：五問都有證據 |

- 評測集標註不集中處理，從 D1 起每天固定 1.5–2 小時。
- 1 週 demo 以 D5 結束時完成為目標，D6 check 驗收；提前完成就直接開始第 2 週的工作。

### 4.1 Milestone check

每次約 30 分鐘，用 Asana 的 milestone 任務記錄：

1. 實際工時與計畫工時的差距。
2. 過關條件的達成狀況。
3. pipeline 數據：完成幾張、一次通過幾張、退回原因。
4. 決策：照原計畫、啟動刪減，或調整手做比例。

### 4.2 刪減順序

落後時由上往下砍：

| 順序 | 刪減項目 | 失去什麼 |
|---|---|---|
| 1 | query rewriting | M5 少一個比較點 |
| 2 | faithfulness 評估只看 5 題 | 生成端的證據變弱 |
| 3 | reranker（保留 hybrid 與版本過濾） | v3 分數可能較低 |
| 4 | 「各寫一次」對照 | 少一筆人與 agent 的對照數據 |
| 5 | 手做比例降為「輕」，正式程式全部派工 | 熟悉度降低，pipeline 數據變多 |
| 最後手段 | 評測集 60 題降為 45 題（dev 30／test 15） | 統計力變弱 |

**不砍**：評測集、v0、版本過濾、pipeline 行為數據的紀錄。

## 5. 任務清單

編號只在本文件內使用，Asana 任務名稱以編號開頭以便對照。「前置」指 Asana 的 dependency。🤖 任務建立時不指派，前置完成後才指派給 Taylor_bot。

### D1–2（11/11–11/12）

| # | 類型 | 任務 | 前置 | 到期 | 驗收條件 |
|---|---|---|---|---|---|
| T01 | 🧠 | 建立 🤖 任務卡模板與 check 模板 | — | 11/11 | 模板含目標、前置、驗收條件、禁止事項、輸出位置 |
| T02 | 🤖 | Python 套件骨架（pyproject、`src/rules_lawyer`、pytest、ruff） | — | 11/11 | `pytest` 與 `ruff check` 通過；`import rules_lawyer` 成功 |
| T03 | 🤖 | Docker Compose：pgvector service | — | 11/11 | `docker compose up -d` 通過 health check；`CREATE EXTENSION vector` 成功；連接埠可由 `.env` 設定 |
| T04 | 🤖 | CI：GitHub Actions 跑 pytest、ruff，diff 動到 `eval/dataset/` 時失敗 | T02 | 11/12 | 正常 PR 通過；故意修改 `eval/dataset/` 的測試 PR 被擋 |
| T05 | 🤖 | 依賴方向測試（`retrieval`、`ingest` 不得 import `mcp_server`） | T02 | 11/12 | 故意違規時測試失敗 |
| T06 | 🤖 | pipeline 行為數據匯出腳本 | — | 11/12 | 從 Asana 評論與 `~/.asana-pipeline/logs/` 產出 JSONL（rework 輪數、退回原因、成本）；README 同步更新 |
| T07 | ✋ | 盤點 11th edition 官方免費資料並下載到 `data/` | — | 11/11 | 清單含來源、版本、日期 |
| T08 | 🧠 | ADR-001 評測集格式 | T07 | 11/12 | 位置格式、`split`、類型標記、清楚版／模糊版、版本號都有定義 |
| T09 | 🧠 | 試標 10 題 | T08 | 11/12 | 10 題符合 ADR-001，記錄每題耗時 |
| T10 | ✋ | notebook：bge-m3 手算 cosine 與 numpy 暴力 top-k | — | 11/12 | 與 library 的結果一致到小數點後 6 位 |
| C1 | 🧠 | Milestone check #1 | — | 11/12 | 依 4.1 節記錄 |

### D3–4（11/13、11/16）

| # | 類型 | 任務 | 前置 | 到期 | 驗收條件 |
|---|---|---|---|---|---|
| T11 | 🤖 | PDF ingest：頁碼、段落、字元偏移 | T02 | 11/13 | 用自製假 PDF 測試；輸出格式有 schema；能處理真實語料並回報頁數（真實語料不進 CI） |
| T12 | ✋ | notebook：手寫 recall@k、MRR（含範圍覆蓋判斷），產出 golden 測資 | T08 | 11/13 | golden 測資涵蓋完全覆蓋、部分覆蓋、未覆蓋 |
| T13 | 🤖 | recall@k harness | T11、T12 | 11/16 | 在 T12 的 golden 測資上結果一致 |
| T14 | ✋ | 架設本機 LLM 並實測 VRAM（bge-m3 的 `max_length` 與 batch、LLM 的 context 長度與速度） | — | 11/13 | 實測數字寫入 `experiments/` |
| T15 | 🤖 | 生成器介面、本機 adapter、假 adapter | T02、T14 | 11/13 | 假 adapter 的單元測試通過；本機 adapter 能回答一題 |
| T16 | 🤖 | v0 runner：純 LLM 回答評測題 | T15、T08 | 11/16 | 輸出含回答、model ID、參數、評測集版本 |
| T17 | 🧠 | 試標到 20 題 | T09 | 11/16 | 20 題符合 ADR-001 |
| T18 | 🧠 | v0 人工評分與 failure case 整理 | T16、T17 | 11/16 | 每題標為答對／答錯／用錯版本 |
| C2 | 🧠 | Milestone check #2 | — | 11/16 | 依 4.1 節記錄；用實際工時重新估算 |

### D5–6（11/17–11/18）

| # | 類型 | 任務 | 前置 | 到期 | 驗收條件 |
|---|---|---|---|---|---|
| T19 | ✋ | notebook：手寫 BM25 | — | 11/17 | 與 T24 採用的實作在同一組輸入上排序一致；能解釋 `k1`、`b` 的影響 |
| T20 | 🧠 | 切塊實驗設計：兩種策略、控制變因、預測 | T11 | 11/17 | 實驗設定寫入 `experiments/`，執行前先寫預測 |
| T21 | ✋ | 切塊器 A（人版，各寫一次） | T20 | 11/17 | 通過 T20 定義的測試；記錄花費時間 |
| T22 | 🤖 | 切塊器 A（agent 版，各寫一次） | T20 | 11/17 | 通過 T20 定義的測試；不得參考 T21 |
| T23 | 🤖 | 切塊器 B | T20 | 11/17 | 通過 T20 定義的測試 |
| T24 | 🤖 | BM25 檢索與 v1 報告 | T13、T19、T22、T23 | 11/17 | 依類型列出 recall@k；與 T19 對照一致 |
| T25 | 🤖 | embedding 模組（batch、`max_length` 上限、快取） | T10、T14 | 11/17 | 以 T10 的結果當 golden test |
| T26 | 🤖 | pgvector 索引、向量檢索與 v2 報告 | T03、T13、T25 | 11/18 | 依類型列出 recall@k，與 v1 對照 |
| T27 | 🔍 | 解讀 v1／v2；ADR-002 embedding、ADR-003 切塊；整理「各寫一次」對照 | T24、T26、T21、T22 | 11/18 | 兩份 ADR 有數據與比較對象 |
| T28 | 🧠 | 標註到 30 題 | T17 | 11/18 | 30 題符合 ADR-001 |
| C3 | 🧠 | Milestone check #3（1 週 demo 驗收），並細化 D7–10 的任務 | — | 11/18 | 依 4.1 節記錄 |

### D7–10（11/19–11/24，粗粒度，C3 時細化）

| # | 類型 | 任務 | 到期 |
|---|---|---|---|
| T29 | 🧠 | 標註到 60 題，切分 dev／test，凍結 test | 11/20 |
| T30 | ✋ | notebook：手寫 RRF | 11/19 |
| T31 | 🤖 | hybrid 檢索（BM25 + 向量） | 11/19 |
| T32 | 🤖 | reranker 整合（附 VRAM 預算說明） | 11/19 |
| T33 | ✋ | 版本過濾（自己寫正式版，放進 Verification 交給 verifier 驗收） | 11/20 |
| T34 | 🤖 | query rewriting | 11/20 |
| T35 | 🔍 | v3 消融實驗解讀與 ADR-004 | 11/20 |
| C4 | 🧠 | Milestone check #4 | 11/20 |
| T36 | 🤖 | context 組裝與引用格式 | 11/23 |
| T37 | 🤖 | 端到端 runner（用 test set 跑 v0–v3） | 11/23 |
| T38 | 🧠 | 人工 faithfulness 評估（子集） | 11/24 |
| T39 | 🤖 | MCP 薄殼：`search_rules` | 11/23 |
| T40 | 🔍 | pipeline 回顧與 demo 腳本 | 11/24 |
| C5 | 🧠 | Milestone check #5（面試版驗收） | 11/24 |

## 6. 兩週後再做

- v4 agentic RAG 與多跳題（評測集加 15–20 題）
- HNSW 的 100 萬筆合成向量 benchmark 與參數實驗
- 評估是否移到 B 方案；LLM-as-judge 與人工標註校準
- 手寫簡化版 NSW
- Intake Gate、任務卡 RAG（原 Phase 6）

## 7. 面試五問

| 問題 | 證據 | 來源任務 |
|---|---|---|
| 這和直接問 ChatGPT 有什麼差別？ | v0 與 v1–v3 的數據對比 | T18、T24、T26、T37 |
| 你怎麼知道它答對了？ | 自己標註、含類型標記與 dev／test 的評測集 | T08、T29 |
| 為什麼這樣設計？ | ADR-001～004 | T08、T27、T35 |
| 你的 pipeline 實際帶來什麼？ | 任務數、一次通過率、verifier 攔截紀錄、「各寫一次」對照 | T06、T27、T40 |
| 最難的部分是什麼？ | failure case：版本衝突、表格、規則交互 | T18、T35、T38 |

## 8. 風險

| 風險 | 對策 |
|---|---|
| 40K 規則書 PDF 是雙欄排版加表格，ingest 耗時 | T11 先處理 core rules，表格類題目可以延後 |
| 第一次在這個 repo 跑 pipeline，workflow 本身會出問題 | 問題記錄在 Pipeline 觀察專案，與產品任務分開 |
| WSL 上本機 LLM 使用 GPU 的設定 | T14 排在 D3，留出除錯時間 |
| 標註耗時超出估計（每題 10–20 分鐘只是猜測） | T09 記錄每題耗時，C1 重新估算 |
| pipeline 不看 dependency，指派給 bot 就會接 | 🤖 任務在前置完成後才指派 |
