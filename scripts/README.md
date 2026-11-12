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
