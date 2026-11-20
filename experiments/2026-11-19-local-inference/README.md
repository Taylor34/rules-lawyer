# 2026-11-19 本機推論環境與 VRAM 實測（T16）

- Asana 任務：T16 本機 LLM 架設、VRAM 實測、cosine notebook（GID 1220413792388036）
- 狀態：bge-m3、reranker、本機 LLM（Ollama + qwen3:8b）都已實測，含三者同時載入。結論見「三者同時載入（AC6）」。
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
| 本機 LLM | Ollama 0.40.16（systemd user service，綁 127.0.0.1:11434），`qwen3:8b` Q4_K_M |
| 腳本 | [measure_vram.py](measure_vram.py)（bge-m3、reranker）、[measure_llm.py](measure_llm.py)（本機 LLM）；結果 JSON 寫到 `data/t16/`，不進版控 |

量測當時（2026-11-19）套件不屬於專案依賴，用 `uv run --python 3.14 --with FlagEmbedding==1.4.2 --with torch==2.15.0` 臨時安裝。之後套件改放進 dependency group `model`，`uv.lock` 鎖住的版本和上表相同，重跑時用：

```bash
uv run --group model \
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


## 結果：本機 LLM（AC2）

量測方式（[measure_llm.py](measure_llm.py)）：

- 模型 `qwen3:8b` Q4_K_M，模型本身支援的 context 上限是 40,960（`/api/show` 的 `qwen3.context_length`）。Ollama 在這張卡上的預設 `num_ctx` 是 4,096（服務啟動日誌的 `default_num_ctx`），所以一律用 `options.num_ctx` 明確指定。
- 每個 `num_ctx` 先卸載模型再載入；prompt 是自己撰寫的假英文句子，填到約 `num_ctx × 0.9 − 256` token，`raw=True` 不套 chat template，`num_predict=256`、temperature 0。
- 速度取 API 回傳值：prompt 處理 = `prompt_eval_count / prompt_eval_duration`，生成 = `eval_count / eval_duration`。
- 每個 `num_ctx` 跑兩次（第二次模型已載入、前綴不同，不會重用 prompt cache）。下表的速度是第二次，載入時間是第一次；兩次的生成速度差距在 1% 內，prompt 處理在 6% 內。
- 「整卡增量」是 nvidia-smi 的整卡已用量，載入後減去載入前（載入前 1,870–1,892 MiB，是 Windows 桌面）。

| num_ctx | prompt token | prompt 處理（token/s） | 生成（token/s） | 載入（秒） | `ollama ps` 大小（MiB） | GPU 比例 | 整卡增量（MiB） |
|---|---|---|---|---|---|---|---|
| 4,096 | 3,428 | 2,131 | 56.2 | 2.09 | 5,328 | 100% | 5,467 |
| 8,192 | 7,083 | 2,053 | 51.9 | 2.03 | 6,020 | 100% | 6,163 |
| 16,384 | 14,479 | 1,810 | 44.8 | 2.03 | 7,188 | 100% | 7,354 |
| 32,768 | 29,184 | 1,405 | 34.9 | 2.02 | 9,388 | 100% | 9,507 |

觀察：

- 單獨使用時，4k 到 32k 都能 100% 放在 GPU 上。每多 1k context 約多 140 MiB（KV cache），與 qwen3:8b 的結構（36 層、8 個 KV head、head 維度 128、fp16）算出的每 token 144 KiB 相符。
- 生成速度隨著已填的 context 變長而下降：4k 時 56 token/s，32k 時 35 token/s。這是 prompt 幾乎填滿 context 的情況；短 prompt 會比表上快。
- 40,960 沒有量。

## 三者同時載入（AC6）

量了兩種載入順序。bge-m3 與 reranker 用 [measure_vram.py](measure_vram.py) 的 `--max-lengths 2048 --batches 8 --hold <秒>`：跑完 bge-m3 一個 2048×8 的 batch（T27 建議上限 16,384 token）與 reranker 一個 1024×16 的 batch 後常駐，PyTorch 快取不釋放。

單獨使用時的基準：bge-m3 2048×8 耗時 1.06 秒，reranker 1.23 秒；LLM 見上一節。

### 順序 A：先讓 bge-m3、reranker 常駐，再載入 LLM

執行前整卡 1,846 MiB；bge-m3 與 reranker 常駐後 4,702 MiB。

| num_ctx | 載入 LLM 前 | 載入 LLM 後 | LLM 增量 | `ollama ps` GPU 比例 | prompt 處理（token/s） | 生成（token/s） |
|---|---|---|---|---|---|---|
| 4,096 | 4,697 | 10,192 | 5,495 | 100% | 2,042 | 56.2 |
| 8,192 | 4,715 | 10,888 | 6,173 | 100% | 2,038 | 51.4 |
| 16,384 | 4,713 | 11,844 | 7,131 | 100% | 1,807 | 44.8 |
| 32,768 | 4,501 | 11,997 | 7,496 | 100% | 1,411 | 35.0 |

### 順序 B：先載入 LLM，再讓 bge-m3、reranker 載入並推論，最後 LLM 再生成一次

| num_ctx | 只有 LLM | 三者常駐 | bge-m3 2048×8（秒） | reranker 1024×16（秒） | 三者常駐時 LLM prompt 處理（token/s） | 三者常駐時 LLM 生成（token/s） | 生成後整卡 |
|---|---|---|---|---|---|---|---|
| 8,192 | 7,491 | 10,353 | 1.09 | 1.24 | 2,045 | 51.1 | 10,392 |
| 16,384 | 8,705 | 11,569 | 1.14 | 1.15 | 1,822 | 44.3 | 11,568 |
| 32,768 | 10,899 | 11,900 | 1.39 | 1.41 | 1,195 | 34.0 | 11,922 |

（單位除了註明的以外都是 nvidia-smi 的整卡已用 MiB。最後一次生成前，腳本的校正步驟用 `num_ctx` 2048 呼叫過一次，所以這一次的 LLM 是在 bge-m3、reranker 已常駐時重新載入的。）

### 結論：能同時常駐，條件是 `num_ctx` ≤ 16,384；建議預設 8,192

- **8,192**：兩種順序都正常。三者常駐時整卡約 10.4–10.9GB（含 Windows 桌面約 1.3–1.9GB），還剩 1.4–1.9GB。三個元件的速度和單獨使用時相差在 3% 內（bge-m3 1.09 對 1.06 秒，reranker 1.24 對 1.23 秒，LLM 生成 51.1–51.4 對 51.9 token/s）。
- **16,384**：速度同樣沒有變慢，但整卡到 11.6–11.8GB，只剩約 0.4–0.7GB。Windows 桌面的用量會浮動幾百 MiB，餘裕很小。順序 A 的 LLM 增量（7,131）比單獨使用（7,354）少約 220 MiB，可能已經有少量記憶體被移出，原因沒有查證。
- **32,768**：**不能**同時常駐。整卡卡在約 11.9–12.0GB 的上限；順序 A 的 LLM 增量（7,496）比它單獨使用時（9,507）少約 2GB，代表有東西被移出顯示卡記憶體。順序 B 裡 bge-m3 慢了 31%（1.39 對 1.06 秒）、reranker 慢了 15%，LLM 的 prompt 處理慢了 15%（1,195 對 1,405 token/s）。沒有出現 OOM，`ollama ps` 也仍然顯示 100% GPU。推測是 Windows 驅動把超出的部分放到系統記憶體（sysmem fallback），這一點**沒有查證**。
- 上述條件是在 bge-m3 一個 batch ≤ 16,384 token、reranker 1024×16 的前提下量的。bge-m3 用更大的 batch（例如 8192×8 的 reserved 3,288 MiB）會吃掉這段餘裕，要重量。
- 建議 T17 的預設 `num_ctx` 用 8,192；需要更長 context 的實驗，先卸載 bge-m3、reranker，或接受變慢。

### 量測上的限制

- WSL 的 nvidia-smi 看不到個別程序，以上都是整卡數字。Windows 桌面的用量在 1.3–1.9GB 之間浮動，誤差約數百 MiB。
- 有其他程序同時用 GPU 時，measure_vram.py 輸出的「程序增量」（以 `torch.cuda.mem_get_info` 計算）不可靠：順序 B 的三次分別是 6,082、5,860、2,061 MiB，和 nvidia-smi 對不上，所以這一節只用 nvidia-smi 的數字。單獨使用時的「程序增量」（AC1 的表）不受影響。

## 本機推論服務的選定（AC7）

| 項目 | 選定 |
|---|---|
| 推論服務 | Ollama v0.40.16（2026-11-09 發佈，GitHub release `ollama-linux-amd64.tar.zst`） |
| 模型 | `qwen3:8b`（8.2B 參數，模型 ID `500a1f067a9f`） |
| 量化 | Q4_K_M（Ollama 預設 tag，`ollama list` 顯示 5.2GB） |
| context | 用 API 的 `options.num_ctx` 指定，預設建議 8,192（依上一節的實測） |

選定理由：

- Ollama 的 Linux 發佈檔自帶 CUDA 函式庫，解壓到使用者目錄就能用，不需要在 WSL 內裝 Linux NVIDIA 驅動（CLAUDE.md 禁止），也不需要 Docker 的 NVIDIA runtime（這台機器的 Docker 目前只有 `runc`）。
- 提供 HTTP API，回應裡帶 `prompt_eval_count`、`eval_count` 與耗時，T17 的 adapter 與 T18 要記錄的 token、延遲可以直接取得。
- `qwen3:8b` Q4_K_M 符合 CLAUDE.md 的 7–8B、約 5GB 預算，而且實測能和 bge-m3、reranker 同時常駐（8k context）。考慮過 `qwen3.5:9b`（Q4_K_M 6.6GB，含視覺 projector），比較大、餘裕較少；兩者的品質比較另開 IceBox 建議，等 v0 評測後再做。

### 安裝（一次，不需要 sudo）

```bash
# 1. 下載發佈檔到 ~/.local/opt/ollama-dl/，核對 sha256
mkdir -p ~/.local/opt/ollama-dl ~/.local/opt/ollama
curl -fL -o ~/.local/opt/ollama-dl/ollama-linux-amd64.tar.zst \
    https://github.com/ollama/ollama/releases/download/v0.40.16/ollama-linux-amd64.tar.zst
echo "87bfafb2acbc89b2e6a1be0a9043de6aa75fb450696f86bc426e65fc448f788d  $HOME/.local/opt/ollama-dl/ollama-linux-amd64.tar.zst" \
    | sha256sum -c -

# 2. 解壓到 ~/.local/opt/ollama/（裡面是 bin/ 與 lib/）
tar --zstd -xf ~/.local/opt/ollama-dl/ollama-linux-amd64.tar.zst -C ~/.local/opt/ollama
```

這台 WSL 沒有裝 `zstd`，第 2 步會失敗（tar 找不到 zstd 程式）。替代做法是用 Python 3.14 標準函式庫的 tarfile（3.14 起內建 zstd），透過 uv 執行，不必裝任何東西：

```bash
uv run --no-project --python 3.14 python -I -c '
import tarfile
from pathlib import Path
src = Path.home() / ".local/opt/ollama-dl/ollama-linux-amd64.tar.zst"
dst = Path.home() / ".local/opt/ollama"
with tarfile.open(src, "r:zst") as t:
    t.extractall(dst, filter="data")
'
~/.local/opt/ollama/bin/ollama --version   # 確認可以執行
```

（另一個做法是 `sudo apt install zstd` 後照第 2 步。）發佈檔裡 28 個符號連結都是相對路徑，每個項目都通過 `filter="data"` 的檢查（用 `tarfile.data_filter` 逐項試過，沒有實際解壓）。

### 啟動：systemd user service

WSL 要先在 `/etc/wsl.conf` 開啟 systemd（`[boot]` 底下 `systemd=true`，這台已開）。建立 `~/.config/systemd/user/ollama.service`：

```ini
[Unit]
Description=Ollama (rules-lawyer 本機 LLM)

[Service]
Environment=OLLAMA_HOST=127.0.0.1:11434
ExecStart=%h/.local/opt/ollama/bin/ollama serve
Restart=on-failure

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now ollama      # 開機（WSL 啟動）後自動執行
systemctl --user status ollama            # 要看到 active (running)
journalctl --user -u ollama -f            # 看日誌；啟動時有一行 "Listening on 127.0.0.1:11434"
sudo loginctl enable-linger "$USER"       # 選用：沒有開著的終端機時也保持執行（這台已開，Linger=yes）
```

服務只綁 127.0.0.1。模型存在 `~/.ollama/models/`（Ollama 的預設位置）。

### 下載模型與確認跑在 GPU 上

```bash
export PATH="$HOME/.local/opt/ollama/bin:$PATH"
ollama pull qwen3:8b
ollama run qwen3:8b "hello" && ollama ps   # PROCESSOR 欄位要是 100% GPU
```

### 重跑量測

```bash
# AC2：本機 LLM 單獨使用（約 3 分鐘）
uv run python experiments/2026-11-19-local-inference/measure_llm.py --out data/t16/llm_alone.json

# AC6 順序 A：bge-m3、reranker 常駐後，再量 LLM
uv run --group model \
    python experiments/2026-11-19-local-inference/measure_vram.py \
    --out data/t16/vram_hold.json --max-lengths 2048 --batches 8 --hold 1200 &
# 等輸出出現 "holding" 後：
uv run python experiments/2026-11-19-local-inference/measure_llm.py \
    --out data/t16/llm_with_torch.json --repeat 1 --keep-alive 2m
```

順序 B 是先跑 `measure_llm.py --ctx <N> --repeat 1 --keep-alive 15m`，再跑上面的 `measure_vram.py`，等到 "holding" 後再跑一次 `measure_llm.py --ctx <N> --repeat 1 --no-unload`。
