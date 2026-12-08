# 2026-11-30 agent 三組對照：不檢索／固定一次檢索／agent 自行檢索（T40）

- Asana 任務：T40 agent 三組對照（不檢索／固定一次／agent 自行檢索）（GID 1220413643008725）
- **狀態：已執行（2026-11-30）。** 程式、測試與這份紀錄的骨架由 pipeline 的 bot 完成（branch `feat/1220413643008725-agent-compare`），bot 不呼叫雲端 API。三組由 Taylor 在本機執行，結果見第 3 節。「固定一次檢索」沿用 T41 用 `e2e` 跑出來的回答檔（同一組設定、設定雜湊相同），沒有另外再跑一次。
- 目的：同一個模型（Sonnet 5.5）、同一個檢索設定（v3 的 C8）下，比較三種用法的 token、延遲與檢索次數：不檢索、程式固定先檢索一次、agent 自己決定要不要檢索與檢索幾次。答對率的評分不在這份紀錄，在 T43 用 T20 的標準做。
- 「不檢索」與「固定一次檢索」兩組也是 plan.md 3.4（決策 #10）的 Sonnet 5.5 閉卷、Sonnet 5.5 加檢索，可以共用。
- 本檔不引用回答原文與規則原文，只寫輸出檔的位置、設定與數字。輸出檔放 `data/answers/`，不進版控。

## 1. 設定

| 項目 | 不檢索 | 固定一次檢索 | agent 自行檢索 |
|---|---|---|---|
| 指令 | `answer`（閉卷） | `answer --retriever … --top-k 5` | `agent`（T40 新增） |
| model ID | `claude-sonnet-5-5` | 同左 | 同左 |
| effort | `high`（明確送出，`output_config.effort`） | 同左 | 同左，每一回合都送 |
| thinking | `{"type": "adaptive"}`，摘要不存 | 同左 | 同左；thinking 區塊原封不動接回下一回合 |
| max_tokens | 16,000（含 thinking，每一次請求），不用 streaming | 同左 | 同左（每一回合） |
| 取樣參數 | 不送（`sampling` 記成 `{"custom_sampling": false}`） | 同左 | 同左 |
| fallback | 不啟用；拒答記成 `finish_reason` 為 `refusal` 的回答 | 同左 | 同左 |
| 檢索進入點 | 無 | `scripts.experiment_retrievers:rerank` | 同左（每次工具呼叫都查它） |
| 檢索參數 | 無 | `{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}`（v3 的 C8，`experiments/2026-11-26-v3/README.md` 5.5 節） | 同左 |
| top-k | 無 | 5（沿用 T30a 的簡易生成，沒有另外調） | 5（每次工具呼叫回傳前 5 筆） |
| 文字層 | 無 | `scripts.text_layers:provider` | 同左 |
| 工具 | 無 | 無（程式先檢索一次，再把段落放進 prompt） | `search_rules`（參數只有 `query`，`strict: true`），`tool_choice` 是 `auto` |
| 工具呼叫上限 | 無 | 無 | **每題 5 次**（`--max-tool-calls 5`）。超過的呼叫不執行，回 `is_error` 的結果請模型用已有的段落作答，記 `tool_limit_reached`；被告知後仍要求工具時該題結束，`finish_reason` 記成 `tool_limit` |
| prompt | `PROMPT_VERSION` 1，閉卷版 | `PROMPT_VERSION` 1，附段落版 | system 提示同左（`PROMPT_VERSION` 1）；user 指示是 `AGENT_PROMPT_VERSION` 1（`src/rules_lawyer/generation/agent.py`） |
| 預期的設定雜湊 | `089307818ab0…`（與 T37 的 Sonnet 5.5 閉卷相同：設定一樣，只有評測集版本不同） | `62575e9dc467…` | `657ea50a9b45…` |
| SDK | `anthropic==2.13.0` | 同左 | 同左 |

- 預期的設定雜湊是 bot 用同一份設定在不呼叫 API 的情況下算出來的（設定雜湊只由設定決定，不含評測集與回答）。實際跑出來的雜湊不同時，代表設定和這張表不一樣，要先查原因。
- 評測集：開跑時 develop 上的 `eval/dataset/w40k.toml`。2026-11-30 骨架寫成時是 **0.3.0**（sha256 `8401f42f0292…`，dev 26 題、test 10 題，develop `3c72f7d`）。T37 的 Sonnet 5.5 閉卷回答檔是 0.2.0（19 題），不能共用，所以「不檢索」要用同一版重跑。開跑時版本若已不是 0.3.0，照實際版本記在第 3 節，輸出檔名裡的版本也會跟著變。
- 範圍：dev、`ready` 的題目、清楚版（`question_clear`）。runner 支援 `--split test`，但這份紀錄不跑 test。
- 控制變因：三組的模型、effort、max_tokens、system 提示、評測集版本相同；後兩組的檢索器、參數、top-k、文字層相同。差別只在「要不要檢索、由誰決定、檢索幾次」。agent 組多了工具定義、工具的 system prompt（官方定價頁：Sonnet 5.5 用 `auto` 時另加 286 token）與 agent 的 user 指示，這些也是 agent 用法本身的成本，不另外扣除。
- 延遲：三組的 `latency_s` 都只含模型請求（agent 是各回合加總）。agent 的檢索耗時另記在 `retrieval_latency_s`；骨架寫成時「固定一次檢索」的 `answer` 輸出沒有記錄檢索耗時，T41 之後才有（見第 5 節）。

## 2. 執行步驟（人在本機執行）

前提：

- `ANTHROPIC_API_KEY`：第 1～3 行會呼叫付費 API。照 repo 根目錄 `CLAUDE.md`「雲端 API」的寫法，只在每一行指令前面帶 key，不要 export。Console 已設支出上限。
- GPU 與 pgvector：第 2、3 行的 C8 檢索器要 GPU（bge-m3 與 reranker，各約 1.1GB VRAM；生成在雲端，不佔本機 VRAM）、pgvector 服務在執行（`docker compose up -d`）、索引表 `rules_lawyer.chunks_s1_256` 已建好，以及 `data/` 的文字層（見 `scripts/README.md`）。缺件時的行為（2026-11-30 用假 adapter 實跑確認）：
  - pgvector 連不上或沒有 `data/` 的文字層：第一次檢索時丟出沒有攔截的例外（`psycopg.OperationalError`／`KeyError`），印出 traceback、結束碼 `1`、不寫輸出檔。第 2 行在送出任何 API 請求之前停；第 3 行要等第一題的第一回合（模型要求檢索）之後才停，會花掉一次請求。
  - 沒有 GPU：不會停，檢索改在 CPU 上跑，結束碼照常，但每次檢索要幾十秒（示範評測集 4 題實測平均約 37 秒），agent 組的 `retrieval_latency_s` 也不能和 GPU 的數字比。開跑前先用 `nvidia-smi` 確認 GPU 看得到。
- 在本任務的 branch（PR 合併後改在 develop）執行，`uv sync`；先記下評測集版本：`grep -m1 '^version' eval/dataset/w40k.toml`。

三組各一行（不給 `--out`：檔名含設定雜湊，寫到 `data/answers/`）：

```sh
# 1. 不檢索
uv run python -m eval.harness answer eval/dataset/w40k.toml --adapter anthropic --model claude-sonnet-5-5

# 2. 固定一次檢索
uv run --group model python -m eval.harness answer eval/dataset/w40k.toml --adapter anthropic --model claude-sonnet-5-5 --retriever scripts.experiment_retrievers:rerank --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' --top-k 5 --text-layers scripts.text_layers:provider

# 3. agent 自行檢索
uv run --group model python -m eval.harness agent eval/dataset/w40k.toml --adapter anthropic --model claude-sonnet-5-5 --max-tool-calls 5 --retriever scripts.experiment_retrievers:rerank --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' --top-k 5 --text-layers scripts.text_layers:provider
```

彙總數字（只讀輸出檔，不呼叫 API、不花錢；路徑是評測集 0.3.0 時的預期檔名，版本或設定雜湊不同時照 stderr 印出的「已寫入」路徑替換）：

```sh
uv run python -m eval.harness summarize data/answers/v0-closed-book_w40k-0.3.0_dev_089307818ab0.json data/answers/top-k_w40k-0.3.0_dev_62575e9dc467.json data/answers/agent_w40k-0.3.0_dev_657ea50a9b45.json --input-price 2 --output-price 10
```

- 每個指令的 stderr 會印出寫入的路徑、設定雜湊與「題數：…，回答 …，失敗 …」；agent 另印檢索次數、工具呼叫達上限的題數、模型延遲與檢索耗時。有拒答時另印「拒答 N 題」。
- 結束碼 `1` 而且有寫出輸出檔，代表有題目失敗（例如 API 錯誤），`error` 欄位有訊息；失敗的題目要重跑整份，不要手動補。結束碼 `1` 但沒有輸出檔、stderr 是 traceback，是檢索器的環境沒準備好（見上方前提）。
- `summarize` 的 JSON 寫到 stdout，第 3 節結果表的 Markdown 列印到 stderr，可以直接貼進第 3 節。成本用 `prompt_tokens × 2 + completion_tokens × 10`（美元／百萬 token）計算；`cache_tokens` 不是 0 時要依快取單價另外核算（adapter 與 agent 都不設 `cache_control`，預期是 0）。
- agent 組的檢索軌跡在輸出檔逐題的 `retrieval_trace`：每次呼叫的查詢字串（`query`）與回傳的段落（`results` 的 `doc`、`spans`）。欄位說明見 `eval/harness/README.md` 的「agent 組」。

## 3. 結果（2026-11-30 執行）

| 項目 | 不檢索 | 固定一次檢索 | agent 自行檢索 |
|---|---|---|---|
| 輸出檔路徑 | `data/answers/v0-closed-book_w40k-0.3.0_dev_089307818ab0.json` | `data/answers/top-k_w40k-0.3.0_dev_62575e9dc467.json` | `data/answers/agent_w40k-0.3.0_dev_657ea50a9b45.json` |
| 設定雜湊 | `089307818ab04a94…` | `62575e9dc4677dbb…` | `657ea50a9b4500ca…` |
| 評測集版本與 sha256 | 0.3.0，`8401f42f0292…` | 同左 | 同左 |
| 題數／回答／失敗 | 26／26／0 | 26／26／0 | 26／26／0 |
| 拒答、到達 max_tokens 的題數 | 0、0 | 0、0 | 0、0 |
| prompt token 總數 | 4,126 | 38,986 | 198,212（各回合加總） |
| completion token 總數（含 thinking） | 23,786（thinking 14,684） | 22,996（thinking 10,879） | 20,973（thinking 2,913；各回合加總） |
| token 總數（prompt＋completion） | 27,912 | 61,982 | 219,185 |
| 模型延遲（秒，平均／中位數／最大） | 7.87／7.27／14.40 | 6.88／6.31／13.42 | 8.95／8.57／13.21（每題各回合加總） |
| 檢索耗時（秒，平均） | 無（不檢索） | 2.24（中位數 1.10；見第 5 節） | 3.70（中位數 2.65；每題各次檢索加總） |
| 平均檢索次數 | 0 | 1 | 3.15（共 82 次，最多 5） |
| 不檢索就作答的題數 | 全部 | 0 | 0 |
| 工具呼叫達上限的題數 | 無 | 無 | 0 |
| 平均回合數 | 1 | 1 | 2.65（最多 4） |
| 成本（美元） | 0.2461 | 0.3079 | 0.6062 |

- 數字來自第 2 節的 `summarize`（agent 的不檢索題數、平均回合數在輸出檔的 `summary.retrieval_calls.zero`、`summary.turns.mean`）。
- 執行：Taylor 在本機（RTX 3060，WSL2），程式是 T41 的 branch `feat/1220413792591393-e2e-runner-citations`（commit `5b081b5` 與 `a6260d3`，兩者程式相同；當時 PR #99 還沒合併）。「不檢索」與「agent 自行檢索」照第 2 節的第 1、3 行；「固定一次檢索」沒有跑第 2 行，沿用 T41 的 `e2e` 指令產生的回答檔（`experiments/2026-11-30-e2e-dev/README.md` 第 3 節；`e2e` 先照 `answer` 作答再計分，設定雜湊與第 2 行相同）。
- 三組的結束原因都是 `stop`，`cache_tokens` 都是 0。
- 成本合計 1.1602 美元（token 數乘第 4 節的單價，沒有和 Console 的用量頁核對）；第 4 節的粗估是典型約 1.7 美元。
- 這份紀錄只產生回答與用量，不評分，也不下結論。

## 4. 預估成本與單價

單價（美元／百萬 token，2026-11-30 查證官方定價頁 https://platform.claude.com/docs/en/about-claude/pricing ）：

| model | input | output（含 thinking） | 快取讀取 |
|---|---|---|---|
| `claude-sonnet-5-5` | 2 | 10 | 0.10（本實驗不設 `cache_control`，預期用不到） |

預估（粗估，沒有實測；基準是 T37 的 Sonnet 5.5 閉卷實測：每題 prompt 約 160、completion 約 1,060 token，約 0.011 美元）：

| 組別 | 每題的假設 | 26 題約 |
|---|---|---|
| 不檢索 | 同 T37 | 0.29 美元 |
| 固定一次檢索 | prompt 多 5 段，每段以 350 token 計（chunk 上限是 bge-m3 的 256 token，換成 Claude 的 tokenizer 的比例沒有量測），約 1,900；completion 同 T37 | 0.37 美元 |
| agent 自行檢索（典型） | 檢索 2 次、3 回合；每回合重送完整對話（含前幾回合的段落與 thinking），prompt 三回合合計約 8,500，completion 合計約 2,100 | 1.0 美元 |
| agent 自行檢索（上限） | 每題都用滿 5 次再被擋一次，7 回合；prompt 合計約 40,000，completion 合計約 7,000 | 3.9 美元 |

- 三組合計：典型約 **1.7 美元**，agent 全部用滿上限時約 **4.6 美元**。任務卡的粗估是 1–3 美元。
- agent 的回合數與檢索次數是假設，實際由模型決定；成本以第 3 節的實測為準。

## 5. 已知限制

- **「固定一次檢索」的檢索耗時是 T41 之後才有的**：骨架寫成時 `answer` 輸出的 `latency_s` 只含生成、沒有記檢索時間；T41（PR #99）讓簡易生成也記 `retrieval_latency_s`。這次的回答檔是用 T41 的程式跑的，所以第 3 節有這一組的檢索耗時。兩組檢索耗時的最大值都在第一題 `w40k-001`（固定一次檢索 30.6 秒、agent 27.1 秒），遠大於中位數；推測含 bge-m3 與 reranker 的載入，沒有另外量測。平均受這一題影響，所以第 3 節同時列中位數。
- 雲端模型不能固定取樣，重跑的回答與 agent 的檢索次數都不會逐次相同；結果只對應第 3 節的輸出檔。
- agent 的查詢字串由模型產生，可能是英文或中文，也可能和題目不同；它是 agent 用法的一部分，不另外控制。
- 拒答算在回答裡（不算失敗），評分時另外看。`tool_limit` 結束的題目回答可能是空字串，也算在回答裡。
