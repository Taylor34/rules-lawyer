#!/usr/bin/env python3
"""為 Asana 專案建立 pipeline 需要的區段與 workspace tag（冪等，可重跑）。

做的事：
  1. 確認專案內有 To Do → Doing → Verification → Done 四個區段。
     - 已存在的區段略過。
     - To Do 不存在時，若有 Asana 預設名稱的空區段（「未命名區段」或
       "Untitled section"）就改名沿用，否則新增。
     - 其餘區段新增時，依順序插入在前一個區段之後。
  2. 確認 workspace 內有 agent、hands-on、decision、review 四個 tag（已有同名就略過）。
  3. 讀回並列出區段與 tag 的名稱與 GID。

用法：
  python3 -I scripts/asana_setup.py [--project <GID>] [--dry-run]

token 來源（依序）：環境變數 ASANA_PAT，或 ~/.asana-pipeline/.env 的 ASANA_PAT= 一行。
token 只放在記憶體中的 Authorization 標頭，不會被輸出、寫檔或放進指令列參數。

只使用標準函式庫。任何 HTTP 錯誤都會印出狀態碼與回應摘要後以非 0 結束。
"""
import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://app.asana.com/api/1.0"
ENV_FILE = pathlib.Path.home() / ".asana-pipeline" / ".env"

# rules-lawyer 專案的 GID；可用 --project 覆寫
DEFAULT_PROJECT = "1220196655459846"

# 區段清單，依 pipeline 順序排列（第一個是 To Do，會沿用預設空區段）
SECTIONS = ["To Do", "Doing", "Verification", "Done"]
# Asana 新專案預設的空區段名稱（依介面語言而異）
DEFAULT_SECTION_NAMES = {"未命名區段", "Untitled section"}

# workspace 層級 tag：名稱 -> 顏色
TAGS = {
    "agent": "light-blue",
    "hands-on": "light-green",
    "decision": "light-orange",
    "review": "light-purple",
}

PAGE_LIMIT = 100


def load_token():
    """取得 PAT。找不到就結束，錯誤訊息不含任何 token 內容。"""
    token = os.environ.get("ASANA_PAT", "").strip()
    if token:
        return token
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("ASANA_PAT="):
                token = line.split("=", 1)[1].strip().strip("\"'")
                if token:
                    return token
    except OSError:
        pass
    sys.exit("找不到 ASANA_PAT：請設定環境變數，或在 ~/.asana-pipeline/.env 設定（見 scripts/README.md）")


class Asana:
    def __init__(self, token):
        self._headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def request(self, method, path, data=None):
        """送出請求並回傳完整 JSON（含 data 與 next_page）。HTTP 錯誤時印出摘要並結束。"""
        body = json.dumps({"data": data}).encode() if data is not None else None
        req = urllib.request.Request(BASE + path, data=body, method=method, headers=self._headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            summary = e.read().decode("utf-8", "replace")[:300]
            sys.exit(f"HTTP 錯誤：{method} {path} -> {e.code} {summary}")
        except urllib.error.URLError as e:
            sys.exit(f"連線失敗：{method} {path} -> {e.reason}")

    def get(self, path):
        return self.request("GET", path)["data"]

    def get_all(self, path, fields="name"):
        """列出所有分頁的結果（跟著 next_page.offset 走到沒有下一頁）。"""
        items, offset = [], None
        while True:
            query = {"limit": PAGE_LIMIT, "opt_fields": fields}
            if offset:
                query["offset"] = offset
            payload = self.request("GET", path + "?" + urllib.parse.urlencode(query))
            items.extend(payload["data"])
            offset = (payload.get("next_page") or {}).get("offset")
            if not offset:
                return items


class Reporter:
    """統一輸出格式，並統計變更數。"""

    def __init__(self, dry_run):
        self.dry_run = dry_run
        self.changes = 0

    def skip(self, kind, name):
        print(f"  [{kind}] {name}：已存在，略過")

    def change(self, kind, name, done, planned):
        self.changes += 1
        print(f"  [{kind}] {name}：{planned if self.dry_run else done}")


def ensure_sections(api, project, report):
    print("區段：")
    existing = api.get_all(f"/projects/{project}/sections")
    by_name = {}
    for s in existing:
        by_name.setdefault(s["name"], s["gid"])
    prev = None  # 前一個目標區段的 GID，用於 insert_after
    for index, name in enumerate(SECTIONS):
        if name in by_name:
            report.skip("區段", name)
            prev = by_name[name]
            continue
        if index == 0:
            placeholder = next((s for s in existing if s["name"] in DEFAULT_SECTION_NAMES), None)
            if placeholder:
                if not report.dry_run:
                    api.request("PUT", f"/sections/{placeholder['gid']}", {"name": name})
                report.change("區段", name, f"已改名（由「{placeholder['name']}」改名）",
                              f"會改名（由「{placeholder['name']}」改名）")
                prev = placeholder["gid"]
                continue
            # 沒有可沿用的空區段：新增，位置放在既有區段之前
            payload = {"name": name}
            if existing:
                payload["insert_before"] = existing[0]["gid"]
        else:
            payload = {"name": name, "insert_after": prev}
        if report.dry_run:
            report.change("區段", name, "", "會建立")
            prev = "(dry-run)"  # dry-run 沒有真實 GID，後續區段只列出計畫
        else:
            created = api.request("POST", f"/projects/{project}/sections", payload)["data"]
            report.change("區段", name, "已建立", "")
            prev = created["gid"]


def ensure_tags(api, workspace, report):
    print("tag：")
    existing = api.get_all(f"/workspaces/{workspace}/tags", fields="name,color")
    by_name = {}
    for t in existing:
        by_name.setdefault(t["name"], t["gid"])
    for name, color in TAGS.items():
        if name in by_name:
            report.skip("tag", name)
            continue
        if not report.dry_run:
            api.request("POST", f"/workspaces/{workspace}/tags", {"name": name, "color": color})
        report.change("tag", name, f"已建立（顏色 {color}）", f"會建立（顏色 {color}）")


def read_back(api, project, workspace):
    """讀回目前狀態並列出名稱與 GID。"""
    print("讀回結果：")
    sections = api.get_all(f"/projects/{project}/sections")
    print("  區段（依專案內順序）：")
    for s in sections:
        mark = "" if s["name"] in SECTIONS else "  （非管理對象）"
        print(f"    {s['name']}  {s['gid']}{mark}")
    names = [s["name"] for s in sections if s["name"] in SECTIONS]
    if names != [n for n in SECTIONS if n in names]:
        print(f"  警告：區段順序與預期（{' → '.join(SECTIONS)}）不同，本腳本不會自動調整順序")
    tags = api.get_all(f"/workspaces/{workspace}/tags", fields="name,color")
    print("  tag：")
    for name in TAGS:
        match = next((t for t in tags if t["name"] == name), None)
        print(f"    {name}  {match['gid'] if match else '（不存在）'}")


def main():
    parser = argparse.ArgumentParser(description="為 Asana 專案建立 pipeline 區段與 workspace tag（冪等）")
    parser.add_argument("--project", default=DEFAULT_PROJECT, help=f"專案 GID（預設 {DEFAULT_PROJECT}）")
    parser.add_argument("--dry-run", action="store_true", help="只讀取，列出會做的變更，不寫入")
    args = parser.parse_args()

    api = Asana(load_token())
    me = api.get("/users/me")
    print(f"token 身分：{me['name']} ({me['gid']})")
    project = api.get(f"/projects/{args.project}?opt_fields=name,workspace.gid,workspace.name")
    workspace = project["workspace"]["gid"]
    print(f"專案：{project['name']} ({args.project})；workspace：{project['workspace']['name']} ({workspace})")
    if args.dry_run:
        print("模式：dry-run（不寫入）")

    report = Reporter(args.dry_run)
    ensure_sections(api, args.project, report)
    ensure_tags(api, workspace, report)

    if report.changes == 0:
        print("結果：沒有任何變更")
    elif args.dry_run:
        print(f"結果：dry-run，會有 {report.changes} 項變更（未寫入）")
    else:
        print(f"結果：共 {report.changes} 項變更")
    read_back(api, args.project, workspace)


if __name__ == "__main__":
    main()
