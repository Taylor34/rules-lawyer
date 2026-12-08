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
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
OUTPUT = DOCS_DIR / "index.html"

# 不列入索引的檔名：給 agent 看的規則檔
EXCLUDED_NAMES = {"CLAUDE.md"}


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


def extract_status(text: str) -> str:
    """讀取 `- 狀態：xxx` 這一行（程式碼區塊內的不算），沒有則回傳空字串。"""
    in_code = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^\s*[-*]\s*狀態\s*[:：]\s*(.+?)\s*$", line)
        if m:
            return m.group(1)
    return ""


def previous_docs() -> dict:
    """讀取現有 index.html 內嵌的文件資料，用來沿用未變更文件的更新日期。"""
    m = re.search(
        r'<script id="docs-data" type="application/json">\n(.*?)\n</script>',
        current_output(),
        re.S,
    )
    if not m:
        return {}
    try:
        return {d["path"]: d for d in json.loads(m.group(1))}
    except (json.JSONDecodeError, KeyError, TypeError):
        return {}


def git_date(path: Path):
    """檔案已 commit 且工作區沒有改動時，回傳最後一次 commit 的日期；否則回傳 None。"""
    try:
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", str(path)],
            cwd=DOCS_DIR, capture_output=True, text=True, check=True,
        ).stdout.strip()
        if dirty:
            return None
        date = subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", str(path)],
            cwd=DOCS_DIR, capture_output=True, text=True, check=True,
        ).stdout.strip()
        return date or None
    except (OSError, subprocess.CalledProcessError):
        return None


def updated_date(path: Path, rel: str, text: str, previous: dict) -> str:
    """決定文件的更新日期。

    1. 內容與上次產生時相同 → 沿用上次的日期（輸出保持決定性）
    2. 第一次列入索引，且已 commit、無改動 → 用 git 最後 commit 日期
    3. 其餘（新增或內容有變）→ 今天
    """
    prev = previous.get(rel)
    if prev and prev.get("content") == text and prev.get("updated"):
        return prev["updated"]
    if not prev:
        date = git_date(path)
        if date:
            return date
    return datetime.date.today().isoformat()


def collect():
    docs = []
    previous = previous_docs()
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
                "status": extract_status(text),
                "updated": updated_date(path, rel, text, previous),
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
  --code-bg: #f3f4f6; --badge: #eaeef2;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0d1117; --bg-side: #161b22; --fg: #e6edf3; --muted: #8d96a0;
    --border: #30363d; --accent: #4493f8; --active: #1f2d3d; --mark: #5a4a00;
    --code-bg: #1c2128; --badge: #262c36;
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
body {
  background: var(--bg); color: var(--fg);
  font: 15px/1.7 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
  display: grid; grid-template-columns: 320px 1fr;
}
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
input, select, button { font: inherit; color: var(--fg); }
input[type=search], select {
  background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px;
}
input[type=search]:focus, select:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
button.link { background: none; border: 0; padding: 0; color: var(--accent); cursor: pointer; font-size: inherit; }

/* 側欄 */
aside {
  background: var(--bg-side); border-right: 1px solid var(--border);
  height: 100vh; position: sticky; top: 0; display: flex; flex-direction: column;
}
.brand { display: block; padding: 18px 18px 10px; font-weight: 700; font-size: 17px; color: var(--fg); text-decoration: none; }
.brand:hover { color: var(--accent); }
.side-tools { padding: 0 14px 6px; display: grid; gap: 6px; }
.side-tools input { width: 100%; }
.side-tools select { width: 100%; font-size: 13px; }
.count-row { display: flex; align-items: center; justify-content: space-between; padding: 2px 14px 10px 18px; }
#count { color: var(--muted); font-size: 12px; }
.fold-btns { display: flex; gap: 4px; }
.fold-btns button {
  width: 26px; height: 24px; padding: 0; border: 1px solid var(--border); border-radius: 6px;
  background: var(--bg); color: var(--muted); cursor: pointer; font-size: 14px; line-height: 1;
}
.fold-btns button:hover:not(:disabled) { color: var(--accent); border-color: var(--accent); }
.fold-btns button:disabled { opacity: .4; cursor: default; }
nav { overflow-y: auto; padding: 0 12px 24px; flex: 1; }
.folder { border: 1px solid var(--border); border-radius: 8px; background: var(--bg); margin: 0 0 12px; overflow: hidden; }
.folder summary {
  display: flex; align-items: center; gap: 8px; padding: 8px 12px; cursor: pointer; user-select: none;
  font-size: 13px; font-weight: 600; background: var(--bg-side); list-style: none;
}
.folder summary::-webkit-details-marker { display: none; }
.folder summary::before { content: "▸"; color: var(--muted); transition: transform .15s; }
.folder[open] summary::before { transform: rotate(90deg); }
.folder[open] summary { border-bottom: 1px solid var(--border); }
.folder summary .n { margin-left: auto; color: var(--muted); font-weight: 400; font-size: 12px; }
nav ul { list-style: none; margin: 0; padding: 4px; }
nav a { display: block; padding: 6px 10px; border-radius: 6px; color: var(--fg); text-decoration: none; }
nav a:hover { background: var(--active); }
nav a.active { background: var(--active); box-shadow: inset 3px 0 0 var(--accent); }
nav .t { display: block; font-weight: 500; line-height: 1.45; }
nav .sub { display: flex; justify-content: space-between; gap: 10px; font-size: 12px; color: var(--muted); }
nav .p { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
nav .u { flex-shrink: 0; }
.s { display: block; font-size: 12px; color: var(--muted); line-height: 1.5; margin-top: 2px; }
mark { background: var(--mark); color: inherit; border-radius: 2px; }
.empty { color: var(--muted); padding: 10px; }

/* 內容區 */
main { min-width: 0; padding: 32px 48px 80px; }
article { max-width: 920px; }
.meta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px; color: var(--muted); font-size: 12px; margin-bottom: 8px; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; background: var(--badge); color: var(--fg); font-size: 12px; white-space: nowrap; }
article h1, article h2, article h3 { line-height: 1.3; }
article h1 { font-size: 28px; border-bottom: 1px solid var(--border); padding-bottom: 8px; }
article h2 { font-size: 21px; border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-top: 32px; }
article a { color: var(--accent); }
.doc code { background: var(--code-bg); padding: 1px 5px; border-radius: 4px; font-size: 90%; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.doc pre { background: var(--code-bg); padding: 14px; border-radius: 6px; overflow-x: auto; }
.doc pre code { background: none; padding: 0; }
.doc table { border-collapse: collapse; display: block; overflow-x: auto; }
.doc img { max-width: 100%; height: auto; }
.doc th, .doc td { border: 1px solid var(--border); padding: 6px 12px; }
.doc th { background: var(--bg-side); }
.doc blockquote { margin: 0; padding: 0 14px; color: var(--muted); border-left: 4px solid var(--border); }
pre.raw { white-space: pre-wrap; }
.doc .mermaid { margin: 16px 0; overflow-x: auto; text-align: center; }
.doc .mermaid svg { max-width: 100%; height: auto; }

/* 起始頁 */
.home h1 { border: 0; padding: 0; margin: 0 0 4px; }
.lead { color: var(--muted); margin: 0 0 20px; }
.stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-bottom: 20px; }
.stat { border: 1px solid var(--border); border-radius: 8px; padding: 12px 16px; background: var(--bg-side); }
.stat .k { font-size: 12px; color: var(--muted); }
.stat .v { font-size: 22px; font-weight: 700; }
.home .big { width: 100%; font-size: 16px; padding: 10px 14px; }
.filters { display: flex; flex-wrap: wrap; align-items: end; gap: 10px 14px; margin: 12px 0 18px; }
.filters label { display: grid; gap: 4px; font-size: 12px; color: var(--muted); }
.filters select { font-size: 14px; min-width: 120px; }
.result-head { display: flex; justify-content: space-between; color: var(--muted); font-size: 13px; margin-bottom: 6px; }
.results { width: 100%; border-collapse: collapse; }
.results th { text-align: left; font-size: 12px; color: var(--muted); font-weight: 600; padding: 8px 10px; border-bottom: 1px solid var(--border); white-space: nowrap; }
.results td { padding: 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
.results tr:hover td { background: var(--active); }
.results a { color: var(--fg); text-decoration: none; font-weight: 500; }
.results a:hover { color: var(--accent); }
.results .file { font-size: 12px; color: var(--muted); }
.results .date { white-space: nowrap; font-size: 13px; }

@media (max-width: 760px) {
  body { display: block; }
  aside { position: static; height: auto; max-height: 45vh; border-right: 0; border-bottom: 1px solid var(--border); }
  main { padding: 20px 16px 60px; }
  .stats { grid-template-columns: 1fr 1fr; }
  .results .col-dir { display: none; }
}
</style>
</head>
<body>
<aside>
  <a class="brand" href="#/">rules-lawyer 文件</a>
  <div class="side-tools">
    <input class="q-input" type="search" placeholder="搜尋標題、路徑或內文（按 / 聚焦）" autocomplete="off">
    <select class="sort-select" aria-label="排序"></select>
  </div>
  <div class="count-row">
    <span id="count"></span>
    <span class="fold-btns">
      <button type="button" id="fold-toggle" title="全部展開" aria-label="全部展開" aria-pressed="false">⊞</button>
    </span>
  </div>
  <nav id="nav"></nav>
</aside>
<main><article id="view"></article></main>

<script id="docs-data" type="application/json">
__DOCS_DATA__
</script>
<script>
(function () {
  const DOCS = JSON.parse(document.getElementById("docs-data").textContent);
  DOCS.forEach((d, i) => { d.i = i; });
  const byPath = new Map(DOCS.map(d => [d.path, d]));
  const DIRS = [...new Set(DOCS.map(d => d.dir))];
  const STATUSES = [...new Set(DOCS.map(d => d.status).filter(Boolean))];
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dirLabel = dir => dir === "" ? "docs/" : "docs/" + dir + "/";
  const fileName = p => p.split("/").pop();

  // 標題筆畫排序：繁中依筆畫，英數在前
  const stroke = new Intl.Collator("zh-Hant-TW-u-co-stroke", { numeric: true });
  const SORTS = [
    ["default", "依資料夾", (a, b) => a.i - b.i],
    ["updated-desc", "最近更新", (a, b) => (b.updated || "").localeCompare(a.updated || "") || a.i - b.i],
    ["updated-asc", "最早更新", (a, b) => (a.updated || "").localeCompare(b.updated || "") || a.i - b.i],
    ["stroke", "標題筆畫（少→多）", (a, b) => stroke.compare(a.title, b.title) || a.i - b.i],
  ];
  const RANGES = [["all", "全部"], ["7", "7 天內"], ["30", "30 天內"], ["90", "90 天內"]];

  const store = {
    get(k) { try { return localStorage.getItem("rl-docs:" + k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem("rl-docs:" + k, v); } catch (e) { /* 無法儲存時忽略 */ } },
  };
  const state = { q: "", sort: "default", dir: "*", range: "all", status: "*" };
  const savedSort = store.get("sort");
  if (SORTS.some(s => s[0] === savedSort)) state.sort = savedSort;

  // 展開中的資料夾；預設全部收合，有搜尋或篩選時自動全開
  const expanded = new Set();

  function isFiltered() {
    return state.q.trim() !== "" || state.dir !== "*" || state.range !== "all" || state.status !== "*";
  }

  function results() {
    const q = state.q.trim().toLowerCase();
    const now = Date.now();
    const cmp = SORTS.find(s => s[0] === state.sort)[2];
    return DOCS.filter(d => {
      if (q && !(d.title + "\n" + d.path + "\n" + d.content).toLowerCase().includes(q)) return false;
      if (state.dir !== "*" && d.dir !== state.dir) return false;
      if (state.status === "" && d.status) return false;
      if (state.status !== "*" && state.status !== "" && d.status !== state.status) return false;
      if (state.range !== "all") {
        if (!d.updated) return false;
        const age = (now - new Date(d.updated + "T00:00:00").getTime()) / 864e5;
        if (age > Number(state.range)) return false;
      }
      return true;
    }).sort(cmp);
  }

  function snippet(content, q) {
    const i = content.toLowerCase().indexOf(q);
    if (i < 0) return "";
    const s = Math.max(0, i - 30);
    return (s > 0 ? "…" : "") + esc(content.slice(s, i)) +
      "<mark>" + esc(content.slice(i, i + q.length)) + "</mark>" +
      esc(content.slice(i + q.length, i + q.length + 60)) + "…";
  }

  function options(list, value) {
    return list.map(([v, label]) => '<option value="' + esc(v) + '"' + (v === value ? " selected" : "") + ">" + esc(label) + "</option>").join("");
  }

  // ---- 側欄 ----
  function renderNav(items) {
    const q = state.q.trim().toLowerCase();
    $("#count").innerHTML = isFiltered()
      ? items.length + " / " + DOCS.length + " 份文件 · <button class=\"link\" data-reset>清除篩選</button>"
      : DOCS.length + " 份文件";
    let html = "";
    for (const dir of DIRS) {
      const list = items.filter(d => d.dir === dir);
      if (!list.length) continue;
      const open = isFiltered() || expanded.has(dir) ? " open" : "";
      html += '<details class="folder" data-dir="' + esc(dir) + '"' + open + ">" +
        '<summary class="mono">' + esc(dirLabel(dir)) + '<span class="n">' + list.length + "</span></summary><ul>";
      for (const d of list) {
        const s = q ? snippet(d.content, q) : "";
        html += '<li><a href="#/' + encodeURI(d.path) + '" data-path="' + esc(d.path) + '">' +
          '<span class="t">' + esc(d.title) + "</span>" +
          '<span class="sub mono"><span class="p">' + esc(fileName(d.path)) + "</span>" +
          '<span class="u">' + esc(d.updated || "") + "</span></span>" +
          (s ? '<span class="s">' + s + "</span>" : "") + "</a></li>";
      }
      html += "</ul></details>";
    }
    $("#nav").innerHTML = items.length ? html : '<p class="empty">找不到符合的文件</p>';
    markActive();
    syncFoldToggle();
  }

  // 全開／全關切換鈕：圖示依側欄實際狀態決定（含搜尋自動全開），全部展開時顯示「收合」
  function allFoldersOpen() {
    const ds = $$("details.folder");
    return ds.length > 0 && ds.every(d => d.open);
  }

  function syncFoldToggle() {
    const btn = $("#fold-toggle");
    const open = allFoldersOpen();
    const label = open ? "全部收合" : "全部展開";
    btn.textContent = open ? "⊟" : "⊞";
    btn.title = label;
    btn.setAttribute("aria-label", label);
    btn.setAttribute("aria-pressed", String(open));
    btn.disabled = $$("details.folder").length === 0;
  }

  $("#nav").addEventListener("toggle", e => {
    if (!e.target.matches("details.folder")) return;
    if (!isFiltered()) {
      if (e.target.open) expanded.add(e.target.dataset.dir);
      else expanded.delete(e.target.dataset.dir);
    }
    syncFoldToggle();
  }, true);

  // ---- 起始頁 ----
  function renderHome() {
    const latest = DOCS.map(d => d.updated || "").sort().pop() || "—";
    const statusOpts = [["*", "全部"]].concat(STATUSES.map(s => [s, s]), [["", "（無狀態）"]]);
    $("#view").innerHTML =
      '<section class="home">' +
      "<h1>rules-lawyer 文件</h1>" +
      '<p class="lead">搜尋、篩選 docs/ 下的所有文件。</p>' +
      '<div class="stats">' +
      '<div class="stat"><div class="k">文件</div><div class="v">' + DOCS.length + "</div></div>" +
      '<div class="stat"><div class="k">資料夾</div><div class="v">' + DIRS.length + "</div></div>" +
      '<div class="stat"><div class="k">最近更新</div><div class="v mono">' + esc(latest) + "</div></div>" +
      "</div>" +
      '<input class="q-input big" type="search" placeholder="搜尋標題、路徑或內文…" autocomplete="off">' +
      '<div class="filters">' +
      '<label>資料夾<select data-f="dir">' + options([["*", "全部"]].concat(DIRS.map(d => [d, dirLabel(d)])), state.dir) + "</select></label>" +
      '<label>更新時間<select data-f="range">' + options(RANGES, state.range) + "</select></label>" +
      (STATUSES.length ? '<label>狀態<select data-f="status">' + options(statusOpts, state.status) + "</select></label>" : "") +
      '<label>排序<select class="sort-select"></select></label>' +
      '<button class="link" data-reset>清除篩選</button>' +
      "</div>" +
      '<div class="result-head"><span id="result-count"></span></div>' +
      '<table class="results"><thead><tr><th>標題</th><th class="col-dir">資料夾</th>' +
      (STATUSES.length ? "<th>狀態</th>" : "") + "<th>更新日期</th></tr></thead><tbody id=\"result-rows\"></tbody></table>" +
      "</section>";
    syncControls();
  }

  function renderResults(items) {
    const rows = $("#result-rows");
    if (!rows) return;
    const q = state.q.trim().toLowerCase();
    $("#result-count").textContent = isFiltered() ? "符合 " + items.length + " 份" : "共 " + items.length + " 份";
    const cols = STATUSES.length ? 4 : 3;
    rows.innerHTML = items.length ? items.map(d => {
      const s = q ? snippet(d.content, q) : "";
      return "<tr><td>" +
        '<a href="#/' + encodeURI(d.path) + '">' + esc(d.title) + "</a>" +
        '<div class="file mono">' + esc(fileName(d.path)) + "</div>" +
        (s ? '<span class="s">' + s + "</span>" : "") + "</td>" +
        '<td class="col-dir mono">' + esc(dirLabel(d.dir)) + "</td>" +
        (STATUSES.length ? "<td>" + (d.status ? '<span class="badge">' + esc(d.status) + "</span>" : "") + "</td>" : "") +
        '<td class="date mono">' + esc(d.updated || "") + "</td></tr>";
    }).join("") : '<tr><td colspan="' + cols + '" class="empty">找不到符合的文件</td></tr>';
  }

  // ---- 文件頁 ----
  function resolve(dir, rel) {
    const parts = dir ? dir.split("/") : [];
    for (const seg of rel.split("/")) {
      if (seg === "" || seg === ".") continue;
      if (seg === ".." && parts.length && parts[parts.length - 1] !== "..") parts.pop();
      else parts.push(seg);
    }
    return parts.join("/");
  }

  function safeDecode(s) {
    try { return decodeURIComponent(s); } catch (e) { return s; }
  }

  // 文件頁的網址是 #/<路徑>，連到標題時再接 #<錨點>，例如 #/glossary.md#token
  function docHref(path, anchor) {
    return "#/" + encodeURI(path) + (anchor ? "#" + encodeURIComponent(anchor) : "");
  }

  // 依 GitHub 的規則產生標題錨點：轉小寫、去掉標點與符號、空白換成連字號；
  // 同名標題第二個起加 -1、-2。這樣 Markdown 裡寫給 GitHub 的錨點在索引頁也能用。
  function slugify(text) {
    return text.trim().toLowerCase().replace(/[^\p{L}\p{M}\p{N}\p{Pc} -]/gu, "").replace(/ /g, "-");
  }

  // 錨點記在 data-anchor 而不是 id，避免和索引頁本身的 id（nav、view、count…）撞名
  function addAnchors() {
    const seen = new Set();
    for (const h of $("#view").querySelectorAll(".doc h1, .doc h2, .doc h3, .doc h4, .doc h5, .doc h6")) {
      const base = slugify(h.textContent);
      let slug = base;
      for (let n = 1; seen.has(slug); n++) slug = base + "-" + n;
      seen.add(slug);
      h.dataset.anchor = slug;
    }
  }

  function scrollToAnchor(anchor) {
    const el = Array.from($("#view").querySelectorAll("[data-anchor]")).find(h => h.dataset.anchor === anchor);
    if (el) el.scrollIntoView();
    return Boolean(el);
  }

  function fixLinks(doc) {
    for (const a of $("#view").querySelectorAll(".doc a[href]")) {
      const href = a.getAttribute("href");
      // 同一份文件內的錨點
      if (href.startsWith("#")) {
        a.setAttribute("href", docHref(doc.path, safeDecode(href.slice(1))));
        continue;
      }
      if (/^([a-z][a-z0-9+.-]*:|\/)/i.test(href)) continue;
      const i = href.indexOf("#");
      const p = i < 0 ? href : href.slice(0, i);
      const anchor = i < 0 ? "" : safeDecode(href.slice(i + 1));
      const t = resolve(doc.dir, safeDecode(p));
      const target = [t, t ? t + "/README.md" : "README.md"].find(c => byPath.has(c));
      a.setAttribute("href", target ? docHref(target, anchor) : encodeURI(t) + (i < 0 ? "" : href.slice(i)));
    }
    // 圖片的相對路徑是相對於文件所在目錄寫的，索引頁位於 docs/，要換算成相對於 docs/ 的路徑
    for (const img of $("#view").querySelectorAll(".doc img[src]")) {
      const src = img.getAttribute("src");
      if (/^([a-z][a-z0-9+.-]*:|#|\/)/i.test(src)) continue;
      const [, p, rest] = src.match(/^([^?#]*)(.*)$/);
      let decoded;
      try { decoded = decodeURIComponent(p); } catch (e) { continue; }
      img.setAttribute("src", encodeURI(resolve(doc.dir, decoded)) + rest);
    }
  }

  // ---- Mermaid 圖表 ----
  // 只有文件含 mermaid 區塊時才載入（檔案約 5.5MB）；載入或繪製失敗時保留原本的程式碼區塊。
  const MERMAID_SRC = "https://cdn.jsdelivr.net/npm/mermaid@12.3.0/dist/mermaid.min.js";
  let mermaidReady = null;
  let mermaidSeq = 0;

  function loadMermaid() {
    if (!mermaidReady) {
      mermaidReady = new Promise((ok, fail) => {
        const s = document.createElement("script");
        s.src = MERMAID_SRC;
        s.onload = () => {
          if (!window.mermaid) return fail(new Error("mermaid 未載入"));
          mermaid.initialize({
            startOnLoad: false,
            securityLevel: "strict",
            theme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "default",
          });
          ok(window.mermaid);
        };
        s.onerror = () => fail(new Error("mermaid 載入失敗"));
        document.head.appendChild(s);
      });
      // 失敗後清掉，下次開啟含圖表的文件時再試一次
      mermaidReady.catch(() => { mermaidReady = null; });
    }
    return mermaidReady;
  }

  async function renderMermaid() {
    const blocks = Array.from($("#view").querySelectorAll(".doc pre > code.language-mermaid"));
    if (!blocks.length) return;
    let m;
    try {
      m = await loadMermaid();
    } catch (e) {
      return;
    }
    for (const code of blocks) {
      const pre = code.parentElement;
      // 等待期間使用者可能已切到別的文件
      if (!pre.isConnected) continue;
      const id = "mermaid-" + (++mermaidSeq);
      try {
        // 先檢查語法：直接 render 語法錯誤的圖，mermaid 會在 body 留下一張錯誤圖。
        // 語法錯誤時 parse 會拋出含行號的錯誤，由下方 catch 印到 console 提示撰寫者。
        await m.parse(code.textContent);
        const { svg } = await m.render(id, code.textContent);
        if (!pre.isConnected) continue;
        const box = document.createElement("div");
        box.className = "mermaid";
        box.innerHTML = svg;
        pre.replaceWith(box);
      } catch (e) {
        console.warn("mermaid 語法錯誤或繪製失敗，保留原始碼", e);
        // render 中途失敗時，清掉 mermaid 暫時掛在 body 的節點
        for (const el of document.querySelectorAll("#" + id + ", #d" + id)) el.remove();
      }
    }
  }

  function renderDoc(doc) {
    let body;
    if (window.marked) {
      body = marked.parse(doc.content);
      if (window.DOMPurify) body = DOMPurify.sanitize(body);
    } else {
      body = '<pre class="raw">' + esc(doc.content) + "</pre>";
    }
    $("#view").innerHTML =
      '<div class="meta"><span class="mono">docs/' + esc(doc.path) + "</span>" +
      (doc.updated ? "<span>更新 " + esc(doc.updated) + "</span>" : "") +
      (doc.status ? '<span class="badge">' + esc(doc.status) + "</span>" : "") +
      '</div><div class="doc">' + body + "</div>";
    addAnchors();
    fixLinks(doc);
    document.title = doc.title + " · rules-lawyer 文件";
    return renderMermaid();
  }

  // ---- 狀態同步與路由 ----
  function syncControls() {
    for (const el of $$(".q-input")) if (el.value !== state.q) el.value = state.q;
    for (const el of $$(".sort-select")) el.innerHTML = options(SORTS.map(s => [s[0], s[1]]), state.sort);
    for (const el of $$("[data-f]")) el.value = state[el.dataset.f];
  }

  function update() {
    const items = results();
    renderNav(items);
    renderResults(items);
  }

  // 網址的 hash 拆成文件路徑與錨點：#/glossary.md#token → { path: "glossary.md", anchor: "token" }
  function currentRoute() {
    const h = location.hash.replace(/^#\/?/, "");
    const i = h.indexOf("#");
    let path = i < 0 ? h : h.slice(0, i);
    try { path = decodeURI(path); } catch (e) { /* 保留原字串 */ }
    return { path, anchor: i < 0 ? "" : safeDecode(h.slice(i + 1)) };
  }

  function currentPath() {
    return currentRoute().path;
  }

  function markActive() {
    const p = currentPath();
    for (const a of $$("nav a")) a.classList.toggle("active", a.dataset.path === p);
  }

  let shownPath = null;  // 目前畫在頁面上的文件

  function route() {
    const { path: p, anchor } = currentRoute();
    // 同一份文件內跳到另一個標題：不重畫，只捲動
    if (p && p === shownPath && anchor) {
      scrollToAnchor(anchor);
      return;
    }
    shownPath = null;
    let rendered = null;
    if (!p) {
      renderHome();
      document.title = "rules-lawyer 文件";
    } else if (byPath.has(p)) {
      // 展開目前文件所在的資料夾，讓側欄看得到目前位置
      expanded.add(byPath.get(p).dir);
      rendered = renderDoc(byPath.get(p));
      shownPath = p;
    } else {
      $("#view").innerHTML = '<h1>找不到文件</h1><p class="mono">' + esc(p) + '</p><p><a href="#/">回到起始頁</a></p>';
    }
    update();
    if (!(anchor && scrollToAnchor(anchor))) window.scrollTo(0, 0);
    // Mermaid 圖畫完會改變版面高度，網址沒變的話再捲一次，才會停在正確的標題
    if (anchor && rendered) {
      const hash = location.hash;
      rendered.then(() => { if (location.hash === hash) scrollToAnchor(anchor); });
    }
  }

  document.addEventListener("input", e => {
    if (e.target.matches(".q-input")) {
      state.q = e.target.value;
      syncControls();
      update();
    }
  });
  document.addEventListener("change", e => {
    const el = e.target;
    if (el.matches(".sort-select")) {
      state.sort = el.value;
      store.set("sort", state.sort);
    } else if (el.matches("[data-f]")) {
      state[el.dataset.f] = el.value;
    } else return;
    syncControls();
    update();
  });
  document.addEventListener("click", e => {
    if (e.target.closest("#fold-toggle")) {
      const open = !allFoldersOpen();
      if (!isFiltered()) {
        expanded.clear();
        if (open) DIRS.forEach(d => expanded.add(d));
      }
      for (const el of $$("details.folder")) el.open = open;
      syncFoldToggle();
      return;
    }
    if (e.target.closest("[data-reset]")) {
      Object.assign(state, { q: "", dir: "*", range: "all", status: "*" });
      syncControls();
      update();
    }
  });
  document.addEventListener("keydown", e => {
    const inInput = e.target.matches("input, select, textarea");
    if (e.key === "/" && !inInput) {
      e.preventDefault();
      ($(".home .q-input") || $(".q-input")).focus();
    }
    if (e.key === "Escape" && e.target.matches(".q-input")) {
      state.q = "";
      syncControls();
      update();
    }
  });
  window.addEventListener("hashchange", route);
  syncControls();
  route();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
