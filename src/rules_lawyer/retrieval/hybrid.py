"""hybrid 檢索：把詞彙與向量兩路檢索的排名，以 RRF（Reciprocal Rank Fusion）融合成一份排名（T34）。

RRF：每一路取前 `depth` 筆，名次從 1 起算，chunk 的融合分數是各路 `權重 / (k + 名次)` 的加總；
沒出現在某一路的，那一路給 0。依融合分數由高到低排。各路的權重（`weights`）先正規化成總和為 1，
不給時各路相等。

- 兩路在建立 `HybridRetriever` 時傳入，不寫死。預設的組合是 BM25（`BM25Retriever`，T26）
  當詞彙那一路、bge-m3 dense（`PgVectorRetriever`，T28）當向量那一路；消融時把詞彙那一路換成
  bge-m3 sparse（`PgVectorRetriever(mode="sparse")`，ADR-0002）只要換傳入的檢索器，不改這裡的程式。
- 每一路是一個 callable：`retrieve(query, n)` 回傳依名次排好的結果（eval.harness 的格式：
  每筆有 `doc`、`spans`、`tokens`），最多 `n` 筆。T26、T28 的檢索器與
  `tests/eval_harness/retrievers.py` 的假檢索器都符合。名次以結果在清單裡的位置為準。
- 兩路要建在同一組 chunk 上。同一個 chunk 以文件 ID 與範圍（`doc` 與 `spans`）判定；
  同一個 chunk 在兩路的 `tokens` 不同時丟出 `ValueError`，代表兩路的 chunk 不是同一組。
- 同分時（Taylor 2026-11-26 決定）：`priority` 指定的那一路名次較前的排前面，不在那一路清單裡的
  排在後面；預設以向量那一路優先。不在優先那一路的之間，再依另一路的名次排。
- 分數以 `fractions.Fraction` 精確計算再排序，同分的判定不受浮點誤差影響；回傳的 `score`
  轉成 float。

參數的預設值（`k`、`depth`、`top_k`、`priority`）與替代方案見 T34 的 PR 說明；T32 的實驗設計
定案後只改設定，不改程式。

用法：

    from rules_lawyer.retrieval import BM25Retriever, HybridRetriever, PgVectorRetriever

    hybrid = HybridRetriever(bm25_retriever, dense_retriever, k=60, depth=100)
    hybrid("bicycle tire")   # eval.harness 的檢索結果格式

依賴方向：retrieval 不得 import mcp_server（見 CLAUDE.md）。
"""

from collections.abc import Callable, Hashable, Mapping, Sequence
from fractions import Fraction
from typing import Any

# T33 手算例子用的 k，也是 RRF 原始論文（Cormack 等，2009）建議的值
DEFAULT_RRF_K = 60
# 每一路取幾筆。與 BM25Retriever、PgVectorRetriever 預設回傳的筆數（100）相同
DEFAULT_DEPTH = 100
# 融合後回傳幾筆。與其他檢索器相同，100 筆足夠 harness 最大的 token 預算（2,048）
DEFAULT_HYBRID_TOP_K = 100
# 兩路的名稱：`priority` 用這兩個名稱指定優先的那一路
ROUTES = ("lexical", "vector")
DEFAULT_PRIORITY = "vector"

Retrieve = Callable[[str, int], Sequence[Any]]


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_non_negative_number(value: Any) -> bool:
    return (
        isinstance(value, int | float | Fraction)
        and not isinstance(value, bool)
        and value >= 0
    )


def rrf_fuse(
    rankings: Sequence[Sequence[Hashable]],
    *,
    k: int | float = DEFAULT_RRF_K,
    priority: int = 0,
    weights: Sequence[int | float | Fraction] | None = None,
) -> list[tuple[Hashable, Fraction]]:
    """以 RRF 融合多份排名，回傳 `[(項目, 融合分數), …]`，依分數由高到低。

    - `rankings`：每一路依名次排好的項目，名次從 1 起算；同一路裡重複的項目只算第一次出現。
    - `k`：RRF 的平滑常數，非負數。`k` 越大，名次之間的分數差越小。
    - `priority`：同分時優先的那一路在 `rankings` 裡的索引。同分的項目依該路的名次排，
      不在該路的排在後面；仍分不出來時依其餘各路的名次（依 `rankings` 的順序），
      最後依項目第一次出現的順序。
    - `weights`：各路的權重，長度同 `rankings`，非負且不能全部是 0；先正規化成總和為 1 再計分。
      不給時各路相等。
    """
    if not _is_non_negative_number(k):
        raise ValueError(f"k 必須是非負的數字，收到 {k!r}")
    if not isinstance(priority, int) or isinstance(priority, bool):
        raise ValueError(f"priority 要是整數索引，收到 {priority!r}")
    if not 0 <= priority < len(rankings):
        raise ValueError(
            f"priority 要介於 0 與 {len(rankings) - 1} 之間，收到 {priority}"
        )

    shares = _shares(weights, len(rankings))

    smoothing = Fraction(k)
    ranks: list[dict[Hashable, int]] = []
    seen: dict[Hashable, int] = {}
    for ranking in rankings:
        route: dict[Hashable, int] = {}
        for rank, item in enumerate(ranking, start=1):
            route.setdefault(item, rank)
            seen.setdefault(item, len(seen))
        ranks.append(route)

    scores = {
        item: sum(
            (
                share / (smoothing + route[item])
                for share, route in zip(shares, ranks, strict=True)
                if item in route
            ),
            Fraction(0),
        )
        for item in seen
    }
    order = [priority] + [i for i in range(len(ranks)) if i != priority]

    def key(item: Hashable) -> tuple[Any, ...]:
        # 不在某一路的以 (1, 0) 排在該路所有名次之後
        tie = tuple((0, ranks[i][item]) if item in ranks[i] else (1, 0) for i in order)
        return (-scores[item], tie, seen[item])

    return [(item, scores[item]) for item in sorted(seen, key=key)]


def _shares(
    weights: Sequence[int | float | Fraction] | None, routes: int
) -> list[Fraction]:
    """各路的權重正規化成總和為 1 的精確分數；不給時各路相等。"""
    if weights is None:
        weights = [1] * routes
    if isinstance(weights, str | bytes) or len(weights) != routes:
        raise ValueError(f"weights 要有 {routes} 個權重，收到 {weights!r}")
    if not all(_is_non_negative_number(w) for w in weights):
        raise ValueError(f"weights 的每個權重都要是非負的數字，收到 {weights!r}")
    total = sum((Fraction(w) for w in weights), Fraction(0))
    if total == 0:
        raise ValueError("weights 不能全部是 0")
    return [Fraction(w) / total for w in weights]


def _field(result: Any, name: str) -> Any:
    if isinstance(result, Mapping):
        return result[name]
    return getattr(result, name)


def _chunk_key(result: Any) -> tuple[str, tuple[tuple[int, int], ...]]:
    """同一個 chunk 的判定：文件 ID 與範圍。"""
    spans = tuple((int(start), int(end)) for start, end in _field(result, "spans"))
    return (_field(result, "doc"), spans)


class HybridRetriever:
    """詞彙與向量兩路的 hybrid 檢索器，以 RRF 融合，輸出 eval.harness 的檢索結果格式。

    每筆結果是 `{"rank", "doc", "spans", "tokens", "score", "ranks"}`：rank 從 1 起算、依序
    不跳號；`score` 是 RRF 融合分數（float）；`ranks` 是 chunk 在各路的名次
    （`{"lexical": 3, "vector": None}`，None 代表不在那一路取的前 `depth` 筆），留給分析用，
    harness 不讀 `score` 與 `ranks`。

    參數：

    - `lexical`、`vector`：兩路檢索器，`retrieve(query, n)`，見模組說明。
    - `k`：RRF 的平滑常數，預設 60。
    - `depth`：每一路取幾筆，預設 100。給一個整數時兩路相同；給
      `{"lexical": 50, "vector": 100}` 時各路分開指定（兩個鍵都要有）。
    - `top_k`：融合後回傳幾筆，預設 100。
    - `priority`：同分時優先的那一路，`"lexical"` 或 `"vector"`，預設 `"vector"`。
    - `weights`：兩路的權重，`{"lexical": 1, "vector": 2}`（兩個鍵都要有），正規化成總和為 1；
      不給時兩路相等。
    """

    def __init__(
        self,
        lexical: Retrieve,
        vector: Retrieve,
        *,
        k: int | float = DEFAULT_RRF_K,
        depth: int | Mapping[str, int] = DEFAULT_DEPTH,
        top_k: int = DEFAULT_HYBRID_TOP_K,
        priority: str = DEFAULT_PRIORITY,
        weights: Mapping[str, int | float] | None = None,
    ) -> None:
        if not _is_non_negative_number(k):
            raise ValueError(f"k 必須是非負的數字，收到 {k!r}")
        if not _is_positive_int(top_k):
            raise ValueError(f"top_k 必須是正整數，收到 {top_k!r}")
        if priority not in ROUTES:
            raise ValueError(
                f"priority 要是 {', '.join(ROUTES)} 之一，收到 {priority!r}"
            )
        self.routes: dict[str, Retrieve] = {"lexical": lexical, "vector": vector}
        self.k = k
        self.depth = self._depths(depth)
        self.top_k = top_k
        self.priority = priority
        self.weights = self._weights(weights)

    @staticmethod
    def _weights(weights: Mapping[str, int | float] | None) -> dict[str, int | float]:
        if weights is None:
            return {name: 1 for name in ROUTES}
        if not isinstance(weights, Mapping) or set(weights) != set(ROUTES):
            raise ValueError(
                f"weights 的鍵要剛好是 {', '.join(ROUTES)}，收到 {weights!r}"
            )
        # 數值的檢查（非負、不能全部是 0）用 rrf_fuse 的同一套規則
        _shares([weights[name] for name in ROUTES], len(ROUTES))
        return {name: weights[name] for name in ROUTES}

    @staticmethod
    def _depths(depth: int | Mapping[str, int]) -> dict[str, int]:
        if isinstance(depth, Mapping):
            if set(depth) != set(ROUTES):
                raise ValueError(
                    f"depth 的鍵要剛好是 {', '.join(ROUTES)}，收到 {sorted(depth)!r}"
                )
            depths = {name: depth[name] for name in ROUTES}
        else:
            depths = {name: depth for name in ROUTES}
        for name, value in depths.items():
            if not _is_positive_int(value):
                raise ValueError(f"depth（{name}）必須是正整數，收到 {value!r}")
        return depths

    def retrieve(self, query: str, k: int | None = None) -> list[dict[str, Any]]:
        """融合後的前 `k` 筆（預設 `top_k`）。這裡的 `k` 是回傳筆數，不是 RRF 的 k。"""
        limit = self.top_k if k is None else k
        if not _is_positive_int(limit):
            raise ValueError(f"回傳筆數必須是正整數，收到 {limit!r}")

        rankings: list[list[tuple[str, tuple[tuple[int, int], ...]]]] = []
        tokens: dict[tuple[str, tuple[tuple[int, int], ...]], int] = {}
        for name in ROUTES:
            keys = []
            for result in self.routes[name](query, self.depth[name])[
                : self.depth[name]
            ]:
                key = _chunk_key(result)
                count = _field(result, "tokens")
                if tokens.setdefault(key, count) != count:
                    raise ValueError(
                        f"同一個 chunk（{key[0]} {list(map(list, key[1]))}）在兩路的 tokens "
                        f"不同（{tokens[key]} 與 {count}），兩路要建在同一組 chunk 上"
                    )
                keys.append(key)
            rankings.append(keys)

        fused = rrf_fuse(
            rankings,
            k=self.k,
            priority=ROUTES.index(self.priority),
            weights=[self.weights[name] for name in ROUTES],
        )
        route_ranks = [
            {key: rank for rank, key in reversed(list(enumerate(keys, start=1)))}
            for keys in rankings
        ]
        return [
            {
                "rank": rank,
                "doc": key[0],
                "spans": [list(span) for span in key[1]],
                "tokens": tokens[key],
                "score": float(score),
                "ranks": {
                    name: route_ranks[i].get(key) for i, name in enumerate(ROUTES)
                },
            }
            for rank, (key, score) in enumerate(fused[:limit], start=1)
        ]

    __call__ = retrieve
