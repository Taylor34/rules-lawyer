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

## 2. 🤖 Handler（需要人處理） — 2026-11-19 16:24

- branch：feat/1220413792388036-local-inference
- 結果：需要人處理（AC1、AC2、AC6、AC7 完成；AC3–AC5 仍是受保護路徑，由人做）

### 摘要
Taylor 裝好 Ollama（systemd user service）後，補量了本機 LLM 的 context 與速度（AC2），以及三者同時載入的 VRAM（AC6）：num_ctx ≤ 16,384 能同時常駐，建議預設 8,192；32,768 不能（整卡頂到上限、三者都變慢）。README 照 Taylor 的評論補上安裝路徑、zstd 的替代指令，啟動方式改成 systemd 服務（AC7）。AC3–AC5 沒有變化，仍待人做。

### 需要人處理
- AC3–AC5：同第 1 段「需要人處理」第 2 項（`notebooks/cosine.ipynb`、`tests/golden/cosine_topk.json` 是受保護路徑，由人另開 PR）。PR #38 因此維持 draft。

### 決策紀錄
- 第 1 段沒有不可逆的待決題目；Taylor 在評論裡回覆了 README 的兩處修改，照做。
- LLM 量測用 `raw=True`、prompt 填到 `num_ctx × 0.9 − 256`、`num_predict=256`、temperature 0 — 理由：最壞情況（context 幾乎填滿），每輪生成 token 數固定、可比 — 替代：套 chat template 的真實問答 prompt（要等 T17、T18）— 改 `--fill`、`--num-predict` 重跑即可。
- num_ctx 量 4k／8k／16k／32k，不量 40,960 — 理由：卡上要求「context 長度的實測數字」，32k 已經是單獨使用時 11.4GB 的上限附近 — 要補量的話 `--ctx 40960`。
- AC6 量兩種載入順序（先 torch 後 LLM、先 LLM 後 torch）— 理由：Ollama 依載入當下的空閒 VRAM 決定 offload，順序不同結果可能不同；先 LLM 後 torch 才看得到 bge-m3、reranker 是否變慢 — 替代：只量一種順序。
- bge-m3 常駐時的 batch 用 2048×8（16,384 token）— 理由：第 1 段給 T27 的建議上限 — 換別的上限要重量 AC6。
- 「能同時常駐」的判準：三者都在 GPU（`ollama ps` 100%）、整卡沒有頂到上限、三個元件的速度和單獨使用時相差在 3% 內 — 理由：32k 時 `ollama ps` 仍是 100% 卻明顯變慢，只看 ps 不夠。
- 建議 T17 預設 `num_ctx` 8,192 — 理由：16k 只剩約 0.5GB，Windows 桌面浮動幾百 MiB — 替代：16,384 或 KV cache 量化 — IceBox：https://app.asana.com/0/0/1220712398993301
- `measure_llm.py` 只用標準函式庫，README 的執行指令用 `uv run python`（專案 3.14 環境）— 理由：專案 ruff 的 target 是 py314，format 會改成 3.14 才有的 `except A, B:` 語法，系統 python3（3.12）跑不了；不改 pyproject.toml 的 per-file-target-version — 替代：把這支加進 py39 的 per-file 設定，改用系統 python3。
- zstd 的替代做法用 `uv run --no-project --python 3.14 python -I -c` 加 tarfile 的 `"r:zst"` 與 `filter="data"` — 理由：這台沒有 zstd、不需要 sudo；uv 已經裝了 3.14 — 替代：`sudo apt install zstd`（README 也列了）。
- systemd unit 的內容照抄 Taylor 建好的 `~/.config/systemd/user/ollama.service`，不改 — 理由：評論說「改成寫這個 systemd 服務」。

### IceBox 建議
- [建議] 評估 Ollama 的 KV cache 量化，讓 16k–32k context 也能與 bge-m3、reranker 同時常駐（來自 T16） — 推薦：先維持 8k，需要長 context 時再評估 q8_0 — https://app.asana.com/0/0/1220712398993301

### 交付內容
- `experiments/2026-11-19-local-inference/measure_llm.py` — LLM 量測腳本（commit e0ece29）
- `experiments/2026-11-19-local-inference/README.md` — 新增「結果：本機 LLM（AC2）」「三者同時載入（AC6）」，改寫「本機推論服務的選定（AC7）」：安裝（含路徑與 sha256）、zstd 替代指令、systemd user service、重跑量測的指令；刪掉「尚未完成」表（commit e0ece29）
- 本機（不進版控）：`data/t16/llm_alone.json`、`llm_with_torch.json`、`b_*.json`、`procB.log`、`hold.log`

### 驗證方式
- 共用：branch `feat/1220413792388036-local-inference`，交付物 commit e0ece29。前提：Ollama 服務在 127.0.0.1:11434（`systemctl --user status ollama`），`ollama list` 有 `qwen3:8b`；nvidia-smi 在 `/usr/lib/wsl/lib/`（不在 PATH 上，腳本會自己找）。
- AC1：第 1 段已完成，本輪沒動那張表（只改了 README 第 4 行的狀態與環境表）。
- AC2：README「結果：本機 LLM（AC2）」表，num_ctx 4,096／8,192／16,384／32,768 各一列，有 prompt 處理與生成的 token/s。重跑：`uv run python experiments/2026-11-19-local-inference/measure_llm.py --out data/t16/llm_alone.json`（約 3 分鐘），生成速度應落在表上數字 ±5% 內。
- AC3、AC4：未完成，`notebooks/` 不存在（受保護路徑，由人做）。
- AC5：`ls tests/golden/cosine_topk.json` 本輪結束碼 2（由人做）。
- AC6：README「三者同時載入（AC6）」，順序 A、B 兩張表與「結論：能同時常駐，條件是 num_ctx ≤ 16,384；建議預設 8,192」。重跑步驟在 README 的「重跑量測」（約 15 分鐘）。
- AC7：README「本機推論服務的選定（AC7）」：Ollama v0.40.16、`qwen3:8b`、Q4_K_M；啟動指令是 systemd user service（unit 內容與 `systemctl --user enable --now ollama`）。服務實際在跑：`systemctl --user is-active ollama` → active，`curl -s http://127.0.0.1:11434/api/version` → `{"version":"0.40.16"}`。

### 過程與證據
開工前：`systemctl --user status ollama` → active (running)，`Listening on 127.0.0.1:11434 (version 0.40.16)`，`library=CUDA ... RTX 3060 ... total="12.0 GiB"`，`default_num_ctx=4096`。`ollama list` → `qwen3:8b 500a1f067a9f 5.2 GB`。AC5 的 `ls` → 結束碼 2。

AC2（單獨，第 2 次）：
```
4096  prompt 3428 tok  2131 tok/s  gen 56.2  ps 5328 MiB 100%  smi 1892→7359
8192  prompt 7083 tok  2053 tok/s  gen 51.9  ps 6020 MiB 100%  smi 1882→8045
16384 prompt 14479 tok 1810 tok/s  gen 44.8  ps 7188 MiB 100%  smi 1870→9224
32768 prompt 29184 tok 1405 tok/s  gen 34.9  ps 9388 MiB 100%  smi 1881→11388
```
第一次跑用了 `--keep-alive 0`，模型一跑完就卸載，ps 與 smi 量不到，那一次的數字不採用（速度與第二次一致）。

AC6 順序 A（bge-m3+reranker 常駐後整卡 4,702）：
```
4096  4697→10192  100%  gen 56.2
8192  4715→10888  100%  gen 51.4
16384 4713→11844  100%  gen 44.8
32768 4501→11997  100%  gen 35.0
```
AC6 順序 B（LLM 先載入）：
```
8192  llm 7491  three 10353  bge 1.092s rerank 1.238s  gen 51.1 prompt 2045
16384 llm 8705  three 11569  bge 1.138s rerank 1.147s  gen 44.3 prompt 1822
32768 llm 10899 three 11900  bge 1.388s rerank 1.413s  gen 34.0 prompt 1195
```
單獨基準：bge-m3 2048×8 1.06 秒、reranker 1.23 秒（第 1 段）。

zstd 替代指令：`python3.14 -I` 以 `tarfile.open(..., "r:zst")` 讀得到 80 個項目（頂層 `bin`、`lib`），28 個符號連結都是相對路徑，逐項 `tarfile.data_filter` 都通過；沒有實際解壓（Taylor 已經裝好）。發佈檔 sha256 `87bfafb2…f788d` 與第 1 段一致。

`uv run ruff check`、`uv run ruff format --check` 對 experiments/2026-11-19-local-inference 通過；format 後的 `measure_llm.py` 用 `uv run python ... --ctx 2048 --repeat 1 --num-predict 8` 跑過一次正常。

### 未完成與假設
- AC3–AC5：受保護路徑，由人做（同第 1 段）。
- 32k 變慢的原因推測是 Windows 驅動的 sysmem fallback，沒有查證。
- 順序 B 的「程序增量」（torch `mem_get_info`）在有其他程序用 GPU 時不可靠，README 已註明只用 nvidia-smi。

## 3. 🤖 Handler（首次處理） — 2026-11-19 22:04

- branch：feat/1220413792388036-local-inference（已跟上 develop b808a04；PR #38、#42 都已合併）
- 結果：送驗證

### 摘要
Taylor 在 PR #42（commit 4aa72e3，已合併進 develop）補上了 AC3–AC5 的 notebooks/cosine.ipynb 與 tests/golden/cosine_topk.json。這一輪逐條確認 AC1–AC7 在 develop（b808a04）上都成立，沒有改任何交付物，只補這段 log，送驗證。

### 決策紀錄
- 角色寫「首次處理」而不是「修正」— 這一輪的啟動指示沒有「工作：修正」，也沒有 🔍 Verifier 的報告；是「需要人處理」交回後的接續 — 無替代方案 — 無需重跑
- 不重量 AC1、AC2、AC6 的數字，只檢查 README 內容 — AC 都是 [inspect]，量測要佔 GPU 數分鐘到 20 分鐘，第 1、2 段已記錄重跑的一致性 — 重量一次 — 要重量時照 README「重跑量測」
- 不重跑 cosine notebook — AC3、AC4 是 [inspect] 存檔的輸出；notebook 是人做的受保護路徑，重跑會覆寫 golden — 重跑一次比對 — 無
- 另開一個 draft PR 放這段 log（branch 同上）— PR #38 已合併，log commit 要有 PR 才能回到 develop（CLAUDE.md 的 Git 工作流程）— 不開 PR、讓 log 留在 branch — 不要的話關掉 PR 即可

### IceBox 建議
無

### 交付內容
- 這一輪沒有新的交付物；AC 對應的檔案都已在 develop：
  - experiments/2026-11-19-local-inference/README.md（AC1、AC2、AC6、AC7）— commit c8e719d、e0ece29（PR #38）
  - notebooks/cosine.ipynb、tests/golden/cosine_topk.json（AC3–AC5）— commit 4aa72e3（PR #42，作者 Taylor）
- 這段 log — 見本檔的 commit

### 驗證方式
前提：在 branch feat/1220413792388036-local-inference 或 develop（b808a04 之後）上檢查；不需要啟動任何服務，也不需要 GPU。

- AC1：README「結果：bge-m3（AC1）」表，max_length 512／2048／8192 × batch 1／8／32，9 個組合每格都有峰值 allocated、reserved、程序增量與耗時。
- AC2：README「結果：本機 LLM（AC2）」表，num_ctx 4,096／8,192／16,384／32,768，每列有 prompt 處理與生成的 token/s（生成 56.2／51.9／44.8／34.9）。
- AC3：notebook 第 [10] 格（「## 4. 比對（AC3）」下方）的存檔輸出：「最大分數差距：2.45e-04（atol = 0.001）」「分數一致： True」「top-k 完全相同： True」。手寫版在第 [8] 格（numpy 的 cosine_matrix、brute_force_topk），官方在第 [5] 格（BGEM3FlagModel.compute_score 的 dense）。
- AC4：notebook 第 [12] 格（「## 5. 寫 golden」）的 golden dict 只用 official_doc_vecs、official_query_vecs、official_scores、official_topk，沒有 my_scores、my_topk 或 raw_*；格首註解也寫明。
- AC5：`ls tests/golden/cosine_topk.json` 結束碼 0（本輪實測）。
- AC6：README「三者同時載入（AC6）」：順序 A、B 兩張表都有整卡 MiB，「結論：能同時常駐，條件是 num_ctx ≤ 16,384；建議預設 8,192」，32,768 寫明不能。
- AC7：README「本機推論服務的選定（AC7）」表：Ollama v0.40.16、qwen3:8b、Q4_K_M；啟動指令在「啟動：systemd user service」（systemctl --user enable --now ollama）。

### 過程與證據
開工前（也是送驗前）的檢查，都在 HEAD b808a04：

```
$ ls tests/golden/cosine_topk.json; echo "exit=$?"
tests/golden/cosine_topk.json
exit=0
$ python3 -c "...g['topk'], len(g['doc_vecs']), len(g['doc_vecs'][0])"
[[0, 1, 9], [3, 4, 5], [6, 7, 8]] 12 1024     # 與 notebook 第 [5] 格印出的 official_topk 相同
$ git log -1 --format='%h %an %s' -- tests/golden/cosine_topk.json notebooks/cosine.ipynb
4aa72e3 Taylor feat: T16 cosine notebook 與 cosine top-k golden
```

- AC5 開工前已通過：它是人在 PR #42 做完的，這一輪本來就不由 bot 產生，所以不算「分不出做了與沒做」，不開 IceBox。
- notebook 第 [1] 格輸出的 REPO_ROOT 是 /home/taylor/rules-lawyer（Taylor 自己的 clone），golden 寫到那裡後經 PR #42 進來；內容與本 repo 的檔案一致（topk 相同）。

### 未完成與假設
無。假設 Taylor 的「已處理」指的就是 PR #42（AC3–AC5），依據是 PR #42 的 branch 名稱帶本任務 GID，且合併時間（13:57Z）在該評論（14:02Z）之前。

## 4. 🔍 Verifier — 2026-11-19 22:07

- branch：feat/1220413792388036-local-inference
- 驗證的 commit：445e83c0a4a7a79f9ccd2a4bd9eb980ca48ec51b（交付物與 origin/develop b808a04 相同；`git diff --stat origin/develop HEAD` 只有本 log 檔 +53 行）
- RESULT：PASS

### 摘要
通過 9/9 項，⚠️ 0 項，❌ 0 項。AC1–AC7 照卡上字面都成立，Taylor 在評論要求的 README 兩處修改也已在檔內。

### 情境判定
Context B：首次提交。評論裡沒有任何 🔍 Verification Agent 的報告；前兩則 🤖 是「需要人處理」交給人，人補完（PR #42）後第 3 段 🤖 才第一次送驗。驗證項目取自卡上的 AC1–AC7，加上 Taylor 2026-11-19 08:06Z 評論追加的 README 修改（X1）。

### 驗證報告
LOG ✅ 任務 log 連結
   - 驗證方式：process — 讀最新 🤖 評論的【詳細紀錄】，檢查 commit 內檔案與段落
   - 證據：網址是 blob/445e83c0a4a7a79f9ccd2a4bd9eb980ca48ec51b/<log 檔> 第 3 段；`git cat-file -e 445e83c…:<log 檔>` → EXISTS；`grep -n '^## ' <log 檔>` → 第 154 行「## 3. 🤖 Handler（首次處理） — 2026-11-19 22:04」。branch 與 origin 同步（`git status -sb` 無 ahead）。

AC1 ✅ bge-m3 VRAM 實測表
   - 驗證方式：inspect — experiments/2026-11-19-local-inference/README.md 第 44–64 行
   - 證據：表格 max_length 512／2048／8192 × batch 1／8／32，9 列，每列有峰值 allocated、峰值 reserved、程序增量、耗時（例如 512×1：1,096／1,116／1,148 MiB；8192×32：6,722／9,818／10,046 MiB）。卡上要求「至少兩種 max_length、兩種 batch，每個組合一個實測數字」→ 3×3 皆有數字。
   - Doc 邏輯：README 第 35–42 行的量測方式與 measure_vram.py 比對一致：reset_peak() 先 empty_cache 再 reset_peak_memory_stats（第 58–61 行）、max_memory_allocated／reserved（第 67–68 行）、mem_get_info（第 43 行）、return_dense=True、return_sparse=True、return_colbert_vecs=False（第 86–88 行）、use_fp16=True（第 158、177 行）；參數 --max-lengths 預設 512,2048,8192、--batches 預設 1,8,32（第 119–120 行）。

AC2 ✅ 本機 LLM 的 context 長度與生成速度
   - 驗證方式：inspect — README 第 76–97 行
   - 證據：num_ctx 4,096／8,192／16,384／32,768 四列，生成 56.2／51.9／44.8／34.9 token/s，prompt 處理 2,131／2,053／1,810／1,405 token/s；另寫明模型 context 上限 40,960、Ollama 預設 num_ctx 4,096。
   - Doc 邏輯：README 第 81–83 行與 measure_llm.py 比對一致：unload 用 keep_alive=0（第 66–67 行）、raw=True、num_predict、temperature 0（第 95–101 行）、速度 = eval_count／eval_duration 與 prompt_eval_count／prompt_eval_duration（第 115–119 行）、--fill 預設 0.9、target = num_ctx×fill − num_predict（第 138、168 行）、--num-predict 預設 256、--repeat 預設 2、--ctx 預設 4096,8192,16384,32768。

AC3 ✅ notebook 比對格，存檔輸出一致
   - 驗證方式：inspect — 用 python3 -I 讀 notebooks/cosine.ipynb 的 cells 與 outputs
   - 證據：第 [8] 格（cell 8）numpy 手寫 cosine_matrix 與 brute_force_topk（argsort）；官方在 cell 5（BGEM3FlagModel.compute_score 的 dense）；比對格 cell 10（exec 6）的存檔輸出：「最大分數差距：2.45e-04（atol = 0.001）」「分數一致： True」「top-k 完全相同： True」，且 assert 通過（沒有錯誤輸出）。

AC4 ✅ 寫 golden 的格用官方輸出
   - 驗證方式：inspect — cell 12（「## 5. 寫 golden」，exec 7）
   - 證據：golden dict 的 doc_vecs／query_vecs／scores／topk 來自 official_doc_vecs64、official_query_vecs64、official_scores、official_topk；用正規表示式找 cell 12 原始碼裡的 my_* 或 raw_* → []（沒有使用手寫版變數）。格首註解也寫明「只使用官方套件的輸出」。

AC5 ✅ golden 檔存在
   - 驗證方式：cmd — 照卡上字面執行
   - 證據：`ls tests/golden/cosine_topk.json; echo "exit=$?"` → 「tests/golden/cosine_topk.json」「exit=0」。補充：檔內 topk = [[0, 1, 9], [3, 4, 5], [6, 7, 8]]，和 notebook cell 5 印出的 official_topk 相同；package FlagEmbedding==1.4.2，doc_vecs 12×1024。最後修改的 commit 是 4aa72e3（作者 Taylor）。

AC6 ✅ 三者同時載入的 VRAM 與能否常駐
   - 驗證方式：inspect — README 第 99–137 行
   - 證據：順序 A（4 種 num_ctx）與順序 B（3 種 num_ctx）兩張表都有整卡 MiB（例如 A 8,192：載入 LLM 後 10,888 MiB；B 8,192：三者常駐 10,353 MiB）；第 126 行標題「結論：能同時常駐，條件是 num_ctx ≤ 16,384；建議預設 8,192」，第 130 行寫明 32,768「不能同時常駐」。推測（sysmem fallback）有標「沒有查證」，符合 CLAUDE.md。

AC7 ✅ 推論服務、模型、量化與啟動指令
   - 驗證方式：inspect — README 第 139–217 行
   - 證據：表格「推論服務 Ollama v0.40.16」「模型 qwen3:8b」「量化 Q4_K_M」；啟動指令在「啟動：systemd user service」：unit 檔內容（ExecStart=%h/.local/opt/ollama/bin/ollama serve）與 `systemctl --user enable --now ollama`；另有安裝與 `ollama pull qwen3:8b` 指令。

X1 ✅ Taylor 評論追加的 README 兩處修改（2026-11-19 08:06Z）
   - 驗證方式：inspect — README 第 154–207 行
   - 證據：(1)「安裝指令補上路徑」：第 157–165 行用 ~/.local/opt/ollama-dl/、~/.local/opt/ollama/ 的完整路徑；「zstd 解不開時的替代做法寫成實際指令」：第 168–180 行是可直接執行的 uv run … tarfile.open(src, "r:zst") 指令。(2)「啟動方式改成 systemd 服務」：第 184–207 行有 ollama.service unit 與 systemctl 指令。

### 結論
全部驗收條件成立，交付物就是 develop b808a04 上的內容，本 branch 只多 Handler 的 log commit。評論追加的條件（X1）請搬回描述、寫成 AC。

### IceBox 建議
無
