"""rerank 的模型整合測試（只在本機跑，需要 FlagEmbedding 與 GPU）。

CI 沒有安裝 FlagEmbedding，也沒有 GPU，整個檔案會 skip。本機執行（套件在 dependency group「model」，
版本由 uv.lock 鎖住）：

    uv run --group model pytest tests/retrieval/test_rerank_model.py -q

檢查的事：

- `BgeReranker` 載入 `BAAI/bge-reranker-v2-m3`（fp16），相關的段落分數高於不相關的。
- `count_tokens` 與 FlagReranker 實際送進模型的長度一致：沒超過 `max_length` 的組，長度完全相同；
  超過的組，模型看到的剛好是 `max_length`（被截斷），`count_tokens` 回報的比它大。
  所以 `RerankRetriever.truncated_pairs` 的判定和模型的截斷行為一致。
- 包成 `RerankRetriever` 之後，相關的 chunk 被排到第一，沒有組被截斷。
- 最壞情況的一個 batch（`max_length × batch_size` 個 token 都是滿的）VRAM 增量在上限內。

段落文字都是這裡自己寫的假資料，不對應任何語料。
"""

import pytest

pytest.importorskip("FlagEmbedding", reason="模型整合測試需要 FlagEmbedding（只在本機跑）")
torch = pytest.importorskip("torch")

from rules_lawyer.retrieval import (  # noqa: E402
    BgeReranker,
    RerankerConfig,
    RerankRetriever,
)

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(not torch.cuda.is_available(), reason="需要 GPU（只在本機跑）"),
]

QUERY = "How far can a hovering skiff travel during the drift step?"
PASSAGES = [
    # 相關：直接回答題目
    "Drift step: a hovering skiff may travel up to 6 inches in any direction, "
    "ignoring terrain, but it cannot end the drift step within 1 inch of another skiff.",
    # 不相關
    "Supply phase: each player gains one ration token for every depot they control.",
    "The banner bearer adds 1 to morale checks for every friendly unit within 3 inches.",
]
# worst-case batch 的上限：T16 量到 reranker 1,024 × 16 一個 batch 的峰值 reserved 比
# 權重載入後多約 560 MiB（2,726 − 2,168）。留一倍的餘裕。
MAX_BATCH_INCREMENT_MIB = 1200


@pytest.fixture(scope="module")
def reranker():
    return BgeReranker(RerankerConfig(device="cuda:0"))


def test_relevant_passage_scores_highest(reranker):
    pairs = [(QUERY, p) for p in PASSAGES]
    scores = reranker.score(pairs)
    assert len(scores) == 3
    assert scores[0] > max(scores[1:])
    assert reranker.model.model.dtype == torch.float16


def _model_input_lengths(reranker, pairs):
    """重做 FlagReranker.compute_score 裡的 tokenize（FlagEmbedding 1.4.2），回傳模型看到的長度。"""
    from FlagEmbedding.utils.tokenizer_compat import prepare_for_model_compat

    model = reranker.model
    tokenizer = model.tokenizer
    max_length = reranker.max_length
    lengths = []
    for query, passage in pairs:
        q = tokenizer(
            [query],
            add_special_tokens=False,
            max_length=model.query_max_length,
            truncation=True,
        )["input_ids"][0]
        p = tokenizer(
            [passage], add_special_tokens=False, max_length=max_length, truncation=True
        )["input_ids"][0]
        item = prepare_for_model_compat(
            tokenizer,
            q,
            p,
            truncation="only_second",
            max_length=max_length,
            padding=False,
        )
        lengths.append(len(item["input_ids"]))
    return lengths


def test_count_tokens_matches_what_the_model_sees(reranker):
    short = [(QUERY, p) for p in PASSAGES]
    long_passage = " ".join(PASSAGES * 60)  # 遠超過 1,024 token
    pairs = short + [(QUERY, long_passage)]

    counted = reranker.count_tokens(pairs)
    seen = _model_input_lengths(reranker, pairs)
    assert reranker.model.query_max_length == reranker.max_length

    assert counted[:3] == seen[:3]
    assert all(n <= reranker.max_length for n in counted[:3])
    assert seen[3] == reranker.max_length
    assert counted[3] > reranker.max_length


def test_rerank_retriever_with_model(reranker):
    chunks = [
        {"doc": "fake:skiff@2026-01-01", "start": i * 100, "end": i * 100 + 90, "text": t}
        for i, t in enumerate(reversed(PASSAGES))
    ]

    def upstream(query, n):
        return [
            {
                "rank": r,
                "doc": c["doc"],
                "spans": [[c["start"], c["end"]]],
                "tokens": 30,
            }
            for r, c in enumerate(chunks[:n], start=1)
        ]

    texts = {(c["start"], c["end"]): c["text"] for c in chunks}
    retriever = RerankRetriever(
        upstream, lambda r: texts[tuple(r["spans"][0])], reranker
    )
    out = retriever(QUERY)
    assert [r["upstream_rank"] for r in out][0] == 3  # 上游排最後的相關段落被拉到第一
    assert len(out) == 3
    assert retriever.truncated_pairs == 0


def test_worst_case_batch_fits_vram_budget(reranker):
    cfg = reranker.config
    long_passage = " ".join(PASSAGES * 60)
    pairs = [(QUERY, long_passage)] * cfg.batch_size  # 每組都被截斷成剛好 max_length
    reranker.score(pairs[:1])  # 先把模型搬上 GPU

    torch.cuda.synchronize()
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    before = torch.cuda.memory_reserved()
    scores = reranker.score(pairs)
    torch.cuda.synchronize()
    peak = torch.cuda.max_memory_reserved()

    increment_mib = (peak - before) / 2**20
    print(
        f"reranker {cfg.max_length}×{cfg.batch_size}：權重後 reserved "
        f"{before / 2**20:.0f} MiB，峰值 {peak / 2**20:.0f} MiB，增量 {increment_mib:.0f} MiB"
    )
    assert len(scores) == cfg.batch_size
    assert increment_mib < MAX_BATCH_INCREMENT_MIB
