# [建議] 提供 data/ 真實文字層的 --text-layers 函式，讓 span_candidates.py 與 validator 能用在真實語料（來自 T13）

- 任務：https://app.asana.com/0/0/1220608986293218
- GID：1220608986293218
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（首次處理） — 2026-11-18 00:09

- branch：feat/1220608986293218-text-layers-provider
- 結果：送驗證

### 摘要
照 Taylor 定案的方案 B 新增 `scripts/text_layers.py`（`--text-layers scripts.text_layers:provider`），沿用 `rules_lawyer.ingest.read_text_layer` 讀 `data/` 的文字層並轉成 `eval.harness.TextLayer`；加了 10 項測試、更新兩份 README，PR #35 開回 develop（依賴 T13 的 PR #34）。真實語料上 validator 與 span_candidates.py 都能跑。

### 決策紀錄
- 從 T13 的 branch（feat/1220413676361102-span-candidates，PR #34，Verifier 已 PASS 未合併）開分支，PR base 設 develop — 任務要求更新 scripts/README.md 的 span_candidates.py 一節，而它只存在 T13 的 branch；端到端測試也要 import span_candidates.py — 替代：從 develop 開（README 那一節無從更新）、PR base 設成 T13 branch（不符 CLAUDE.md「PR 回 develop」） — 若 #34 要重做，在這個 branch 上 merge 新的 #34 即可；PR 說明已註明「請先合併 #34」。
- 模組名稱 `scripts/text_layers.py`，provider 函式名 `provider` — 與 `tests.eval_harness.fakes:provider` 對稱 — 替代：`scripts/data_text_layers.py` — 改名要同步改兩份 README 與測試的 SPEC。
- 文字層根目錄：環境變數 `RULES_LAWYER_TEXT_ROOT`，預設 `<repo 根目錄>/data/w40k/text`（以模組檔案位置算 repo 根目錄，不依目前目錄）；每次呼叫才讀環境變數 — 任務卡的建議寫法；換語料不用改程式 — 替代：讀 `corpora/<名稱>/corpus.toml` 的 data_root（要多一個指定語料的方式，`--text-layers` 只能傳 `模組:函式`，無法帶參數） — 改 `text_root()` 即可，不需重跑資料。
- 另提供 `make_provider(root)` 給程式裡指定目錄 — 測試與程式內使用不必改環境變數 — 替代：只有 `provider` — 刪掉不影響 CLI。
- 缺檔（`.txt` 或 `.json` 不存在，即 FileNotFoundError）回傳 None；文字層與紀錄不符、文件 ID 不合法則讓 `TextLayerError` 往外丟 — 壞掉的檔案不該被當成「沒有」而只報 text-layer-missing — 替代：一律回 None — 改 `load()` 的 except 即可。CLI 遇到這個例外印 traceback、結束碼 1，改善方式開成 IceBox 建議 https://app.asana.com/0/0/1220618012360837 
- 程式語法維持 py39 相容（`from __future__ import annotations`）— pyproject 對 `scripts/**/*.py` 設 ruff target py39 — 無替代。

### IceBox 建議
- [建議] 文字層壞掉時 validator 與 span_candidates.py 改成印出原因、結束碼 2，不要 traceback — 推薦：B（兩個 CLI 攔 ValueError、結束碼 2） — https://app.asana.com/0/0/1220618012360837 

### 交付內容
- `scripts/text_layers.py` — `provider`、`make_provider`、`load`、`text_root`；commit 483dcae
- `tests/test_text_layers.py` — 10 項：有分頁文件讀回與 fakes 相同、無分頁文件 pages 為 None、缺檔回 None（.txt/.json 都缺、只缺 .json）、竄改文字層丟 TextLayerError、文件 ID 不合法丟 TextLayerError、預設根目錄、`make_provider` 不受環境變數影響、validator CLI 以 `--text-layers scripts.text_layers:provider` 讀存檔版的範例評測集通過、span_candidates.py 以同一 spec 跑 `--page 1` 結束碼 0；commit 483dcae
- `scripts/README.md` — 新增「text_layers.py」一節（用途、前置條件、用法與參數、冪等行為、輸出說明、會改動的外部物件）；「span_candidates.py」一節的前置條件改指向 `scripts.text_layers:provider`；commit 483dcae
- `eval/harness/README.md` — 「文字層的介面」的「T11 合併後寫一個函式…」改成指向 `scripts.text_layers:provider`；commit 483dcae
- PR：https://github.com/Taylor34/rules-lawyer/pull/35 （base develop，依賴 #34）

### 驗證方式
在 repo 根目錄、branch `feat/1220608986293218-text-layers-provider`：
1. 測試：`uv run pytest -q tests/test_text_layers.py` → `10 passed`；`uv run pytest -q` → `586 passed, 1 skipped`（skip 是既有的「src/rules_lawyer/retrieval/ 尚未建立」）。
2. lint：`uv run ruff check .` → `All checks passed!`；`uv run ruff format --check scripts/text_layers.py tests/test_text_layers.py scripts/README.md` 無需重排。全 repo 的 `ruff format --check` 會列出 4 個檔案（docs/index.py、eval/harness/README.md 第 23 行、scripts/asana_create_tasks.py、scripts/asana_setup.py），都是這個 branch 之前就有的，不是本輪改動。
3. 真實語料（需要本機 `data/w40k/text/`，不在版控）：
   - `uv run python -m eval.harness validate eval/dataset/w40k.toml --text-layers scripts.text_layers:provider` → 結束碼 0，「位置：已對照文字層檢查。」「結果：通過（0 個錯誤、0 個警告）」。評測集的 3 份文件（11th core rules、10th core rules、rules-updates 11th@1.1）都讀得到，且通過 validator 的 text-layer-mismatch 檢查。
   - `uv run python scripts/span_candidates.py --text-layers scripts.text_layers:provider --doc "gw:core-rules:11th@2026-06-01" --page 1 --no-preview` → 結束碼 0。
   - 不存在的文件（例如 `--doc "gw:core-rules:9th@2020-01-01"`）→ span_candidates.py 結束碼 2，「--text-layers 沒有這份文字層」。
   - `RULES_LAWYER_TEXT_ROOT=/nonexistent` 跑同一個 validate → 3 筆 `text-layer-missing`。
4. 文件：讀 scripts/README.md 的「text_layers.py」一節，對照 `scripts/text_layers.py` 的行為（預設根目錄、環境變數、None 與 TextLayerError 的條件）。
5. 依賴方向：`scripts/text_layers.py` 只 import `eval.harness.textlayer` 與 `rules_lawyer.ingest`；`src/rules_lawyer/` 沒有任何改動（`git diff --stat origin/feat/1220413676361102-span-candidates..483dcae` 只有 4 個檔案）。

### 過程與證據
```
$ uv run pytest -q
586 passed, 1 skipped in 1.36s
$ uv run python -m eval.harness validate eval/dataset/w40k.toml --text-layers scripts.text_layers:provider
評測集：w40k 0.1.0（schema 1）
題數：8（draft 8、ready 0、retired 0）
位置：已對照文字層檢查。
結果：通過（0 個錯誤、0 個警告）      exit=0
$ span_candidates.py --page 1 --no-preview --format json（stdout 只有欄位，未看原文）
gw:core-rules:11th@2026-06-01 exit=0 共 6 筆候選
gw:rules-updates:11th@1.1 exit=0 共 9 筆候選
wahapedia:10th:000000104@20260613T120241 --paragraph 1 exit=0 共 1 筆候選（沒有分頁的 datasheet）
gw:core-rules:9th@2020-01-01 exit=2 --text-layers 沒有這份文件的文字層
$ 竄改 tmp 目錄假文字層一個位元組後跑 validate（重現 IceBox 建議的現象）
rules_lawyer.ingest.textlayer.TextLayerError: 文字層與紀錄的字元數或 sha256 不符：…/example/rulebook/1st@2024-03-01.txt
exit=1（traceback）
```
評測集目前 8 題都是 draft，題目裡的位置實際被逐筆比對的數量取決於 draft 是否已填位置；這一輪確認的是 provider 讀得到三份文件並通過文件層級的雜湊比對，以及整個 validate 流程在真實語料上不報錯。

### 未完成與假設
- 假設 PR #34 會照現狀合併；若 #34 改動，這個 branch 要 merge 新版 #34。
- 驗收條件不是 AC 格式，依描述的【方案】B 與【要換的話】歸納：新增模組、用 tmp_path 寫假 .txt/.json 的測試、更新 scripts/README.md 的 span_candidates.py 一節與 eval/harness/README.md 的「文字層的介面」。四項都已完成。
