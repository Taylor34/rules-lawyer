# eval/harness

評測框架。內容有評測集的格式定義、loader 與 validator（T12），範圍覆蓋的檢索評分（T15），以及作答 runner（T18 的 v0 不檢索直接作答；T29 的檢索前 k 名與正確段落對照組；T40 的 agent 自行檢索），以及引用計分與端到端 runner（T41）；格式與計分規則依 [ADR-0001](../../docs/adr/0001-eval-dataset-format.md)（schema 1）。

- 只用標準函式庫。作答 runner（`answer.py`、`agent_runs.py` 與 `cli.py` 的 `answer`、`agent`）另外依賴 `rules_lawyer.generation` 的生成器與 agent；其餘模組不依賴 `rules_lawyer`。
- 不在 `src/` 的套件內，import 路徑是 `eval.harness`，要從 repo 根目錄執行。
- 本目錄的程式只讀 `eval/dataset/`，不寫入。作答的輸出含模型的回答，寫到 `data/`（不進版控）。測試一律用 `tests/eval_harness/` 的假資料。

| 檔案 | 內容 |
|---|---|
| `schema.py` | 列舉值、配額、資料類別；把 TOML 內容轉成物件並做結構檢查 |
| `validator.py` | 規則檢查與位置檢查 |
| `loader.py` | `load_dataset()` |
| `textlayer.py` | 文字層的介面（由呼叫端傳入）、`check` 的算法 |
| `scoring.py` | 檢索結果的格式、截斷（前 k 名、固定 token 預算）、覆蓋率、找到、命中、版本干擾 |
| `stats.py` | 配對比較：勝／負／平與 exact McNemar |
| `evaluate.py` | 跑評測（逐題結果與彙總）、設定雜湊、健全性檢查 |
| `answer.py` | 作答 runner：逐題呼叫生成器（閉卷、檢索前 k 名、正確段落對照組），輸出回答、放進 prompt 的段落、model ID、參數、延遲與 token |
| `agent_runs.py` | agent 組的作答 runner（T40）：把檢索器與文字層包成 agent 的檢索工具，逐題輸出回答、檢索軌跡、各回合的 token、模型延遲與檢索耗時 |
| `summary.py` | 彙總 `answer` 與 `agent` 的輸出：token、延遲、檢索次數、成本，三組才能並排比較 |
| `citations.py` | 引用計分（T41）：回答引用的段落是否覆蓋必要段落，依原文位置計分 |
| `e2e.py` | 端到端的彙總（T41）：引用正確率、延遲（端到端與模型）、token 總數、每題成本 |
| `cli.py` | 指令列工具：`validate`、`score`、`sanity`、`compare`、`answer`、`agent`、`summarize`、`e2e`、`cite` |

## 讀取評測集

```python
from eval.harness import load_dataset

dataset = load_dataset("eval/dataset/w40k.toml")
dataset.meta.version        # 評測集版本號
dataset.file_sha256         # 檔案的 sha256，實驗輸出要連同版本號一起記錄
dataset.select()            # dev、ready 的題目
dataset.select(split="test")                       # test 必須明確指定
dataset.select(statuses=("draft", "ready"))        # 不需要位置的實驗可以含 draft
```

- `load_dataset()` 會先跑結構與規則檢查，有錯誤就丟出 `DatasetError`（`.report` 是完整結果）。它不檢查位置。
- `select()` 預設只回傳 dev、只回傳 `ready`，一次只能讀一個 split，參數只能用關鍵字。
- `dataset.all_questions` 含 test 與退役的題目，只給 validator 與標註工具用，實驗不要用它。

## 檢索評分

計分規則見 ADR-0001 第 11 節，名詞與例子見 [檢索評分文件](../../docs/eval-metrics.md)。`scoring.py` 的結果與 T14 的手算 golden（`tests/golden/span_coverage.json`）逐案相同，測試在 `tests/eval_harness/test_scoring.py`。

### 檢索器的介面

harness 不自己檢索，也不假設 chunk 怎麼切。呼叫端傳入一個函式：輸入查詢字串，回傳依排名排好的結果。

```python
def retrieve(query: str) -> list[dict]:
    return [
        # rank 從 1 起算、依序不跳號；spans 是 chunk 在文字層的一個或多個 [start, end)
        # tokens 是 chunk 實際放進 prompt 的 token 數（固定 token 預算截斷用）
        {"rank": 1, "doc": "gw:core-rules:11th@2026-06-01", "spans": [[1200, 1850]], "tokens": 160},
        ...
    ]
```

- 每筆也可以是 `eval.harness.Retrieved`。格式不對（缺欄位、rank 不連續、範圍不合法）時丟出 `ResultError`。
- 指令列用 `--retriever 模組:函式` 指定，`--retriever-params '{"top_k": 50}'` 會以關鍵字參數傳給它。
- 回傳的筆數由檢索器決定。固定 token 預算需要的筆數不固定，請回傳足夠多筆（至少能塞滿最大的預算）。

### 跑評測：`score`

```sh
uv run python -m eval.harness score eval/dataset/w40k.toml \
    --retriever 模組:函式 --out data/runs/<名稱>.json

# 用假資料試跑
uv run python -m eval.harness score tests/eval_harness/fixtures/example.toml \
    --retriever tests.eval_harness.retrievers:lexical
```

| 參數 | 說明 |
|---|---|
| `--retriever 模組:函式` | 檢索器（必填） |
| `--retriever-params JSON` | 傳給檢索器的關鍵字參數，列入設定雜湊 |
| `--split dev\|test` | 預設 `dev`；`test` 必須明確指定，並會提醒把這次執行記進實驗紀錄 |
| `--variant clear\|vague\|en` | 查詢版本，可重複；預設 `clear` 與 `vague`，分開計分、分開彙總 |
| `--k K …` | 前 k 名截斷；預設 `1 3 5 10` |
| `--token-budget TOKENS …` | 固定 token 預算截斷；預設 `512 1024 2048` |
| `--out 檔案` | 輸出 JSON；沒給就寫到 stdout。結果放 `data/`，不進版控 |

輸出的 JSON（彙總另外印到 stderr）：

| 欄位 | 內容 |
|---|---|
| `format` | `rules-lawyer/retrieval-eval@1` |
| `dataset` | 評測集的 `name`、`version`、`schema`、檔案 `sha256`、`split` |
| `config`、`config_hash` | 設定（檢索器、參數、split、查詢版本、截斷方式、門檻）與它的 sha256（鍵排序、不縮排的 JSON 以 UTF-8 編碼後的雜湊） |
| `summary` | 每個查詢版本、每種截斷方式、每個門檻（1.0、0.5）的 `hits`、`recall`、`mean_found_ratio`，以及版本干擾（`old`）；另列不計分的無答案題、沒有該版本查詢的題目、`text_gap` 的題目 |
| `questions` | 逐題結果：檢索結果（rank、doc、spans、tokens），以及每種截斷方式的 `included_ranks`、各段落的覆蓋率與找到、`hit`、`found_ratio`、`old`（有舊版段落時）。形式與 golden 的 `expected` 相同 |

- 只計 `ready` 的題目。無答案題不計分，列在 `summary.excluded_unanswerable`。
- 輸出只有 ID、偏移、token 數與分數，不含題目、答案或語料原文。
- 輸出不含時間戳記：同一份評測集、同一個設定、同一個檢索器，重跑的輸出逐字相同，可以直接 diff。

### 健全性檢查：`sanity`

檢查「索引與檢索器能不能找回自己放進去的東西」，用來分辨檢索器或索引有沒有壞。合格判定是 **chunk 自我檢索**；以答案原文為查詢的段落級 recall@1 照樣算出，但**只當描述性數字，不判合格**。

```sh
uv run --group model python -m eval.harness sanity eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:bm25 --retriever-params '{"chunker": "s1"}' \
    --text-layers scripts.text_layers:provider \
    --chunks scripts.experiment_retrievers:chunks --chunks-params '{"chunker": "s1"}'
```

計分單位是必要段落，不是題目：多段答案的題目每段各算一次。每個必要段落：

1. **目標 chunk**：chunk provider 給的、和主要位置同一份文件的 chunk 裡，完整覆蓋主要位置的那一塊（有好幾塊時取 provider 順序的第一塊）；沒有單一 chunk 完整覆蓋時（段落被切斷），取和主要位置重疊最多的那一塊（定義照 `experiments/2026-11-24-s1-sanity-diagnosis/README.md` 第 2 節）。
2. **自我檢索（判定合格）**：以目標 chunk 放進索引的文字（provider 給的 `text`）為查詢。第 1 名完整覆蓋目標 chunk 的範圍，或第 1 名讓評測集為這個段落列的某個替代位置覆蓋率 >= `--threshold`，就算命中。命中率 >= `--minimum`（預設 0.95）才合格。
3. **段落級 recall@1（只當描述）**：以主要位置的原文（`text[start:end]`）為查詢，第 1 名讓這個段落「找到」（主要或替代位置的覆蓋率 >= `--threshold`，預設 1.0）就算找到。這是舊版 sanity 的算法；在 chunk 遠大於段落的切法上（例如 s1），查詢只是 chunk 的一小段，這個數字低不代表檢索器壞了，所以不判合格，留給實驗解讀用。

為什麼改：舊版（`retrieval-sanity@1`）以段落級 recall@1 判定，s1 上三個檢索器都不合格，但原因分析顯示檢索器與索引沒有壞（`experiments/2026-11-24-s1-sanity-diagnosis/README.md`）。

| 參數 | 說明 |
|---|---|
| `--retriever`、`--retriever-params`、`--split` | 同 `score` |
| `--text-layers 模組:函式` | 必填。提供文字層，用來取出段落原文、比對位置的 `check`；真實語料用 `scripts.text_layers:provider` |
| `--chunks 模組:函式` | 必填。chunk provider：輸入文件 ID，回傳這份文件的 chunk（每個有 `start`、`end`、`text`，mapping 或物件都可以），依文件內的順序；沒有這份文件時回傳 `None`。要和檢索器索引的是**同一組 chunk**，否則自我檢索會對不上。真實語料用 `scripts.experiment_retrievers:chunks`（見 `scripts/README.md`）；假資料用 `tests.eval_harness.retrievers:chunks` |
| `--chunks-params JSON` | 傳給 chunk provider 的關鍵字參數（JSON 物件），例如 `'{"chunker": "s1"}'`；和 `--retriever-params` 分開給，因為檢索器的參數（`version_filter`、`lexical` 等）provider 不收 |
| `--threshold` | 段落與替代位置「找到」的覆蓋率門檻；預設 1.0 |
| `--minimum` | 自我檢索命中率的合格線；預設 0.95 |
| `--out` | 輸出檔案；沒給就寫到 stdout |

- 沒有給 `--chunks`：參數錯誤（argparse 以結束碼 `2` 結束）。不退回只報段落級數字，避免「合格」有兩種意思。
- 結束碼：`0` 合格；`1` 不合格（自我檢索命中率低於合格線），或沒有可以檢查的段落（還沒有 `ready` 的題目）；`2` 參數錯誤、取不到文字層或 chunk、chunk 的格式不對、位置的 `check` 與文字層不符、檢索結果格式不對。
- 段落級 recall@1 不影響結束碼。
- 近乎逐字重複的 chunk（例如原書重複刊載、10th 與 11th 同文）會讓自我檢索排不到第 1：**不另外容許**，照樣算沒命中；但第 1 名是評測集的替代位置時算命中。沒命中的段落列在輸出的 `self_retrieval.misses` 與 stderr，附第 1 名的位置、目標 chunk 的名次，以及第 1 名的 chunk 和目標 chunk 的字詞差異（`rank1_word_diff`：字詞以 `\w+`、小寫、多重集合計，目標的總詞數、只在目標的詞數、只在第 1 名的詞數；第 1 名不在 chunk provider 裡時是 `null`），讓人判斷是不是重複。
- 被切斷的段落仍然有目標 chunk（覆蓋最多的那一塊），自我檢索照樣能命中；段落級在門檻 1.0 下一定找不到。和段落重疊的 chunk 一塊都沒有時（切塊漏了文字），算沒命中（`target` 是 `null`）。
- 查詢文字（段落原文與 chunk 的文字）只在記憶體裡使用，輸出只有位置與分數。
- `--threshold`、`--minimum`、chunk provider 的名稱與參數都列入設定雜湊。

輸出（JSON）：

| 欄位 | 內容 |
|---|---|
| `format` | `rules-lawyer/retrieval-sanity@2`（舊版 `@1` 以段落級 recall@1 判定，欄位不同） |
| `dataset`、`config`、`config_hash` | 同 `score`；`config` 另有 `chunks`、`chunks_params`、`threshold`、`minimum` |
| `passages_total` | 必要段落數 |
| `self_retrieval` | `hits`（命中數）、`hit_rate`、`via_alt`（其中靠替代位置命中的數目）、`misses`（沒命中的段落：位置、目標 chunk、第 1 名、`target_rank`、`rank1_word_diff`） |
| `paragraph` | 段落級的 `found`、`recall_at_1`（只當描述） |
| `passed` | 只看 `self_retrieval.hit_rate >= minimum` |
| `passages` | 逐段：`self_retrieval`（`target` 的範圍、`full`、`passage_coverage`，`hit`、`via`（`target`／`alt`／`null`）、`rank1`、`target_rank`、`rank1_word_diff`）與 `paragraph`（`found`、`coverage`、`rank1`） |

### 配對比較：`compare`

以題為單位比較兩份 `score` 的輸出（A 對 B），列出勝、負、平的題目 ID，並報 exact McNemar 的雙尾 p 值。

```sh
uv run python -m eval.harness compare data/runs/a.json data/runs/b.json --k 5
uv run python -m eval.harness compare data/runs/a.json data/runs/b.json \
    --token-budget 1024 --variant vague --threshold 0.5
```

- `--k` 與 `--token-budget` 恰好給一個，而且兩份輸出都要有這個截斷方式。`--variant` 預設 `clear`，`--threshold` 預設 1.0。
- 兩份輸出的評測集 sha256 或 split 不同時拒絕比較（ADR-0001 第 10 節：sha256 才是比對依據）。
- 勝是 A 命中、B 未命中；平分成兩邊都命中與兩邊都未命中。
- exact McNemar：只看結果不同的題，p = min(1, 2 × P(X ≤ min(勝, 負)))，X ~ Binomial(勝 + 負, 0.5)；沒有結果不同的題時 p = 1。用標準函式庫的整數運算實作，與 `scipy.stats.binomtest`、`statsmodels` 的 `mcnemar(exact=True)` 相同。

### 在程式裡使用

```python
from eval.harness import EvalConfig, evaluate, load_dataset, paired_compare

dataset = load_dataset("eval/dataset/w40k.toml")
report = evaluate(dataset, retrieve, EvalConfig(retriever="bm25:v1"))
report["summary"]["variants"]["clear"]["metrics"]["k=5"]["1.0"]["recall"]
```

## 作答：`answer`

生成器用 `rules_lawyer.generation` 的 adapter（設定格式見 `src/rules_lawyer/generation/registry.py`）。參考文字有三種來源，共用同一份輸出格式，才能逐題比較：

| 來源 | 參數 | `system` | 放進 prompt 的段落 |
|---|---|---|---|
| 閉卷（v0，純 LLM baseline） | 不給下面的參數 | `v0-closed-book` | 無 |
| 簡易生成（T29） | `--retriever 模組:函式 --top-k K --text-layers 模組:函式` | `top-k` | 用題目查檢索器，前 K 名結果依排名編成 `[1]`…`[K]`；結果比 K 少時有幾段放幾段 |
| 正確段落對照組（T29，oracle） | `--oracle --text-layers 模組:函式` | `oracle-passages` | 不檢索，該題每個必要段落的**主要位置**（不是替代位置），依評測集的順序 |

正確段落對照組和簡易生成用同一個生成器、同一份 prompt，差別只在段落從哪裡來：對照組答對、簡易生成答錯的題目是檢索失敗；兩組都答錯的是生成失敗。段落原文由 `--text-layers` 的文字層取出（組法見 `src/rules_lawyer/generation/passages.py`），輸出只記位置。

```sh
# 本機 Ollama（adapter 預設 qwen3:8b），跑 dev、ready 的題目的清楚版
uv run python -m eval.harness answer eval/dataset/w40k.toml --adapter ollama

# 雲端 adapter（Anthropic Messages API；需要 ANTHROPIC_API_KEY，會花錢）
uv run python -m eval.harness answer eval/dataset/w40k.toml \
    --adapter anthropic --model claude-opus-5-5

# 用假 adapter 試跑（不需要 GPU 與推論服務）
uv run python -m eval.harness answer tests/eval_harness/fixtures/example.toml \
    --adapter fake --out data/answers/example.json

# 簡易生成：假檢索器的前 3 名（假資料）
uv run python -m eval.harness answer tests/eval_harness/fixtures/example.toml \
    --adapter fake --retriever tests.eval_harness.retrievers:lexical --top-k 3 \
    --text-layers tests.eval_harness.fakes:provider

# 正確段落對照組（假資料）；真實語料的文字層用 scripts.text_layers:provider
uv run python -m eval.harness answer tests/eval_harness/fixtures/example.toml \
    --adapter fake --oracle --text-layers tests.eval_harness.fakes:provider
```

| 參數 | 說明 |
|---|---|
| `path` | 評測集檔案（TOML） |
| `--generator-config JSON檔` | 生成器設定（JSON 物件）。下面四個參數會覆蓋檔案裡的值。指令列沒有對應參數的設定（例如 `anthropic` 的 `effort`、`max_tokens`）在這裡指定 |
| `--adapter` | adapter 名稱（`anthropic`、`fake`、`ollama`）；預設 `ollama` |
| `--model` | 模型名稱；沒給就用 adapter 的預設（`anthropic` 是 `claude-opus-5-5`） |
| `--temperature` | 取樣溫度；預設 `0.0`。`anthropic` 不能給（見下方「雲端 adapter」） |
| `--seed` | 亂數種子；預設 `0`。`anthropic` 不能給 |
| `--split` | `dev`（預設）或 `test`。test 必須明確指定 |
| `--variant` | 查詢版本 `clear`（預設）、`vague`、`en`，可重複。題目沒有該版本的文字時略過，列在 `summary.skipped` |
| `--status` | 要跑的題目狀態，可重複；預設 `ready`。閉卷作答不需要位置，要先試跑 draft 的題目可以加 `--status draft` |
| `--retriever 模組:函式` | 檢索器（介面同 `score`）；給了就是簡易生成。不能和 `--oracle` 一起給 |
| `--retriever-params JSON` | 傳給檢索器的關鍵字參數（JSON 物件），列入設定雜湊；只能和 `--retriever` 一起用 |
| `--top-k K` | 放進 prompt 的檢索結果數（正整數）；`--retriever` 時必填，其他時候不能給 |
| `--oracle` | 正確段落對照組 |
| `--text-layers 模組:函式` | 提供文字層的函式（同 `validate`、`sanity`）；`--retriever` 與 `--oracle` 時必填，閉卷時不能給 |
| `--out` | 輸出檔案；沒給就寫到 `data/answers/<系統>_<評測集名稱>-<版本>_<split>_<設定雜湊前 12 碼>.json` |

- **temperature 與 seed 一律固定**：指令列與設定檔都沒給時用預設值，並明確傳給 adapter。生成器的 `describe()["params"]` 沒有回報這兩個值時直接拒絕，一題都不問。唯一的例外是宣告不支援自訂取樣的 adapter，見下方「雲端 adapter」。
- 彙總印到 stderr。結束碼：`0` 全部答完；`1` 有題目生成失敗（輸出照寫，該題的 `error` 有訊息）；`2` 有兩種，看有沒有輸出檔來分：
  - **一題都還沒問、沒有輸出檔**：作答開始前的錯誤，例如參數錯誤、評測集沒通過檢查、生成器設定不對、載入不了檢索器或文字層。stderr 印「無法作答：原因」。
  - **作答途中中止、有輸出檔**（T46）：作答到一半遇到設定問題，包括檢索結果格式不對、取不到文件的文字層、對照組的範圍超出文字層或 `check` 與文字層不符（文字層不是標註時的版本）。停止作答，把已完成的題目照常寫進輸出檔，`aborted` 記下中止的題目、查詢版本與原因（見下方輸出的 `aborted` 欄位），stderr 印「作答中止於 <題目 ID>（<查詢版本>）：原因」。前面的題目已經呼叫過生成器，已花的 token 記在這份輸出的 `summary`。
- **中止的輸出不能拿去計分與彙總**：`cite` 與 `summarize` 遇到 `aborted` 不是 `null` 的輸出一律拒絕（結束碼 `2`），因為題目不齊，和完整的輸出並排比較會誤導。修正設定後重跑整份。
- **對照組不作答的題目**：沒有必要段落的題目（無答案題，`reason` 為 `unanswerable`），以及必要段落的主要位置沒有範圍的 draft 題（`no-range`），列在 `summary.excluded`，不交給生成器。改成閉卷作答會換成另一種 prompt，就不是同一個對照組了。
- 輸出含模型的回答，可能帶出語料內容，**只能放 `data/`**；`experiments/` 只寫輸出的位置與設定雜湊。

### 雲端 adapter：`anthropic`

用官方 Anthropic Python SDK（`anthropic`，版本固定在 `pyproject.toml`）呼叫 Messages API，實作在 `src/rules_lawyer/generation/anthropic_api.py`。對照基準是 `claude-opus-5-5` 與 `claude-sonnet-5-5` 的閉卷回答（plan.md 決策 #10、3.4）。

- **需要 `ANTHROPIC_API_KEY`**：憑證由 SDK 從環境變數讀取，程式不讀也不記錄。沒有憑證時每題都記成失敗（`error` 寫「找不到 Anthropic 的憑證」），結束碼 `1`。每次執行都會呼叫付費 API，先在 Console 設好支出上限。
- **取樣的例外**：這兩個模型不接受 temperature、top_p、top_k（送了回 400），也沒有 seed，所以 adapter 不送這些參數。它在 `describe()` 宣告 `"custom_sampling": false`，runner 據此放行：輸出的 `sampling` 記成 `{"custom_sampling": false}`，實際送出的設定記在 `generator.params`（`effort`、`max_tokens`、`thinking`）。指令列不替它補 temperature 與 seed；明確給 `--temperature`、`--seed`，或設定檔裡有 `temperature`、`top_p`、`top_k`、`seed` 時直接拒絕（結束碼 `2`），不建立生成器，也不送出請求。fake 與 ollama 照舊必須回報固定的 temperature 與 seed。
- **effort 與 max_tokens**：effort 預設 `high`，以 `output_config.effort` 明確送出（Opus 5.5 的 API 預設是 `medium`，不送就不是對照基準要的設定）；max_tokens 預設 `16000`，thinking 的 token 也算在裡面，不用 streaming。兩者都用 `--generator-config` 指定，沒有指令列參數，例如 `{"effort": "medium", "max_tokens": 8000}`；effort 可用 `low`、`medium`、`high`、`xhigh`、`max`。
- thinking 一律送 `{"type": "adaptive"}`（這兩個模型不能關）。thinking 的摘要不存，只把 token 數記在 `usage_detail.thinking_tokens`，它已算在 `completion_tokens` 裡。system 提示放在請求頂層的 `system`，`messages` 只有 user 一則。
- **拒答**：`stop_reason` 為 `refusal` 時照樣記成一筆回答（`error` 是 `null`，算在 `summary.answers`，不算失敗），`finish_reason` 是 `refusal`，`answer` 是模型實際回的文字（可能是空字串），拒答的類別與說明記在 `usage_detail.refusal_category`、`refusal_explanation`。stderr 的彙總另印一行「拒答 N 題」（沒有拒答就不印）。不啟用 fallback：評測量的是指定的模型。
- **到達 max_tokens**：`finish_reason` 記成 `length`（和 Ollama 的 `done_reason` 相同），算進 `summary.truncated`（彙總的「到達生成上限」）。
- `prompt_tokens` 是 `input_tokens` 加上快取寫入與讀取的 token（這個 adapter 不設 `cache_control`，後兩者通常是 0，細項在 `usage_detail`）；`completion_tokens` 是 `output_tokens`（含 thinking）。成本用這兩個數字乘單價計算。`latency_s` 是雲端 API 的牆鐘時間（含 SDK 的重試），和本機 GPU 的延遲不是同一種條件。
- API 錯誤（連線、逾時、4xx、5xx）在 SDK 重試後仍失敗時，該題記成失敗，其餘照跑。

輸出（JSON，`format` 為 `rules-lawyer/answer-run@1`）：

| 欄位 | 內容 |
|---|---|
| `created_at` | 執行時間（UTC） |
| `system` | `v0-closed-book`、`top-k` 或 `oracle-passages`（見上表） |
| `dataset` | 評測集的 `name`、`version`、`schema`、`sha256`、`split` |
| `model`、`sampling` | model ID，以及 `temperature`、`seed`；不支援自訂取樣的 adapter 是 `{"custom_sampling": false}` |
| `generator` | 生成器的 `describe()`：adapter、model、全部參數、prompt 版本 |
| `config`、`config_hash` | 這次執行的設定（系統、生成器、split、查詢版本、狀態；簡易生成與對照組另有 `contexts`：來源、檢索器與參數、k、文字層）與它的 sha256。閉卷的設定內容與 T29 之前相同，雜湊不變 |
| `aborted` | 正常跑完是 `null`。作答途中中止時（T46）是物件，有三個鍵：`id`（中止的題目）、`variant`（中止時正要作答的查詢版本）、`reason`（錯誤訊息）。中止的那一筆（題目與查詢版本）不列入 `results`，同一題前面已答完的查詢版本照樣保留。沒有這個欄位的舊輸出檔（T46 之前）當成正常跑完。格式字串不因此升版 |
| `summary` | 題數、回答數、失敗數、略過的題目（`skipped`）、對照組不作答的題目（`excluded`）、到達生成上限的題數、token 總數、延遲（總和、平均、中位數、最大）；`retrieval_latency_s`：簡易生成的檢索耗時（總和、平均、中位數、最大），閉卷與對照組是 `null`（T41 新增） |
| `results[]` | 逐題：`id`、`type`、`status`、`variant`、`question`（送給生成器的題目）、`contexts`（放進 prompt 的段落，見下）、`answer`、`citations`（回答裡引用到的段落編號，依第一次出現的順序）、`finish_reason`、`prompt_tokens`、`completion_tokens`、`latency_s`（只含生成）、`retrieval_latency_s`（簡易生成每題檢索的牆鐘時間，閉卷與對照組是 `null`；T41 新增）、`usage_detail`（adapter 特有的細項）、`error` |
| `results[].contexts[]` | 依 prompt 裡的順序：`marker`（prompt 裡的編號 `[n]`）、`doc`、`spans`（`[[start, end], …]`）、`rank` 與 `tokens`（簡易生成：檢索器給的排名與 token 數；對照組是 `null`）、`evidence`（對照組：第幾個必要段落；簡易生成是 `null`）。不含原文 |

輸出不含參考答案與判定要點，評分時另外對照評測集。拿不到的 token 數是 `null`，彙總遇到 `null` 就不加總。

中止的輸出（`aborted` 不是 `null`）的 `summary` 只統計已完成的題目：`questions` 仍是選到的總題數，`answers`、`errors`、token、延遲只算 `results` 裡的題目。

在程式裡，作答途中中止時 `run_answers` 丟 `AnswerAborted`（`AnswerError` 的子類別），例外的 `report` 就是上面那份已完成題目的輸出；要保留已花的用量就把它寫出。作答開始前的錯誤仍然是一般的 `AnswerError`，沒有 `report`。

在程式裡使用：

```python
from eval.harness import AnswerConfig, load_dataset, run_answers
from rules_lawyer.generation import create_generator

generator = create_generator({"adapter": "ollama", "temperature": 0.0, "seed": 0})
dataset = load_dataset("eval/dataset/w40k.toml")
report = run_answers(dataset, generator, AnswerConfig())

# 簡易生成與對照組：設定裡寫名稱（列入雜湊），函式另外傳入
top_k = AnswerConfig(
    contexts="top-k", retriever="bm25:v1", top_k=5, text_layers="scripts.text_layers:provider"
)
report = run_answers(dataset, generator, top_k, retrieve=retrieve, text_layers=provider)
oracle = AnswerConfig(contexts="oracle", text_layers="scripts.text_layers:provider")
report = run_answers(dataset, generator, oracle, text_layers=provider)
```

## agent 組：`agent`

T40 的三組對照（不檢索／固定一次檢索／agent 自行檢索）裡的第三組：模型用 tool use 自行決定要不要檢索、檢索幾次。前兩組用 `answer`（閉卷；`--retriever … --top-k K`），三組共用同一個檢索器、參數、K 與文字層，輸出逐題的欄位相同，可以逐題比較。

迴圈在 `src/rules_lawyer/generation/agent.py`（`AnthropicAgent`），由我們自己的程式執行，不用 SDK 的 beta tool runner：

1. 送出題目與一個檢索工具 `search_rules`（參數只有 `query`，`strict: true`）。`tool_choice` 是 `auto`：Sonnet 5.5、Opus 5.5 不接受強制的 `any`／`tool`，要不要檢索由模型決定。
2. 模型要求檢索時，用它給的查詢字串查 `--retriever`，取前 `--top-k` 名，原文由 `--text-layers` 取出。段落依第一次取得的順序編號 `[1]`、`[2]`…，同一段再被取得時沿用原編號；同一回合的多個呼叫，結果放在同一則訊息回傳。
3. 模型不再要求工具時結束，最後一回合的文字就是回答，`[n]` 解析成引用。assistant 回合的內容（含 thinking 區塊）原封不動接回對話，thinking 的內容不存。

每一回合的設定與 `answer --adapter anthropic` 相同：effort 明確送出（預設 `high`）、`thinking` 送 `{"type": "adaptive"}`、`max_tokens` 預設 16,000、不送取樣參數、不啟用 fallback、拒答記成回答（見上方「雲端 adapter」）。

**工具呼叫上限**（`--max-tool-calls`，預設 5）：

- 每個 `tool_use` 算一次呼叫，含參數不合法而沒有執行的。
- 已達上限後再要求的呼叫不執行：回傳 `is_error` 的 `tool_result`，請模型用已有的段落作答；該題的 `tool_limit_reached` 記成 `true`，那次呼叫在 `retrieval_trace` 裡是 `executed: false`、`error: "limit"`。
- 模型被告知之後仍要求工具時，該題結束，`finish_reason` 記成 `tool_limit`，回答是那一回合的文字（可能是空字串）。所以每題最多 `上限 + 2` 回合。
- 剛好用完上限、沒有再要求的題目，`tool_limit_reached` 是 `false`。

```sh
# 實際執行（呼叫付費 API；需要 ANTHROPIC_API_KEY、GPU 與 pgvector，見下方）
uv run --group model python -m eval.harness agent eval/dataset/w40k.toml \
    --adapter anthropic --model claude-sonnet-5-5 --max-tool-calls 5 \
    --retriever scripts.experiment_retrievers:rerank \
    --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' \
    --top-k 5 --text-layers scripts.text_layers:provider

# 用假 client 與假資料試跑（不連網路、不花錢、不需要 GPU）
uv run python -m eval.harness agent tests/eval_harness/fixtures/example.toml \
    --adapter fake --retriever tests.eval_harness.retrievers:lexical --top-k 3 \
    --text-layers tests.eval_harness.fakes:provider --out data/answers/example-agent.json
```

**實際執行的前提**：

- **ANTHROPIC_API_KEY**：`--adapter anthropic` 每一回合都呼叫付費的 Anthropic API，憑證由 SDK 從環境變數 `ANTHROPIC_API_KEY` 讀取（程式不讀也不記錄）。照 repo 根目錄 `CLAUDE.md`「雲端 API」的寫法，只在這一個指令前面帶 key，不要 export。沒有憑證時每題記成失敗，結束碼 `1`。
- **GPU**：C8 的檢索器（`scripts.experiment_retrievers:rerank`）要算查詢的 embedding（bge-m3）與 rerank，需要 GPU 與 dependency group「model」（所以用 `uv run --group model`）。VRAM 約 2.2GB（bge-m3 與 reranker 各約 1.1GB，見 `scripts/README.md`）；生成在雲端，不佔本機 VRAM。
- **pgvector**：dense 那一路查的是 pgvector 的向量索引（`docker compose up -d`），另外要有 `data/` 的文字層。
- 缺件時的行為（2026-11-30 用假 client 與 C8 檢索器實跑確認，`answer` 的「固定一次檢索」相同）：
  - **pgvector 連不上**：第一次檢索時丟出 `psycopg.OperationalError`。`agent` 與 `answer` 都沒有攔這個例外，印出 traceback、結束碼 `1`，**不寫輸出檔**。
  - **沒有 `data/` 的文字層**：C8 檢索器自己要讀 chunk 的原文來 rerank，第一次檢索時丟出 `KeyError`（「找不到 chunk … 的文字」），同樣是 traceback、結束碼 `1`、不寫輸出檔。
  - **沒有 GPU**：不會停。bge-m3 與 reranker 改在 CPU 上跑，結束碼照常，但每次檢索要幾十秒（示範評測集 4 題實測平均約 37 秒），dev 全部跑完會很久。開跑前先用 `nvidia-smi` 確認 GPU 看得到。
  - agent 組的檢索發生在模型要求之後，所以上面兩種停下來的情況，停之前已經送出第一題的第一回合請求；`answer` 先檢索再生成，停下來時沒有送出請求。
  - 所以結束碼 `1` 有兩種意思：有輸出檔時是有題目失敗；沒有輸出檔、stderr 是 traceback 時是檢索器的環境沒有準備好。
- 結束碼 `2` 的設定問題：檢索結果格式不對，或 `--text-layers` 取不到檢索到的段落原文（檢索器本身跑得起來、但文字層和它對不上）。和 `answer` 一樣停止作答，已完成的題目照常寫進輸出檔，`aborted` 記下中止的位置（T46，欄位同 `answer`）；`cite` 與 `summarize` 不接受這份輸出。單題的 API 錯誤不中斷，該題記錯誤訊息，失敗前已完成的回合與檢索照樣記錄。
- **已知限制：中止的那一題已花的 token 不記錄**。agent 組的檢索發生在模型要求之後，中止時那一題至少已經送出一個回合，但錯誤發生在 agent 迴圈的中途，那些回合不會交回來，所以輸出的 token 只有已完成的題目。用付費 API 時，那一題的花費只看得到 Console 的數字。

| 參數 | 說明 |
|---|---|
| `path` | 評測集檔案（TOML） |
| `--generator-config JSON檔` | agent 設定（JSON 物件，鍵同 `rules_lawyer.generation.create_agent`：`model`、`effort`、`max_tokens`、`max_tool_calls`、`timeout`、`max_retries`；fake 另有 `script`）。下面三個參數會覆蓋檔案裡的值。取樣參數（temperature 等）一律拒絕 |
| `--adapter` | `anthropic`（預設）或 `fake`（`FakeMessagesClient`：搜尋一次題目、再回答 `Fake answer [1].`，不連網路） |
| `--model` | 模型名稱；預設 `claude-sonnet-5-5` |
| `--max-tool-calls N` | 每題最多幾次工具呼叫；預設 5。列入設定雜湊 |
| `--split` | `dev`（預設）或 `test`。test 必須明確指定，並會提醒把這次執行記進實驗紀錄 |
| `--variant`、`--status` | 同 `answer` |
| `--retriever 模組:函式` | 檢索器（必填，介面同 `score`）；每次工具呼叫都查它 |
| `--retriever-params JSON` | 傳給檢索器的關鍵字參數，列入設定雜湊 |
| `--top-k K` | 每次工具呼叫回傳的段落數（必填） |
| `--text-layers 模組:函式` | 文字層（必填）；真實語料用 `scripts.text_layers:provider` |
| `--out` | 輸出檔案；沒給就寫到 `data/answers/agent_<評測集名稱>-<版本>_<split>_<設定雜湊前 12 碼>.json` |

結束碼與 `answer` 相同：`0` 全部答完；`1` 有題目失敗；`2` 參數或設定錯誤，分成「一題都還沒問、沒有輸出檔」與「作答途中中止、有輸出檔（`aborted` 記下中止的位置）」兩種，見 `answer`。

輸出（JSON，`format` 為 `rules-lawyer/agent-run@1`）的頂層欄位與 `answer` 相同（含 `aborted`；`system` 是 `agent`，`config.contexts.mode` 是 `agent`，`generator.params` 另有 `tool_choice`、`max_tool_calls`，`generator` 另有 `agent_prompt_version`、`tool`）。逐題（`results[]`）的欄位是 `answer` 的欄位再加上下表；同名欄位的意思有差異的也列在這裡：

| 欄位 | 內容 |
|---|---|
| `prompt_tokens`、`completion_tokens` | **各回合加總**（每一回合都重送完整對話，計費也是逐回合計）。`usage_detail` 是各回合加總的細項（`input_tokens`、快取 token、`thinking_tokens`）加上 `turns`（回合數）與最後一回合的 `model`、`stop_reason` |
| `latency_s` | **只含模型請求**（各回合加總），和 `answer` 的 `latency_s` 同義 |
| `retrieval_latency_s` | 檢索耗時（各次呼叫加總），和模型延遲分開記 |
| `retrieval_calls` | 實際執行的檢索次數；模型一次都沒呼叫工具時是 `0` |
| `tool_calls` | 模型要求的工具呼叫數（含被上限擋下、參數不合法的） |
| `tool_limit_reached` | 有沒有呼叫被上限擋下 |
| `turns[]` | 每一回合：`turn`、`prompt_tokens`、`completion_tokens`、`latency_s`、`stop_reason`、`tool_calls`、`input_tokens`、`cache_creation_input_tokens`、`cache_read_input_tokens`、`thinking_tokens` |
| `retrieval_trace[]` | 每次工具呼叫：`call`（第幾次）、`turn`、`query`（模型給的查詢字串）、`executed`、`error`（`limit`、`bad-input` 或 `null`）、`latency_s`、`results`（回傳的段落：`marker`、`doc`、`spans`、`rank`、`tokens`） |
| `contexts[]` | 整題取得的全部段落（不重複），依 prompt 裡的編號：`marker`、`doc`、`spans`、`rank` 與 `tokens`（第一次取得時的排名與 token 數）、`call`（第一次在第幾次呼叫取得）、`evidence`（一律 `null`） |

`summary` 另有 `retrieval_calls`（`total`、`mean`、`max`、`zero`：不檢索就作答的題數）、`tool_limit_reached`（題數）、`turns`（`mean`、`max`）、`retrieval_latency_s`（`total`、`mean`、`median`、`max`）。和 `answer` 一樣只算回答成功的題目。輸出不含段落原文與參考答案，只能放 `data/`。

## 彙總：`summarize`

讀 `answer` 或 `agent` 的輸出檔（不呼叫 API），每個檔案一筆彙總。JSON 寫到 stdout，實驗紀錄結果表的 Markdown 列印到 stderr。

```sh
uv run python -m eval.harness summarize data/answers/<不檢索>.json data/answers/<固定一次>.json data/answers/<agent>.json \
    --input-price 2 --output-price 10
```

- 欄位：`system`、`model`、`effort`、`max_tool_calls`、評測集版本與 sha256、`config_hash`、題數、回答、失敗、拒答、到達生成上限、達到工具呼叫上限的題數（agent）、token（prompt、completion、thinking、快取）、模型延遲、檢索耗時（agent 與 T41 之後的簡易生成有；閉卷、對照組與 T41 之前的 `answer` 輸出是 `null`）、平均檢索次數、成本。
- 平均檢索次數：閉卷 `0`、固定一次檢索 `1`、agent 是逐題實際執行次數的平均；正確段落對照組不算檢索，記成 `null`。
- `--input-price`、`--output-price`（美元／百萬 token）兩個都給才算成本：`prompt_tokens × input + completion_tokens × output`（thinking 已算在 completion 裡）。`cache_tokens` 不是 0 時要依快取單價另外核算。
- **不接受作答途中中止的輸出**（`aborted` 不是 `null`，T46）：stderr 印「無法彙總：<檔案>：作答中止於 <題目 ID>（<查詢版本>）…」，結束碼 `2`。題目不齊，和完整的輸出並排會誤導；已花的 token 直接看那份輸出的 `summary`。沒有 `aborted` 欄位的舊輸出當成正常跑完。
- 結束碼：`0` 成功；`2` 檔案不是 `answer` 或 `agent` 的輸出、是作答途中中止的輸出、不是合法的 JSON，或單價只給一個。

## 引用計分：`cite`

依原文位置判斷回答的引用對不對（T41）。不看 chunk ID，套用 ADR-0001 第 11 節的覆蓋率：把回答**引用到的段落**當成「截斷後的結果」，算每個必要段落的覆蓋率。

```sh
# 已有的作答輸出（answer 或 agent 都可以），不呼叫 API
uv run python -m eval.harness cite eval/dataset/w40k.toml data/answers/<輸出檔>.json \
    --report data/e2e/<輸出檔>.json --input-price 2 --output-price 10

# 假資料
uv run python -m eval.harness cite tests/eval_harness/fixtures/example.toml data/answers/example.json
```

1. **引用的段落**：回答裡的 `[n]`（作答輸出的 `citations`）對到 `contexts` 裡 `marker` 為 n 的段落，取它的文件 ID 與範圍。引用格式沿用生成器的 prompt（`rules_lawyer.generation.prompt`，`PROMPT_VERSION` 1：段落編成 `[1]`、`[2]`…，要求模型在用到的句子後面標編號）。對不到段落的編號（例如閉卷卻寫了 `[1]`）不算引用，記在 `invalid_markers`。
2. **找到**：一個必要段落的主要位置或任何替代位置，被引用段落的範圍聯集覆蓋的比例 >= 門檻。只算同一份文件；兩段引用合起來蓋住也算。
3. **引用正確**：全部必要段落都找到。門檻 1.0 是主要指標，0.5 用來診斷「只蓋到一部分」。

每題的結果（`outcome`，以門檻 1.0 判定）：

| `outcome` | 意思 |
|---|---|
| `correct` | 引用正確 |
| `wrong` | 有引用，但沒有覆蓋全部必要段落：引用到錯的段落（例如舊版），或多段題只引用了一部分 |
| `none` | 沒有引用任何段落。閉卷一定是這個；段落有放進 prompt 但回答沒標編號也是這個 |
| `error` | 生成失敗，沒有回答 |

- **引用正確率** = `correct` 的題數 ÷ 計分的題數。分母含 `error` 與 `none`：生成失敗或不引用都不算對。清楚版與模糊版分開彙總。
- 無答案題（沒有必要段落）不計分，列在 `summary.excluded`（`unanswerable`）；必要段落的主要位置或任一替代位置沒有範圍的 draft 題同樣排除（`no-range`）；對照組本來就不作答的題目也列進來，題數才對得起來。
- **引用精確度**（`precision`，診斷用）：引用的段落中，和任何必要段落的主要或替代位置有重疊的比例。引用了正確段落、又多引用無關段落時，引用照樣算正確，精確度會變低。
- **舊版段落**（`cited_old`）：有舊版段落的題目，記引用的段落是否找到任何一個舊版段落（門檻 1.0），用來看「引用了舊版」。主要位置或任一替代位置沒有範圍的舊版段落不列入判斷，題目照常計分。
- 評測集的 sha256 要和作答輸出記錄的相同（ADR-0001 第 10 節），題目依作答輸出的 split 與狀態選取；作答輸出的題目不在評測集裡時拒絕。
- **不接受作答途中中止的輸出**（`aborted` 不是 `null`，T46）：stderr 印「無法計分：作答中止於 <題目 ID>（<查詢版本>）…」，結束碼 `2`。題目不齊，算出來的正確率不能和完整的輸出比較；已花的 token 看那份輸出的 `summary`。沒有 `aborted` 欄位的舊輸出當成正常跑完。
- 結束碼：`0` 成功；`2` 不是 `answer` 或 `agent` 的輸出、是作答途中中止的輸出、sha256 不符、題目對不上、不是合法的 JSON，或單價只給一個。

輸出（JSON，`format` 為 `rules-lawyer/e2e-run@1`，和 `e2e` 相同）。`--report` 沒給時寫到 stdout，結果表的 Markdown 列印到 stderr：

| 欄位 | 內容 |
|---|---|
| `answers_path`、`answers_config_hash`、`dataset` | 作答輸出的位置、設定雜湊、評測集 |
| `summary` | `system`、`model`、`effort`、`config_hash`、題數、回答、失敗、拒答、到達生成上限；`citations`（每個查詢版本的 `n`、`outcomes`、`accuracy`（門檻 1.0、0.5）、`mean_found_ratio`、`mean_precision`、`invalid_markers`、`cited_old`、各 outcome 的題目 ID）、`citations_excluded`；`latency_s.end_to_end` 與 `latency_s.model`（`mean`、`median`、`max`）；`retrieval_calls_mean`；`prompt_tokens`、`completion_tokens`、`thinking_tokens`、`total_tokens`；`input_price`、`output_price`、`cost_usd`、`cost_per_question_usd` |
| `citations` | 引用計分（`format` 為 `rules-lawyer/citation-score@1`）：逐題的 `outcome`、`cited_markers`、`invalid_markers`、`cited`（引用段落的文件 ID 與範圍）、`passages`（各必要段落的覆蓋率與找到）、`hit`、`found_ratio`、`precision`、`cited_old` |

- **端到端延遲**：每題的模型延遲（`latency_s`）加上檢索耗時（`retrieval_latency_s`；沒有檢索的組別是 0），只算回答成功的題目。agent 的檢索耗時是各次呼叫加總。
- **token 總數**：`prompt_tokens + completion_tokens`（thinking 已含在 completion 裡）；有任何一題拿不到數字就是 `null`。
- **每題成本**：`cost_usd ÷ 回答成功的題數`，成本的算法同 `summarize`，單價兩個都給才算。本機推論給 `--input-price 0 --output-price 0`，成本記成 0：只算 API 費用，不含電費與硬體。
- 輸出只有位置與分數，不含回答與段落原文；仍然放 `data/`，和作答輸出一起管理。

## 端到端：`e2e`

一個指令跑完檢索、生成、計分（T41）：參數與 `answer` 完全相同（閉卷；`--retriever … --top-k K --text-layers …`；`--oracle --text-layers …`），另加 `--input-price`、`--output-price`、`--report`。

1. 照 `answer` 作答，寫出作答輸出（`--out`，預設 `data/answers/<系統>_<評測集>-<版本>_<split>_<設定雜湊前 12 碼>.json`），stderr 印出與 `answer` 相同的彙總。
2. 對作答輸出做引用計分與彙總（同 `cite`），寫到 `--report`（預設 `data/e2e/` 底下、檔名同作答輸出），stderr 印出結果表的一列（每個查詢版本一列）。

```sh
# 本機 v0（閉卷）
uv run python -m eval.harness e2e eval/dataset/w40k.toml --adapter ollama --input-price 0 --output-price 0

# 本機 v3（C8 檢索的前 5 名）
uv run --group model python -m eval.harness e2e eval/dataset/w40k.toml --adapter ollama \
    --retriever scripts.experiment_retrievers:rerank \
    --retriever-params '{"chunker": "s1", "upstream": "hybrid", "lexical": "bm25", "rrf_k": 60, "depth": 100, "candidates": 100, "version_filter": true}' \
    --top-k 5 --text-layers scripts.text_layers:provider --input-price 0 --output-price 0

# 假資料
uv run python -m eval.harness e2e tests/eval_harness/fixtures/example.toml --adapter fake \
    --retriever tests.eval_harness.retrievers:lexical --top-k 3 --text-layers tests.eval_harness.fakes:provider
```

- 生成器用設定切換，不改程式：`--adapter`、`--model` 或 `--generator-config`（同 `answer`）。雲端 adapter 的前提與花費見上方「雲端 adapter」。
- 作答與設定雜湊和 `answer` 相同：同樣的參數用 `answer` 跑再用 `cite` 計分，得到的是同一種輸出。
- 結束碼同 `answer`：`0` 全部答完；`1` 有題目生成失敗（兩份輸出照寫）；`2` 有三種：一題都還沒問的參數或設定錯誤（不寫任何輸出）；作答途中中止（T46，作答輸出照寫、`aborted` 記下中止的位置，不做引用計分、不寫 `--report`）；或引用計分與彙總出錯（stderr 印「無法計分：原因」，不寫 `--report`；這時作答輸出已經寫出，保留，修正後可以用 `cite` 重新計分）。
- 引用計分排除的題目（`unanswerable`、`no-range`）同 `cite`：必要段落的主要位置或任一替代位置沒有範圍的 draft 題列為 `no-range`，不讓一題不完整的資料使整份無法計分。
- `--split test` 和 `answer` 一樣必須明確指定，並在 stderr 提醒把這次執行記進實驗紀錄（ADR-0001 第 6 節）。test 只跑一次。
- agent 組用 `agent` 作答後，再用 `cite` 計分。

## 檢查評測集

在 repo 根目錄執行：

```sh
# 結構與規則（不需要文字層；CI 可以跑這個）
uv run python -m eval.harness validate eval/dataset/w40k.toml

# 加上位置檢查：--text-layers 指定一個提供文字層的函式
uv run python -m eval.harness validate tests/eval_harness/fixtures/example.toml \
    --text-layers tests.eval_harness.fakes:provider
```

| 參數 | 說明 |
|---|---|
| `path` | 評測集檔案（TOML） |
| `--text-layers 模組:函式` | 提供文字層的函式，見下方「文字層的介面」。有給才檢查位置 |
| `--full-quota` | 每個類型的總數、dev、test 都要剛好等於配額。1.0.0 定版時用 |

輸出：檔案的 sha256、版本、各狀態的題數、各類型的題數與配額，接著是逐筆的錯誤與警告。輸出只有欄位路徑、偏移與雜湊，不含文字層的內容。

結束碼：`0` 沒有錯誤（可以有警告）；`1` 有錯誤；`2` 參數錯誤、讀不到檔案或載入不了 `--text-layers`。

在程式裡使用：

```python
from eval.harness import validate_file

report = validate_file("eval/dataset/w40k.toml", text_layers=provider)
report.ok, report.errors, report.warnings
```

## 文字層的介面

validator 不自己讀文字層，也不假設它存在哪裡。呼叫端傳入一個函式：輸入完整文件 ID，回傳 `TextLayer`；本機沒有這份文字層時回傳 `None`。

```python
from eval.harness import PageSpan, TextLayer

def provider(doc_id: str) -> TextLayer | None:
    ...
    return TextLayer(
        doc=doc_id,
        text=text,  # 整份文字層，座標是 Python str 的索引
        pages=(PageSpan(page=1, start=0, end=1520), ...),  # 沒有分頁的文件給 None
    )
```

- `pages` 要依頁序直接相接，從 0 開始，涵蓋整份文字。
- `data/` 的真實文字層（T11 ingest 的輸出）用 `--text-layers scripts.text_layers:provider`，預設讀 `data/w40k/text`，可用環境變數 `RULES_LAWYER_TEXT_ROOT` 改目錄；說明見 `scripts/README.md` 的「text_layers.py」一節。
- 標註工具要算 `check` 時用 `eval.harness.span_check(text, start, end)`，頭尾空白的判斷用 `eval.harness.textlayer.is_blank()`，與 validator 一致。

## 檢查項目

檢查分三層。結構有錯誤時只回報結構錯誤，後兩層不執行。

路徑寫法：`questions[w40k-003].evidence[#2].alt[#1].check`，`[#n]` 是陣列的第 n 項（從 1 起算）。

### 結構

| 代號 | 內容 |
|---|---|
| `toml-syntax` | 不是合法的 TOML |
| `missing-field` | 缺少必填欄位；`start` 與 `end` 只寫了一個；LLM 起草的題目沒有 `model` |
| `unknown-field` | 未知的欄位。題目的純量欄位寫在子表之後會落在這裡 |
| `wrong-type` | 型別不對。日期要用 TOML 的日期（不加引號） |
| `bad-value` | 不在列舉值內、格式不符、空字串、`key_points` 不是 1–5 點、`end` 沒有大於 `start`、有 `check` 卻沒有範圍 |
| `unsupported-schema` | `schema` 不是 1 |
| `duplicate-id` | 文件或題目的 `id` 重複 |

### 規則（不需要文字層）

| 代號 | 內容 |
|---|---|
| `bad-value` | 題目的 `id` 不是以語料名稱開頭 |
| `missing-field` | `ready` 的位置缺 `start`、`end`、`check`；`draft` 的位置缺 `label`；退役的題目缺 `retired_reason` |
| `not-reviewed` | `ready` 的題目 `reviewed` 不是 `true` |
| `type-requirement` | 必要段落數不符類型的要求；`version` 類沒有 `old` 或舊版位置；`unanswerable` 類有必要段落 |
| `unknown-document` | 位置的 `doc` 不在 `[[documents]]` |
| `out-of-range` | `end` 超過文件的 `chars` |
| `split-mismatch` | `split` 與重算的結果不同：每個類型內依 `id` 順序（含退役）套用 dev、dev、test |
| `quota-exceeded` | 某個類型的總數、dev 或 test 超過配額（不含退役） |
| `quota-incomplete` | 只在 `--full-quota` 時檢查：未達配額 |
| `text-gap-limit` | `text_gap` 的題目超過 2 題 |
| `long-position`（警告） | 位置超過 1,000 字元 |
| `overlap-dev-test`（警告） | dev 題與 test 題的必要段落（含替代位置）重疊 |

### 位置（需要文字層）

| 代號 | 內容 |
|---|---|
| `text-layer-missing` | 取不到 `[[documents]]` 裡某份文件的文字層 |
| `text-layer-mismatch` | 文字層的文件 ID、字元數或 sha256 與 `[[documents]]` 不同 |
| `text-layer-pages` | 文字層的逐頁範圍沒有直接相接 |
| `page-required` | 有分頁的文件，位置沒有寫 `page` |
| `page-unexpected` | 沒有分頁的文件，位置卻寫了 `page` |
| `page-mismatch` | `page` 不存在，或與 `start` 所在的頁不同 |
| `cross-page` | 位置跨頁 |
| `blank-edge` | 位置的開頭或結尾是空白字元 |
| `check-mismatch` | `text[start:end]` 算出的 `check` 與檔案寫的不同 |

文字層不符（前三項）的文件，它的位置不再逐一檢查。

## 已知限制與實作時的取捨

- **`page` 必填只在有文字層時檢查。** 評測集沒有記錄文件有沒有分頁，只有文字層知道。
- **空白字元以 `str.isspace()` 為準。** `\x1c`–`\x1f` 也算空白，所以位置不能以文字層裡的 `\x1e` 開頭或結尾；`\x07`、`\x08` 不算。
- **退役的題目只檢查結構，並計入 split 樣式。** 類型的必要條件、配額、位置都不檢查，文件也可以不在 `[[documents]]`。
- **配額預設只檢查上限。** 評測集是分批標註的，未達配額不算錯；定版時用 `--full-quota`。
- **退役 test 題之後補題，dev 會超過配額。** 依 dev、dev、test 的樣式，新題是 dev，該類型的 dev 就比配額多 1 題，validator 會報 `quota-exceeded`。ADR-0001 沒有規定這種情況怎麼處理；裁決見 T12 的 Asana 評論（2026-11-13）：先維持報錯，實際遇到時再修訂 ADR-0001。
- **`old` 只要存在就要有 `answer`。** `old.evidence` 只有 `version` 類必填。
- **不檢查 `id` 是否連號、`[[documents]]` 是否有沒被引用的文件。** ADR-0001 沒有要求。
- **評分的門檻比較用精確分數。** 覆蓋率以 `Fraction` 計算，再與門檻比較，避免浮點誤差（例如 49/100 對 0.5）；輸出的覆蓋率才轉成浮點數。
- **跑 test 不會自動寫實驗紀錄。** ADR-0001 第 6 節要求把每次 test 執行記進實驗紀錄；目前只在 stderr 提醒，由人記錄。
- **固定 temperature 與 seed 不保證回答逐字相同。** 2026-11-20 用 Ollama、`qwen3:8b`、temperature 0、seed 0 對同樣 8 題連跑三次，回答逐字相同的題數是 3/8（第 1、2 次）與 7/8（第 2、3 次）；原因沒有查證。比較兩個系統時，以同一份輸出檔為準，不要假設重跑會得到同一份回答。
- **簡易生成的檢索結果是空的時，生成器收到的是閉卷 prompt。** `rules_lawyer.generation.prompt.build_messages` 在沒有段落時用閉卷的指示；檢索器回傳空結果的題目，`contexts` 是空的，可以從輸出看出來。
- **段落有多個範圍時，各範圍的原文以換行相接，算成一段。** `Context.start`、`end` 只在剛好一個範圍時填入。
- **`answer` 不檢查 `--out` 是否在 `data/` 底下。** 預設路徑在 `data/answers/`；自己指定路徑時要放在 `data/`。
