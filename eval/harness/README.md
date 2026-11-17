# eval/harness

評測框架。目前有評測集的格式定義、loader 與 validator（T12）；格式依 [ADR-0001](../../docs/adr/0001-eval-dataset-format.md)（schema 1）。

- 只用標準函式庫，不依賴 `rules_lawyer`。
- 不在 `src/` 的套件內，import 路徑是 `eval.harness`，要從 repo 根目錄執行。
- 本目錄的程式只讀 `eval/dataset/`，不寫入。測試一律用 `tests/eval_harness/` 的假資料。

| 檔案 | 內容 |
|---|---|
| `schema.py` | 列舉值、配額、資料類別；把 TOML 內容轉成物件並做結構檢查 |
| `validator.py` | 規則檢查與位置檢查 |
| `loader.py` | `load_dataset()` |
| `textlayer.py` | 文字層的介面（由呼叫端傳入）、`check` 的算法 |
| `cli.py` | 指令列工具 |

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
