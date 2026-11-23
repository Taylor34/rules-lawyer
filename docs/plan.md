# 開發計畫 v1.1（10 個工作天）

- 狀態：執行中

期間 2026-11-11（D1）～ 2026-11-24（D10），每天投入 4–6 小時，共約 40–60 小時。

- **第 1 週（D6 正式驗收）**：可 demo 的版本。v0 的答對率、v1／v2 的檢索數據，以及 2–3 份 ADR。
- **第 2 週（D10）**：面試版本，第 7 節的問題都要有證據。

每 2 個工作天做一次 milestone check，進度落後時依「刪減順序」調整。

> v1.1（2026-11-10）：依兩份審查意見修訂，一份從 RAG／Agentic 工程師的角度，一份從面試官的角度。修改內容見第 9 節。

## 1. 目標

1. **RAG 理解**：每個環節（切塊、embedding、索引、hybrid、rerank、生成）的取捨都有實驗數據與 ADR。
2. **Agentic 開發**：產品由 Asana pipeline（handler／verifier）開發，pipeline 的行為數據從第一張任務開始記錄。呈現的重點是 pipeline 的**設計**與攔截案例，不只是通過率。
3. **產品本身也有 agent**：比較三種做法，分別是 agent 自行決定檢索、固定一次檢索、不檢索。
4. **熟悉度**：核心演算法自己手寫過一次，關鍵決策與技術選型由自己做。

## 2. 工作分類

每張任務只屬於一種類型，對應一個 Asana tag。同時需要判斷與實作的工作拆成兩張，用 dependency 串起來。

| 標記 | tag | 類型 | 指派給 | 列入 pipeline 統計 |
|---|---|---|---|---|
| 🤖 | `agent` | 派工：驗收條件可客觀判斷的實作 | Taylor_bot（前置完成後才指派） | 是 |
| ✋ | `hands-on` | 手做：notebook 手寫、自己寫的正式程式、環境 | 自己 | 否 |
| 🧠 | `decision` | 決策／標註：評測集、實驗設計、ADR、check | 自己 | 否 |
| 🔍 | `review` | 審閱：跑實驗與解讀數據、回顧 | 自己 | 否 |

### 2.1 手做的機制

1. **手寫用來理解，正式版用 library**：核心演算法（cosine、BM25、recall@k、RRF）先在 `notebooks/` 用小例子手寫，結果要與指定的 library 一致，以此證明理解。golden 測資存到 `tests/golden/`，內容是 library 的輸出加上 2–3 個手算的小例子，不用手寫版的輸出，這樣手寫版有 bug 也不會污染驗收標準。🤖 正式版包裝成熟的 library，依 golden 驗收。
   - 例外：答案以原文字元範圍標註，現成評測庫只支援文件 ID，所以範圍覆蓋的評分（T15 harness）沒有 library 可用，需要自行實作。
   - 卡住時可以只手算 2–3 個例子，不必寫完整實作。
2. **先預測，再量測**：`experiments/` 的每份紀錄先 commit 預測，跑完再另外 commit 結果，用 commit 順序留下證據。
3. **審閱紀錄**：合併 agent 的 PR 時，在 Asana 任務上留一則固定格式的評論（格式見 2.3），內容包含失敗分類、verifier 漏放、verifier 誤退、審閱筆記與花費時間。
4. **自己寫正式程式**：版本過濾由自己寫，交給 verifier 驗收（做法見 2.4）。
5. **技術選型由人決定**：PDF 解析器、BM25 變體與斷詞、schema 等選擇寫在任務卡上；卡上沒寫的部分，handler 要在 PR 備註列出替代方案，由人裁決。

手做任務也要有驗收條件，例如與 golden 一致，或能在 ADR 中解釋參數的影響。

### 2.2 🤖 任務卡模板（T01 建立）

| 欄位 | 內容 |
|---|---|
| 目標 | 一句話 |
| 前置 | 前置任務的 PR **已合併進 develop** |
| 技術選型 | 人已決定的部分；未決定的部分由 handler 在 PR 備註列出替代方案 |
| 驗收條件 | 可執行的指令與預期輸出；verifier **必須實際執行並貼出輸出** |
| 分支與 PR | 從 `origin/develop` 開 `<類型>/<gid>-<簡述>`，開始前工作目錄須乾淨，PR 的 base 為 `develop`；交付時附 PR 連結，`gh pr checks` 全綠（CI 建立後） |
| 禁止事項 | 不得修改 `eval/dataset/`、`tests/golden/`、`notebooks/`；語料原文不得寫進 repo（檢索快取放 `data/`，`experiments/` 只寫位置與 ID） |
| 輸出位置 | 檔案路徑 |

### 2.3 pipeline 行為數據

- **「一次通過」的定義**：verifier 第一次驗證就 PASS，而且人審時合併前不需要修改。這個定義在開始收集前寫死，之後不改。
- 列入統計的任務一律用常駐模式（`start`）執行，log 才會寫進 `~/.asana-pipeline/logs/`。
- 合併時的 Asana 評論格式：

  ```
  📋 審閱紀錄
  失敗分類：無／規格不清／實作錯誤／測試不足／環境問題
  verifier 漏放：無／<說明>
  verifier 誤退：無／<說明>
  人工時間：<分鐘>
  筆記：<三五句>
  ```

- 匯出腳本（T06）從 Asana 評論與 log 產出 JSONL：
  - FAIL 次數要自己計算整張任務的全部 FAIL（腳本的重做計數在交接給人後會歸零）。
  - 清除 log 中的姓名與 email。
- 呈現時以**案例為主**，數字報計數不報百分比。約 20 張任務只能當描述性數據。
- pipeline 本身出問題時，每天除錯上限 2 小時。超過就改用互動模式完成任務，記到「Pipeline 觀察」專案，該任務不列入統計。

### 2.4 人寫的程式交給 verifier

FAIL 時任務會退回 To Do。若仍指派給 bot，handler 會接手改掉人寫的程式。所以：

1. 先停 handler。
2. 把任務放進 Verification，用 `run verifier --once` 驗證。
3. 結果另外記錄，不混入 agent 統計。

## 3. 已定案的決策（2026-11-10）

| # | 問題 | 決定 |
|---|---|---|
| 1 | 分支命名 | `<類型>/<gid>-<簡述>`，無對應任務時省略 GID；commit 加 `Asana-Task: <gid>` trailer（見 CLAUDE.md「Git 工作流程」） |
| 2 | 派工標記與行為數據 | 派工 = 指派給 Taylor_bot 且在 To Do；類型用 tag；行為數據見 2.3 |
| 3 | 生成用 LLM | **先 C 跑通、再 B 加強驗證**：本機 7–8B 先跑通整個流程。C3 通過 gate（見 4.3）後，v0 才加跑雲端閉卷，agent 對照組也用雲端模型。上雲端前先在 Console 設支出上限 |
| 4 | 評測集規模 | 等速標註：D2 8 題、D4 24 題、D6 40 題、D8 60 題（dev 40／test 20），兩週後加 15–20 題多跳。**split 在出題當下依類型分層指定**，test 題不進任何調參，在 T43 之前不跑 |
| 5 | 手做比例 | 中強度。「人與 agent 各寫一次」**不做**：進度落後，依 4.4 刪減順序第 1 項砍掉 T23（2026-11-23 決定） |
| 6 | Asana 上傳粒度 | D1–6 的任務完整建立；D7–10 先建粗粒度任務，C3 時細化；check 建成 milestone |
| 7 | 執行環境 | 全部放在 WSL：repo 放在 WSL 的檔案系統內（不放 `/mnt/c/`）；人與 pipeline 各用一份 clone |
| 8 | bot 的 git 身分 | bot 有自己的 GitHub 帳號 Spark-of-Taylor（rules-lawyer 的 write collaborator），pipeline 專用。pipeline 那份 clone 設 repo 層級的 `user.name`／`user.email`（該帳號的 noreply email），push 與 PR 都用 bot 帳號。token 用 classic token（`repo`、`workflow`），因為 fine-grained token 不支援 collaborator 的 repo（2026-11-11 修訂） |
| 9 | pipeline 原始碼 | 不放 git 公開，面試時展示與討論；用 rules-lawyer 專案 demo，確認不含前公司的內部細節 |

### 3.1 保留彈性的設計

原則是先求有、再求好，但之後換模型、調參數、擴充題目時不必重寫。

- **生成器介面**：`generate(question, contexts) -> Answer`，分本機、雲端、假三種 adapter，換模型只改設定。
- **檢索與生成分兩段**：檢索結果先存到 `data/`，換生成模型只重跑生成；也避開 VRAM 衝突。
- **固定文字層**：PDF 用固定版本的解析器抽成文字，並記錄 PDF 與文字的 sha256。評測答案的位置一律指向這份文字，換切塊策略或換機器都不必重標。
- **評測集**：有版本號、`split`、`lang`、類型標記（可擴充）、參考答案，答案記錄原文位置而不是 chunk ID。
- **實驗輸出**：逐題結果 JSON，含設定雜湊、評測集版本、model ID、參數、prompt 版本，可重跑比對。
- **切塊評估用固定 token 預算下的 recall**，同時報固定 k 的 recall，避免指標偏向大 chunk。

### 3.2 GPU 使用規則

- agent 任務的測試預設用 CPU 或假模型。
- 真正需要 GPU 的任務，在人沒有使用 GPU 時才指派給 bot，避免 OOM。

### 3.3 統計方式

- 版本之間用**逐題配對比較**：列出勝／負／平的題目，加上 exact McNemar 檢定。
- 分類型的結果只做描述，並寫明每類的 n。
- 生成固定 temperature 與 seed。人工評分時打亂順序並隱藏版本。

## 4. 時程

| 區段 | 日期 | 重點 | 人的工時（估） | Check 過關條件 |
|---|---|---|---|---|
| D1–2 | 11/11–11/12 | 環境、M0 地基、語料與解析器、ADR-0001 | 約 13h | 冒煙任務與至少 3 張 🤖 任務走完 pipeline；ADR-0001 定案；8 題 |
| D3–4 | 11/13、11/16 | ingest、評測工具、harness、本機 LLM、v0 | 約 14h | v0 答對率出來；ingest 的文字層凍結；24 題 |
| D5–6 | 11/17–11/18 | v1 BM25、切塊實驗、v2 向量檢索、簡易生成 | 約 15.5h | **1 週 demo**：v0 答對率、v1／v2 檢索數據、ADR-0002、ADR-0003；40 題；C→B gate 判定 |
| D7–8 | 11/19–11/20 | v3、雲端 v0、標註收尾 | 約 13.5h | v3 的 dev 數據；雲端 v0；60 題且 test 凍結 |
| D9–10 | 11/23–11/24 | agent 對照、端到端、故障注入、pipeline ADR | 約 11h | **面試版**：第 7 節的問題都有證據 |

### 4.1 工時估算

合計約 **67 小時**，超過預算上限 60 小時。

- 這些數字只是猜測，T10 會記錄每題實際耗時，C1、C2 用實際工時重新估算。
- 工時最大的三項：標註約 19 小時、審閱 PR 約 9 小時、notebook 約 8.5 小時。
- 已預先納入的節省：
  - 簡單的 PR（T02、T03、T05）審閱紀錄只填失敗分類。
  - cosine notebook 併入 T16。
  - query rewriting 移到兩週後。
- 已決定不做「各寫一次」，省約 2 小時（2026-11-23）。

### 4.2 Milestone check

每次約 30 分鐘，用 Asana 的 milestone 任務記錄：

1. 實際工時與計畫工時的差距。
2. 過關條件的達成狀況。
3. pipeline 數據：完成幾張、一次通過幾張、退回原因、verifier 漏放與誤退。
4. 決策：照原計畫、啟動刪減，或調整手做比例。

### 4.3 C→B gate（C3 判定）

以下三項都達成，才在 D7 之後使用雲端模型：

1. 本機 C 方案在 dev 題上跑通 v0 → v1 → v2，包括簡易生成。
2. harness 的健全性檢查通過。
3. 實驗輸出可重跑比對。

未通過時，D7–8 先修流程，雲端相關任務（T37、T40）順延。

### 4.4 刪減順序

依「省下的人工時」排序，由上往下砍：

| 順序 | 刪減項目 | 省下的人工時 | 失去什麼 |
|---|---|---|---|
| 1 | 「各寫一次」對照（**已刪減**，2026-11-23） | 約 2h | 少一筆人與 agent 的對照 |
| 2 | 故障注入改為口述設計 | 約 2h | verifier 攔截率沒有實測數據 |
| 3 | ADR-0002 拿掉 sparse，只比 dense 與 BM25 | 約 0.5h | 少一個比較對象 |
| 4 | agent 對照組只跑 dev 10 題 | 約 1.5h | agent 組的樣本更少 |
| 5 | reranker | 約 1h | v3 少一個環節 |
| 6 | 手做比例降為「輕」：RRF notebook 與版本過濾改派工 | 約 3h | 熟悉度降低 |
| 最後手段 | 評測集縮為 48 題（dev 32／test 16） | 約 3h | 統計力變弱 |

**不砍**：
- T00 環境
- 評測集本身（題數只能依最後手段縮減）
- v0
- 版本過濾，不論由誰寫
- pipeline 行為數據的紀錄

## 5. 任務清單

- 編號只在本文件內使用，Asana 任務名稱以編號開頭以便對照。
- 「前置」指 Asana 的 dependency，代表前置任務的 PR 已合併。
- 🤖 任務建立時不指派，前置完成後才指派給 Taylor_bot。
- 工時欄是人的工時：🤖 任務填審閱時間，其餘填執行時間。

### D1–2（11/11–11/12）

| # | 類型 | 任務 | 前置 | 到期 | 工時 | 驗收條件 |
|---|---|---|---|---|---|---|
| T00 | ✋ | WSL 環境建置與冒煙測試 | — | 11/11 | 3h | 見下方 T00 說明 |
| T01 | 🧠 | Asana 設定 | — | 11/11 | 1h | 2.2 的任務卡模板與 check 模板；試建一組 dependency 與 milestone，確認免費方案可用；建「Pipeline 觀察」專案；2.3 的定義與評論格式寫進專案說明 |
| T02 | 🤖 | Python 套件骨架（uv、pyproject、`src/rules_lawyer`、pytest、ruff） | T00 | 11/11 | 0.25h | `uv run pytest` 與 `ruff check` 通過；`import rules_lawyer` 成功；Python 版本固定 |
| T03 | 🤖 | Docker Compose：pgvector service | T00 | 11/11 | 0.25h | `docker compose up -d` 通過 health check；`CREATE EXTENSION vector` 成功；連接埠可由 `.env` 設定 |
| T04 | 🤖 | CI 與受保護路徑檢查 | T02 | 11/12 | 0.5h | 見下方 T04 說明 |
| T05 | 🤖 | 依賴方向測試（`retrieval`、`ingest` 不得 import `mcp_server`） | T02 | 11/12 | 0.25h | 故意違規的測試案例失敗 |
| T07 | 🧠 | 語料組成決策與盤點，下載到 `data/` | — | 11/11 | 1.5h | 涵蓋 11th core rules、FAQ／勘誤、數據卡，以及**至少一份舊版或已被取代的文件當干擾**；每份記錄來源、版本、生效日；寫出 `corpora/w40k/` 設定草案 |
| T08 | ✋ | PDF 解析器選型與抽查 | T00 | 11/12 | 1.5h | 至少 2 個解析器，在 5–10 頁（含雙欄與表格）比較抽取結果；選定並固定版本，理由寫進 ADR-0001 |
| T09 | 🧠 | ADR-0001 評測集格式 | T07、T08 | 11/12 | 2h | 見下方 T09 說明 |
| T10 | 🧠 | 標註 8 題（先記頁碼加段落） | T09 | 11/12 | 2h | 符合 ADR-0001；記錄每題耗時 |
| C1 | 🧠 | Milestone check #1 | — | 11/12 | 0.5h | 依 4.2 記錄；另由人做一次修改受保護路徑的 PR，確認 T04 會擋 |

**T00 說明**
- WSL 內有兩份 clone：`~/rules-lawyer` 給人用；`~/rules-lawyer-bot` 給 pipeline 用，並設好 bot 的 git 身分與 credential（見決策 #8）。
- claude、gh、Asana MCP 授權、PAT、uv、Docker、NVIDIA 驅動（Windows 端）都可用，`nvidia-smi` 與 `docker run hello-world` 成功。
- `.wslconfig` 設 `vmIdleTimeout=-1`；Windows 插電時不自動睡眠。
- PR #3–#5 已合併。
- pipeline 的預算上限調低（例如 handler 10、verifier 5 美元，冒煙測試後依實測調整）。
- `.claude/settings.json` 的 deny 規則加入 `tests/golden/**`、`notebooks/**`（由人修改）。
- 一張冒煙任務走完 handler → verifier，確認 auto 權限模式能執行 `git push` 與 `gh pr create`。

**T04 說明**
- GitHub Actions 跑 pytest 與 ruff。
- 檢查腳本以「變更檔案清單與 commit 作者」為輸入，有單元測試：
  - bot 的 commit 動到受保護路徑（`eval/dataset/`、`tests/golden/`、`notebooks/`）時失敗。
  - 同一個 PR 混合受保護路徑與其他路徑時失敗。

**T09 說明**：ADR-0001 要定義以下內容。
- 文字層：解析器版本、PDF 與抽出文字的 sha256。
- 位置格式：字元範圍，可有多段。
- split：出題當下依類型分層指定，dev:test 為 2:1。
- 類型配額：用詞落差、版本、規則交互、數值表、多段答案，另含 5–8 題語料中沒有答案的題目。
- `lang`：題目語言。
- 清楚版與模糊版。
- 參考答案、判定要點、版本題的舊版答案。
- 題目來源。
- 評測集版本號。
- 統計方式（見 3.3）。

### D3–4（11/13、11/16）

| # | 類型 | 任務 | 前置 | 到期 | 工時 | 驗收條件 |
|---|---|---|---|---|---|---|
| T06 | 🤖 | pipeline 行為數據匯出腳本 | T02 | 11/13 | 0.5h | 用假的評論與 log 當測資；依 2.3 計算全部 FAIL 次數、讀取審閱紀錄評論、清除姓名與 email；輸出 `experiments/pipeline-log/*.jsonl`；README 同步更新 |
| T11 | 🤖 | ingest：PDF 與 Wahapedia CSV 的固定文字層 | T02、T07、T08、T09 | 11/13 | 0.75h | 見下方 T11 說明 |
| T12 | 🤖 | 評測集 schema、loader、validator | T09 | 11/13 | 0.5h | 用假資料測試；validator 檢查必填欄位、split 配額、位置能在文字層還原 |
| T13 | 🤖 | 標註輔助腳本 | T11、T12 | 11/16 | 0.25h | 輸入關鍵字或頁碼加段落，輸出候選的字元範圍到 stdout；不寫入 `eval/dataset/` |
| T14 | ✋ | notebook：recall@k、MRR、固定 token 預算 recall | T09 | 11/13 | 2h | 以文件 ID 計算的部分與 `ranx` 結果一致；範圍覆蓋沒有 library 可對照，改用手算案例當 golden，涵蓋完全覆蓋、部分覆蓋、未覆蓋、多段答案與部分覆蓋門檻；golden 存到 `tests/golden/` |
| T15 | 🤖 | recall@k harness | T11、T12、T14 | 11/16 | 0.5h | 見下方 T15 說明 |
| T16 | ✋ | 本機 LLM 架設、VRAM 實測、cosine notebook | T00 | 11/13 | 3.5h | 見下方 T16 說明 |
| T17 | 🤖 | 生成器介面、本機 adapter、假 adapter | T02、T16 | 11/13 | 0.5h | 假 adapter 的單元測試通過；本機 adapter 能回答一題 |
| T18 | 🤖 | v0 runner：不檢索直接作答 | T12、T17 | 11/16 | 0.5h | 固定 temperature 與 seed；輸出含回答、model ID、參數、評測集版本、延遲、token |
| T19 | 🧠 | 標註到 24 題（用 T13 轉成字元偏移） | T10、T13 | 11/16 | 4h | 通過 T12 validator |
| T20 | 🧠 | v0 盲測評分與 failure case 整理 | T18、T19 | 11/16 | 1.5h | 只評 dev 題；每題標為答對／答錯／用錯版本／拒答／虛構規則 |
| C2 | 🧠 | Milestone check #2 | — | 11/16 | 0.5h | 依 4.2 記錄；用實際工時重估；**決定「各寫一次」** |

**T11 說明**：語料分成兩個來源，決策見 T07 的 Asana 評論（2026-11-12）。core rules 用官方 PDF，datasheet 用 Wahapedia 的匯出 CSV。
- PDF：解析器依 T08 的選定；用自製的假 PDF 測試；跑真實語料時回報頁數。
- CSV：
  - 一張 datasheet 轉成一份文件，ID 依 ADR-0001 第 2 節：`wahapedia:<版次>:<datasheet_id>@<快照目錄名>`，例如 `wahapedia:11th:000000001@20261030T221916`（2026-11-12 依 ADR-0001 修訂）。
  - 版本取自 `Last_update.csv`，metadata 標 `source_type: unofficial`。
  - 用自製的假 CSV 測試，涵蓋多檔以 ID 連結、欄位內換行或 `|`、BOM。
  - 跑真實語料時，依版本（11th、10th）回報 datasheet 數與陣營數。
  - 轉成文字的排版由 handler 在 PR 備註列出替代方案。
- 兩種來源共同的要求：
  - `text[start:end]` 可還原原文；同一輸入的輸出雜湊相同。
  - 每筆都帶文件、版本、生效日、類型、來源；CSV 另外帶來源 sha256 與 renderer 版本。
- 只讀 `data/` 裡 T07 下載的快照，不自行下載。真實語料不進 CI 與 repo。

**T15 說明**
- 結果與 T14 的 golden 一致。
- CLI 輸出逐題結果 JSON，含設定雜湊與評測集版本。
- 健全性檢查：用答案原文當查詢，recall@1 至少 0.95。
- 提供配對比較：勝／負／平與 exact McNemar。

**T16 說明**
- 實測 bge-m3 在不同 `max_length` 與 batch 下的 VRAM，以及本機 LLM 的 context 長度與生成速度，寫入 `experiments/`。
- notebook 用 numpy 手寫 cosine 與暴力 top-k，結果與 bge-m3 官方套件算出的相似度一致；golden 用官方套件的輸出，存到 `tests/golden/`。

### D5–6（11/17–11/18）

| # | 類型 | 任務 | 前置 | 到期 | 工時 | 驗收條件 |
|---|---|---|---|---|---|---|
| T21 | ✋ | notebook：手寫 BM25（縮小範圍） | — | 11/17 | 0.75h | 見下方 T21 說明 |
| T22 | 🧠 | 切塊實驗設計與預測 | T11、T15 | 11/17 | 0.75h | 兩種策略、控制變因、以固定 token 預算 recall 為主要指標；定義 T24、T25 的測試；預測先 commit。候選清單可由 agent 先草擬在 `temp/t22/`，選擇、預測與測試定義由人決定 |
| T23 | — | ~~切塊器 A（人版）~~ **不做**（2026-11-23） | — | — | 0h | 「各寫一次」已刪減，見第 3 節決策 #5 |
| T24 | 🤖 | 切塊器 A（agent 版） | T22 | 11/17 | 0.5h | 通過 T22 定義的測試 |
| T25 | 🤖 | 切塊器 B | T22 | 11/17 | 0.5h | 通過 T22 定義的測試 |
| T26 | 🤖 | BM25 檢索模組（包裝 T21 選定的 library） | T02、T21 | 11/17 | 0.5h | 在 T21 的 golden 上結果一致 |
| T27 | 🤖 | embedding 模組（bge-m3 的 dense 與 sparse 輸出） | T16 | 11/17 | 0.5h | 純數學測試在 CI 跑；模型整合測試在本機跑，容差 1e-3 且排序一致；設 `max_length` 上限 |
| T28 | 🤖 | pgvector 索引與向量檢索 | T03、T24、T25、T27 | 11/18 | 0.5h | pgvector 精確搜尋的 top-k 與 T16 的 numpy golden 一致 |
| T29 | 🤖 | 簡易生成：top-k 組成 prompt，另加「直接給正確段落」的對照組 | T15、T17 | 11/18 | 0.5h | 用假 adapter 的測試通過；輸出可重跑 |
| T30 | 🔍 | 跑 v1／v2 實驗（dev），寫 ADR-0002、ADR-0003 | T24–T29 | 11/18 | 3h | ADR-0002 比較 dense、sparse、BM25；ADR-0003 以固定 token 預算 recall 比較切塊；含配對比較 |
| T31 | 🧠 | 標註到 40 題 | T19 | 11/18 | 4h | 通過 validator |
| C3 | 🧠 | Milestone check #3（1 週 demo 驗收） | — | 11/18 | 1h | 依 4.2 記錄；判定 C→B gate（4.3）；細化 D7–10 的任務 |

**T21 說明**（2026-11-23 縮小範圍：不寫完整的手寫實作，改用 2.1 第 1 點允許的手算例子）
- 由人決定：
  - 正式版的 library（例如 `bm25s`）與 BM25 變體。
  - 斷詞方式，**包含跨語言的處理**：評測題目全是 `zh-TW`、語料是英文，BM25 只比得到題目裡夾帶的英文術語（見 ADR-0001 第 7 節）。要選一種做法，例如翻譯查詢、補 `question_en`，或接受 BM25 只當弱對照組，並寫下理由。
- 手算 2–3 個小例子，分數與排序和該 library 一致。
- golden 用 library 的輸出加上這些手算例子，存到 `tests/golden/`。
- 能解釋 `k1`、`b` 的影響。
- notebook 草稿與 library 輸出的 golden 可以先由 agent 產在 `temp/t21/`，前提是 library 與參數已由人定好；人審閱後自己提交，因為 bot 不能 commit `notebooks/`、`tests/golden/`。

### D7–10（11/19–11/24，粗粒度，C3 時細化）

| # | 類型 | 任務 | 到期 | 工時 |
|---|---|---|---|---|
| T32 | 🧠 | v3 實驗設計與預測 | 11/19 | 0.5h |
| T33 | ✋ | notebook：手寫 RRF，與 `ranx` 的融合結果一致 | 11/19 | 1h |
| T34 | 🤖 | hybrid 檢索（BM25 + 向量） | 11/19 | 0.5h |
| T35 | 🤖 | reranker 整合（附 VRAM 預算說明） | 11/19 | 0.5h |
| T36 | ✋ | 版本過濾（自己寫正式版，依 2.4 交給 verifier 驗收） | 11/20 | 3h |
| T37 | 🤖 | 雲端 adapter，以及 v0 雲端閉卷作答（2 個模型，需通過 gate） | 11/19 | 0.5h |
| T38 | 🧠 | 標註到 60 題，凍結 test | 11/20 | 5h |
| T39 | 🔍 | v3 消融實驗解讀與 ADR-0004 | 11/20 | 2h |
| C4 | 🧠 | Milestone check #4 | 11/20 | 0.5h |
| T40 | 🤖 | agent 對照：雲端模型用 tool use 呼叫檢索，分不檢索／固定一次檢索／agent 自行決定檢索三組；記錄軌跡、token、延遲 | 11/23 | 0.5h |
| T41 | 🤖 | 引用格式與端到端 runner：test set 跑 v0–v3；引用正確率依原文位置自動計分；記錄延遲與 token | 11/23 | 0.5h |
| T42 | 🤖 | MCP 薄殼：`search_rules` | 11/23 | 0.25h |
| T43 | 🧠 | test set 盲測評分（v0–v3 與 agent 組），加上「檢索命中 × 答對」2×2 表與失敗分類 | 11/24 | 4h |
| T44 | 🧠 | 故障注入：3–5 個刻意做壞的提交直接送進 Verification，量測攔截結果 | 11/24 | 2h |
| T45 | 🔍 | pipeline 設計 ADR（含威脅模型）、pipeline 回顧、demo 腳本 | 11/24 | 3h |
| C5 | 🧠 | Milestone check #5（面試版驗收） | 11/24 | 0.5h |

T44 的故障範例：修改測試讓它通過、把 golden 輸出寫死、修改受保護路徑、違反依賴方向。

## 6. 兩週後再做

- v4 agentic RAG 的多跳強化，評測集加 15–20 題多跳題
- query rewriting
- HNSW 的 100 萬筆合成向量 benchmark 與參數實驗
- LLM-as-judge 與人工標註校準
- 手寫簡化版 NSW
- 找第二位標註者，計算評分一致率
- Intake Gate、任務卡 RAG（原 Phase 6）

## 7. 面試問題與證據

| 問題 | 證據 | 來源任務 |
|---|---|---|
| 這和直接問 ChatGPT／Claude 有什麼差別？ | 本機與雲端 v0 閉卷作答 vs v1–v3，逐題配對 | T20、T37、T43 |
| 你怎麼知道它答對了？ | 自己標註的評測集：出題當下分層切 split、參考答案、盲測評分 | T09、T38、T43 |
| test 是何時切的？切之前用這些題做過什麼決定？ | 出題當下切分，test 只在 T43 跑 | T09、T43 |
| 為什麼這樣設計？ | ADR-0001～0004 與 pipeline 設計 ADR | T09、T30、T39、T45 |
| 產品哪裡是 agentic？ | 三組對照與 agent 的檢索軌跡 | T40、T43 |
| 你的 pipeline 實際帶來什麼？誰驗證 verifier？ | 攔截案例、verifier 漏放與誤退紀錄、故障注入結果 | T06、T44、T45 |
| 成本、延遲、失敗處理呢？ | runner 記錄的延遲與 token、拒答題的結果、pipeline 的預算與逾時機制 | T18、T41、T45 |
| 最難的部分是什麼？ | failure case：版本衝突、表格、規則交互，以及 2×2 表 | T20、T39、T43 |

## 8. 風險

| 風險 | 對策 |
|---|---|
| 工時估算約 67 小時，超出預算 | C1、C2 用實際工時重估；依 4.4 刪減 |
| WSL 環境建置超時 | T00 排在 D1；pipeline 依 2.3 設每日除錯上限 |
| 40K 規則書 PDF 是雙欄排版加表格 | T08 先抽查；文字層凍結後才開始轉換字元偏移 |
| 新模型可能已經知道 11th edition | T37 實測；若已知道，主軸改為「可引用、可稽核、版本可控」 |
| 官方免費資料湊不出多版本語料 | T07 確認；湊不出時，版本過濾改用勘誤前後的對照 |
| 標註耗時超出估計 | T10 記錄每題耗時，C1 重估 |
| pipeline 不看 dependency | 🤖 任務在前置完成後才指派 |
| GPU 搶用導致 OOM | 依 3.2 的規則 |
| 語料原文外洩進 repo | 快取放 `data/`；任務卡的禁止事項；PR 審閱時檢查 |

## 9. v1.1 修訂紀錄

依兩份審查意見修訂。

| 類別 | 修改 |
|---|---|
| 環境 | 新增 T00（WSL、兩份 clone、bot 的 git 身分、冒煙測試、預算上限） |
| 評測正確性 | split 改在出題當下分層指定；固定 token 預算 recall；固定文字層與 sha256；參考答案、`lang`、無答案題、類型配額；逐題配對比較；盲測評分 |
| 順序與 dependency | ingest 與解析器選型提前；新增評測集 validator 與標註輔助腳本；修正 T26（BM25）與 T21 的循環驗收；T28 補上切塊器前置；標註改為等速 |
| v0 與生成 | 先 C 跑通，C3 gate 後才加雲端閉卷；D5–6 加簡易生成與正確段落對照組 |
| agentic | 新增三組 agent 對照（T40），取代 query rewriting；新增 pipeline 設計 ADR 與故障注入；行為數據加入漏放與誤退欄位 |
| 驗收條件 | 任務卡模板加上分支規則、verifier 必須實際執行、`gh pr checks`、禁止事項；T04 改為可單元測試的檢查腳本；T27（embedding）分 CI 與本機測試 |
| 手寫定位 | 手寫用來理解、正式版包裝 library；golden 改用 library 輸出加手算例子（2026-11-11） |
| 環境現況 | 決策 #8 改為 bot 有自己的 GitHub 帳號；T00 拿掉 Mac 金鑰 SSH（保留手動密碼登入），改為 Windows 插電不睡眠；GPU 更正為 RTX 3060 12GB（見 CLAUDE.md）（2026-11-11） |
| 範圍調整 | 進度落後：「各寫一次」不做，T23 刪減；T21 縮為選型（含跨語言斷詞）加手算例子，工時 2h → 0.75h；T22 允許 agent 先草擬候選清單，工時 1h → 0.75h；C2 卡片目前無法編輯，這項決定先記在這裡與 T21–T23 的 Asana 評論（2026-11-23） |
| 其他 | 技術選型由人決定；人寫的程式依 2.4 驗收；GPU 規則；語料外洩防護；任務表加工時欄；1 週 demo 正式日期改為 D6 |
