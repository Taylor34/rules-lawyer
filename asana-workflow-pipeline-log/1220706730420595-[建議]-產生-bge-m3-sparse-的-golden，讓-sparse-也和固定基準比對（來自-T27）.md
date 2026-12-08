# [建議] 產生 bge-m3 sparse 的 golden，讓 sparse 也和固定基準比對（來自 T27）

- 任務：https://app.asana.com/0/0/1220706730420595
- GID：1220706730420595
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🔍 Verifier — 2026-11-20 16:14

- branch：chore/1220706730420595-verify-log（從 origin/develop 開，只放這份 log）
- 驗證的 commit：32889b10f723f7564adc205f5bce7df6308905dd（origin/develop，PR #52、#50 合併後）
- RESULT：PASS

### 摘要
通過 5/5 項，⚠️ 0 項，❌ 0 項。方案 B 已完成並合併進 develop：sparse golden 存在、CI 與本機模型測試都和它比對並通過。

### 情境判定
Context B：首次提交 — 沒有 🤖 評論，也沒有先前的驗證報告；任務由人完成（Taylor 評論「同意方案B」「已處理」，另有一則未署名評論說明方案 B 的執行方式調整）。人做的任務不驗「任務 log 連結」。

驗證項目取自任務描述的方案 B 與「要換的話」，以及 2026-11-20 評論調整後的執行方式（改用腳本、CI 與本機測試的容差、不比對完整排序）。

交付物位置由評論的分支名與 `gh pr list --search 1220706730420595` 推導：

- PR #50（`test/1220706730420595-sparse-golden`，MERGED 07:50Z）：`scripts/make_sparse_golden.py`、`scripts/README.md`、`tests/retrieval/test_sparse_golden.py`、`tests/retrieval/test_embedding_model.py`
- PR #52（`test/1220706730420595-sparse-golden-data`，MERGED 07:46Z）：`tests/golden/bge_m3_sparse.json`，commit c7ba67f，作者 Taylor（受保護路徑由人提交）
- PR #51：同一個 golden 分支，CLOSED 未合併

### 決策紀錄
- log 寫在新分支 `chore/1220706730420595-verify-log` — 兩個工作分支合併後已刪除，不能直接 push 到 develop；原本工作目錄停在 T27 的分支，把這張卡的 log 放進去會混在一起 — 替代：放 T27 分支 — 要換的話把這個 commit cherry-pick 到別的分支即可。這個分支只有 log 一個檔，要不要發 PR 併回 develop 由人決定，沒有發 PR。
- 「分數加 5e-4 會讓 CI 測試失敗」的反向檢查在記憶體裡做，不改 `tests/golden/` 的檔案 — 受保護路徑不能動。
- 評論與 PR 說明裡的兩個數字和實測不同（dense golden 大小、哪一個查詢的相鄰分差小於 atol），不判 ❌ 也不開 IceBox — 兩者都沒有寫進 repo 的文件，結論（sparse 比 dense 小、存在小於 atol 的相鄰分差）仍成立；記在結論裡供參考。

### 驗證報告
1. ✅ sparse golden 存在，內容是同一組假句子的官方輸出
   - 驗證方式：doc — 讀 `tests/golden/bge_m3_sparse.json` 的欄位，和 `tests/golden/cosine_topk.json` 比對
   - 證據：
     - `wc -c`：`bge_m3_sparse.json` 15521 bytes；`cosine_topk.json` 401350 bytes
     - 欄位：model=BAAI/bge-m3、model_revision=5617a9f61b028005a4858fdac845db406aefb181、package=FlagEmbedding==1.4.2、torch=2.15.0、transformers=5.23.0、use_fp16=True、max_length=512、atol=0.001、inputs_from=tests/golden/cosine_topk.json、docs 12、queries 3、doc_weights 12、query_weights 3、tokens 200、scores 3×12
     - `g['docs']==d['docs']` True、`g['queries']==d['queries']` True（和 dense golden 是同一組自寫假句子，沒有規則原文）
     - 檔案由 commit c7ba67f（作者 Taylor）經獨立的 PR #52 加入
2. ✅ 產生腳本只用 FlagEmbedding，不 import rules_lawyer
   - 驗證方式：code — 讀 `scripts/make_sparse_golden.py`
   - 證據：import 只有 argparse、importlib.metadata、json、sys、pathlib、numpy（第 17–23 行）與函式內的 FlagEmbedding、huggingface_hub（第 59–60 行）；`git grep rules_lawyer scripts/make_sparse_golden.py` 只命中 docstring。分數來自 `model.compute_lexical_matching_score`，權重來自 `model.encode(..., return_sparse=True)["lexical_weights"]`。
3. ✅ CI 測試和 golden 比對（`tests/retrieval/test_sparse_golden.py`，容差 1e-4）
   - 驗證方式：code — 執行測試，並在記憶體內重算
   - 證據：
     - `uv run pytest -q`：`744 passed, 1 skipped in 1.76s`
     - `uv run pytest -q tests/retrieval/test_sparse_golden.py -v`：`2 passed`
     - `uv run ruff check .`：`All checks passed!`
     - 重算 `sparse_scores(to_sparse_vector(golden 權重))` 與 golden 分數的最大差距：2.8796e-05（評論寫 2.88e-5，相符）
     - 反向檢查（記憶體內）：golden 分數 [0,0] 加 5e-4 後 `np.allclose(..., atol=1e-4)` 為 False，測試偵測得到
4. ✅ 本機模型測試新增權重與分數和 golden 比對（容差 1e-3）
   - 驗證方式：code — 讀 `tests/retrieval/test_embedding_model.py` 的 diff，並在本機 GPU（RTX 3060）執行
   - 證據：`HF_HUB_OFFLINE=1 uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0 pytest -m model -v tests/retrieval`
     ```
     test_sparse_scores_match_official PASSED
     test_sparse_golden_matches_settings PASSED
     test_sparse_weights_match_golden PASSED
     test_sparse_scores_match_golden PASSED
     8 passed, 44 deselected in 8.88s
     ```
     原本的即時比對（test_sparse_scores_match_official）保留。不比對完整排序的理由也核對過：golden 分數有 21 個 0（平手），Q2 正分文件的最小相鄰分差 0.00063 < atol 0.001。
5. ✅ `scripts/README.md` 的 make_sparse_golden.py 一節與腳本行為一致
   - 驗證方式：doc（邏輯驗證）— 逐項比對 README 的敘述與腳本
   - 證據：
     - 節的格式照 `scripts/CLAUDE.md`：用途、前置條件、用法與參數、冪等行為、輸出說明、會改動的外部物件，六節都有
     - 「已存在且沒有 `--force` 時不寫入、結束碼 1」：`uv run python scripts/make_sparse_golden.py` 印「錯誤：…bge_m3_sparse.json 已存在；要覆寫請加 --force」、exit=1，`git status --short` 無變更
     - 「`2` 參數錯誤」：`--bogus` → `error: unrecognized arguments: --bogus`、exit=2
     - 「版本和 dense golden 不同時報錯結束」：腳本第 63–71 行，return 1
     - 「`--out` 預設 tests/golden/bge_m3_sparse.json」：DEFAULT_OUT
     - 「覆寫前印出新舊分數與權重的最大差距」：`if args.out.exists():` 區塊印三行差距，在 write_text 之前
     - 「從本機 HF 快取解析出的 snapshot 目錄載入，model_revision 是實際用到的權重」：`snapshot_download` → `BGEM3FlagModel(str(model_dir))`、`model_dir.name`
     - 輸出欄位表 15 個欄位與 golden 實際的 key 完全對應；`doc_weights` 依 token id 排序（`sorted(..., key=int)`）；JSON `indent=2`、UTF-8
     - 沒有實際重跑 `--force` 覆寫（會寫受保護路徑），覆寫行為只讀程式確認

### 結論
方案 B 成立：sparse 有固定基準（官方輸出產生的 golden），CI 測轉換與打分數學，本機模型測試測權重與分數漂移，全部通過。沒有要修正的項目。

供參考、不影響結果（都只出現在評論與 PR 說明，沒有寫進 repo）：

- 評論寫 dense golden「約 306 KB」，實測 `cosine_topk.json` 是 401350 bytes（約 392 KB）；sparse 15.5 KB 相符，「sparse 比 dense 小」的更正仍成立。
- PR #50 說明寫「實測 Q1 有 0.0007」的相鄰分差，實測小於 atol 的是第二個查詢（0.00063），第一個查詢最小是 0.00179。

### IceBox 建議
無。（版本鎖不住的漂移來源已由人另開 https://app.asana.com/0/0/1220731660790007 ；FlagEmbedding、torch 改 dependency group 已有 https://app.asana.com/0/0/1220706475731706 ）
