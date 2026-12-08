# 2026-11-24 v1／v2 檢索實驗（dev）：結果表與配對比較（T30a）

- Asana 任務：T30a 跑 v1／v2 實驗（dev）：結果表與配對比較（GID 1220853385967438）
- 執行日期：2026-11-24；執行者：Claude Code（claude-opus-5-5，Asana pipeline 的 Handling Agent）
- 實驗設計：[experiments/2026-11-24-chunking/README.md](../2026-11-24-chunking/README.md)（T22）。控制變因照第 3 節，指標照第 4 節，數字照第 5 節。
- 這份文件**只有數字與事實描述**：不比較哪個設定較好、不決定採用哪一個，也沒有套用 T22 第 4 節的判定規則。解讀在 T30。
- 本檔不含語料原文、題目或回答。score／sanity／compare 的輸出放 `data/runs/v1v2/`，回答檔放 `data/answers/v1v2/`，都不進版控；這裡只寫位置、ID 與數字。
- 只跑 dev，沒有跑 test。

## 1. 七個設定

| 設定 | 切塊 | token 上限 | 檢索器 | `--retriever` | `--retriever-params` |
|---|---|---|---|---|---|
| s1-bm25 | S1（切塊器 B，T25） | 256 | BM25（T26，參數照 T21） | `scripts.experiment_retrievers:bm25` | `{"chunker": "s1"}` |
| s1-dense | S1 | 256 | bge-m3 dense（T28，精確搜尋） | `scripts.experiment_retrievers:dense` | `{"chunker": "s1"}` |
| s1-sparse | S1 | 256 | bge-m3 sparse（T28，精確搜尋） | `scripts.experiment_retrievers:sparse` | `{"chunker": "s1"}` |
| f2-bm25 | F2（切塊器 A，T24） | 256 | BM25 | `scripts.experiment_retrievers:bm25` | `{"chunker": "f2"}` |
| f2-dense | F2 | 256 | bge-m3 dense | `scripts.experiment_retrievers:dense` | `{"chunker": "f2"}` |
| f2a-bm25 | F2（補充組） | 99 | BM25 | `scripts.experiment_retrievers:bm25` | `{"chunker": "f2", "limit": 99}` |
| f2a-dense | F2（補充組） | 99 | bge-m3 dense | `scripts.experiment_retrievers:dense` | `{"chunker": "f2", "limit": 99}` |

- 每個設定跑一次 `score`，查詢版本、前 k 名與 token 預算都用 harness 的預設值：清楚版與模糊版；k 是 1、3、5、10；預算 512、1024、2048；門檻 1.0 與 0.5。檢索每次回傳 100 筆（BM25 與 sparse 只回傳分數大於 0 的，可能較少）。
- token 的算法：bge-m3 的 tokenizer，不含特殊 token；上限含前綴（T22 2.1、2.4）。
- BM25：`BM25Config()` 的預設值（`lucene`、`k1=1.5`、`b=0.75`、bm25s 的預設斷詞），索引的文字是 chunk 放進 prompt 的文字（前綴加範圍內的原文）。中文題目直接查，不翻譯（T21）。
- dense、sparse：一組 chunk 一張 pgvector 表（`rules_lawyer.chunks_<chunker>_<limit>`），精確搜尋，不建近似索引。embedding 是 `BAAI/bge-m3`、fp16、`max_length` 512、`batch_size` 32，chunk 與查詢用同一個設定。
- 沒有在 dev 上調任何參數；看了結果之後也沒有改切塊、檢索或生成的參數。

## 2. 補充組 f2a 的 token 上限

**f2a 用的上限是 99**：全語料 chunk 的平均 token 數是 80.41，s1 是 80.62，相差 **−0.26%**（不超過 5%）。

找上限的方式：只跑切塊器、看全語料 chunk 的平均長度，不跑評測（T22 第 4 節「補充組」）。在平均落在 s1 的 ±5%（76.59–84.65）的上限裡，取平均最接近 s1 的那一個。

| F2 的上限 | chunk 數 | 平均 token 數 | 與 s1（80.62）相差 |
|---|---|---|---|
| 90 | 35,570 | 71.68 | −11.1% |
| 95 | 32,799 | 76.30 | −5.4% |
| 96 | 32,246 | 77.32 | −4.1% |
| 97 | 31,681 | 78.39 | −2.8% |
| 98 | 31,168 | 79.40 | −1.5% |
| **99** | **30,676** | **80.41** | **−0.26%** |
| 100 | 30,170 | 81.46 | +1.0% |
| 110 | 26,279 | 90.97 | +12.8% |
| 120 | 23,479 | 99.78 | +23.8% |
| 256（f2） | 10,164 | 208.23 | +158.3% |

## 3. 環境

| 項目 | 版本或設定 |
|---|---|
| repo | 從 `origin/develop` `b5320e4` 開的分支 `feat/1220853385967438-v1-v2-experiment` |
| GPU | RTX 3060 12GB（WSL2） |
| bm25s | 0.3.16 |
| FlagEmbedding、torch、transformers | 1.4.2、2.15.0+cu132、5.23.0 |
| pgvector | 0.8.7（`pgvector/pgvector:0.8.7-pg18-trixie`） |
| Ollama、生成模型 | 0.40.16、`qwen3:8b`（Q4_K_M，digest `500a1f067a9f…`），temperature 0、seed 0 |

VRAM：bge-m3（fp16）約 1.1GB，qwen3:8b 約 5GB；T16 實測兩者可以同時常駐（`experiments/2026-11-19-local-inference/README.md`）。這次沒有另外量 VRAM。

## 4. 簡易生成

本機 Ollama 的 `qwen3:8b`，temperature 0、seed 0，只跑清楚版。三份回答檔：正確段落對照組、s1-bm25 的前 5 名、s1-dense 的前 5 名。回答不評分（5.12 只列題數、失敗數、token 與延遲）。

## 5. 結果

下面各節由 `experiments/2026-11-24-v1-v2/report.py` 從 `data/runs/v1v2/`、`data/answers/v1v2/` 產生（重現方式見第 6 節），除了表前的說明之外沒有手改數字。

### 5.1 評測集、文字層與 chunk 的雜湊

- 評測集：`eval/dataset/w40k.toml` 0.2.0，sha256 `1e82e38e76fdeef06d22d721aec8a52ef040dd44f25ab12071cee3ccb86d7d9f`
- 文字層的總雜湊：`450eab0d294e4e5f5ddbfef47cec47fbd7ad4150d8e31fb70a0975b34b3f56dd`
- dev 可計分 18 題、必要段落 42 個

| chunk 集合 | 切塊器 | 上限 | chunk 數 | chunk 集合的雜湊 | 超過上限的塊數 | embedding 被截斷的 chunk 數 | pgvector 表 |
|---|---|---|---|---|---|---|---|
| s1 | s1 | 256 | 30,631 | `fca36a131383bab6c1ee2c0ffebeb7d402955e346793c14ac07cda59f12cd8b2` | 0 | 0 | `rules_lawyer.chunks_s1_256` |
| f2 | f2 | 256 | 10,164 | `c0daf5db2dce2914c945c93de95d781f803c71858da4460af51bf95e69914465` | 0 | 0 | `rules_lawyer.chunks_f2_256` |
| f2a | f2 | 99 | 30,676 | `c43e3867b6b136fd396679134cc790f32d31608be7cd595406e5219793042a7a` | 0 | 0 | `rules_lawyer.chunks_f2_99` |

### 5.2 chunk 的數量與 token 長度分布

| chunk 集合 | chunk 數 | 平均 | 中位數 | p90 | 最大 | 平均與 s1 相差 |
|---|---|---|---|---|---|---|
| s1 | 30,631 | 80.62 | 60 | 185 | 256 | +0.00% |
| f2 | 10,164 | 208.23 | 232 | 254 | 256 | +158.29% |
| f2a | 30,676 | 80.41 | 87 | 98 | 99 | -0.26% |

### 5.3 結果表

每格是「命中題數（recall）」，n = 18。

| 設定 | config_hash | 輸出檔 |
|---|---|---|
| s1-bm25 | `d5a8dc83326438b826c2ce2db731b28f7f1e9bc3aff0dbc77a7dc9bccb25fe65` | `data/runs/v1v2/s1-bm25.json` |
| s1-dense | `8491f1a77e60300e399e5fed9cc902422956d78484a11a394fcac82dcc3c2b0d` | `data/runs/v1v2/s1-dense.json` |
| s1-sparse | `e5636e2e14d27c6e0b8f5531f3ef85503fc7a0d9162e01b17d8a1e14072ce106` | `data/runs/v1v2/s1-sparse.json` |
| f2-bm25 | `8e32ae52f2a759a8cdd8c58288d17aa866668e15846e2817c36ecfc0913af01e` | `data/runs/v1v2/f2-bm25.json` |
| f2-dense | `4339b6c949a13ea130e04c713ca7ee7261021372d2f0eec2dfa28341d6d2c4f8` | `data/runs/v1v2/f2-dense.json` |
| f2a-bm25 | `868765ad7479da029d0d5d422049d9cb5c455f49e530b6e71a1b5264a14ce0b2` | `data/runs/v1v2/f2a-bm25.json` |
| f2a-dense | `3c87074fcb5c59a7ae06bf3786961d70bc4a98858b890137069692b4e7ce43e6` | `data/runs/v1v2/f2a-dense.json` |

#### clear，門檻 1.0（n = 18）

| 設定 | tokens=512 | tokens=1024 | tokens=2048 | k=1 | k=3 | k=5 | k=10 |
|---|---|---|---|---|---|---|---|
| s1-bm25 | 0（0.000） | 3（0.167） | 3（0.167） | 0（0.000） | 0（0.000） | 1（0.056） | 4（0.222） |
| s1-dense | 3（0.167） | 5（0.278） | 6（0.333） | 2（0.111） | 3（0.167） | 5（0.278） | 6（0.333） |
| s1-sparse | 2（0.111） | 4（0.222） | 4（0.222） | 1（0.056） | 3（0.167） | 3（0.167） | 4（0.222） |
| f2-bm25 | 0（0.000） | 0（0.000） | 1（0.056） | 0（0.000） | 0（0.000） | 0（0.000） | 2（0.111） |
| f2-dense | 1（0.056） | 1（0.056） | 2（0.111） | 1（0.056） | 1（0.056） | 2（0.111） | 2（0.111） |
| f2a-bm25 | 0（0.000） | 0（0.000） | 1（0.056） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2a-dense | 1（0.056） | 1（0.056） | 3（0.167） | 1（0.056） | 1（0.056） | 1（0.056） | 1（0.056） |

#### clear，門檻 0.5（n = 18）

| 設定 | tokens=512 | tokens=1024 | tokens=2048 | k=1 | k=3 | k=5 | k=10 |
|---|---|---|---|---|---|---|---|
| s1-bm25 | 0（0.000） | 3（0.167） | 3（0.167） | 0（0.000） | 0（0.000） | 1（0.056） | 4（0.222） |
| s1-dense | 3（0.167） | 5（0.278） | 6（0.333） | 2（0.111） | 3（0.167） | 5（0.278） | 6（0.333） |
| s1-sparse | 2（0.111） | 4（0.222） | 5（0.278） | 1（0.056） | 3（0.167） | 3（0.167） | 5（0.278） |
| f2-bm25 | 0（0.000） | 0（0.000） | 2（0.111） | 0（0.000） | 0（0.000） | 1（0.056） | 3（0.167） |
| f2-dense | 1（0.056） | 2（0.111） | 4（0.222） | 1（0.056） | 1（0.056） | 4（0.222） | 4（0.222） |
| f2a-bm25 | 0（0.000） | 0（0.000） | 3（0.167） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2a-dense | 3（0.167） | 3（0.167） | 5（0.278） | 1（0.056） | 3（0.167） | 3（0.167） | 3（0.167） |

#### vague，門檻 1.0（n = 18）

| 設定 | tokens=512 | tokens=1024 | tokens=2048 | k=1 | k=3 | k=5 | k=10 |
|---|---|---|---|---|---|---|---|
| s1-bm25 | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| s1-dense | 0（0.000） | 1（0.056） | 1（0.056） | 0（0.000） | 1（0.056） | 1（0.056） | 1（0.056） |
| s1-sparse | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2-bm25 | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2-dense | 1（0.056） | 1（0.056） | 1（0.056） | 0（0.000） | 1（0.056） | 1（0.056） | 1（0.056） |
| f2a-bm25 | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2a-dense | 1（0.056） | 1（0.056） | 1（0.056） | 0（0.000） | 0（0.000） | 1（0.056） | 1（0.056） |

#### vague，門檻 0.5（n = 18）

| 設定 | tokens=512 | tokens=1024 | tokens=2048 | k=1 | k=3 | k=5 | k=10 |
|---|---|---|---|---|---|---|---|
| s1-bm25 | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| s1-dense | 0（0.000） | 1（0.056） | 1（0.056） | 0（0.000） | 1（0.056） | 1（0.056） | 1（0.056） |
| s1-sparse | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2-bm25 | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2-dense | 1（0.056） | 1（0.056） | 1（0.056） | 0（0.000） | 1（0.056） | 1（0.056） | 1（0.056） |
| f2a-bm25 | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） | 0（0.000） |
| f2a-dense | 1（0.056） | 1（0.056） | 1（0.056） | 0（0.000） | 0（0.000） | 1（0.056） | 1（0.056） |

### 5.4 配對比較（預算 1024、門檻 1.0、清楚版）

| A 對 B | 勝 | 負 | 平（都命中） | 平（都未命中） | exact McNemar p | 勝的題目 | 負的題目 | 都命中的題目 |
|---|---|---|---|---|---|---|---|---|
| s1-bm25 對 f2-bm25 | 3 | 0 | 0 | 15 | 0.25 | w40k-002、w40k-007、w40k-019 | 無 | 無 |
| s1-dense 對 f2-dense | 4 | 0 | 1 | 13 | 0.125 | w40k-002、w40k-003、w40k-007、w40k-019 | 無 | w40k-004 |
| s1-bm25 對 f2a-bm25 | 3 | 0 | 0 | 15 | 0.25 | w40k-002、w40k-007、w40k-019 | 無 | 無 |
| s1-dense 對 f2a-dense | 4 | 0 | 1 | 13 | 0.125 | w40k-002、w40k-003、w40k-007、w40k-019 | 無 | w40k-004 |
| s1-dense 對 s1-bm25 | 2 | 0 | 3 | 13 | 0.5 | w40k-003、w40k-004 | 無 | w40k-002、w40k-007、w40k-019 |
| s1-sparse 對 s1-bm25 | 1 | 0 | 3 | 14 | 1 | w40k-004 | 無 | w40k-002、w40k-007、w40k-019 |
| s1-dense 對 s1-sparse | 1 | 0 | 4 | 13 | 1 | w40k-003 | 無 | w40k-002、w40k-004、w40k-007、w40k-019 |

### 5.5 必要段落的切斷率

必要段落的主要位置是否完整落在單一 chunk 內（不靠檢索）。

| chunk 集合 | 完整落在一塊 | 跨兩塊以上 | 切斷率 |
|---|---|---|---|
| s1 | 40 | 2 | 0.048（2/42） |
| f2 | 38 | 4 | 0.095（4/42） |
| f2a | 32 | 10 | 0.238（10/42） |

### 5.6 S1 在條文或段落內部又切開的 chunk

| 文件 | 條文或段落數 | 其中切成 2 塊以上的 | 這些條文或段落的 chunk 數 | 接續的塊（part ≥ 2） | 不屬於條文的 chunk |
|---|---|---|---|---|---|
| 10th Core Rules | 0 | 0 | 0 | 0 | 150 |
| 11th Core Rules | 152 | 41 | 109 | 68 | 6 |
| Rules Updates | 0 | 0 | 0 | 0 | 3 |
| datasheet（10th） | 15,397 | 594 | 1,288 | 694 | 0 |
| datasheet（11th） | 13,581 | 513 | 1,093 | 580 | 0 |
| 合計 | 29,130 | 1,148 | 2,490 | 1,342 | 159 |

### 5.7 S1：必要段落落在接續的塊

依 S1 裡和必要段落主要位置重疊的 chunk 分類；「找到」是預算 1024、門檻 1.0、清楚版。

| 分類 | 段落數 | s1-bm25 找到 | s1-dense 找到 | s1-sparse 找到 |
|---|---|---|---|---|
| 不屬於任何條文（section 空值） | 1 | 0/1（0.000） | 0/1（0.000） | 0/1（0.000） |
| 只落在第 1 塊 | 37 | 8/37（0.216） | 17/37（0.459） | 13/37（0.351） |
| 落在接續的塊（重疊的 chunk 有 part ≥ 2） | 4 | 3/4（0.750） | 3/4（0.750） | 3/4（0.750） |

### 5.8 依必要段落的來源分開

段落層級：找到的必要段落數／該來源的段落數（預算 1024、門檻 1.0、清楚版）。

| 設定 | 11th Core Rules（n = 34） | Rules Updates（n = 1） | datasheet（11th）（n = 7） |
|---|---|---|---|
| s1-bm25 | 7（0.206） | 0（0.000） | 4（0.571） |
| s1-dense | 14（0.412） | 0（0.000） | 6（0.857） |
| s1-sparse | 12（0.353） | 0（0.000） | 4（0.571） |
| f2-bm25 | 6（0.176） | 0（0.000） | 5（0.714） |
| f2-dense | 8（0.235） | 0（0.000） | 4（0.571） |
| f2a-bm25 | 3（0.088） | 1（1.000） | 5（0.714） |
| f2a-dense | 7（0.206） | 1（1.000） | 5（0.714） |

題目層級：命中題數／該組題數（預算 1024、門檻 1.0、清楚版）。

| 設定 | 必要段落全在 Core Rules／Rules Updates（n = 13） | 含 datasheet 段落（n = 5） |
|---|---|---|
| s1-bm25 | 2 | 1 |
| s1-dense | 4 | 1 |
| s1-sparse | 3 | 1 |
| f2-bm25 | 0 | 0 |
| f2-dense | 1 | 0 |
| f2a-bm25 | 0 | 0 |
| f2a-dense | 1 | 0 |

### 5.9 版本干擾

每格是「受干擾的題數／有舊版段落的題數；找到的舊版段落／舊版段落數」，門檻 1.0。

#### clear

| 設定 | tokens=512 | tokens=1024 | tokens=2048 | k=1 | k=3 | k=5 | k=10 |
|---|---|---|---|---|---|---|---|
| s1-bm25 | 0/7；0/8 | 0/7；0/8 | 1/7；1/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 1/7；1/8 |
| s1-dense | 2/7；2/8 | 2/7；2/8 | 4/7；4/8 | 0/7；0/8 | 2/7；2/8 | 3/7；3/8 | 4/7；4/8 |
| s1-sparse | 2/7；2/8 | 2/7；2/8 | 2/7；2/8 | 0/7；0/8 | 2/7；2/8 | 2/7；2/8 | 2/7；2/8 |
| f2-bm25 | 0/7；0/8 | 0/7；0/8 | 1/7；1/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 1/7；1/8 |
| f2-dense | 2/7；2/8 | 2/7；2/8 | 4/7；4/8 | 0/7；0/8 | 2/7；2/8 | 3/7；3/8 | 4/7；5/8 |
| f2a-bm25 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| f2a-dense | 3/7；3/8 | 3/7；4/8 | 3/7；4/8 | 0/7；0/8 | 2/7；2/8 | 3/7；3/8 | 3/7；3/8 |

#### vague

| 設定 | tokens=512 | tokens=1024 | tokens=2048 | k=1 | k=3 | k=5 | k=10 |
|---|---|---|---|---|---|---|---|
| s1-bm25 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| s1-dense | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| s1-sparse | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| f2-bm25 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| f2-dense | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| f2a-bm25 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 | 0/7；0/8 |
| f2a-dense | 1/7；1/8 | 1/7；1/8 | 1/7；2/8 | 0/7；0/8 | 1/7；1/8 | 1/7；1/8 | 1/7；1/8 |

### 5.10 回傳的 token 總數不足 2048 的題數

每題檢索回傳的全部結果（最多 100 筆）的 token 數加總，小於 2048 的題數。

| 設定 | clear | vague | 回傳筆數的最小值（clear／vague） |
|---|---|---|---|
| s1-bm25 | 0 | 16 | 75／0 |
| s1-dense | 0 | 0 | 100／100 |
| s1-sparse | 0 | 8 | 100／0 |
| f2-bm25 | 0 | 15 | 76／0 |
| f2-dense | 0 | 0 | 100／100 |
| f2a-bm25 | 0 | 16 | 94／0 |
| f2a-dense | 0 | 0 | 100／100 |

### 5.11 sanity（s1）

| 檢索器 | recall@1 | 找到／段落數 | 合格（≥ 0.95） | 結束碼 | config_hash |
|---|---|---|---|---|---|
| s1-bm25 | 0.7143 | 30/42 | 否 | 1 | `001e307539e1585173128c5f120e10460dcac07e4b3e79b653e0ed2ca011e65c` |
| s1-dense | 0.5476 | 23/42 | 否 | 1 | `2319030be3c6ef72437daeddd1b5c904ed8a4f7cf1a91022fc8eee440798e7bf` |
| s1-sparse | 0.8333 | 35/42 | 否 | 1 | `de711d12a3dcdb88785dfa0d2d7b0c9c542c220eab31cc1b690432ba8899806f` |

### 5.12 回答檔

| 回答檔 | system | config_hash | 題數 | 回答數 | 失敗數 | 到達生成上限 | prompt token | completion token | 延遲總和（秒） | 平均 | 中位數 | 最大 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `data/answers/v1v2/oracle.json` | oracle-passages | `96c12b0238adf938ac13e5496e0481824667eb99c70ccc8e0ac6ff7f579e5f28` | 19 | 18 | 0 | 0 | 4956 | 1478 | 31.5 | 1.8 | 1.5 | 5.1 |
| `data/answers/v1v2/s1-bm25-top5.json` | top-k | `336acb992908b32f1532996a9fc7316930c055d788d23bcae813f1c559fd989a` | 19 | 19 | 0 | 0 | 14377 | 1592 | 33.8 | 1.8 | 1.8 | 3.5 |
| `data/answers/v1v2/s1-dense-top5.json` | top-k | `397c54549a3beefad5d4598f796bb2175b6488dce90552d38208842221f6fa0b` | 19 | 19 | 0 | 0 | 19460 | 1858 | 40.8 | 2.1 | 1.9 | 5.5 |

### 5.13 說明

- 「必要段落的切斷率」：必要段落的主要位置（不是替代位置）不是完整落在同一個 chunk 的範圍內，就算切斷。
- 「S1 在條文或段落內部又切開的 chunk」：條文或段落是 S1 的 `section`（同一份文件裡 `section.start` 相同的 chunk），「切成 2 塊以上」是 `parts ≥ 2`。
- 「S1：必要段落落在接續的塊」：取 S1 裡和必要段落主要位置有重疊的 chunk；其中有任何一塊的 `part ≥ 2` 就算落在接續的塊，全部都是 `section` 空值就算不屬於任何條文，其餘是只落在第 1 塊。
- 「依必要段落的來源分開」：來源依文件 ID 分（`gw:core-rules:11th`、`gw:rules-updates`、`wahapedia:11th`）。題目層級的「含 datasheet 段落」是至少一個必要段落在 datasheet 的題目。
- 「版本干擾」：harness 的 `summary.variants.<版本>.metrics.<截斷>.1.0.old`。
- 「回傳的 token 總數」：每題 `results` 的 `tokens` 加總，不受截斷影響。模糊版的 BM25 與 sparse 有題目一筆結果也沒有回傳（回傳筆數的最小值是 0）。
- 「sanity」：每個必要段落以主要位置的原文為查詢，排名第 1 的結果讓這個段落「找到」就算命中（門檻 1.0、合格線 0.95，harness 預設）。結束碼照實記錄：三個都是 1（不合格）。任務卡不要求合格。
- 「回答檔」：題數是 dev、ready 的題數（19）；正確段落對照組不作答無答案題，所以回答數是 18。token 是 Ollama 回報的 prompt 與 completion token 總數。

## 6. 重現方式

在 repo 根目錄執行。前提：`data/w40k/text` 有文字層（總雜湊 `450eab0d…`）、pgvector 服務在執行且 `.env` 有連線設定、Ollama 有 `qwen3:8b`、`eval/dataset/w40k.toml` 的 sha256 是 `1e82e38e…`。

```sh
D=eval/dataset/w40k.toml
R=scripts.experiment_retrievers
T=scripts.text_layers:provider
V=data/runs/v1v2
mkdir -p $V/index $V/sanity $V/compare data/answers/v1v2

# 1. 建索引（要 GPU 與 pgvector，一組約 2 分鐘）
uv run --group model python scripts/build_vector_index.py --chunker s1 --out $V/index/chunks_s1_256.json
uv run --group model python scripts/build_vector_index.py --chunker f2 --out $V/index/chunks_f2_256.json
uv run --group model python scripts/build_vector_index.py --chunker f2 --limit 99 --out $V/index/chunks_f2_99.json

# 2. score（BM25 不需要 GPU；dense、sparse 要 GPU 與第 1 步的索引）
uv run --group model python -m eval.harness score $D --retriever $R:bm25   --retriever-params '{"chunker": "s1"}' --out $V/s1-bm25.json
uv run --group model python -m eval.harness score $D --retriever $R:dense  --retriever-params '{"chunker": "s1"}' --out $V/s1-dense.json
uv run --group model python -m eval.harness score $D --retriever $R:sparse --retriever-params '{"chunker": "s1"}' --out $V/s1-sparse.json
uv run --group model python -m eval.harness score $D --retriever $R:bm25   --retriever-params '{"chunker": "f2"}' --out $V/f2-bm25.json
uv run --group model python -m eval.harness score $D --retriever $R:dense  --retriever-params '{"chunker": "f2"}' --out $V/f2-dense.json
uv run --group model python -m eval.harness score $D --retriever $R:bm25   --retriever-params '{"chunker": "f2", "limit": 99}' --out $V/f2a-bm25.json
uv run --group model python -m eval.harness score $D --retriever $R:dense  --retriever-params '{"chunker": "f2", "limit": 99}' --out $V/f2a-dense.json

# 3. compare（預算 1024、門檻 1.0、清楚版）
for pair in s1-bm25:f2-bm25 s1-dense:f2-dense s1-bm25:f2a-bm25 s1-dense:f2a-dense \
            s1-dense:s1-bm25 s1-sparse:s1-bm25 s1-dense:s1-sparse; do
  a=${pair%%:*}; b=${pair##*:}
  uv run --group model python -m eval.harness compare $V/$a.json $V/$b.json \
      --token-budget 1024 --threshold 1.0 --variant clear > $V/compare/${a}_vs_${b}.json
done

# 4. sanity（結束碼另存成 .exit）
for fn in bm25 dense sparse; do
  uv run --group model python -m eval.harness sanity $D --retriever $R:$fn \
      --retriever-params '{"chunker": "s1"}' --text-layers $T --out $V/sanity/s1-$fn.json
  echo $? > $V/sanity/s1-$fn.exit
done

# 5. answer（本機 Ollama 的 qwen3:8b，只跑清楚版）
A="--adapter ollama --model qwen3:8b --temperature 0 --seed 0 --variant clear"
uv run --group model python -m eval.harness answer $D $A --oracle --text-layers $T \
    --out data/answers/v1v2/oracle.json
uv run --group model python -m eval.harness answer $D $A --retriever $R:bm25 \
    --retriever-params '{"chunker": "s1"}' --top-k 5 --text-layers $T --out data/answers/v1v2/s1-bm25-top5.json
uv run --group model python -m eval.harness answer $D $A --retriever $R:dense \
    --retriever-params '{"chunker": "s1"}' --top-k 5 --text-layers $T --out data/answers/v1v2/s1-dense-top5.json

# 6. 第 5 節的表格
PYTHONPATH=. uv run --group model python experiments/2026-11-24-v1-v2/report.py
```

- score、sanity、compare 的輸出不含時間戳記，重跑逐字相同（BM25 已用 `cmp` 確認，見任務 log）；dense 與 sparse 用到 GPU 的 fp16 推論，換環境可能有微小差異。
- 回答檔含 `created_at` 與延遲，重跑不會逐字相同；temperature 與 seed 固定。
- f2a 的上限 99 是第 2 節找出來的；要重找上限只需要切塊，不必跑評測。

## 7. 限制

- dev 可計分 18 題、42 個必要段落，偏向 11th Core Rules（34 個）。datasheet 的段落只有 7 個（5 題），Rules Updates 只有 1 個。
- 只跑一次；dense、sparse 的 embedding 是 GPU 的 fp16 推論。
- 回答沒有評分。

## 8. 補充分析（T30，2026-11-26）

寫 ADR-0002、ADR-0003 時補的個案與段落層級分析放在 [supplement.md](supplement.md)，表格由 [supplement.py](supplement.py) 產生。它只讀第 6 節第 2 步的 score 輸出，沒有重跑檢索。
