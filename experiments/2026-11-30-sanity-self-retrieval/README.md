# 2026-11-30 新版 sanity（chunk 自我檢索）：s1 的 BM25、dense、sparse（dev）

- Asana 任務：[建議] 修改 retrieval sanity 的定義，讓它在 chunk 遠大於段落的切法上也能分辨檢索器有沒有壞（來自 s1 sanity 原因分析）（GID 1220864319066685）
- 執行日期：2026-11-30；執行者：Claude Code（claude-opus-5-5，Asana pipeline 的 Handling Agent）
- 新定義見 `eval/harness/README.md` 的「健全性檢查：`sanity`」：合格判定是 chunk 自我檢索（查詢是目標 chunk 放進索引的文字，第 1 名是它或評測集的替代位置就算命中，命中率 >= 0.95 合格）；段落級 recall@1（舊定義）照樣算出，只當描述。
- 這份文件只記錄這次執行的數字，**不下結論**，解讀留給人與後續任務（T30 等）。
- 本檔不含語料原文、題目或回答，只寫 ID、位置與數字。輸出放 `data/runs/sanity-self-retrieval/`（不進版控）。

## 1. 指令

在 repo 根目錄執行 `bash experiments/2026-11-30-sanity-self-retrieval/run.sh`，內容就是下面三次指令（`<fn>` 依序是 `bm25`、`dense`、`sparse`），結束碼另存成 `.exit`、stderr 另存成 `.stderr`：

```sh
uv run --group model python -m eval.harness sanity eval/dataset/w40k.toml \
    --retriever scripts.experiment_retrievers:<fn> --retriever-params '{"chunker": "s1"}' \
    --text-layers scripts.text_layers:provider \
    --chunks scripts.experiment_retrievers:chunks --chunks-params '{"chunker": "s1"}' \
    --out data/runs/sanity-self-retrieval/s1-<fn>.json \
    2> data/runs/sanity-self-retrieval/s1-<fn>.stderr
echo $? > data/runs/sanity-self-retrieval/s1-<fn>.exit
```

三次合計約 1 分 47 秒（RTX 3060；含每次重新切塊與載入 bge-m3）。

## 2. 環境與版本

| 項目 | 值 |
|---|---|
| 程式 | 分支 `feat/1220864319066685-sanity-self-retrieval`（從 `origin/develop` `3c72f7d` 開），執行時的程式與這個 PR 的 harness 相同 |
| 評測集 | `eval/dataset/w40k.toml` 0.3.0，sha256 `8401f42f0292da98cdbae4909f5d1e7fbcc61a3a726326efc731ff0cecd855d7`，split dev |
| 文字層總雜湊 | `450eab0d294e4e5f5ddbfef47cec47fbd7ad4150d8e31fb70a0975b34b3f56dd` |
| chunk 集合 | s1、上限 256，30,631 塊，雜湊 `fca36a131383bab6c1ee2c0ffebeb7d402955e346793c14ac07cda59f12cd8b2` |
| dense、sparse 的索引 | pgvector `rules_lawyer.chunks_s1_256`（`build_vector_index.py` 建的，檢索前比對過 COMMENT） |
| 輸出格式 | `rules-lawyer/retrieval-sanity@2`，門檻 1.0、合格線 0.95（預設值） |

設定雜湊（`config_hash`）：

| 檢索器 | 設定雜湊 | 輸出檔 |
|---|---|---|
| BM25 | `b843bf442a84c7274d3da69926b6b7d67729843e268354475a6bf7552e7056bd` | `data/runs/sanity-self-retrieval/s1-bm25.json` |
| dense | `f6a9238ad58add00c1b733ec321ba16b630bda6728ab68a1e86e80d9d86858e0` | `data/runs/sanity-self-retrieval/s1-dense.json` |
| sparse | `05558071ded76b4c90a0f01b88e5a736c1b235d2d9bcf4df8937273296ee25a1` | `data/runs/sanity-self-retrieval/s1-sparse.json` |

## 3. 結果

dev 的必要段落共 52 段（評測集 0.3.0；T30a 與原因分析用的是 0.2.0 的 42 段，數字不能直接對照）。

| 項目 | BM25 | dense | sparse |
|---|---|---|---|
| 自我檢索命中 | 51/52 = 0.9808 | 52/52 = 1.0000 | 51/52 = 0.9808 |
| 其中靠替代位置命中 | 1 | 0 | 1 |
| 段落級 recall@1（只當描述） | 37/52 = 0.7115 | 29/52 = 0.5577 | 41/52 = 0.7885 |
| `passed` | true | true | true |
| 結束碼 | 0 | 0 | 0 |

### 3.1 自我檢索沒命中的段落

| 檢索器 | 段落 | 主要位置 | 目標 chunk | 第 1 名 | 目標 chunk 名次 | 字詞差異（目標總詞數／只在目標／只在第 1 名） |
|---|---|---|---|---|---|---|
| BM25 | w40k-022#3 | `wahapedia:11th:000003716@20261030T221916` 195–294 | 同文件 187–516 | `wahapedia:10th:000003716@20260613T120241` 187–518 | 2 | 79／0／2 |
| sparse | w40k-022#3 | 同上 | 同上 | 同上 | 2 | 79／0／2 |

dense 沒有沒命中的段落。

### 3.2 靠替代位置命中的段落

| 檢索器 | 段落 | 第 1 名 | 目標 chunk 名次 |
|---|---|---|---|
| BM25 | w40k-011#4 | `gw:core-rules:11th@2026-06-01` 80156–81053 | 2 |
| sparse | w40k-011#4 | 同上 | 2 |

### 3.3 沒有單一 chunk 完整覆蓋的段落（目標 chunk 取覆蓋最多的那一塊）

三個檢索器相同（只和切法有關）：

| 段落 | 文件 | 主要位置 | 目標 chunk 覆蓋段落的比例 |
|---|---|---|---|
| w40k-001#1 | `gw:core-rules:11th` | 53054–53872 | 0.9438 |
| w40k-008#1 | `gw:rules-updates:11th` | 1686–1931 | 0.8082 |
| w40k-027#2 | `gw:core-rules:11th` | 29623–30173 | 0.7800 |
| w40k-027#3 | `gw:core-rules:11th` | 30510–31106 | 0.6091 |
| w40k-027#4 | `gw:core-rules:11th` | 28454–28674 | 0.9364 |

這 5 段在三個檢索器的自我檢索都命中。

## 4. 備註

- 字詞差異的算法：字詞以 `\w+`（小寫、多重集合）計，只在 sanity 沒命中、而且第 1 名是 chunk provider 認得的 chunk 時才算（`rank1_word_diff`）。
- dense、sparse 用到 GPU 的 fp16 推論，換環境可能有微小差異。
