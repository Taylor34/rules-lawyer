# T27 embedding 模組（bge-m3 dense 與 sparse）

- 任務：https://app.asana.com/0/0/1220413730306525
- GID：1220413730306525
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（首次處理） — 2026-11-19 22:45

- branch：feat/1220413730306525-embedding（從 origin/develop 2f84b17 開）
- 結果：送驗證

### 摘要
在 `src/rules_lawyer/retrieval/` 新增 bge-m3 embedding 模組（dense 與 sparse、max_length 上限與 batch 設定、截斷回報），純數學測試在 CI 跑（PR #46 全綠），模型整合測試在本機 GPU 跑 5 項全過：與 T16 golden 的分數誤差 2.36e-4（容差 1e-3），top-k 排序相同。

### 決策紀錄
- 預設 `max_length=2048`、`batch_size=8` — T16 建議的上限組合之一；切塊長度未定，先選截斷較少的 — 512／32（短文字較快但會截斷長切塊） — 改 `EmbeddingConfig` 預設值，已建的索引若受截斷影響要重建 — https://app.asana.com/0/0/1220706397848474 
- `max_length × batch_size ≤ 16,384` 在建立設定時就檢查，超過報錯；可用 `max_tokens_per_batch` 明確放寬 — T16 實測：一個 batch 的峰值由總 token 數決定 — 只寫文件不檢查；推論時才偵測 OOM — 改 `EmbeddingConfig.__post_init__`
- FlagEmbedding、torch 不加進專案依賴，本機用 `uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0`（與 T16 相同）；只把 `numpy>=2.5` 加進依賴（lock 裡原本就有 2.5.4，uv.lock 只多依賴關係 6 行） — CI 不必裝 torch，lock 不膨脹 — 新增 dependency group 鎖版本 — 改 pyproject.toml、uv.lock — https://app.asana.com/0/0/1220706475731706 
- 模型整合測試用 pytest marker `model` + `importorskip("FlagEmbedding")` + 沒有 CUDA 就 skip；不在 addopts 預設排除 — CI 自動 skip，本機加 `--with` 就會跑 — 用環境變數開關；預設 `-m "not model"` — 改 pyproject.toml 的 markers、測試檔開頭
- sparse 用 `dict[int, float]`（token id → 權重），鍵從 FlagEmbedding 的字串轉成 int — 簡單、與之後 pgvector `sparsevec` 的 id → 值對應 — scipy sparse 矩陣 — 改 `to_sparse_vector`、`sparse_scores`
- sparse 的整合測試和官方 `compute_lexical_matching_score` 比對，不和 golden 比 — T16 golden 只有 dense，`tests/golden/` 受保護不能新增 — 另產 sparse golden（需由人另開 PR） — 改 `tests/retrieval/test_embedding_model.py`
- `EmbeddingResult.truncated` 回報被截斷的輸入索引（多做一次 tokenize） — 避免長切塊被靜默截斷 — 不回報 — 改 `BgeM3Embedder.encode`
- 模型在第一次 `encode` 才載入（lazy import）；測試可用 `model=` 注入假模型 — 只用純數學的程式不必裝 FlagEmbedding — 建構時載入 — 改 `BgeM3Embedder.model`
- 只輸出 dense 與 sparse，不輸出 ColBERT 向量 — 卡上只要 dense 與 sparse — 加 `return_colbert_vecs` 選項 — 改 `BgeM3Embedder.encode`
- 卡上「未指定的技術選型在 PR 備註列出替代方案，由人裁決」：以上可逆的選型依先做原則先做，替代方案列在 PR #46 的「備註」表格。

### IceBox 建議
- [建議] 依實際切塊的 token 長度分佈決定 embedding 的預設 max_length 與 batch（來自 T27） — 推薦：切塊定案後量 p99 長度再定 — https://app.asana.com/0/0/1220706397848474 
- [建議] FlagEmbedding、torch 改成 uv dependency group 鎖版本，取代 uv run --with（來自 T27） — 推薦：改成 dependency group — https://app.asana.com/0/0/1220706475731706 

### 交付內容
- PR：https://github.com/Taylor34/rules-lawyer/pull/46 （base develop），commit 14d614a
- `src/rules_lawyer/retrieval/__init__.py`、`src/rules_lawyer/retrieval/embedding.py`
  - `EmbeddingConfig`（model_name、use_fp16、max_length、batch_size、max_tokens_per_batch、device）
  - `BgeM3Embedder.encode(texts) -> EmbeddingResult(dense, sparse, truncated)`、`count_tokens`
  - 純數學：`normalize_rows`、`cosine_matrix`、`dense_scores`、`sparse_dot`、`sparse_scores`、`top_k`、`to_sparse_vector`
- `tests/retrieval/test_embedding_math.py`：42 項（含參數化），CI 跑
- `tests/retrieval/test_embedding_model.py`：5 項，marker `model`，本機跑
- `pyproject.toml`：依賴加 `numpy>=2.5`；pytest markers 加 `model`。`uv.lock` 同步。

### 驗證方式
前提：`git checkout feat/1220413730306525-embedding`。模型測試需要 GPU（RTX 3060，`/usr/lib/wsl/lib/nvidia-smi` 確認沒有別人在用）與 HF 快取裡的 `BAAI/bge-m3`（`~/.cache/huggingface/hub/models--BAAI--bge-m3`，已存在）。

1. 純數學測試在 CI 跑：`gh pr checks 46` → 「pytest 與 ruff」「受保護路徑檢查」都 pass。本機同等指令 `uv sync --locked && uv run ruff check . && uv run pytest -q` → `629 passed, 1 skipped`（skip 的是 `test_embedding_model.py`，原因「模型整合測試需要 FlagEmbedding」）。
2. 模型整合測試在本機跑，與 T16 golden 容差 1e-3 且排序一致：`uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0 pytest -m model -v -p no:cacheprovider tests/retrieval` → `5 passed, 42 deselected`。其中 `test_dense_vectors_match_golden`、`test_dense_scores_and_ranking_match_golden` 用 golden 的 `atol`（1e-3）與 `topk`。
3. 有 max_length 上限與 batch 設定：看 `src/rules_lawyer/retrieval/embedding.py` 的 `EmbeddingConfig`（`max_length`、`batch_size`、`max_tokens_per_batch`，`__post_init__` 檢查上限 8,192 與總 token ≤ 16,384）；`BgeM3Embedder.encode` 把 `batch_size`、`max_length` 傳給 `BGEM3FlagModel.encode`（`test_embedder_converts_output_and_passes_config` 檢查傳入參數）。
4. 禁止事項：`git diff --name-only origin/develop..HEAD` 不含 `eval/dataset/`、`tests/golden/`、`notebooks/`；測試文字都是自寫假資料或 golden 裡既有的假句子，沒有語料原文。

### 過程與證據
CI（PR #46）：
```
pytest 與 ruff	pass	17s
受保護路徑檢查	pass	7s
```
本機模型整合測試：
```
tests/retrieval/test_embedding_model.py::test_golden_package_matches_installed PASSED
tests/retrieval/test_embedding_model.py::test_dense_vectors_match_golden PASSED
tests/retrieval/test_embedding_model.py::test_dense_scores_and_ranking_match_golden PASSED
tests/retrieval/test_embedding_model.py::test_sparse_scores_match_official PASSED
tests/retrieval/test_embedding_model.py::test_truncation_is_reported PASSED
======================= 5 passed, 42 deselected in 9.83s =======================
```
實際誤差（暫存腳本 /tmp/t27/measure.py，max_length 512、batch 32，同 golden 設定）：
```
dense doc_vecs max|diff| 0.0
dense query_vecs max|diff| 0.0
scores max|diff| 0.00023594873846377595      ← golden 的 scores 來自 compute_score，非向量內積
topk [[0, 1, 9], [3, 4, 5], [6, 7, 8]] golden [[0, 1, 9], [3, 4, 5], [6, 7, 8]]
sparse max|diff| 2.8796494007110596e-05       ← 官方以 float32 累加，這裡以 float64
sparse nnz per doc [32, 22, 19, 25, 26, 20, 22, 18, 14, 17, 18, 16]
peak allocated MiB 1095
```
執行前 nvidia-smi 整卡 2,376 MiB（Windows 桌面）。

### 未完成與假設
- sparse 沒有 golden（T16 golden 只有 dense），「與 golden 容差 1e-3 且排序一致」只對 dense 驗；sparse 改和官方實作比對（誤差 2.9e-5、完整排序一致）。假設這符合卡上的意思；要另產 sparse golden 需由人改 `tests/golden/`。
- 預設 max_length 2048 沒有依實際切塊長度量過（切塊策略未定），見 IceBox 建議。

## 2. 🔍 Verifier — 2026-11-19 22:51

- branch：feat/1220413730306525-embedding
- 驗證的 commit：351f253a73f093e0505842c5bd5736c9058dfcce（PR #46 的 headRefOid 相同）
- RESULT：PASS

### 摘要
通過 8/8 項，⚠️ 0 項，❌ 0 項。純數學測試在 CI 與本機都通過，本機 GPU 實跑模型整合測試 5 passed，dense 與 T16 golden 的分數誤差 2.36e-4（容差 1e-3）、top-3 排序相同。

### 情境判定
Context B：首次提交 — 評論只有一則 🤖 Handling Agent 的交付說明，沒有先前的 🔍 驗證報告；驗證項目從任務描述的驗收條件、分支與 PR、禁止事項取。

### 決策紀錄
- 驗證時 GPU 整卡已用約 8.3–8.5 GB、使用率 7–44%，照樣跑模型整合測試 — Windows 端 nvidia-smi.exe 只看到桌面應用程式（C+G：Steam、Chrome、Discord 等），沒有 compute 程序；空閒約 3.8 GB，T16 實測 512×32 程序增量 1,668 MiB，測試約 10 秒；卡上要求 verifier 實際執行 — 等 GPU 空閒再跑 — 無需更改
- 驗收條件「與 T16 golden 容差 1e-3 且排序一致」判定只適用 golden 有的 dense — golden 只有 dense，tests/golden/ 受保護不能新增；sparse 另和官方函式比對已涵蓋轉換正確性 — 判 ⚠️ 等人裁定 — 開 IceBox 建議 https://app.asana.com/0/0/1220706730420595 

### 驗證報告
1. ✅ 任務 log 連結
   - 驗證方式：process — 讀 🤖 評論的【詳細紀錄】、`git cat-file -e`、讀檔
   - 證據：連結為 `blob/351f253a73f093e0505842c5bd5736c9058dfcce/asana-workflow-pipeline-log/…md 第 1 段`；`git cat-file -e 351f253…:<log 檔>` 成功（EXISTS）；檔內 `## 1. 🤖 Handler（首次處理） — 2026-11-19 22:45`；commit 已在 origin（`git log origin/feat/1220413730306525-embedding` 最新為 351f253）。
2. ✅ 純數學測試在 CI 跑
   - 驗證方式：code — `gh pr checks 46`、`gh run view 44547292905 --log`、本機重跑
   - 證據：
     ```
     pytest 與 ruff	pass	14s
     受保護路徑檢查	pass	5s
     CI log：collected 629 items / 1 skipped
     CI log：tests/retrieval/test_embedding_math.py ................................. 
     CI log：629 passed, 1 skipped in 3.12s
     ```
     本機 `uv sync --locked && uv run ruff check . && uv run pytest -q -p no:cacheprovider` → `All checks passed!`、`629 passed, 1 skipped in 1.52s`；`pytest tests/retrieval/test_embedding_math.py` → `42 passed`。CI workflow `.github/workflows/ci.yml` 跑 `uv run pytest`（無 marker 過濾），模型測試因沒有 FlagEmbedding 被 importorskip。
3. ✅ 模型整合測試在本機跑：與 T16 golden 容差 1e-3 且排序一致
   - 驗證方式：code — 讀測試確認比對對象，再在本機 GPU 實跑
   - 證據：測試用 `golden["atol"]`（=0.001，rtol=0）比對 doc_vecs、query_vecs、scores，`top_k(scores, golden["k"])` 與 `golden["topk"]` 用 `assert_array_equal`。`HF_HUB_OFFLINE=1 uv run --with FlagEmbedding==1.4.2 --with torch==2.15.0 pytest -m model -v -p no:cacheprovider tests/retrieval`：
     ```
     test_golden_package_matches_installed PASSED
     test_dense_vectors_match_golden PASSED
     test_dense_scores_and_ranking_match_golden PASSED
     test_sparse_scores_match_official PASSED
     test_truncation_is_reported PASSED
     5 passed, 42 deselected in 9.29s
     ```
     另以 /tmp/t27v/measure.py（不進 repo）量實際值：
     ```
     doc_vecs max|diff| 0.0
     query_vecs max|diff| 0.0
     scores max|diff| 0.00023594873846377595 atol 0.001
     topk [[0, 1, 9], [3, 4, 5], [6, 7, 8]] golden [[0, 1, 9], [3, 4, 5], [6, 7, 8]]
     ```
     golden 只有 dense；sparse 和官方 `compute_lexical_matching_score` 比對（容差 1e-3、完整排序一致）。
4. ✅ 有 max_length 上限與 batch 設定
   - 驗證方式：code — 讀 `src/rules_lawyer/retrieval/embedding.py`
   - 證據：`EmbeddingConfig` 有 `max_length=2048`、`batch_size=8`、`max_tokens_per_batch=16_384`；`__post_init__` 檢查正整數、`max_length > MODEL_MAX_LENGTH(8192)` 報錯、`max_length × batch_size > max_tokens_per_batch` 報錯；`BgeM3Embedder.encode` 呼叫 `self.model.encode(texts, batch_size=cfg.batch_size, max_length=cfg.max_length, ...)`，建構 `BGEM3FlagModel` 時也傳 `batch_size`、`query_max_length`、`passage_max_length`（FlagEmbedding 1.4.2 m3.py 第 66–68 行有這些參數）。
5. ✅ 輸出位置 src/rules_lawyer/retrieval/
   - 驗證方式：code — `git diff --stat origin/develop...HEAD`
   - 證據：程式只新增 `src/rules_lawyer/retrieval/__init__.py`（44 行）、`embedding.py`（269 行）；其餘為 tests/retrieval/、pyproject.toml、uv.lock、任務 log。
6. ✅ 分支與 PR
   - 驗證方式：process — `gh pr view 46`、`git log`
   - 證據：branch `feat/1220413730306525-embedding`（類型/GID-簡述）；PR #46 base `develop`、state OPEN、head 351f253；commit 14d614a 有 `Asana-Task: 1220413730306525` trailer；🤖 評論附 PR 連結；`gh pr checks 46` 全 pass。「開始前工作目錄須乾淨」是過去狀態，無法事後驗證；目前 `git status --short` 為空。
7. ✅ 禁止事項
   - 驗證方式：code — `git diff --name-only origin/develop...HEAD | grep -E '^(eval/dataset|tests/golden|notebooks)/'`、讀測試文字
   - 證據：grep 無輸出（no protected paths）；CI「受保護路徑檢查」pass。測試文字為自寫假資料（test_embedding_math 用簡單詞、模型測試用 golden 既有的假句子與 "The quick brown fox…"），沒有語料原文；data/、experiments/ 沒有變更。
8. ✅ 未指定選型在 PR 備註列出替代方案（含 Doc 邏輯驗證）
   - 驗證方式：doc — 讀 PR #46 說明與模組 docstring，逐項和程式、FlagEmbedding 原始碼、T16 實測比對
   - 證據：PR 有「備註：卡上未指定的選型（替代方案，請裁決）」表格 5 項（預設 max_length／batch、安裝方式、sparse 表示、sparse golden、載入時機）。邏輯比對：
     - 「特殊 token（CLS、EOS、PAD、UNK）與權重 ≤ 0 不收、重複 token 取最大」— FlagEmbedding m3.py 第 354–368 行 `_process_token_weights` 相符 ✅
     - 「sparse_dot 與 compute_lexical_matching_score 相同」— m3.py 第 149–154 行為共同 token 權重乘積和，相符 ✅
     - 「top_k stable，同分索引小的在前」— `np.argsort(-scores, kind="stable")` 相符 ✅
     - 「T16 建議 ≤ 16,384 token、程序增量約 1.7GB、2048×8 是建議組合之一」— experiments/2026-11-19-local-inference/README.md 第 54、64 行（2048×8 程序增量 1,668 MiB）相符 ✅
     - 「max_length 上限 8,192、超過總 token 報錯」— `__post_init__` 相符 ✅
     - 「FlagEmbedding 第一次 encode 才 import」— `model` property 內 lazy import 相符 ✅

### 結論
全部驗收條件成立：純數學測試在 CI 跑且全綠，本機模型整合測試實跑通過，dense 與 T16 golden 誤差 2.36e-4 在容差 1e-3 內、排序一致，max_length 上限與 batch 設定齊全，未碰受保護路徑。

### IceBox 建議
- [建議] 產生 bge-m3 sparse 的 golden，讓 sparse 也和固定基準比對（來自 T27） — 推薦：由人另產 sparse golden — https://app.asana.com/0/0/1220706730420595 
