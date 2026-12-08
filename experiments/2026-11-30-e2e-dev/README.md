# 2026-11-30 端到端 runner：dev 上的引用正確率、延遲、token 與成本（T41）

- Asana 任務：T41 引用格式與端到端 runner（test set）（GID 1220413792591393）
- 狀態：**三組都已執行（2026-11-30）**。本機 v0、本機 v3 由 pipeline 的 bot 執行；Sonnet 5.5 加檢索會呼叫付費 API，bot 不呼叫，由 Taylor 在本機照第 3 節執行（commit `5b081b5`），結果已填入第 2 節。
- 目的：用 T41 新增的 `e2e` 指令，一個指令跑完檢索、生成、引用計分，記下 plan.md 3.4（決策 #10）三組在 dev 上的引用正確率、延遲、token 與每題成本。答對率的評分不在這份紀錄（T43 用 T20 的標準做）。
- 範圍：只跑 dev。**test 只能跑一次，放在 T43**；第 4 節只留指令，本任務沒有執行。
- 本檔不引用回答原文與規則原文，只寫輸出檔的位置、設定雜湊與數字。輸出檔放 `data/`，不進版控。

## 1. 設定

| 項目 | 本機 v0 | 本機 v3 | Sonnet 5.5 加檢索 |
|---|---|---|---|
| 生成器 | `ollama`，`qwen3:8b`（digest `500a1f067a9f…`） | 同左 | `anthropic`，`claude-sonnet-5-5` |
| 生成參數 | `num_ctx` 8192、`num_predict` 1024、temperature 0、seed 0、`think` false | 同左 | effort `high`、`max_tokens` 16,000、thinking `{"type": "adaptive"}`、不送取樣參數（見 `eval/harness/README.md`「雲端 adapter」） |
| 參考文字 | 無（閉卷） | `scripts.experiment_retrievers:rerank` 的前 5 名 | 同左 |
| 檢索參數 | 無 | v3 的 C8：`{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}`（`experiments/2026-11-26-v3/README.md`） | 同左 |
| 文字層 | 無 | `scripts.text_layers:provider` | 同左 |
| prompt | `PROMPT_VERSION` 1，閉卷版 | `PROMPT_VERSION` 1，附段落版（段落編成 `[1]`…`[5]`，要求在句子後面標編號） | 同左 |
| 單價（美元／百萬 token） | 0／0（本機推論，只算 API 費用，不含電費與硬體） | 0／0 | input 2、output 10（含 thinking）；2026-11-30 T40 查證官方定價頁 https://platform.claude.com/docs/en/about-claude/pricing ，本任務沒有重新查證 |
| 設定雜湊 | `6f4abfe28362…` | `f7b73cc1341e…` | `62575e9dc467…`（和 bot 在不呼叫 API 的情況下算出的預期值相同；與 T40「固定一次檢索」是同一組設定） |

- 評測集：`eval/dataset/w40k.toml` **0.3.0**（sha256 `8401f42f0292…`），dev、`ready`、清楚版，26 題；其中 3 題無答案題（`w40k-009`、`w40k-034`、`w40k-036`）不計引用正確率，計分 23 題。
- 程式：branch `feat/1220413792591393-e2e-runner-citations`，commit `454f946`。
- 硬體：RTX 3060 12GB（WSL2）。開跑前 GPU 已用 2.4GB；Ollama 與 bge-m3、reranker 同時常駐，沒有出現 VRAM 不足。
- 控制變因：本機 v0 與本機 v3 只差在有沒有放檢索段落；本機 v3 與 Sonnet 5.5 加檢索只差在生成器（檢索器、參數、k、文字層、prompt 相同）。

## 2. 結果（dev，清楚版）

| 項目 | 本機 v0 | 本機 v3 | Sonnet 5.5 加檢索 |
|---|---|---|---|
| 作答輸出 | `data/answers/v0-closed-book_w40k-0.3.0_dev_6f4abfe28362.json` | `data/answers/top-k_w40k-0.3.0_dev_f7b73cc1341e.json` | `data/answers/top-k_w40k-0.3.0_dev_62575e9dc467.json` |
| e2e 彙總 | `data/e2e/v0-closed-book_w40k-0.3.0_dev_6f4abfe28362.json` | `data/e2e/top-k_w40k-0.3.0_dev_f7b73cc1341e.json` | `data/e2e/top-k_w40k-0.3.0_dev_62575e9dc467.json` |
| 設定雜湊 | `6f4abfe28362cd1a…` | `f7b73cc1341e14f1…` | `62575e9dc4677dbb…` |
| 題數／回答／失敗 | 26／26／0 | 26／26／0 | 26／26／0 |
| 到達生成上限 | 0 | 1（`w40k-027`） | 0 |
| **引用正確率**（門檻 1.0） | **0/23（0.00）** | **8/23（0.35）** | **8/23（0.35）** |
| 引用正確率（門檻 0.5） | 0.00 | 0.35 | 0.35 |
| 正確／錯的段落／沒有引用／失敗 | 0／0／23／0 | 8／15／0／0 | 8／15／0／0 |
| 引用精確度（平均） | —（沒有引用） | 0.72 | 0.43 |
| 引用到舊版段落的題數 | 0 | 0 | 0 |
| **端到端延遲**（秒，平均／中位數） | **2.20／1.90** | **4.36／2.33** | **9.12／7.60** |
| 模型延遲（秒，平均／中位數） | 2.20／1.90 | 2.25／1.34 | 6.88／6.31 |
| 檢索耗時（秒，平均／中位數） | 無 | 2.11／0.91（最大 32.4 是第一題 `w40k-001`，其餘每題約 1 秒以內） | 2.24／1.10（最大 30.6 是第一題 `w40k-001`） |
| prompt／completion token | 3,103／3,205 | 25,815／3,125 | 38,986／22,996（completion 含 thinking 10,879） |
| **token 總數** | **6,308** | **28,940** | **61,982** |
| **每題成本**（美元） | **0**（本機） | **0**（本機） | **0.0118**（26 題合計 0.3079） |

- 數字來自 e2e 彙總的 `summary`（`latency_s.end_to_end`、`latency_s.model`、`citations.clear`、`total_tokens`、`cost_per_question_usd`）。端到端延遲是每題的模型延遲加檢索耗時，只算回答成功的題目。
- 本機 v0 的引用正確率依定義是 0：閉卷沒有段落可引用，每題都是「沒有引用」。這一組的引用正確率只是讓三組的欄位一致，不代表回答錯。
- 本機 v3 的錯的段落 15 題：`w40k-001`、`005`、`008`、`011`、`012`、`014`、`016`、`017`、`020`、`021`、`022`、`024`、`027`、`030`、`033`。
- Sonnet 5.5 加檢索的錯的段落也是 15 題，和本機 v3 是同樣的 15 題；引用正確的 8 題也相同。兩組的檢索器、參數與 k 相同，放進 prompt 的段落一樣。
- 健全性檢查：把本機 v3 每題的前 5 名全部當成「有引用」重新計分，命中也是 8/23，而且是同樣的 8 題。引用正確的題目都在檢索命中的題目裡（引用不可能覆蓋沒有放進 prompt 的段落），這一次兩者完全重合：檢索有找到必要段落的題目，模型都引用到了；其餘 15 題的必要段落沒有出現在前 5 名。這只是 dev 26 題的描述，不是結論。
- 重跑的差異：同一個 commit 之前的工作目錄先跑過一次（`temp/t41/first-run/`，程式差別只在 `run_answers` 的計時函式可以注入），引用的結果逐題相同；token 與延遲略有差異（本機 v3：token 總數 28,946、端到端延遲 4.85／2.73 秒）。Ollama 在固定 temperature 與 seed 下也不保證逐字相同（`eval/harness/README.md` 已知限制），表中以 commit `454f946` 這一次為準。

## 3. Sonnet 5.5 加檢索（人在本機執行）

前提與 T40 第 2 節相同：`ANTHROPIC_API_KEY` 只帶在這一個指令前面、不要 export（repo 根目錄 `CLAUDE.md`「雲端 API」）；GPU、pgvector（`rules_lawyer.chunks_s1_256`）與 `data/` 的文字層要準備好。

```sh
ANTHROPIC_API_KEY="$(cat ~/.config/rules-lawyer/anthropic.key)" uv run --group model python -m eval.harness e2e eval/dataset/w40k.toml --adapter anthropic --model claude-sonnet-5-5 --retriever scripts.experiment_retrievers:rerank --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' --top-k 5 --text-layers scripts.text_layers:provider --input-price 2 --output-price 10
```

- 預估花費：約 0.37 美元（T40 第 4 節「固定一次檢索」的粗估，26 題；沒有實測）。執行後照 stderr 的結果表填第 2 節，並記下實際的 token 數與成本。
- 執行紀錄（2026-11-30，Taylor 在本機，commit `5b081b5`）：26 題全部回答，失敗 0、拒答 0、到達生成上限 0；prompt 38,986、completion 22,996（含 thinking 10,879）；成本 0.3079 美元（token 數乘第 1 節的單價，沒有和 Console 的用量頁核對）。設定雜湊與預期相同。
- 設定雜湊不是 `62575e9dc467…` 時，代表設定和第 1 節不同，要先查原因。
- 這組和 T40 的「固定一次檢索」是同一組設定。T40 的那一組如果已經用 `answer` 跑過，可以不重跑，改用 `cite` 計分（不呼叫 API）：`uv run python -m eval.harness cite eval/dataset/w40k.toml data/answers/top-k_w40k-0.3.0_dev_62575e9dc467.json --report data/e2e/top-k_w40k-0.3.0_dev_62575e9dc467.json --input-price 2 --output-price 10`。但 T41 之前的 `answer` 輸出沒有檢索耗時，端到端延遲只會是模型延遲，表中要註明。

## 4. test split 的指令（本任務沒有執行）

test 只能跑一次（ADR-0001 第 6 節），而 verifier 會重跑驗收指令，所以 **T41 沒有執行下面任何一行**，test 的唯一一次執行放在 T43。T43 執行時把輸出的位置與數字記進該任務的實驗紀錄。

```sh
# 本機 v3 在 test 上的端到端執行（本任務沒有執行）
uv run --group model python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter ollama --retriever scripts.experiment_retrievers:rerank --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' --top-k 5 --text-layers scripts.text_layers:provider --input-price 0 --output-price 0
```

另外兩組只差在參數（同樣**本任務沒有執行**）：

- 本機 v0：`uv run python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter ollama --input-price 0 --output-price 0`
- Sonnet 5.5 加檢索：第 3 節的指令加上 `--split test`（會呼叫付費 API）。

## 5. 已知限制

- **引用正確只看覆蓋，不扣多引用**：引用了正確段落、又多引用無關段落，仍算正確；多引用的程度看引用精確度。要不要改成更嚴的定義另外評估（IceBox 建議，見任務 log）。
- **引用格式沿用 `PROMPT_VERSION` 1 的 `[n]` 標記**，沒有改 prompt：改 prompt 會讓設定雜湊和 T40、T29 的輸出對不起來。結構化輸出的比較已有 IceBox 建議（來自 T17）。
- 本機的每題成本記成 0，只代表沒有 API 費用；電費、GPU 的時間成本沒有算。
- 本機的延遲是 RTX 3060 加 Ollama 的數字，和雲端 API 的牆鐘時間（含網路與重試）不是同一種條件。檢索耗時的第一題 32.4 秒，其餘約 1 秒，推測第一題含 bge-m3 與 reranker 的載入（沒有另外量測），所以平均遠大於中位數。
- 本機 v3 有 1 題（`w40k-027`）到達生成上限（`num_predict` 1024），回答被截斷，引用照截斷前的文字計分。
