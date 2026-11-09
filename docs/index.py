#!/usr/bin/env python3
"""產生 docs/index.html：掃描 docs/ 下所有 Markdown 文件，建立可搜尋的索引頁。

用法：
    python3 docs/index.py           重新產生 index.html（內容沒變就不寫檔）
    python3 docs/index.py --check   只檢查 index.html 是否為最新；過期時 exit 1（給 CI 或 pre-commit 用）
    python3 docs/index.py --hook    給 Claude Code PostToolUse hook 用：從 stdin 讀取工具輸入，
                                    只有改到 docs/ 下的 .md 時才重新產生

只使用標準函式庫（Python 3.9+）。輸出內容是決定性的（不含時間戳），同樣的文件永遠產生同樣的 index.html。
"""

import argparse
import json
import re
import sys
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
OUTPUT = DOCS_DIR / "index.html"

# 不列入索引的檔名：給 agent 看的規則檔
EXCLUDED_NAMES = {"CLAUDE.md"}

SUMMARY_MAX = 120


def is_indexed(path: Path) -> bool:
    """判斷某個檔案是否應列入索引。"""
    try:
        rel = path.resolve().relative_to(DOCS_DIR)
    except ValueError:
        return False
    if path.suffix.lower() != ".md" or path.name in EXCLUDED_NAMES:
        return False
    # 略過隱藏目錄或隱藏檔
    return not any(part.startswith(".") for part in rel.parts)


def extract_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        m = re.match(r"^#\s+(.+?)\s*#*\s*$", line)
        if m:
            return m.group(1)
    return fallback


def extract_summary(text: str) -> str:
    """取標題後第一段一般文字當摘要。"""
    in_code = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line:
            continue
        if line.startswith(("#", "|", "<!--", "---")):
            continue
        line = re.sub(r"^(>\s*|[-*+]\s+|\d+\.\s+)", "", line)
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)  # 連結只留文字
        line = re.sub(r"[*_`]", "", line)
        if not line:
            continue
        return line if len(line) <= SUMMARY_MAX else line[:SUMMARY_MAX] + "…"
    return ""


def collect():
    docs = []
    for path in DOCS_DIR.rglob("*.md"):
        if not is_indexed(path):
            continue
        rel = path.relative_to(DOCS_DIR).as_posix()
        text = path.read_text(encoding="utf-8")
        parent = path.parent.relative_to(DOCS_DIR).as_posix()
        docs.append(
            {
                "path": rel,
                "dir": "" if parent == "." else parent,
                "title": extract_title(text, path.stem),
                "summary": extract_summary(text),
                "content": text,
            }
        )
    # 依目錄分組，根目錄在前；同目錄中 README.md 排第一，其餘依檔名
    docs.sort(key=lambda d: (d["dir"], d["path"].rsplit("/", 1)[-1] != "README.md", d["path"]))
    return docs


def render(docs) -> str:
    data = json.dumps(docs, ensure_ascii=False, indent=1)
    # 避免文件內容裡的 </script> 提早結束 script 區塊
    data = data.replace("</", "<\\/")
    return TEMPLATE.replace("__DOCS_DATA__", data)


def current_output() -> str:
    return OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""


def regenerate(quiet: bool = False) -> bool:
    """重新產生 index.html，回傳是否有寫檔。"""
    docs = collect()
    html = render(docs)
    if html == current_output():
        if not quiet:
            print(f"index.html 已是最新（{len(docs)} 份文件）")
        return False
    OUTPUT.write_text(html, encoding="utf-8")
    print(f"已重新產生 docs/index.html（{len(docs)} 份文件）")
    return True


def hook() -> int:
    """Claude Code PostToolUse hook：只在改到 docs/ 下的 .md 時重新產生。"""
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    file_path = (payload.get("tool_input") or {}).get("file_path")
    if file_path and is_indexed(Path(file_path)):
        regenerate(quiet=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="產生 docs/index.html 文件索引")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="只檢查是否為最新，過期時 exit 1")
    group.add_argument("--hook", action="store_true", help="給 Claude Code hook 使用，從 stdin 讀取工具輸入")
    args = parser.parse_args()

    if args.hook:
        return hook()
    if args.check:
        if render(collect()) != current_output():
            print("docs/index.html 已過期，請執行：python3 docs/index.py", file=sys.stderr)
            return 1
        print("docs/index.html 為最新")
        return 0
    regenerate()
    return 0


TEMPLATE = r"""<!doctype html>
<!-- 本檔由 docs/index.py 自動產生，請勿手動修改。 -->
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>rules-lawyer 文件</title>
<script src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/dompurify@3.1.6/dist/purify.min.js"></script>
<style>
:root {
  --bg: #ffffff; --bg-side: #f6f7f9; --fg: #1f2328; --muted: #656d76;
  --border: #d8dee4; --accent: #0969da; --active: #ddf4ff; --mark: #fff8c5;
  --code-bg: #f3f4f6;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0d1117; --bg-side: #161b22; --fg: #e6edf3; --muted: #8d96a0;
    --border: #30363d; --accent: #4493f8; --active: #1f2d3d; --mark: #5a4a00;
    --code-bg: #1c2128;
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
body {
  background: var(--bg); color: var(--fg);
  font: 15px/1.7 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
  display: grid; grid-template-columns: 320px 1fr;
}
aside {
  background: var(--bg-side); border-right: 1px solid var(--border);
  height: 100vh; position: sticky; top: 0; display: flex; flex-direction: column;
}
.brand { padding: 18px 18px 8px; font-weight: 700; font-size: 17px; }
.search { padding: 0 14px 6px; }
.search input {
  width: 100%; padding: 8px 10px; font: inherit; color: var(--fg);
  background: var(--bg); border: 1px solid var(--border); border-radius: 6px;
}
.search input:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
#count { padding: 0 18px 8px; color: var(--muted); font-size: 12px; }
nav { overflow-y: auto; padding: 0 8px 24px; flex: 1; }
nav h2.group { font-size: 12px; color: var(--muted); margin: 14px 10px 4px; font-weight: 600; letter-spacing: .03em; }
nav ul { list-style: none; margin: 0; padding: 0; }
nav a {
  display: block; padding: 6px 10px; border-radius: 6px; color: var(--fg); text-decoration: none;
}
nav a:hover { background: var(--active); }
nav a.active { background: var(--active); box-shadow: inset 3px 0 0 var(--accent); }
nav .t { display: block; font-weight: 500; }
nav .p { display: block; font-size: 12px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
nav .s { display: block; font-size: 12px; color: var(--muted); line-height: 1.5; margin-top: 2px; }
nav mark { background: var(--mark); color: inherit; border-radius: 2px; }
.empty { color: var(--muted); padding: 10px; }
main { min-width: 0; padding: 32px 48px 80px; }
article { max-width: 860px; }
.meta { color: var(--muted); font-size: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; margin-bottom: 8px; }
article h1, article h2, article h3 { line-height: 1.3; }
article h1 { font-size: 28px; border-bottom: 1px solid var(--border); padding-bottom: 8px; }
article h2 { font-size: 21px; border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-top: 32px; }
article a { color: var(--accent); }
article code { background: var(--code-bg); padding: 1px 5px; border-radius: 4px; font-size: 90%; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
article pre { background: var(--code-bg); padding: 14px; border-radius: 6px; overflow-x: auto; }
article pre code { background: none; padding: 0; }
article table { border-collapse: collapse; display: block; overflow-x: auto; }
article th, article td { border: 1px solid var(--border); padding: 6px 12px; }
article th { background: var(--bg-side); }
article blockquote { margin: 0; padding: 0 14px; color: var(--muted); border-left: 4px solid var(--border); }
pre.raw { white-space: pre-wrap; }
@media (max-width: 760px) {
  body { display: block; }
  aside { position: static; height: auto; max-height: 45vh; border-right: 0; border-bottom: 1px solid var(--border); }
  main { padding: 20px 16px 60px; }
}
</style>
</head>
<body>
<aside>
  <div class="brand">rules-lawyer 文件</div>
  <div class="search"><input id="q" type="search" placeholder="搜尋標題、路徑或內文（按 / 聚焦）" autocomplete="off"></div>
  <div id="count"></div>
  <nav id="nav"></nav>
</aside>
<main><article id="view"></article></main>

<script id="docs-data" type="application/json">
__DOCS_DATA__
</script>
<script>
(function () {
  const DOCS = JSON.parse(document.getElementById("docs-data").textContent);
  const byPath = new Map(DOCS.map(d => [d.path, d]));
  const $ = s => document.querySelector(s);
  const esc = s => s.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function currentPath() {
    const h = decodeURI(location.hash.replace(/^#\/?/, ""));
    return h || (DOCS[0] && DOCS[0].path) || "";
  }

  function snippet(content, q) {
    const i = content.toLowerCase().indexOf(q);
    if (i < 0) return "";
    const s = Math.max(0, i - 30);
    return (s > 0 ? "…" : "") + esc(content.slice(s, i)) +
      "<mark>" + esc(content.slice(i, i + q.length)) + "</mark>" +
      esc(content.slice(i + q.length, i + q.length + 60)) + "…";
  }

  function renderList() {
    const q = $("#q").value.trim().toLowerCase();
    const items = q
      ? DOCS.filter(d => (d.title + "\n" + d.path + "\n" + d.content).toLowerCase().includes(q))
      : DOCS;
    $("#count").textContent = q ? items.length + " 筆結果" : DOCS.length + " 份文件";
    let html = "", cur = null;
    for (const d of items) {
      if (d.dir !== cur) {
        if (cur !== null) html += "</ul>";
        cur = d.dir;
        html += '<h2 class="group">' + esc(d.dir === "" ? "docs/" : "docs/" + d.dir + "/") + "</h2><ul>";
      }
      const s = q ? snippet(d.content, q) : esc(d.summary);
      html += '<li><a href="#/' + encodeURI(d.path) + '" data-path="' + esc(d.path) + '">' +
        '<span class="t">' + esc(d.title) + "</span>" +
        '<span class="p">' + esc(d.path) + "</span>" +
        (s ? '<span class="s">' + s + "</span>" : "") + "</a></li>";
    }
    if (cur !== null) html += "</ul>";
    $("#nav").innerHTML = items.length ? html : '<p class="empty">找不到符合的文件</p>';
    markActive();
  }

  function markActive() {
    const p = currentPath();
    for (const a of document.querySelectorAll("nav a")) a.classList.toggle("active", a.dataset.path === p);
  }

  // 把相對於某文件目錄的連結，解析成相對於 docs/ 的路徑
  function resolve(dir, rel) {
    const parts = dir ? dir.split("/") : [];
    for (const seg of rel.split("/")) {
      if (seg === "" || seg === ".") continue;
      if (seg === ".." && parts.length && parts[parts.length - 1] !== "..") parts.pop();
      else parts.push(seg);
    }
    return parts.join("/");
  }

  function fixLinks(doc) {
    for (const a of $("#view").querySelectorAll("a[href]")) {
      const href = a.getAttribute("href");
      if (/^([a-z][a-z0-9+.-]*:|#|\/)/i.test(href)) continue;
      const [p] = href.split("#");
      let t = resolve(doc.dir, decodeURIComponent(p));
      const target = [t, t ? t + "/README.md" : "README.md"].find(c => byPath.has(c));
      a.setAttribute("href", target ? "#/" + encodeURI(target) : encodeURI(t));
    }
  }

  function show() {
    const doc = byPath.get(currentPath());
    const view = $("#view");
    if (!doc) {
      view.innerHTML = "<h1>找不到文件</h1><p>" + esc(currentPath()) + " 不在索引中。</p>";
      markActive();
      return;
    }
    let body;
    if (window.marked) {
      body = marked.parse(doc.content);
      if (window.DOMPurify) body = DOMPurify.sanitize(body);
    } else {
      body = '<pre class="raw">' + esc(doc.content) + "</pre>";
    }
    view.innerHTML = '<div class="meta">docs/' + esc(doc.path) + "</div>" + body;
    fixLinks(doc);
    document.title = doc.title + " · rules-lawyer 文件";
    markActive();
    window.scrollTo(0, 0);
  }

  $("#q").addEventListener("input", renderList);
  document.addEventListener("keydown", e => {
    if (e.key === "/" && document.activeElement !== $("#q")) { e.preventDefault(); $("#q").focus(); }
    if (e.key === "Escape" && document.activeElement === $("#q")) { $("#q").value = ""; renderList(); }
  });
  window.addEventListener("hashchange", show);
  renderList();
  show();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
