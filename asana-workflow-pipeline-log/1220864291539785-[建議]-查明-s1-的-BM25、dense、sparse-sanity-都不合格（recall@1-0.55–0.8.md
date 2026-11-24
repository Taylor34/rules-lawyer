# [建議] 查明 s1 的 BM25、dense、sparse sanity 都不合格（recall@1 0.55–0.83）的原因（來自 T30a）

- 任務：https://app.asana.com/0/0/1220864291539785
- GID：1220864291539785
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（首次處理） — 2026-11-24 22:38

- branch：docs/1220864291539785-s1-sanity-diagnosis（從 origin/develop `dce042b` 開）
- 結果：送驗證

### 摘要
照任務卡方案 A 逐段分類了 s1 sanity 沒命中的必要段落。結論：檢索器與索引沒有壞（重跑第 1 名 42/42 相同；目標 chunk 的文字當查詢時 dense 42/42、BM25 與 sparse 40/42 排第 1）。不合格主要來自 sanity 的定義：段落只占目標 chunk 的 19%（中位數），s1 切斷 2 段使上限只有 0.952。另有語料同文重複與 10th 干擾。結果寫在 experiments/2026-11-24-s1-sanity-diagnosis/README.md，PR #75。

### 決策紀錄
- 驗收條件取自描述的方案 A 與 Taylor 的評論「請協助查明不合格原因」：交付物是原因分析，不修 sanity、不改檢索器 — 卡上【要換的話】限定不改切塊器、檢索器與評測集 — 也可以順手改 sanity 定義，但那屬於範圍外 — 改 sanity 定義另開 IceBox（下方）。
- 分析腳本與結果放 `experiments/2026-11-24-s1-sanity-diagnosis/`（進版控），不放 temp/ — 屬於實驗結果，CLAUDE.md 規定實驗結果寫入 experiments/，腳本放在一起才能重現 — 只放 temp/ — 要搬的話移動目錄即可。
- 除了讀 T30a 的 sanity 輸出，另外以同樣查詢重跑三個檢索器（取前 100 名）並加「目標 chunk 文字當查詢」的對照組 — 只看 sanity 的 rank1 無法知道目標 chunk 排第幾、也無法區分「檢索器壞了」與「定義太嚴」；重跑不改任何參數，成本約 40 秒 GPU — 只讀既有 JSON（卡上方案 A 的字面）— 不要的話刪掉腳本裡重跑的部分。
- 分類用固定優先順序（切斷 → 原文逐字重複 → 第 1 名 10th → 同文件別處 → 其他 11th 文件），不用「含查詢詞比例 ≥ 0.9」的門檻分類 — 門檻是自己定的，結論不依賴它 — 原本腳本第一版用過門檻分類（A1/D1/D2/E）— 改 `categorize()`。
- 「原文逐字重複」以小寫加空白正規化後的子字串比對 — 簡單、可重現 — 也可以用近似比對（difflib）— 改 `norm()` 與比對處。
- PR 類型用 `docs`（只有實驗紀錄與分析腳本，沒有改產品程式）— 與 T30a 的 report.py 同性質 — `chore`／`feat` — 改分支名與 PR 標題即可。

### IceBox 建議
- [建議] 修改 retrieval sanity 的定義，讓它在 chunk 遠大於段落的切法上也能分辨檢索器有沒有壞（來自 s1 sanity 原因分析） — 推薦：B，合格判定改成 chunk 自我檢索，段落級 recall@1 留作描述數字 — https://app.asana.com/0/0/1220864319066685 

### 交付內容
- 分析腳本與實驗紀錄 — `experiments/2026-11-24-s1-sanity-diagnosis/diagnose.py`、`experiments/2026-11-24-s1-sanity-diagnosis/README.md`，commit `dcdd6c4`
- PR — https://github.com/Taylor34/rules-lawyer/pull/75 （base develop，待審）
- 逐段結果（不進版控）— `data/runs/v1v2/sanity-diagnosis/diagnosis.json`
- 一次性計算（不進版控）— `temp/1220864291539785-s1-sanity/`（ctrl.py、diff.py、diffchars.py、out.txt）

### 驗證方式
1. 查原因的交付物：讀 `experiments/2026-11-24-s1-sanity-diagnosis/README.md` 第 1 節（結論）與第 3 節（數字），確認每個沒命中的段落都有歸類（3.3 的合計 BM25 12、dense 19、sparse 7 與 T30a 5.11 的 42−30、42−23、42−35 相同）。
2. 重跑：在 repo 根目錄（branch `docs/1220864291539785-s1-sanity-diagnosis`）執行 `PYTHONPATH=. uv run --group model python experiments/2026-11-24-s1-sanity-diagnosis/diagnose.py`。前提：pgvector 服務在執行（`rules_lawyer.chunks_s1_256` 已由 T30a 建好）、GPU 可用、`data/runs/v1v2/sanity/s1-*.json` 存在。約 40 秒，結束碼 0。預期輸出（關鍵行）：
   - `有單一 chunk 完整覆蓋的：40`、`沒有的：2`、`原文逐字出現在 2 份以上文件的：3`
   - bm25：`沒找到 12，重跑後第 1 名和 T30a 相同 42/42`、`目標 chunk 排第 1 29、前 3 35、前 10 38、不在前 100 0`、`對照…排第 1 40/42，名次 [2, 2]`
   - dense：`沒找到 19…42/42`、`排第 1 23、前 3 29、前 10 31、不在前 100 5`、`對照…42/42`
   - sparse：`沒找到 7…42/42`、`排第 1 34、前 3 37、前 10 38、不在前 100 0`、`對照…40/42，名次 [2, 2]`
   - 分類計數與 README 3.3 第一張表相同。
3. 沒有改到受保護或範圍外的東西：`git diff --stat origin/develop...docs/1220864291539785-s1-sanity-diagnosis` 只有 `experiments/2026-11-24-s1-sanity-diagnosis/` 兩個檔（加上本 log）；`eval/dataset/` 沒有變動。
4. 不含語料原文：README 與腳本的標準輸出只有 ID、位置、數字（可 grep README 確認沒有規則條文）。
5. lint：`uv run ruff check experiments/2026-11-24-s1-sanity-diagnosis/` 與 `uv run ruff format --check experiments/2026-11-24-s1-sanity-diagnosis/` 通過。

### 過程與證據
```
重跑：三個檢索器 42 段第 1 名與 T30a 相同 42/42
被切斷：w40k-001#1 最大單一覆蓋 0.9438；w40k-008#1 0.8082（兩段都沒有替代位置）
段落 token 中位數 35.5；目標 chunk 中位數 236；比例中位數 0.193（0.058–0.811）
目標 chunk 前 3 名（40 段）：BM25 35、dense 29、sparse 37；dense 有 5 段不在前 100
沒命中的第 1 名來自 10th：BM25 4/12、dense 8/19、sparse 1/7
對照組沒排第 1 的 2 段（BM25、sparse 都是）：
  w40k-011#4：第 1 名 core-rules 11th 80156–81053（第 55 頁），為評測集的替代位置；與目標（第 57 頁）897 字元只差 8 個標點類字元，BM25 同分 129.3482
  w40k-022#3：第 1 名 wahapedia 10th 000003716，差 1 處，BM25 同分 54.4291
bm25s 預設 token_pattern：(?u)\b\w\w+\b
```
第一版腳本誤用 `dataset.sha256`（應為 `file_sha256`），修正後重跑。寫 README 時一度誤寫「w40k-011#4 沒有替代位置」，查 sanity 輸出（`coverage.alt` = [1.0]）後更正。

### 未完成與假設
- 「dense 對短查詢較弱」是依名次推測，沒有另外做實驗驗證；README 已註明。
- core-rules 11th 第 55、57 頁近乎相同的兩段，推測是原書重複刊載，沒有看原書確認。
- w40k-016#2 的原文出現在 32 份 11th 文件；它在 score 的題目層級是否造成問題沒有查（範圍外，README 第 4 節已列）。

## 2. 🔍 Verifier — 2026-11-24 22:43

- branch：docs/1220864291539785-s1-sanity-diagnosis
- 驗證的 commit：1e93ca7c679a85bd8a2e48e586f11ae9e499b094
- RESULT：PASS

### 摘要
通過 4/4 項，⚠️ 0 項，❌ 0 項。重跑 diagnose.py 的輸出與 README 第 3 節逐項相同，分類合計對得上 T30a 5.11，沒有改到切塊器、檢索器與評測集。

### 情境判定
Context B：首次提交 — 只有 Taylor 的指示「請協助查明不合格原因」與一則 🤖 交付評論，沒有先前的 🔍 報告。任務卡不是 AC 格式，驗證項目取自描述的方案 A、【要換的話】的限制與 Taylor 的評論。

### 驗證報告
1. ✅ 任務 log 連結
   - 驗證方式：process — 🤖 評論的【詳細紀錄】是 GitHub 網址（commit 1e93ca7…）加「第 1 段」；`git cat-file -e 1e93ca7c…:<log 檔>` 成功；檔裡第 1 段是「🤖 Handler（首次處理）」。
   - 證據：`git cat-file -e` 結束碼 0（印出 LOG_OK）；branch 與 origin 同步（`git status -sb` 沒有 ahead）。

2. ✅ 逐段分類沒命中的原因（方案 A），合計對得上 T30a 5.11
   - 驗證方式：code — 備份 Handler 的 `data/runs/v1v2/sanity-diagnosis/diagnosis.json` 後重跑 `PYTHONPATH=. uv run --group model python experiments/2026-11-24-s1-sanity-diagnosis/diagnose.py`（結束碼 0，約 56 秒）。
   - 證據（輸出的關鍵行）：
     ```
     必要段落 42 個
     - 有單一 chunk 完整覆蓋的：40
     - 沒有的：2（其中沒覆蓋的只有空白：0）
     - 原文逐字出現在 2 份以上文件的：3
     ## bm25：沒找到 12，重跑後第 1 名和 T30a 相同 42/42
       1 切斷: 2 / 2 原文逐字重複: 3 / 3 第 1 名是 10th: 2 / 4 同一份文件別處: 5
     ## dense：沒找到 19，重跑後第 1 名和 T30a 相同 42/42
       1: 2 / 2: 3 / 3: 6 / 4: 7 / 5: 1
     ## sparse：沒找到 7，重跑後第 1 名和 T30a 相同 42/42
       1: 2 / 2: 2 / 4: 2 / 5: 1
     ```
   - 每個沒命中的段落都有一個類別（各檢索器的類別合計 12、19、7）；T30a 的 `experiments/2026-11-24-v1-v2/README.md` 5.11 是 30/42、23/42、35/42，42 減去後正是 12、19、7。
   - 重跑產生的 diagnosis.json 與 Handler 留下的那一份完全相同（Python 的 `==` 比對為 True），結果可重現。

3. ✅ README 的數字與敘述和腳本輸出、程式行為一致（Doc 邏輯驗證）
   - 驗證方式：doc — 從 README 提取技術斷言，逐項對照重跑輸出、diagnosis.json、`diagnose.py`、`src/rules_lawyer/retrieval/bm25.py` 與評測集。一次性的核對腳本在 `temp/1220864291539785-s1-sanity/verify/`（check.py、check34.py、check34b.py，不進版控）。
   - 證據：
     - 3.1：文件分布 gw 35（core-rules 34＋rules-updates 1）、wahapedia 7；段落 token 中位數 35.5；目標 chunk 中位數 236；比例中位數 0.193、最小 0.058、最大 0.811；切斷 w40k-001#1 0.9438、w40k-008#1 0.8082；逐字重複 w40k-014#2（2 份，1 份 10th）、w40k-022#3（2 份，1 份 10th）、w40k-016#2（32 份，都是 11th）— 都與 README 相同。
     - 3.2：排第 1／前 3／前 10／不在前 100：bm25 29/35/38/0、dense 23/29/31/5、sparse 34/37/38/0；對照組 40/42、42/42、40/42，名次 [2, 2] — 相同。三個檢索器每次都回傳 100 筆（與「取前 100 名」相符）。
     - 3.3 的名次表：bm25 類別 3 [2, 7]、類別 4 [2, 2, 2, 11, 2]；dense 類別 3 [2, >100, >100, 3, 2, 82]、類別 4 [>100, >100, 54, 2, 2, 2, 10]、類別 5 [17]；sparse 類別 4 [2, 4]、類別 5 [3]；比例欄逐格相同。命中／沒命中的比例中位數 0.205/0.130、0.183/0.149、0.183/0.149 — 相同。
     - 第 1 節第 5 點：沒命中的第 1 名版次 bm25 10th 4、dense 10th 8、sparse 10th 1 — 相同。第 6 點：dense 不在前 100 的 5 段比例 0.09、0.09、0.15、0.24、0.28，落在 9%–28%。
     - 3.4：w40k-011#4 目標 85921–86818 與 80156–81053 都是 897 字元，difflib（autojunk=False）得到 8 個 1 對 1 的替換，全是非字母數字；BM25 兩者都是 129.3482，sparse 差 0.0044。評測集裡這一段的主要位置 page = 57、替代位置 page = 55；sanity 輸出的 coverage 是 primary 0.0、alt [1.0]、found True。w40k-022#3 目標 187–516 與 10th 同 ID 文件 187–518，只有一處替換（1 個 Pd 類字元換成 Lu、Po、Lu 三個字元）；BM25 都是 54.4291，sparse 差 0.0039。
     - 斷詞：`bm25.py` 第 42 行 `DEFAULT_TOKEN_PATTERN = r"(?u)\b\w\w+\b"`，bm25s 0.3.16 的 `tokenize` 預設值相同；單一字元不成詞，與同分的現象一致。同分的兩組裡排第 1 的 chunk 在 chunk 集合的順序都比較前面（276 < 287、12970 < 26933），與「依 chunk 的順序」相符。
     - 第 2 節的分類順序與 `categorize()`（diagnose.py 211–224 行）相同；norm（小寫、空白合併）、`\w+` 多重集合也與程式相同。
     - 第 6 節：評測集 version 0.2.0、sha256 1e82e38e…；chunk 集合 30,631 塊、fca36a13…；文字層雜湊 450eab0d… 與 T30a README 第 71 行相同。
   - README 自己標明是推測的兩處（dense 對短查詢較弱、第 55 與 57 頁重複刊載）沒有驗證，文件的寫法與事實相符（寫的是「推測」「沒有確認」）。

4. ✅ 不改切塊器、檢索器與評測集；不含語料原文
   - 驗證方式：code — `git diff --stat origin/develop...HEAD`。
   - 證據：只有 3 個檔（任務 log、`experiments/2026-11-24-s1-sanity-diagnosis/README.md` 128 行、`diagnose.py` 284 行）；`eval/dataset`、`src`、`scripts` 沒有變動。README 全文與腳本的標準輸出只有 ID、位置、數字；腳本把逐段結果寫到 `data/`（不進版控）。`ruff check` 與 `ruff format --check` 都通過。
   - 備註：本機的 `develop` 落後 origin，拿它當 base 會看到 63 個檔；以 `origin/develop` 為準。

### 結論
原因分析的交付物齊全，數字可以重現，文件敘述與程式一致。沒有要修正的項目。修改 sanity 定義屬於範圍外，Handler 已開 IceBox 建議。

### IceBox 建議
無（這一輪沒有新的驗收以外的發現；Handler 開的 https://app.asana.com/0/0/1220864319066685 沿用）
