# MCP server：search_rules

rules-lawyer 以 MCP server 提供檢索能力（T42），給 Claude Code 或其他 agent 呼叫。目前只有一個工具 `search_rules`。

- 程式：`src/rules_lawyer/mcp_server/`（薄殼），檢索本身在 `src/rules_lawyer/retrieval/search.py`。
- 傳輸：stdio。由 client（例如 Claude Code）啟動 server 程序，一個 client 一個程序。

## 檢索設定

v3 的預設設定 C8（[v3 實驗設計](../experiments/2026-11-26-v3/README.md) 第 2 節與 5.5 節），和 `scripts.experiment_retrievers:rerank` 用下列參數時相同：

| 環節 | 設定 |
|---|---|
| 切塊 | 切塊器 B（S1），token 上限 256（含前綴） |
| 檢索 | BM25 與 bge-m3 dense 各取 100 筆，RRF（k 60）融合，融合後留 100 筆 |
| rerank | bge-reranker-v2-m3 重排融合後的 100 筆 |
| 版本過濾 | 開啟，只留 `corpora/w40k/corpus.toml` 的 `current_edition`（目前是 11th）的文件 |

工具沒有版次參數，一律只查現行版。

## 前提

- `docker compose up -d` 啟動 pgvector，而且已經用 `scripts/build_vector_index.py --chunker s1 --limit 256` 建好 `chunks_s1_256`（含 `edition` 欄位）。
- `data/w40k/text` 有 ingest 產生的文字層（或用 `RULES_LAWYER_TEXT_ROOT` 指到別的位置）。文字層要和建索引時相同：server 第一次查詢時會重新切塊，並和索引表記錄的 chunk 集合雜湊比對，不同就報錯。
- GPU（VRAM 見下方），以及 dependency group「model」（`uv run --group model`）。

## 啟動

在 repo 根目錄：

```sh
uv run --group model python -m rules_lawyer.mcp_server
```

| 參數 | 說明 |
|---|---|
| `--corpus PATH` | 語料設定，預設 `corpora/w40k/corpus.toml` |
| `--text-root PATH` | 文字層根目錄，預設環境變數 `RULES_LAWYER_TEXT_ROOT`，再來是 `<data_root>/text` |
| `--preload` | 啟動後立刻在背景讀資料、切塊、連 pgvector，不等第一次查詢。模型仍在第一次查詢時載入（T42 實測：預載完成後第一次呼叫 8.0 秒） |

- 這個指令會停在那裡等 client 從 stdin 送訊息，平常不直接手動執行，交給 client 啟動。
- stdout 是 MCP 協定用的。模型載入的進度條與錯誤訊息寫在 stderr。
- 資料與模型在**第一次呼叫** `search_rules` 時才載入：讀文字層、切塊（約 20 秒）、連 pgvector、載入 bge-m3 與 reranker。T42 實測第一次呼叫 31.2 秒，之後每次約 0.8 秒。
- 第一次呼叫失敗（例如 pgvector 沒啟動）時，錯誤訊息會回給 client，下一次呼叫會重試。

## 在 Claude Code 設定

在 repo 根目錄執行（`local` scope：只有自己、只在這個專案生效，設定存在 `~/.claude.json`）：

```sh
claude mcp add rules-lawyer -- uv run --directory "$(pwd)" --group model python -m rules_lawyer.mcp_server
```

- `--directory` 讓 server 不論從哪個目錄啟動，都用這個 repo 的環境與 `.env`。
- 確認：`claude mcp list` 會列出 `rules-lawyer`；在 Claude Code 裡 `/mcp` 可以看到工具 `search_rules`。
- 移除：`claude mcp remove rules-lawyer`。

要和其他人共用設定時，改用 project scope（寫進 repo 根目錄的 `.mcp.json`）。這個 repo **沒有** commit `.mcp.json`：pipeline 與每個 Claude Code session 都會因此啟動一個佔 GPU 的 server。要自己加時的寫法：

```json
{
  "mcpServers": {
    "rules-lawyer": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "--directory", "${CLAUDE_PROJECT_DIR}", "--group", "model", "python", "-m", "rules_lawyer.mcp_server"]
    }
  }
}
```

第一次呼叫要載入模型。若 client 的工具逾時比這短，Claude Code 可以用環境變數 `MCP_TOOL_TIMEOUT`（毫秒）放寬；server 啟動時不載入模型，所以 Claude Code 的啟動逾時（`MCP_TIMEOUT`）通常不必調整。

## search_rules

參數：

| 參數 | 型別 | 說明 |
|---|---|---|
| `query` | 字串，必填 | 規則問題，原文送進檢索，不改寫 |
| `k` | 整數，1–100，預設 10 | 回傳幾筆 |

回傳（structured content；文字內容是同一份 JSON）：

```json
{
  "edition_filter": "11th",
  "hits": [
    {
      "rank": 1,
      "doc": "<文件 ID>",
      "edition": "11th",
      "spans": [[<start>, <end>]],
      "tokens": 249,
      "score": 1.72,
      "text": "<chunk 的文字>"
    }
  ]
}
```

| 欄位 | 說明 |
|---|---|
| `edition_filter` | 版本過濾留下的版次；過濾關閉時是 null |
| `doc` | 文件 ID（[ADR-0001](adr/0001-eval-dataset-format.md) 第 2 節的格式） |
| `edition` | 文件的版次（文字層紀錄的 `edition`） |
| `spans` | 在該文件文字層裡的字元範圍，左閉右開，和評測集記錄位置的方式相同 |
| `tokens` | chunk 的 token 數（bge-m3 tokenizer，含前綴） |
| `score` | reranker 分數，越高越相關；只能在同一次查詢內比較 |
| `text` | chunk 的文字：文件層的前綴、標題行，加上範圍內的原文（和建索引、rerank 用的文字相同） |

## VRAM

server 載入 bge-m3 與 bge-reranker-v2-m3（都是 fp16），不載入 LLM。T42 實測（RTX 3060 12GB，2026-11-30）：

| 模型 | torch 配置量（MiB） | nvidia-smi 整卡增量（MiB） |
|---|---|---|
| bge-m3 | 1,085 | 1,250（含 CUDA context） |
| bge-reranker-v2-m3 | 1,083 | 1,206 |
| 合計（常駐） | 2,168 | 2,456 |

- 一次查詢（rerank 100 組）的 torch 峰值是 2,265 MiB。
- 從 MCP client 啟動 server、查詢兩次後，整卡增量 2,464 MiB。
- 兩個模型的權重大小和 T16 的實測（[本機推論實驗](../experiments/2026-11-19-local-inference/README.md)：bge-m3 allocated 1,085 MiB、reranker 約 1,083 MiB）一致。
- 和本機 LLM 同時常駐的條件見同一份實驗：LLM 的 `num_ctx` 8,192 時三者可以並存，16,384 時整卡只剩約 0.4–0.7GB，32,768 不能並存。
