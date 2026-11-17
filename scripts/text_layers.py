"""提供 data/ 真實文字層的函式，給 `--text-layers` 用。

用法與參數見 scripts/README.md 的「text_layers.py」一節。在 repo 根目錄執行：

    uv run python -m eval.harness validate eval/dataset/w40k.toml \\
        --text-layers scripts.text_layers:provider
    uv run python scripts/span_candidates.py --text-layers scripts.text_layers:provider \\
        --doc <文件 ID> --keyword <關鍵字>

- 讀檔沿用 `rules_lawyer.ingest.read_text_layer`：存放方式、文件 ID 的檢查、
  文字層與紀錄的字元數與 sha256 比對都在那裡，這裡只把結果轉成 `eval.harness.TextLayer`。
- 依賴方向是 scripts → rules_lawyer 與 eval.harness；rules_lawyer 不依賴評測框架。
- 文字層的根目錄：環境變數 `RULES_LAWYER_TEXT_ROOT`，沒有設定時是 `<repo 根目錄>/data/w40k/text`。
- 本機沒有這份文字層（.txt 或 .json 不存在）時回傳 None；文字層與紀錄對不上、
  文件 ID 不合法時丟出 `rules_lawyer.ingest.TextLayerError`，不當成「沒有」。
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from eval.harness.textlayer import PageSpan, TextLayer
from rules_lawyer.ingest import read_text_layer

ROOT = Path(__file__).resolve().parent.parent

# 指定文字層根目錄的環境變數；相對路徑以目前目錄為準
TEXT_ROOT_ENV = "RULES_LAWYER_TEXT_ROOT"
DEFAULT_TEXT_ROOT = ROOT / "data" / "w40k" / "text"


def text_root() -> Path:
    """目前要讀的文字層根目錄：環境變數有設定就用它，否則用預設值。"""
    value = os.environ.get(TEXT_ROOT_ENV)
    return Path(value) if value else DEFAULT_TEXT_ROOT


def load(root: Path, doc_id: str) -> TextLayer | None:
    """從 `root` 讀出一份文件的文字層，轉成 `eval.harness.TextLayer`。

    沒有分頁的文件（紀錄裡沒有 `pages`，例如 datasheet），`pages` 是 None。
    """
    try:
        layer = read_text_layer(root, doc_id)
    except FileNotFoundError:
        return None
    pages = layer.record.get("pages")
    return TextLayer(
        doc=layer.doc,
        text=layer.text,
        pages=None
        if pages is None
        else tuple(
            PageSpan(page=span["page"], start=span["start"], end=span["end"])
            for span in pages
        ),
    )


def make_provider(root: Path) -> Callable[[str], TextLayer | None]:
    """回傳一個固定讀 `root` 的文字層函式（在程式裡使用時方便指定目錄）。"""

    def provider(doc_id: str) -> TextLayer | None:
        return load(root, doc_id)

    return provider


def provider(doc_id: str) -> TextLayer | None:
    """`--text-layers scripts.text_layers:provider` 用的函式。每次呼叫時才讀環境變數。"""
    return load(text_root(), doc_id)
