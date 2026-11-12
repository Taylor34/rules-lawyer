"""依賴方向測試：retrieval、ingest 不得 import mcp_server。

規則見 CLAUDE.md「依賴方向」：mcp_server 只是薄殼，只能依賴 retrieval，
反方向的 import 會讓檢索邏輯和 MCP 協定綁在一起。

做法是用 ast 靜態掃描原始碼，不實際 import 被掃描的模組，所以掃描結果
不受模組的副作用或缺少的依賴影響。抓得到的寫法：

- import rules_lawyer.mcp_server（含子模組、as 別名）
- from rules_lawyer.mcp_server import x
- from rules_lawyer import mcp_server
- 相對 import：from ..mcp_server import x、from .. import mcp_server
- 參數為字串常值的 importlib.import_module(...)、__import__(...)

抓不到的寫法：模組名稱在執行期才組出來的動態 import（例如變數、字串相加）。

測試用的違規程式碼都是在暫存目錄裡寫的假資料。
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE_NAME = "rules_lawyer"
PACKAGE_DIR = ROOT / "src" / PACKAGE_NAME

# 被掃描的子套件，以及它們不得 import 的模組
SCANNED_SUBPACKAGES = ("retrieval", "ingest")
FORBIDDEN_MODULE = f"{PACKAGE_NAME}.mcp_server"


def _module_name(package_dir: Path, path: Path) -> str:
    """把檔案路徑轉成模組名稱，例如 retrieval/bm25.py → rules_lawyer.retrieval.bm25。"""
    parts = list(path.relative_to(package_dir).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join([package_dir.name, *parts])


def _resolve_from(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    """把 ImportFrom 的來源模組解析成絕對名稱（處理相對 import 的 level）。"""
    if node.level == 0:
        return node.module or ""
    # 相對 import 以「目前所在的套件」為起點：__init__.py 是套件本身，其他檔案是上一層
    base = module.split(".") if is_package else module.split(".")[:-1]
    up = node.level - 1
    if up > len(base) - 1:
        # 相對 import 超出頂層套件，Python 執行時會報錯；這裡保守地當成無法解析
        return ""
    base = base[: len(base) - up]
    return ".".join([*base, node.module] if node.module else base)


def _is_forbidden(name: str, forbidden: str) -> bool:
    return name == forbidden or name.startswith(forbidden + ".")


def _imported_names(tree: ast.AST, module: str, is_package: bool):
    """逐一產生 (行號, 被 import 的絕對模組名稱)。

    from X import y 會同時產生 X 和 X.y，因為 y 可能是子模組
    （例如 from rules_lawyer import mcp_server）。
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            source = _resolve_from(module, is_package, node)
            if not source:
                continue
            yield node.lineno, source
            for alias in node.names:
                if alias.name != "*":
                    yield node.lineno, f"{source}.{alias.name}"
        elif isinstance(node, ast.Call) and _is_import_call(node.func):
            if node.args and isinstance(node.args[0], ast.Constant):
                if isinstance(node.args[0].value, str):
                    yield node.lineno, node.args[0].value


def _is_import_call(func: ast.expr) -> bool:
    if isinstance(func, ast.Name):
        return func.id in {"__import__", "import_module"}
    if isinstance(func, ast.Attribute):
        return func.attr == "import_module"
    return False


def find_violations(
    package_dir: Path, subpackages: tuple[str, ...], forbidden: str
) -> list[str]:
    """回傳違規清單，每筆格式為「相對路徑:行號: 被 import 的模組」。

    同一行只報一筆：取最先命中的名稱（from X import y 時是 X，X 不違規才是 X.y）。
    """
    violations: dict[tuple[str, int], str] = {}
    for sub in subpackages:
        sub_dir = package_dir / sub
        for path in sorted(sub_dir.rglob("*.py")):
            module = _module_name(package_dir, path)
            is_package = path.name == "__init__.py"
            rel = path.relative_to(package_dir.parent).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for lineno, name in _imported_names(tree, module, is_package):
                if _is_forbidden(name, forbidden):
                    violations.setdefault((rel, lineno), name)
    return [
        f"{rel}:{lineno}: {name}" for (rel, lineno), name in sorted(violations.items())
    ]


def assert_no_forbidden_imports(
    package_dir: Path, subpackages: tuple[str, ...], forbidden: str
) -> None:
    violations = find_violations(package_dir, subpackages, forbidden)
    assert not violations, (
        f"{', '.join(subpackages)} 不得 import {forbidden}（見 CLAUDE.md「依賴方向」）：\n"
        + "\n".join(violations)
    )


# --- 掃描實際的原始碼 ---


def test_package_dir_exists() -> None:
    # 防止套件搬家後掃描路徑失效、測試卻空轉通過
    assert (PACKAGE_DIR / "__init__.py").is_file()


@pytest.mark.parametrize("subpackage", SCANNED_SUBPACKAGES)
def test_no_mcp_server_import(subpackage: str) -> None:
    if not (PACKAGE_DIR / subpackage).is_dir():
        pytest.skip(f"src/{PACKAGE_NAME}/{subpackage}/ 尚未建立")
    assert_no_forbidden_imports(PACKAGE_DIR, (subpackage,), FORBIDDEN_MODULE)


# --- 用暫存目錄驗證檢查本身：違規時會失敗，合法時不誤判 ---


def _make_package(tmp_path: Path, files: dict[str, str]) -> Path:
    """在暫存目錄建立假的 rules_lawyer 套件，files 的 key 是相對於套件的路徑。"""
    package_dir = tmp_path / PACKAGE_NAME
    for sub in ("", "retrieval", "ingest", "mcp_server", "retrieval/sub"):
        (package_dir / sub).mkdir(parents=True, exist_ok=True)
        (package_dir / sub / "__init__.py").write_text("", encoding="utf-8")
    for rel, source in files.items():
        (package_dir / rel).write_text(source, encoding="utf-8")
    return package_dir


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("retrieval/bad.py", "import rules_lawyer.mcp_server\n"),
        ("retrieval/bad.py", "import rules_lawyer.mcp_server.tools as t\n"),
        ("retrieval/bad.py", "from rules_lawyer.mcp_server import serve\n"),
        ("retrieval/bad.py", "from rules_lawyer import mcp_server\n"),
        ("retrieval/bad.py", "from ..mcp_server import serve\n"),
        ("retrieval/bad.py", "from .. import mcp_server\n"),
        ("retrieval/sub/bad.py", "from ...mcp_server.tools import serve\n"),
        ("retrieval/__init__.py", "from ..mcp_server import serve\n"),
        ("ingest/bad.py", "from rules_lawyer.mcp_server import serve\n"),
        ("ingest/bad.py", "def f():\n    from rules_lawyer import mcp_server\n"),
        (
            "ingest/bad.py",
            "import importlib\nimportlib.import_module('rules_lawyer.mcp_server')\n",
        ),
        ("ingest/bad.py", "__import__('rules_lawyer.mcp_server.tools')\n"),
    ],
)
def test_violation_fails(tmp_path: Path, rel: str, source: str) -> None:
    package_dir = _make_package(tmp_path, {rel: source})
    with pytest.raises(AssertionError, match="mcp_server"):
        assert_no_forbidden_imports(package_dir, SCANNED_SUBPACKAGES, FORBIDDEN_MODULE)


def test_violation_reports_file_and_line(tmp_path: Path) -> None:
    package_dir = _make_package(
        tmp_path, {"retrieval/bad.py": '"""假模組。"""\n\nfrom .. import mcp_server\n'}
    )
    assert find_violations(package_dir, SCANNED_SUBPACKAGES, FORBIDDEN_MODULE) == [
        "rules_lawyer/retrieval/bad.py:3: rules_lawyer.mcp_server",
    ]


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        # 同層與其他子套件的 import
        ("retrieval/ok.py", "from rules_lawyer import ingest\n"),
        ("retrieval/ok.py", "from . import bm25\nfrom .bm25 import search\n"),
        ("retrieval/sub/ok.py", "from .. import hybrid\n"),
        # 名稱前綴相同但不是 mcp_server 套件
        ("retrieval/ok.py", "import rules_lawyer.mcp_server_utils\n"),
        # 第三方套件：官方 MCP SDK 叫 mcp，與本專案的 mcp_server 無關
        ("retrieval/ok.py", "import mcp\nfrom mcp.server import Server\n"),
        # 絕對 import 的頂層 mcp_server 不是 rules_lawyer.mcp_server
        ("ingest/ok.py", "import mcp_server\n"),
        # 字串只出現在註解或一般字串裡，不算 import
        (
            "ingest/ok.py",
            "# rules_lawyer.mcp_server\nNAME = 'rules_lawyer.mcp_server'\n",
        ),
    ],
)
def test_allowed_imports_pass(tmp_path: Path, rel: str, source: str) -> None:
    package_dir = _make_package(tmp_path, {rel: source})
    assert_no_forbidden_imports(package_dir, SCANNED_SUBPACKAGES, FORBIDDEN_MODULE)


def test_mcp_server_itself_is_not_scanned(tmp_path: Path) -> None:
    # 規則只限制 retrieval、ingest；mcp_server 內部互相 import 是允許的
    package_dir = _make_package(
        tmp_path, {"mcp_server/tools.py": "from rules_lawyer.mcp_server import app\n"}
    )
    assert_no_forbidden_imports(package_dir, SCANNED_SUBPACKAGES, FORBIDDEN_MODULE)
