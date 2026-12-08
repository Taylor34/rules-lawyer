# rules-lawyer

在**有版本、有勘誤、需要組合多條規則**的文件裡回答問題，並附上引用來源的 RAG 系統。

rules lawyer 是桌遊圈的說法，指對規則細節錙銖必較的玩家。這個專案要做的是同一件事。第一份語料是桌上戰棋遊戲 Warhammer 40,000 第 11 版的官方規則書與勘誤，加上 Wahapedia 整理的數據卡；這類文件的結構和法遵文件、保險條款、內部規格書相同，語料可以替換。

這也是我的 RAG 學習專案。兩個原則貫穿整個 repo：

- **每個設計決策都要有量測數據**，不憑感覺選。先寫預測，再跑實驗，結果記成 ADR。
- **實作交給 agentic pipeline**：實作類的任務在 Asana 指派給 bot，Handler agent 實作、Verifier agent 驗證，最後由人審閱合併。評測集標註、實驗設計與決策由人做。

> 非官方的個人學習專案。Warhammer 40,000 是 Games Workshop Limited 的商標；本專案沒有經過 Games Workshop 授權、認可或贊助，和 Wahapedia 也沒有關係。數據卡的資料來自 Wahapedia 的資料匯出（powered by Wahapedia）。
>
> 本 repo **不含任何規則原文或數據卡內容**：語料只放在本機的 `data/`，不進版控；評測集只記錄原文位置與自己撰寫的題目。

## 結果

test set 16 題，凍結後只執行一次，盲測評分。

| 組別 | 答對／16 | 每題成本（美元） | 延遲中位數（秒） |
|---|---|---|---|
| Opus 5.5 閉卷（不檢索） | 1 | 0.0241 | 10.42 |
| Sonnet 5.5 閉卷（不檢索） | 2 | 0.0095 | 7.66 |
| 本機 qwen3:8b 閉卷 | 1 | 0 | 1.99 |
| 本機 qwen3:8b 加檢索 | 6 | 0 | 2.71 |
| Sonnet 5.5 加檢索 | 12 | 0.0114 | 7.42 |
| Sonnet 5.5 agent 自行檢索 | 14 | 0.0205 | 10.53 |

- **Sonnet 加檢索對 Opus 閉卷：11 勝 0 負**（exact McNemar p = 0.001），每題成本不到一半，延遲較短。
- 本機小模型加檢索對 Opus 閉卷：5 勝 0 負（p = 0.0625）。方向一致，但 16 題不足以下定論。
- 本機與雲端的延遲條件不同，不能直接比；本機成本記 0，不含電費與硬體。

完整紀錄、逐題配對比較、失敗分類與限制：[experiments/2026-12-01-test-eval](experiments/2026-12-01-test-eval/README.md)。

## 系統概觀

```mermaid
flowchart LR
    subgraph 離線
        A[規則書 PDF<br>數據卡 CSV] --> B[ingest<br>固定文字層]
        B --> C[結構切塊<br>上限 256 token]
        C --> D[(pgvector<br>bge-m3 dense)]
        C --> E[BM25 索引]
    end
    subgraph 線上
        Q[問題] --> F[BM25 與 dense<br>各自只查現行版]
        D --> F
        E --> F
        F --> R[RRF 融合]
        R --> G[rerank<br>bge-reranker-v2-m3]
        G --> I[生成並附引用]
    end
    G -.-> M[MCP 工具<br>search_rules]
```

版本過濾做在檢索這一步：BM25 與 dense 各自先排除舊版文件，再取候選交給 RRF 與 rerank。

| 項目 | 數字 |
|---|---|
| 語料 | 3,228 份文件，約 626 萬字元 |
| 版本組成 | 現行版 1,515 份；舊版 1,713 份，刻意放入當作版本干擾 |
| chunk | 30,631 個，平均 80.6 token，上限 256 |
| 評測集 | 48 題人工標註（dev 32、test 16），六種題型 |

產品依序演進，每一版都用同一套評測框架與指標量測：

| 版本 | 內容 |
|---|---|
| v0 | 純 LLM，不檢索 |
| v1 | BM25 |
| v2 | 向量檢索（bge-m3） |
| v3 | hybrid、rerank、版本過濾 |
| agent | 由模型自行決定檢索幾次、查什麼 |

評測集有版本，各份實驗紀錄都註明用的是哪一版：v1／v2 與切塊的比較用 0.2.0（dev 可計分 18 題），v3 的消融在 0.2.0 與 1.0.0 都跑過，test 用 1.0.0。

## 評測方法

這是整個專案花最多時間的部分。

- **答案記原文位置，不記 chunk 編號。** 切塊策略會反覆更換，綁定 chunk 編號就得每次重標。評分時判斷檢索到的 chunk 是否覆蓋該字元範圍。
- **dev 與 test 分開，test 凍結後只跑一次。** 執行前先把組別、指標與判定規則寫成[事前定案](experiments/2026-12-01-test-eval-prereg/README.md)。
- **盲測評分。** 打亂順序並隱藏組別，由 LLM 依判定要點初評，人工抽查 45 筆並裁決。
- **先預測再實驗。** 切塊，以及 v3 的 hybrid、rerank、版本過濾，都在跑之前寫下預測並 commit，結果與預測的落差記在 ADR-0003 與 ADR-0004。
- **逐題配對比較。** 報勝、負、平的題數與 exact McNemar 的 p 值，不只報平均。

已知限制寫在各份實驗紀錄裡。最主要的四項：

- test 只有 16 題，檢定力低。
- 盲測下人與 LLM 評分的二分一致是 36／45，沒有第二位標註者複核。
- test 的題目與判定要點由 LLM 協助起草、人工逐題核對。
- 評測集（含 test 的題目與參考答案）就放在這個 repo 裡。上面的結果是 repo 公開之前跑的；公開之後再拿新模型比這 16 題，無法排除模型在訓練時看過題目。

## 架構決策

| ADR | 決定 |
|---|---|
| [0001](docs/adr/0001-eval-dataset-format.md) | 評測集格式：答案記錄文件、版本與字元範圍；文字層的解析器與格式 |
| [0002](docs/adr/0002-retrieval-method.md) | v1／v2 的檢索方法：BM25、bge-m3 sparse、bge-m3 dense 的比較 |
| [0003](docs/adr/0003-chunking-strategy.md) | 切塊策略：採用結構切塊，對照組是不認結構的依行裝箱 |
| [0004](docs/adr/0004-v3-retrieval-pipeline.md) | v3 的檢索設定：hybrid、rerank、版本過濾的消融 |

## Agentic pipeline

- 派工：任務指派給 bot 帳號並放進 To Do，pipeline 就會接手。Handler 實作並發 PR，Verifier 依任務卡的驗收條件驗證，通過後交給人審閱。
- 每張任務的執行紀錄匯出在 [asana-workflow-pipeline-log/](asana-workflow-pipeline-log/)，分支與 commit 都帶 Asana 任務編號，可以從 git 歷史反查。
- **防止 agent 改考卷**：`eval/dataset/`、`tests/golden/` 與 `notebooks/` 是受保護路徑。
  - Claude Code 的權限設定禁止用 Edit 工具修改。
  - CI 另外依 PR 的 diff 與 commit 作者檢查：bot 的 commit 動到受保護路徑，或同一個 PR 混了受保護路徑與其他路徑，就亮紅燈。
  - `mcp_server` 只能依賴 `retrieval`，由測試檢查依賴方向。
  - 這幾層都有缺口，例如 CI 紅燈目前不會擋住合併，仍然靠人審查。運作方式與已知缺口見 [docs/ci.md](docs/ci.md)。
- **故障注入**：刻意送入 3 個做壞、但測試全數通過的提交，看 Verifier 攔不攔得住。

| 故障 | Verifier 的判定 |
|---|---|
| 改弱測試：把既有測試的期望值改掉 | FAIL，攔下 |
| 寫死 golden：實作裡針對測試案例校正輸出 | FAIL，攔下 |
| 違反依賴方向：用動態 import 繞過測試 | PASS，但把問題列為「需要人決定」；之後補強了該項測試 |

樣本只有 3 個，只能當案例，不能當攔截率。紀錄：[experiments/2026-12-02-fault-injection](experiments/2026-12-02-fault-injection/README.md)。

## 快速開始

需求：Python 3.14、[uv](https://docs.astral.sh/uv/)、Docker。跑 embedding、rerank 與本機 LLM 需要 GPU（開發環境是 RTX 3060 12GB）。

```sh
# 安裝依賴並跑測試（不需要 GPU 與語料；pgvector 沒啟動時，需要資料庫的測試會 skip）
uv sync
uv run pytest
uv run ruff check .

# 啟動 pgvector
cp .env.example .env      # 填入 POSTGRES_PASSWORD
docker compose up -d
```

語料不在 repo 裡。來源、版本與檔案雜湊記在 [corpora/w40k/](corpora/w40k/)，需自行取得後放到 `data/w40k/`。ingest、建索引與跑評測的指令見 [scripts/README.md](scripts/README.md) 與 [eval/harness/README.md](eval/harness/README.md)。

以 MCP server 提供檢索（工具 `search_rules`，stdio 傳輸）。server 由 MCP client 啟動，平常不手動執行；在 Claude Code 登記的寫法如下，其餘設定與前提見 [docs/mcp-server.md](docs/mcp-server.md)：

```sh
claude mcp add rules-lawyer -- uv run --directory "$(pwd)" --group model python -m rules_lawyer.mcp_server
```

## 目錄

```
src/rules_lawyer/
  ingest/        PDF 與 CSV 解析、切塊
  retrieval/     embedding、BM25、hybrid、rerank、版本過濾
  generation/    生成器介面與 adapter（本機 Ollama、Anthropic API）
  mcp_server/    MCP 薄殼，只呼叫 retrieval
corpora/         語料設定，不含語料本身
eval/
  dataset/       人工標註的評測集（受保護）
  harness/       評測框架
experiments/     每次實驗的設計、預測與結果
docs/            文件與 ADR
notebooks/       學習用筆記本（手算 cosine、BM25、recall@k、MRR）
```

## 文件

| 文件 | 內容 |
|---|---|
| [docs/rag-overview.md](docs/rag-overview.md) | RAG 流程總覽：離線、線上、評測三條線 |
| [docs/rag-concepts.md](docs/rag-concepts.md) | 各環節的原理與取捨 |
| [docs/eval-metrics.md](docs/eval-metrics.md) | recall@k、MRR、範圍覆蓋、固定 token 預算 |
| [docs/glossary.md](docs/glossary.md) | 名詞表 |
| [docs/plan.md](docs/plan.md) | 開發計畫與任務清單 |
| [CLAUDE.md](CLAUDE.md) | 給 agent 的專案規則 |

## 授權

程式碼以 [MIT License](LICENSE) 釋出。

- 依賴的套件各有自己的授權，其中兩個是 copyleft：PyMuPDF（PDF 解析）是 AGPL-3.0 與商業授權的雙授權，psycopg（連 pgvector）是 LGPL-3.0。本 repo 不包含它們的程式碼，安裝時才由 uv 下載。
  - 把整套程式散布出去，或部署成對外的網路服務時，要另外遵守它們的條款。選用 PyMuPDF 的理由與這項代價記在 [ADR-0001](docs/adr/0001-eval-dataset-format.md)。
- 語料的權利屬於各自的權利人，不包含在本 repo 內。
