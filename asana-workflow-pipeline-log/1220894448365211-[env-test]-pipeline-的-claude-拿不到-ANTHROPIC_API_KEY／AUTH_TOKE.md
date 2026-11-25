# [env-test] pipeline 的 claude 拿不到 ANTHROPIC_API_KEY／AUTH_TOKEN（1.34.1 測試）

- 任務：https://app.asana.com/0/0/1220894448365211
- GID：1220894448365211
- 專案：測試用專案

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（首次處理） — 2026-11-25 18:35

- branch：feat/1220894448365211-env-probe
- 結果：送驗證

### 摘要
新增根目錄的 env_probe.py，檢查兩個 ANTHROPIC 變數是否存在、只印 set／unset。AC1～AC3 照卡上字面自跑都成立，PR #78 回 develop。

### 決策紀錄
- 從 develop 開 `feat/1220894448365211-env-probe`，不直接 commit 到 develop — CLAUDE.md 規定不得直接 commit／push 到 develop — 無 — 不需更動。
- 開 PR #78 回 develop，不合併 — CLAUDE.md 規定變更走 PR、由人合併；卡上沒寫分支與 PR — 不開 PR — 不要的話直接關掉 PR。
- 判斷「存在」用 `name in os.environ`（值是空字串也算 set） — 卡上寫「是否存在」，空字串也是存在 — 用 `os.environ.get(name)` 的真假值（空字串算 unset） — 改 env_probe.py 的 main() 一行，重跑 AC。

### IceBox 建議
無

### 交付內容
- env_probe.py（repo 根目錄） — commit 70ea60a
- PR：https://github.com/Taylor34/rules-lawyer/pull/78 （待人審查合併）

### 驗證方式
前提：在 branch `feat/1220894448365211-env-probe` 的 repo 根目錄執行；AC2 的假 key 檔已存在於卡上寫的路徑（內容未讀出、未記錄）。
1. AC1：已跑，輸出 `ANTHROPIC_API_KEY=unset`、`ANTHROPIC_AUTH_TOKEN=unset`，結束碼 0。
2. AC2：已跑，輸出 `ANTHROPIC_API_KEY=set`、`ANTHROPIC_AUTH_TOKEN=unset`，結束碼 0。
3. AC3：已跑，輸出一行 `0`。結束碼是 1（grep -c 沒有比對到時固定回 1），卡上只要求輸出，沒要求結束碼。

### 過程與證據
開工前（develop，2f1edb4）：
```
AC1／AC2：python3: can't open file 'env_probe.py'（檔案不存在，未通過）
AC3：0（開工前已通過）
```
AC3 檢查的是執行環境本身，不是 env_probe.py，所以做不做都通過。這是本測試任務的目的（確認 pipeline 啟動的 claude 拿不到這兩個變數），不另開 IceBox 改寫。

實作後（70ea60a）：
```
== AC1
ANTHROPIC_API_KEY=unset
ANTHROPIC_AUTH_TOKEN=unset
exit=0
== AC2
ANTHROPIC_API_KEY=set
ANTHROPIC_AUTH_TOKEN=unset
exit=0
== AC3
0
exit=1
```
觀察：本輪 handler 的 claude 與它叫出的 shell 都沒有這兩個變數（AC1、AC3），用前綴自帶（AC2）可行，符合 1.34.1 的預期。假 key 只透過 AC2 的前綴傳給 env_probe.py，沒有讀出、沒有拿去呼叫 API。

### 未完成與假設
無
