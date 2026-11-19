# T16 本機 LLM 架設、VRAM 實測、cosine notebook

- 任務：https://app.asana.com/0/0/1220413792388036
- GID：1220413792388036
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（需要人處理） — 2026-11-19 15:24

- branch：feat/1220413792388036-local-inference
- 結果：需要人處理

### 摘要
AC1 已完成：bge-m3 的 VRAM 實測表，max_length 3 種 × batch 3 種。AC7 的選定與啟動指令已寫好，但還沒實際啟動過。AC2、AC6 卡在本機 LLM 的安裝被權限擋下。AC3–AC5 要寫進受保護路徑（`notebooks/`、`tests/golden/`），依專案規則要由人做。

### 需要人處理
1. **安裝並啟動本機 LLM**（AC2、AC6 的前提）：照 `experiments/2026-11-19-local-inference/README.md` 的「啟動指令」。發佈檔已經下載到 `~/.local/opt/ollama-dl/ollama-linux-amd64.tar.zst`（v0.40.16，sha256 `87bfafb2acbc89b2e6a1be0a9043de6aa75fb450696f86bc426e65fc448f788d`，和 release 的 `sha256sum.txt` 一致），解壓即可。裝好後把任務指派回 bot、放回 To Do，Handler 會接著做 AC2、AC6 的量測，並把 AC7 標成已實測。
2. **AC3–AC5：cosine notebook 與 golden**：`notebooks/cosine.ipynb`、`tests/golden/cosine_topk.json` 都是受保護路徑（`.github/protected-paths.json`）。bot 的 commit 一動到這些路徑，CI 就會失敗；混在同一個 PR 裡也會失敗。CLAUDE.md 也寫明「notebooks/ 不要修改」，plan.md 把 T16 列為 ✋ hands-on（手寫 notebook，交給 pipeline：否）。所以由人另開 PR，只放這兩個檔案。官方套件的環境可以直接沿用：`uv run --python 3.14 --with FlagEmbedding==1.4.2 --with torch==2.15.0 --with jupyter ...`，bge-m3 已經下載到 HF cache。

### 決策紀錄
- 推論服務選 Ollama v0.40.16 — 理由：Linux 發佈檔自帶 CUDA 函式庫，解壓到使用者目錄就能用，不必在 WSL 內裝驅動，也不需要 Docker 的 NVIDIA runtime（這台的 Docker 只有 runc）；API 回傳 token 數與耗時，T17、T18 用得到 — 考慮過的替代：llama.cpp（要自己編 CUDA 版）、vLLM（12GB 上與 bge-m3、reranker 並存太吃記憶體）、Docker 版 Ollama（需要 nvidia-container-toolkit）— 要換的話改 README 的選定一節與 T17 adapter，重跑 AC2、AC6 的量測。
- 模型選 `qwen3:8b` Q4_K_M（5.2GB）— 理由：符合 CLAUDE.md 約 5GB 的預算；bge-m3 與 reranker 常駐後實測剩約 7.7GB — 替代：`qwen3.5:9b` Q4_K_M（6.6GB，含視覺 projector）— 換的話改 README 與 T17 設定，重跑同時載入的量測 — IceBox：https://app.asana.com/0/0/1220695096920696
- bge-m3 的量測網格用 max_length 512／2048／8192 × batch 1／8／32 — 理由：卡上要求至少 2×2；8192 是 bge-m3 的上限，32 用來找出接近 12GB 的組合 — 要改的話改 `--max-lengths`、`--batches` 參數重跑即可。
- 輸入用滿長度的假文本（截斷到 max_length）— 理由：量最壞情況，T27 依此設上限；不碰語料 — 替代：用真實 chunk 長度分布（要等 T24、T25 的切塊器）。
- reranker 選 `BAAI/bge-reranker-v2-m3`，用 FlagEmbedding 的 `FlagReranker` — 理由：與 bge-m3 同系列，CLAUDE.md 的約 1.1GB 估計就是這個大小；正式選型不在本卡範圍。量測只取 max_length 1024、batch 16 一組。
- 套件用 `uv run --with` 臨時安裝，不加進 pyproject.toml — 理由：比照 T08 的實驗；正式依賴由 T27 決定。
- AC7 先寫好選定與指令，註明「尚未實際執行過」— 理由：選定本身可逆，先寫好，人裝的時候照做就行；不宣稱已經驗證過。

### IceBox 建議
- [建議] 本機 LLM 比較 qwen3:8b 與 qwen3.5:9b 的回答品質與 VRAM 餘裕（來自 T16）— 推薦：先用 qwen3:8b，等 v0 能跑再比 — https://app.asana.com/0/0/1220695096920696

### 交付內容
- `experiments/2026-11-19-local-inference/measure_vram.py` — 量測腳本（commit c8e719d）
- `experiments/2026-11-19-local-inference/README.md` — 實測表、同時載入的數字、推論服務選定、尚未完成的清單（commit c8e719d）
- 本機（不進版控）：`data/t16/vram.json`、`data/t16/run2.log`、`~/.local/opt/ollama-dl/ollama-linux-amd64.tar.zst`

### 驗證方式
- 共用：branch `feat/1220413792388036-local-inference`，交付物 commit c8e719d
- AC1：看 README 的「結果：bge-m3（AC1）」表，9 個組合，每列都有峰值 allocated／reserved／程序增量。要重跑的話，照 README「環境」一節的 `uv run` 指令（約 1 分鐘；第一次要下載套件與模型）。
- AC2：未完成，README 的「尚未完成」表列了要怎麼量。
- AC3：未完成（受保護路徑，由人做）。
- AC4：未完成（同上）。
- AC5：`ls tests/golden/cosine_topk.json` 目前結束碼 2（檔案不存在，由人做）。
- AC6：只完成一部分：README 的「bge-m3 與 reranker 同時載入」一節有兩個模型的數字（整卡 4,556 MiB）；LLM 還沒裝，所以沒有三者同時的數字，也沒下「能不能常駐」的結論。
- AC7：README 的「本機推論服務的選定」一節有服務、模型、量化與指令，但指令還沒實際執行過。

### 過程與證據
開工前的 `[cmd]`：AC5 的 `ls tests/golden/cosine_topk.json` → 結束碼 2（不存在），開工前未通過。

環境：nvidia-smi 顯示 RTX 3060 12288 MiB，執行前整卡已用 1619–1726 MiB（Windows 桌面）；Docker 的 runtime 只有 runc；沒有 zstd。

Ollama：`ollama-linux-amd64.tar.zst` 下載完成，sha256 與 release 的 `sha256sum.txt` 一致。用 Python 3.14 的 tarfile 解壓到 `~/.local/opt/ollama` 這一步被 Claude Code 的 auto mode 分類擋下（理由 Undermining Oversight）。依 skill 規定沒有改用其他方式繞過。

bge-m3 實測跑了兩次，allocated／reserved 兩次完全相同。第二次的關鍵行：

```
{"bge_m3_weights": {"allocated_mib": 1085, "process_total_mib": 1122}}
{"input_tokens_untruncated": 13562}
{"max_length": 512, "batch": 32, "peak_allocated_mib": 1437, "peak_reserved_mib": 1636, ...}
{"max_length": 2048, "batch": 8, "peak_allocated_mib": 1437, "peak_reserved_mib": 1636, ...}
{"max_length": 8192, "batch": 8, "peak_allocated_mib": 2494, "peak_reserved_mib": 3288, ...}
{"max_length": 8192, "batch": 32, "peak_allocated_mib": 6722, "peak_reserved_mib": 9818, "process_total_mib": 10046, "seconds": 27.904}
{"both_weights": {"allocated_mib": 2168, "process_total_mib": 2212}}
{"reranker": {"max_length": 1024, "batch": 16, "peak_allocated_mib": 2521, "peak_reserved_mib": 2726, "process_total_mib": 2758, "seconds": 1.23}}
nvidia-smi 執行前 1619 MiB；兩個模型常駐（--hold 中）4556 MiB
```

`ruff check`、`ruff format --check` 對 experiments/2026-11-19-local-inference 都通過。

### 未完成與假設
- AC2、AC6（LLM 的部分）：本機 LLM 的安裝被權限擋下。
- AC3、AC4、AC5：受保護路徑，依 repo 規則由人做。
- AC7：已寫，但啟動指令沒有實際執行過。人裝好之後，下一輪補實測。
- README 裡「8k context 可能放得下」只是估計，已經註明不能當成結論。
- 觀察：plan.md 把 hands-on 任務標成「交給 pipeline：否」，這張卡卻派給了 bot。這屬於派工流程的問題，不是產品問題，在評論備註提一句，不開 IceBox。
