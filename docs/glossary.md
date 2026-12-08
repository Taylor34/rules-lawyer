# 專有名詞說明

這份文件收錄本專案出現的 RAG 與檢索評測名詞，寫給剛接觸 RAG 的讀者。每個名詞的寫法固定：

1. 一句白話：它是什麼、解決什麼問題。
2. 必要時舉一個自己編的小例子（不引用規則書原文）。
3. **在本專案**：對應的任務編號（T##，見 [plan.md](plan.md) 第 5 節）、檔案或模組。

閱讀方式：

- 先看「名詞速查表」找到名詞，再點進該節。各節依 RAG 的流程排列，從頭讀下來就是一次完整的流程。
- 同一個名詞在 [檢索評分](eval-metrics.md)、[RAG 各環節說明](rag-concepts.md) 有詳細說明時，這裡只給簡短定義，並附上連結。
- 數字都註明出處。T16 的實測見 [experiments/2026-11-19-local-inference](../experiments/2026-11-19-local-inference/README.md)。
- 標「PR 審查中」的內容來自還沒合併的 PR：T15（PR #44）、T17（PR #45）、T27（PR #46）。預設值與檔名可能還會改，**以合併後為準**。
- 標「尚未決定」的是計畫裡有、但還沒有實作或還沒選定的東西。

## 名詞速查表

| 名詞 | 一句話 | 分組 |
|---|---|---|
| [RAG](#rag-檢索增強生成) | 先查資料、再讓 LLM 依資料作答 | 總覽 |
| [LLM](#llm-大型語言模型) | 會讀文字、寫文字的大型模型 | 總覽 |
| [token](#token) | 模型計算文字長度的單位 | 總覽 |
| [prompt](#prompt-提示) | 送給 LLM 的完整輸入 | 總覽 |
| [閉卷與開卷](#閉卷與開卷-closed-book-與-open-book) | 不給資料作答 vs. 給資料作答 | 總覽 |
| [baseline](#baseline-基準線) | 拿來比較的最簡單版本 | 總覽 |
| [產品版本 v0–v4](#產品版本-v0v4) | 本專案每一版換掉哪些環節 | 總覽 |
| [離線與線上](#離線與線上) | 事先建好索引 vs. 每次提問才跑 | 總覽 |
| [語料](#語料-corpus) | 要被檢索的整批文件 | 資料準備 |
| [解析](#解析-parsing-ingest) | 把 PDF、CSV 變成文字 | 資料準備 |
| [文字層](#文字層-text-layer) | 固定下來、當座標用的抽取文字 | 資料準備 |
| [sha256](#sha256-雜湊) | 檢查檔案有沒有變的指紋 | 資料準備 |
| [文件 ID](#文件-id) | 文件加版本的唯一名稱 | 資料準備 |
| [切塊、chunk](#切塊-chunking-與-chunk) | 把長文件切成檢索單位 | 資料準備 |
| [overlap](#overlap-重疊) | 相鄰 chunk 共用一段文字 | 資料準備 |
| [結構切塊](#結構切塊) | 依標題或條文切 | 資料準備 |
| [metadata](#metadata-中繼資料) | 附在文件或 chunk 上的結構化欄位 | 資料準備 |
| [干擾文件](#干擾文件-distractor) | 刻意留在語料裡的舊版文件 | 資料準備 |
| [向量](#向量-vector-與維度) | 一串數字，代表一段文字 | 向量化 |
| [embedding](#embedding-嵌入) | 把文字轉成向量 | 向量化 |
| [cosine 相似度](#cosine-相似度-與正規化) | 比兩個向量方向像不像 | 向量化 |
| [bge-m3](#bge-m3) | 本專案用的 embedding 模型 | 向量化 |
| [dense](#dense-稠密向量) | 每一維都有值的向量 | 向量化 |
| [sparse](#sparse-稀疏向量) | 只記重要詞權重的向量 | 向量化 |
| [ColBERT 多向量](#colbert-多向量) | 每個 token 一個向量；本專案不用 | 向量化 |
| [max_length 與 batch](#max_length-與-batch) | 每段最多幾個 token、一次送幾段 | 向量化 |
| [VRAM、fp16、OOM](#vram-fp16-與-oom) | 顯示卡記憶體、半精度、記憶體不足 | 向量化 |
| [索引](#索引-index) | 為了快速查找而建的資料結構 | 儲存與索引 |
| [pgvector](#pgvector) | 讓 PostgreSQL 能存向量、找最近鄰 | 儲存與索引 |
| [精確搜尋](#精確搜尋-與暴力-top-k) | 每一筆都比一次 | 儲存與索引 |
| [近似最近鄰、HNSW](#近似最近鄰-ann-與-hnsw) | 犧牲一點準確度換速度 | 儲存與索引 |
| [檢索、召回](#檢索-retrieval-與召回) | 從語料找出相關的 chunk | 檢索 |
| [查詢](#查詢-query) | 拿去檢索的那段文字 | 檢索 |
| [top-k](#top-k) | 只取前 k 名 | 檢索 |
| [BM25](#bm25) | 以關鍵字統計打分的經典方法 | 檢索 |
| [斷詞、IDF](#斷詞-tokenization-與-idf) | 文字切成詞；詞越少見越重要 | 檢索 |
| [向量檢索](#向量檢索-dense-retrieval) | 用 embedding 找意思相近的 chunk | 檢索 |
| [hybrid 檢索](#hybrid-檢索-混合檢索) | 關鍵字與向量兩路合併 | 檢索 |
| [RRF](#rrf-reciprocal-rank-fusion) | 只看排名的合併方法 | 檢索 |
| [版本過濾](#版本過濾-metadata-過濾) | 用 metadata 排除舊版內容 | 檢索 |
| [查詢改寫](#查詢改寫-query-rewriting) | 把問題改寫成好搜的樣子；兩週後再做 | 檢索 |
| [rerank](#rerank-重排序) | 對召回結果重新精排 | rerank |
| [bi-encoder 與 cross-encoder](#bi-encoder-與-cross-encoder) | 分開讀 vs. 一起讀 | rerank |
| [生成器、adapter](#生成器-generator-與-adapter) | 統一的作答介面與各家實作 | 生成 |
| [Ollama](#ollama-本機推論服務) | 在自己電腦上跑 LLM 的工具 | 生成 |
| [chat template](#chat-template-對話格式) | 每個模型自己的對話格式 | 生成 |
| [qwen3:8b](#qwen38b-本機-llm) | 本專案的本機 LLM | 生成 |
| [量化](#量化-quantization) | 壓縮數字的位元數換空間 | 生成 |
| [context 長度](#context-長度-num_ctx) | 模型一次能看的 token 總數 | 生成 |
| [KV cache](#kv-cache) | 模型為讀過的 token 留的中間結果 | 生成 |
| [思考模式](#思考模式-think) | 先想再答 | 生成 |
| [temperature、seed](#temperature-與-seed) | 控制隨機性，讓結果可重現 | 生成 |
| [引用](#引用-citation) | 回答標出依據哪一段 | 生成 |
| [prompt 版本](#system-prompt-與-prompt-版本) | 記錄用的是哪一版 prompt | 生成 |
| [拒答、虛構規則](#拒答與虛構規則) | 說查不到 vs. 編出不存在的規則 | 生成 |
| [正確段落對照組](#正確段落對照組) | 直接給正確段落，排除檢索的影響 | 生成 |
| [評測集](#評測集-eval-dataset) | 題目加標準答案，相當於考卷 | 評測 |
| [dev 與 test](#dev-與-test-split) | 調參用的題 vs. 最後驗收用的題 | 評測 |
| [題目類型](#題目類型) | 用詞落差、版本、規則交互等 | 評測 |
| [清楚版與模糊版](#清楚版與模糊版-題目) | 同一題的兩種問法 | 評測 |
| [位置、必要段落](#位置-span-必要段落-替代位置) | 答案在原文的哪一段 | 評測 |
| [recall@k](#recallk-召回率) | 前 k 名找回幾成答案 | 評測 |
| [MRR](#mrr) | 第一個正確答案排多前面 | 評測 |
| [範圍覆蓋](#範圍覆蓋-coverage-與門檻) | 答案的字元有幾成被取回的 chunk 蓋住 | 評測 |
| [固定 token 預算 recall](#固定-token-預算-recall) | 塞到預算為止再算 recall | 評測 |
| [版本干擾](#版本干擾) | 檢索結果裡有沒有舊版答案 | 評測 |
| [harness](#harness-評測框架) | 正式的評分程式 | 評測 |
| [golden](#golden-標準答案檔) | 事先確認正確的預期輸出 | 評測 |
| [健全性檢查](#健全性檢查-sanity-check) | 用答案原文當查詢，確認流程沒壞 | 評測 |
| [配對比較、McNemar](#配對比較-與-exact-mcnemar) | 逐題比勝負，再算是不是巧合 | 評測 |
| [答對率、2×2 表](#答對率-與-22-表) | 分開看找到沒、答對沒 | 評測 |
| [盲測評分](#盲測評分) | 評分時不知道是哪一版 | 評測 |
| [消融實驗](#消融實驗-ablation) | 一次拿掉一個元件看影響 | 評測 |
| [faithfulness、LLM-as-judge](#faithfulness-與-llm-as-judge) | 答案有沒有依據；用 LLM 當評審 | 評測 |
| [agentic RAG](#agentic-rag) | 讓 LLM 自己決定要不要查、查幾次 | 進階 |
| [多跳查詢](#多跳查詢-multi-hop) | 查完 A 才知道要查 B | 進階 |
| [tool use](#tool-use-工具呼叫) | LLM 呼叫外部函式 | 進階 |
| [MCP](#mcp-model-context-protocol) | 讓 agent 呼叫工具的標準協定 | 進階 |

## 在流程裡的位置

```mermaid
flowchart LR
    subgraph 離線["離線：建索引"]
        D["語料<br/>PDF、CSV"] --> T["解析<br/>固定文字層"]
        T --> C["切塊<br/>chunk＋metadata"]
        C --> E["embedding<br/>bge-m3 dense／sparse"]
        E --> I["索引<br/>pgvector、BM25"]
    end
    subgraph 線上["線上：回答問題"]
        Q["問題"] --> R["檢索<br/>BM25、向量、hybrid<br/>＋版本過濾"]
        R --> RR["rerank"]
        RR --> P["組 prompt"]
        P --> G["生成<br/>Ollama 執行 qwen3:8b"]
        G --> A["回答＋[n] 引用"]
    end
    I --> R
    R -. "recall@k" .-> V["評測"]
    A -. "答對率" .-> V
```

- 離線那一段只在語料或切塊方式改變時重跑；線上那一段每次提問都跑。
- 評測在兩個地方量：檢索完量「找到沒」，生成完量「答對沒」。
- 各環節更詳細的原理與業界做法見 [RAG 各環節說明](rag-concepts.md)，三條線的總覽圖見 [RAG 流程總覽](rag-overview.md)。

## 總覽

### RAG 檢索增強生成

RAG（Retrieval-Augmented Generation）是「先查資料、再作答」：回答前先從文件裡找出相關的幾段，連同問題一起交給 LLM，要它依這幾段回答。

- **解決什麼問題**：LLM 的知識在訓練時就固定了，不知道新版規則，也可能記錯。RAG 把閉卷考變成開卷考，答案可以附上出處讓人查證。
- **例子**：問「紅色單位能不能跳？」，系統先找到寫著「紅色單位永遠不能跳躍」的那一段，再讓 LLM 依這段回答「不能 [1]」。
- **在本專案**：整個專案就是一套 RAG。流程分離線、線上、評測三條線，見 [RAG 流程總覽](rag-overview.md)。

### LLM 大型語言模型

LLM（Large Language Model）是讀過大量文字、能依輸入寫出下一段文字的模型，負責 RAG 最後「寫出回答」那一步。

- **在本專案**：本機用 [qwen3:8b](#qwen38b-本機-llm)（T16 選定、T17 接上）；雲端模型在 T37 加入，需先通過 plan.md 4.3 的 C→B gate，用哪個模型尚未決定。

### token

token 是模型計算文字長度的單位，大約是一個英文詞的一部分或一個中文字。模型的輸入上限、計費、速度都用 token 算。

- **例子**：同一句「單位在移動後可以射擊」，在不同模型裡切出的 token 數可能不同，由各模型的 tokenizer（切 token 的程式）決定。
- **在本專案**：chunk 會記錄自己的 token 數，用來算[固定 token 預算 recall](#固定-token-預算-recall)（ADR-0001 第 11 節）。詳見 [檢索評分](eval-metrics.md) 的「檢索的輸出」。

### prompt 提示

prompt 是送給 LLM 的完整輸入：指示、問題，加上 RAG 檢索到的段落。

- **在本專案**：T17 的 `src/rules_lawyer/generation/prompt.py` 負責組 prompt（PR 審查中）。見 [system prompt 與 prompt 版本](#system-prompt-與-prompt-版本)。

### 閉卷與開卷 closed book 與 open book

閉卷是只給問題、不給任何資料，讓模型憑記憶作答；開卷是把檢索到的段落一起給它。比較兩者，才知道檢索到底幫了多少。

- **在本專案**：v0 就是閉卷（T18 本機、T37 雲端）。T17 的生成器在沒有傳入參考段落時，自動改用閉卷的 prompt（PR 審查中）。

### baseline 基準線

baseline 是拿來比較的最簡單做法。新方法要比 baseline 好，才證明它有用。

- **在本專案**：CLAUDE.md 的產品演進從「純 LLM baseline」開始，也就是 v0 閉卷作答；之後每一版都和前面的版本用同一套評測集比較。

### 產品版本 v0–v4

本專案每一版只換掉線上流程的一部分，其他不動，才能看出每個改動的效果。

| 版本 | 檢索 | 對應任務 |
|---|---|---|
| v0 | 不檢索，閉卷作答 | T18、T37 |
| v1 | [BM25](#bm25) | T26 |
| v2 | [向量檢索](#向量檢索-dense-retrieval) | T27、T28 |
| v3 | [hybrid](#hybrid-檢索-混合檢索)＋[版本過濾](#版本過濾-metadata-過濾)＋[rerank](#rerank-重排序) | T34–T36 |
| v4 | [agentic RAG](#agentic-rag) | T40、T42 |

完整的表見 [RAG 流程總覽](rag-overview.md) 的「各版本換掉哪些環節」。

### 離線與線上

離線是事先把語料處理好、建成索引，只在語料或切塊方式改變時重跑；線上是每次有人提問才跑的檢索與生成。

- **在本專案**：離線的程式在 `src/rules_lawyer/ingest/` 與 `src/rules_lawyer/retrieval/`，線上的在 `retrieval/`、`generation/`（T17，PR 審查中）與 `mcp_server/`。plan.md 3.1 規定檢索結果先存到 `data/`，換生成模型時只重跑生成。

## 資料準備

### 語料 corpus

語料是要被檢索的整批文件。

- **在本專案**：第一份語料是 Warhammer 40,000 11th edition 的規則（T07）。設定放 `corpora/w40k/`（來源、版本、生效日、sha256），語料本身放 `data/`，不進版控。新增語料只要加一份 corpus 設定，不改程式（CLAUDE.md）。

### 解析 parsing ingest

解析是把 PDF、CSV 這類檔案轉成純文字。ingest 泛指「把原始資料讀進系統」的整段處理，解析是其中第一步。

- **解決什麼問題**：PDF 的雙欄排版、表格、頁首頁尾，抽得不好會讓一條規則被切碎或混進雜訊，後面的步驟補救不了。
- **在本專案**：T08 比較 7 種解析器設定，選定 PyMuPDF 2.1（[experiments/2026-11-12-pdf-parser](../experiments/2026-11-12-pdf-parser/README.md)）；T11 實作 ingest，程式在 `src/rules_lawyer/ingest/`。datasheet 來自 Wahapedia 的 CSV 匯出，另外轉成文字。

### 文字層 text layer

文字層是從原始檔抽出來、之後**不再變動**的那份純文字。它像一把固定的尺，答案和 chunk 都用「第幾個字元到第幾個字元」標在這把尺上。

- **解決什麼問題**：解析器或參數一換，同一段原文的字元位置就會跑掉，評測集標的位置全部失效。先把文字固定，切塊方式換多少次都不必重標。
- **例子**：文字層是「紅色單位永遠不能跳躍。藍色單位可以。」，`[0, 11)` 就是第一句。
- **在本專案**：格式與定案的雜湊在 [ADR-0001](adr/0001-eval-dataset-format.md) 第 1 節；PDF 的抽取方式代號是 `pdf-text-v1`（`src/rules_lawyer/ingest/pdf.py`），datasheet 是 `datasheet-text-v1`。輸出在 `data/w40k/text/`。

### sha256 雜湊

sha256 是把任意檔案算成一串固定長度「指紋」的方法。檔案只要改一個位元，指紋就完全不同，所以用來確認「是不是同一份」。

- **在本專案**：語料檔、文字層、評測集都記 sha256（`corpora/w40k/SHA256SUMS`、ADR-0001 第 1 節）。T15 的配對比較會先比兩份結果的評測集 sha256，不同就拒絕比較（PR 審查中）。

### 文件 ID

文件 ID 是「哪份文件的哪個版本」的唯一名稱，格式 `<來源>:<種類>:<版次>@<版本>`。

- **例子**：`gw:core-rules:11th@2026-06-01`。舊版用另一個 ID，所以新舊兩份可以同時留在語料裡。
- **在本專案**：定義在 ADR-0001 第 2 節。評測集的位置、chunk 的來源都寫完整 ID。

### 切塊 chunking 與 chunk

切塊是把長文件切成一段段的檢索單位，切出來的每一段叫 chunk。檢索時比的是 chunk，不是整份文件。

- **解決什麼問題**：一個 chunk 只會變成一個向量。切太大，好幾個主題混在一起，什麼都像一點；切太小，又會失去上下文，例如只剩「每回合限用一次」，卻不知道在講哪個技能。
- **在本專案**：T22 設計實驗並先 commit 預測，T24、T25 各做一種切塊器，T30 比較，結果寫進 ADR-0003。兩種策略是依行裝箱與結構切塊，後者是主線、前者是對照組（[實驗設計](../experiments/2026-11-24-chunking/README.md)）。詳見 [RAG 各環節說明](rag-concepts.md) 的「② 切塊」。

### overlap 重疊

overlap 是讓相鄰兩個 chunk 共用一小段文字，避免一句話剛好被切在邊界上，兩邊都不完整。

- **例子**：每塊 100 字、overlap 20 字，第二塊就從第 81 個字開始。
- **在本專案**：rag-concepts.md 記錄業界起手式是 10～20% overlap；本專案要不要用尚未決定（T22）。

### 結構切塊

結構切塊是依文件本身的標題或條文來切，一條規則一個 chunk，而不是每幾百字切一刀。

- **在本專案**：rag-concepts.md 寫明「結構切塊看起來合理，但這是待驗證的預測，不是結論」，由 T22、T30 驗證。datasheet 的文字層已記錄每個段落的範圍（`sections`，ADR-0001 的「datasheet 文字層」），切塊時可以依段落切或丟掉段落。
- 進階做法 contextual retrieval（替 chunk 補一句上下文說明）與 parent-child（用小塊檢索、回傳大塊）只在 rag-concepts.md 提到，本專案沒有排入任務。

### metadata 中繼資料

metadata 是附在文件或 chunk 上的結構化欄位，例如版本、文件類型、生效日。

- **解決什麼問題**：新舊兩版的同一條規則意思幾乎一樣，向量分不出來；metadata 寫著「這是舊版」，就能直接排除。
- **在本專案**：`corpora/w40k/corpus.toml` 的 `edition`、`version`、`effective_date`、`kind`、`role`、`source_type` 等欄位，由 T11 在 ingest 時寫進文字層紀錄；T36 的[版本過濾](#版本過濾-metadata-過濾)以它為基礎。

### 干擾文件 distractor

干擾文件是刻意留在語料裡、已被取代的舊版文件，用來測試系統會不會拿舊版規則來回答。

- **在本專案**：`corpus.toml` 的 `role = "distractor"`，目前是 10th Core Rules 與 Wahapedia 10th 匯出（[corpora/w40k/README.md](../corpora/w40k/README.md)）；現行文件是 `role = "primary"`。評分時另外量[版本干擾](#版本干擾)。

## 向量化

### 向量 vector 與維度

向量是一串固定長度的數字，維度就是這串數字的個數。把文字變成向量後，就能用數學算兩段文字像不像。

- **例子**：`[0.2, -0.1, 0.7]` 是 3 維向量；bge-m3 的 dense 向量是 1,024 維。

### embedding 嵌入

embedding 是把文字轉成向量的過程，也指轉出來的向量。做這件事的模型叫 embedding 模型。意思相近的文字，轉出來的向量也相近。

- **解決什麼問題**：關鍵字搜尋要用詞相同才找得到，embedding 改成比對意思，用詞不同也找得到，甚至能用中文問題找英文段落。
- **在本專案**：模型是 [bge-m3](#bge-m3)。T16 的 cosine notebook（`notebooks/cosine.ipynb`）先手寫一次，T27 包成模組 `src/rules_lawyer/retrieval/embedding.py`（PR 審查中）。文件與查詢必須用同一個模型，換模型就要全部重算。詳見 [RAG 各環節說明](rag-concepts.md) 的「④ Embedding」。

### cosine 相似度 與正規化

cosine 相似度量兩個向量的夾角：方向越接近，分數越接近 1。正規化是把向量縮放成長度 1；兩個正規化後的向量直接相乘再加總（內積），結果就是 cosine。

- **例子**：`[1, 0]` 和 `[2, 0]` 長度不同，但方向一樣，cosine 是 1。
- **在本專案**：T16 的 notebook 用 numpy 手寫 cosine 與 top-k，結果和 bge-m3 官方套件一致；官方輸出存成 golden `tests/golden/cosine_topk.json`。T27 的 dense 向量建立時就已正規化，內積就是 cosine（PR 審查中）。

### bge-m3

北京智源研究院（BAAI）發布的 embedding 模型，把文字轉成向量。名稱裡的 M3 指三件事：

- **Multi-Linguality**：多語言，中文、英文都能用，也能用中文的問題找到英文的段落。
- **Multi-Granularity**：可以處理長輸入，上限 8,192 token。
- **Multi-Functionality**：文字只要經過模型一次，就能同時輸出三種表示：[dense](#dense-稠密向量)、[sparse](#sparse-稀疏向量)、[ColBERT 多向量](#colbert-多向量)。

**在本專案**：只用 dense 與 sparse（T27，`src/rules_lawyer/retrieval/embedding.py`，PR 審查中），不用 ColBERT。fp16 權重約 1.1GB VRAM（T16 實測）。

### dense 稠密向量

把整段文字壓縮成**一個固定長度的向量**。bge-m3 的 dense 向量是 1,024 維，每一維都有數值，所以叫「稠密」。

```
"單位在移動後可以射擊"  →  [0.021, -0.113, 0.087, …共 1,024 個數]
```

- **代表的意義**：整段文字的語意。向量裡每一維代表什麼，人看不出來。
- **相似度**：兩個向量正規化後取內積，也就是 [cosine 相似度](#cosine-相似度-與正規化)。T16 的 notebook 用 numpy 手寫這一步。
- **擅長**：同義詞、改寫。例如「移動後能不能開火」和「前進之後是否可以射擊」用字不同，但向量很接近。
- **弱點**：專有名詞、精確關鍵字。規則名稱、技能名、數字，有時會被「語意相近但其實不同」的段落蓋過。

### sparse 稀疏向量

每個 token 一個權重，只保留重要的 token，其他都是 0，所以叫「稀疏」。

```
"單位在移動後可以射擊"  →  {移動: 0.31, 射擊: 0.28, 單位: 0.12}
```

- **資料結構**：T27 用 `dict[int, float]`，鍵是 token id，值是權重。T27 的測試句平均每段只有 14–32 個非零 token。
  - 特殊 token（CLS、EOS、PAD、UNK）與權重 ≤ 0 的 token 不收。
  - 同一個 token 出現多次時取最大權重。
- **代表的意義**：這段文字靠哪些詞來辨識。內容看得懂，可以直接檢查。
- **相似度**：只看兩段**共同出現**的 token，把雙方的權重相乘再加總。T27 的 `sparse_dot` 就是這個運算，結果和 FlagEmbedding 官方的 `compute_lexical_matching_score` 相同。
- **擅長**：專有名詞、精確用詞。
- **弱點**：沒有共同的 token 就是 0 分，抓不到同義改寫。

**sparse 和 BM25 的差別**：兩者都是關鍵字比對，差在權重怎麼來。

- [BM25](#bm25) 的權重由統計公式計算：詞頻、這個詞在多少文件出現（[IDF](#斷詞-tokenization-與-idf)）、文件長度。
- bge-m3 sparse 的權重是模型**學出來的**，會看上下文判斷哪個詞重要，而且不需要另外斷詞。

### dense 與 sparse 比較

| | dense | sparse |
|---|---|---|
| 形式 | 1,024 維，全部有值 | token id → 權重，大多為 0 |
| 比對方式 | cosine（正規化後的內積） | 共同 token 的權重乘積和 |
| 強項 | 同義、改寫 | 專有名詞、精確用詞 |
| 可解釋性 | 低 | 高，看得到哪些詞貢獻了分數 |
| pgvector 型別（T28） | `vector` | `sparsevec` |
| T27 的驗證基準 | T16 的 golden（`tests/golden/`） | 官方函式的輸出（還沒有 sparse golden） |

**為什麼兩種都要**：兩者互補，dense 抓「意思相同」，sparse 抓「用字相同」。[hybrid 檢索](#hybrid-檢索-混合檢索)會把兩邊的分數或排名合併，要不要合併、怎麼合併，以實驗數據決定（T30 的 ADR-0002 比較 dense、sparse、BM25）。bge-m3 一次推論就產生兩種輸出，不必多跑一個模型，對 12GB VRAM 比較省。

### ColBERT 多向量

ColBERT 是替**每個 token 各留一個向量**、比對時逐 token 配對的做法，比 dense 細，但儲存與計算量大很多。

- **在本專案**：bge-m3 能輸出，但本專案不用（T27）。

### max_length 與 batch

- **max_length**：每段輸入最多取幾個 token，超過的部分會被截斷。T27 預設 2,048，會回報哪些輸入被截斷，不會默默截掉。
- **batch size**：一次送進 GPU 的段落數。T27 預設 8。
- **一個 batch 的 token 上限**：T16 實測發現，VRAM 峰值由一個 batch 的總 token 數決定，所以 T27 在建立設定時就檢查 `max_length × batch_size ≤ 16,384`，超過直接報錯，不等推論時才 OOM。

（T27 的數字：PR 審查中。）

### VRAM fp16 與 OOM

- **VRAM**：顯示卡上的記憶體。模型要放進 VRAM 才能用 GPU 算，放不下就只能變慢或失敗。本機是 RTX 3060 12GB（CLAUDE.md）。
- **fp16**：用 16 位元（半精度）存每個數字，比 32 位元省一半空間，品質幾乎不變。bge-m3 與 reranker 都以 `use_fp16=True` 載入（T16）。
- **OOM**（Out Of Memory）：記憶體不足，程式直接失敗。CLAUDE.md 要求模型推論設 `max_length` 等上限，就是為了避免 OOM。

## 儲存與索引

### 索引 index

索引是為了快速查找而事先建好的資料結構，就像書末的索引頁，不必每次從第一頁翻起。

- **在本專案**：v1 需要 BM25 索引，v2 需要向量索引（[RAG 流程總覽](rag-overview.md)）。

### pgvector

pgvector 是 PostgreSQL 資料庫的擴充套件，讓資料庫能存向量，並找出和查詢最接近的幾筆。

- **為什麼選它**：同一個資料庫裡既能存向量，又能用 SQL 做 [metadata](#metadata-中繼資料) 過濾，少維運一個系統（rag-concepts.md 的「⑤ 索引與儲存」）。
- **在本專案**：T03 用 Docker Compose 建好 pgvector 服務；T28 實作向量檢索，驗收條件是精確搜尋的 top-k 和 T16 的 numpy golden 一致。dense 用 `vector` 型別，sparse 用 `sparsevec` 型別。

### 精確搜尋 與暴力 top-k

精確搜尋是把查詢和**每一筆**資料都算一次相似度，再取前 k 名，又叫暴力（brute-force）搜尋。一定找得到真正最接近的，但資料量越大越慢。

- **在本專案**：T16 notebook 的「暴力 top-k」就是這個做法；語料只有數千 chunk，T28 用精確搜尋就夠（rag-concepts.md）。

### 近似最近鄰 ANN 與 HNSW

近似最近鄰（Approximate Nearest Neighbor）是只查「可能相關的區域」，用一點準確度換大幅加速。HNSW 是其中一種常見的索引，用多層的圖把相近的向量連起來。

- **例子**：找最近的便利商店，不必量全市每一家的距離，只看附近幾條街就好，偶爾會漏掉稍遠但其實更近的那家。
- **在本專案**：目前不用。HNSW 的 100 萬筆合成向量 benchmark 排在兩週後（plan.md 第 6 節）。

## 檢索

### 檢索 retrieval 與召回

檢索是依問題從語料裡找出相關的 chunk，並依相關程度排名。召回特指「先多撈一批候選」的第一階段，之後再交給 [rerank](#rerank-重排序) 精排。

- **在本專案**：檢索邏輯一律寫在 `src/rules_lawyer/retrieval/`，不寫進 MCP tool handler（CLAUDE.md）。

### 查詢 query

查詢是實際拿去檢索的那段文字，通常就是使用者的問題。

- **在本專案**：T15 的 harness 把每題的[清楚版或模糊版](#清楚版與模糊版-題目)當查詢，傳給檢索器（PR 審查中）。

### top-k

top-k 是只取排名前 k 名的結果。k 越大越容易包含答案，但交給 LLM 的文字也越多。

- **在本專案**：T15 的 harness 預設看 k = 1、3、5、10（PR 審查中）。詳見 [檢索評分](eval-metrics.md)。

### BM25

BM25 是經典的關鍵字檢索方法：查詢裡的詞在一段文字中出現越多、而且越少見，這段文字的分數越高；文字太長會被扣一點分。

- **例子**：查「跳躍」，一段提到「跳躍」三次的短段落，會贏過只提到一次的長段落。
- **參數**：`k1` 控制詞頻的效果多快飽和（出現 10 次不會是出現 1 次的 10 倍分），`b` 控制文字長度扣分的程度。
- **在本專案**：v1 的檢索方法。T21 選定 `bm25s==0.3.16`、`lucene` 變體、`k1=1.5`、`b=0.75`，並用三個手算例子核對（`notebooks/bm25.ipynb`）；T26 包成正式模組。題目是中文、語料是英文，BM25 只比得到題目裡夾帶的英文術語；T21 決定不翻譯，把 BM25 當弱對照組（依據見 `experiments/2026-11-24-bm25-selection/README.md`）。

### 斷詞 tokenization 與 IDF

- **斷詞**：把文字切成一個個詞，BM25 才能數詞頻。英文大致依空白切，中文要另外處理。本專案用 bm25s 的預設斷詞（T21 決定）：轉小寫、拿掉英文停用詞、不做 stemming；中文不另外斷詞，一整串中文會變成一個對不上英文語料的詞。
- **IDF**（Inverse Document Frequency，逆文件頻率）：一個詞出現在越少文件裡，權重越高。「的」到處都有，幾乎不加分；少見的技能名才有辨識力。

### 向量檢索 dense retrieval

向量檢索是把問題也轉成向量，找出向量最接近的 chunk，比的是意思而不是字面。

- **在本專案**：v2 的檢索方法，T27（embedding）＋T28（pgvector）。

### hybrid 檢索 混合檢索

hybrid 檢索是關鍵字（BM25 或 sparse）與向量兩路各撈一批，再合併成一份排名。兩者的錯誤類型互補：向量弱在專有名詞，關鍵字弱在同義改寫。

- **在本專案**：v3 的檢索方法，T34 實作；結果寫進 ADR-0004（T39）。詳見 [RAG 各環節說明](rag-concepts.md) 的「⑦ 召回」。

### RRF reciprocal rank fusion

RRF 是合併多份排名的方法：每份排名裡，名次越前面給的分越高，把各份的分數加總後重新排名。只看名次、不看原始分數，所以兩路分數的尺度不同也能合併。

- **例子**：某段在 BM25 排第 1、在向量排第 3，另一段兩邊都排第 2，RRF 依名次換算的分數加總後決定誰在前。
- **在本專案**：T33 在 notebook 手寫，與 `ranx` 的融合結果比對；T34 的 hybrid 是否用 RRF 由實驗決定，尚未決定。

### 版本過濾 metadata 過濾

版本過濾是依 [metadata](#metadata-中繼資料) 硬性排除不該出現的內容，例如已被取代的舊版規則。

- **解決什麼問題**：舊版與新版的同一條規則，向量幾乎一樣，只靠相似度分不出來。
- **在本專案**：T36，由人自己寫正式版，再交給 verifier 驗收（plan.md 2.4）。屬於 v3。

### 查詢改寫 query rewriting

查詢改寫是先把使用者口語、含糊的問題改寫成較適合檢索的形式，例如補全術語、拆成子問題。常見手法還有 multi-query（產生多個問法再合併結果）、HyDE（先讓 LLM 寫一段假想答案，再拿去檢索）。

- **在本專案**：目前不做，排在兩週後；這十天改以 T40 的三組 agent 對照取代（plan.md 第 6、9 節）。

## rerank

### rerank 重排序

rerank 是把召回的一批候選，用更準但更慢的模型重新打分、重新排名，只留前幾名交給 LLM。

- **例子**：先用篩子撈出 50 筆，再由專人一筆筆細看，挑出最好的 5 筆。
- **在本專案**：T35 整合 reranker，屬於 v3；效益由 T39 的[消融實驗](#消融實驗-ablation)判斷。T16 實測的模型是 `BAAI/bge-reranker-v2-m3`，fp16 權重約 1,083 MiB，以 `max_length` 1,024、batch 16 推論一個 batch（16 組 query–passage）耗時 1.23 秒。T35 最後用哪個模型以該任務為準。
- **限制**：rerank 只能重排已經召回的候選，召回階段沒撈到的段落救不回來。[ADR-0002](adr/0002-retrieval-method.md) 記錄，需要 3 個以上必要段落的 8 題，BM25、sparse、dense 三種方法都是 0 題命中，而 rerank 不是針對這個問題的；這類題目怎麼處理在 T32 決定。

### bi-encoder 與 cross-encoder

- **bi-encoder**：問題與文件**各自**轉成向量再比，文件的向量可以事先算好，所以快。embedding 檢索就是這種。
- **cross-encoder**：把問題和文件**放在一起**讀，直接輸出相關分數。看得到兩者之間的關係，所以準，但每一組都要重算，無法對整個語料跑。reranker 是這種。

所以實務上分兩階段：bi-encoder 先多撈，cross-encoder 再精排。詳見 [RAG 各環節說明](rag-concepts.md) 的「⑧ Rerank」。

## 生成

### 生成器 generator 與 adapter

生成器是「給問題和參考段落，回傳答案」的統一介面：`generate(question, contexts) -> Answer`。adapter 是這個介面的各種實作，每種對應一個模型來源。呼叫端只依賴介面，換模型只改設定。

- **例子**：同一個插座規格（介面），可以插檯燈或電風扇（adapter）。
- **在本專案**：T17（plan.md 3.1），程式在 `src/rules_lawyer/generation/`（PR 審查中）。
  - `ollama`：本機 adapter，呼叫 [Ollama](#ollama-本機推論服務)。
  - `fake`：假 adapter，不呼叫模型、回傳可預期的回答，給下游（T18、T29）的單元測試用，不需要 GPU。
  - 雲端 adapter 在 T37 加入。
  - 設定範例：`{"adapter": "ollama", "model": "qwen3:8b", "num_ctx": 8192, "seed": 0}`。

### Ollama 本機推論服務

**Ollama 是跑模型的工具，[qwen3:8b](#qwen38b-本機-llm) 是被跑的模型**，關係就像播放器和影片檔。Ollama 在自己的電腦上下載、載入、執行開源 LLM，在背景以服務的形式執行，對外提供 HTTP API。

- **版本與執行方式**：v0.40.16，以 systemd 使用者服務常駐，位址 `127.0.0.1:11434`（T16）。
- **T17 怎麼呼叫**：
  - 用 `/api/chat` 介面，送出 system 與 user 訊息，拿回回答與 token 統計。
  - 程式在 `src/rules_lawyer/generation/ollama.py`，只用標準函式庫發 HTTP 請求，沒有加依賴。
- **T16 選它的主要原因**：Linux 發佈檔自帶 CUDA 函式庫，解壓到使用者目錄就能用 GPU。不必在 WSL 裡裝 Linux NVIDIA 驅動（CLAUDE.md 禁止），也不必替 Docker 設定 NVIDIA runtime。
- **用起來要注意的地方**：
  - 它會依可用 VRAM 自動決定預設 context 長度，在這張卡上只有 4,096，太短。所以 T17 每次呼叫都明確指定 `num_ctx`。
  - 模型閒置一段時間後會自動卸載，下次呼叫要重新載入，第一題會比較慢。T17 驗證時一題延遲 4.15 秒，其中 3.74 秒是在載入模型。

### chat template 對話格式

每個模型訓練時用的對話格式不同（哪裡是系統指示、哪裡是使用者、哪裡是模型的回答）。Ollama 的 `/api/chat` 會自動套用模型自己的格式，所以換模型時程式不用改。

### qwen3:8b 本機 LLM

阿里巴巴 Qwen 團隊的開源模型 Qwen3，用的是 80 億參數的版本。Ollama 的命名格式是 `模型名:tag`，冒號後面的 tag 表示規格。

| 名詞 | 意思 | 本專案的值 |
|---|---|---|
| 8b | 參數量 80 億（實際 8.2B），屬於 RTX 3060 放得下的中小型模型 | — |
| [量化](#量化-quantization) | 把權重從 16 位元壓縮到更少位元，換取更小的檔案與 VRAM，代價是品質略降 | Q4_K_M（平均約 4 位元，模型檔 5.2GB，是 Ollama 的預設 tag） |
| [context](#context-長度-num_ctx)（`num_ctx`） | 一次能看的 token 總數，問題、檢索段落、回答都算在內 | 模型最多支援 40,960；T17 預設 8,192 |
| [思考模式](#思考模式-think)（`think`） | Qwen3 可以先輸出一段思考過程再回答 | T17 預設關閉 |
| [temperature、seed](#temperature-與-seed) | 控制隨機程度與固定隨機數 | T17 預設 temperature 0、seed 0 |
| `num_predict` | 回答最多生成幾個 token，避免回答失控撐滿 context | T17 預設 1,024（PR 審查中） |

T16 也考慮過 `qwen3.5:9b`（Q4_K_M 6.6GB），比較大、VRAM 餘裕較少；兩者的品質比較等 v0 評測後再做。

### 量化 quantization

量化是用更少的位元存每個數字，換取更小的檔案與記憶體，代價是準確度略降。

- **例子**：把 0.123456 存成 0.12，省空間，但有一點誤差。
- **在本專案有兩種用法，不要混淆**：
  - **LLM 權重的量化**：qwen3:8b 用 Q4_K_M，平均約 4 位元（T16）。
  - **向量的量化**：壓縮索引裡的向量以節省成本，只在 rag-concepts.md 的「工作量分布」提到，本專案沒有排入任務。

### context 長度 num_ctx

context 長度（又稱 context window）是模型一次能看的 token 總數，問題、檢索段落、回答全部算在內。超過的部分會被截掉，模型就看不到。

- **在本專案**：Ollama 用 `num_ctx` 設定。qwen3:8b 最多支援 40,960，T17 預設 8,192，理由見下方的 VRAM 實測。

### KV cache

KV cache 是模型為已讀過的每個 token 保留的中間結果，生成下一個 token 時不必重算。context 越長，KV cache 佔的 VRAM 越多。T16 實測每多 1k context 約多 140 MiB。

**context 長度與 VRAM**：bge-m3、reranker、qwen3:8b 三者同時常駐時（T16）：

| num_ctx | 整卡用量 | 結果 |
|---|---|---|
| 8,192 | 約 10.4–10.9GB | 正常，速度和單獨使用相差 3% 以內；**T17 的預設** |
| 16,384 | 約 11.6–11.8GB | 速度沒變慢，但只剩約 0.4–0.7GB 餘裕 |
| 32,768 | 卡在約 12GB 上限 | 放不下，三個元件都變慢 |

8,192 context 時生成速度約每秒 51 token。

### 思考模式 think

Qwen3 可以先輸出一段思考過程再回答，可能答得比較好，但比較慢、token 也比較多。

- **在本專案**：T17 預設關閉。T17 驗證時開過一次：同一題回答本身只有幾個 token，思考卻用掉約 120 token。要不要預設開啟，還沒有數據，已開成 IceBox 建議：等 v0／v1 有答對率之後，兩種各跑一組再決定。

### temperature 與 seed

temperature 控制輸出的隨機程度，越低越固定；seed 固定隨機數。兩者都固定時，同樣的輸入會得到同樣的輸出，實驗才能重跑比對。

- **在本專案**：plan.md 3.3 規定生成固定 temperature 與 seed；T17 預設 temperature 0、seed 0。

### 引用 citation

引用是在回答裡標出「這句話依據哪一段」，讓人可以回頭查證，也讓除錯時分得出「沒撈到」和「撈到沒用上」。

- **例子**：參考段落編號 `[1]`、`[2]`，回答寫「紅色單位不能跳躍 [1]」。
- **在本專案**：T17 的 prompt 要求模型用 `[n]` 標引用，解析時接受 `[1]`、`[1][3]`、`[1, 3]`，超出範圍的編號忽略（`generation/prompt.py`，PR 審查中）。每段參考文字可以帶[原文位置](#位置-span-必要段落-替代位置)，T41 依原文位置自動計算引用正確率。

### system prompt 與 prompt 版本

system prompt 是放在對話最前面、規定模型角色與行為的指示；prompt 版本是 prompt 文字的版本號，實驗記錄靠它分辨用的是哪一版。

- **在本專案**：T17 的 system prompt 要求先給裁定、再簡短說明，資料不足時說不足、不要猜；prompt 文字一改就把 `PROMPT_VERSION` 加一（PR 審查中）。

### 拒答與虛構規則

- **拒答**：模型表示查不到或無法回答。資料真的不夠時，拒答是正確行為。
- **虛構規則**：模型編出語料裡不存在的規則，業界常稱 hallucination（幻覺）。RAG 要求「只依提供的段落作答」，就是為了減少這種情況。
- **在本專案**：T20 的評分標籤是「答對、答錯、用錯版本、拒答、虛構規則」（ADR-0001 第 8 節）。無答案題答「查不到」而且沒有自行編答案，才算答對。

### 正確段落對照組

正確段落對照組是不經過檢索、直接把標準答案所在的段落交給 LLM。如果這樣還答錯，問題就在生成，不在檢索。

- **在本專案**：T29 的對照組（rag-concepts.md 的「⑨ 組裝與生成」）。

## 評測

### 評測集 eval dataset

評測集是一批題目加上人標的標準答案，相當於考卷。每次改動都用同一份考卷打分，結果才能比較。

- **在本專案**：`eval/dataset/w40k.toml`，格式見 [ADR-0001](adr/0001-eval-dataset-format.md)，loader 與 validator 在 `eval/harness/`（T12）。**受保護**：任何人或 bot 都不得自行修改（CLAUDE.md）。答案記原文位置，不記 chunk ID，也不存規則原文。

### dev 與 test split

split 是把題目分成兩組：dev 用來調參、反覆試；test 留到最後才跑一次，用來驗收。test 如果拿來調參，分數就會偏高、不再可信。

- **在本專案**：每個類型內依 `id` 順序套用「dev、dev、test」，出題當下就確定（ADR-0001 第 6 節）。48 題時 dev 32、test 16（原訂 60 題，2026-11-23 修訂），test 在 T43 之前不跑。

### 題目類型

依「主要想測什麼」替每題標一個類型，分析時才看得出系統在哪類題目上弱。

| 類型 | 意思 | 48 題配額 |
|---|---|---|
| `terminology`（用詞落差） | 題目用詞和文件不同，例如俗稱、中文譯名 | 6 |
| `version`（版本） | 新舊版答案不同 | 9 |
| `interaction`（規則交互） | 要組合 2 條以上規則推論 | 9 |
| `table`（數值表） | 答案是表格或數據卡的數值 | 9 |
| `multi_span`（多段答案） | 答案分在 2 處以上 | 9 |
| `unanswerable`（無答案） | 語料裡沒有答案 | 6 |

出處：ADR-0001 第 5 節。

### 清楚版與模糊版 題目

同一題寫兩種問法：清楚版用規則書的英文術語、條件寫完整；模糊版用玩家口語或中文俗稱。兩者的分數差距，代表系統對提問方式有多敏感。

- **例子**：清楚版「Red unit 在 Move 之後可以 Hop 嗎？」，模糊版「紅的走完還能跳嗎？」。
- **在本專案**：欄位 `question_clear`、`question_vague`，選填英文版 `question_en`（ADR-0001 第 7 節）。T15 的 harness 分開計分、分開彙總（PR 審查中）。

### 位置 span 必要段落 替代位置

- **位置**：答案在[文字層](#文字層-text-layer)上的字元範圍 `[start, end)`，左閉右開，`end` 本身不算。
- **必要段落**：回答一題必須找到的段落，一題可以有好幾段。
- **替代位置**：同一條規則在別處的重述（例如勘誤），找到任一處都算。
- **舊版位置**：舊版答案所在的段落，用來量[版本干擾](#版本干擾)。

詳見 [檢索評分](eval-metrics.md) 的「題目與答案」與 ADR-0001 第 3 節。

### recall@k 召回率

recall@k 是「前 k 名裡找回了幾成正確答案」。它只量檢索，不量答對沒。

- **例子**：正確答案有 2 段，前 3 名裡出現 1 段，recall@3 = 0.5。
- **在本專案**：主要檢索指標之一。以文件 ID 計的版本由 T14 在 `notebooks/metrics.ipynb` 手寫並和 `ranx` 比對；本專案正式用的是以[範圍覆蓋](#範圍覆蓋-coverage-與門檻)判定命中的版本（T15）。詳見 [檢索評分](eval-metrics.md)。

### MRR

MRR（Mean Reciprocal Rank）看「第一個正確答案排在第幾名」：第 1 名得 1 分、第 2 名得 1/2、沒找到得 0，再對所有題目取平均。

- **在本專案**：T14 手寫並和 `ranx` 比對。詳見 [檢索評分](eval-metrics.md)。

### 範圍覆蓋 coverage 與門檻

範圍覆蓋是「答案的字元有幾成落在取回的 chunk 範圍裡」。本專案的答案是字元範圍，不是 chunk ID，所以要用覆蓋率判斷有沒有找到。門檻是覆蓋率要多少才算找到。

- **例子**：答案是第 100 到 200 字，取回的 chunk 蓋住第 80 到 220 字，覆蓋率 1.0。
- **在本專案**：門檻有兩種，1.0（完全覆蓋，主要指標）與 0.5（診斷答案被切斷）。規則定義在 ADR-0001 第 11 節，T14 手算 golden，T15 實作（`eval/harness/scoring.py`，PR 審查中）。計算步驟見 [檢索評分](eval-metrics.md) 的「覆蓋率怎麼算」。

### 固定 token 預算 recall

固定 token 預算 recall 不取固定的前 k 名，而是依排名累加 chunk 的 token 數，塞到預算為止，再算 recall。

- **解決什麼問題**：chunk 越大越容易蓋住答案，只看 recall@k 會偏袒大 chunk；但大 chunk 放進 prompt 很佔 token。固定預算把這個代價算進來。
- **在本專案**：切塊實驗（T22、T30）的主要指標。T15 預設預算 512、1,024、2,048（PR 審查中）。截斷規則見 [檢索評分](eval-metrics.md) 的「固定 token 預算的截斷規則」。

### 版本干擾

版本干擾是檢索結果裡出現了舊版答案的段落。舊版內容被撈上來，LLM 就可能照舊版回答。

- **在本專案**：有舊版答案（`old`）的題目另外報受干擾的題數，以及找到的舊版段落比例（ADR-0001 第 11 節，2026-11-12 修訂）。T15 的輸出欄位 `old`（PR 審查中）。

### harness 評測框架

harness 是正式的評分程式：讀評測集、呼叫檢索器、算分數、輸出報告。

- **在本專案**：`eval/harness/`，說明見 [eval/harness/README.md](../eval/harness/README.md)。T12 做了 loader 與 validator；T15 加上 `score`（跑評測）、`sanity`（[健全性檢查](#健全性檢查-sanity-check)）、`compare`（[配對比較](#配對比較-與-exact-mcnemar)）三個指令（PR 審查中）。harness 不自己檢索，由呼叫端傳入檢索函式；同樣的輸入重跑，輸出逐字相同，並記錄設定雜湊與評測集版本。

### golden 標準答案檔

golden 是事先確認正確的「輸入 → 預期輸出」，讓程式的測試去比對。golden 不能用待測程式自己的輸出來做，否則程式有 bug 時，標準答案也跟著錯。

- **在本專案**：`tests/golden/` 是受保護路徑，只能由人修改。
  - `span_coverage.json`：T14 手算的 12 個範圍覆蓋案例，T15 必須全部通過。
  - `cosine_topk.json`：T16 用 bge-m3 官方套件算出的 cosine 與 top-k，T27、T28 依它驗收。
- 詳見 [檢索評分](eval-metrics.md) 的「T14 怎麼確認評分算得對」。

### 健全性檢查 sanity check

健全性檢查是用一定會成功的情況測試整條流程有沒有接錯。

- **例子**：直接拿答案原文去搜尋，如果連這樣都找不到，問題不在檢索方法好不好，而是流程哪裡壞了。
- **在本專案**：T15 的 `sanity` 指令原本用每個必要段落的原文當查詢，recall@1 至少要 0.95（plan.md T15 說明）。2026-11-30 起合格判定改成「chunk 自我檢索」：以涵蓋必要段落的 chunk 放進索引的文字當查詢，第 1 名是它（或評測集的替代位置）的比例至少 0.95；段落原文當查詢的 recall@1 照樣算出，只當描述。原因是 chunk 遠大於段落的切法上，段落原文只是 chunk 的一小段，舊定義分不出檢索器有沒有壞（說明見 [eval/harness/README.md](../eval/harness/README.md)）。它也是 C→B gate 的條件之一（plan.md 4.3）。

### 配對比較 與 exact McNemar

配對比較是兩個系統在**同一批題目**上逐題比：A 對 B 錯是勝、A 錯 B 對是負、兩邊一樣是平。exact McNemar 檢定只看結果不同的題，算出「勝負差這麼多是不是可能只是巧合」的機率（p 值）。

- **例子**：10 題裡 A 勝 6 題、負 0 題，p 值是 0.031，不太像巧合；勝 5 負 0 時 p 值是 0.063。
- **在本專案**：plan.md 3.3、ADR-0001 第 11 節。T15 的 `compare` 指令與 `eval/harness/stats.py` 實作，結果和 `scipy.stats.binomtest` 相同（PR 審查中）。test 只有 20 題，檢定力有限，所以以勝負題數與個案為主，p 值為輔。

### 答對率 與 2×2 表

答對率量最終回答，和只量檢索的 recall 分開看。2×2 表把每題依「檢索有沒有命中」和「有沒有答對」分成四格，用來判斷問題出在哪一段。

| | 答對 | 答錯 |
|---|---|---|
| 檢索命中 | 正常 | 問題在生成 |
| 檢索沒命中 | 模型本來就知道或猜中 | 問題在檢索 |

- **在本專案**：答對的定義是每個判定要點都成立、而且沒有出現 `must_not` 的說法（ADR-0001 第 8 節）。v0 由 T20 評分，test 的完整 2×2 表在 T43。

### 盲測評分

盲測評分是評分時打亂順序、隱藏答案來自哪一版系統，避免評分者偏心自己期待的版本。

- **在本專案**：plan.md 3.3、ADR-0001 第 11 節；T20、T43 用這種方式人工評分。

### 消融實驗 ablation

消融實驗是一次拿掉一個元件，看分數掉多少，藉此判斷每個元件的貢獻。

- **例子**：完整 v3 拿掉 rerank 後 recall 沒變，就代表 rerank 在這份語料上幫助不大。
- **在本專案**：T39 的 v3 消融實驗，結果寫進 ADR-0004；reranker 的效益也由它判斷。

### faithfulness 與 LLM-as-judge

- **faithfulness**：答案是否有提供的段落支持，而不是模型自己補的。屬於生成層的指標。
- **LLM-as-judge**：用另一個 LLM 當評審來評分，省人工，但要先和人工評分校準。
- **在本專案**：兩者都只在 rag-concepts.md 提到；LLM-as-judge 與人工標註校準排在兩週後（plan.md 第 6 節）。目前評分由人做。

## 進階

### agentic RAG

agentic RAG 是讓 LLM 自己決定要不要查、查什麼、查幾次，而不是固定只檢索一次。代價是延遲、成本與行為較難預測。

- **在本專案**：v4。T40 比較三組：不檢索、固定一次檢索、agent 自行決定檢索，並記錄檢索軌跡、token、延遲。詳見 [RAG 各環節說明](rag-concepts.md) 的「延伸：agentic RAG」。

### 多跳查詢 multi-hop

多跳查詢是需要查好幾次、而且下一次查什麼要看上一次的結果。

- **例子**：問「紅色單位移動後能不能射擊？」，先查到「紅色單位算是步兵」，才知道要再查「步兵移動後的射擊規則」。
- **在本專案**：多跳強化與 15–20 題多跳題排在兩週後（plan.md 第 6 節），屆時評測集新增題目類型（ADR-0001 第 5 節）。

### tool use 工具呼叫

tool use 是讓 LLM 在作答過程中呼叫外部函式（例如「搜尋規則」），拿到結果後再繼續回答。agentic RAG 就是靠它實現。

- **在本專案**：T40 讓雲端模型用 tool use 呼叫檢索。

### MCP Model Context Protocol

MCP 是讓 agent 呼叫外部工具的標準協定。把檢索包成 MCP server 之後，任何支援 MCP 的 agent 都能直接使用。

- **在本專案**：最終形式是 MCP server（CLAUDE.md）。T42 做薄殼，提供 `search_rules` 工具，程式放 `src/rules_lawyer/mcp_server/`。依賴方向固定：`mcp_server` 只能依賴 `retrieval`，檢索邏輯不寫在 tool handler 裡。
