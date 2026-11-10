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
