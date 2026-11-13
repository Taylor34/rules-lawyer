"""測試用的假文字層。內容是自己編的規則書，不是任何真實語料。

三份文件：

- `DOC_2ND`：虛構規則書第 2 版，3 頁。
- `DOC_1ST`：虛構規則書第 1 版，2 頁。
- `DOC_CARD`：虛構的數據卡，沒有分頁。

文字裡刻意放了 tab、`\\x1e`、`\\x07`，以及 UTF-8 佔多個位元組的字元（▪、■、—），
用來確認座標是 code point 而不是位元組。

`provider` 可以直接給 validator 的指令列工具用：

    uv run python -m eval.harness validate tests/eval_harness/fixtures/example.toml \\
        --text-layers tests.eval_harness.fakes:provider
"""

from eval.harness.textlayer import PageSpan, TextLayer

DOC_2ND = "example:rulebook:2nd@2026-01-01"
DOC_1ST = "example:rulebook:1st@2024-03-01"
DOC_CARD = "example:cards:2nd:0001@20260101T000000"

_PAGES_2ND = (
    "1 MOVEMENT\n"
    "1.1 March move\n"
    "A unit making a march move can travel up to its Speed in inches.\n"
    "1.2 Sprint move\n"
    "A unit making a sprint move can travel up to its Speed plus 3 inches. "
    "No dice are rolled.\n"
    "▪ A sprinting unit cannot shoot this turn.\n"
    "Page 1\n",
    "2 COMBAT\n"
    "2.1 Strike order\n"
    "Units that charged this turn strike first.\n"
    "2.2 Ties\n"
    "If both units strike first, the player whose turn it is chooses the order.\n"
    "\x1e Roll to hit\t4+\n"
    "\x1e Roll to wound\t5+\n"
    "\x07Page 2\n",
    "QUICK REFERENCE\n"
    "Sprint: Speed + 3 inches — no roll.\n"
    "Ambuscade: a unit with this ability may deploy after both armies are set up.\n"
    "Page 3\n",
)

_PAGES_1ST = (
    "MOVEMENT\n"
    "Sprint move\n"
    "A unit making a sprint move can travel up to its Speed plus the result of "
    "one D6.\n"
    "■ Sprint distance: Speed + D6.\n"
    "Page 1\n",
    "COMBAT\n"
    "Strike order\n"
    "The player whose turn it is not chooses the order.\n"
    "\x1e Roll to wound\t4+\n"
    "Page 2\n",
)

_CARD_TEXT = (
    "IRON WARDEN\n"
    "Speed 6\tArmour 3+\tWounds 4\n"
    "Shield Wall: this unit ignores the first wound each turn.\n"
)


def make_layer(doc: str, pages: tuple[str, ...]) -> TextLayer:
    """依頁序把各頁文字直接相接，並算出逐頁範圍。"""
    spans = []
    offset = 0
    for number, page_text in enumerate(pages, start=1):
        spans.append(PageSpan(page=number, start=offset, end=offset + len(page_text)))
        offset += len(page_text)
    return TextLayer(doc=doc, text="".join(pages), pages=tuple(spans))


LAYERS: dict[str, TextLayer] = {
    DOC_2ND: make_layer(DOC_2ND, _PAGES_2ND),
    DOC_1ST: make_layer(DOC_1ST, _PAGES_1ST),
    DOC_CARD: TextLayer(doc=DOC_CARD, text=_CARD_TEXT, pages=None),
}


def provider(doc_id: str) -> TextLayer | None:
    """假的 `TextLayerProvider`：回傳上面三份文件之一，其他 ID 回傳 None。"""
    return LAYERS.get(doc_id)


def find(doc_id: str, snippet: str) -> tuple[int, int]:
    """回傳 `snippet` 在文字層的範圍 `(start, end)`；必須剛好出現一次。"""
    text = LAYERS[doc_id].text
    start = text.index(snippet)
    assert text.count(snippet) == 1, f"{snippet!r} 出現不只一次"
    return start, start + len(snippet)
