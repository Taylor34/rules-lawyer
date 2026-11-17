# CI 運作說明

本文件說明 `.github/workflows/ci.yml` 做了什麼、為什麼這樣做，以及目前擋不住什麼。

- 檢查腳本的參數與輸出格式見 [scripts/README.md](../scripts/README.md) 的 `check_protected_paths.py` 一節，這裡不重複。
- 內容依 2026-11-17 的 `develop`（PR #32 合併後）撰寫。修改 CI 時請一併更新本文件。

## 1. 定位

CI 在本專案有兩個角色：

| 角色 | 對應 job | 說明 |
|---|---|---|
| 品質檢查 | `test` | 跑 ruff 與 pytest，確認程式碼可安裝、通過 lint 與測試 |
| 評測集保護的伺服器端檢查 | `protected-paths` | 檢查 PR 是否讓 bot 動到受保護路徑 |

第二個角色是本專案特有的。handler 的目標是讓測試通過，而 recall@k 由評測集計算；agent 若能改評測集，就能在不改善檢索的情況下拉高分數。因此保護分成兩層：

| 層 | 位置 | 做法 | 性質 |
|---|---|---|---|
| 客戶端 | `.claude/settings.json` | `permissions.deny` 禁止 Edit `eval/dataset/**`、`tests/golden/**`、`notebooks/**` | 防誤觸；只對 Claude Code 的 Edit 工具有效，用 shell 寫檔不受限 |
| 伺服器端 | CI 的 `protected-paths` job | 依 PR 的 diff 與 commit 作者判斷 | 不依賴 agent 端設定 |

類比遊戲伺服器：客戶端檢查是為了體驗，判定以伺服器為準。但伺服器端這一層目前仍有缺口，見第 6 節。

## 2. 觸發條件

- **只在 PR 的 base 是 `develop` 時執行**（`on.pull_request.branches: [develop]`）。
- 以下情況不會執行：
  - 直接 push 到任何分支（沒有 `push` 觸發）。
  - `develop` → `main` 的 PR。
- 同一個 PR 有新的 push 時，進行中的舊 run 會被取消（`concurrency` 以 PR 編號分組，`cancel-in-progress: true`）。
- workflow 的權限是 `contents: read`，不能寫入 repo、不能留言。

## 3. 流程

```mermaid
flowchart TD
    PR[PR 到 develop<br>開啟或有新的 push] --> T[job: test]
    PR --> P[job: protected-paths]

    T --> T1[checkout]
    T1 --> T2[安裝 uv 0.13.7]
    T2 --> T3[uv sync --locked]
    T3 --> T4[ruff check]
    T4 --> T5[pytest]

    P --> P1[checkout 完整歷史]
    P1 --> P2[git diff：變更檔案清單<br>git log：commit 作者清單]
    P2 --> P3[check_protected_paths.py]

    T5 --> R[PR 的檢查結果]
    P3 --> R
    R --> H[人審查後合併]
```

兩個 job 平行執行、互不依賴。最近 15 次 run 的總時間為 13～26 秒。

## 4. job：test

| 步驟 | 指令 | 說明 |
|---|---|---|
| checkout | `actions/checkout@v7` | 預設的淺層 checkout |
| 安裝 uv | `astral-sh/setup-uv@v10.3.3`，uv `0.13.7` | setup-uv 沒有浮動的 major tag，必須寫完整版本；uv 版本與本機一致 |
| 安裝依賴 | `uv sync --locked` | `uv.lock` 與 `pyproject.toml` 不一致時直接失敗，不會自動更新 lock |
| lint | `uv run ruff check --output-format=github .` | 違規會以 annotation 標在 PR 的 diff 上 |
| 測試 | `uv run pytest` | 跑 `tests/` 全部測試 |

### 4.1 ruff 的範圍

- 規則：ruff 預設（E4、E7、E9、F）加上 W、I、B、UP。不啟用 E501（行長）。
- `notebooks/` 不檢查。
- `scripts/**/*.py` 與 `docs/index.py` 以 Python 3.9 為目標版本，因為它們由系統的 `python3` 直接執行，不經 uv 環境。
- **只跑 `ruff check`，沒有跑 `ruff format --check`**，所以格式不一致不會讓 CI 失敗。

### 4.2 pytest 目前涵蓋的內容

| 測試 | 驗證什麼 |
|---|---|
| `tests/test_smoke.py` | 套件可安裝、可 import |
| `tests/test_dependency_direction.py` | `retrieval`、`ingest` 不得 import `mcp_server`（用 ast 靜態掃描；子套件尚未建立時 skip） |
| `tests/test_check_protected_paths.py` | 受保護路徑檢查腳本本身的規則 |
| `tests/test_export_pipeline_log.py` | pipeline 行為數據匯出腳本 |
| `tests/eval_harness/` | 評測集的 schema、loader、validator、位置計算、CLI |
| `tests/ingest/` | PDF 與 Wahapedia CSV 的文字層抽取 |

共約 260 個測試函式。兩個特性：

- **全部使用自己寫的假資料**。真實語料放在 `data/`，不進版控，CI 上也沒有。
- **不需要 GPU 與模型**。之後 embedding（T27）的純數學測試在 CI 跑，模型整合測試只在本機跑。

也就是說，CI 綠燈代表「程式邏輯在假資料上正確」，不代表「在真實語料上的檢索品質沒有退步」。後者要靠本機的評測。

## 5. job：protected-paths

### 5.1 做法

1. 以 `fetch-depth: 0` checkout 完整歷史，才能比較 base 與 head。
2. 用 git 產生兩份清單，寫到 `$RUNNER_TEMP`：
   - 變更檔案：`git diff -z --no-renames --name-only "$BASE_SHA...$HEAD_SHA"`
   - commit 作者：`git log -z --format='%an <%ae>' "$BASE_SHA..$HEAD_SHA"`
3. 把兩份清單交給 `python3 -I scripts/check_protected_paths.py --null`，腳本依規則回傳通過或失敗。

幾個細節的理由：

| 細節 | 理由 |
|---|---|
| diff 用三個點（`...`） | 從 merge base 比較，只算這個 PR 自己的變更，不受 `develop` 後續新 commit 影響 |
| `--no-renames` | 改名時同時列出舊路徑與新路徑，避免把檔案改名移出受保護路徑時漏判 |
| `-z` 與 `--null` | 以 NUL 分隔，路徑含空白或中文時 git 不會加引號 |
| git 與判斷邏輯分開 | 腳本只吃兩份清單、不呼叫 git，所以規則可以用單元測試驗證 |
| `python3 -I` | 隔離模式，不受環境變數與目前目錄的模組影響；腳本只用標準函式庫 |

### 5.2 規則

設定在 `.github/protected-paths.json`：受保護路徑為 `eval/dataset/`、`tests/golden/`、`notebooks/`，bot 作者為 `Spark-of-Taylor`（以 email 比對）。

| 情況 | 結果 |
|---|---|
| PR 內有 bot 的 commit，且 PR 動到受保護路徑 | 失敗 |
| 同一個 PR 同時動到受保護路徑與其他路徑（不論作者） | 失敗 |
| 動到受保護路徑，但作者清單是空的 | 失敗 |
| 人只動受保護路徑 | 通過 |
| 完全不動受保護路徑 | 通過 |

- 以 PR 整體判斷，不追究是哪一個 commit 動的。
- 第二條規則的用意：評測集的變更必須單獨開 PR，審查時不會被夾在其他程式碼變更裡。
- 失敗時原因會以 `::error` annotation 顯示在 PR 的檢查摘要。

## 6. 已知限制

以下是讀完 workflow 與腳本後確認的缺口，依影響程度排序。

### 6.1 CI 失敗不會擋住合併

- repo 是 private 且在 GitHub 免費方案上，branch protection 與 rulesets 都無法啟用（查詢 API 回傳 403，要求升級 Pro 或公開 repo）。
- 因此沒有 required status check：CI 紅燈時，合併按鈕仍然可按，也可以直接 push 到 `develop`。
- 目前擋住合併的是流程約定：PR 由人審查後合併，任務卡要求 `gh pr checks` 全綠。
- 解法：repo 公開或升級方案後，把兩個 job 設為 `develop` 的 required check。

### 6.2 檢查腳本與設定來自 PR 本身

- `protected-paths` job checkout 的是 PR 的內容，所以執行的 `scripts/check_protected_paths.py` 與讀取的 `.github/protected-paths.json` 都是 **PR 修改後的版本**。`ci.yml` 也一樣。
- 同一個 PR 若把檢查腳本改成永遠通過，或把 bot 從設定檔移除，再去改 `eval/dataset/`，CI 會是綠燈。
- 這三個檔案本身不在受保護路徑內。
- 目前靠人審查時注意這三個檔案的 diff。
- 可能的解法（尚未實作）：腳本與設定改從 base 分支取得（另外 checkout `base.sha`），或把這三個檔案也納入檢查。

### 6.3 bot 的判斷依賴 commit 作者 email

- 作者 email 來自 commit 端的 git 設定，不是 GitHub 驗證過的身分。agent 的環境若用了別的 `user.email`，commit 就會被視為人的。
- 這條規則防的是「設定正確的 bot 誤改評測集」，防不了刻意偽造。

### 6.4 沒有檢查的項目

| 項目 | 現況 |
|---|---|
| `docs/index.html` 是否最新 | 沒有在 CI 跑 `python3 docs/index.py --check`，靠 hook 與 commit 前手動檢查 |
| 程式碼格式 | 沒有 `ruff format --check` |
| 型別檢查 | 沒有 |
| commit 訊息格式、`Asana-Task` trailer、分支命名 | 沒有 |
| 評測集內容（`eval/dataset/w40k.toml`）的 validator | 沒有；validator 的位置檢查需要文字層，而文字層不在 CI |
| `develop` → `main` 的 PR | 不觸發 CI |

### 6.5 其他

- action 以 tag 指定版本（`@v7`、`@v10.3.3`），不是 commit SHA。tag 可以被移動，供應鏈風險較高；個人專案目前接受。

## 7. 在本機重現

`test` job：

```sh
uv sync --locked
uv run ruff check .
uv run pytest
```

`protected-paths` job（檢查目前分支相對 `origin/develop` 的變更）：

```sh
git diff -z --no-renames --name-only origin/develop...HEAD > /tmp/changed-files
git log -z --format='%an <%ae>' origin/develop..HEAD > /tmp/commit-authors
python3 -I scripts/check_protected_paths.py -z --files-from /tmp/changed-files --authors-from /tmp/commit-authors
```

查看 PR 的 CI 結果：

```sh
gh pr checks <PR 編號>
```

## 8. 修改 CI 時要同步的地方

| 修改 | 要同步 |
|---|---|
| 新增或移除受保護路徑 | `.github/protected-paths.json`、`.claude/settings.json` 的 deny 規則、根目錄 `CLAUDE.md`、`scripts/README.md`、本文件 5.2 |
| 新增 bot 帳號 | `.github/protected-paths.json`、本文件 5.2 |
| 升級 uv | `ci.yml` 的 `version`、`pyproject.toml` 的 `build-system`、`uv.lock` |
| 新增 job 或檢查項目 | `ci.yml` 開頭的註解、本文件第 3、4、6.4 節 |
