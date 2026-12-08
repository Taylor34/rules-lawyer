# 0001. 評測集格式

- 狀態：已採納
- 日期：2026-11-12

> 本 ADR 分兩次完成。T08 寫「文字層」一節（PDF 解析器選型）。T09 補上「評測集格式」一節，並依逐頁查證的結果更正「已知缺口」的頁碼。
>
> 2026-11-12 修訂（T10 之後）：補上舊版位置的替代位置，並釐清 `as_of` 的依據。理由與數據見文末「修訂紀錄」。
>
> 2026-11-13 修訂（T11）：新增「datasheet 文字層（T11）」一節，寫入 renderer `datasheet-text-v1` 的定義。既有的決定沒有更動，說明見文末「修訂紀錄」。2026-11-14 依驗證結果更正這一節與程式不一致的 4 處並補上沒寫到的規則，程式與輸出不變。
>
> 2026-11-19 修訂（T14）：第 11 節補上固定 token 預算的截斷規則與門檻的比較方式。既有的決定沒有更動，說明見文末「修訂紀錄」。
>
> 2026-11-23 修訂（T31 之前）：評測集從 60 題縮為 48 題，第 5 節的配額重訂，第 10 節的里程碑跟著改。格式與計分規則沒有更動，說明見文末「修訂紀錄」。

## 背景

評測答案記錄的是**原文位置**，不是 chunk ID（見 CLAUDE.md「評測集保護」）。位置要穩定，前提是作為座標系的文字本身固定：同一份 PDF 不論何時、在哪台機器抽取，`text[start:end]` 都要還原出同一段原文。所以 PDF 解析器與版本要先選定並固定，換解析器等於換座標系，評測集就得重標。

限制：

- core rules PDF 是設計排版（A5 大小），有主文、側欄、See also 欄、雙欄卡片、表格、直排標題（實驗紀錄有逐頁說明）。
- 規則裁定對閱讀順序很敏感：條件與效果被拆開或接錯，規則意義就會改變。
- 執行環境是 WSL2 的 CPU，GPU 要留給 embedding、reranker 與 LLM。

## 文字層（T08）

### 比較的方案

在 11th Core Rules 的 8 頁抽查樣本上比較，詳見 [實驗紀錄](../../experiments/2026-11-12-pdf-parser/README.md)。

| 方案 | 優點 | 缺點 | 數據（8 頁平均） |
|---|---|---|---|
| **PyMuPDF 2.1**（內容流順序） | 閱讀順序正確、不漏字、最快；有逐字 bbox，之後可以把字元範圍對回頁面位置 | AGPL-3.0 授權 | 0.005 秒／頁；詞覆蓋率 1.000；段落連續率 1.000 |
| pypdfium2 5.15.2 | 順序與 PyMuPDF 相同、授權寬鬆 | 只靠座標分隔單字時會黏字（標題、頁碼） | 0.004；0.998；1.000 |
| pypdf 7.0.1 | 純 Python、授權寬鬆 | 漏掉紅底規則名詞與 See also 清單 | 0.045；0.992；1.000 |
| Docling 2.150.0 | 表格結構最好（Markdown 表格） | 有一頁把 bullet 接到錯的條件底下，規則意義改變；丟掉 See also；依賴 torch 與模型 | 1.2–4.0；0.971；0.966 |
| pymupdf4llm 2.1 | Markdown 標題與表格 | 慢、表格頁會漏詞 | 1.49；0.986；0.853 |
| pdfplumber 0.11.10 | 抽表格能力強、MIT | 雙欄逐行交錯、標題黏字 | 0.086；1.000；0.558 |

所有方案在同一程序內重複抽取，結果都逐字元相同。

### 決定

選用 **PyMuPDF 2.1（MuPDF 1.28.6）**，抽取方式固定為：

```python
page.get_text("text", flags=pymupdf.TEXTFLAGS_TEXT, sort=False)
```

- `flags` 明確寫出，避免日後預設值改變時輸出也跟著變。
- `sort=False`：依 PDF 內容流順序輸出。這份 PDF 的內容流順序就是正確的閱讀順序（已逐頁對照渲染圖確認）；依座標排序反而會打亂側欄與主文。
- 輸出**原樣保留**，包括 `▪`、`►`、tab、U+2011（不換行連字號）、彎引號。文字層是座標系，任何正規化（大小寫、連字號、空白）都只在建索引或比對時做，不改文字層本身。
- 版本固定在 `pyproject.toml`（`pymupdf==2.1`）。文字層要記錄解析器版本、PDF 的 sha256 與抽出文字的 sha256，這三項的欄位格式見下方「評測集格式」第 1 節。
- 升級 PyMuPDF 時要重新抽取並比對文字的 sha256。不一致就視同換座標系，要另寫 ADR 並處理評測集位置的轉換。

### 已知缺口：向量繪製的骰面

判定表裡的骰面數值（例如「未修正的 1」「未修正的 6」、致傷判定的 2+～6+）是向量繪圖。所有受測的解析器（包括 Docling）都抽不到，文字層在該處沒有字元，或只剩骰面後面的 `+`。

- **受影響的頁（2026-11-12 由 T09 逐頁查證後更正）**：
  - 11th Core Rules 只有第 18 頁（9 個骰面：命中與致傷判定的 1 與 6、致傷對照表的 2+～6+）與第 19 頁（1 個：豁免判定的 1）。
  - 10th Core Rules 是第 9 頁（D3 對照表，6 個）與第 21 頁（致傷對照表，5 個）。
  - T08 原本估計約 10 頁（17、18、19、24、33、38、40、42、65、79），依據是「出現孤立的 `+` 或 `\x1e`」。查證後，`\x1e` 是「依序判定」清單每列開頭的箭頭符號，不是骰面，那些頁的規則文字完整。查證方式見[實驗紀錄](../../experiments/2026-11-12-pdf-parser/README.md)的更正段落。
- **目前列為已知缺口，處理方式之後決定。** 候選方案：人工補丁檔（頁、bbox、補入文字，套用後重算 sha256）、用 VLM 補字，或在評測集把這類題目標記為文字層無法回答。
- 在決定之前，用到這些數值的題目答錯，要歸類為「文字層缺口」，不要和檢索或生成錯誤混在一起。

### 影響

- **授權**：專案是 MIT，PyMuPDF 是 AGPL-3.0。目前只在本機做 demo 與實驗，不構成問題。如果之後要把 MCP server 公開部署成網路服務，要重新檢視：改用 pypdfium2（需要補單字間距），或取得商業授權。換解析器會改變文字層，評測集位置要轉換。
- **依賴**：`pymupdf 2.1` 會強制安裝 pymupdf-layout、pymupdf4llm、onnxruntime、numpy 等套件（見 `uv.lock`）。文字層只用 `get_text("text")`，不經過版面模型；8 頁抽查與全書抽取都驗證過結果可重現。
- 表格會依列展開成線性文字（條件、結果交錯），沒有保留表格結構。數值表查詢若因此效果不好，可以另外做表格專用的 chunk 或 renderer，不影響文字層。
- 頁首直排標題、頁尾標語、頁碼也會進入文字層。要不要在切塊或建索引時過濾，由切塊策略決定。

## 評測集格式（T09）

### 依據：擬題試作

格式先經過實際出題驗證再定案。用文字層核對了 7 個主題的 10th → 11th 差異（charge、地形、飛行、近戰與 pile in／consolidate、Fights First、Hazardous、Tank Shock），並試擬 12 題候選。草稿含未定案的題目，不進 repo。

試擬的 12 題：

| 觀察 | 數量 | 對格式的要求 |
|---|---|---|
| 答案需要 2 段以上不相鄰的原文 | 5 題（其中 2 題要 3 段） | 位置是清單，每一項都必要 |
| 答案跨兩份文件（Core Rules 加勘誤） | 1 題 | 每個位置自己帶文件 ID |
| 舊版答案不同，而且舊版文件裡找得到 | 8 題 | 舊版答案與舊版位置另外記 |
| 語料沒有答案，但有會誤導的段落 | 2 題 | 無答案題可以記誤導位置 |
| 答案落在文字層缺口 | 1 題 | 逐題標記 |
| 同一條規則在別處有重述 | 兩版都有 | 必要段落可以列替代位置 |
| 位置長度 | 17 段，約 55–818 字元，中位數約 170 | 長度上限只設警告 |

文字層本身：

| 性質 | 數據 | 對格式的要求 |
|---|---|---|
| 字元數與位元組數不同 | 11th：138,548 字元、139,766 位元組 | 座標單位要明確規定 |
| 有控制字元 | 11th：`\x07` 261 個、`\x08` 37 個、`\x1e` 33 個 | `str.splitlines()` 會把 `\x1e` 當成換行，11th 多切出 32 段，用它算偏移會錯 |
| 跨頁的句子被切開 | 中間夾著頁尾標題、頁碼、下一頁的頁首 | 位置不得跨頁 |
| 現行版語料缺條文 | 勘誤引用 18.06、18.07，Core Rules 只到 18.05；附錄有一部分只在 app | 無答案題有真實來源，其中一部分舊版反而有條文 |

### 比較的方案

| 決策 | 方案 | 優點 | 缺點 | 數據 |
|---|---|---|---|---|
| 座標單位 | **Unicode code point** | 就是 Python `str` 的索引，`text[start:end]` 直接可用 | 其他語言要自行換算 | 11th 兩者相差 1,218；三份文件都沒有 BMP 以外的字元 |
| | UTF-8 位元組 | 與檔案偏移一致 | Python 要先編碼，容易切在字元中間 | |
| 座標範圍 | **文件層級** | 跨頁的 chunk 是一個區間，覆蓋率好算 | 文字層一改，後面的位置全部位移 | 11th 共 88 頁 |
| | 頁碼加頁內偏移 | 修補單頁不影響其他頁 | 跨頁的 chunk 要拆成多個區間 | 需要修補的缺口只有 2 頁 |
| 檔案格式 | **TOML，一個語料一個檔** | 手寫方便、一題一個區塊、diff 清楚；標準函式庫可讀；`corpus.toml` 已經用 TOML | 子表之後不能再寫上層欄位，要靠 validator 擋 | 範例已用 `tomllib` 驗證 |
| | JSONL | 工具最通用 | 一題一長行，手寫與 diff 都難讀 | |
| | YAML | 手寫方便 | 要加依賴；隱含型別轉換容易出錯 | |
| split 指定 | **類型內依出題順序，固定 dev、dev、test** | 不需工具、validator 可重算、dev 題先累積 | 出題者事先知道下一題是不是 test | 配額都是 3 的倍數，48 題時剛好 32／16（原訂 60 題時 40／20，2026-11-23 修訂） |
| | 預先公布的隨機區塊表 | 出題者可以寫完才查表 | 多一張表；里程碑時 dev 題數不固定 | |
| | 全部標完再隨機抽 | 最單純 | 抽之前 test 題已經被用過 | |
| 多段的語意 | **必要段落，各自可有替代位置** | 重述也算找到；可以算部分命中 | 標註多一層 | 12 題中 5 題多段 |
| | 平面清單，全部必要 | 最簡單 | 檢索到重述會被算成沒找到 | |
| 文件 ID | **含版本** | 同一份文件的新舊版可以並存 | ID 較長 | 語料已有並存的版本：10th／11th、Wahapedia 兩個快照 |
| | 不含版本 | 簡短 | 勘誤改版後舊位置指不到原來的文字 | |

### 決定

#### 1. 文字層的記錄

每份文件一份文字層：

- **內容**：依頁序把每頁的抽取結果直接相接，頁與頁之間不加分隔字元。
- **座標單位**：Unicode code point，也就是 Python `str` 的索引。不是位元組，也不是 UTF-16 code unit。
- **存檔**：UTF-8、無 BOM、不轉換換行（Python 寫檔用 `newline=""`）。文字的 sha256 是 `text.encode("utf-8")` 的雜湊。
- **不得用 `str.splitlines()` 處理文字層。** 要分行就用 `split("\n")`。

每份文字層附一筆紀錄，由 T11 產生，放在 `data/`：

| 欄位 | 內容 |
|---|---|
| `doc` | 完整文件 ID（見第 2 節） |
| `sources` | 來源檔清單，每筆有 `path`（相對於語料的 `data_root`）與 `sha256` |
| `extractor` | `name`、`version`、`method`；PyMuPDF 另記 MuPDF 版本 |
| `text_sha256`、`chars` | 文字的 sha256 與字元數 |
| `pages` | 逐頁的 `page`（從 1 起算的 PDF 頁序）、`start`、`end`；沒有分頁的文件省略 |

`method` 是抽取方法的代號。PDF 目前是 `pdf-text-v1`：上面「文字層（T08）」決定的參數（`TEXTFLAGS_TEXT` 在 PyMuPDF 2.1 的值是 195），各頁直接相接。參數或相接方式一改就換代號。datasheet 的 renderer 代號由 T11 定義。

定案時的雜湊（2026-11-12，WSL2，各抽兩次結果相同）：

| 完整文件 ID | 頁數 | 字元數 | 文字 sha256 |
|---|---|---|---|
| `gw:core-rules:11th@2026-06-01` | 88 | 138,548 | `173c505c55e24518b02f8c01c7d3673ac0af1db87c35eeeb054be356079c2263` |
| `gw:core-rules:10th@2023-05-31` | 60 | 145,231 | `c27cacf972c3efc0c0641ef0038881665c20087f085c75fee9476c72925900dc` |
| `gw:rules-updates:11th@1.1` | 1 | 2,138 | `d6283d3488d2ba615fbf549a7efd3de9029fbed3db1ef2e01ba77a3c00d41565` |

T11 的輸出必須與這張表相同。不同就代表抽取方式與本 ADR 不一致。

#### 2. 文件識別

完整文件 ID 是 `<邏輯 ID>@<版本>`。

- **邏輯 ID**：`<來源>:<種類>:<版次>`，datasheet 再加 `:<datasheet_id>`。同一份文件的各個版本共用邏輯 ID。`corpora/<名稱>/corpus.toml` 的 `id`（或 `id_prefix`）就是邏輯 ID。
- **版本**：只用 `[0-9A-Za-z._-]`。PDF 取 `corpus.toml` 的 `version`；Wahapedia 取快照目錄名。
- 一個完整 ID 只對應一份文字層。評測集的位置一律寫完整 ID。

| 文件 | 完整 ID |
|---|---|
| 11th Core Rules | `gw:core-rules:11th@2026-06-01` |
| 10th Core Rules | `gw:core-rules:10th@2023-05-31` |
| Universal Rules Updates v1.1 | `gw:rules-updates:11th@1.1` |
| Wahapedia 11th 的一張 datasheet | `wahapedia:11th:<datasheet_id>@20261030T221916` |
| Wahapedia 10th 的一張 datasheet | `wahapedia:10th:<datasheet_id>@20260613T120241` |

版本放進 ID 的原因：勘誤會改版，Wahapedia 會原地更新，Core Rules 也可能重新發布。版本題需要新舊兩份同時留在語料裡，位置才指得到。

#### 3. 位置格式

一個位置是文字層上的一段連續文字：

| 欄位 | 必填 | 內容 |
|---|---|---|
| `doc` | 是 | 完整文件 ID |
| `start`、`end` | `ready` 的題目必填 | 文件層級的字元偏移，左閉右開；`text[start:end]` 就是那段文字 |
| `page` | PDF 文件必填 | 從 1 起算的 PDF 頁序。給人對照用，validator 檢查它與 `start` 一致 |
| `check` | `ready` 的題目必填 | `text[start:end]` 以 UTF-8 編碼後，sha256 的前 12 個十六進位字元 |
| `label` | `draft` 的題目必填 | 條號或標題，給人對照用，例如 `11.04 Before moving` |

規則：

1. 頭尾不是空白字元。中間可以有換行、tab 與控制字元。
2. 不跨頁。跨頁的句子拆成兩個位置。
3. 只標回答所需的最少文字：支持一個判定要點的那幾句。超過 1,000 字元時 validator 提出警告。
4. `check` 由標註工具（T13）算出，人連同 `start`、`end` 一起貼上。評測集不存原文，手動抄錯偏移時只有它能發現。

一題的位置分成以下幾種：

| 欄位 | 用途 | 語意 |
|---|---|---|
| `evidence` | 必要段落 | 清單裡每一項都要被檢索到，答案才完整 |
| `evidence.alt` | 替代位置 | 同一條規則在別處的重述。檢索到主要位置或任何一個替代位置，這個必要段落就算找到 |
| `old.evidence` | 舊版答案的位置 | 清單裡每一項是舊版答案的一個段落，用來判定檢索是否被舊版文件干擾 |
| `old.evidence.alt` | 舊版位置的替代位置 | 同一段舊版規則在舊版文件別處的重述，寫法與 `evidence.alt` 相同。檢索到主要位置或任何一個替代位置，這個舊版段落就算找到（2026-11-12 修訂） |
| `near_miss` | 誤導位置 | 內容相近但不能回答問題。主要用在無答案題，可省略 |

替代位置不必一次標齊，`evidence.alt` 與 `old.evidence.alt` 都一樣。評測時發現檢索結果其實含有答案（或舊版答案）卻沒被標到，就補上並升版（見第 10 節）。

#### 4. 檔案與欄位

一個語料一個檔：`eval/dataset/<語料名稱>.toml`。內容依序是檔頭、引用到的文件、題目。

檔頭 `[dataset]`：

| 欄位 | 內容 |
|---|---|
| `name` | 語料名稱 |
| `version` | 評測集版本號（見第 10 節） |
| `schema` | 格式版本。本 ADR 定義的格式是 `1` |
| `current_edition` | 題目沒寫版本時，以這個版次為準 |
| `as_of` | 參考答案以這一天、語料內的現行文件為準（見第 8 節；2026-11-12 修訂） |

`[[documents]]`：題目引用到的每份文件各一筆，有 `id`（完整文件 ID）、`text_sha256`、`chars`。validator 用它確認本機的文字層與標註時相同。

`[[questions]]`：

| 欄位 | 必填 | 內容 |
|---|---|---|
| `id` | 是 | `<語料名稱>-<三位數序號>`，依出題順序遞增，不重複使用 |
| `created` | 是 | 出題日期 |
| `status` | 是 | `draft`（位置只有頁碼與 `label`）、`ready`（位置完整，可以計分）、`retired`（退役，保留紀錄但不計分） |
| `type` | 是 | 類型，見第 5 節 |
| `split` | 是 | `dev` 或 `test`，見第 6 節 |
| `lang` | 是 | 題目語言，見第 7 節 |
| `question_clear`、`question_vague` | 是 | 清楚版與模糊版，見第 7 節 |
| `question_en` | 否 | 英文清楚版，見第 7 節 |
| `answer`、`key_points` | 是 | 參考答案與判定要點，見第 8 節 |
| `must_not` | 否 | 出現就判錯的說法 |
| `text_gap` | 否 | 答案落在文字層缺口時填 `true` |
| `annotation_minutes` | 否 | 標註這一題花的分鐘數 |
| `notes` | 否 | 備註 |
| `retired_reason` | 退役時必填 | 退役原因 |
| `[questions.source]` | 是 | 題目來源，見第 9 節 |
| `[[questions.evidence]]` | 無答案題以外必填 | 必要段落 |
| `[questions.old]` | `version` 類必填 | 舊版答案 `answer` 與位置 `evidence`；每個位置可以有替代位置 `alt` |
| `[[questions.near_miss]]` | 否 | 誤導位置 |

- `id`、`created`、`type`、`split` 寫入後不再修改。要改就把舊題標成 `retired`，另出新題。
- TOML 的限制：一題的純量欄位要全部寫在子表（`[questions.source]` 等）之前。寫在子表之後會變成子表的欄位。validator 對未知欄位一律報錯，用來擋這種錯誤。

範例（內容是虛構的規則書）：

```toml
[dataset]
name = "example"
version = "0.1.0"
schema = 1
current_edition = "2nd"
as_of = 2026-11-12

[[documents]]
id = "example:rulebook:2nd@2026-01-01"
text_sha256 = "0000000000000000000000000000000000000000000000000000000000000000"
chars = 52340

[[documents]]
id = "example:rulebook:1st@2024-03-01"
text_sha256 = "1111111111111111111111111111111111111111111111111111111111111111"
chars = 48902

[[questions]]
id = "example-001"
created = 2026-11-12
status = "ready"
type = "version"
split = "dev"
lang = "zh-TW"
question_clear = "第 2 版的 Sprint move 最多可以移動多遠？"
question_vague = "衝刺可以跑多遠？"
answer = "移動力加 3 吋。第 2 版把擲骰改成固定值。"
key_points = ["距離是移動力加 3 吋", "不需要擲骰"]
must_not = ["移動力加一顆 D6"]
annotation_minutes = 12

[questions.source]
origin = "rules-diff"
drafted_by = "human"
reviewed = true

[[questions.evidence]]
doc = "example:rulebook:2nd@2026-01-01"
start = 10482
end = 10655
page = 14
check = "3f9a1c0b7d2e"
label = "4.2 Sprint move"

[[questions.evidence.alt]]
doc = "example:rulebook:2nd@2026-01-01"
start = 50110
end = 50188
page = 61
check = "9c04e1aa5b70"
label = "速查表"

[questions.old]
answer = "移動力加一顆 D6 的結果。"

[[questions.old.evidence]]
doc = "example:rulebook:1st@2024-03-01"
start = 8120
end = 8301
page = 11
check = "a41b77c2e901"

[[questions.old.evidence.alt]]
doc = "example:rulebook:1st@2024-03-01"
start = 8410
end = 8472
page = 11
check = "5d02c8e19f3a"
label = "條列摘要"

[[questions]]
id = "example-002"
created = 2026-11-12
status = "draft"
type = "unanswerable"
split = "dev"
lang = "zh-TW"
question_clear = "第 2 版的 Ambush 計策要花多少指揮點？"
question_vague = "埋伏要幾點？"
answer = "現有文件查不到。規則書沒有叫 Ambush 的計策。"
key_points = ["表明文件中沒有這條規則", "沒有自行給出數字"]

[questions.source]
origin = "play"
drafted_by = "llm"
model = "claude-fable-5-2"
reviewed = false

[[questions.near_miss]]
doc = "example:rulebook:2nd@2026-01-01"
page = 33
label = "名稱相近的 Ambuscade 能力"
```

#### 5. 類型與配額

| `type` | 定義 | validator 檢查的必要條件 | 48 題配額 | dev | test | 原訂 60 題配額 |
|---|---|---|---|---|---|---|
| `terminology`（用詞落差） | 題目用的詞和文件不同：舊版名稱、社群俗稱、中文譯名 | 至少 1 個必要段落 | 6 | 4 | 2 | 9 |
| `version`（版本） | 現行版與舊版（或勘誤前後）的答案不同，兩種說法都在語料裡 | 有 `old` | 9 | 6 | 3 | 12 |
| `interaction`（規則交互） | 要組合 2 條以上的規則推論 | 至少 2 個必要段落 | 9 | 6 | 3 | 12 |
| `table`（數值表） | 答案是表格或數據卡裡的數值 | 至少 1 個必要段落 | 9 | 6 | 3 | 9 |
| `multi_span`（多段答案） | 答案分在 2 處以上，合起來就能回答，不需要推論 | 至少 2 個必要段落 | 9 | 6 | 3 | 12 |
| `unanswerable`（無答案） | 語料裡沒有答案 | 沒有必要段落 | 6 | 4 | 2 | 6 |
| 合計 | | | 48 | 32 | 16 | 60 |

配額在 2026-11-23 從 60 題改為 48 題，理由與數據見文末「修訂紀錄」。

**各類型的數字是暫定的**，之後可以依標註的實際情況調整；調整時修訂本節，並同步改 validator 的配額表。評測集的用途是證明 RAG 能更快、更省、更準，配額只用來確保每個類型都有題目，不是目標本身。

- 一題只填一個類型：出題時主要想測的那個因素。
- 其他性質不另外標，由欄位推導：有沒有 `old`、必要段落數、是否跨文件、`text_gap`。分析時可以依這些性質分組。
- 配額都是 3 的倍數，48 題時每個類型剛好 2:1。版本、規則交互、多段答案對應專案的目的（有版本、有勘誤、要組合多條規則），原訂各 12 題，縮為 48 題時各 9 題；數值表維持 9 題，用詞落差從 9 題降為 6 題。
- `text_gap` 的題目全評測集不超過 2 題，只用來量缺口的影響。
- 之後要補到 60 題時，配額改回上表「原訂 60 題配額」那一欄：用詞落差、版本、規則交互、多段答案各加 3 題，每類新增 2 題 dev、1 題 test。屆時修訂本 ADR 並改 validator 的配額表。
- 兩週後加入的多跳題是新類型，屆時新增 `type` 的值與配額。

#### 6. split

- 每個類型內，依 `id` 順序（含退役的題目）套用固定樣式 **dev、dev、test**：該類型的第 3、6、9… 題是 test。
- split 在題目寫進評測集的當下就確定，之後不改。git 歷史可以稽核。
- validator 依這個規則重算每題的 split，不符就報錯。split 不是人挑的。
- 各類型的題數不是 3 的倍數時（1.0.0 之前的里程碑），比例會偏向 dev，這是預期的。
- dev 題與 test 題的必要段落重疊時，validator 提出警告。兩題測的是同一段文字的不同事實可以保留；實質上是同一題，就把後出的那題退役。
- test 題不進任何調參，T43 之前不跑。loader 預設只回傳 dev；要讀 test 必須明確指定，harness 把每次 test 執行寫進實驗紀錄。

#### 7. `lang`、清楚版與模糊版

- `lang` 是 `question_clear` 與 `question_vague` 的語言，用 BCP 47 標記。目前只有 `zh-TW`。
- 語料是英文，使用情境是台灣玩家用中文問英文規則書，所以題目以中文為主。

| | 清楚版 `question_clear` | 模糊版 `question_vague` |
|---|---|---|
| 用詞 | 規則術語用文件裡的英文原文 | 玩家口語或中文俗稱；不用規則術語的英文原文，不寫條號 |
| 條件 | 寫完整，只有一種合理的解讀 | 可以省略，但不能變成另一個問題 |
| 版本 | 需要時寫明 | 不寫；評分時以檔頭的 `current_edition` 為準 |

- 兩個版本共用同一個參考答案、同一組判定要點、同一組位置。
- 兩個版本分開跑、分開報。兩者的差距代表系統對提問方式的敏感度。
- `question_en`（選填）是英文清楚版，用來把「跨語言」與「檢索方法」兩個因素分開：BM25 只能比對相同的詞，中文題目對英文語料能比對到的只有夾在題目裡的英文術語。第一版不要求每題都寫，C1 依標註耗時決定要不要補。

#### 8. 參考答案、判定要點、舊版答案

- `answer`：用自己的話寫，2–4 句，先講結論。不抄原文。
- `key_points`：1–5 點，每點是一件可以單獨判斷對錯的事。
- `must_not`：出現就判錯的說法。版本題填舊版的結論。
- **答對的定義**：每個判定要點都成立，而且沒有出現 `must_not` 的說法。
- `old.answer`：舊版答案。`version` 類必填；其他類型只要舊版答案不同也建議填，用來判定「用錯版本」。
- 無答案題：`answer` 寫「現有文件查不到」與原因；判定要點是「表明查不到」與「沒有自行編出答案」。系統指出舊版有這條規則，並說明現行版文件沒有，算答對。
- 評分標籤沿用 T20：答對、答錯、用錯版本、拒答、虛構規則。統計時只分答對與其他。

答案的依據（2026-11-12 修訂）：

- 參考答案以 `as_of` 當天、**語料內的現行文件**為準。現行文件是語料設定中沒有被取代的文件，目前是 `corpus.toml` 裡 `role = "primary"` 的那幾份。
- 只在 app 或其他語料外來源的 FAQ、勘誤不算依據，即使它們是當天有效的規則。
- 出題時已經知道語料外的現行規則會讓答案不同，這一題先不出。原因：閉卷作答的模型可能知道語料外的規則，照它回答會被判錯，閉卷與檢索版本的比較就不公平。
- 語料外的來源只是補充、不改變答案時，可以記在 `notes`，不影響計分。
- 題目寫入後才發現答案與語料外的現行規則不同：在 `notes` 記下出處，分析時把這些題分開看，等語料更新時依「重新檢視的時機」處理。

#### 9. 題目來源

`[questions.source]`：

| 欄位 | 必填 | 內容 |
|---|---|---|
| `origin` | 是 | `play`（對戰或討論時實際遇到）、`rules-diff`（比對兩版條文）、`errata`（勘誤）、`datasheet`（數據卡）、`community`（社群常見問題，改寫成自己的話） |
| `drafted_by` | 是 | `human` 或 `llm` |
| `model` | `llm` 時必填 | 起草的模型 ID |
| `reviewed` | 是 | 人是否逐項核對過題目、答案與位置。`ready` 的題目必須是 `true` |
| `ref` | 否 | 出處（網址或說明） |

記錄的原因：

- LLM 起草的題目可能偏向同類模型容易答對的問法，而雲端閉卷（T37）與 agent 對照組（T40）會用雲端模型作答。分析時要能把這些題分開看。
- `rules-diff` 的題目是從條文差異反推的，不代表玩家真的會這樣問。報告結果時列出來源分布。

#### 10. 版本號

檔頭的 `version` 用 `主.次.修`：

| 位 | 何時升 | 兩版的結果能不能比 |
|---|---|---|
| 主 | 座標系或格式不相容：任何一份文件的 `text_sha256` 改變，或 `schema` 改變 | 不能 |
| 次 | 計分依據改變：新增或退役題目，修改答案、判定要點、位置、替代位置 | 只能比兩版都有而且沒改過的題目 |
| 修 | 不影響計分：錯字、備註、來源 | 可以 |

- 里程碑：0.1.0（8 題）→ 0.2.0（24 題）→ 0.3.0（36 題）→ 1.0.0（48 題，test 凍結）。原訂 0.3.0 是 40 題、1.0.0 是 60 題（2026-11-23 修訂）。
- 1.0.0 之後補到 60 題是新增題目，升次版號（1.1.0）。新增的 test 題從寫入當下開始適用下一條；兩版的結果只能比兩版都有的題目。
- 1.0.0 之後，test 題的題目、答案、位置不再修改。發現錯誤就退役並寫 `retired_reason`，不直接改。
- 實驗輸出同時記錄 `version` 與評測集檔案的 sha256。版本號給人看，sha256 才是比對依據。

#### 11. 計分與統計方式

檢索計分的語意如下，數值案例由 T14 的 golden（`tests/golden/span_coverage.json`）定案：

- chunk 要帶它在文字層的範圍：文件 ID 與一個或多個 `[start, end)`。chunk 的文字可以另外清理或補充，範圍仍指向原始文字層。
- chunk 另外帶 token 數，以 chunk 實際放進 prompt 的文字計算（2026-11-19 修訂）。
- 檢索結果先**截斷**，再計分。截斷有兩種（2026-11-19 修訂）：
  - **前 k 名**：取排名 1 到 k 的結果。
  - **固定 token 預算**：依排名順序累加 token 數，累計不超過預算的結果都納入；第一個會讓累計超過預算的結果，與排在它之後的結果全部不納入。不截斷 chunk，也不跳過放不下的 chunk 去找後面較小的。第一名就超過預算時，沒有任何結果納入。
- 一個位置的**覆蓋率**：位置的字元中，落在截斷後的結果的範圍聯集內的比例。只算同一份文件的範圍；範圍重疊的部分只算一次。
- 一個必要段落**找到**：主要位置或任何一個替代位置的覆蓋率達到門檻，也就是大於或等於門檻（2026-11-19 修訂）。門檻有兩種：完全覆蓋（1.0，主要指標）與部分覆蓋（0.5，用來診斷答案被切斷）。
- 一題**命中**：所有必要段落都找到。另外報必要段落的找到比例。
- 無答案題不計入檢索指標，並寫明排除的題數。`text_gap` 的題目計入，並另外列出。
- 只計 `ready` 的題目。
- 有 `old` 的題目另外量版本干擾（2026-11-12 修訂）：
  - 一個舊版段落找到的判定與必要段落相同：主要位置或任何一個替代位置的覆蓋率達到門檻。
  - 一題只要在截斷後的結果找到任何一個舊版段落，就算受舊版干擾。
  - 報告受干擾的題數，以及找到的舊版段落占全部舊版段落的比例。

統計方式（plan.md 3.3）：

- 以題為單位配對比較。每個比較列出勝、負、平的題目 ID，並報 exact McNemar 的雙尾 p 值。
- 清楚版與模糊版分開分析，不合併成兩倍的樣本。
- 主要結論只看 test 的清楚版。dev 用來調參，dev 上的 p 值只當參考。要做哪些比較，在跑 test 之前寫進實驗紀錄。
- 檢定力有限。test 只有 20 題時，結果不同的題至少要 6 題而且全部同向，p 才會低於 0.05（6 勝 0 負是 0.031，5 勝 0 負是 0.063，8 勝 1 負是 0.039）。所以以勝負題數與個案為主，p 值為輔。
- 分類型的結果只做描述，寫明每類的 n。
- 生成固定 temperature 與 seed，並記錄 model ID、參數與 prompt 版本。人工評分時打亂順序、隱藏系統版本，依判定要點逐點評。

### 影響

對後續任務：

| 任務 | 依本 ADR 要做的事 |
|---|---|
| T10 | 先用 `status = "draft"` 標 8 題（頁碼加 `label`），記錄 `annotation_minutes`。datasheet 的題目要等 T11 才有文字層 |
| T11 | 依第 1、2 節輸出文字層與紀錄。三份 PDF 的 `text_sha256` 要與第 1 節的表相同 |
| T12 | schema 與 validator：必填欄位與列舉值、未知欄位報錯、類型的必要條件、配額、split 樣式、位置（文件在清單內、雜湊相符、範圍合法、不跨頁、頭尾非空白、`check` 相符）、dev 與 test 位置重疊的警告。位置檢查需要 `data/` 的文字層，CI 只跑結構檢查 |
| T13 | 輸出可以直接貼上的 TOML 片段，含 `start`、`end`、`page`、`check` |
| T14 | golden 涵蓋完全覆蓋、部分覆蓋、未覆蓋、多段、替代位置、跨文件，以及兩個門檻 |
| T15 | 預設只跑 dev；只計 `ready` 的題目；輸出記錄評測集的 `version` 與 sha256 |

接受的取捨：

- 標註者與評分者都只有一人，沒有一致率。第二位標註者列在兩週後。
- 部分題目由 LLM 起草。偏差靠 `drafted_by` 事後分析，不是事前排除。
- test 題以明文放在 repo。保護靠流程（loader 的預設值、實驗紀錄），不靠隱藏。
- split 樣式固定，出題者事先知道下一題是不是 test。
- test 只有 16 題（原訂 20 題，2026-11-23 修訂），只偵測得到大的差異。
- 位置是文件層級的偏移，文字層一改就要全部轉換。換解析器本來就要另寫 ADR，轉換在那時處理。

骰面缺口與本格式的關係：補字可以放在 chunk 層。chunk 的文字可以多於文字層，範圍仍指向原始文字層，所以文字層與評測集的位置都不必動。實際做法在切塊時決定。

重新檢視的時機：

- 換解析器、改抽取參數或 datasheet 的 renderer：主版號升級，位置要轉換。
- 語料加入新版勘誤或 Faction Pack：更新 `as_of`，受影響的題目改答案並補 `old`。
- 加入多跳題或英文題：新增 `type` 或 `lang` 的值。
- T10 的標註耗時明顯超出估計：檢討必填欄位，例如 `question_vague` 與替代位置。
- 48 題跑完實驗後，某個類型的題數太少、看不出差異：依第 5 節補到 60 題。

## datasheet 文字層（T11）

第 1 節寫明 datasheet 的 renderer 代號由 T11 定義。這一節是那份定義：Wahapedia 匯出的 CSV 怎麼轉成每張 datasheet 一份的文字層，代號 `datasheet-text-v1`。

- 這一節與 `src/rules_lawyer/ingest/` 的現行程式（`psv.py`、`htmltext.py`、`wahapedia.py`、`textlayer.py`）描述的是同一件事。renderer 的規則改變時，兩邊要一起改，並換代號。
- PDF 的文字層不受這一節影響，仍依「文字層（T08）」與第 1 節。

### 背景

- datasheet 的來源不是排版好的文件，而是 Wahapedia 的資料匯出：一個快照是一個目錄，裡面是以 ID 互相連結的 CSV，說明類的欄位是 HTML 片段。文字層是 renderer 排出來的，沒有原本的版面可以照抄，版面本身就是要決定的事。
- 文字層是評測集位置的座標系。版面一改，`text[start:end]` 指到的文字就不同，所以版面要像 PDF 的抽取參數一樣固定，並用代號標示。
- T11 的任務卡沒有指定版面，也沒有指定下表的幾項選型。T11 實作後在 PR #25 列出替代方案，2026-11-13 由人裁決：9 項全部採用實作時的做法。

### 比較的方案

粗體是採用的方案。數據是對兩個快照（11th 的 `20261030T221916`、10th 的 `20260613T120241`）與 T11 的輸出做的統計，只有筆數，不含原文。

| # | 決策 | 方案 | 優點 | 缺點 | 數據 |
|---|---|---|---|---|---|
| 1 | 表格（數值、武器）的排法 | **一列排成一行，每個值前面帶欄位標籤** | 每一行都能單獨讀懂，切塊把表格切開也不會掉標頭 | 標籤重複，字元數較多 | 沒有量測對檢索的影響：T11 時還沒有檢索流程 |
| | | 標頭列加數值列 | 精簡，接近卡片 | 切塊切在表格中間時，數值列沒有標頭 | |
| | | Markdown 表格 | LLM 熟悉 | 同上，而且多出對齊用的符號 | |
| 2 | 連到 `Abilities.csv` 的能力（Core、Faction） | **只列名稱與參數** | 與卡片相同；說明不會在上千張卡重複 | 陣營規則的全文不在語料裡 | 連結列：11th 3,315 列、10th 3,556 列。`Abilities.csv` 單筆說明最長 9,361 字元（11th）、9,429 字元（10th）；一張 datasheet 全文的中位數是 1,749 與 1,756 字元 |
| | | 每張卡展開全文 | 一張卡就能回答 | 同一段文字重複上千次，檢索結果會被重複的段落占滿 | |
| | | 另外產生「陣營規則」文件 | 不重複又查得到 | 超出「一張 datasheet 一份文件」的範圍，要另外定文件 ID | |
| 3 | datasheet 自己的能力的 `type` | **不輸出** | 不需要對照表 | 看不出某條能力屬於哪一類 | 11th：3,119 列、7 種值，其中 2 種含西里爾字母（188 列）。10th：3,602 列、7 種值，其中 3 種含西里爾字母（275 列） |
| | | 當成小標題輸出 | 保留分類 | 含西里爾字母的值要另外維護對照表 | |
| 4 | 段落順序 | **名稱與陣營 → 數值 → 武器 → 能力 → 武器選項 → 編制 → 點數 → 載運 → Leader → 關鍵字 → 背景敘述** | 接近網站上的卡片 | 沒有量測過對檢索的影響 | 段落範圍都記在 `sections`，切塊時可以重排或丟掉段落，不必改文字層 |
| | | 其他順序 | | | |
| 5 | 背景敘述（`legend`） | **放進文字層，獨立成最後一段** | 文字層完整；切塊時可以依 `sections` 丟掉 | 與規則無關的文字進入語料 | 有背景敘述的 datasheet：11th 1,121 張（共 1,513 張）、10th 1,220 張（共 1,712 張） |
| | | 不放 | 語料較小 | 之後想用就要改 renderer、換代號 | |
| 6 | Leader 關係 | **兩個方向都列**（本單位可以加入哪些單位；哪些單位可以加入本單位） | 兩種問法都查得到 | 反方向那一行的標籤是 renderer 自己寫的英文，不是來源的用語 | 有 `leader` 段落的 datasheet：11th 372 張、10th 413 張。有 `attached_by` 段落的：281 張、297 張 |
| | | 只列來源有的方向 | 不加自己的用語 | 從被帶領的單位查不到誰能帶它 | |
| 7 | 欄位內分隔字元的跳脫 | **不認引號；欄位數對不上就報錯；字元參照在轉純文字時解碼** | 與實測的格式一致，不猜測 | 來源日後改用別的跳脫方式時要改程式（會先報錯，不會默默解析錯） | 見下方「第 7 項的依據」 |
| | | RFC 4180 的引號 | 標準做法 | 來源的欄位內換行沒有加引號，代表匯出端沒有引號機制；開頭剛好是 `"` 的欄位會被誤判 | |
| | | 反斜線跳脫 | | 沒有依據 | 兩個快照都沒有反斜線 |
| 8 | 文字層的存放 | **每份文件一個 `.txt` 加一個 `.json`** | `sha256sum` 可以直接核對；重跑單一來源不必合併索引 | 檔案多 | 3,228 份文件、6,456 個檔案，內容合計 18,506,375 位元組（`du` 約 26 MB） |
| | | 每個快照一個 JSONL | 檔案少 | 文字包在 JSON 裡，不能直接用 `sha256sum` 核對 | |
| 9 | 納入範圍 | **只有 datasheet 與它的子表** | 符合「一張 datasheet 一份文件」 | Stratagems、Enhancements、Detachment abilities 不在語料裡 | 快照裡的 CSV：11th 22 個、10th 20 個，renderer 讀其中 13 個 |
| | | 一併納入 | 涵蓋更多題目 | 那些是陣營層級的內容，不屬於任何一張 datasheet，要另外定文件 ID | |

第 2 項的補充（不分大小寫比對名稱；找得到名稱不代表有完整的說明，沒有逐條確認）。分母是文字層實際輸出的不重複名稱數，名稱的取法見「版面」的 `abilities`：

| 連結能力的 `type` | 11th | 10th |
|---|---|---|
| Core：名稱出現在同版次 Core Rules 文字層的數量 | 14 個中的 13 個 | 11 個中的 11 個 |
| Faction：名稱出現在同版次 Core Rules 文字層的數量 | 42 個中的 2 個 | 38 個中的 0 個 |

- Core 的名稱全部是查 `Abilities.csv` 得到的。
- Faction 的名稱有兩個來源：查 `Abilities.csv` 得到的有 39 個（11th）、35 個（10th）；另外兩個快照各有 5 列連結列用的是列自己的 `name`，各是 3 個名稱，都不在查表得到的名稱裡。

第 7 項的依據：

| 項目 | 11th | 10th |
|---|---|---|
| 檔頭有 BOM | 全部 22 個檔案 | 全部 20 個檔案 |
| 每一筆的結尾是分隔字元加 CRLF | 全部 116,121 筆 | 全部 167,320 筆 |
| 以 `"` 開頭的欄位 | 0 | 0 |
| 內含換行的欄位（都沒有加引號） | 12 個，分布在 4 個檔案 | 1 個 |
| 內含分隔字元的字元參照或反斜線的欄位 | 0 | 0 |
| 以「標頭欄位數 N，每 N 個一筆」解析後，每筆之後都接著換行 | 全部成立 | 全部成立 |

兩個快照附的 Export Data Specs 對檔案格式的說明只有一句：以 `|` 分隔的 CSV，UTF-8 編碼。用關鍵字（quote、escape、BOM、line break、newline）查過它的英文說明，沒有引號、跳脫或欄位內換行的規定。

### 決定

採用上表粗體的 9 項，renderer 代號 `datasheet-text-v1`。以下是完整定義。

#### 文件與文件 ID

- `Datasheets.csv` 的一筆是一張 datasheet，轉成一份文件。
- 完整文件 ID 依第 2 節，是 `<id_prefix>:<datasheet_id>@<版本>`：
  - `id_prefix`：`corpus.toml` 裡該快照的 `id_prefix`，例如 `wahapedia:11th`。
  - `datasheet_id`：`Datasheets.csv` 的 `id`，照原樣使用。同一個快照裡 `id` 重複時報錯。
  - 版本：`Last_update.csv` 的時間戳換成 `YYYYMMDDTHHMMSS`，例如 `2026-10-30 22:19:16` 換成 `20261030T221916`。它必須與快照目錄名相同，不同就報錯。`Last_update.csv` 必須剛好一筆。
  - 時間戳去掉頭尾空白後，必須能依 `YYYY-MM-DD HH:MM:SS` 解析成日期時間，解析不了就報錯；不是做字元替換。
- ID 以 `:` 與 `@` 分開的每一段只能用 `[0-9A-Za-z._-]`，也不能是 `.` 或 `..`，不符就報錯。第 2 節只規定版本的字元；邏輯 ID 的每一段比照辦理，因為 ID 會直接變成檔案路徑，而 `datasheet_id` 來自語料。
- 這個檢查是把整個 ID 切開後逐段做的，`datasheet_id` 不另外當成一段：裡面有 `@` 會報錯，有 `:` 則會被當成多一段，存檔時多一層目錄。兩個快照的 `id` 都是 9 位數字。

#### 來源檔與解析

renderer 讀快照目錄裡的 13 個檔案。每張 datasheet 的紀錄都把這 13 個檔案列為來源，順序與下表相同。

| 檔案 | 必要欄位 | 用在哪裡 |
|---|---|---|
| `Last_update.csv` | `last_update` | 版本 |
| `Factions.csv` | `id` | 陣營名稱 |
| `Source.csv` | `id` | 出處，只寫進紀錄的 `publication` |
| `Datasheets.csv` | `id` | 每筆一份文件；`header`、`abilities`（Damaged）、`composition`（`loadout`）、`transport`、`leader`、`legend` |
| `Datasheets_models.csv` | `datasheet_id` | `profiles` |
| `Datasheets_wargear.csv` | `datasheet_id` | `wargear` |
| `Datasheets_abilities.csv` | `datasheet_id` | `abilities` |
| `Abilities.csv` | `id` | 連結能力的名稱 |
| `Datasheets_options.csv` | `datasheet_id` | `options` |
| `Datasheets_unit_composition.csv` | `datasheet_id` | `composition` |
| `Datasheets_models_cost.csv` | `datasheet_id` | `points` |
| `Datasheets_leader.csv` | `leader_id`、`attached_id` | `leader`、`attached_by` |
| `Datasheets_keywords.csv` | `datasheet_id` | `keywords` |

- 缺任何一個檔案或上表的必要欄位就報錯。其他欄位不存在時當成空值，例如 10th 的 `Datasheets.csv` 沒有 `is_support`。
- 快照裡的其他檔案（Stratagems、Enhancements、Detachment 等）不讀。
- 子表的列對應不到任何 datasheet 時略過，筆數記在執行統計裡。`Datasheets_leader.csv` 的列只要有一邊對應不到就略過。
- ingest 另外拿 `corpus.toml` 與快照 manifest 記錄的時間戳、各檔 sha256、陣營數、datasheet 數來核對（設定檔有寫的項目才核對），不符就報錯。
  - `corpus.toml`：`version`（時間戳原文）、`factions`（`Factions.csv` 不重複的 `id` 數）、`datasheets`（`Datasheets.csv` 的筆數）。
  - manifest（`corpus.toml` 的 `manifest` 指到的檔案）：上表 13 個檔的 sha256。
  - `corpus.toml` 的 `format`、`delimiter`、`encoding` 必須是 `csv`、`|`、`utf-8-sig`，不是就報錯。renderer 只支援這一種格式。

檔案之間用這些欄位連結：

| 欄位 | 對到 |
|---|---|
| 子表（上表必要欄位是 `datasheet_id` 的 7 個檔）的 `datasheet_id` | `Datasheets.csv` 的 `id` |
| `Datasheets_leader.csv` 的 `leader_id`、`attached_id` | `Datasheets.csv` 的 `id` |
| `Datasheets.csv` 的 `faction_id` | `Factions.csv` 的 `id` |
| `Datasheets.csv` 的 `source_id` | `Source.csv` 的 `id` |
| `Datasheets_abilities.csv` 的 `ability_id` | `Abilities.csv` 的 `id` |
| `Abilities.csv` 的 `faction_id` | 與 datasheet 的 `faction_id` 比對，用來挑同陣營的那一筆 |

- 比對用欄位的原始字串，要完全相同：不去空白，不轉大小寫，也不轉純文字。
- `Factions.csv`、`Source.csv` 的 `id` 重複時取最後一筆（兩個快照都沒有重複）。`Abilities.csv` 的 `id` 會重複（兩個快照各有 13 個 `id` 不只一筆），取法見「版面」的 `abilities`。
- 內容是 `true` 或 `false` 的欄位（`is_support`、`is_faction_keyword`、`virtual`）：原始字串剛好是小寫的 `true` 才算是，其他的值與沒有這個欄位都算不是。

解析規則：

- 編碼是 UTF-8，不是合法的 UTF-8 就報錯。檔頭有 BOM 就去掉，不算進第一個欄位名稱；沒有 BOM 也接受。
- 每個欄位（含標頭列）後面都有一個分隔字元 `|`，所以一筆的結尾是 `|` 加換行。
- 標頭列是檔案的第一個實體行（到第一個 LF 為止，去掉行尾的一個 CR），由它決定欄位數 N。整個檔案用 `|` 切開，前 N 個是欄位名稱，之後每 N 個一筆。
- 標頭列與每一筆之後，如果後面還有下一筆，必須接著換行（CRLF 或 LF），否則報錯，不猜測。單獨的 CR 不算換行。這個換行不屬於任何欄位；只去掉這一個，再後面的字元（包括更多的換行）都算下一筆第一個欄位的內容。
- 最後一筆的最後一個 `|` 之後，可以是一個換行（CRLF 或 LF），也可以直接是檔尾，兩種都接受。除此之外還有別的內容（第二個換行、不完整的一筆）就報錯。只有標頭列、沒有資料的檔案也合法，結果是 0 筆，標頭列之後同樣可以是一個換行或直接檔尾。兩個快照的檔案都以 `|` 加 CRLF 結尾；直接檔尾與 LF 只有自編的假資料測過。
- 沒有引號機制，`"` 是字面值。欄位裡可以有換行，一筆因此可以跨好幾個實體行。Python 的 `csv` 模組會把這種換行當成列尾，所以不用它。
- 欄位裡不能有字面的 `|`。要表示它只能寫成 HTML 字元參照（例如 `&#124;`），在轉純文字時解碼。
- 標頭列的結尾不是 `|`（空檔案也算）、欄位名稱是空字串或重複，都報錯。欄位名稱不去空白，只有空白字元的名稱不算空字串。
- 這一層不處理欄位的值：不去空白，也不解碼 HTML。

#### 欄位值轉純文字

欄位的值是 HTML 片段，輸出前轉成純文字行。剖析用 Python 標準函式庫的 `html.parser.HTMLParser`（`convert_charrefs=True`）：哪些字元算標籤、標籤名稱轉成小寫、字元參照怎麼解碼、不完整的標籤怎麼處理，都以它的結果為準。每個值各用一個新的剖析器，整個值餵進去後呼叫 `close()`，再結束最後一行。

- `<br>` 與區塊標籤斷行。區塊標籤是 `p`、`div`、`ul`、`ol`、`li`、`table`、`thead`、`tbody`、`tfoot`、`tr`、`h1` 到 `h6`、`blockquote`、`pre`、`hr`、`dl`、`dt`、`dd`。
  - 區塊標籤在起始標籤與結束標籤都斷行，所以結束標籤後面的文字會另起一行。
  - `<br>` 只認起始標籤（含 `<br/>`）；寫成結束標籤的 `</br>` 不斷行，只去掉標籤。
  - 斷行是結束目前這一行。空行會丟掉，所以連續好幾次斷行的效果與一次相同。
- `<li>` 的第一行前面加 `- `：從 `<li>` 的起始標籤開始，到它的結束標籤為止，第一個有內容的行加，之後的行不加；中間沒有內容就不加。
  - 做法是一個記號：`<li>` 的起始標籤斷行後設定記號，下一個有內容的行加上 `- ` 並取消記號，`</li>` 也取消記號。記號只有一個，巢狀的 `<li>` 不分層。
  - `- ` 加在整行（儲存格相接之後）的最前面。單行用法也照加。
- 表格儲存格（`td`、`th`）：起始標籤在目前這一行開一個新的儲存格，結束標籤不做事。一行結束時，每個儲存格各自整理空白，空的略過，其餘用「空白、`|`、空白」相接。
- 行內標籤只去掉標籤、保留文字：`a`、`b`、`i`、`u`、`s`、`em`、`strong`、`span`、`sub`、`sup`、`small`、`font`、`img`。
- `<script>`、`<style>` 的內容整段丟掉，標籤本身不斷行。
- 不在以上清單的標籤一樣只去掉標籤、保留文字，並把標籤名稱與起始標籤的次數記在執行統計裡，讓人檢查有沒有文字被當成標籤吃掉。次數是每轉換一次算一次，同一個值轉換好幾次就會重複計數。
- 註解（`<!-- … -->`）、宣告（`<!DOCTYPE …>`）、處理指令（`<?…>`）與 `<![CDATA[…]]>` 整段丟掉。
- 字元參照解碼（`&amp;`、`&nbsp;`、`&#124;` 等）。
- 欄位值裡字面的換行（CR、LF）與 tab 是空白，不斷行。
- 每一行的連續空白收成一個半形空白，頭尾去掉，空行丟掉。空白依 Python `str.split()` 的定義，包含 tab、換行、不換行空白（U+00A0）與 U+001C 到 U+001F。所以轉出來的每一行都不含換行類字元，文字層裡的換行只有 renderer 自己加的 `\n`。
- 值裡沒有 `<` 也沒有 `&` 時不經過剖析器，直接整理空白，結果是一行（或沒有內容）。這只是比較快，結果與經過剖析器相同。

兩個快照在 renderer 會轉成文字的欄位裡，實際出現的標籤只有 `br`、區塊標籤 `div`、`ul`、`li`、行內標籤 `b`、`i`、`u`、`span`，以及 10th 的 `ky`（不在清單裡，17 個）。表格、註解、`</br>`、字面的換行在這些欄位裡都沒有出現，對應的規則只有自編的假資料測過。

用法有兩種：

- **多行**：說明類的欄位，一個值可以轉成好幾行。用在能力的 `description`、`damaged_description`、武器選項與編制的 `description`、`loadout`、`transport`、`leader_head`、`leader_footer`、`legend`。
- **單行**：其餘的值（名稱、數值、關鍵字等）。轉出好幾行時用一個半形空白相接。

#### 版面

- 一份文件由數個段落組成。段落依下表的固定順序輸出，沒有內容的段落省略；有標題行的段落，內容全空時連標題行一起省略。
- 段落內的各行以 `\n` 相接，段落之間空一行（`\n\n`），文件以一個 `\n` 結尾。一個段落都沒有時文字是空字串，`sections` 是空清單；兩個快照都沒有這種 datasheet。
- 表格的一列排成一行。每個值寫成「標籤、空白、值」，值與值之間用「空白、`|`、空白」相接。空的值連同標籤省略；有附註的兩個值（`Inv Sv`、`Base`）另有規則，見下方的 `profiles`。
- 「空」都是轉成純文字之後判斷的：只有空白或只有標籤的值算空的。例外是 `ability_id`，它看原始字串是不是空字串。
- 「名稱、冒號、空白、內容」這種寫法（`profiles`、`wargear` 的每一行，datasheet 自己的能力與 Damaged 的第一行）：名稱與內容只有一邊有值時，只寫有值的那一邊，沒有冒號；兩邊都沒有值就沒有這一行。
- 標題行與標籤是 renderer 寫定的英文，下表與下方清單列出的就是全部。

| 順序 | `name` | 標題行 | 來源 |
|---|---|---|---|
| 1 | `header` | 無 | `Datasheets.csv` 的 `name`、`role`；`Factions.csv` 的 `name` |
| 2 | `profiles` | `Profiles` | `Datasheets_models.csv` |
| 3 | `wargear` | `Wargear` | `Datasheets_wargear.csv` |
| 4 | `abilities` | `Abilities` | `Datasheets_abilities.csv`、`Abilities.csv`；`Datasheets.csv` 的 `damaged_w`、`damaged_description` |
| 5 | `options` | `Wargear options` | `Datasheets_options.csv` |
| 6 | `composition` | `Unit composition` | `Datasheets_unit_composition.csv`；`Datasheets.csv` 的 `loadout` |
| 7 | `points` | `Points` | `Datasheets_models_cost.csv` |
| 8 | `transport` | `Transport` | `Datasheets.csv` 的 `transport` |
| 9 | `leader` | `Leader`；`is_support` 是 `true` 時為 `Support` | `Datasheets.csv` 的 `leader_head`、`leader_footer`；`Datasheets_leader.csv` |
| 10 | `attached_by` | 無 | `Datasheets_leader.csv` |
| 11 | `keywords` | 無 | `Datasheets_keywords.csv` |
| 12 | `legend` | `Legend` | `Datasheets.csv` 的 `legend` |

各段落的內容（`<…>` 代表欄位的值）：

- **`header`**：依序是單位名稱（`Datasheets.csv` 的 `name`）、`Faction: <陣營名稱>`（`Factions.csv` 的 `name`）、`Role: <role>`，各一行。值是空的那一行省略；找不到陣營時沒有 `Faction:` 那一行。
- **`profiles`**：每個 model 一行，`<name>: ` 後面接數值。
  - 數值依序是 `M`、`T`、`Sv`、`W`、`Ld`、`OC`、`Inv Sv`、`Base`。前 6 個的標籤就是欄位名稱；`Inv Sv` 取自欄位 `inv_sv`，`Base` 取自 `base_size`。
  - `Inv Sv` 與 `Base` 的附註（`inv_sv_descr`、`base_size_descr`）放在值後面的括號裡，中間一個空白，例如 `Base 32mm (oval)`。
  - 值空白而附註有值時，寫成「標籤、空白、括號附註」，例如 `Base (oval)`。值與附註都空白才連同標籤省略。11th 有 3 張 datasheet 的 `Base` 是這種寫法，10th 沒有；`Inv Sv` 在兩個快照都沒有這種情況。
  - `name` 空白時只有數值（11th 20 列、10th 22 列）。
- **`wargear`**：每件武器一行，`<name>: ` 後面接數值。
  - 武器的規則（`description`）有值時，名稱寫成 `<name> [<description>]`。
  - 數值依序是 `Dice`、`Range`、`A`、技能、`S`、`AP`、`D`，分別取自欄位 `dice`、`range`、`A`、`BS_WS`、`S`、`AP`、`D`。
  - 技能的標籤依 `type` 轉成純文字後的值決定：`Ranged` 是 `BS`，`Melee` 是 `WS`，其他（含大小寫不同的寫法）是 `BS/WS`。兩個快照裡具名武器的 `type` 只有 `Ranged` 與 `Melee`。
  - `name` 空白的列略過，這種列是佔位用的。它不只出現在沒有武器的 datasheet：11th 有 38 列、分布在 22 張 datasheet，其中 14 張沒有具名武器（所以沒有 `wargear` 段落），另外 8 張有；10th 有 48 列、32 張，其中 19 張沒有具名武器，另外 13 張有。
- **`abilities`**：依序是連結的能力、datasheet 自己的能力、Damaged。連結的能力一律排在自己的能力前面，不看 `line`；11th 有 1 張 datasheet 依 `line` 是自己的能力在前，輸出時仍然是連結的能力在前，10th 沒有這種情況。
  - 連結的能力（`ability_id` 有值）：依該列的 `type` 分組，一組一行，`<type>: <名稱與參數>, <名稱與參數>, …`。兩個快照的 `type` 都只有 `Core` 與 `Faction`；`type` 空白時用 `Abilities`。只列名稱與參數，不展開說明；連結列的 `model`、`description` 不輸出。
  - 「名稱與參數」是名稱、一個空白、該列的 `parameter`；沒有 `parameter` 時只有名稱。同一組內「名稱與參數」整串相同的項目只留第一個，所以同名但參數不同的會各列一次。
  - 組的順序：這張 datasheet 的列依 `line` 排序後，各個 `type` 第一次出現的順序，不是固定的。被略過的列（查不到名稱）不算出現，整組都被略過就沒有那一行。兩種都有的 datasheet 裡，11th 有 1,016 張是 `Core` 在前、8 張是 `Faction` 在前；10th 是 1,156 張與 24 張。
  - 連結能力的名稱：先用該列自己的 `name`；沒有時依 `ability_id` 查 `Abilities.csv`。同一個 `id` 有好幾筆（各陣營各一筆）時，先取 `faction_id` 與 datasheet 的 `faction_id` 相同的第一筆，沒有同陣營的就取檔案裡的第一筆。查不到的略過，筆數記在執行統計裡；查到但名稱是空的也略過，不計入統計。
  - 兩個快照裡，`Abilities.csv` 同一個 `id` 的各筆名稱都相同，所以取哪一筆不影響這兩個快照的輸出。「先取同陣營」這條規則只有自編的假資料測過。
  - datasheet 自己的能力（`ability_id` 空白）：`<name> <parameter> (<model>): ` 後面接說明（`description`）的第一行，說明的其餘各行接在下面。`name`、`parameter`、`(<model>)` 三個部分裡有值的用一個空白相接，空白的省略；兩個快照裡自己的能力都沒有 `parameter` 與 `model`，所以實際上只有 `<name>: `。`type` 不輸出。
  - Damaged（`damaged_description` 有值時）：`Damaged (<damaged_w> wounds remaining): ` 後面接說明的第一行，其餘各行接在下面。`damaged_w` 空白時標題是 `Damaged`。
- **`options`**：每筆的 `description` 轉成多行。`button`（條列符號）有值時接在第一行前面，中間一個空白。`description` 沒有內容的列整列略過，`button` 也不輸出。
- **`composition`**：各筆 `description` 的各行，之後是 `loadout` 的各行。
- **`points`**：每筆一行 `<description>: <cost>`。只有一個有值時只寫那一個，沒有冒號：沒有 `cost` 的列只有 `description`（來源用它當小標題；11th 2,434 列，10th 沒有）。兩個都空白的列略過。
- **`transport`**：`transport` 的各行。
- **`leader`**：依序是 `leader_head` 的各行、`Can be attached to: <單位>; <單位>; …`、`leader_footer` 的各行。
  - 單位清單是 `Datasheets_leader.csv` 裡 `leader_id` 為本單位的那些列的 `attached_id`，依檔案裡的順序換成單位名稱（`Datasheets.csv` 的 `name`），再依名稱去重複，只留第一個。
  - 清單是空的時候沒有 `Can be attached to:` 這一行。三個部分都沒有內容就沒有這個段落。
  - 名稱是空的單位不列。`leader_id` 與 `attached_id` 相同的列照樣列出。兩個快照都沒有這兩種情況。
- **`attached_by`**：一行 `Units that can be attached to this unit: <單位>; <單位>; …`。單位清單是 `attached_id` 為本單位的那些列的 `leader_id`，換成名稱與去重複的做法與 `leader` 相同。這一行的標籤是 renderer 自己寫的，來源沒有這個方向的文字。
- **`leader`、`attached_by` 的去重複**比的是轉成純文字後的單位名稱，不是 `id`。完全重複的列會併成一個，`id` 不同但名稱相同的單位也會併成一個。
  - 不去重複的話文字會不同的 datasheet：11th 2 張，都來自同一列完全重複的資料；10th 51 張（`leader` 47 張、`attached_by` 4 張）。
  - 其中因為同名不同 `id` 而併掉的只在 10th：`leader` 47 張、`attached_by` 1 張。
  - 這一條不在 2026-11-13 裁決的 9 項裡，是照現行程式的行為記下來的。改成依 `id` 去重複要改程式、換 renderer 代號。
- **`keywords`**：依標籤分組，一組一行，`<標籤>: <關鍵字>, <關鍵字>, …`。
  - `keyword` 空白的列略過，也不會因此多出一組。對應得到 datasheet 的列裡，11th 有 266 列、10th 有 309 列是空白的。
  - `is_faction_keyword` 是 `true` 的標籤是 `Faction keywords`，其餘是 `Keywords`；`model` 有值時標籤後面加上括號與 `model`，例如 `Keywords (<model>)`，兩種標籤都一樣。
  - 組的順序與組內的順序都依檔案裡第一次出現的順序，重複的只留第一個。比的是轉成純文字後的關鍵字，分大小寫。
  - 大小寫照來源，不模擬網站用樣式轉成的大寫。
- **`legend`**：`legend` 的各行。

排序：

- 文件的順序依 `Datasheets.csv`。
- `profiles`、`wargear`、`abilities`、`options`、`composition`、`points` 的列由小到大排：先比 `line`，相同再比 `line_in_wargear`（只有 `Datasheets_wargear.csv` 有這一欄），都相同時維持檔案裡的順序。
- 值去掉頭尾空白後只含 ASCII 數字才算數字。其他情況（空白、負號、小數、沒有這個欄位）當成 0。`Datasheets_wargear.csv` 的 `line` 有空白的列（11th 1,599 列、10th 2,055 列），都當成 0。
- `Datasheets_keywords.csv` 與 `Datasheets_leader.csv` 的列不排序，維持檔案裡的順序。

#### 段落範圍（`sections`）

紀錄的 `sections` 依輸出順序列出每個有內容的段落，每筆有 `name`、`start`、`end`。

- `[start, end)` 是這份文件的字元偏移，單位與第 1 節相同（Unicode code point）。
- 範圍從段落的第一個字元（有標題行時就是標題行）到最後一行的最後一個字元。不含段落之間的空行，也不含文件結尾的換行。
- 所以第一段的 `start` 是 0，後一段的 `start` 等於前一段的 `end` 加 2，最後一段的 `end` 等於 `chars` 減 1。把各段的 `text[start:end]` 依序用 `"\n\n"` 相接再加 `"\n"`，就是全文。
- 段落名稱只有上表的 12 個。段落內不再細分：一列數值、一條能力沒有各自的範圍。
- 段落是給切塊與標註工具用的輔助資訊。要重排或丟掉段落（例如 `legend`），在切塊時依 `sections` 處理，不改文字層。第 3 節的位置格式不變。

各段落在 T11 的輸出裡出現的張數：

| `name` | 11th（共 1,513 張） | 10th（共 1,712 張） |
|---|---|---|
| `header` | 1,513 | 1,712 |
| `profiles` | 1,512 | 1,711 |
| `wargear` | 1,499 | 1,693 |
| `abilities` | 1,512 | 1,711 |
| `options` | 1,099 | 1,330 |
| `composition` | 1,512 | 1,711 |
| `points` | 1,511 | 1,708 |
| `transport` | 136 | 179 |
| `leader` | 372（其中標題是 `Support` 的 48 張） | 413 |
| `attached_by` | 281 | 297 |
| `keywords` | 1,513 | 1,712 |
| `legend` | 1,121 | 1,220 |

#### 紀錄欄位

每張 datasheet 的紀錄依下表的順序有這些欄位。`schema` 到 `source_type` 這 10 個欄位，以及 `sources`、`extractor`、`text_sha256`、`chars`，是 PDF 與 datasheet 的紀錄共用的；第 1 節的表只列了其中評測集會用到的幾個。

| 欄位 | 內容 |
|---|---|
| `schema` | 紀錄格式的版本，目前是整數 `1` |
| `doc`、`logical_id`、`version` | 完整文件 ID，以及拆開的邏輯 ID 與版本。`version` 是文件 ID 的版本（快照目錄名），不是 `corpus.toml` 的 `version` |
| `title` | 單位名稱，與 `header` 段落的第一行相同；名稱空白時是空字串 |
| `kind`、`edition` | 取自 `corpus.toml`；`kind` 是 `datasheet` |
| `effective_date` | 取自 `corpus.toml`，格式 `YYYY-MM-DD`，不是這個格式就報錯；設定檔是空字串時為 `null` |
| `role`、`source_type` | 取自 `corpus.toml`；Wahapedia 的 `source_type` 是 `unofficial` |
| `last_update` | `Last_update.csv` 的時間戳原文（去掉頭尾空白） |
| `faction` | 陣營的 `id`（`Datasheets.csv` 的 `faction_id` 原樣）與 `name`（`Factions.csv` 的 `name` 轉成純文字，空白時是空字串）；找不到陣營時是 `null` |
| `publication` | 這張 datasheet 出自哪一份出版品：以 `Datasheets.csv` 的 `source_id` 查 `Source.csv`，記下那一筆的 `id`、`name`、`type`、`edition`、`version`、`errata_date`，值只去掉頭尾空白，不轉純文字，空的值是空字串；找不到時是 `null`（11th 2 張、10th 6 張） |
| `virtual` | `Datasheets.csv` 的 `virtual` 是不是 `true` |
| `url` | `Datasheets.csv` 的 `link`，去掉頭尾空白；沒有值時是空字串 |
| `sources` | 13 個來源檔，每筆有 `path` 與 `sha256`。`path` 相對於 `data_root`，是 `corpus.toml` 的 `path` 加上檔名，以 `/` 分隔；`sha256` 是檔案原始位元組的雜湊（含 BOM） |
| `extractor` | `name` 是 `rules_lawyer.ingest.wahapedia`；`version` 是 renderer 的版本，目前是 `"1"`；`method` 是 `datasheet-text-v1` |
| `text_sha256`、`chars` | 文字的 sha256 與字元數，定義與第 1 節相同 |
| `sections` | 段落範圍，見上一小節 |

- datasheet 沒有分頁，紀錄沒有 `pages`。
- 生效日（2026-11-13 裁決）：每筆紀錄都有 `effective_date` 欄位，值無法確認或不適用時是 `null`，ingest 不自己編日期。目前 3,225 張 datasheet 都是 `null`。datasheet 要用 `last_update` 還是 `publication.errata_date` 當生效日，留給版本過濾的任務用實驗決定。
- 紀錄存成 UTF-8 的 JSON：縮排 2 格，非 ASCII 字元不跳脫，結尾一個換行，欄位順序固定，不含產生時間與絕對路徑。同一輸入重跑，文字層與紀錄都逐位元組相同。
  - 位元組等同 Python 的 `json.dumps(record, ensure_ascii=False, indent=2)` 再加一個 `\n`：巢狀的物件與陣列也逐項展開，每個值各佔一行，行尾沒有空白。
  - 最外層的鍵依序是 `schema`、`doc`、`logical_id`、`version`、`title`、`kind`、`edition`、`effective_date`、`role`、`source_type`、`last_update`、`faction`、`publication`、`virtual`、`url`、`sources`、`extractor`、`text_sha256`、`chars`、`sections`，共 20 個。
  - 巢狀物件的鍵依序是：`faction` 的 `id`、`name`；`publication` 的 `id`、`name`、`type`、`edition`、`version`、`errata_date`；`sources` 每筆的 `path`、`sha256`；`extractor` 的 `name`、`version`、`method`；`sections` 每筆的 `name`、`start`、`end`。

#### 存放

文字層放在 `<data_root>/text/`，w40k 是 `data/w40k/text/`，不進版控。PDF 與 datasheet 用同一套規則：完整文件 ID 的 `:` 換成 `/`，後面接 `.txt`（文字層）或 `.json`（紀錄）。

| 完整文件 ID | 文字層（紀錄是同名的 `.json`） |
|---|---|
| `gw:core-rules:11th@2026-06-01` | `gw/core-rules/11th@2026-06-01.txt` |
| `gw:rules-updates:11th@1.1` | `gw/rules-updates/11th@1.1.txt` |
| `wahapedia:11th:<datasheet_id>@20261030T221916` | `wahapedia/11th/<datasheet_id>@20261030T221916.txt` |
| `wahapedia:10th:<datasheet_id>@20260613T120241` | `wahapedia/10th/<datasheet_id>@20260613T120241.txt` |

- `.txt` 依第 1 節存檔（UTF-8、無 BOM、不轉換換行），檔案的 sha256 就是紀錄的 `text_sha256`。
- 版本可能含 `.`（例如 `1.1`）。副檔名是直接接在後面的，不能用 `Path.with_suffix` 推算。

#### 範例

以下是自己編的假資料（陣營、單位、數值都不存在），文字是 renderer 實際排出來的結果，也是測試 `tests/ingest/` 用的假資料：

```text
Glimmerfen Lancers
Faction: Tidewatch Combine
Role: Line Infantry

Profiles
Lance Prime: M 7" | T 4 | Sv 4+ | W 2 | Ld 6+ | OC 1 | Inv Sv 5 (against ranged attacks only) | Base 32mm (oval)
Lancer: M 7" | T 3 | Sv 5+ | W 1 | Ld 7+ | OC 2 | Inv Sv -

Wargear
Fen lance – thrown: Range 18 | A 1 | BS 4 | S 5 | AP -1 | D 2
Fen lance – braced [mist-piercing 2]: Range Melee | A 2 | WS 3 | S 6 | AP -2 | D D3

Abilities
Core: Mistwalk 6"
Faction: Tide Oath
Reed Wall: While in marsh, this unit has:
- +1 T.
- A 5+ ward | 6+ in the open.
Damaged (1-3 wounds remaining): While damaged, subtract 1 from the Hit roll.

Wargear options
• The Lance Prime can swap its reed knife for:
- 1 bog hook
- 1 marsh lantern
* Lanterns are purely decorative.

Unit composition
1 Lance Prime
4-9 Lancers
Every model is equipped with: fen lance; reed knife.

Points
UNIT COSTS
5 models: 70
10 models: 135

Transport
Carries 6 REEDFOLK models.

Units that can be attached to this unit: Fenwarden Captain

Faction keywords: Tidewatch Combine
Keywords: Infantry, Reedfolk
Keywords (LANCE PRIME): Officer

Legend
They ride the fog.
```

這份文件有 1,104 個字元。它的 `sections` 如下（為了節省篇幅，每個段落寫成一行；實際的紀錄縮排 2 格）：

```json
[
  {"name": "header", "start": 0, "end": 65},
  {"name": "profiles", "start": 67, "end": 247},
  {"name": "wargear", "start": 249, "end": 402},
  {"name": "abilities", "start": 404, "end": 607},
  {"name": "options", "start": 609, "end": 736},
  {"name": "composition", "start": 738, "end": 833},
  {"name": "points", "start": 835, "end": 880},
  {"name": "transport", "start": 882, "end": 918},
  {"name": "attached_by", "start": 920, "end": 978},
  {"name": "keywords", "start": 980, "end": 1076},
  {"name": "legend", "start": 1078, "end": 1103}
]
```

範例裡看得到的規則：

- 這個單位不能加入別的單位，所以沒有 `leader` 段落；有別的單位可以加入它，所以有 `attached_by`。
- `Lance Prime` 在來源檔裡排在 `Lancer` 後面，輸出時依 `line` 排到前面。
- `Core: Mistwalk 6"` 與 `Faction: Tide Oath` 是連結的能力，只有名稱與參數；`Reed Wall` 是 datasheet 自己的能力，有說明。
- `- A 5+ ward | 6+ in the open.` 這一行的 `|` 在來源裡寫成字元參照 `&#124;`，轉純文字時解碼成字面的 `|`。

### 影響

定案時的輸出（2026-11-13，WSL2，跑兩次結果相同）：

| 版次 | 快照 | datasheet 數 | 陣營數 | 字元數合計 | 略過的子表列 |
|---|---|---|---|---|---|
| 11th | `20261030T221916` | 1,513 | 25（其中有 datasheet 的 24 個） | 2,797,359 | 57 |
| 10th | `20260613T120241` | 1,712 | 26（其中有 datasheet 的 25 個） | 3,174,438 | 177 |

- 連同三份 PDF 共 3,228 份文件，ingest 印出的總雜湊是 `450eab0d294e4e5f5ddbfef47cec47fbd7ad4150d8e31fb70a0975b34b3f56dd`。這個雜湊把每份文件的文字與紀錄一起算進去（算法是 `src/rules_lawyer/ingest/run.py` 的 `layers_digest`），所以紀錄的欄位有變動時，即使文字沒變，它也會變。算法：文件依完整文件 ID 的字串順序排列，每份文件一行，內容是完整文件 ID、tab、`text_sha256`、tab、紀錄檔位元組的 sha256、`\n`；全部相接後以 UTF-8 編碼取 sha256。
- 3,225 張 datasheet 都核對過：段落順序符合「版面」的表，各段的 `text[start:end]` 依序以空行相接再加結尾的換行等於全文。
- 不認得的 HTML 標籤：11th 沒有，10th 有 `ky` 17 個（標籤去掉、文字保留）。找不到陣營的 datasheet、查不到名稱的連結能力，兩個快照都是 0。

接受的取捨：

- 標籤在每一行重複，字元數比表格式的排法多。
- 連結能力的說明不在 datasheet 的文字層裡。Core 能力要靠 Core Rules 的文字層（11th 有 1 個 Core 能力的名稱在 Core Rules 找不到，見「比較的方案」第 2 項的補充）；陣營規則（Faction 能力）、Stratagems、Enhancements、Detachment abilities 的全文不在語料裡。要不要另外產生「陣營規則」文件、要不要納入這幾類內容，之後由人評估是否另開任務。
- datasheet 自己的能力看不出類別（`type`）。
- 背景敘述進了文字層。不想讓它進索引，要在切塊時依 `sections` 丟掉。
- 標題行、欄位標籤與 `attached_by` 那一行的標籤是 renderer 寫的英文，不是來源的原文。
- Leader 的單位清單依名稱去重複，`id` 不同但同名的單位在清單裡只出現一次（10th 的 48 張 datasheet；11th 沒有）。
- 連結的能力一律排在 datasheet 自己的能力前面，與來源的 `line` 順序不一定相同（11th 的 1 張 datasheet）。
- 匯出格式沒有正式的跳脫規格，解析規則是依兩個快照實測定的。來源改格式時會報錯停下來，要改程式並修訂這一節。
- 一份文件兩個檔，檔案數多。

對後續任務：

| 任務 | 依這一節要做的事 |
|---|---|
| T12、T13 | 依「存放」的路徑規則讀文字層與紀錄，讀回時核對 `doc`、`chars`、`text_sha256`（`rules_lawyer.ingest.read_text_layer` 會做）。datasheet 沒有分頁，位置沒有 `page` 可填（第 3 節：`page` 是 PDF 文件必填） |
| 切塊 | 可以依 `sections` 決定邊界、重排或丟掉段落；chunk 的範圍仍指向文字層（第 11 節） |
| 版本過濾 | 用實驗決定 datasheet 的生效日取哪個欄位 |

重新檢視的時機：

- 改動這一節的任何一條規則（來源檔、解析、轉純文字、段落順序與內容、標籤文字、相接方式）：換 renderer 代號。文字的 sha256 會變，依第 10 節是主版號升級，評測集裡 datasheet 的位置要轉換。目前評測集（0.1.0）沒有 datasheet 的位置。
- Wahapedia 出新快照：下載成新的快照目錄，在 `corpus.toml` 新增一筆，產生版本不同的文件 ID。舊快照的文字層保留（第 2 節）。
- 來源的匯出格式改變（出現引號、跳脫或不同的檔案結構）：解析會報錯，屆時修訂這一節。
- 決定納入陣營規則、Stratagems、Enhancements 或 Detachment abilities：要另外定文件 ID 與版面，不屬於 `datasheet-text-v1`。

## 修訂紀錄

### 2026-11-12：舊版位置的替代位置、`as_of` 的依據

T10 寫入前 8 題時，發現兩個原本沒有定義清楚的地方。兩項都是補充，沒有推翻原本的決定，所以直接修訂本 ADR。T12 還沒開工，沒有工具依賴舊的寫法，`schema` 維持 `1`。

#### 背景

- **舊版位置的重述沒有地方記**：`evidence` 可以列 `alt`，`old.evidence` 沒有寫能不能。`w40k-004`（接戰距離）的舊版條文後面有一段條列摘要，目前只能記在 `notes`。
- **`as_of` 的定義與語料有落差**：原本寫「以這一天的現行規則為準」。語料只有官方 PDF 與 datasheet，不含只在 app 的 FAQ 與勘誤，所以「當天的現行規則」比語料多。

#### 數據

舊版位置（T09 的 12 題候選，10th Core Rules 的文字層）：

| 項目 | 數據 |
|---|---|
| 有舊版答案的題目 | 8 題，共 9 個舊版位置 |
| 已確認有重述的舊版位置 | 1 個（接戰距離，重述在主要位置之後約 200 字元） |
| 10th 文字層的條列符號 `■` | 201 個（接戰距離的條列摘要用這個符號） |
| 舊版位置結束後 300 字元內出現 `■` | 9 個中有 5 個 |

後兩列只是符號統計。那些條列是不是該段規則的重述，除了接戰距離以外沒有逐一讀過。

語料外的規則（T10 的 8 題，以網頁來源查證，查證者是 LLM）：

| 項目 | 數據 |
|---|---|
| 有語料外補充資訊的題目 | 3 題：一條名稱對照的勘誤、一條 FAQ、勘誤引用但 Core Rules 沒有的 18.06 |
| 答案因此不同的題目 | 0 題 |
| 三份 PDF 文字層的關鍵詞檢查 | `Tank Shock` 只在 10th 出現 1 次；那條 FAQ 的用語不在 11th 的相關段落；18.06 只在勘誤被提到 |

#### 比較的方案

| 決策 | 方案 | 優點 | 缺點 |
|---|---|---|---|
| 舊版位置的重述 | **`old.evidence` 可以有 `alt`** | 與 `evidence.alt` 同一套寫法與檢查；檢索到重述也算被舊版干擾 | 巢狀多一層 |
| | 把重述當成另一筆 `old.evidence` | 不必新增寫法 | 分不出「舊版答案的兩個段落」與「同一段的重述」，舊版段落的比例會失真 |
| | 不記，只寫在 `notes` | 最省事 | 檢索到重述時量不到干擾，版本干擾會被低估 |
| 答案的依據 | **`as_of` 當天、語料內的現行文件** | 評測量的是「能不能從語料答對」；答案可以用位置驗證 | 參考答案可能落後語料外的現行規則 |
| | `as_of` 當天的現行規則，不論在不在語料 | 答案永遠是最新的 | 語料沒有的規則無法標位置；分數偏低時分不出是檢索錯，還是語料本來就沒有 |

#### 決定

1. `old.evidence` 的每個位置可以有 `alt`，語意與 `evidence.alt` 相同（第 3、4 節）。
2. 版本干擾以舊版段落為單位計算，檢索到重述也算（第 11 節）。
3. 參考答案以 `as_of` 當天、語料內的現行文件為準；出題時避開答案會被語料外規則改變的題目（第 4、8 節）。

#### 影響

- **評測集**：`w40k-004` 記在 `notes` 的舊版重述，在 T19 轉成 `ready` 時由人改寫成 `old.evidence.alt`，升次版號。其餘 7 題不受影響。
- **T12**：`old.evidence.alt` 與 `evidence.alt` 用同一套位置檢查。
- **T14、T15**：版本干擾的算法依第 11 節。T14 的 golden 目前沒有列版本干擾的案例，要不要加由 T14 決定。
- **接受的取捨**：語料沒有納入的 FAQ 與勘誤不影響計分。要不要把它們納入語料另外決定，記在 Asana 任務「語料納入 FAQ 與 app 限定條文的決策」。

### 2026-11-13：`datasheet-text-v1` 的定義（T11 的選型裁決）

T11（ingest）實作時，任務卡沒有指定 datasheet 的版面與幾項技術選型。T11 在 PR #25 列出 9 項決策的替代方案，2026-11-13 由人裁決。這次是補充，沒有推翻原本的決定，所以直接修訂本 ADR。

#### 裁決

- 9 項全部採用 T11 實作時的做法：表格一列一行且每個值帶標籤、連結的能力只列名稱與參數、datasheet 自己的能力不輸出 `type`、段落順序、背景敘述獨立成最後一段、Leader 關係兩個方向都列、不認引號且欄位數對不上就報錯、每份文件一個 `.txt` 加一個 `.json`、只納入 datasheet 與它的子表。
- renderer 代號維持 `datasheet-text-v1`。程式與已經產生的文字層都沒有修改。
- 紀錄的生效日：每筆都有 `effective_date` 欄位，值無法確認或不適用時是 `null`，ingest 不自己編日期。
- 陣營規則文件，以及 Stratagems、Enhancements、Detachment abilities 要不要納入，之後由人評估是否另開任務，T11 不做。

方案比較與數據寫在「datasheet 文字層（T11）」的「比較的方案」，這裡不重複。

#### 修訂內容

- 新增「datasheet 文字層（T11）」一節：9 項決策的方案比較、文件 ID、來源檔與解析、欄位值轉純文字的規則、版面、段落範圍（`sections`）、紀錄欄位、存放方式、範例。
- 檔頭加上這次修訂的說明。
- 既有的內容沒有更動：「文字層（T08）」、「評測集格式（T09）」的第 1 到 11 節（包括第 1 節「定案時的雜湊」表），以及 2026-11-12 的修訂。`schema` 維持 `1`。

#### 影響

- **評測集**：目前沒有 datasheet 的位置，不需要轉換，版本號不變。
- **文字層**：定義是照現行程式寫的，輸出不變。修訂後重跑真實語料，三份 PDF 的字元數與 sha256 仍與第 1 節的表相同，總雜湊與裁決前相同（數值見「datasheet 文字層（T11）」的「影響」）。
- **T12、T13**：讀取文字層與紀錄的方式見「datasheet 文字層（T11）」的「存放」與「紀錄欄位」。

#### 驗證後的更正（2026-11-14）

這次修訂合併前，驗證時逐句對照程式，並由一個沒有讀過程式的 agent 只依這一節的文字重寫 renderer，找出這一節與現行程式不一致的地方。以下都是把文字改成與程式一致；程式、測試與已經產生的文字層都沒有修改，renderer 代號維持 `datasheet-text-v1`。

寫錯的 4 處：

| 位置 | 原本的寫法 | 程式的行為（更正後的寫法） | 照原本的寫法會不同的 datasheet |
|---|---|---|---|
| 「版面」的 `leader`、`attached_by` | 沒寫去重複 | 單位清單依名稱去重複，只留第一個 | 11th 2 張、10th 51 張 |
| 「版面」的 `profiles` | 空的值連同標籤省略 | 值空白而附註有值時，寫成「標籤、空白、括號附註」 | 11th 3 張、10th 0 張 |
| 「來源檔與解析」的解析規則 | 每一筆之後必須接著換行 | 最後一筆之後可以是一個換行，也可以直接是檔尾 | 0 張：兩個快照的檔案都以換行結尾 |
| 「比較的方案」第 2 項的補充 | Faction 的分母是 39、35，沒寫定義 | 分母改成文字層實際輸出的名稱數 42、38，並寫明定義 | 不影響輸出，只是數據 |

補上原本沒寫、實作時要猜的規則：

- 文件 ID：時間戳怎麼換成版本、ID 的字元檢查是逐段做的。
- 解析：標頭列的定義、換行不屬於任何欄位、檔尾還有別的內容時報錯、只有標頭列的檔案、沒有 BOM 也接受；與 `corpus.toml`、manifest 核對哪些項目。
- 檔案之間用哪些欄位連結、比對用原始字串、`id` 重複時取哪一筆、`true` 的判斷。
- 轉純文字：用哪個剖析器、區塊標籤在起始與結束標籤都斷行、`<li>` 與表格儲存格的細節、註解與宣告、字面的換行。
- 版面：「空」在轉純文字之後判斷；名稱與內容只有一邊有值時的寫法；各標籤取自哪個欄位；`name` 空白的武器列也出現在有具名武器的 datasheet；連結的能力排在自己的能力前面、各組的順序、被略過的列不算出現、「名稱與參數」的去重複；`description` 空白的武器選項、只有 `cost` 的點數列；`keyword` 空白的列略過；排序時怎樣算數字。
- 紀錄欄位：`schema` 的型別、`version` 的來源、`faction`、`publication`、`url`、`sources` 的取法與空值的寫法；JSON 的排版與各層的鍵順序。
- 總雜湊的算法。

依名稱去重複會把 `id` 不同但同名的單位併成一個。這個行為不在 2026-11-13 裁決的 9 項裡，這次只是照現行程式記下來，數據見「版面」的說明。

更正後重跑真實語料，三份 PDF 的字元數與 sha256 仍與第 1 節的表相同，總雜湊仍是「datasheet 文字層（T11）」的「影響」記的那一個。

### 2026-11-19：固定 token 預算的截斷規則、門檻的比較（T14）

T14 手算 golden 時，第 11 節缺兩項定義：固定 token 預算 recall 怎麼截斷（plan.md 的 T14、T22 都用到這個指標，但本 ADR 只寫了前 k 名），以及覆蓋率剛好等於門檻時算不算找到。兩項都是補充，沒有推翻原本的決定，所以直接修訂本 ADR。`schema` 維持 `1`。

#### 比較的方案

| 決策 | 方案 | 優點 | 缺點 |
|---|---|---|---|
| 預算放不下時 | **放不下就停** | 與依排名組 prompt 的做法一致；只用整數 token 數，golden 不必綁定 tokenizer | 排名前面有一個大 chunk 時，預算可能用不滿 |
| | 截斷最後一個 chunk | 預算剛好用滿 | 要定 token 與字元的換算；截斷位置依 tokenizer 而定，golden 無法與 tokenizer 無關 |
| | 跳過放不下的，往後找放得下的 | 預算用得比較滿 | 與依排名組 prompt 的做法不一致；排名較後的結果被放進來，分數反映不出排名的好壞 |
| 剛好等於門檻 | **算找到（`>=`）** | 「達到門檻」的字面意思；1.0 門檻只有 `>=` 才可能成立 | 無 |

#### 決定

1. 固定 token 預算採「放不下就停」，由人裁決（T14，2026-11-19）。
2. 覆蓋率大於或等於門檻就算找到。
3. chunk 的 token 數以實際放進 prompt 的文字計算。用哪個 tokenizer 計數不在這次決定，由產生 chunk 的實驗記錄（T22 的實驗設計）。

#### 影響

- **評測集**：不受影響，版本號不變。
- **T14 golden**：`tests/golden/span_coverage.json` 有 3 題固定 token 預算的案例（`budget-stop`、`budget-exact`、`budget-first-too-big`），以及剛好等於 0.5 與低於 0.5 的門檻案例（`threshold-at`、`threshold-below`）。golden 的輸入直接給 token 數，與 tokenizer 無關。
- **T14 golden 未涵蓋的部分**：版本干擾（2026-11-12 修訂）沒有案例。判定規則與必要段落相同，T15 可以沿用同一套覆蓋率計算。
- **T15**：harness 要支援兩種截斷，並通過 golden 的全部案例。
- **T22**：以固定 token 預算 recall 為主要指標時，實驗紀錄要寫明預算與 tokenizer。

### 2026-11-23：評測集縮為 48 題，配額重訂

T19 標到 24 題之後，依實際工時重估剩下的標註量，決定啟動 plan.md 4.4 的最後手段：評測集從 60 題縮為 48 題。第 5 節原本就規定縮為 48 題時要重訂配額並記在本 ADR。這次只改題數與配額，欄位、split 樣式與計分規則都沒有更動，`schema` 維持 `1`。

#### 數據

- **標註工時**：T19 從 8 題標到 24 題（新增 16 題），計畫 4 小時，實際 8–12 小時（Taylor 在 T19 的 Asana 評論，2026-11-23），每題約 30–45 分鐘，是估計的 2–3 倍。這個數字含找題、擬題、查證與轉成字元偏移。
- **`annotation_minutes` 低估很多**：23 題有填，合計 235 分鐘、中位數 10 分鐘。它只量到核對並寫入的時間，不能拿來估工時。
- **沒有分類型的工時**：上面的 8–12 小時沒有依類型拆開，「哪一類最費工」沒有數據。
- **目前的題數**（評測集 0.2.0，24 題，沒有退役的題目）：

  | 類型 | 現有 | dev | test | 48 題配額 | 還要標 |
  |---|---|---|---|---|---|
  | `terminology` | 4 | 3 | 1 | 6 | 2 |
  | `version` | 2 | 2 | 0 | 9 | 7 |
  | `interaction` | 8 | 6 | 2 | 9 | 1 |
  | `table` | 2 | 2 | 0 | 9 | 7 |
  | `multi_span` | 7 | 5 | 2 | 9 | 2 |
  | `unanswerable` | 1 | 1 | 0 | 6 | 5 |
  | 合計 | 24 | 19 | 5 | 48 | 24 |

- **統計力**：exact McNemar 的雙尾 p 值只看結果不同的題目。6 勝 0 負時 p = 0.031，5 勝 0 負時 p = 0.0625；test 是 20 題或 16 題，都要至少 6 題結果不同而且全部同一邊才低於 0.05。兩種規模都只能當描述性數據。

#### 比較的方案

以每題 30–45 分鐘估算還要標的題數。

| 方案 | 各類型配額（用詞／版本／交互／數值表／多段／無答案） | 還要標 | 估計工時 | 優點 | 缺點 |
|---|---|---|---|---|---|
| 維持 60 題 | 9／12／12／9／12／6 | 36 題 | 18–27 小時 | 不必改 | 工時超出剩餘的預算 |
| **48 題，版本與數值表各 9** | 6／9／9／9／9／6 | 24 題 | 12–18 小時 | 三個主軸類型的題數相同；數值表保留 9 題，因為 T20 的觀察是數據卡的內容無法從常識推出，是最依賴檢索的一類（v0 的 2 題都是虛構規則） | 版本題比原訂少 3 題 |
| 48 題，版本 12、數值表 6 | 6／12／9／6／9／6 | 24 題 | 12–18 小時 | 版本題維持原訂的題數，最貼近專案的目的 | 版本題要另外標舊版的位置（`old`），每題要做的事比較多；現在只有 2 題，要再標 10 題 |

#### 決定

1. 評測集縮為 48 題（dev 32／test 16），由人裁決（Taylor，2026-11-23）。
2. 配額採「版本與數值表各 9」：用詞落差 6、版本 9、規則交互 9、數值表 9、多段答案 9、無答案 6。每個類型都是 3 的倍數，48 題時 dev 與 test 剛好 2:1。
3. 里程碑改為 0.3.0（36 題，T31）→ 1.0.0（48 題，test 凍結，T38）。
4. 之後有需要再補到 60 題：配額改回原訂的分配，升次版號。
5. 各類型的數字是暫定的，之後可以調整（Taylor，2026-11-24）。優先順序是先拿到能證明 RAG 更快、更省、更準的證據；配額的分配不夠好時再修訂本節，不為了湊滿某個類型的配額而拖住實驗。

#### 影響

- **現有的 24 題**：不受影響。各類型的總數、dev、test 都沒有超過新配額；split 樣式不變，已經寫入的題目不會換 split。評測集的版本號不因這次修訂而改變。
- **validator**：`eval/harness/schema.py` 的 `QUOTAS` 還是 60 題的配額，要跟著改成上表，`tests/eval_harness/` 裡寫死配額數字的測試一起改。改完之前，`validate` 印出的配額分母是舊的，`--full-quota` 對照的也是 60 題；預設的檢查只看有沒有超過配額，不會擋標註，但版本、規則交互、多段答案、用詞落差超過新配額時不會報錯。
- **T31、T38**：T31 標到 36 題，T38 標到 48 題並凍結 test。T38 定版用的 `--full-quota` 要等 validator 的配額表改完才對得上。
- **分類型的分析**：每類的 test 只有 2–3 題，分類型的結果只做描述並寫明 n（plan.md 3.3 原本就這樣規定）。
- **其他文件**：`docs/plan.md` 的題數已由 PR #60 修改；`docs/glossary.md` 的配額表隨本次修訂更新。
