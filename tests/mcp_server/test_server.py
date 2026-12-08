"""mcp_server 的測試（T42）：用 MCP SDK 的 in-process client 連上 server，列出工具並呼叫 `search_rules`。

檢索函式是假的（`FakeSearcher`，回傳自編的結果），不需要 GPU、pgvector 與真實語料。
這裡測的是薄殼本身：工具的名稱與參數、把查詢原樣交給 retrieval、把結果原樣交回 client。
組裝出來的檢索器本身的測試在 tests/retrieval/test_search.py。
"""

from __future__ import annotations

import ast
import asyncio
import threading
from pathlib import Path

import pytest
from mcp import Client

from rules_lawyer.mcp_server import __main__ as entry
from rules_lawyer.mcp_server import create_server, lazy

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = ROOT / "src" / "rules_lawyer" / "mcp_server"

# 自編的假結果：兩份假文件，不是語料原文
HITS = [
    {
        "rank": 1,
        "doc": "fake:rulebook:2nd@2026-01-01",
        "edition": "2nd",
        "spans": [[120, 260]],
        "tokens": 41,
        "score": 3.5,
        "text": "Fake Rulebook\nMARSH STRIDE 01.01\nglimmer units wade through reeds",
    },
    {
        "rank": 2,
        "doc": "fake:datasheet:2nd@2026-01-01",
        "edition": "2nd",
        "spans": [[0, 80]],
        "tokens": 22,
        "score": 1.25,
        "text": "Fenwarden Skiff\nSkiff Drift: the skiff wades through reeds",
    },
]


class FakeSearcher:
    edition = "2nd"

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def search(self, query: str, k: int = 10):
        self.calls.append((query, k))
        return [dict(h) for h in HITS[:k]]


def _run(coro):
    return asyncio.run(coro)


async def _list_tools(server):
    async with Client(server) as client:
        return (await client.list_tools()).tools


async def _call(server, arguments):
    async with Client(server) as client:
        return await client.call_tool("search_rules", arguments)


def test_lists_search_rules():
    tools = _run(_list_tools(create_server(FakeSearcher)))
    assert [t.name for t in tools] == ["search_rules"]
    tool = tools[0]
    props = tool.input_schema["properties"]
    assert set(props) == {"query", "k"}
    assert tool.input_schema["required"] == ["query"]
    assert props["k"]["default"] == 10
    assert (props["k"]["minimum"], props["k"]["maximum"]) == (1, 100)
    assert tool.output_schema is not None
    assert "doc" in tool.description and "edition" in tool.description


def test_search_rules_returns_doc_edition_position_and_text():
    searcher = FakeSearcher()
    result = _run(
        _call(create_server(lambda: searcher), {"query": "wade reeds", "k": 2})
    )
    assert not result.is_error
    data = result.structured_content
    assert data["edition_filter"] == "2nd"
    assert data["hits"] == HITS
    for hit in data["hits"]:
        assert hit["doc"] and hit["edition"] and hit["text"]
        assert hit["spans"] and all(len(span) == 2 for span in hit["spans"])
    # 查詢與筆數原樣交給檢索函式
    assert searcher.calls == [("wade reeds", 2)]
    # 文字形式的內容也有同一份結果（給不讀 structured content 的 client）
    assert "fake:rulebook:2nd@2026-01-01" in result.content[0].text


def test_search_rules_default_k():
    searcher = FakeSearcher()
    _run(_call(create_server(lambda: searcher), {"query": "tide"}))
    assert searcher.calls == [("tide", 10)]


@pytest.mark.parametrize(
    "arguments",
    [{"query": ""}, {"query": "tide", "k": 0}, {"query": "tide", "k": 101}, {}],
)
def test_search_rules_rejects_bad_arguments(arguments):
    searcher = FakeSearcher()
    result = _run(_call(create_server(lambda: searcher), arguments))
    assert result.is_error
    assert searcher.calls == []


def test_search_rules_reports_retrieval_errors():
    class Broken:
        edition = None

        def search(self, query, k):
            raise RuntimeError("索引 rules_lawyer.chunks_s1_256 不存在")

    result = _run(_call(create_server(Broken), {"query": "tide"}))
    assert result.is_error
    assert "不存在" in result.content[0].text


def test_lazy_builds_once_and_retries_after_failure():
    attempts = []

    def factory():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("pgvector 還沒啟動")
        return object()

    get = lazy(factory)
    with pytest.raises(RuntimeError):
        get()
    first = get()
    assert get() is first
    assert len(attempts) == 2


def test_lazy_is_thread_safe():
    attempts = []
    gate = threading.Event()

    def factory():
        attempts.append(1)
        gate.wait(1)
        return object()

    get = lazy(factory)
    out = []
    threads = [threading.Thread(target=lambda: out.append(get())) for _ in range(4)]
    for t in threads:
        t.start()
    gate.set()
    for t in threads:
        t.join()
    assert len(attempts) == 1
    assert len({id(o) for o in out}) == 1


def test_main_wires_load_searcher(monkeypatch, tmp_path):
    seen = {}

    class FakeServer:
        def run(self, transport):
            seen["transport"] = transport
            seen["searcher"] = seen["factory"]()

    def fake_create(searcher):
        seen["factory"] = searcher
        return FakeServer()

    def fake_load(corpus, *, text_root):
        seen["load"] = (corpus, text_root)
        return FakeSearcher()

    monkeypatch.setattr(entry, "create_server", fake_create)
    monkeypatch.setattr(entry, "load_searcher", fake_load)
    entry.main(["--corpus", "c.toml", "--text-root", str(tmp_path)])
    assert seen["transport"] == "stdio"
    assert seen["load"] == (Path("c.toml"), tmp_path)
    assert isinstance(seen["searcher"], FakeSearcher)


def _rules_lawyer_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                names.add("rules_lawyer.mcp_server")  # 相對 import 只會指到套件自己
            elif node.module:
                names.add(node.module)
    return {n for n in names if n == "rules_lawyer" or n.startswith("rules_lawyer.")}


def test_mcp_server_only_depends_on_retrieval():
    # CLAUDE.md「依賴方向」：mcp_server 只能依賴 retrieval
    files = sorted(PACKAGE_DIR.glob("*.py"))
    assert files
    for path in files:
        for name in _rules_lawyer_imports(path):
            assert name.startswith(
                ("rules_lawyer.retrieval", "rules_lawyer.mcp_server")
            ), f"{path.name} import 了 {name}"
