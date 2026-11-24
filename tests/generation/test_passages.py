"""rules_lawyer.generation.passages：原文位置組成 Context。文字都是自己編的假資料。"""

import pytest

from rules_lawyer.generation import (
    Context,
    PassageError,
    SourcePassage,
    build_contexts,
)

TEXTS = {
    "fake:a@1": "Alpha rule one. Alpha rule two. Alpha rule three.",
    "fake:b@1": "Beta card: Speed 5.",
}


def text_of(doc: str) -> str | None:
    return TEXTS.get(doc)


def test_contexts_follow_passage_order_with_positions() -> None:
    passages = [
        SourcePassage(doc="fake:b@1", spans=((0, 4),)),
        SourcePassage(doc="fake:a@1", spans=((16, 31),)),
    ]
    assert build_contexts(passages, text_of) == (
        Context(id="fake:b@1#0-4", text="Beta", doc="fake:b@1", start=0, end=4),
        Context(
            id="fake:a@1#16-31",
            text="Alpha rule two.",
            doc="fake:a@1",
            start=16,
            end=31,
        ),
    )


def test_multiple_spans_are_joined_and_have_no_single_range() -> None:
    passage = SourcePassage(doc="fake:a@1", spans=((0, 5), (32, 49)))
    (context,) = build_contexts([passage], text_of)
    assert context.text == "Alpha\nAlpha rule three."
    assert context.id == "fake:a@1#0-5,32-49"
    assert context.doc == "fake:a@1"
    assert (context.start, context.end) == (None, None)


def test_empty_passages_give_no_contexts() -> None:
    assert build_contexts([], text_of) == ()


def test_missing_text_layer_is_an_error() -> None:
    with pytest.raises(PassageError, match="取不到文件 fake:c@1"):
        build_contexts([SourcePassage(doc="fake:c@1", spans=((0, 1),))], text_of)


def test_span_beyond_text_is_an_error() -> None:
    with pytest.raises(PassageError, match="超出"):
        build_contexts([SourcePassage(doc="fake:b@1", spans=((0, 999),))], text_of)


@pytest.mark.parametrize(
    ("doc", "spans"),
    [("", ((0, 1),)), ("fake:a@1", ()), ("fake:a@1", ((5, 5),)), ("x", ((-1, 2),))],
)
def test_invalid_passage_is_rejected(
    doc: str, spans: tuple[tuple[int, int], ...]
) -> None:
    with pytest.raises(PassageError):
        SourcePassage(doc=doc, spans=spans)


def test_text_layer_is_looked_up_once_per_document() -> None:
    calls: list[str] = []

    def counting(doc: str) -> str | None:
        calls.append(doc)
        return TEXTS.get(doc)

    passages = [SourcePassage(doc="fake:a@1", spans=((0, 5),))] * 3
    build_contexts(passages, counting)
    assert calls == ["fake:a@1"]
