# rules-lawyer

## 目的

在**有版本、有勘誤、需要組合多條規則**的文件裡，給出正確裁定，並附上引用來源。

- 第一個語料是 Warhammer 40,000 11th edition 規則。語料可以替換：新增語料只需新增 corpus 設定，不改程式。
- 本專案同時是 RAG 的實驗場：每個環節（切塊、embedding、索引、hybrid、rerank、生成）的取捨都要有實驗與量測數據支持，不憑感覺選。
- 產品演進：純 LLM baseline → BM25 → 向量檢索 → hybrid + rerank + 版本過濾 → agentic RAG（多跳查詢）。每一版都用同一套評測集量測。
- 最終以 MCP server 形式提供檢索能力，供其他 agent 呼叫。

## 目錄

```
src/rules_lawyer/
  ingest/        PDF 解析、切塊策略
  retrieval/     embedding、BM25、hybrid、rerank、版本過濾
  generation/    生成器介面與 adapter（本機 Ollama、測試用假 adapter），依設定替換
  mcp_server/    MCP 薄殼，只呼叫 retrieval
corpora/<名稱>/  語料設定（來源、版本、metadata 規則），不含語料本身
eval/
  dataset/       人工標註的評測集（受保護，見下方規則）
  harness/       評測框架（recall@k 等）
benchmarks/      向量檢索效能測試（大型公開資料集或合成向量）
scripts/         開發與維運用工具腳本，說明見 scripts/README.md
notebooks/       學習用筆記本，不要修改
experiments/     每次實驗的設定與結果摘要
docs/            文件；index.html 由 index.py 自動產生，規則見 docs/CLAUDE.md
  adr/           架構決策紀錄
data/            語料與衍生資料，不進版控
```

目錄尚未全部建立，需要時依此結構新增。

## 規則

### 依賴方向

- `mcp_server` 只能依賴 `retrieval`；`retrieval`、`ingest` 不得 import `mcp_server`。
- 檢索邏輯一律寫在 `retrieval`，不要為了方便寫進 MCP tool handler。

### 評測集保護

- **不得建立、修改或刪除 `eval/dataset/` 下的任何檔案**，即使是修正格式或明顯錯誤。發現問題時回報，由人處理。
- 原因：分數由評測集計算，改動評測集等於改動考卷，會讓所有實驗數據失去意義。
- 評測答案記錄**原文位置**（文件、版本、頁碼、段落或字元範圍），不記 chunk ID。切塊策略會反覆更換，chunk ID 不穩定；評分時判斷檢索到的 chunk 是否覆蓋該範圍。

### 語料與版權

- 語料（規則書 PDF、數據卡等）一律放 `data/`，不得進版控，也不得貼進程式碼、測試或文件。
- 測試需要範例文字時，使用自己撰寫的假資料。
- 評測集只存位置與自己撰寫的題目，不存規則原文。

### 實驗與決策

- 主張要有數據支持。比較方案時，記錄比較對象、控制變因、評測集版本與結果。
- 實驗結果寫入 `experiments/`；影響架構的選擇寫成 ADR 放 `docs/adr/`。
- 不確定的地方直接說不確定，不要用推測補齊。

## 開發環境

- Windows + WSL2，以 Docker Compose 管理服務（pgvector、MCP server）。
- GPU：RTX 3060 12GB VRAM。embedding（bge-m3）與 reranker 約各 1.1GB（fp16），本機 7–8B LLM 約 5GB，合計約 7GB。這是估計值，能否三者同時常駐尚未實測，以 T16 的實測為準。
  - WSL 使用 Windows 端的 NVIDIA 驅動（`nvidia-smi` 在 `/usr/lib/wsl/lib/`）。**不得在 WSL 內安裝 Linux NVIDIA 驅動**（例如 `nvidia-utils`、`cuda-drivers`）。
  - 模型推論需設定 `max_length` 等上限，避免長文本撐爆 VRAM。
  - 新增需要 GPU 的元件時，先說明 VRAM 預算。

## 雲端 API（Anthropic）

rules-lawyer 的程式透過官方 `anthropic` SDK 呼叫雲端模型（`--adapter anthropic`），依 token 計費。Claude Code 自己走訂閱，兩種花費要分開。

- API key 放在 repo 外的 `~/.config/rules-lawyer/anthropic.key`（權限 600，檔案內容只有 key 一行）。不放 `.env`、不進版控、不寫進 shell 設定檔。
- 不得 `export ANTHROPIC_API_KEY`。
  - 原因：環境變數裡有它時，Claude Code 與 pipeline 的 `claude -p` 會改用這把 key 計費，而且 `claude -p` 不會先詢問。
- 要呼叫 API 時，只在那一個指令前面帶 key，讓 key 只存在於那一個程序：

  ```sh
  ANTHROPIC_API_KEY="$(cat ~/.config/rules-lawyer/anthropic.key)" uv run python -m eval.harness answer <評測集> --adapter anthropic --model <model ID>
  ```

  - 程式只從環境變數讀 key（由 SDK 解析），不讀 `.env`。沒有 key 時每題記成失敗，不會送出請求。
- 會呼叫付費 API 的指令，使用者明確要求才執行。執行前說明預估花費，執行後回報實際的 token 數與成本。
- 不得把 key 的內容印出來，也不得寫進 log、評論、commit 或對話。檢查格式時只看長度與開頭幾個字。
- pipeline（handler、verifier）不讀這個 key 檔。任務卡上要呼叫付費 API 的驗收條件，回報「需要人處理」，不要自行取得或設定 key。
- 檔案權限 600 只擋其他 OS 使用者。Claude Code 與 pipeline 都以同一個使用者執行，技術上讀得到這個檔；不讀它靠的是上面的規則，不是檔案權限。花費的硬上限是 Console 的支出上限。
- 成本用輸出的 token 數乘單價計算，單價與查證日期寫進實驗紀錄（量法見 `docs/plan.md` 3.4）。

## Git 工作流程

- `main`：穩定版本，只從 `develop` 合併。
- `develop`：開發主線。
- 所有變更都從 `develop` 開分支，完成後發 PR 回 `develop`。
  - 不得直接 commit 或 push 到 `main`、`develop`。
  - 不得自行合併 PR，由人審查後合併。
- 分支命名：`<類型>/<gid>-<簡述>`，類型同 commit 類型，`<gid>` 是對應 Asana 任務的 GID，`<簡述>` 用小寫英文加連字號。
  - 例如 `feat/1209876543210123-pdf-ingest`。
  - 沒有對應 Asana 任務時（例如專案初期的設定調整）省略 GID：`<類型>/<簡述>`，例如 `docs/branch-naming`。
- 一個分支只做一件事；PR 說明寫清楚改了什麼、怎麼驗證，並附上對應 Asana 任務的連結。
- 原因：分支與 commit 要能追溯到 Asana 任務，才能從 git 歷史反查每張任務改了哪些檔案、rework 幾次、最終 diff 多大。

## Asana 專案

workspace「Personal」底下有三個使用中的專案，另有一個已停用的舊專案（見表格下方）。新增專案或改變用途時，要同步更新這一節。

| 專案 | GID | 用途 | 區段 |
|---|---|---|---|
| rules-lawyer | `1220196655459846` | 產品開發任務：依 `docs/plan.md` 拆出的 T00–T45 與 milestone check C1–C5（只做了 C1，C2–C5 沒有做，見 `docs/plan.md` 4.2）。分支名稱與 `Asana-Task` trailer 裡的 GID 都是這個專案的任務。`scripts/` 的 Asana 腳本預設也操作這個專案。 | To Do／Doing／Verification／Done／IceBox |
| pipeline 觀察 | `1220833981156592` | 記錄 asana-task-pipeline 本身的問題（環境、pipeline 設定、plugin 行為），一個現象開一張任務。和產品任務分開記，才不會把「產品任務失敗」和「pipeline 有問題」混為一談。 | 觀察中／修正中／已解決 |
| 測試用專案 | `1220196655459852` | 專門用來測試工具或 Asana 工作流，例如 asana-tools plugin 新版本的行為（`[ac-test]`、`[閘門實測]` 等）。裡面放的是與產品無關的練習任務。 | To Do／Doing／Verification／Done／IceBox |

- 派工：任務指派給 bot 帳號 Taylor_bot（GID `1220203986713392`），而且放在 To Do，pipeline 就會接手。rules-lawyer 和測試用專案都有 pipeline 用的區段；pipeline 觀察刻意不用這組區段名，所以不會被 pipeline 接手。
- 舊的「Pipeline 觀察」專案（GID `1220470320192307`）已停用，不要再往裡面建立任務。
  - 原因：2026-11-24 發現專案被鎖住，推測是 Asana 試用到期、而專案用到付費功能所致（未向 Asana 查證）。
  - 同一天另開新的「pipeline 觀察」專案（上表的 GID），不使用付費功能；舊專案的 12 張任務已全數搬過去，舊專案現在是空的。
- 細部規則以各專案在 Asana 上的說明為準，這裡不重複寫，避免出現兩份而不同步。rules-lawyer 與 pipeline 觀察的說明寫在描述欄位：rules-lawyer 有派工規則、「一次通過」的定義、審閱紀錄與 Milestone check 的格式；pipeline 觀察有任務名稱與欄位格式。測試用專案的說明寫在專案簡介（project brief），描述欄位是空的。
- 執行任務時發現、可以晚點再做的建議，開成任務放在同一個專案的 IceBox 區段。
- 使用者說要「測試」某個工具或 Asana 工作流（例如 plugin 新版本、pipeline 行為、建任務的閘門）時，直接在測試用專案建任務來測，不必先問要用哪個專案，也不要在 rules-lawyer 專案裡建測試任務。
  - 只有測工具或工作流才這樣做。測產品程式碼（pytest、評測集、檢索效果）跟 Asana 專案無關，照原本的方式做。

## 慣例

- 語言：Python 為主，套件名稱 `rules_lawyer`。
- 文件與註解使用繁體中文，禁止簡體中文；程式碼識別字使用英文。
- commit 訊息格式：`<類型>: <簡短說明>`，類型為 `feat`、`fix`、`docs`、`refactor`、`test`、`chore`。
  - 有對應 Asana 任務時，訊息結尾加 trailer `Asana-Task: <gid>`（與其他 trailer 放在同一段，例如 `Co-Authored-By`）。
- 涉及特定模型、套件版本或工具現況時，先查證最新資訊。
- 任務的草稿與暫時產出（工作表、候選清單、一次性腳本）放在 `temp/<任務編號>/`，編號用小寫，例如 T19 放 `temp/t19/`。
  - 沒有 T 編號的任務用 `temp/<Asana GID>-<任務名稱>/`，例如 `temp/1220474388691030-語料納入FAQ與app限定條文的決策/`；任務名稱裡的空白與不能當路徑的字元（例如 `/`）去掉或換成連字號，太長可以縮短。
  - `temp/` 不進版控（已列在 `.gitignore`），不要放在系統暫存目錄。
  - 語料原文仍然只能放 `data/`，不放 `temp/`。
