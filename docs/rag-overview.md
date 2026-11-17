# RAG 流程總覽

本專案的 RAG 分成三條線。這份文件說明每條線在做什麼、各環節對應 [開發計畫](plan.md) 的哪些任務，以及評測為什麼這樣設計。

- 圖只畫結構，不標進度。進度以 Asana 與 [plan.md](plan.md) 為準。
- 任務編號是 plan.md 第 5 節的編號。

## 三條線

```mermaid
flowchart TB
  subgraph offline["離線：建索引"]
    corpus["原始語料<br/>PDF、CSV（T07）"]
    text["固定文字層<br/>T08、T11"]
    chunk["切塊<br/>T22–T25"]
    index["索引<br/>BM25（T26）、向量（T27、T28）"]
    corpus --> text --> chunk --> index
  end

  subgraph online["線上：回答問題"]
    question["問題"]
    retrieve["檢索<br/>取 top-k chunk，版本過濾（T36）"]
    rerank["融合與重排序<br/>T34、T35"]
    generate["生成<br/>附引用作答（T17、T29、T41）"]
    question --> retrieve --> rerank --> generate
  end

  subgraph evaluation["評測：量測每一版"]
    dataset["評測集<br/>T09、T10、T19、T31、T38"]
    recall["recall@k<br/>範圍覆蓋（T14、T15）"]
    accuracy["答對率<br/>盲測評分（T20、T43）"]
    dataset --> recall
    dataset --> accuracy
  end

  index --> retrieve
  text -. "答案位置的座標系" .-> dataset
  retrieve -. "取回的 chunk" .-> recall
  generate -. "回答" .-> accuracy
```

| 線 | 做什麼 | 何時執行 | 程式位置 |
|---|---|---|---|
| 離線 | 把語料變成可搜尋的索引 | 語料或切塊策略改變時 | `src/rules_lawyer/ingest/`、`src/rules_lawyer/retrieval/` |
| 線上 | 拿問題到索引裡找 chunk，交給 LLM 作答 | 每次提問 | `src/rules_lawyer/retrieval/`、`src/rules_lawyer/mcp_server/` |
| 評測 | 分別量「找得對不對」與「答得對不對」 | 每次實驗 | `eval/harness/`、`eval/dataset/` |

評測有兩個量測點，分開量才能分辨問題出在哪一段：

- **recall@k** 只看檢索：正確段落有沒有出現在取回的 chunk 裡。
- **答對率** 看最終回答。檢索命中但答錯，問題在生成；沒命中卻答對，可能是模型本來就知道，或是猜中。T43 用「檢索命中 × 答對」的 2×2 表整理這件事。

## 各版本換掉哪些環節

產品的每一版替換的是線上那條線的檢索、融合與生成方式，需要的索引由離線那條線配合建立（例如 v1 用 BM25 索引、v2 用向量索引）。比較版本時都用同一版評測集與同一套量測方式，所以版本之間可以逐題配對比較。

| 版本 | 檢索 | 融合與重排序 | 生成 |
|---|---|---|---|
| v0 | 不檢索 | 無 | 只給問題 |
| v1 | BM25 | 無 | 問題加上取回的 chunk |
| v2 | 向量 | 無 | 同上 |
| v3 | BM25 加向量，含版本過濾 | 融合後重排序 | 同上 |
| v4 | 由 agent 決定檢索幾次、查什麼 | 同 v3 | 同上 |

## 為什麼答案記字元範圍

評測答案記的是固定文字層上的字元範圍，不是 chunk ID（決策見 [ADR-0001](adr/0001-eval-dataset-format.md)）。可以把文字層想成一把固定的尺：答案是尺上的一段區間，chunk 也是區間，「有沒有撈到」就是 chunk 的區間有沒有蓋住答案的區間。

```text
position  0         200       400       600
chunk     |--- A ---|--- B ---|--- C ---|
answer                     |=====|  340–460
```

上圖依比例繪製，一格代表 20 個字元。答案（字元 340 到 460）跨過 chunk B 與 chunk C 的邊界：要兩個 chunk 才能完整覆蓋，只取回其中一個就是部分覆蓋。

| 觀察 | 對應的設計 |
|---|---|
| 換切塊策略，chunk 的數量與邊界全變，但答案的區間不動 | 答案記字元範圍，換切塊策略不必重標 |
| chunk 越大越容易包住答案，但取回的文字裡答案佔比越低 | 只看固定 k 的 recall 會偏袒大 chunk，所以主要指標是固定 token 預算下的 recall（T14、T22） |
| 答案落在 chunk 邊界時，要兩個 chunk 才蓋得住 | 需要定義部分覆蓋的門檻；T14 的 golden 涵蓋完全覆蓋、部分覆蓋、未覆蓋與多段答案 |
| 評分只看區間有沒有蓋住，不管 chunk 怎麼切出來 | 固定長度、依條文結構切、長短不一的 chunk 都能用同一套 harness 評分 |

這也是文字層必須固定的原因：PDF 解析器或版本一換，同一段原文的字元位置就會變，等於換了一把尺，評測集要重標。
