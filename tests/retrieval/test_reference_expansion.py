"""順著條號展開（`find_references`、`expand_references`，T43a）的測試（CI 跑）。

不需要 GPU 與 pgvector。條文是 `rule_fixtures.py` 自己寫的假規則書，不對應任何語料：
01.02 的內文引用了存在的 02.01 與不存在的 09.99；02.01 的內文引用它自己。
"""

import pytest

from eval.harness.scoring import parse_results
from rules_lawyer.retrieval import expand_references, find_references
from tests.retrieval.rule_fixtures import (
    CARD,
    CHUNKS,
    REFERENCE_PATTERN,
    build_index,
    name_of,
    results_of,
    text_of,
)


def expand(results, **kwargs):
    return expand_references(
        results,
        build_index(),
        text_of,
        reference_pattern=REFERENCE_PATTERN,
        **kwargs,
    )


def test_find_references():
    text = "follow 02.01 and (02.01), see 09.99; not 1.02.03 or 102.01 or 3.14"
    assert find_references(text, REFERENCE_PATTERN) == ["02.01", "09.99"]
    with pytest.raises(ValueError, match="number"):
        find_references(text, r"\d{2}\.\d{2}")


def test_reference_to_existing_rule_is_inserted_after_the_referrer():
    upstream = results_of(CHUNKS["01.02"], CARD, CHUNKS["01.01"])
    out = expand(upstream, limit=10)
    # 01.02 引用 02.01：02.01 的兩處都接在 01.02 後面；09.99 不存在，不帶
    assert [name_of(r) for r in out] == [
        "01.02",
        "02.01",
        "02.01-repeat",
        "card",
        "01.01",
    ]
    assert out[1]["via"] == "reference" and out[1]["rule"] == "02.01"
    assert [r["rank"] for r in out] == [1, 2, 3, 4, 5]
    parse_results(out)


def test_reference_to_missing_rule_brings_nothing():
    # 數據卡引用了 01.02（存在），所以只看「不存在的條號」：做一段只引用 09.99 的文字
    upstream = results_of(CHUNKS["01.01"], CARD)
    out = expand_references(
        upstream,
        build_index(),
        lambda r: "only 09.99 here",
        reference_pattern=REFERENCE_PATTERN,
    )
    assert out == upstream


def test_self_reference_is_not_expanded():
    upstream = results_of(CHUNKS["02.01"], CARD)
    # 種子只有第 1 名（第 2 名的數據卡引用了 01.02，這裡不看它）
    out = expand(upstream, seeds=1, limit=10)
    # 02.01 的內文引用 02.01 自己：不算引用，另一處的 02.01 也不帶
    assert [name_of(r) for r in out] == ["02.01", "card"]


def test_reference_from_other_document_is_expanded():
    # 數據卡的文字引用 01.02：照樣帶入（條號在索引裡就展開，不限文件）
    upstream = results_of(CARD, CHUNKS["01.01"])
    out = expand(upstream, limit=10)
    assert [name_of(r) for r in out[:2]] == ["card", "01.02"]


def test_only_seeds_are_expanded():
    upstream = results_of(CHUNKS["01.01"], CHUNKS["01.02"])
    out = expand(upstream, seeds=1, limit=10)
    # 01.02 排第 2，不在前 1 名的種子裡：不展開
    assert [name_of(r) for r in out] == ["01.01", "01.02"]


def test_later_chunk_moves_up_and_total_is_capped():
    upstream = results_of(CHUNKS["01.02"], CARD, CHUNKS["01.01"], CHUNKS["02.01"])
    out = expand(upstream)
    # 02.01 從第 4 名移到第 2 名，不重複；總筆數維持上游的 4 筆，最後一筆被擠掉
    assert [name_of(r) for r in out] == ["01.02", "02.01", "02.01-repeat", "card"]


def test_expanded_chunks_are_not_expanded_again():
    # 只展開一層：帶進來的 02.01 不再展開。每條最多 1 塊時，02.01 只帶第一處
    upstream = results_of(CHUNKS["01.02"])
    out = expand(upstream, max_chunks_per_section=1, limit=10)
    assert [name_of(r) for r in out] == ["01.02", "02.01"]
    # 帶進來的條文引用了別的條號也不展開：01.02 被數據卡帶進來，它引用的 02.01 不跟著來
    out = expand(results_of(CARD), limit=10)
    assert [name_of(r) for r in out] == ["card", "01.02"]


def test_no_seeds_returns_upstream():
    upstream = results_of(CHUNKS["01.02"], CARD)
    assert expand(upstream, seeds=0) == upstream
    with pytest.raises(ValueError):
        expand(upstream, seeds=-1)
