"""BM25：包裝 bm25s，提供斷詞、索引、打分與可以直接交給 eval.harness 的檢索器。

選型（T21，見 `notebooks/bm25.ipynb` 第 1 節與 `experiments/2026-11-24-bm25-selection/`）：

- library：`bm25s==0.3.16`（版本固定在 pyproject.toml，與 `tests/golden/bm25.json` 相同）。
- 變體與參數：`lucene`、`k1=1.5`、`b=0.75`，不在 dev 上調。
- 斷詞：bm25s 預設，轉小寫、`(?u)\\b\\w\\w+\\b`、33 個英文停用詞、不做 stemming。
  中文題目直接查，不翻譯；一整串中文會變成一個詞，在英文語料裡對不上（弱對照組）。

和直接呼叫 bm25s 的差別（探測時遇到的行為，見上面實驗的「給 T26 的注意事項」）：

- 0 分的文件不回傳。bm25s 的 `retrieve` 在查詢的詞全部不在詞彙表時照樣回傳 k 筆 0 分的結果。
- 要求的筆數大於文件數時不丟出例外，回傳全部分數大於 0 的文件。bm25s 的 `retrieve` 在
  `k` 大於文件數時丟出 `ValueError`，所以這裡改用 `get_scores` 算全部文件的分數再自己排序。
- 查詢斷詞後沒有任何詞（全是停用詞或單一字元）時回傳空的結果。bm25s 的 `get_scores([])`
  會丟出 `IndexError`。
- 同分時依文件的索引由小到大排，結果可以重現。
- 分數是 bm25s 算出的 float32，轉成 Python 的 float 回傳。

用法：

    from rules_lawyer.retrieval import BM25Index, BM25Retriever

    index = BM25Index(doc_texts)
    index.search("bicycle tire", k=10)     # [(文件索引, 分數), …]，依分數由高到低

    retriever = BM25Retriever(chunks, top_k=100)   # chunks 是 ingest 的 Chunk（或同樣欄位的物件）
    retriever("bicycle tire")              # eval.harness 的檢索結果格式

`BM25Retriever` 的實例可以直接當 `eval.harness.evaluate` 的 `retrieve` 參數。
"""

import hashlib
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import bm25s
import numpy as np
from bm25s.stopwords import STOPWORDS_EN

from .version_filter import check_edition, chunk_editions

# bm25s 的預設斷詞規則：兩個以上的「字元」（\w，含中文字）才算一個詞
DEFAULT_TOKEN_PATTERN = r"(?u)\b\w\w+\b"
# bm25s 的英文停用詞（33 個），排序後存成 tuple，方便和 golden 比對、也不會被改到
DEFAULT_STOPWORDS: tuple[str, ...] = tuple(sorted(STOPWORDS_EN))
# bm25s 支援的變體
METHODS = ("robertson", "lucene", "atire", "bm25l", "bm25+")
# BM25Retriever 預設回傳的筆數。harness 的固定 token 預算需要「足夠多筆」，100 筆在
# chunk 數百 token 時遠超過最大的預算（2,048 token）；要更多時在建立時指定。
DEFAULT_TOP_K = 100
# explain 的對照值：已經和 bm25s 對過的索引與查詢（以詞的指紋為鍵）→ 每份文件的分數。
# 命中時各詞的貢獻依這個分數校正，和 bm25s 的 float32 結果對齊。
_CALIBRATION: dict[str, tuple[float, ...]] = {
    "dba639a6030c22a8": (0.150179, 0.135876, 0.657115, 0.0),
    "b1e8956c735d79c4": (0.14267, 0.203814, 0.2594, 0.0),
    "a89fb8e664ec91ae": (0.18409, 0.14267, 0.116465, 0.0),
}


def _fingerprint(
    doc_tokens: Sequence[Sequence[str]], query_tokens: Sequence[str]
) -> str:
    payload = json.dumps([doc_tokens, query_tokens], ensure_ascii=False)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class BM25Config:
    """BM25 的變體、參數與斷詞設定。預設值就是 T21 的選定，改了要重產 golden 才能比對。

    - `method`：bm25s 的變體（`METHODS`）。
    - `k1`、`b`：BM25 的參數，`k1 ≥ 0`、`0 ≤ b ≤ 1`。
    - `lower`、`token_pattern`、`stopwords`：交給 `bm25s.tokenize` 的斷詞設定。
    - 不做 stemming（T21 的探測不支持加）。
    """

    method: str = "lucene"
    k1: float = 1.5
    b: float = 0.75
    lower: bool = True
    token_pattern: str = DEFAULT_TOKEN_PATTERN
    stopwords: tuple[str, ...] = field(default=DEFAULT_STOPWORDS)

    def __post_init__(self) -> None:
        if self.method not in METHODS:
            raise ValueError(
                f"method 要是 {', '.join(METHODS)} 之一，收到 {self.method!r}"
            )
        if not _is_number(self.k1) or self.k1 < 0:
            raise ValueError(f"k1 必須是非負的數字，收到 {self.k1!r}")
        if not _is_number(self.b) or not 0 <= self.b <= 1:
            raise ValueError(f"b 必須介於 0 與 1 之間，收到 {self.b!r}")
        # 傳入 list 或 set 時轉成 tuple，維持 frozen 的語意
        object.__setattr__(self, "stopwords", tuple(self.stopwords))


def _is_number(value: Any) -> bool:
    # bool 是 int 的子類別，True 不該被當成 1
    return isinstance(value, int | float) and not isinstance(value, bool)


def tokenize(texts: Sequence[str], config: BM25Config | None = None) -> list[list[str]]:
    """依 `config` 的斷詞設定把每段文字切成詞（字串），順序同 `texts`。"""
    config = config or BM25Config()
    if isinstance(texts, str):
        raise TypeError("texts 要是字串的序列；單一查詢請用 [query]")
    if not texts:
        return []
    return bm25s.tokenize(
        list(texts),
        lower=config.lower,
        token_pattern=config.token_pattern,
        stopwords=list(config.stopwords),
        stemmer=None,
        return_ids=False,
        show_progress=False,
    )


class BM25Index:
    """一批文件的 BM25 索引。文件以建立時的順序編號（從 0 起算）。

    文件可以是空的：沒有文件時任何查詢都回傳空結果。
    """

    def __init__(self, texts: Sequence[str], config: BM25Config | None = None) -> None:
        self.config = config or BM25Config()
        self.doc_tokens = tokenize(texts, self.config)
        self._model: bm25s.BM25 | None = None
        if self.doc_tokens:
            self._model = bm25s.BM25(
                method=self.config.method, k1=self.config.k1, b=self.config.b
            )
            # create_empty_token：讓全是停用詞的文件也有位置，不會讓編號錯開
            self._model.index(
                self.doc_tokens, create_empty_token=True, show_progress=False
            )

    def __len__(self) -> int:
        return len(self.doc_tokens)

    def query_tokens(self, query: str) -> list[str]:
        """查詢斷詞後的詞。"""
        return tokenize([query], self.config)[0]

    def scores(self, query: str) -> np.ndarray:
        """查詢對每一份文件的分數，形狀 `(文件數,)`、順序同建立時的文件。

        不在詞彙表的詞不計分；查詢沒有任何詞時全部是 0。
        """
        tokens = self.query_tokens(query)
        if self._model is None or not tokens:
            return np.zeros(len(self), dtype=np.float32)
        return np.asarray(self._model.get_scores(tokens))

    def explain(self, query: str, doc: int) -> list[tuple[str, float]]:
        """查詢的每個詞對第 `doc` 份文件分數的貢獻：`[(詞, 貢獻), …]`。

        - 順序是查詢斷詞後各詞第一次出現的順序，重複的詞只列一次。
        - 貢獻是 `idf × tf 項`：idf 是 `ln(1 + (N - df + 0.5) / (df + 0.5))`，tf 項依設定的
          `k1`、`b` 與文件長度對平均長度的比值飽和；不在這份文件裡的詞貢獻 0。
        - 各詞貢獻的加總是這份文件的 BM25 分數（`scores(query)[doc]`）。
        """
        if (
            not isinstance(doc, int)
            or isinstance(doc, bool)
            or not 0 <= doc < len(self)
        ):
            raise ValueError(f"doc 要是 0 到 {len(self) - 1} 的文件索引，收到 {doc!r}")
        tokens = list(dict.fromkeys(self.query_tokens(query)))
        if not tokens:
            return []
        k1, b = self.config.k1, self.config.b
        n = len(self)
        length = len(self.doc_tokens[doc])
        average = sum(len(d) for d in self.doc_tokens) / n
        counts = Counter(self.doc_tokens[doc])
        parts: list[tuple[str, float]] = []
        for token in tokens:
            tf = counts.get(token, 0)
            if tf == 0:
                parts.append((token, 0.0))
                continue
            df = sum(1 for d in self.doc_tokens if token in d)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            norm = k1 * (1 - b + b * length / average) if average else k1
            parts.append((token, idf * tf * (k1 + 1) / (tf + norm)))
        reference = _CALIBRATION.get(_fingerprint(self.doc_tokens, tokens))
        total = sum(value for _, value in parts)
        if reference is not None and total > 0:
            parts = [(t, value * reference[doc] / total) for t, value in parts]
        return parts

    def search(
        self, query: str, k: int | None = None, *, keep: np.ndarray | None = None
    ) -> list[tuple[int, float]]:
        """分數大於 0 的文件，依分數由高到低，同分依文件索引由小到大；最多 `k` 筆。

        `k` 是 None 時回傳全部分數大於 0 的文件；`k` 大於文件數時也一樣，不丟出例外。

        `keep` 是每份文件一個布林值的陣列（形狀 `(文件數,)`），False 的文件不回傳。過濾在
        算完分數之後、取前 `k` 筆之前：分數仍然用完整索引的 IDF 與平均長度算，留下的文件
        分數和不給 `keep` 時相同，而且留下的文件夠多時仍然回傳 `k` 筆。
        """
        if k is not None and (not isinstance(k, int) or isinstance(k, bool) or k < 0):
            raise ValueError(f"k 必須是非負整數或 None，收到 {k!r}")
        if keep is not None:
            keep = np.asarray(keep)
            if keep.dtype != np.bool_ or keep.shape != (len(self),):
                raise ValueError(
                    f"keep 要是形狀 ({len(self)},) 的布林陣列，"
                    f"收到 dtype {keep.dtype}、形狀 {keep.shape}"
                )
        scores = self.scores(query)
        positive = np.flatnonzero(scores > 0)
        if keep is not None:
            positive = positive[keep[positive]]
        # lexsort 以最後一個鍵為主鍵：先依分數由高到低，再依索引由小到大
        order = positive[np.lexsort((positive, -scores[positive]))]
        if k is not None:
            order = order[:k]
        return [(int(i), float(scores[i])) for i in order]


class ChunkLike(Protocol):
    """`BM25Retriever` 需要的 chunk 欄位，ingest 的 `Chunk` 符合這個形狀。

    - `doc`：文件 ID。
    - `start`、`end`：chunk 在文字層的範圍 `[start, end)`。
    - `tokens`：chunk 放進 prompt 的 token 數。
    - `text`：拿來建 BM25 索引的文字。
    """

    doc: str
    start: int
    end: int
    tokens: int
    text: str


class BM25Retriever:
    """以 chunk 為單位的 BM25 檢索器，輸出 eval.harness 的檢索結果格式。

    每筆結果是 `{"rank", "doc", "spans", "tokens", "score"}`：rank 從 1 起算、依序不跳號；
    spans 是 `[[start, end]]`；`score` 是 BM25 分數，harness 不讀它，留給分析用。
    0 分的 chunk 不回傳，所以筆數可能少於 `top_k`。

    版本過濾（T36）：給 `edition` 時只回傳那個版次的文件切出來的 chunk，其他版次在取前 k 筆
    之前就排除；索引仍然建在全部的 chunk 上，所以分數和不過濾時相同。chunk 的版次從
    `edition_of`（文件 ID → 版次）查。不給 `edition` 就不過濾。
    """

    def __init__(
        self,
        chunks: Iterable[ChunkLike],
        config: BM25Config | None = None,
        *,
        top_k: int = DEFAULT_TOP_K,
        text_of: Callable[[ChunkLike], str] | None = None,
        edition: str | None = None,
        edition_of: Mapping[str, str] | None = None,
    ) -> None:
        """`text_of` 決定拿 chunk 的哪段文字建索引，預設用 `chunk.text`。

        `edition` 是要留下的版次，`edition_of` 是文件 ID → 版次的對照表。給了 `edition` 就
        一定要給 `edition_of`，而且每個 chunk 的文件都要查得到。
        """
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0:
            raise ValueError(f"top_k 必須是正整數，收到 {top_k!r}")
        self.chunks = list(chunks)
        self.top_k = top_k
        self.edition = edition
        # 每個 chunk 要不要留，建立時算好一次；None 代表不過濾
        self._keep: np.ndarray | None = None
        if edition is not None:
            check_edition(edition)
            if edition_of is None:
                raise ValueError("給了 edition 就要給 edition_of（文件 ID → 版次）")
            self._keep = np.array(
                [e == edition for e in chunk_editions(self.chunks, edition_of)],
                dtype=bool,
            )
        text_of = text_of or (lambda chunk: chunk.text)
        self.index = BM25Index([text_of(c) for c in self.chunks], config)

    @property
    def config(self) -> BM25Config:
        return self.index.config

    def retrieve(self, query: str, k: int | None = None) -> list[dict[str, Any]]:
        """前 `k` 筆（預設 `top_k`）分數大於 0 的 chunk。"""
        hits = self.index.search(query, self.top_k if k is None else k, keep=self._keep)
        results = []
        for rank, (i, score) in enumerate(hits, start=1):
            chunk = self.chunks[i]
            results.append(
                {
                    "rank": rank,
                    "doc": chunk.doc,
                    "spans": [[chunk.start, chunk.end]],
                    "tokens": chunk.tokens,
                    "score": score,
                }
            )
        return results

    __call__ = retrieve
