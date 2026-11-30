# [建議] 修改 retrieval sanity 的定義，讓它在 chunk 遠大於段落的切法上也能分辨檢索器有沒有壞（來自 s1 sanity 原因分析）

- 任務：https://app.asana.com/0/0/1220864319066685
- GID：1220864319066685
- 專案：rules-lawyer

這份 log 由 asana-tools 的任務管線自動寫入，每段是一輪處理或驗證，只往後加、不改舊段落。

## 1. 🤖 Handler（首次處理） — 2026-11-30 20:13

- branch：feat/1220864319066685-sanity-self-retrieval
- PR：https://github.com/Taylor34/rules-lawyer/pull/96
- 結果：送驗證

### 摘要

sanity 的合格判定改成 chunk 自我檢索（B 方案），段落級 recall@1 只當描述；新增必填的 `--chunks`（與 `--chunks-params`）與真實語料的 chunk provider，輸出格式升到 `rules-lawyer/retrieval-sanity@2`。s1 的 BM25、dense、sparse 在 dev（評測集 0.3.0，52 段）各跑一次：自我檢索 51／52／51 命中，三個都合格（結束碼 0）。9 條 AC 都自己確認過。

### 決策紀錄

- 近乎逐字重複的 chunk 不另外容許，沒命中照算；輸出在 misses 列出第 1 名位置、目標 chunk 名次與字詞差異 `rank1_word_diff` — 定義最簡單、不看結果調門檻；s1 上只影響 1 段、仍合格 — 替代：字詞差異門檻、同分算命中、分母排除重複段落（PR 說明有優缺） — 要換改 `eval/harness/evaluate.py` 的 `_self_retrieval` 與測試、README，格式再升版、重跑 sanity。IceBox：https://app.asana.com/0/0/1221008742776427 
- 字詞差異一開始寫成「字詞完全相同」布林值，實跑發現 w40k-022#3 的兩塊只差 2 個單字元詞（bm25s 斷詞不收單字元，所以 BM25 同分）卻判成 False，改成輸出三個數字（目標總詞數／只在目標／只在第 1 名），讓人判斷 — 替代：用 bm25s 的 `\w\w+` 斷詞比相等（會綁在 BM25 的斷詞上） — 改 `_self_retrieval` 即可，不必重跑檢索器以外的東西。
- 沒有給 `--chunks` 時：必填（argparse 結束碼 2）— 「合格」只有一種意思 — 替代：退回舊定義判定；只報段落級、passed 為 null 並另訂結束碼（PR 說明有優缺）— 要換改 `cli.py` 的 `--chunks` 與 README。
- chunk provider 的參數另用 `--chunks-params`，不沿用 `--retriever-params` — 檢索器的參數（`version_filter`、`lexical`、`rrf_k` 等）provider 不收，硬傳會出錯 — 替代：provider 接收並忽略多餘參數、或自動從 retriever-params 取 `chunker`／`limit` — 改 `cli.py` 與 `experiment_retrievers.chunks`。
- chunk provider 的介面：輸入文件 ID、回傳該文件的 chunk（mapping 或物件，有 `start`、`end`、`text`），沒有時回傳 None — 和 `TextLayerProvider` 同樣的形狀，只要用到的文件才取 — 替代：一次回傳全部 chunk 的無參數函式 — 改 `evaluate.py` 的 `_doc_chunks` 與 README。
- 命中判定「第 1 名是它」實作成「第 1 名的範圍完整覆蓋目標 chunk 的範圍」（不是 spans 完全相等） — 檢索器回傳較大的父 chunk 也算找回 — 替代：spans 完全相等（較嚴） — 改 `_self_retrieval`。
- 替代位置的命中用同一個 `--threshold`（預設 1.0）判定覆蓋率 — 和段落級的定義一致 — 替代：固定 1.0 — 改 `_self_retrieval`。
- 和段落重疊的 chunk 一塊都沒有時算沒命中（`target: null`），不當成無法檢查（結束碼 2） — 切塊漏文字代表索引有問題，正是 sanity 要抓的 — 替代：丟 SanityError — 改 `sanity_check`。
- 有多塊 chunk 完整覆蓋主要位置時取 provider 順序的第一塊 — 同原因分析的 diagnose.py — 改 `target_chunk`。
- `docs/glossary.md` 的「健全性檢查」在本專案一句改成新定義（卡上沒要求，但舊句子描述的行為已經不成立）；`docs/plan.md` T15 說明（「用答案原文當查詢，recall@1 至少 0.95」）是原始計畫，不改 — 替代：一起改 plan.md — 要改的話只動文件。
- 實驗紀錄放 `experiments/2026-11-30-sanity-self-retrieval/`，另附 `run.sh`；輸出放 `data/runs/sanity-self-retrieval/` — 比照既有實驗目錄。
- ruff format 只套在這次改的 Python 檔；它也改了 `eval/harness/README.md` 其他段落的程式碼區塊，已還原，只留 sanity 一節的改動。

### IceBox 建議

- [建議] sanity 的自我檢索是否容許近乎逐字重複的 chunk：用多種切法的 misses 決定（來自 sanity 自我檢索） — 推薦：先維持不容許，等 f2、f2a、s1 消融切法的 misses 數據再決定 — https://app.asana.com/0/0/1221008742776427 

### 交付內容

- commit `0280828` feat: sanity 的合格判定改成 chunk 自我檢索
  - `eval/harness/evaluate.py`：`sanity_check` 改寫、`target_chunk`、`SanityChunk`、`ChunkProvider`，`SANITY_FORMAT` = `rules-lawyer/retrieval-sanity@2`
  - `eval/harness/cli.py`：`--chunks`（必填）、`--chunks-params`、stderr 摘要
  - `eval/harness/__init__.py`：匯出 `ChunkProvider`
  - `scripts/experiment_retrievers.py`：`chunks(doc_id, *, chunker, limit)`、`chunks_by_doc`（快取，`reset()` 會清）
  - 測試：`tests/eval_harness/test_evaluate.py`、`tests/eval_harness/retrievers.py`、`tests/test_experiment_retrievers.py`
  - 文件：`eval/harness/README.md`、`scripts/README.md`、`docs/glossary.md`、`docs/index.html`
- commit `b77dec3` docs: 實驗紀錄 `experiments/2026-11-30-sanity-self-retrieval/README.md` 與 `run.sh`
- commit `45c7ec7` 合併 `origin/develop`（含 T40 #95、CI pgvector #94），沒有衝突
- PR：https://github.com/Taylor34/rules-lawyer/pull/96 

### 驗證方式

前提：在 repo 根目錄、branch `feat/1220864319066685-sanity-self-retrieval`（HEAD `45c7ec7` 之後只多了這份 log 的 commit）。AC1、AC2、AC9 不需要 GPU；AC7 的數字要重跑才需要 GPU 與 pgvector（`rules_lawyer.chunks_s1_256`），不重跑時看 README 即可。

- AC1：`--help` 的 usage 行有 `--chunks 模組:函式 [--chunks-params JSON]`，選項說明有 `--chunks 模組:函式` 與 `--chunks-params JSON`。
- AC2：`14 passed, 25 deselected`，結束碼 0。
- AC3：`tests/eval_harness/test_evaluate.py` 五個情境各對應：
  - 目標 chunk 都排第 1 時合格 → `test_sanity_passes_when_every_target_chunk_ranks_first`（第 292 行附近）
  - 第 1 名不是目標 chunk 時不合格 → `test_sanity_fails_when_rank1_is_not_the_target_chunk`；指令列結束碼 1 → `test_cli_sanity_exit_codes`（`REVERSED` 那一段 `== 1`）
  - 段落級 recall@1 低於 0.95 但自我檢索合格時整體合格 → `test_sanity_passes_on_self_retrieval_even_if_paragraph_recall_is_low`
  - 沒有單一 chunk 完整覆蓋段落時取覆蓋最多的那一塊 → `test_sanity_target_is_the_chunk_covering_most_when_passage_is_cut`（切點 280，取後一塊，覆蓋 35/42）
  - 第 1 名是評測集的替代位置時算命中 → `test_sanity_counts_alt_location_at_rank1_as_hit`（`via == "alt"`）
- AC4：`test_sanity_output_has_both_numbers_new_format_and_no_query_text`：`self_retrieval.hits` 與 `paragraph.recall_at_1` 都在；`format != "rules-lawyer/retrieval-sanity@1"`；段落原文片段與每塊 chunk 文字都不在 JSON 裡。passed 只看自我檢索：同一個測試檔另有 `test_sanity_passed_ignores_paragraph_recall`（段落級 1.0、自我檢索 0 → 不合格）與上面「段落級低但合格」那一條。
- AC5：`eval/harness/README.md` 的「健全性檢查：`sanity`」一節：新判定（第 2 點）、`--chunks` 與 `--chunks-params`（參數表與「沒有給 `--chunks`」一項）、段落級只當描述（第 3 點與「不影響結束碼」）、結束碼 0／1／2 的意思。
- AC6：`scripts/README.md` 的「experiment_retrievers.py」一節「用途」最後一項：`scripts.experiment_retrievers:chunks` 的簽名、回傳、參數要和 retriever 相同、範例指令；「輸出說明」也補了一句。
- AC7：`experiments/2026-11-30-sanity-self-retrieval/README.md`：第 1 節完整指令（與 `run.sh`）、第 2 節評測集 0.3.0 與 sha256、三個設定雜湊與輸出檔路徑、第 3 節自我檢索命中數與段落級 recall@1、3.1 沒命中的段落位置與第 1 名的位置；全文沒有結論段。
- AC8：PR #96 說明的「備註：近乎逐字重複的 chunk 怎麼處理」（採用 D，替代 A–C）與「備註：沒有給 `--chunks` 時的行為」（採用 C，替代 A、B）。
- AC9：`1250 passed, 17 deselected`，結束碼 0（本機 pgvector 在跑，所以沒有 skipped）。

### 過程與證據

開工前：

- AC1：base（`origin/develop` `3c72f7d`）的 `eval/harness/cli.py` 裡 `--chunks` 出現 0 次（`git show 3c72f7d:eval/harness/cli.py | grep -c -- --chunks` → 0），所以開工前不成立。開工前沒有另外執行 `--help`。
- AC2：開工前沒有執行。base 上 `-k sanity` 會選到舊的 5 個 sanity 測試（T15 的），照理會通過，也就是「開工前已通過」，這條分不出做了與沒做；AC3、AC4 的 inspect 才是實質檢查，所以沒有另開 IceBox 建議改寫。

送驗前：

```
$ uv run python -m eval.harness sanity --help | grep -- --chunks
                                     --chunks 模組:函式 [--chunks-params JSON]
  --chunks 模組:函式        chunk provider：輸入文件 ID，回傳這份文件的
  --chunks-params JSON  傳給 chunk provider 的關鍵字參數（JSON 物件），會列入設定雜湊；例如
$ uv run pytest tests/eval_harness/test_evaluate.py -q -k sanity   → 14 passed, 25 deselected；exit=0
$ uv run pytest tests -q                                          → 1250 passed, 17 deselected；exit=0
$ uv run ruff check .                                             → 通過
$ python3 docs/index.py --check                                   → docs/index.html 為最新
```

實驗（`bash experiments/2026-11-30-sanity-self-retrieval/run.sh`，約 1 分 47 秒）：

```
== s1-bm25 結束碼 0
健全性檢查：自我檢索命中 51/52 = 0.9808（其中替代位置 1，合格線 0.95）→ 合格
段落級 recall@1（只當描述，不判合格）：37/52 = 0.7115（門檻 1.0）
  沒命中 w40k-022#3 wahapedia:11th:000003716@20261030T221916 195–294：第 1 名 wahapedia:10th:000003716@20260613T120241 187–518，目標 chunk 名次 2，字詞差異：目標 79 詞，只在目標 0、只在第 1 名 2
== s1-dense 結束碼 0
健全性檢查：自我檢索命中 52/52 = 1.0000（其中替代位置 0，合格線 0.95）→ 合格
段落級 recall@1（只當描述，不判合格）：29/52 = 0.5577（門檻 1.0）
== s1-sparse 結束碼 0
健全性檢查：自我檢索命中 51/52 = 0.9808（其中替代位置 1，合格線 0.95）→ 合格
段落級 recall@1（只當描述，不判合格）：41/52 = 0.7885（門檻 1.0）
  沒命中 w40k-022#3 …（同 BM25）
```

- 評測集 0.3.0 sha256 `8401f42f…`；文字層總雜湊 `450eab0d…`；s1 chunk 集合 30,631 塊、雜湊 `fca36a13…`（和 T30a、原因分析相同）。
- 沒有單一 chunk 完整覆蓋的段落 5 段（w40k-001#1、w40k-008#1、w40k-027#2–#4），三個檢索器的自我檢索都命中。
- 實驗是在 commit 前用工作目錄的程式跑的；之後的 commit 只有 README／docs 與實驗紀錄，加上合併 develop（沒動 sanity 相關檔案；合併後 `grep sanity_check` 只有 cli 與 `__init__` 用到）。
- `rank1_word_diff` 的修改是在第一次實跑之後；改完後整組重跑一次，上面的數字是第二次的。

### 未完成與假設

- 無未完成。
- 假設：任務卡說「dense 與 sparse 的重跑要 GPU 與 pgvector」，本機兩者都在，三個都跑了。
- 評測集是 0.3.0（52 段），和原因分析的 0.2.0（42 段）不同，實驗 README 已註明不能直接對照。
- 舊版輸出（`retrieval-sanity@1`）的讀取端 `experiments/2026-11-24-v1-v2/report.py` 讀的是已存的舊檔，沒有改。

## 2. 🔍 Verifier — 2026-11-30 20:58

- branch：feat/1220864319066685-sanity-self-retrieval
- 驗證的 commit：044975c0787b6f4337586a00577b62c86994404d（程式的 HEAD 是 45c7ec7，之後只多了 log 的 commit）
- RESULT：PASS

### 摘要

通過 10/10 項，⚠️ 0 項，❌ 0 項。9 條 AC 與任務 log 連結都成立；PR #96 在驗證前已合併進 develop（2026-11-30 12:40Z，merge commit cb9a4ca）。

### 情境判定

Context B：首次提交 — 評論只有 Taylor 的「同意B方案」（方案決定，已寫進描述的【決定】）與一則 🤖 Handling Agent 的交付說明，沒有先前的 🔍 驗證報告。

### 驗證報告

LOG ✅ 任務 log 連結
   - 驗證方式：process — 讀 🤖 評論的【詳細紀錄】，檢查連結指的 commit 與段落
   - 證據：連結是 blob/044975c…/asana-workflow-pipeline-log/1220864319066685-….md 第 1 段；`git cat-file -e 044975c:<log 檔>` 成功；`grep -n '^## '` → `9:## 1. 🤖 Handler（首次處理） — 2026-11-30 20:13`

AC1 ✅ `uv run python -m eval.harness sanity --help` 輸出有 --chunks
   - 證據：結束碼 0；usage 行 `--chunks 模組:函式 [--chunks-params JSON]`，options 有 `--chunks 模組:函式        chunk provider：輸入文件 ID，回傳這份文件的 chunk（start、end、text）…`

AC2 ✅ `uv run pytest tests/eval_harness/test_evaluate.py -q -k sanity` 結束碼 0
   - 證據：`14 passed, 25 deselected in 1.05s`，exit=0

AC3 ✅ tests/eval_harness/test_evaluate.py 涵蓋五個情境
   - 驗證方式：code — 讀測試第 252–610 行，逐一對卡上的情境
   - 證據：
     - 目標 chunk 都排第 1 時合格：`test_sanity_passes_when_every_target_chunk_ranks_first`（292 行；hits == 5、passed is True、每段 via == "target"、target_rank == 1）
     - 第 1 名不是目標 chunk 時不合格：`test_sanity_fails_when_rank1_is_not_the_target_chunk`（308 行；hits == 0、passed is False）；指令列結束碼 1：`test_cli_sanity_exit_codes`（562 行 `main([*args, REVERSED]) == 1`）
     - 段落級 recall@1 低於 0.95 但自我檢索合格時整體合格：`test_sanity_passes_on_self_retrieval_even_if_paragraph_recall_is_low`（323 行；recall_at_1 < 0.95、found == 0、hits == 5、passed is True）
     - 沒有單一 chunk 完整覆蓋時取覆蓋最多的那一塊：`test_sanity_target_is_the_chunk_covering_most_when_passage_is_cut`（341 行；切點 280，target start == 280、full False、passage_coverage ≈ 35/42）
     - 第 1 名是替代位置時算命中：`test_sanity_counts_alt_location_at_rank1_as_hit`（374 行；hit True、via == "alt"、via_alt == 1）
   - 這些測試都在 AC2 的 14 passed 裡

AC4 ✅ 有測試檢查輸出
   - 驗證方式：code — 讀測試
   - 證據：`test_sanity_output_has_both_numbers_new_format_and_no_query_text`（394 行）：`self_retrieval.hits == 5` 與 `paragraph.recall_at_1 == 0.0` 同時檢查；`format != OLD_SANITY_FORMAT`（255 行定義為 rules-lawyer/retrieval-sanity@1）；JSON 字串不含 FAKE_TEXT_SNIPPETS 與每塊 chunk 的文字。passed 只看自我檢索：`test_sanity_passed_ignores_paragraph_recall`（333 行；段落級 1.0、自我檢索 0 → passed False）加上 AC3 第三條（段落級 0、自我檢索 5 → passed True）。程式端 evaluate.py 465 行 `"passed": rate is not None and rate >= minimum`，rate 是自我檢索命中率

AC5 ✅ eval/harness/README.md「健全性檢查：sanity」一節（97–144 行）
   - 驗證方式：doc — 表面＋邏輯驗證（對 evaluate.py 260–535 行、cli.py 139–180、502–575 行）
   - 證據（卡上四項）：新的合格判定（99、110–111 行）；--chunks（120 行、126 行）；段落級只當描述（99、112、128 行）；結束碼的意思（127 行）
   - 邏輯比對：
     - 目標 chunk 取完整覆蓋的第一塊、否則重疊最多的一塊（110 行）↔ `target_chunk` 332–341 行 ✅
     - 第 1 名完整覆蓋目標 chunk，或替代位置覆蓋率 >= threshold 算命中（111 行）↔ `_self_retrieval` 502–508 行 ✅
     - 命中率 >= minimum（預設 0.95）合格（111、143 行）↔ 49 行 SANITY_MINIMUM = 0.95、465 行 ✅
     - 結束碼 0／1／2（126–127 行）↔ cli.py 521–533 行；假資料實跑：lexical → exit=0「合格」、reversed_lexical → exit=1「不合格」並列出「沒命中 example-001#1 …」、不給 --chunks → exit=2「the following arguments are required: --chunks」 ✅
     - 沒有可檢查的段落算不合格（127 行）↔ rate 為 None 時 passed False（438、465 行）✅
     - target 為 null 算沒命中（130 行）↔ 480–488 行 ✅
     - rank1_word_diff：\w+、小寫、多重集合；第 1 名不在 provider 裡是 null（129 行）↔ 348–352、511–527 行 ✅
     - threshold、minimum、chunks、chunks_params 列入設定雜湊（132 行）↔ config_json 439–448 行、453 行 ✅
     - format 是 retrieval-sanity@2（138 行）↔ 36 行 ✅；輸出欄位表（139–144 行）↔ 449–467、528–535 行 ✅

AC6 ✅ scripts/README.md 有真實語料用的 chunk provider 說明
   - 驗證方式：doc — `git diff 3c72f7d..0280828 -- scripts/README.md scripts/experiment_retrievers.py`
   - 證據：experiment_retrievers.py 一節「用途」最後一項（約 670–683 行）寫 `scripts.experiment_retrievers:chunks`、簽名、回傳、--chunks-params 要和 --retriever-params 的 chunker／limit 相同、範例指令
   - 邏輯比對：簽名 `chunks(doc_id, *, chunker="s1", limit=256)` ↔ 程式 300–310 行與 DEFAULT_CHUNKER = "s1"、DEFAULT_LIMIT = 256 ✅；沒有文件時回傳 None ↔ `.get(doc_id)` ✅；和 bm25 共用 chunk_set 快取 ↔ `chunks_by_doc` 295 行與 `bm25_retriever` 402 行都呼叫 `chunk_set(chunker, limit)` ✅；text 是寫進 pgvector 的文字 ↔ build_vector_index.py 108 行 `[c.text for c in chunks.chunks]` ✅

AC7 ✅ experiments/2026-11-30-sanity-self-retrieval/README.md
   - 驗證方式：doc — 讀 README 與 run.sh，數字對本機已存的輸出檔 data/runs/sanity-self-retrieval/s1-{bm25,dense,sparse}.json（11-30 20:09–20:10 產生）；沒有重跑 dense、sparse
   - 證據（卡上各項）：完整指令（第 1 節，與 run.sh 12–17 行相同）；評測集版本 0.3.0 與 sha256（第 2 節；`sha256sum eval/dataset/w40k.toml` → 8401f42f…d855d7，相同）；設定雜湊與輸出檔路徑（第 2 節）；自我檢索命中數、段落級 recall@1（第 3 節）；沒命中的段落位置與第 1 名的位置（3.1）；全文沒有結論段，第 6 行寫明不下結論
   - 數字比對（README ↔ 輸出檔）：
     - BM25：config_hash b843bf44…、hits 51/52、via_alt 1、段落級 37/52、passed true、.exit 0 ✅
     - dense：f6a9238a…、52/52、0、29/52、true、0 ✅
     - sparse：05558071…、51/52、1、41/52、true、0 ✅
     - 3.1：BM25 與 sparse 的 miss 都是 w40k-022#3（195–294），目標 187–516，第 1 名 wahapedia:10th:000003716@… 187–518，名次 2，字詞差異 79／0／2 ✅
     - 3.2：w40k-011#4 靠替代位置，第 1 名 80156–81053，名次 2 ✅
     - 3.3：5 段被切斷，覆蓋比例 0.9438、0.8082、0.7800、0.6091、0.9364，都命中 ✅
   - 三個輸出的 dataset 都是 w40k 0.3.0、split dev、format retrieval-sanity@2
   - 語料原文：README 只有 ID、位置與數字

AC8 ✅ PR 說明
   - 驗證方式：process — `gh pr view 96 --json body`
   - 證據：「備註：近乎逐字重複的 chunk 怎麼處理」（採用 D 不另外容許、列出差異；替代 A 字詞差異門檻、B 同分算命中、C 分母排除）；「備註：沒有給 --chunks 時的行為」（採用 C 必填；替代 A 退回舊定義、B passed 為 null 另訂結束碼）

AC9 ✅ `uv run pytest tests -q` 結束碼 0
   - 證據：`1250 passed, 17 deselected in 15.82s`，exit=0

其他確認（不列項目）：
- `git diff --stat 3c72f7d..HEAD -- eval/dataset` 沒有輸出，評測集沒有動。
- `gh pr view 96`：state MERGED，mergedAt 2026-11-30T12:40:08Z，base develop，headRefOid 044975c。PR 已經由人合併，所以這一段 log 的 commit 只在 feat 分支上，不在 develop。
- 驗證開始時工作目錄停在另一張任務的分支（fix/1220413643008725-readme-failure-behavior，工作樹乾淨），驗證時切到本任務的分支，結束後切回。

### 結論

9 條 AC 與任務 log 連結都成立，沒有要修正的項目。卡上交給 handler 決定的兩項（近乎逐字重複不另外容許、--chunks 必填）都有替代方案寫在 PR 說明。

### IceBox 建議

無（handler 已開的「sanity 的自我檢索是否容許近乎逐字重複的 chunk」https://app.asana.com/0/0/1221008742776427 沿用，沒有新的發現）
