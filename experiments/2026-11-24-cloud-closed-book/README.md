# 2026-11-24 雲端閉卷：Opus 5.5 與 Sonnet 5.5 的 v0 對照基準（T37）

- Asana 任務：T37 雲端 adapter 與 v0 雲端閉卷（GID 1220413730326431）
- **狀態：已執行（2026-11-25）**。兩份回答檔在 Taylor 的本機產生（develop `2f1edb4`，PR #76 合併之後），結果見第 3 節。pipeline 的執行環境沒有 `ANTHROPIC_API_KEY`，所以這一步不是由 pipeline 執行。
- 目的：取得 plan.md 決策 #10、3.4 的對照基準：LLM 直接作答（閉卷、不檢索）。Opus 5.5 是「RAG 更快、更省、更準」比較的對象；Sonnet 5.5 是之後「Sonnet 5.5 加檢索」那一組的閉卷版本，用來分開模型本身與檢索的效果。
- 本檔不引用回答原文與規則原文，只寫回答檔的位置、設定與數字。回答檔放 `data/answers/`，不進版控。

## 1. 設定

| 項目 | Opus 5.5 | Sonnet 5.5 |
|---|---|---|
| model ID | `claude-opus-5-5` | `claude-sonnet-5-5` |
| effort | `high`（明確送出；這個模型的 API 預設是 `medium`） | `high`（明確送出；API 預設也是 `high`） |
| thinking | `{"type": "adaptive"}`（不能關），摘要不存 | 同左 |
| max_tokens | 16,000（含 thinking），不用 streaming | 同左 |
| 取樣參數 | 不送 temperature、top_p、top_k、seed（模型不接受），輸出的 `sampling` 是 `{"custom_sampling": false}` | 同左 |
| fallback | 不啟用；拒答記成 `finish_reason` 為 `refusal` 的回答 | 同左 |
| prompt | `PROMPT_VERSION` 1，閉卷版（與本機 v0 相同的 system 與 user 文字） | 同左 |
| SDK | `anthropic==2.13.0` | 同左 |

- 評測集：開跑時 develop 上的 `eval/dataset/w40k.toml`。2026-11-24 查到的版本是 **0.2.0**，和本機 v0（`experiments/2026-11-23-v0-closed-book/`，回答檔設定雜湊 `6f4abfe28362`）相同，所以本機 v0 不必重跑。開跑時若版本不是 0.2.0，要用同一版重跑本機 v0（指令見第 2 節），並把回答檔路徑列進第 3 節。
- 範圍：dev、`ready` 的題目、清楚版（`question_clear`）。test 在 T43 之前不跑。
- 控制變因：兩個模型的 prompt、評測集版本、effort、max_tokens 相同；差別只有 model。和本機 v0 比較時，prompt 與評測集相同，但模型、取樣方式（本機 temperature 0、seed 0；雲端不能指定）與硬體不同。

## 2. 執行步驟（人在本機執行）

前提：`ANTHROPIC_API_KEY` 已設定，Console 已設支出上限（plan.md 決策 #3）。預估成本見任務卡：兩份合計約 0.1–2.7 美元，上限約 9.2 美元。

```sh
git switch feat/1220413730326431-cloud-adapter && uv sync
grep -m1 '^version' eval/dataset/w40k.toml      # 記下評測集版本

# 兩份回答檔（不給 --out：檔名含設定雜湊，寫到 data/answers/）
uv run python -m eval.harness answer eval/dataset/w40k.toml --adapter anthropic --model claude-opus-5-5
uv run python -m eval.harness answer eval/dataset/w40k.toml --adapter anthropic --model claude-sonnet-5-5

# 評測集版本不是 0.2.0 時才需要：本機 v0 用同一版重跑
uv run python -m eval.harness answer eval/dataset/w40k.toml --adapter ollama --model qwen3:8b --temperature 0 --seed 0

# 算出第 3 節要填的數字（只讀回答檔，不呼叫 API）
uv run python experiments/2026-11-24-cloud-closed-book/summarize.py data/answers/<Opus 的回答檔> data/answers/<Sonnet 的回答檔>
```

- 2026-11-25 實際執行時的差異：adapter 已合併，所以在 develop（`2f1edb4`）執行，沒有切 branch；key 沒有 export，只在每個 answer 指令前面帶 `ANTHROPIC_API_KEY="$(cat <key 檔>)"`；先跑 Sonnet 5.5、再跑 Opus 5.5。評測集版本是 0.2.0，本機 v0 沒有重跑。
- 每個 answer 指令的 stderr 會印出寫入的路徑、設定雜湊與「題數：…，回答 …，失敗 …」；有拒答時另印「拒答 N 題」。
- 結束碼 `1` 代表有題目生成失敗（例如 API 錯誤），回答檔照寫，`error` 欄位有訊息；失敗的題目要重跑整份，不要手動補。
- `summarize.py` 的成本用 `prompt_tokens × input 單價 + completion_tokens × output 單價` 計算；它印出快取 token 不是 0 的提醒時，要依快取單價重新核算。

## 3. 結果（2026-11-25 執行）

| 項目 | Opus 5.5 | Sonnet 5.5 |
|---|---|---|
| 回答檔 | `data/answers/v0-closed-book_w40k-0.2.0_dev_3a1c3ef20fcc.json` | `data/answers/v0-closed-book_w40k-0.2.0_dev_089307818ab0.json` |
| 產生它的指令 | 第 2 節第一個 answer 指令 | 第 2 節第二個 answer 指令 |
| 設定雜湊 | `3a1c3ef20fcc` | `089307818ab0` |
| effort | `high` | `high` |
| 評測集版本 | w40k 0.2.0（sha256 `1e82e38e76fd…`） | 同左 |
| 題數 | 19 | 19 |
| 回答／失敗 | 19／0 | 19／0 |
| 拒答的題數 | 0 | 0 |
| 到達 max_tokens 的題數 | 0 | 0 |
| prompt token 總數 | 3,036 | 3,036 |
| completion token 總數（含 thinking） | 29,175（其中 thinking 18,782） | 20,192（其中 thinking 13,175） |
| 成本（美元） | 0.5956 | 0.2080 |
| 延遲（秒，平均／中位數／最大） | 15.05／14.26／31.74 | 9.10／8.95／16.68 |

單價（美元／百萬 token，2026-11-24 查證官方定價頁 https://platform.claude.com/docs/en/about-claude/pricing ）：

| model | input | output（含 thinking） |
|---|---|---|
| `claude-opus-5-5` | 4 | 20 |
| `claude-sonnet-5-5` | 2 | 10 |

- 數字來自 `summarize.py` 的輸出。兩份合計 0.8036 美元；快取 token 都是 0，不必依快取單價重算。成本是 token 數乘上表的單價，沒有和 Console 的帳單核對。
- 本機 v0（qwen3:8b）用的是同一版評測集，回答檔是既有的 `data/answers/v0-closed-book_w40k-0.2.0_dev_6f4abfe28362.json`。
- 延遲是雲端 API 的牆鐘時間（含 SDK 的重試），和本機 GPU 的延遲不是同一種條件，比較時要寫明。
- 這份紀錄只產生回答，不評分；評分在 T43 用 T20 的標準做。

## 4. 已知限制

- 雲端模型不能固定取樣，重跑的回答不會逐字相同；這份結果只對應第 3 節的那兩個回答檔。
- 拒答算在回答裡（不算失敗），評分時另外看。
