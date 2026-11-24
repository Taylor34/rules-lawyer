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

workspace「Personal」底下有三個專案，其中 Pipeline 觀察已停用。新增專案或改變用途時，要同步更新這一節。

| 專案 | GID | 用途 | 區段 |
|---|---|---|---|
| rules-lawyer | `1220196655459846` | 產品開發任務：依 `docs/plan.md` 拆出的 T00–T45 與 milestone C1–C5。分支名稱與 `Asana-Task` trailer 裡的 GID 都是這個專案的任務。`scripts/` 的 Asana 腳本預設也操作這個專案。pipeline 本身的觀察紀錄也記在這個專案的「Pipeline 觀察」區段（見下方）。 | To Do／Doing／Verification／Done／IceBox／Pipeline 觀察 |
| Pipeline 觀察（已停用） | `1220470320192307` | **2026-11-24 起停用，不要再往這個專案建立或修改任務。** 原本用來記錄 asana-task-pipeline 本身的問題。停用原因：專案被鎖住，推測是 Asana 試用到期所致（未向 Asana 查證）。舊紀錄留在原處，沒有搬移。 | 觀察中／修正中／已解決 |
| 測試用專案 | `1220196655459852` | 專門用來測試工具或 Asana 工作流，例如 asana-tools plugin 新版本的行為（`[ac-test]`、`[閘門實測]` 等）。裡面放的是與產品無關的練習任務。 | To Do／Doing／Verification／Done／IceBox |

- 派工：任務指派給 bot 帳號 Taylor_bot（GID `1220203986713392`），而且放在 To Do，pipeline 就會接手。rules-lawyer 和測試用專案都有 pipeline 用的區段。
- 細部規則以各專案在 Asana 上的說明為準，這裡不重複寫，避免出現兩份而不同步。rules-lawyer 的說明寫在描述欄位，有派工規則、「一次通過」的定義、審閱紀錄與 Milestone check 的格式。測試用專案的說明寫在專案簡介（project brief），描述欄位是空的。
- Pipeline 觀察：asana-task-pipeline 本身的現象（環境、pipeline 設定、plugin 行為），記在 rules-lawyer 專案的「Pipeline 觀察」區段，一個現象開一張任務。問題與好現象都記，好現象在任務名稱結尾加「（好現象）」。
  - 這類任務不指派給 Taylor_bot，也不放進 To Do／Doing／Verification／Done，所以不會被 pipeline 接手。
  - 和產品任務同在一個專案，統計產品任務（例如「一次通過」）時要排除這個區段，才不會把「產品任務失敗」和「pipeline 有問題」混為一談。
  - 任務名稱：`[分類] 現象簡述`，分類為環境／pipeline 設定／plugin 行為／其他。
  - 描述欄位：日期（第一次觀察到的日期）、狀態（觀察中／修正中／已解決，取代舊專案的三個區段；已解決時把任務標為完成）、現象（實際看到什麼，附錯誤訊息原文）、影響任務（任務編號；有沒有因此改用互動模式，有的話該任務不列入統計）、除錯耗時（分鐘，每天上限 2 小時，見 `docs/plan.md` 2.3）、處置（解法、繞過方式，或待決）、證據（`~/.asana-pipeline/logs/` 的 log 路徑、評論連結）。
  - 這份格式原本寫在舊專案的描述欄位。舊專案已鎖住、無法再維護，所以改以這裡為準。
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
