# scripts

開發與維運用的工具腳本。這些腳本不屬於 `rules_lawyer` 套件，不會被產品程式碼 import。

規則：新增、修改（用法或參數變動）或刪除工具時，必須同步更新本檔，每個工具一節（見 `scripts/CLAUDE.md`）。

只用標準函式庫的腳本用 `python3 -I` 執行；需要第三方套件的腳本，依該工具「前置條件」的說明執行。

## asana_setup.py

### 用途

為 Asana 專案建立 pipeline 需要的區段與 workspace tag，讓 handler / verifier 有固定的看板結構可用。

- 區段：To Do → Doing → Verification → Done
- tag：`agent`、`hands-on`、`decision`、`review`

區段與 tag 清單定義在腳本頂端的常數 `SECTIONS`、`TAGS`。

### 前置條件

- Python 3（只用標準函式庫）。
- Asana PAT（bot 帳號 Taylor_bot），來源依序為：
  1. 環境變數 `ASANA_PAT`
  2. `~/.asana-pipeline/.env` 的 `ASANA_PAT=` 一行
- 設定 PAT：在自己的終端機執行（不要在 Claude 的 Bash 工具裡執行，避免 token 進入對話）：

  ```sh
  python3 ~/.claude/plugins/cache/taylor-marketplace/asana-tools/1.19.4/scripts/asana_pipeline.py set-token
  ```

- token 只存在記憶體中的 Authorization 標頭，不會被輸出、寫檔或放進指令列參數。

### 用法與參數

```sh
python3 -I scripts/asana_setup.py [--project <GID>] [--dry-run]
```

| 參數 | 說明 |
|---|---|
| `--project <GID>` | 目標專案 GID。預設為 rules-lawyer 專案 `1220196655459846`。workspace 從專案資料查出，不需另外指定。 |
| `--dry-run` | 只讀取 API，列出會做哪些變更，不寫入。 |

建議先跑 `--dry-run`，確認變更內容再實際執行。

### 冪等行為

可重跑，已存在的不會重做。

- 區段：
  - 已存在（名稱完全相同）就略過。
  - `To Do` 不存在時，若專案有 Asana 預設名稱的空區段（「未命名區段」或 "Untitled section"）就改名沿用；否則新增，放在既有區段之前。
  - 其餘區段不存在時新增，並依順序插入在前一個區段之後。
  - 不會刪除或重排既有區段；順序與預期不同時只印出警告。
- tag：
  - 在 workspace 內找同名 tag，已存在就略過。列 tag 會處理分頁（`next_page.offset`），不會漏看第 100 筆之後的 tag。
  - 不存在才建立，並指定顏色。已存在的 tag 不會改色。

### 輸出說明

每一項依序輸出結果：

- `已存在，略過`：Asana 上已有，未做任何事。
- `已改名`：沿用預設空區段並改名為 To Do（dry-run 時顯示 `會改名`）。
- `已建立`：新建（dry-run 時顯示 `會建立`）。

最後一行為摘要：

- `結果：沒有任何變更`：全部已存在。
- `結果：共 N 項變更`：實際寫入了 N 項。
- `結果：dry-run，會有 N 項變更（未寫入）`：dry-run 的預覽。

之後會讀回並列出區段（依專案內順序）與 tag 的名稱與 GID。

HTTP 錯誤時會印出狀態碼與回應摘要（不含 token），並以非 0 結束。

### 會改動的 Asana 物件

- 讀取：目前 token 身分、專案、專案的區段、workspace 的 tag。
- 寫入（僅在缺少時）：
  - 專案的區段：改名或新增。
  - workspace 層級的 tag：新增。tag 屬於 workspace，不限於單一專案。
- 不會刪除任何物件，也不會動任務。

## asana_create_tasks.py

### 用途

依開發計畫（`docs/plan.md` v1.1 第 5 節）在 Asana 專案建立任務：T00–T45 與 C1–C5 milestone，共 51 張。每張任務會設定名稱、說明、到期日、tag、區段（To Do）、指派與 dependency。

- tag：agent、hands-on、decision、review（milestone 用 decision）。
- 指派：人的任務與 milestone 指派給 `--assign-to`。
- **🤖（agent）任務一律不指派。** pipeline 只接「指派給 bot」的任務，而且不看 dependency；agent 任務要由人在前置任務完成、確認可以開跑時，再手動指派給 bot。
- dependency：依資料中的前置任務設定。

任務資料集中在腳本的「任務資料」區塊（`add(...)` 呼叫），與程式邏輯分開。資料對應 `docs/plan.md` v1.1；plan 改版時要同步更新該區塊。

### 前置條件

- Python 3（只用標準函式庫）。
- Asana PAT（bot 帳號 Taylor_bot），來源依序為：
  1. 環境變數 `ASANA_PAT`
  2. `~/.asana-pipeline/.env` 的 `ASANA_PAT=` 一行
  - 設定方式見 `asana_setup.py` 一節；token 只存在記憶體中的 Authorization 標頭，不會被輸出、寫檔或放進指令列參數。
- 專案已有 `To Do` 區段，workspace 已有 `agent`、`hands-on`、`decision`、`review` 四個 tag。**先執行 `scripts/asana_setup.py`** 建立。腳本依名稱查出這些 GID，找不到就報錯並結束，不會建立任何任務。
- workspace 從專案資料查出，不需另外指定。

### 用法與參數

```sh
python3 -I scripts/asana_create_tasks.py [--project <GID>] [--assign-to <user GID 或 email>] \
    [--gids-out <路徑>] [--dry-run]
```

| 參數 | 說明 |
|---|---|
| `--project <GID>` | 目標專案 GID。預設為 rules-lawyer 專案 `1220196655459846`。 |
| `--assign-to <user GID 或 email>` | 人的任務與 milestone 的指派對象。預設為 Taylor `1220196927621449`。腳本會先查該使用者是否存在，查不到就結束。agent 任務不受此參數影響（一律不指派）。 |
| `--gids-out <路徑>` | 另存「編號 → GID」JSON。建議放 `data/`（不進版控），例如 `data/asana_task_gids.json`。上層目錄不存在時會建立。dry-run 時不寫檔。不指定就只印到 stdout。 |
| `--dry-run` | 只讀取 API，列出會建立的任務與 dependency，不寫入。 |

範例：

```sh
# 先 dry-run，確認會建立哪些任務
python3 -I scripts/asana_create_tasks.py --dry-run

# 實際執行
python3 -I scripts/asana_create_tasks.py

# 指定專案與指派對象（GID 或 email 皆可）
python3 -I scripts/asana_create_tasks.py --project 1234567890123456 --assign-to someone@example.com

# 同時把「編號 → GID」存成檔案
python3 -I scripts/asana_create_tasks.py --gids-out data/asana_task_gids.json
```

### 冪等行為

可重跑，已存在的不會重做。

- 任務：以編號前綴（名稱第一個空白前的字串，例如 `T00`、`C1`）判斷。專案內已有同前綴的任務（含已完成的）就略過，**不會更新其內容**。
- dependency：只對本次新建的任務設定。已存在的任務不會被讀取或修改 dependency。
  - 注意：若新建的任務 dependency 設定失敗（腳本會印出並以非 0 結束），重跑時該任務已被視為存在，不會自動補設，需在 Asana 上手動補。
- 建立或設定單一任務失敗時，會印出錯誤並繼續處理其他任務，最後以非 0 結束。
- 專案內有不在資料中的任務（例如手動新增的）時，會被忽略，不影響結果。

### 輸出說明

依序輸出：

- 目前 token 身分、專案與 workspace、指派對象、`To Do` 區段與四個 tag 的 GID。
- 逐張任務的結果：
  - `已存在，略過`：Asana 上已有同編號的任務，未做任何事。
  - `已建立`：新建（dry-run 時顯示 `會建立`，並列出 tag、到期日、指派方式與前置任務）。
  - `建立失敗`：HTTP 錯誤，附狀態碼與回應摘要（不含 token）。
- dependency 的設定結果（只涵蓋本次新建的任務）。
- 摘要：`結果：已建立 N 張，已存在略過 M 張，建立失敗 K 張，dependency 失敗 J 張`。dry-run 時 N 為「會建立」的張數，並標註未寫入。全部已存在時 N 為 0。
- `編號 → GID`：列出計畫內每個編號對應的 GID（dry-run 時，尚未建立的顯示 `(dry-run)`；建立失敗的顯示 `（未建立）`）。給 `--gids-out` 時另存成 JSON 檔，並印出路徑。

結束碼：有建立失敗或 dependency 失敗時為 1；連線或 API 錯誤時為非 0；其餘為 0。

### 要新增或細化任務時改哪裡

改腳本內「任務資料」區塊（檔案上半部，標有 `任務資料` 的註解之後），不必動「程式邏輯」區塊：

- 新增任務：加一行 `add(編號, 類型, 名稱, 到期日, 工時, 目標, deps=..., accept=...)`。欄位說明在該區塊開頭的註解。
- 細化 D7–10 的粗粒度任務（C3 時）：把 `COARSE` 迴圈裡該編號的項目移出，改寫成獨立的 `add(...)`，補上 `goal`、`deps`、`accept`、`tech`、`out`。
- 共用的分支與 PR 規則、禁止事項、milestone 檢查項分別在 `BRANCH_PR`、`FORBID`、`CHECK`。
- 限制：已存在於 Asana 的任務不會被更新。改資料只影響「尚未建立」的任務；已建立的任務（例如 D7–10 的粗粒度任務）要細化，請直接在 Asana 上改，或先在 Asana 刪除該任務再重跑本腳本（注意刪除會丟失評論與紀錄）。

### 會改動的 Asana 物件

- 讀取：目前 token 身分、專案、指派對象、專案的區段、workspace 的 tag、專案內的任務清單。
- 寫入（僅在缺少時，dry-run 不寫）：
  - 專案內的任務：新增（含說明、到期日、tag、區段、指派；milestone 任務類型為 milestone）。
    - 2026-12-02 註：Asana 免費方案不能建 milestone。C1–C5 還在專案內時重跑會略過它們；不在的話，建立 milestone 那一步會失敗。C2–C5 已決定不做（`docs/plan.md` 4.2），要重跑請先把 C 開頭的任務資料拿掉，或把 `kind` 改成 `decision`。
  - 新建任務的 dependency：新增。
- 不會建立區段或 tag（缺少時報錯，請用 `asana_setup.py`），不會修改或刪除任何既有物件。

## wahapedia_snapshot.py

### 用途

下載 Wahapedia 的 40k 匯出資料（`|` 分隔的 CSV，以 ID 互相連結）到 `data/`，存成不可變的快照，並寫出 manifest（逐檔 URL、大小、sha256、列數）。

- Wahapedia 會原地更新匯出檔、不保留舊版，所以快照目錄以 `Last_update.csv` 的時間戳命名：`<out>/<版次>ed/<YYYYMMDDTHHMMSS>/`。
- 要下載的 CSV 清單從該版次的規格檔 `Export Data Specs.xlsx` 的超連結取得，規格檔本身也存進快照。
- 語料設定與盤點見 `corpora/w40k/`。

### 前置條件

- Python 3（只用標準函式庫）。
- 可連到 `https://wahapedia.ru/`。不需要 token。

### 用法與參數

```sh
python3 -I scripts/wahapedia_snapshot.py [--edition {10,11}] [--out <目錄>] [--delay <秒>]
```

| 參數 | 說明 |
|---|---|
| `--edition {10,11}` | 要下載的版次，可重複指定（例如 `--edition 11 --edition 10`）。預設 11 與 10。 |
| `--out <目錄>` | 快照根目錄，預設 `data/w40k/wahapedia`（相對於目前目錄，請在 repo 根目錄執行）。不存在時會建立。 |
| `--delay <秒>` | 每個檔案之間等待的秒數，預設 1.0，避免對網站造成負擔。 |

### 冪等行為

可重跑，不會覆蓋既有快照。

- 先讀 `Last_update.csv`，對應的快照目錄已有 `manifest.json` 就略過。
- 檔案先下載到 `<out>/.tmp-*` 暫存目錄，全部完成後才改名成快照目錄；失敗時刪除暫存目錄。
- 下載完成後再比對一次 `Last_update`，期間有變動就放棄這次快照（exit 1），請重跑。
- 快照目錄存在但沒有 `manifest.json`（例如手動放的檔案）時不處理，印出警告並 exit 1。

### 輸出說明

- 每個版次印出 `Last_update`、規格列出的 CSV 數量、逐檔大小，最後一行 `已寫入 <目錄>（factions=N, datasheets=M）`；已存在時印 `快照已存在，略過`。
- 快照目錄內：規格 xlsx、所有 CSV、`manifest.json`。manifest 欄位：`source`、`source_type`（`unofficial`）、`edition`、`base_url`、`last_update`、`downloaded_at`（UTC）、`tool`、`counts`（陣營數、datasheet 數）、`files`（`name`、`url`、`bytes`、`sha256`、`rows`；`rows` 不含標頭，規格 xlsx 為 null）。
- 新快照要把 manifest 複製到 `corpora/w40k/snapshots/`，並更新 `corpora/w40k/corpus.toml` 與 `SHA256SUMS`。

結束碼：任一版次失敗（連線錯誤、`Last_update` 變動、目錄狀態異常）為 1，否則為 0。

### 會改動的外部物件

- 讀取：`https://wahapedia.ru/wh40k<版次>ed/` 下的規格 xlsx 與 CSV。
- 寫入：只寫本機 `--out` 下的新快照目錄，不會修改或刪除既有快照。

## check_protected_paths.py

### 用途

PR 的受保護路徑檢查，由 CI（`.github/workflows/ci.yml` 的 `protected-paths` job）在 PR 到 `develop` 時執行。輸入是一個 PR 的「變更檔案清單」與「commit 作者清單」，規則：

| 情況 | 結果 |
|---|---|
| 有 bot 的 commit，且動到受保護路徑 | 失敗 |
| 同一個 PR 同時動到受保護路徑與其他路徑（不論作者） | 失敗 |
| 動到受保護路徑，但作者清單是空的（無法確認不是 bot） | 失敗 |
| 人只動受保護路徑 | 通過 |
| 完全不動受保護路徑 | 通過 |

- 受保護路徑與 bot 作者列在設定檔 `.github/protected-paths.json`，不寫死在程式裡：
  - `protected_paths`：路徑前綴陣列，目前為 `eval/dataset/`、`tests/golden/`、`notebooks/`。結尾的 `/` 可省略，開頭的 `./` 會被去掉。
  - `bot_authors`：物件陣列，每項要有 `email`（`name` 僅供閱讀，不參與比對）。
- bot 以作者 **email** 比對，不分大小寫；名稱相同但 email 不同視為人。
- 路徑以前綴比對，不分大小寫（避免用 `Notebooks/` 這類寫法在大小寫不敏感的檔案系統上繞過）；`eval/dataset_v2/`、`notebooks.md` 之類名稱相近的路徑不算受保護路徑。
- 以 PR 整體判斷：只要 PR 內有任一 bot 的 commit，且 PR 的變更動到受保護路徑就失敗，不追究是哪一個 commit 動的。
- 受保護路徑的變更要單獨開 PR，由人提交。

### 前置條件

- Python 3.9 以上（只用標準函式庫）。
- 變更檔案與作者清單由呼叫端用 git 產生，本腳本不呼叫 git。

### 用法與參數

```sh
python3 -I scripts/check_protected_paths.py --files-from <檔案> --authors-from <檔案> [--config <路徑>] [-z]
```

| 參數 | 說明 |
|---|---|
| `--files-from <檔案>` | 變更檔案清單，一行一個路徑。`-` 代表 stdin。 |
| `--authors-from <檔案>` | commit 作者清單，一行一位，格式為 `Name <email>` 或單純 email，可重複。`-` 代表 stdin（兩份清單不能同時用 stdin）。 |
| `--config <路徑>` | 設定檔，預設為 repo 的 `.github/protected-paths.json`（以腳本位置推算，不受目前目錄影響）。 |
| `-z`, `--null` | 兩份清單都以 NUL 分隔，搭配 git 的 `-z` 使用，路徑含空白或非 ASCII 字元時不會被 git 加引號。 |

在本機檢查目前分支相對 `origin/develop` 的變更（與 CI 的做法相同）：

```sh
git diff -z --no-renames --name-only origin/develop...HEAD > /tmp/changed-files
git log -z --format='%an <%ae>' origin/develop..HEAD > /tmp/commit-authors
python3 -I scripts/check_protected_paths.py -z --files-from /tmp/changed-files --authors-from /tmp/commit-authors
```

`--no-renames` 讓改名同時列出舊路徑與新路徑，避免把檔案改名移出受保護路徑時漏判。

### 冪等行為

只讀取輸入檔與設定檔，不寫入任何檔案，可重跑，結果只取決於輸入。

### 輸出說明

- 受保護路徑內的變更（檔案數與清單）、其他路徑的變更檔案數、PR 內的 bot 作者（有的話）。
- 最後為 `結果：通過` 或 `結果：失敗` 加上失敗原因；混合路徑時另提示要單獨開 PR。
- 在 GitHub Actions 中（環境變數 `GITHUB_ACTIONS=true`）失敗時另輸出 `::error` annotation，原因會顯示在 PR 的檢查摘要。

結束碼：`0` 通過；`1` 違反規則；`2` 參數錯誤、設定檔格式錯誤或讀不到輸入檔。

### 會改動的外部物件

無。只讀取本機的輸入檔與設定檔。

## export_pipeline_log.py

### 用途

把 pipeline 的行為數據匯出成 repo 內的 JSONL，供 milestone check 與回顧時分析（定義見 `docs/plan.md` 2.3）。資料來源有兩個，各寫一個檔：

| 輸出 | 一筆代表 | 來源 |
|---|---|---|
| `tasks.jsonl` | 專案內的一張任務 | Asana 評論（REST API，只讀） |
| `runs.jsonl` | 一次 `claude -p` | 本機 log `~/.asana-pipeline/logs/` |

- **不過濾任務類型**：專案內每張任務都輸出，並帶 tag 清單；分析時用 `tags` 排除非 agent 任務。
- **FAIL 次數算整張任務**：所有 `RESULT: FAIL` 的「🔍 我是 Verification Agent」評論都算。pipeline 腳本自己的重做計數（log 的「第 N 次」）在交給人之後會歸零，所以不沿用。
- **審閱紀錄**：解析「📋 審閱紀錄」評論的欄位（失敗分類、verifier 漏放、verifier 誤退、人工時間、筆記）。
- **輸出前清除姓名與 email**，規則見「輸出說明」。

評論署名與 `RESULT:` 行的判讀方式比照 asana-tools 的 `asana_pipeline.py`；該腳本改署名或 log 格式時，本腳本頂端的常數與正規表達式要一起改。

### 前置條件

- Python 3.9 以上（只用標準函式庫）。
- Asana PAT，來源與設定方式同 `asana_setup.py` 一節；token 只存在記憶體中的 Authorization 標頭，不會被輸出、寫檔或放進指令列參數。
- 本機有該專案的 pipeline log（`<角色>-<專案 GID>.log`）。只有常駐模式（`start`）會寫 log；找不到 log 時腳本會結束，不寫任何檔案。

### 用法與參數

```sh
python3 -I scripts/export_pipeline_log.py [--project <GID>] [--log-dir <目錄>] [--out <目錄>] [--scrub <字串>]...
```

| 參數 | 說明 |
|---|---|
| `--project <GID>` | 專案 GID。預設為 rules-lawyer 專案 `1220196655459846`。只讀這個專案的任務與 log。 |
| `--log-dir <目錄>` | pipeline 的 log 目錄，預設 `~/.asana-pipeline/logs`。 |
| `--out <目錄>` | 輸出目錄，預設為 repo 的 `experiments/pipeline-log`（以腳本位置推算，不受目前目錄影響）。不存在時會建立。 |
| `--scrub <字串>` | 另外要清除的字串，換成 `<redacted>`，可重複指定。用在腳本認不出來的名稱，例如 Asana 上沒有的本名或 GitHub 帳號。 |

### 冪等行為

可重跑。每次都重新讀取全部任務與 log，整個覆寫兩個輸出檔；輸入相同時輸出的位元組相同（任務依建立時間、run 依開始時間排序，不含匯出時間）。

- 全部讀完、整理完才寫檔，而且先寫暫存檔再換上去；中途失敗（找不到 log、API 錯誤）不會動到既有的輸出。
- log 輪替後只留 `<名稱>.log.1` 與 `<名稱>.log`，更早的紀錄不在 log 裡，重跑時 `runs.jsonl` 也不會有。要保留就在輪替前匯出並 commit。

### 輸出說明

stdout 印出任務筆數、run 筆數、讀了幾個 log 檔、清除了幾個名稱（不印名稱本身）。失敗時在 stderr 印出 `錯誤：<原因>`（不含 token）。

結束碼：`0` 成功；`1` 找不到 PAT、找不到 log 或 API 錯誤；`2` 參數錯誤。

`tasks.jsonl` 的欄位（時間是 Asana 給的 UTC）：

| 欄位 | 說明 |
|---|---|
| `task_gid`、`name` | 任務 GID 與名稱。 |
| `tags` | tag 名稱清單，依字母排序；沒有 tag 時是 `[]`。 |
| `section` | 任務在這個專案的區段名稱。 |
| `completed`、`created_at`、`completed_at` | Asana 的任務狀態與時間。 |
| `fail_count` | 整張任務 `RESULT: FAIL` 的 🔍 評論數。 |
| `verdicts` | 每則 🔍 評論的結果，依時間排列：`"PASS"`、`"FAIL"`；沒有 `RESULT:` 行的是 `null`（不算 FAIL）。第一個元素就是第一次驗證的結果。 |
| `handoff_count` | ⚙️ 交給人的評論數。等待前置任務的 ⚙️ 評論不算。 |
| `reviews` | 「📋 審閱紀錄」評論，一則一個物件，欄位見下表；沒有時是 `[]`。 |
| `events` | pipeline 評論與審閱紀錄，依時間排列。每個事件有 `at` 與 `kind`，🔍 評論另有 `verdict`。其他評論不列入。 |

`events[].kind` 的值：`handler`（首次交付）、`handler_rework`（修正）、`handler_needs_human`（需要人處理）、`verifier`、`pipeline_handoff`（腳本交給人）、`pipeline_waiting`（等待前置任務）、`review`（審閱紀錄）。

`reviews[]` 的欄位：

| 欄位 | 說明 |
|---|---|
| `at` | 評論時間。 |
| `failure_category` | 「失敗分類」的原文。 |
| `verifier_missed`、`verifier_false_reject` | 「verifier 漏放」「verifier 誤退」的原文。 |
| `human_minutes` | 「人工時間」的分鐘數。只有內容是單純的數字（可帶「約」「分鐘」「min」）時才有值，否則是 `null`。 |
| `human_minutes_raw` | 「人工時間」的原文。 |
| `notes` | 「筆記」的全文。筆記是最後一個欄位，它之後的內容全部算筆記。 |

沒填的欄位是 `null`。欄位名稱後的冒號全形、半形都接受。

`runs.jsonl` 的欄位：

| 欄位 | 說明 |
|---|---|
| `role` | `handler` 或 `verifier`。 |
| `kind` | `handle`（開始處理）、`rework`（開始修正）、`verify`（開始驗證）。 |
| `task_gid`、`task_name` | log 記下的任務。 |
| `started_at`、`ended_at` | 「開始…」與「claude 結束」兩行的時間。**這是執行 pipeline 那台機器的本地時間，沒有時區**（log 沒有記），和 `tasks.jsonl` 的 UTC 不同。 |
| `duration_s` | 兩者相差的秒數。 |
| `exit_code`、`turns`、`cost_usd`、`session_id` | 「claude 結束」那一行的值。claude 非正常結束時 log 記的是 `None`（例如 `exit=143 turns=None cost=$None session=None`），輸出 `null`，該筆照樣保留。 |
| `denied_tools` | 被拒絕的工具清單，沒有時是 `[]`；那一行沒有這個欄位時是 `null`。 |
| `outcome` | 這次執行的去向，見下表。 |
| `handoff_reason` | 交給人的原因：log「已交給 <開發者>：<原因>」的原因部分，不含姓名。不是交給人時是 `null`。 |
| `tags` | 該任務的 tag 清單，同 `tasks.jsonl`。任務已不在專案裡時查不到，是 `null`。 |

| `outcome` | log 的訊息 |
|---|---|
| `to_verify` | 處理完成，移到 Verification |
| `passed` | 驗證通過 |
| `rework` | 驗證不通過，退回重做 |
| `needs_human` | 已交給人：Handler 有部分工作需要人處理 |
| `over_limit` | 已交給人：驗證累計 N 次不通過，超過重做上限 |
| `back_to_human` | 已交給人：人做的任務驗證不通過，退回給開發者 |
| `failed` | 已交給人：其他原因（沒留評論、逾時、超過預算） |
| `stopped` | pipeline 停止中 |
| `api_error` | Asana API 錯誤 |
| `null` | log 沒有結果：程序被中止，或匯出時還在執行（此時 `ended_at` 等欄位也是 `null`） |

清除姓名與 email 的規則（所有輸出的字串都會經過，包括任務名稱與筆記）：

- email 換成 `<email>`。網域最後一段要全是英文字母（`dana@example.com`），或是 `<帳號>@<IPv4 位址>`。`<名稱>@<版本>`（例如 `setup-uv@v10.3.3`、`lodash@4.17.21`）不算 email，維持原樣。
- 家目錄路徑換成 `~`，路徑的其餘部分保留。只認 POSIX 路徑的三種寫法：`/home/<帳號>`、`/Users/<帳號>`（macOS）、`/mnt/<磁碟>/Users/<帳號>`（WSL 看到的 Windows 家目錄；這一種的 `Users` 不分大小寫）。
  - 三種寫法用同一條前方邊界：路徑前面緊接 ASCII 英數字、底線、點或連字號時不清（網址路徑裡的 `/home/` 不是家目錄）。在字串開頭，或前面緊接其他字元（空白、中文、全形標點、冒號、等號、引號、括號）時照樣清除。
  - 帳號只取 ASCII 英數字、底線、點、連字號，結尾的點不算。帳號後面緊接的中文與全形標點會保留。
  - 限制：下列情況清不掉或清不完整，需要時用 `--scrub` 指定沒清掉的部分。
    - Windows 原生路徑（`C:\Users\<帳號>`）不清，原樣保留。例外是寫成正斜線、`Users` 大小寫又相同的時候：`C:/Users/dana` 裡的 `/Users/dana` 符合第二種寫法，會變成 `C:~`。
    - 帳號開頭是點或連字號時整段不清（`/home/.dana/x`）。
    - 含空白或非 ASCII 字元的帳號清不完整：非 ASCII 開頭的整段不清，其餘只清到第一個不是帳號字元的地方。
    - 其他位置的帳號不清，例如 `\\wsl$\<發行版>\home\<帳號>`、`/media/<帳號>`。
- 已知的名稱換成代稱，不分大小寫：log 開頭的 bot 是 `<bot>`；log 開頭的開發者、交接與指派對象是 `<developer>`；Asana 上其他的評論者與指派對象是 `<user>`；`--scrub` 指定的是 `<redacted>`。
- 英數字的名稱只比對完整的詞（名稱是 `Al` 時不動 `Algorithm`）。所以包含名稱的帳號（例如名稱加數字的 GitHub 帳號）不會被清除，需要時用 `--scrub` 指定。
- 限制：只清得掉腳本知道的名稱。筆記裡提到的其他人名、暱稱不會被清除。

注意：審閱紀錄的「筆記」全文會寫進 `tasks.jsonl`。輸出檔不會自動進版控，要不要 commit 由執行的人決定；commit 前先讀過筆記，有不該進版控的內容（語料原文、機密、執行環境的細節）就不要 commit。

### 會改動的外部物件

- 讀取（Asana，只發 GET）：專案的任務清單，以及每張任務的 stories。
- 讀取（本機）：`--log-dir` 下該專案的 log、`~/.asana-pipeline/.env`（環境變數沒有 `ASANA_PAT` 時）。
- 寫入：只寫 `--out` 下的 `tasks.jsonl` 與 `runs.jsonl`。不會修改 Asana 上的任何物件，也不會動 log。

## span_candidates.py

### 用途

標註輔助（T13）：在文字層上找出候選的字元範圍，印出評測集位置要填的 `doc`、`start`、`end`、`page`、`check`（ADR-0001 第 3 節），人挑一筆貼進評測集。

- 兩種找法：
  - 關鍵字：列出含有關鍵字的段落。
  - 頁碼加段落：直接取某一頁的第幾段；只給頁碼時列出整頁的段落。
- 候選一律是一個「段落」，頭尾不是空白字元、不跨頁；`check` 用 `eval.harness.span_check` 算，與 validator 一致，所以貼上後位置檢查會通過。
- 段落是啟發式切出來的，不是規則書排版上的段落（切法見下方「段落的切法」）。評測集只標回答所需的最少文字，段落太長時依預覽縮小範圍，再自己重算 `check`（或改用更精確的關鍵字）。
- **只讀，不寫任何檔案**，不會動 `eval/dataset/`。

### 前置條件

- 用專案的 uv 環境（Python 3.14）執行，因為要 import `eval.harness`；不需要額外的第三方套件。
- 在 repo 根目錄執行。腳本會把 repo 根目錄加進 `sys.path`，`--text-layers` 指的模組要能從 repo 根目錄 import。
- 一個提供文字層的函式，介面與 `python -m eval.harness validate --text-layers` 相同，見 `eval/harness/README.md` 的「文字層的介面」。`data/` 的真實文字層用 `scripts.text_layers:provider`（見下方「text_layers.py」一節）；測試用的假文字層是 `tests.eval_harness.fakes:provider`。

### 用法與參數

```sh
uv run python scripts/span_candidates.py --text-layers <模組:函式> --doc <文件 ID> \
    (--keyword <關鍵字> [--page <頁>] | --page <頁> [--paragraph <段>] | --paragraph <段>) \
    [--limit <筆數>] [--format {toml,json}] [--no-preview]
```

| 參數 | 說明 |
|---|---|
| `--text-layers <模組:函式>` | 必填。提供文字層的函式：輸入完整文件 ID，回傳 `TextLayer` 或 `None`。 |
| `--doc <文件 ID>` | 必填。完整文件 ID，例如 `example:rulebook:2nd@2026-01-01`。 |
| `--keyword <關鍵字>` | 列出含有關鍵字的段落。不分大小寫；字與字之間可以是任何空白，包括換行（PDF 文字層會在句中折行）。同一段命中多次只列一筆。 |
| `--page <頁>` | 從 1 起算的 PDF 頁序。搭配 `--keyword` 時只找這一頁；單獨使用時列出這一頁所有段落。沒有分頁的文件不能用。 |
| `--paragraph <段>` | 段落序號，頁內從 1 起算（沒有分頁的文件是全文的序號）。有分頁的文件要搭配 `--page`。不能和 `--keyword` 一起用。 |
| `--limit <筆數>` | 最多印出幾筆，預設 20，`0` 表示不限。 |
| `--format {toml,json}` | `toml`（預設）：可以直接貼進評測集的欄位；`json`：一筆一行。 |
| `--no-preview` | 不在 stderr 印出段落的文字預覽。 |

範例（假資料）：

```sh
# 找含有 "sprint move" 的段落
uv run python scripts/span_candidates.py --text-layers tests.eval_harness.fakes:provider \
    --doc "example:rulebook:2nd@2026-01-01" --keyword "sprint move"

# 第 1 頁第 3 段
uv run python scripts/span_candidates.py --text-layers tests.eval_harness.fakes:provider \
    --doc "example:rulebook:2nd@2026-01-01" --page 1 --paragraph 3

# 先列出第 1 頁所有段落，看預覽決定是第幾段
uv run python scripts/span_candidates.py --text-layers tests.eval_harness.fakes:provider \
    --doc "example:rulebook:2nd@2026-01-01" --page 1
```

### 段落的切法

- 有分頁的文件逐頁切，段落不跨頁；沒有分頁的文件整份當成一頁。
- 行以 `\n` 分隔。遇到下列情況結束目前的段落：
  - 空白行（只有空白字元，以 `str.isspace()` 為準，與 validator 相同）。
  - 一行去掉結尾的空白與右引號、右括號後，以 `.` `!` `?` `:`（或全形的 `。` `！` `？` `：`）結尾：這一行是段落的最後一行。PDF 文字層的一行是版面上的一行，句子會折行，所以不能一行當一段。
  - 下一行以條列符號開頭（`\x1e`、`▪`、`■`、`•`、`●`、`◦`、`‣`、`–`、`—`、`-`、`*`）：條列的每一項各自是一段。
- 段落的頭尾去掉空白字元（`\x1e` 也算空白，所以以它開頭的條列項，範圍從它後面的第一個字開始）。
- 已知的限制：
  - 沒有句末標點的標題會併進下一段（例如「1.2 Sprint move」與它的內文是同一段）。
  - 段落序號是腳本自己算的，不一定和人在 PDF 上數的一樣。T10 記的「頁碼加段落」要先只給 `--page` 列出整頁，對照預覽找到對的序號。
  - 在本機 11th Core Rules 的文字層上（2026-11-17 量測），共 1,157 段，長度中位數 93 字元，最長 565 字元，沒有超過 validator 1,000 字元警告的段落。

### 冪等行為

只讀取文字層，不寫入任何檔案，可重跑；同一份文字層與參數，輸出相同。

### 輸出說明

- stdout：每筆候選一段，只有欄位，不含語料原文，可以直接貼在 `[[questions.evidence]]`、`[[questions.evidence.alt]]` 這類表格底下：

  ```toml
  # 候選 1：第 1 頁第 2 段，關鍵字命中 2 次
  doc = "example:rulebook:2nd@2026-01-01"
  start = 91
  end = 196
  page = 1
  check = "e25826416a27"
  ```

  - 沒有分頁的文件沒有 `page` 這一行；註解寫「第 N 段」。
  - `--format json` 時一筆一行，欄位為 `doc`、`start`、`end`、`page`（沒有分頁時是 `null`）、`check`、`paragraph`（段落序號）、`hits`（關鍵字在這段命中的次數，頁碼模式是 0）。
- stderr：
  - 每筆候選的預覽 `[候選 N] <文字>（M 字元）`：空白字元（含換行、tab、`\x1e`）合併成一個空格，其他不可列印的字元換成 `·`；超過 90 字元時只顯示頭 60、尾 30 個字元。預覽是語料原文，不要貼進評測集或 repo；需要時用 `--no-preview` 關掉。
  - 最後一行 `共 N 筆候選`；超過 `--limit` 時另註明只印出前幾筆。
  - 沒有候選或參數錯誤時的原因。

結束碼：`0` 至少一筆候選；`1` 沒有候選（找不到關鍵字、那一頁沒有這一段）；`2` 參數錯誤、載入不了 `--text-layers`、沒有這份文字層、沒有這一頁，或文字層的逐頁範圍有問題。

### 會改動的外部物件

無。只讀取 `--text-layers` 提供的文字層。

## text_layers.py

### 用途

提供 `data/` 真實文字層的函式，給 `span_candidates.py` 與 `python -m eval.harness validate` 的 `--text-layers` 用（指定方式：`scripts.text_layers:provider`）。

- 讀檔沿用 `rules_lawyer.ingest.read_text_layer`：存放方式、文件 ID 的檢查、文字層與紀錄的字元數與 sha256 比對都在那裡，這個模組只把結果轉成 `eval.harness.TextLayer`（紀錄的 `pages` 轉成 `PageSpan`；沒有 `pages` 的文件，例如 datasheet，是 `None`）。
- 依賴方向是 `scripts` → `rules_lawyer`、`eval.harness`；`rules_lawyer` 不依賴評測框架。
- 它不是指令列工具，沒有自己的參數；由 `--text-layers` 載入。

### 前置條件

- 用專案的 uv 環境（Python 3.14）執行，因為要 import `rules_lawyer` 與 `eval.harness`；不需要額外的第三方套件。
- 在 repo 根目錄執行，`scripts.text_layers` 才 import 得到（`scripts/` 沒有 `__init__.py`，以 namespace package 載入）。
- 文字層已經用 `python -m rules_lawyer.ingest --corpus corpora/w40k/corpus.toml` 抽到 `data/w40k/text/`。

### 用法與參數

```sh
# 檢查評測集，含對照真實文字層的位置檢查
uv run python -m eval.harness validate eval/dataset/w40k.toml \
    --text-layers scripts.text_layers:provider

# 標註輔助：在真實文字層上找候選範圍
uv run python scripts/span_candidates.py --text-layers scripts.text_layers:provider \
    --doc "gw:core-rules:11th@2026-06-01" --keyword "<關鍵字>"

# 改讀別的文字層根目錄（例如另一個語料，或 ingest 的 --out 指到別處）
RULES_LAWYER_TEXT_ROOT=data/<語料>/text uv run python -m eval.harness validate ... \
    --text-layers scripts.text_layers:provider
```

| 環境變數 | 說明 |
|---|---|
| `RULES_LAWYER_TEXT_ROOT` | 文字層的根目錄，相對路徑以目前目錄為準。沒有設定時是 `<repo 根目錄>/data/w40k/text`。每次呼叫時才讀取。 |

在程式裡指定目錄：

```python
from pathlib import Path

from eval.harness import validate_file
from scripts.text_layers import make_provider

provider = make_provider(Path("data/w40k/text"))
report = validate_file("eval/dataset/w40k.toml", text_layers=provider)
```

### 冪等行為

只讀取文字層，不寫入任何檔案；同一份文字層，回傳的內容相同。

### 輸出說明

- 回傳 `eval.harness.TextLayer`；本機沒有這份文件的 `.txt` 或 `.json` 時回傳 `None`（validator 報 `text-layer-missing`，`span_candidates.py` 以結束碼 `2` 結束）。
- 文字層與紀錄的字元數或 sha256 不符、紀錄的文件 ID 對不上、文件 ID 格式不合法時，丟出 `rules_lawyer.ingest.TextLayerError`，不當成「沒有」：這代表 `data/` 的檔案壞了或被改過，要重跑 ingest，而不是當作缺檔略過。

### 會改動的外部物件

無。只讀取文字層根目錄下的 `.txt` 與 `.json`。

## make_sparse_golden.py

### 用途

產生 bge-m3 sparse（lexical weights）的 golden `tests/golden/bge_m3_sparse.json`，讓 sparse 和 dense 一樣有固定基準可以比對（Asana `1220706730420595`）。

- **只用官方套件 FlagEmbedding 的輸出，不 import `rules_lawyer`**。golden 是 `rules_lawyer` 的驗收標準，受測的程式不能參與產生答案（`docs/plan.md` 2.1）。
- 輸入沿用 `tests/golden/cosine_topk.json` 的 `docs`、`queries`（自己撰寫的假句子），模型、`use_fp16`、`max_length`、`atol` 也照它的設定。
- 從本機 HF 快取解析出的 snapshot 目錄載入模型，記下的 `model_revision` 就是實際用到的權重。
- `tests/golden/` 是受保護路徑：腳本由人執行，或在人主導的 session 裡執行，產出的檔案由人審查後 commit。

### 前置條件

- 本機 GPU，以及已下載到 HF 快取的 `BAAI/bge-m3`。
- FlagEmbedding、torch 在 `pyproject.toml` 的 dependency group `model`（模型只在本機跑，CI 不安裝），版本由 `uv.lock` 鎖住，用 `uv run --group model` 執行。版本要和 `tests/golden/cosine_topk.json` 的 `package` 相同，不同時腳本會報錯結束。

### 用法與參數

```sh
HF_HUB_OFFLINE=1 uv run --group model python scripts/make_sparse_golden.py [--out <路徑>] [--force]
```

| 參數 | 說明 |
|---|---|
| `--out <路徑>` | 輸出路徑，預設 `tests/golden/bge_m3_sparse.json`。先輸出到暫存位置檢查時使用。 |
| `--force` | 輸出檔已存在時覆寫。 |

`HF_HUB_OFFLINE=1` 讓腳本只用本機快取，不會在執行時抓到 HF 上較新的模型版本。

### 冪等行為

輸出檔已存在且沒有 `--force` 時，不寫入、結束碼 1。同一個環境（套件版本、模型 revision、GPU）重跑，輸出相同；fp16 推論在不同環境可能有微小差異。

升級套件或模型時的用法：加 `--force` 重跑，腳本在覆寫前印出新舊分數與權重的最大差距，用來判斷這次升級讓 sparse 輸出漂移了多少。

### 輸出說明

輸出檔是 JSON（`indent=2`、UTF-8），欄位：

| 欄位 | 說明 |
|---|---|
| `model`、`model_revision` | 模型名稱與 HF snapshot 的 commit hash。 |
| `package`、`torch`、`transformers` | 產生時的套件版本。 |
| `use_fp16`、`max_length`、`atol` | 沿用 dense golden 的設定；`atol` 是模型輸出和 golden 比對的容差。 |
| `inputs_from` | 輸入文字的來源檔。 |
| `docs`、`queries` | 輸入文字（複製一份，golden 自成一體）。 |
| `doc_weights`、`query_weights` | 每段文字的官方 lexical weights，`{token id 字串: 權重}`，依 token id 排序。 |
| `tokens` | 出現過的 token id 對應的 token 字串，方便審查。 |
| `scores` | 官方 `compute_lexical_matching_score` 的分數，形狀（查詢數, 文件數）。 |

stdout 印出寫入的路徑、段數與每段文件的 token 數；覆寫時另印新舊差距。錯誤印在 stderr。

結束碼：`0` 成功；`1` 輸出檔已存在（沒有 `--force`），或 FlagEmbedding 版本和 dense golden 不同；`2` 參數錯誤。

### 會改動的外部物件

只寫 `--out` 指定的檔案。不連網（設了 `HF_HUB_OFFLINE=1` 時）。

## experiment_retrievers.py

### 用途

T30a（v1／v2 實驗）與 T39a（v3 消融實驗）的檢索器進入點，給 `python -m eval.harness score`、`sanity`、`answer` 的 `--retriever` 用；另有給 `sanity` 的 `--chunks` 用的 chunk provider（見本節「用途」最後一項）。五個檢索器函式：

| 函式 | 檢索器 | 需要 |
|---|---|---|
| `scripts.experiment_retrievers:bm25` | T26 的 `BM25Retriever`，參數是 T21 的選定（`BM25Config()` 的預設值），索引的文字是 chunk 的 `text`（前綴加範圍內的原文） | 文字層、bge-m3 的 tokenizer（切塊用） |
| `scripts.experiment_retrievers:dense` | T28 的 `PgVectorRetriever`，bge-m3 dense，cosine 精確搜尋 | 再加 GPU、pgvector，與 `build_vector_index.py` 建好的索引 |
| `scripts.experiment_retrievers:sparse` | 同上，bge-m3 sparse（lexical weights），內積精確搜尋，只回傳分數大於 0 的 | 同上 |
| `scripts.experiment_retrievers:hybrid` | T34 的 `HybridRetriever`：詞彙那一路（`bm25` 或 `sparse`）與 `dense` 各取前 `depth` 筆，以 RRF 融合，回傳前 100 筆；同分時向量那一路優先（T39a） | 同 `dense` |
| `scripts.experiment_retrievers:rerank` | T35 的 `RerankRetriever` 包在 `dense` 或 `hybrid` 外面：bge-reranker-v2-m3（fp16、`max_length` 1,024、batch 16）把上游的前 `candidates` 筆全部打分、重排、全部輸出，同分維持上游的順序（T39a） | 同 `dense`，再加 reranker 的 VRAM |

- 切塊器：`chunker="s1"` 是切塊器 B（T25 的 `chunk_document_structured`，標題樣式讀 `corpora/w40k/corpus.toml` 的 `[chunking] heading_pattern`）；`chunker="f2"` 是切塊器 A（T24 的 `chunk_document`）。補充組 f2a 是 `chunker="f2"` 加上較小的 `limit`。
- S1 的消融選項（T32a，給 T39a 的 v3 消融實驗用；定義見 `experiments/2026-11-26-v3/README.md` 第 8 節）。三個值都是 S1 只開一個選項，其餘規則不變：

  | `chunker` | 意思 | 和 `s1` 的差別 |
  |---|---|---|
  | `s1_noprefix` | 不加前綴（A1，8.1）：`text` 不含文件層的前綴（PDF 的文件標題、datasheet 的 `header`） | 範圍、`section`／`part`／`parts` 相同，只改 `text` 與重算的 `tokens`；接續的塊仍然有標題行 |
  | `s1_noheading` | 不重複標題行（A2，8.2）：接續的塊（`part` 2 以上）的 `text` 不加標題行 | 範圍、`section`／`part`／`parts` 相同，只有接續的塊的 `text` 與 `tokens` 不同；文件層的前綴仍然在 |
  | `s1_merge` | 合併 datasheet 的相鄰小區段（A3，8.3）：`corpus.toml` 的 `[chunking] merge_sections` 名單裡的段落（`points`、`transport`、`leader`、`attached_by`）不當強制斷點，接在前一個有斷點的段落後面一起裝箱 | PDF 的切法相同；datasheet 的塊數變少，併在一起的塊 `section` 是開啟這一組的段落（通常是 `composition`）。名單是空的時丟出 `ValueError` |
- 版本過濾（T36）：五個函式都有 `version_filter`，預設關閉。開啟時每一路在取前 100 筆**之前**只留現行版文件（`corpora/w40k/corpus.toml` 的 `[corpus] current_edition`，對照表是文字層紀錄的 `edition`）切出來的 chunk；分數不變，BM25 的 IDF 仍來自完整的索引。hybrid 開啟時兩路都過濾；rerank 的候選來自已過濾的上游。
- 標題直查與順著條號展開（T43a）：`rerank` 的 `heading_lookup`、`reference_expansion`，預設都關閉，加在 rerank 的輸出之上（`rules_lawyer.retrieval.inject_headings`、`expand_references`，不呼叫 LLM）。條文索引從文字層認出「全大寫標題 + 條號」的行（`RULE_HEADING_PATTERN`），引用是內文裡的條號（`RULE_REFERENCE_PATTERN`）；開版本過濾時只用現行版的文件。兩個都關閉時回傳的結果和沒有這兩個參數時相同。量測見 `experiments/2026-12-02-rules-vs-datasheet/README.md`。
- v3 的參數值照 `experiments/2026-11-26-v3/README.md` 第 2 節，函式的預設值就是那裡的值（RRF 的 k 60、兩路各取 100 筆、rerank 候選 100 筆）。
- token 的算法：bge-m3 的 tokenizer，不含特殊 token；上限含前綴（`experiments/2026-11-24-chunking/README.md` 2.1、2.4）。
- 每次回傳 100 筆（`TOP_K`），結果格式是 eval.harness 的檢索結果（`rank`、`doc`、`spans`、`tokens`，另有 `score` 給分析用）。
- harness 對每一題呼叫一次函式，所以文字層、chunk、BM25 索引、bge-m3 模型與資料庫連線都在第一次呼叫時建立，快取在記憶體裡。
- 它不是指令列工具，沒有自己的指令；由 `--retriever` 載入。
- 另有一個 **chunk provider** `scripts.experiment_retrievers:chunks`，給 `python -m eval.harness sanity` 的 `--chunks` 用（真實語料的 chunk 自我檢索，判定方式見 `eval/harness/README.md` 的「健全性檢查：`sanity`」）：
  - 簽名 `chunks(doc_id, *, chunker="s1", limit=256)`，回傳這份文件用 `chunker`／`limit` 切出來的 `rules_lawyer.ingest.Chunk`（依文件內的順序，有 `start`、`end`、`text`）；語料裡沒有這份文件時回傳 `None`。
  - `text` 就是 `bm25` 索引、`build_vector_index.py` 寫進 pgvector 的文字（前綴加範圍內的原文），所以自我檢索的查詢和索引的內容相同。
  - 參數用 `--chunks-params` 給，要和 `--retriever-params` 的 `chunker`、`limit` 相同（`version_filter`、`lexical` 等檢索器才有的參數不要給，provider 不收）。切法不同時自我檢索會對不上，sanity 會不合格。
  - 切塊與 `bm25` 共用同一份快取（`chunk_set`），同一個程序裡不會切兩次。需要的前提和 `bm25` 相同（文字層、bge-m3 的 tokenizer）。

  ```sh
  # s1 的 dense 做 sanity（chunk 自我檢索）
  uv run --group model python -m eval.harness sanity eval/dataset/w40k.toml \
      --retriever scripts.experiment_retrievers:dense --retriever-params '{"chunker": "s1"}' \
      --text-layers scripts.text_layers:provider \
      --chunks scripts.experiment_retrievers:chunks --chunks-params '{"chunker": "s1"}' \
      --out data/runs/sanity/s1-dense.json
  ```

### 前置條件

- 用專案的 uv 環境加 dependency group `model` 執行（`uv run --group model ...`）：切塊要 transformers 的 bge-m3 tokenizer，`dense`、`sparse` 另外要 FlagEmbedding 與 GPU。只 import 這個模組（例如 CI 的測試）不需要 `model`，模型相關的套件在用到時才 import。
- 在 repo 根目錄執行，`scripts.experiment_retrievers` 才 import 得到。
- 文字層已經抽到 `data/w40k/text/`（或 `RULES_LAWYER_TEXT_ROOT` 指定的目錄）。
- `dense`、`sparse`：pgvector 服務在執行（`docker compose up -d`），`.env` 有連線設定（`rules_lawyer.retrieval.connection_settings`）；索引表 `rules_lawyer.chunks_<chunker>_<limit>` 已用 `build_vector_index.py` 建好。
- VRAM：bge-m3（fp16）約 1.1GB，`dense`、`sparse`、`hybrid` 只在查詢時用它。`rerank` 另外載入 bge-reranker-v2-m3（fp16）約 1.1GB，一個 batch 的 token 上限是 1,024 × 16（T16 量過的組合）。
- `version_filter`：索引表要有 `edition` 欄位，T36 之前建的表先用 `build_vector_index.py --set-editions` 補上。

### 用法與參數

```sh
# BM25，s1（上限 256）
uv run --group model python -m eval.harness score eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:bm25 --retriever-params '{"chunker": "s1"}' \
    --out data/runs/v1v2/s1-bm25.json

# dense，f2 的補充組（上限 99）；要先建好 chunks_f2_99
uv run --group model python -m eval.harness score eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:dense --retriever-params '{"chunker": "f2", "limit": 99}' \
    --out data/runs/v1v2/f2a-dense.json

# BM25，S1 不加前綴
uv run --group model python -m eval.harness score eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:bm25 --retriever-params '{"chunker": "s1_noprefix"}' \
    --out data/runs/noprefix-bm25.json

# dense 加版本過濾（v3 的 C4）
uv run --group model python -m eval.harness score eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:dense \
    --retriever-params '{"chunker": "s1", "version_filter": true}' \
    --out data/runs/v3/c4-dense-vf.json

# hybrid（BM25 加 dense）加版本過濾（v3 的 C6），追蹤紀錄寫到 trace/
RULES_LAWYER_TRACE=data/runs/v3/trace/c6-hybrid-vf.jsonl \
uv run --group model python -m eval.harness score eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:hybrid \
    --retriever-params '{"chunker": "s1", "lexical": "bm25", "rrf_k": 60, "depth": 100, "version_filter": true}' \
    --out data/runs/v3/c6-hybrid-vf.json

# 全開：hybrid、rerank、版本過濾（v3 的 C8）
uv run --group model python -m eval.harness score eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:rerank \
    --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' \
    --out data/runs/v3/c8-hybrid-rr-vf.json
```

v3 的 17 個設定與 22 組配對比較的完整指令在 `experiments/2026-11-30-v3-ablation/run.sh`。

| 參數（`--retriever-params` 的鍵） | 說明 |
|---|---|
| `chunker` | `s1`、`f2`、`s1_noprefix`、`s1_noheading`、`s1_merge` 之一，預設 `s1`（後三個的意思見「用途」） |
| `limit` | chunk 的 token 上限（含前綴），正整數，預設 `256` |
| `version_filter` | 五個函式都有。`true` 時只留現行版文件的 chunk（每一路取前 k 筆之前過濾），預設 `false` |
| `lexical` | `hybrid`、`rerank`：hybrid 的詞彙那一路，`bm25`（預設）或 `sparse`（bge-m3 sparse） |
| `rrf_k` | `hybrid`、`rerank`：RRF 的 k，非負數，預設 `60` |
| `depth` | `hybrid`、`rerank`：兩路各取幾筆，正整數，預設 `100` |
| `upstream` | `rerank`：上游檢索器，`dense`（預設）或 `hybrid`。`dense` 時不能給 `lexical`、`rrf_k`、`depth`（給了丟出 `ValueError`，避免以為有作用） |
| `candidates` | `rerank`：向上游要幾筆候選、全部打分，正整數，預設 `100` |
| `heading_lookup` | `rerank`（T43a）：`true` 時題目裡出現條文標題，就把那一條（每條最多 3 塊）放到最前面，預設 `false` |
| `reference_expansion` | `rerank`（T43a）：`true` 時前 5 名的內文引用了別的條號，就把那一條（每條最多 3 塊）接在引用者後面，只展開一層，預設 `false`。兩個都開時先標題直查、再展開 |

| 環境變數 | 說明 |
|---|---|
| `RULES_LAWYER_TEXT_ROOT` | 文字層的根目錄，見「text_layers.py」一節 |
| `POSTGRES_USER`、`POSTGRES_DB`、`POSTGRES_PASSWORD`、`PGVECTOR_PORT`、`PGVECTOR_HOST` | pgvector 的連線設定，沒有設定的從 repo 根目錄的 `.env` 讀 |
| `RULES_LAWYER_TRACE` | 追蹤紀錄（JSONL）的路徑。有設定時，`hybrid`、`rerank` 每次查詢在檔尾加一行 JSON：查詢的 sha256（不寫查詢原文）、參數、每筆結果在詞彙與向量兩路的名次（`routes`）；`rerank` 另有每筆在上游的名次、打分的組數、被截斷的組數、rerank 與上游各花的秒數；開了 `heading_lookup` 或 `reference_expansion` 時另有 `injected`（帶入的 chunk 的名次、`via` 與條號，`routes` 等三項只描述 rerank 本身的輸出）。harness 的評分輸出只留 `rank`、`doc`、`spans`、`tokens`，這些給實驗報表用的數字放這裡。沒有設定就不寫 |

`--retriever-params` 會列入 harness 的設定雜湊：`{"chunker": "s1"}` 與 `{"chunker": "s1", "limit": 256}` 檢索結果相同，但設定雜湊不同。重跑要比對輸出時，參數照原本的寫法給。

### 冪等行為

只讀取文字層與索引表，不寫入。同一份文字層、同一個索引，檢索結果相同（BM25 與 pgvector 精確搜尋同分時都依 chunk 的順序排），所以 `bm25` 的 `score` 重跑輸出逐字相同。`dense`、`sparse`、`rerank` 是 GPU 的 fp16 推論，換環境可能有微小差異。

追蹤紀錄是加在檔尾，重跑前要自己刪掉舊檔（`run.sh` 會刪）。

`dense`、`sparse` 在第一次查詢前檢查索引表的 COMMENT（`build_vector_index.py` 寫入）：切塊器、上限、embedding 的模型與 `max_length` 要和這次相同，表的筆數要和記錄的 chunk 數相同；不符時丟出 `RuntimeError`；harness 沒有接住這個例外，會印出 traceback、以結束碼 `1` 結束。

### 輸出說明

檢索器函式回傳 eval.harness 的檢索結果（`list[dict]`），`chunks` 回傳一份文件的 `Chunk`（tuple）或 `None`；都不印任何東西。輸出由 harness 寫，只有 ID、範圍、token 數與分數，不含語料原文。

測試（`tests/test_experiment_retrievers.py`）換掉的依賴：`make_token_counter`、`make_embedder`、`open_index`、`make_scorer`、`write_index_meta`、`read_index_meta`，換完呼叫 `reset()` 清掉快取。

`hybrid` 的每筆結果另有 `score`（RRF 分數）與 `ranks`（兩路的名次）；`rerank` 的另有 `score`（rerank 分數）、`upstream_rank`、`upstream_score`。harness 不讀這些欄位。

### 會改動的外部物件

只讀取文字層與 pgvector 的索引表（`rules_lawyer` schema）。設定了 `RULES_LAWYER_TRACE` 時，在那個檔案的最後加行（目錄不存在會建立）。

## build_vector_index.py

### 用途

建 T30a 的向量索引：把一組 chunk 的 bge-m3 dense 與 sparse 向量寫進 pgvector，一組 chunk 一張表（`rules_lawyer.chunks_<chunker>_<limit>`），給 `experiment_retrievers.py` 的 `dense`、`sparse` 用。

- 切塊、token 的算法、embedding 的設定和 `experiment_retrievers.py` 共用同一份程式（`chunk_set`、`EMBEDDING`）。
- embedding：`BAAI/bge-m3`、fp16、`max_length` 512、`batch_size` 32（512 × 32 = 16,384，是 T16 實測建議的單一 batch 上限）。chunk 最多 256 個 token（不含特殊 token），所以預期沒有 chunk 被截斷。
- 寫入用 T28 的 `PgVectorIndex.build`（DROP 再 CREATE，一個 transaction），表不存 chunk 的文字。建完在表的 COMMENT 寫入切塊器、上限、chunk 數、chunk 集合的雜湊與 embedding 設定。
- 版本過濾（T36）：建表時把每個 chunk 所屬文件的版次寫進 `edition` 欄位。版次來自文字層紀錄的 `edition`，現行版來自 `corpora/w40k/corpus.toml` 的 `[corpus] current_edition`。T36 之前建的表沒有這個欄位，用 `--set-editions` 補。

### 前置條件

- 本機 GPU（bge-m3 fp16 約 1.1GB VRAM）與已下載到 HF 快取的 `BAAI/bge-m3`；用 `uv run --group model` 執行。`--set-editions` 不算 embedding，不需要 GPU 與 `--group model`。
- pgvector 服務在執行（`docker compose up -d`），`.env` 有連線設定。
- 文字層已經抽到 `data/w40k/text/`（或 `RULES_LAWYER_TEXT_ROOT` 指定的目錄）。

### 用法與參數

```sh
uv run --group model python scripts/build_vector_index.py --chunker s1
uv run --group model python scripts/build_vector_index.py --chunker f2 --limit 99 \
    --out data/runs/v1v2/index/chunks_f2_99.json
uv run --group model python scripts/build_vector_index.py --chunker s1_merge   # 表 chunks_s1_merge_256
uv run python scripts/build_vector_index.py --chunker s1 --set-editions         # 替舊的表補版次
```

| 參數 | 說明 |
|---|---|
| `--chunker s1\|f2\|s1_noprefix\|s1_noheading\|s1_merge` | 必填。`s1` 是切塊器 B，`f2` 是切塊器 A；`s1_noprefix`（不加文件層的前綴）、`s1_noheading`（接續的塊不重複標題行）、`s1_merge`（合併 datasheet 的相鄰小區段）是 S1 開一個消融選項，意思見「experiment_retrievers.py」一節的「用途」。表名照同一個規則，例如 `chunks_s1_noprefix_256` |
| `--limit N` | chunk 的 token 上限（含前綴），預設 256 |
| `--out 檔案` | 另外把統計寫成 JSON（欄位同下方的 stdout），不含語料原文 |
| `--set-editions` | 不重建：替 `--chunker`、`--limit` 指定的那張已經建好的表補上（或重寫）`edition` 欄位，不重算向量。表不存在、表的設定和參數對不上、或表裡有文件不在文字層目錄時，不修改並以結束碼 3 結束 |

全語料（3,228 份文件）一組約 2 分鐘（RTX 3060；切塊約 15–25 秒，其餘是 embedding 與寫入）。

### 冪等行為

可以重跑：每次都 DROP 再 CREATE 同一張表，同一份文字層與同一個設定會寫入同樣的 chunk 與向量（fp16 推論在不同環境可能有微小差異）。中途失敗時 transaction rollback，舊的表保持原狀。

有任何 chunk 被 embedding 截斷時不寫入資料庫（控制變因 10 要求是 0），舊的表保持原狀。

`--set-editions` 可以重跑：每次都依文字層的紀錄重寫整欄 `edition`，結果相同；向量、chunk 的位置與表的 COMMENT 不動。在一個 transaction 裡完成，失敗時 rollback。

### 輸出說明

stdout 依序印出：表名、切塊器與上限、chunk 數、chunk 集合的雜湊（`rules_lawyer.ingest.chunk_set_sha256`）、超過上限的塊數、token 數的平均／中位數／p90／最大、文字層的總雜湊、embedding 被截斷的 chunk 數，最後是「已寫入，耗時 N 秒」。embedding 的進度印在 stderr。

寫入之後多印兩種行：每個版次一行「版次 11th：N 份文件、M 個 chunk」，以及「現行版 11th：留下 N 份文件，排除 M 份」（版本過濾開啟時留下與排除的文件數）。

`--set-editions` 只印表名、「已補上版次（沒有重算向量）：N 個 chunk」與上面兩種行。

結束碼：`0` 已寫入；`1` 有 chunk 被截斷，沒有寫入；`2` 參數錯誤（例如 `--limit` 不是正整數）；`3` `--set-editions` 沒有補上（原因印在 stderr）。

### 會改動的外部物件

- pgvector：`rules_lawyer` schema 的 `chunks_<chunker>_<limit>` 這張表（DROP 再 CREATE，並設定 COMMENT）；schema 或 `vector` extension 不存在時建立。
- `--set-editions`：同一張表新增 `edition` 欄位（已經有就不新增）並重寫整欄的值，其他欄位不動。
- 有給 `--out` 時寫那個檔案。
