# 2026-11-19 本機推論環境與 VRAM 實測（T16）

- Asana 任務：T16 本機 LLM 架設、VRAM 實測、cosine notebook（GID 1220413792388036）
- 狀態：**部分完成**。bge-m3 與 reranker 已實測；本機 LLM 的安裝在 pipeline 執行時被權限擋下，LLM 的數字與「三者同時常駐」的結論尚未實測，見文末「尚未完成」。
- cosine notebook 與 golden（`notebooks/`、`tests/golden/`）是受保護路徑，由人另開 PR，不在這份實驗內。

## 目的

CLAUDE.md 估計 bge-m3 與 reranker 各約 1.1GB（fp16）、本機 7–8B LLM 約 5GB，合計約 7GB，並寫明「能否三者同時常駐尚未實測，以 T16 的實測為準」。這份實驗量測：

1. bge-m3 在不同 `max_length` 與 batch 下的 VRAM，作為 T27 embedding 模組設定上限的依據。
2. reranker 載入與推論的 VRAM。
3. 本機 LLM 的 context 長度與生成速度，以及三者同時載入時的 VRAM。

## 環境

| 項目 | 值 |
|---|---|
| GPU | RTX 3060 12GB（12288 MiB），Windows 端驅動 610.88，經 WSL2 使用 |
| Windows 桌面佔用 | 執行前 nvidia-smi 顯示整張卡已用 1619–1726 MiB（會浮動，不屬於本專案） |
| Python／套件 | Python 3.14.10、torch 2.15.0+cu132、transformers 5.23.0、FlagEmbedding 1.4.2 |
| 模型 | `BAAI/bge-m3`、`BAAI/bge-reranker-v2-m3`，皆 `use_fp16=True` |
| 腳本 | [measure_vram.py](measure_vram.py)；結果 JSON 寫到 `data/`，不進版控 |

套件不屬於專案依賴，用 `uv run --with` 臨時安裝：

```bash
uv run --python 3.14 --with FlagEmbedding==1.4.2 --with torch==2.15.0 \
    python experiments/2026-11-19-local-inference/measure_vram.py --out data/t16/vram.json
```

## 量測方式

- 輸入是腳本內自己撰寫的假英文句子，重複串接到 13,562 token，再由 tokenizer 截斷到 `max_length`，所以每筆輸入都是滿長度（最壞情況）。
- 每個組合跑剛好一個 batch，跑之前清空 PyTorch 快取並重設峰值統計。輸出 dense 與 sparse 向量，不輸出 ColBERT 向量。
- 記錄三個數字（MiB）：
  - **峰值 allocated**：`torch.cuda.max_memory_allocated`，張量實際用到的最大值。
  - **峰值 reserved**：`torch.cuda.max_memory_reserved`，PyTorch 向驅動要的最大值（含快取）。
  - **程序增量**：`torch.cuda.mem_get_info` 的「整張卡已用」減去 CUDA context 建立後的已用量。這是 PyTorch 快取不釋放時，這個程序在 context 之外佔掉的量。
- WSL 的 nvidia-smi 看不到個別程序，所以 CUDA context 用「執行前」與「兩個模型常駐時」的 nvidia-smi 整卡用量換算（見「bge-m3 與 reranker 同時載入」）。
- 同一腳本跑了兩次，各組合的 allocated、reserved 兩次完全相同，程序增量差距在 7 MiB 內，耗時差距在 0.4 秒內。下表是第二次的數字。

## 結果：bge-m3（AC1）

權重載入後：allocated 1,085 MiB，程序增量 1,122 MiB。

| max_length | batch | 峰值 allocated | 峰值 reserved | 程序增量 | 耗時（秒） |
|---|---|---|---|---|---|
| 512 | 1 | 1,096 | 1,116 | 1,148 | 0.07 |
| 512 | 8 | 1,173 | 1,214 | 1,246 | 0.27 |
| 512 | 32 | 1,437 | 1,636 | 1,668 | 0.92 |
| 2048 | 1 | 1,129 | 1,158 | 1,190 | 0.16 |
| 2048 | 8 | 1,437 | 1,636 | 1,668 | 1.06 |
| 2048 | 32 | 2,494 | 3,288 | 3,320 | 4.22 |
| 8192 | 1 | 1,261 | 1,362 | 1,394 | 0.90 |
| 8192 | 8 | 2,494 | 3,288 | 3,320 | 6.95 |
| 8192 | 32 | 6,722 | 9,818 | 10,046 | 27.90 |

觀察：

- 總 token 數（`max_length × batch`）相同的組合，峰值完全相同：512×32 與 2048×8（16,384 token），2048×32 與 8192×8（65,536 token）。在這組量測裡，峰值由一個 batch 的總 token 數決定，不是序列長度本身。
- 8192×32（262,144 token）的 reserved 9,818 MiB，加上 Windows 桌面約 1.6–1.7GB，已經接近 12GB，不能和本機 LLM 並存。
- 給 T27 的建議上限：一個 batch 的總 token 數不超過 16,384（例如 `max_length=2048, batch=8` 或 `max_length=512, batch=32`），程序增量約 1.7GB。這是依本表推出的建議，T27 可依實際切塊長度調整。

## 結果：reranker（`bge-reranker-v2-m3`）

| 狀態 | allocated | 峰值 reserved | 程序增量 | 耗時（秒） |
|---|---|---|---|---|
| bge-m3 與 reranker 權重都載入後（未推論） | 2,168 | — | 2,212 | — |
| 再跑 reranker 一個 batch（max_length 1024、batch 16，32 組 query–passage） | 峰值 2,521 | 2,726 | 2,758 | 1.23 |

reranker 權重本身約 1,083 MiB（2,168 − 1,085），與 CLAUDE.md 的估計（約 1.1GB）一致。

## bge-m3 與 reranker 同時載入（AC6 的一部分）

| 時間點 | nvidia-smi 整卡已用 |
|---|---|
| 執行前 | 1,619 MiB |
| 兩個模型常駐、reranker 跑完一個 batch 後（PyTorch 快取未釋放） | 4,556 MiB |

這個程序在常駐狀態佔掉約 2,937 MiB（含 CUDA context、兩個模型權重、reranker 推論後的快取）。12,288 − 4,556 = **約 7,700 MiB 留給本機 LLM**。

本機 LLM 還沒裝成，所以「三者能不能同時常駐」**尚未實測，不下結論**。以下只是估計，不能當成結論：qwen3:8b Q4_K_M 的模型檔 5.2GB，加上 KV cache 與推論緩衝，8k context 左右可能放得下；bge-m3 若用 8192×8 以上的 batch，就會吃掉這段餘裕。實際數字要等 LLM 裝好後重跑「同時載入」的量測。

## 本機推論服務的選定（AC7，尚未啟動實測）

| 項目 | 選定 |
|---|---|
| 推論服務 | Ollama v0.40.16（2026-11-09 發佈，GitHub release `ollama-linux-amd64.tar.zst`） |
| 模型 | `qwen3:8b`（8.19B 參數） |
| 量化 | Q4_K_M（Ollama 預設 tag，模型檔 5.2GB） |

選定理由：

- Ollama 的 Linux 發佈檔自帶 CUDA 函式庫，解壓到使用者目錄就能用，不需要在 WSL 內裝 Linux NVIDIA 驅動（CLAUDE.md 禁止），也不需要 Docker 的 NVIDIA runtime（這台機器的 Docker 目前只有 `runc`）。
- 提供 HTTP API，回應裡帶 `prompt_eval_count`、`eval_count` 與耗時，T17 的 adapter 與 T18 要記錄的 token、延遲可以直接取得。
- `qwen3:8b` Q4_K_M 的 5.2GB 符合 CLAUDE.md 的 7–8B、約 5GB 預算。考慮過 `qwen3.5:9b`（Q4_K_M 6.6GB，含視覺 projector），比較大、餘裕較少；兩者的品質比較另開 IceBox 建議，等 v0 評測後再做。

啟動指令（**尚未實際執行過**：pipeline 執行時安裝這一步被權限擋下，見「尚未完成」）：

```bash
# 安裝（一次）：解壓到使用者目錄，不需要 sudo
mkdir -p ~/.local/opt/ollama
tar --zstd -xf ollama-linux-amd64.tar.zst -C ~/.local/opt/ollama   # 沒有 zstd 時用 Python 3.14 的 tarfile（"r:zst"）
export PATH="$HOME/.local/opt/ollama/bin:$PATH"

# 啟動服務（只綁本機）
OLLAMA_HOST=127.0.0.1:11434 ollama serve

# 另一個終端：下載模型並確認跑在 GPU 上
ollama pull qwen3:8b
ollama run qwen3:8b "hello" && ollama ps   # PROCESSOR 欄位要是 100% GPU
```

context 長度用 API 的 `options.num_ctx` 指定（例如 `{"num_ctx": 8192}`），不依賴預設值。

## 尚未完成

| 項目 | 卡在哪裡 | 要做什麼 |
|---|---|---|
| 本機 LLM 安裝 | 解壓 Ollama 的步驟被 Claude Code 的權限分類擋下 | 由人照上方指令安裝並啟動 |
| AC2：LLM 的 context 長度與生成速度 | 同上 | 以 `num_ctx` 4096／8192／16384 各跑一次，記錄 `prompt_eval_count / prompt_eval_duration` 與 `eval_count / eval_duration`，以及 `ollama ps` 是否 100% GPU |
| AC6：三者同時載入的 VRAM 與能否常駐 | 同上 | 用 `measure_vram.py --hold 600` 讓 bge-m3 與 reranker 常駐，同時以上述 `num_ctx` 載入 qwen3:8b 生成一次，讀 nvidia-smi 整卡用量與 `ollama ps` |
