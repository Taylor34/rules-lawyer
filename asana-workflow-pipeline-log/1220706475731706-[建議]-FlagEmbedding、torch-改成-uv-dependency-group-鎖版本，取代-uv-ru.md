# [建議] FlagEmbedding、torch 改成 uv dependency group 鎖版本，取代 uv run --with（來自 T27）

- 任務：https://app.asana.com/0/0/1220706475731706
- GID：1220706475731706
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🔍 Verifier — 2026-11-20 16:45

- branch：chore/1220706475731706-verify-log（從 origin/develop 開，只放這份 log）
- 驗證的 commit：81328cf18875bae609506591d1539449ea025750（origin/develop，PR #53 的 merge commit；交付的 commit 是 9e43f3b）
- RESULT：PASS

### 摘要
通過 6/6 項，⚠️ 0 項，❌ 0 項。方案 B 已照卡上的「要換的話」做完並合併進 develop，鎖定的版本與 golden 相同，CI 的安裝計畫不含 model group。

### 情境判定
Context B：首次提交。沒有 🤖 Handler 評論，Taylor 於 2026-11-20 留言「已處理」，是人做完送驗；因此不驗「任務 log 連結」這個固定項目。交付物從 GitHub 找到：PR #53（分支 `chore/1220706475731706-model-dependency-group`，已合併進 develop）。驗收條件取自任務描述的【AI 推薦】（方案 B）、【要換的話】，以及 2026-11-20 評論追加的「scripts/README.md 的指令一起更新」。

### 決策紀錄
- log 寫在新分支 `chore/1220706475731706-verify-log` — 交付的分支已合併並刪除，develop 不能直接 commit — 替代方案：沿用啟動時所在的 `chore/1220706730420595-verify-log`（那是另一張任務的 log 分支，會混在一起） — 要換的話把這個 commit cherry-pick 到別的分支即可。
- 驗證時實際安裝了 model group 再還原 — 文件寫的指令要實際跑過才算驗過 — 替代方案：只看 `--dry-run` — 驗完已執行 `uv sync --locked` 還原（`import torch` 回到 ModuleNotFoundError）。
- measure_vram.py 只跑 `--help`，沒有重跑完整量測 — 任務卡只要求更新指令，完整量測要 20 分鐘常駐並佔用 GPU — 要補的話照 experiments README 的指令重跑。

### 驗證報告
1. ✅ pyproject.toml 新增 dependency group
   - 驗證方式：code — `git diff 32889b1 81328cf -- pyproject.toml`
   - 證據：`[dependency-groups]` 新增 `model = ["FlagEmbedding==1.4.2", "torch==2.15.0"]`，不在 `dev` 裡；`pyproject.toml` 沒有 `[tool.uv] default-groups`，所以預設只裝 `dev`。
2. ✅ uv.lock 鎖住全部版本（含間接依賴）
   - 驗證方式：code — `uv lock --check`、grep uv.lock、比對 golden
   - 證據：`uv lock --check` → `Resolved 157 packages`，結束碼 0。uv.lock：flagembedding 1.4.2、torch 2.15.0、transformers 5.23.0。`tests/golden/bge_m3_sparse.json` 記錄 torch 2.15.0、transformers 5.23.0，相同。裝好後實際 import 的版本：`2.15.0+cu132 5.23.0 1.4.2`。
3. ✅ CI 的 uv sync --locked 不會裝到 model group
   - 驗證方式：code — 讀 `.github/workflows/ci.yml`，跑 `uv sync --locked --dry-run`
   - 證據：ci.yml 第 30 行 `uv sync --locked`、第 36 行 `uv run pytest`，都沒有 `--group`。`uv sync --locked --dry-run 2>&1 | grep -i -c -E "torch|nvidia|flagembedding|transformers"` → `0`。還原成 CI 環境後 `uv run pytest -q` → `744 passed, 1 skipped`；`uv run ruff check .` → `All checks passed!`。
4. ✅ tests/retrieval/test_embedding_model.py 的指令已更新，而且跑得起來
   - 驗證方式：doc＋code — 讀 diff，照新指令執行
   - 證據：docstring 改成 `uv run --group model pytest -m model -v`。`HF_HUB_OFFLINE=1 uv run --locked --group model pytest -m model tests/retrieval` → `8 passed, 44 deselected in 13.61s`。`src/rules_lawyer/retrieval/embedding.py` 的錯誤訊息、`pyproject.toml` 的 marker 註解也同步改了。
5. ✅ experiments/2026-11-19-local-inference/README.md 的指令已更新
   - 驗證方式：doc — 讀 diff；邏輯驗證：照新指令啟動腳本
   - 證據：兩處指令改成 `uv run --group model python experiments/2026-11-19-local-inference/measure_vram.py …`，第 26 行保留「量測當時用 `--with`」的紀錄並寫明鎖住的版本和環境表相同（表上的版本與 uv.lock 一致，見第 2 項）。`uv run --locked --group model python experiments/2026-11-19-local-inference/measure_vram.py --help` 正常印出 usage（`--out`、`--max-lengths`、`--batches`、`--hold` 都在）。新指令拿掉 `--python 3.14`：`requires-python = ">=3.14,<3.15"`，專案環境本來就是 3.14，不影響。完整量測沒有重跑（見決策紀錄）。
6. ✅ scripts/make_sparse_golden.py 與 scripts/README.md 的指令已更新（評論追加）
   - 驗證方式：doc — 讀 diff；邏輯驗證：照新指令重產 golden
   - 證據：`HF_HUB_OFFLINE=1 uv run --locked --group model python scripts/make_sparse_golden.py --out <暫存檔>`，輸出與 `tests/golden/bge_m3_sparse.json` 的 sha256 都是 `1c1da7b1…85f01aa4`，`cmp` 相同。全 repo 搜尋 `--with`（排除 .venv、data、log 目錄）：只剩 experiments README 第 26 行的歷史紀錄，以及 `experiments/2026-11-12-pdf-parser/compare.py`（PDF 解析器比較，和這張卡無關）。

### 結論
驗收條件全部成立，沒有要修正的項目。PR #53 已由人合併進 develop。

### IceBox 建議
無
