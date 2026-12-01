# 2026-12-01 T43 的事前定案：test 的唯一一次執行與評分

- Asana 任務：T43 test set 盲測評分、2×2 表與失敗分類（GID 1220413676455630）
- 狀態：**事前定案，test 還沒有執行。** 這份文件在執行 test 之前 commit；執行之後不再修改，只在結果的紀錄裡寫明有沒有偏離。
- 用途：把組別、指令、評分規則與要報的數字先寫死。test 只能跑一次，看過結果才決定怎麼算，結論就不可信。
- 來源：2026-11-30 的草稿（`temp/t43/草稿.md`），加上 2026-12-01 的決定（[ADR-0004](../../docs/adr/0004-v3-retrieval-pipeline.md)、[評分者校準](../2026-12-01-judge-calibration/README.md)第 11 節）。
- 第 9 節原本列為「待確認」的 7 項，Taylor 於 2026-12-01 全部照提議定案。
- 本檔不含題目、回答與語料原文。

## 1. 現況

| 項目 | 狀態 |
|---|---|
| 評測集 | 1.0.0，sha256 `3996f4d37eaf…`；test 16 題，自 1.0.0 起凍結 |
| test 的題型 | version 3、table 3、interaction 3、multi_span 3、terminology 2、unanswerable 2；有舊版答案的 7 題；需要 3 個以上必要段落的 3 題 |
| test 是否跑過 | 沒有。寫這份文件時只讀了 test 題的類型與數量，沒有讀題目內容以外的執行結果，也沒有對 test 執行任何檢索或作答 |
| v3 的設定 | C8（ADR-0004，2026-12-01 定案） |
| 評分者校準（任務卡 AC1） | 完成，2026-12-01 |
| 製表流程的 dev 預演 | 見 [預演紀錄](../2026-12-01-test-eval-rehearsal/README.md) |

## 2. 組別

評回答的 6 組（任務卡 AC3）：

| 代號 | 組別 | 檢索 | 會不會花錢 |
|---|---|---|---|
| G1 | Opus 5.5 閉卷（對照基準），effort high | 無 | 會 |
| G2 | Sonnet 5.5 閉卷，effort high | 無 | 會 |
| G3 | 本機 v0：qwen3:8b 閉卷 | 無 | 不會 |
| G4 | 本機 v3：qwen3:8b 加 C8，前 5 筆 | 固定一次 | 不會 |
| G5 | Sonnet 5.5 加 C8，前 5 筆，effort high | 固定一次 | 會 |
| G6 | Sonnet 5.5 agent 自行檢索：C8，每次前 5 筆，每題最多 5 次 | agent 決定 | 會 |

只報檢索指標、不評回答的 4 組：

| 代號 | 組別 | 用途 |
|---|---|---|
| R1 | v1：BM25 | 產品演進的對照 |
| R2 | v2：dense | 產品演進的對照 |
| R3 | v3：C8 | 現行設定；2×2 表的「檢索命中」另用放進 prompt 的前 5 筆計算（第 5 節） |
| R4 | C7（C8 拿掉 hybrid） | ADR-0004 的待辦：看「C7 多 1 題」在沒看過的題目上是否重現。只算檢索，不跑生成 |

決策 #10 的三項比較（任務卡 AC4）對應的配對：

| 比較 | A | B | 回答什麼 | 是不是主要比較 |
|---|---|---|---|---|
| 主要 1 | G4 本機 v3 | G1 Opus 閉卷 | 小模型加檢索對上大模型直接答 | 是 |
| 主要 2 | G5 Sonnet 加檢索 | G1 Opus 閉卷 | 同一家單價下的比較 | 是 |
| 拆解 | G5 Sonnet 加檢索 | G2 Sonnet 閉卷 | 分開「模型本身」與「檢索」的效果 | 否 |
| 描述 | G6 agent | G5 固定一次檢索 | agent 自行檢索有沒有多答對、多花多少 | 否 |
| 描述 | G4 本機 v3 | G3 本機 v0 | 本機模型加檢索的效果 | 否 |

## 3. 順序

1. 這份文件與預演紀錄合併進 develop（日期早於 test 的執行）。
2. 第 9 節的事項由 Taylor 定案（2026-12-01 完成）。
3. 執行前檢查（第 4 節）。
4. test 執行：由 Taylor 啟動 `run_test.sh`（第 4 節）。它先做執行前檢查與雲端閉卷指令的確認，再把第 4 節的指令各跑一次，指令、時間與輸出檔記在 `data/runs/test/run.log`。
5. 產生盲測材料 → agent 評分 → 製表 → 人抽查與裁決（第 5、6 節）。
6. 寫 `experiments/<執行日期>-test-eval/README.md`（任務卡 AC2 到 AC6）。

## 4. 執行

執行前檢查：

- `git status` 乾淨，在 develop 的最新 commit；評測集的 sha256 和第 1 節相同。
- `data/runs/test/` 不存在；`data/answers/` 裡沒有檔名含 `_test_` 的檔案。
- pgvector 在執行、四張索引表在；GPU 可用（bge-m3 與 reranker 各約 1.1GB，qwen3:8b 約 5GB）；Ollama 的 `qwen3:8b` 可用。
- 會花錢的指令由 Taylor 明確要求才執行；key 只放在那一個指令前面（repo 根目錄 `CLAUDE.md`「雲端 API」）。Console 的支出上限已設定。
- 模型的單價已於 2026-12-01 重新查證（官方定價頁 `https://platform.claude.com/docs/en/about-claude/pricing`）：Opus 5.5 是 4／20、Sonnet 5.5 是 2／10 美元／百萬 token，和 2026-11-24 查證的相同。

共用：`C8='{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}'`，`C7='{"chunker": "s1", "upstream": "dense", "candidates": 100, "version_filter": true}'`。

```sh
# G1 Opus 5.5 閉卷（花錢）
uv run python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter anthropic --model claude-opus-5-5 --input-price 4 --output-price 20

# G2 Sonnet 5.5 閉卷（花錢）
uv run python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter anthropic --model claude-sonnet-5-5 --input-price 2 --output-price 10

# G3 本機 v0
uv run python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter ollama --input-price 0 --output-price 0

# G4 本機 v3
uv run --group model python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter ollama --retriever scripts.experiment_retrievers:rerank --retriever-params "$C8" --top-k 5 --text-layers scripts.text_layers:provider --input-price 0 --output-price 0

# G5 Sonnet 5.5 加檢索（花錢）
uv run --group model python -m eval.harness e2e eval/dataset/w40k.toml --split test --adapter anthropic --model claude-sonnet-5-5 --retriever scripts.experiment_retrievers:rerank --retriever-params "$C8" --top-k 5 --text-layers scripts.text_layers:provider --input-price 2 --output-price 10

# G6 Sonnet 5.5 agent（花錢）
uv run --group model python -m eval.harness agent eval/dataset/w40k.toml --split test --adapter anthropic --model claude-sonnet-5-5 --max-tool-calls 5 --retriever scripts.experiment_retrievers:rerank --retriever-params "$C8" --top-k 5 --text-layers scripts.text_layers:provider

# R1 到 R4 檢索指標（不花錢）
uv run python -m eval.harness score eval/dataset/w40k.toml --split test --retriever scripts.experiment_retrievers:bm25 --retriever-params '{"chunker": "s1"}' --out data/runs/test/s1-bm25.json
uv run --group model python -m eval.harness score eval/dataset/w40k.toml --split test --retriever scripts.experiment_retrievers:dense --retriever-params '{"chunker": "s1"}' --out data/runs/test/c1-dense.json
uv run --group model python -m eval.harness score eval/dataset/w40k.toml --split test --retriever scripts.experiment_retrievers:rerank --retriever-params "$C8" --out data/runs/test/c8-hybrid-rr-vf.json
uv run --group model python -m eval.harness score eval/dataset/w40k.toml --split test --retriever scripts.experiment_retrievers:rerank --retriever-params "$C7" --out data/runs/test/c7-dense-rr-vf.json
uv run python -m eval.harness compare data/runs/test/c7-dense-rr-vf.json data/runs/test/c8-hybrid-rr-vf.json --token-budget 1024
```

- 實際執行用同目錄的 `run_test.sh`：指令和上面相同，另外用 `--out`、`--report` 把輸出固定寫到 `data/runs/test/`，並在每一組跑完後檢查題數與失敗的題目。`bash experiments/2026-12-01-test-eval-prereg/run_test.sh --dry-run` 只列出會做的事，不執行、不花錢。
- G3 到 G6 的指令和 dev 上跑過的相同，只多了 `--split test`。
- **G1、G2 的閉卷 `e2e` 配雲端 adapter 沒有實跑過**：閉卷的 `e2e` 在 dev 上只用本機模型跑過（T41），雲端模型的閉卷是用 `answer` 跑的（T37、T40）。依第 9 節第 4 項，`run_test.sh` 在碰 test 之前先用 Sonnet 5.5 跑一次示範評測集（`tests/eval_harness/fixtures/example.toml`，假資料，dev 4 題，約 0.04 美元），失敗就停、不執行 test。只確認 Sonnet：Opus 走的是同一段程式，只差模型名稱，而那個名稱在 T37 用過；兩個都跑會超過原本說的 0.1 美元。同樣形狀的指令已經用不花錢的假生成器跑過一次。
- 這些指令裡的選項名稱已用各子指令的 `--help` 核對過（2026-12-01），都存在；指令本身沒有對 test 執行過。

預估花費（依 dev 實測的每題成本乘 16 題；單價是 2026-11-24 查證的 Opus 4／20、Sonnet 2／10 美元／百萬 token）：

| 組別 | 每題（美元） | 16 題約（美元） |
|---|---|---|
| G1 Opus 閉卷 | 0.0313 | 0.50 |
| G2 Sonnet 閉卷 | 0.0095 | 0.15 |
| G5 Sonnet 加檢索 | 0.0118 | 0.19 |
| G6 Sonnet agent | 0.0233 | 0.37 |
| 合計 | | 約 1.2 |

評分用 Claude Code 的 subagent，走訂閱，不另外花 API 費用。

## 5. 評分與計算的規則

| 項目 | 規則 | 依據 |
|---|---|---|
| 答對的定義 | 每個判定要點都成立，而且沒有出現不能出現的說法；從嚴 | ADR-0001 第 8 節 |
| 評分者 | Claude Code 的 subagent，每一份材料另外啟動一個，沒有先前的對話內容，只准讀評分指示與那一份材料 | 校準紀錄 |
| 評分指示 | `experiments/2026-12-01-judge-calibration/judge-instructions.md` v2，不再修改 | 校準紀錄第 11 節 |
| 盲測 | 材料不寫組別、模型與題號；分成 3 份，**同一題的所有回答分在同一份、由同一個評分者評**，份內的順序用固定的亂數種子打亂；代號對回組別的對照表另存，評分完才使用 | plan.md 3.3；dev 預演發現不同的評分者對同一個判定要點判得不一樣（預演紀錄第 4 節） |
| 無答案題 | 表明查不到算答對；w40k-036 型的題目依該題的判定要點 | ADR-0001、各題的判定要點 |
| 引用標記 | 評答對時不看引用標記對不對；引用正確率另由 `cite` 自動計分 | T41 |
| 答對率的分母 | 全部 16 題；另外分開列有答案的 14 題與無答案的 2 題 | — |
| 配對比較 | 第 2 節的五組；勝、負、平的題號加 exact McNemar；p 值只當參考，結論以逐題的勝負與個案為主 | plan.md 3.3 |
| 延遲 | 端到端延遲（模型加檢索）的平均與中位數；本機與雲端分開寫明條件，不直接比 | plan.md 3.4 |
| 成本 | token 數乘單價；本機記 0，並註明不含電費與硬體 | plan.md 3.4 |
| 2×2 表 | 只做有固定檢索的 G4、G5；只算有答案的題目；「檢索命中」是放進 prompt 的前 5 筆完整蓋住全部必要段落（門檻 1.0） | 和模型實際看到的段落一致 |
| 失敗分類 | 依「無答案題／檢索沒有湊齊／檢索湊齊但沒答對」分，再依標籤細分；「答錯」與「虛構規則」合併成一類 | 校準紀錄第 9、11 節 |
| C7 對 C8 | 主要指標（預算 1024、門檻 1.0、清楚版）的命中題數、找到的必要段落數與逐題配對。C8 比 C7 少命中 2 題以上時，依 ADR-0004 重新檢視 hybrid；不因為 test 的結果直接改 v3 的預設 | ADR-0004 |

16 題的配對比較檢定力很低：兩組要差到 5 題以上、而且沒有反方向的題目，exact McNemar 的雙尾 p 值才會低於 0.1（5 勝 0 負是 0.0625）。

## 6. 人抽查與裁決（任務卡 AC6）

Taylor 於 2026-12-01 決定的範圍：

1. agent 標「不確定」的回答，全部看。
2. 兩組主要比較裡勝負不同的題目，兩邊的回答全部看。
3. 每一組另外隨機抽 3 筆（固定亂數種子）。

做法：

- 製表腳本產生兩份檔案：抽查表（不寫組別，也不寫 agent 的判斷）與 agent 的判斷。Taylor 先填抽查表，再對照。
- Taylor 的判斷和 agent 不同時，以 Taylor 的為準，改判的題號與方向寫進結果的紀錄；統計用改判後的標籤，並另外列出改判前的數字。
- agent 標「不確定」的題目，代表評分指示在那裡還不夠清楚，記下來當作之後改進指示的依據；T43 進行中不改指示。

## 7. 工具

| 檔案 | 用途 |
|---|---|
| `experiments/2026-12-01-test-eval-rehearsal/make_packet.py` | 產生盲測材料與對照表 |
| `experiments/2026-12-01-test-eval-rehearsal/tabulate.py` | 答對題數、配對比較、延遲與成本、2×2 表、失敗分類、人抽查的清單 |
| `experiments/2026-12-01-test-eval-rehearsal/groups.dev.json` | dev 預演的組別設定 |
| `experiments/2026-12-01-test-eval-prereg/groups.test.json` | test 的組別設定，路徑是 `run_test.sh` 寫出的輸出檔 |
| `experiments/2026-12-01-test-eval-prereg/run_test.sh` | test 的執行：執行前檢查、雲端閉卷指令的確認、十組的指令、失敗時的處理 |

這三個檔案在 dev 預演時用過一次。預演之後改了一處：`make_packet.py` 的分份方式從「全部回答打亂後平均分」改成「同一題的回答分在同一份」；改完只確認過材料產生正確，沒有再請評分者重評一次。之後到 test 執行之前如果還有修改，要在結果的紀錄寫明改了什麼。

## 8. 產出

- `experiments/<執行日期>-test-eval/README.md`：test 只執行一次的聲明與指令、評測集版本與 sha256（AC2）；6 組的答對題數（AC3）；三項比較的數字（AC4）；2×2 表與失敗分類（AC5）；人抽查的題數、改判的題數與題號（AC6）；R1 到 R4 的檢索指標與 C7 對 C8。
- 回答檔、材料、評分與抽查表放 `data/` 或 `temp/t43/`，不進版控；實驗紀錄只寫位置、題號與數字。

## 9. 定案的事項（Taylor，2026-12-01，全部照 Claude Code 的提議）

| # | 事項 | 決定 |
|---|---|---|
| 1 | 每組隨機抽查幾筆 | 3 筆（6 組共 18 筆，加上不確定與勝負不同的） |
| 2 | 執行時有題目失敗（API 錯誤、逾時）怎麼辦 | 只重跑失敗的那一組一次，在紀錄寫明；回答內容不滿意不算失敗，不得重跑。重跑仍失敗的題目記成「作答失敗」，算沒答對 |
| 3 | agent 組（G6）要不要進 2×2 表 | 不進，只列答對題數、檢索次數與是否湊齊必要段落（沿用 T40a 的算法） |
| 4 | G1、G2 的閉卷 `e2e` 要不要先在 dev 上花錢確認一次 | 要，只跑一兩題確認指令能跑完並產生輸出檔，費用不到 0.1 美元。不確認的風險是 test 執行到一半出錯，那一組要用上「重跑一次」的額度 |
| 5 | 本機的兩組（G3、G4）與檢索的四組（R1 到 R4）不花錢，要不要和花錢的組別分開執行 | 同一天、同一個 commit 上依序執行，由 Taylor 啟動；不提前跑，避免先看到一部分 test 的結果 |
| 6 | 「拒答」「用錯版本」的筆數要不要只當參考 | 只當參考，在紀錄註明。dev 預演時三個評分者對這兩個標籤的用法不一致（預演紀錄 4.2），不影響答對與否 |
| 7 | 分份的方式改成「同一題同一個評分者」之後，要不要在 dev 上再預演一次 | 不必。改動只影響材料怎麼分份，已確認材料產生正確；再跑一次約用 31 萬 token 的訂閱額度 |

## 10. 限制

- 16 題，檢定力很低（第 5 節）。
- 評分以 agent 為主。校準時 agent 的二分判斷和人工一致 18／19，但人工判答對的只有 1 題，量不出 agent 把對的判成錯的比例；被校準的全是本機模型的短回答。
- 評分者和 G1、G2、G5、G6 是同一家的模型。
- test 題與判定要點由 LLM 協助起草、Taylor 逐題核對；w40k-042、046 沒有用官方來源核對（T38 的 PR 說明）。
- test 有 3 題都用到同一段條文（w40k-010、025、048），檢索漏掉那一段時會連錯 3 題。
- 雲端模型不能固定取樣，重跑的回答不會逐次相同；結果只對應那一次的輸出檔。
