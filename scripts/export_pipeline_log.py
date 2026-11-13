#!/usr/bin/env python3
"""把 pipeline 的行為數據從 Asana 評論與本機 log 匯出成 JSONL（只讀 Asana，可重跑）。

輸出兩個檔（預設在 experiments/pipeline-log/）：
  tasks.jsonl  一張任務一筆，資料來自 Asana：tag 清單、評論事件、整張任務的 FAIL 次數、
               「📋 審閱紀錄」評論的欄位（格式見 docs/plan.md 2.3）。
  runs.jsonl   一次 claude -p 一筆，資料來自 ~/.asana-pipeline/logs/：起訖時間、exit、
               turns、cost、session、被拒絕的工具、結果、交給人的原因。

FAIL 次數的算法：整張任務所有 RESULT 為 FAIL 的「🔍 我是 Verification Agent」評論。
pipeline 腳本自己的重做計數在交給人（⚙️ 評論）之後會歸零，所以不沿用 log 裡的「第 N 次」。

匯出時不過濾任務類型，專案內每張任務都輸出；分析時用 tags 排除非 agent 任務。

輸出前會清除 email、家目錄路徑中的帳號名稱，以及已知的姓名（log 開頭的 bot／開發者、
交接對象、Asana 上的評論者與指派對象、--scrub 指定的字串）。

用法：
  python3 -I scripts/export_pipeline_log.py [--project <GID>] [--log-dir <目錄>]
      [--out <目錄>] [--scrub <字串>]...

token 來源（依序）：環境變數 ASANA_PAT，或 ~/.asana-pipeline/.env 的 ASANA_PAT= 一行。
token 只放在記憶體中的 Authorization 標頭，不會被輸出、寫檔或放進指令列參數。

只使用標準函式庫。錯誤時印出原因後以非 0 結束，不會留下寫到一半的輸出。
"""

import argparse
import datetime
import json
import math
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://app.asana.com/api/1.0"
PIPELINE_HOME = pathlib.Path.home() / ".asana-pipeline"
ENV_FILE = PIPELINE_HOME / ".env"
DEFAULT_LOG_DIR = PIPELINE_HOME / "logs"
# 以腳本位置推算 repo 根目錄，不受目前目錄影響
DEFAULT_OUT_DIR = (
    pathlib.Path(__file__).resolve().parent.parent / "experiments" / "pipeline-log"
)

# rules-lawyer 專案的 GID；可用 --project 覆寫
DEFAULT_PROJECT = "1220196655459846"

PAGE_LIMIT = 100
MAX_ATTEMPTS = 3

TASK_FIELDS = (
    "name,completed,completed_at,created_at,tags.name,assignee.name,"
    "memberships.project.gid,memberships.section.name"
)
STORY_FIELDS = "text,resource_subtype,created_at,created_by.name"

# 評論署名與 RESULT 行的判讀方式，要與 asana-tools 的 asana_pipeline.py 一致
HANDLER_SIG = "🤖 我是 Handling Agent"
VERIFIER_SIG = "🔍 我是 Verification Agent"
PIPELINE_SIG = "⚙️ 我是 Pipeline"
WAITING_SUMMARY = "這個任務還有前置任務沒有完成"
RESULT_RE = re.compile(r"^RESULT:\s*(PASS|FAIL)\s*$", re.M)

# 人在合併 PR 時留的審閱紀錄（docs/plan.md 2.3）
REVIEW_SIG = "📋 審閱紀錄"
REVIEW_LABELS = {
    "失敗分類": "failure_category",
    "verifier漏放": "verifier_missed",
    "verifier誤退": "verifier_false_reject",
    "人工時間": "human_minutes_raw",
    "筆記": "notes",
}
REVIEW_LINE_RE = re.compile(
    r"^\s*(失敗分類|verifier\s*漏放|verifier\s*誤退|人工時間|筆記)\s*[：:]\s*(.*)$",
    re.I,
)
MINUTES_RE = re.compile(r"^約?\s*(\d+(?:\.\d+)?)\s*(?:分鐘?|min(?:utes?)?)?$", re.I)

# log 的格式由 asana_pipeline.py 的 log() 決定：「日期 時間 [角色] 訊息」
LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) \[[^\]]*\] (.*)$")
START_RE = re.compile(r"^開始(處理|修正|驗證)：(.*)（(\d+)）$")
# 舊版的 log 沒有「被拒絕的工具」欄位，所以這一段可有可無
END_RE = re.compile(
    r"^claude 結束：exit=(\S+) turns=(\S+) cost=\$(\S+) session=(\S+)(?: 被拒絕的工具=(.*))?$"
)
HANDOFF_RE = re.compile(r"^已交給 (.+?)：(.*)$")
PASSED_RE = re.compile(r"^驗證通過，指派給 (.+)$")
IDENTITY_RE = re.compile(r"^(bot|開發者)：(.*?)\s*<[^>]*>$")

START_KINDS = {
    "處理": ("handler", "handle"),
    "修正": ("handler", "rework"),
    "驗證": ("verifier", "verify"),
}
# 沒有對人名的訊息：開頭 -> 結果。名稱比照 asana_pipeline.py 的常數。
OUTCOME_PREFIXES = (
    ("處理完成，移到 ", "to_verify"),
    ("驗證不通過（第 ", "rework"),
    ("停止中，", "stopped"),
    ("Asana API 錯誤", "api_error"),
)
# 「已交給 <開發者>：<原因>」的原因開頭 -> 結果；對不上的是 failed（沒留評論、逾時、超過預算）
HANDOFF_OUTCOMES = (
    ("Handler 有部分工作需要人處理", "needs_human"),
    ("驗證累計", "over_limit"),
    ("驗證不通過，這個任務是人做的", "back_to_human"),
)

# email：網域最後一段要全是英文字母，所以「名稱@版本」（setup-uv@v10.3.3、lodash@4.17.21）
# 不算。「帳號@IPv4」（ssh 的寫法）照樣算；位址要剛好四段，五段以上的是版本號。
EMAIL_PATTERN = (
    r"[A-Za-z0-9._%+-]+@"
    r"(?:(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?![A-Za-z0-9])"
    r"|\d{1,3}(?:\.\d{1,3}){3}(?!\.?\d))"
)
# 帳號只取 ASCII 英數字、底線、點、連字號，結尾不取點（多半是句點）。
# 後面緊接的全形標點與中文不是帳號的一部分，要留在輸出裡。
ACCOUNT_PATTERN = r"[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_-])?"
# 家目錄的四種寫法：/home/<帳號>、/Users/<帳號>、/mnt/<磁碟>/Users/<帳號>（WSL 看到的
# Windows 家目錄）、<磁碟>:\Users\<帳號>（分隔符號 \ 與 / 都接受）。
# 前三種的前面不能緊接 ASCII 英數字、底線、點或連字號：網址路徑裡的 /home/ 不是家目錄。
# 第四種的前面只排除 ASCII 英數字與底線：磁碟代號是單一字母，要擋的是它接在一個詞的
# 後面（https://users/… 的 s:）。點與連字號不排除，寧可多清也不要漏掉帳號。
# 兩處都不能用 \w：\w 也比對中文字，路徑緊接在中文後面時會漏掉。
HOME_PATTERN = (
    r"(?<![A-Za-z0-9_.-])/(?:home|Users|mnt/[A-Za-z]/(?i:Users))/"
    + ACCOUNT_PATTERN
    + r"|(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+(?i:Users)[\\/]+"
    + ACCOUNT_PATTERN
)


class ExportError(Exception):
    """可預期的失敗：訊息直接給使用者看，不含 token。"""


# ---------------------------------------------------------------- 清除姓名與 email


def _name_pattern(name):
    """名稱的比對樣式，不分大小寫。

    英數字開頭或結尾的名稱只比對完整的詞，避免把其他單字的一部分換掉
    （例如名稱是 Al 時不動 Algorithm）。
    """

    def is_word(ch):
        return ch.isascii() and (ch.isalnum() or ch == "_")

    before = r"(?<![A-Za-z0-9_])" if is_word(name[0]) else ""
    after = r"(?![A-Za-z0-9_])" if is_word(name[-1]) else ""
    return f"(?i:{before}{re.escape(name)}{after})"


class Scrubber:
    """把字串裡的 email、家目錄帳號與已知名稱換成代稱。

    所有輸出都在寫檔前經過同一個 Scrubber，新增輸出欄位時不需要個別處理。
    一次掃描完成替換，換上去的代稱不會再被比對一次。
    """

    def __init__(self):
        self._names = {}
        self._pattern = None
        self._replacements = {}

    def add(self, name, placeholder):
        """登記一個要清除的名稱。同一個名稱以先登記的代稱為準。"""
        name = (name or "").strip()
        if name and name not in self._names:
            self._names[name] = placeholder
            self._pattern = None

    @property
    def name_count(self):
        return len(self._names)

    def _compile(self):
        parts = [f"(?P<email>{EMAIL_PATTERN})", f"(?P<home>{HOME_PATTERN})"]
        self._replacements = {"email": "<email>", "home": "~"}
        # 長的先比對：Example_bot 要整個換掉，不能先被 Example 吃掉一半
        for i, name in enumerate(sorted(self._names, key=lambda n: (-len(n), n))):
            parts.append(f"(?P<n{i}>{_name_pattern(name)})")
            self._replacements[f"n{i}"] = self._names[name]
        self._pattern = re.compile("|".join(parts))

    def __call__(self, value):
        """清除一個值裡所有字串的姓名與 email；dict 與 list 會遞迴處理，鍵不動。"""
        if isinstance(value, str):
            if self._pattern is None:
                self._compile()
            return self._pattern.sub(lambda m: self._replacements[m.lastgroup], value)
        if isinstance(value, list):
            return [self(v) for v in value]
        if isinstance(value, dict):
            return {k: self(v) for k, v in value.items()}
        return value


# ---------------------------------------------------------------- 評論


def classify_comment(text):
    """回傳 (kind, verdict)。不是 pipeline 評論也不是審閱紀錄時回傳 (None, None)。

    verdict 只有 verifier 評論才有：最後一個 RESULT 行的 PASS／FAIL，沒有 RESULT 行是 None。
    """
    text = (text or "").lstrip()
    if text.startswith(HANDLER_SIG):
        rest = text[len(HANDLER_SIG) :]
        if rest.startswith("（需要人處理）"):
            return "handler_needs_human", None
        if rest.startswith("（修正）"):
            return "handler_rework", None
        return "handler", None
    if text.startswith(VERIFIER_SIG):
        found = RESULT_RE.findall(text)
        return "verifier", (found[-1] if found else None)
    if text.startswith(PIPELINE_SIG):
        # 等待前置任務的 ⚙️ 評論不是交給人
        waiting = f"【摘要】\n{WAITING_SUMMARY}" in text
        return ("pipeline_waiting" if waiting else "pipeline_handoff"), None
    if text.startswith(REVIEW_SIG):
        return "review", None
    return None, None


def parse_review(text):
    """解析「📋 審閱紀錄」評論的欄位。沒填的欄位是 None。

    「筆記」是最後一個欄位，它之後的內容全部算筆記（筆記裡可以有冒號與多行）。
    human_minutes 只在「人工時間」是單純的分鐘數時才有值，原文另存在 human_minutes_raw。
    """
    values = {key: None for key in REVIEW_LABELS.values()}
    current = None
    for line in (text or "").lstrip().splitlines()[1:]:
        m = None if current == "notes" else REVIEW_LINE_RE.match(line)
        if m:
            current = REVIEW_LABELS[re.sub(r"\s+", "", m.group(1)).lower()]
            values[current] = m.group(2)
        elif current:
            values[current] += "\n" + line
    values = {
        key: (value.strip() or None) if value else None for key, value in values.items()
    }
    minutes = MINUTES_RE.match(values["human_minutes_raw"] or "")
    number = float(minutes.group(1)) if minutes else None
    if number is not None and number.is_integer():
        number = int(number)
    return {
        "failure_category": values["failure_category"],
        "verifier_missed": values["verifier_missed"],
        "verifier_false_reject": values["verifier_false_reject"],
        "human_minutes": number,
        "human_minutes_raw": values["human_minutes_raw"],
        "notes": values["notes"],
    }


def task_record(task, project, comments):
    """把一張任務與它的評論整理成 tasks.jsonl 的一筆。"""
    events, verdicts, reviews = [], [], []
    for comment in sorted(comments, key=lambda c: c.get("created_at") or ""):
        kind, verdict = classify_comment(comment.get("text"))
        if kind is None:
            continue
        event = {"at": comment.get("created_at"), "kind": kind}
        if kind == "verifier":
            event["verdict"] = verdict
            verdicts.append(verdict)
        elif kind == "review":
            reviews.append(
                {"at": comment.get("created_at"), **parse_review(comment.get("text"))}
            )
        events.append(event)
    section = None
    for membership in task.get("memberships") or []:
        if (membership.get("project") or {}).get("gid") == project:
            section = (membership.get("section") or {}).get("name")
    return {
        "task_gid": task["gid"],
        "name": task.get("name"),
        "tags": sorted(t.get("name") or "" for t in task.get("tags") or []),
        "section": section,
        "completed": bool(task.get("completed")),
        "created_at": task.get("created_at"),
        "completed_at": task.get("completed_at"),
        # 整張任務的全部 FAIL，不因為中途交給人而重新計數
        "fail_count": verdicts.count("FAIL"),
        "verdicts": verdicts,
        "handoff_count": sum(1 for e in events if e["kind"] == "pipeline_handoff"),
        "reviews": reviews,
        "events": events,
    }


# ---------------------------------------------------------------- log


def _number(text, cast):
    """log 的數值欄位。claude 非正常結束時是 None，解析不了一律回傳 None，不中斷。"""
    try:
        value = cast(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _seconds_between(start, end):
    fmt = "%Y-%m-%dT%H:%M:%S"
    try:
        delta = datetime.datetime.strptime(end, fmt) - datetime.datetime.strptime(
            start, fmt
        )
    except ValueError:
        return None
    return int(delta.total_seconds())


def _outcome(msg, prefixes, default=None):
    return next(
        (outcome for prefix, outcome in prefixes if msg.startswith(prefix)), default
    )


def parse_log(lines, scrubber=None):
    """把一個 log 檔的各行解析成 run 清單，一次 claude -p 一筆。

    一筆從「開始處理／修正／驗證」開始，到結果那一行（移到驗證、驗證通過、退回重做、
    已交給人、停止）結束。沒有結果就遇到下一個開始或檔尾時，該筆照樣輸出，缺的欄位是 None
    （例如程序被中止，或匯出時還在執行）。認不得的行略過。

    給 scrubber 時，log 裡看得出來的名稱（bot、開發者、交接與指派對象）會登記進去。
    時間是執行 pipeline 那台機器的本地時間，log 沒有記時區。
    """
    runs, current = [], None

    def close(outcome=None, reason=None):
        nonlocal current
        if current is not None:
            current["outcome"] = outcome
            current["handoff_reason"] = reason
            runs.append(current)
            current = None

    for line in lines:
        m = LINE_RE.match(line.rstrip("\r\n"))
        if not m:
            continue
        stamp, msg = f"{m.group(1)}T{m.group(2)}", m.group(3)

        identity = IDENTITY_RE.match(msg)
        if identity:
            if scrubber:
                scrubber.add(
                    identity.group(2),
                    "<bot>" if identity.group(1) == "bot" else "<developer>",
                )
            continue

        start = START_RE.match(msg)
        if start:
            close()
            role, kind = START_KINDS[start.group(1)]
            current = {
                "role": role,
                "kind": kind,
                "task_gid": start.group(3),
                "task_name": start.group(2),
                "started_at": stamp,
                "ended_at": None,
                "duration_s": None,
                "exit_code": None,
                "turns": None,
                "cost_usd": None,
                "session_id": None,
                "denied_tools": None,
            }
            continue

        end = END_RE.match(msg)
        if end:
            if current is not None:
                denied = end.group(5)
                if denied is not None:
                    denied = [t for t in denied.split("、") if t and t != "無"]
                current.update(
                    ended_at=stamp,
                    duration_s=_seconds_between(current["started_at"], stamp),
                    exit_code=_number(end.group(1), int),
                    turns=_number(end.group(2), int),
                    cost_usd=_number(end.group(3), float),
                    session_id=None if end.group(4) == "None" else end.group(4),
                    denied_tools=denied,
                )
            continue

        handoff = HANDOFF_RE.match(msg)
        if handoff:
            if scrubber:
                scrubber.add(handoff.group(1), "<developer>")
            close(
                _outcome(handoff.group(2), HANDOFF_OUTCOMES, "failed"), handoff.group(2)
            )
            continue

        passed = PASSED_RE.match(msg)
        if passed:
            if scrubber:
                scrubber.add(passed.group(1), "<developer>")
            close("passed")
            continue

        outcome = _outcome(msg, OUTCOME_PREFIXES)
        if outcome:
            close(outcome)

    close()
    return runs


def find_logs(log_dir, project):
    """專案的 log 檔，依時間先後排列：輪替出去的 <名稱>.log.1 排在 <名稱>.log 前面。"""
    paths = [
        p
        for p in log_dir.glob(f"*-{project}.log*")
        if p.name.endswith((".log", ".log.1"))
    ]
    return sorted(
        paths, key=lambda p: (p.name[: p.name.index(".log")], not p.name.endswith(".1"))
    )


# ---------------------------------------------------------------- Asana（只讀）


def load_token():
    """取得 PAT。找不到就丟出 ExportError，訊息不含任何 token 內容。"""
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
    raise ExportError(
        "找不到 ASANA_PAT：請設定環境變數，或在 ~/.asana-pipeline/.env 設定（見 scripts/README.md）"
    )


class Asana:
    """只發 GET。token 只存在 Authorization 標頭。"""

    def __init__(self, token):
        self._headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
        }

    def _get(self, path, params):
        url = BASE + path + "?" + urllib.parse.urlencode(params)
        detail = ""
        for attempt in range(MAX_ATTEMPTS):
            req = urllib.request.Request(url, headers=self._headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:
                detail = f"HTTP {e.code}：{e.read().decode(errors='replace')[:300]}"
                # 只有限流與伺服器端錯誤值得重試
                if e.code != 429 and e.code < 500:
                    break
                wait = _number(e.headers.get("Retry-After"), float) or 2**attempt
            except (OSError, ValueError) as e:
                detail, wait = str(e), 2**attempt
            if attempt < MAX_ATTEMPTS - 1:
                time.sleep(min(wait, 60))
        raise ExportError(f"GET {path} 失敗：{detail}")

    def get_all(self, path, **params):
        """讀完所有分頁，回傳 data 陣列。"""
        params["limit"] = PAGE_LIMIT
        out = []
        while True:
            body = self._get(path, params)
            out += body.get("data") or []
            offset = (body.get("next_page") or {}).get("offset")
            if not offset:
                return out
            params["offset"] = offset


# ---------------------------------------------------------------- 匯出


def write_jsonl(path, records):
    """先寫暫存檔再換上去，失敗時不會留下寫到一半的檔案。"""
    text = "".join(
        json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in records
    )
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def export(api, project, log_dir, out_dir, extra_scrub=()):
    """讀 log 與 Asana，寫出 tasks.jsonl 與 runs.jsonl，回傳摘要數字。

    api 只需要有 get_all(path, **params)。全部讀完、整理完才寫檔。
    """
    scrubber = Scrubber()
    for text in extra_scrub:
        scrubber.add(text, "<redacted>")

    log_files = find_logs(log_dir, project)
    if not log_files:
        # 寧可停下來，也不要用空的 runs.jsonl 蓋掉先前匯出的結果
        raise ExportError(f"{log_dir} 裡沒有專案 {project} 的 log（*-{project}.log）")
    runs = []
    for path in log_files:
        runs += parse_log(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), scrubber
        )

    tasks = []
    for task in api.get_all(f"/projects/{project}/tasks", opt_fields=TASK_FIELDS):
        stories = api.get_all(f"/tasks/{task['gid']}/stories", opt_fields=STORY_FIELDS)
        comments = [s for s in stories if s.get("resource_subtype") == "comment_added"]
        scrubber.add((task.get("assignee") or {}).get("name"), "<user>")
        for comment in comments:
            scrubber.add((comment.get("created_by") or {}).get("name"), "<user>")
        tasks.append(task_record(task, project, comments))

    tags = {t["task_gid"]: t["tags"] for t in tasks}
    for run in runs:
        # 任務不在專案裡（已刪除或移走）時查不到 tag，記 None 而不是空清單
        run["tags"] = tags.get(run["task_gid"])
    tasks.sort(key=lambda t: (t["created_at"] or "", t["task_gid"]))
    runs.sort(key=lambda r: (r["started_at"], r["role"], r["task_gid"]))

    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "tasks.jsonl", scrubber(tasks))
    write_jsonl(out_dir / "runs.jsonl", scrubber(runs))
    return {
        "tasks": len(tasks),
        "runs": len(runs),
        "log_files": len(log_files),
        "names": scrubber.name_count,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="把 pipeline 的行為數據從 Asana 評論與本機 log 匯出成 JSONL"
    )
    parser.add_argument(
        "--project", default=DEFAULT_PROJECT, help="Asana 專案 GID（預設 rules-lawyer）"
    )
    parser.add_argument(
        "--log-dir",
        type=pathlib.Path,
        default=DEFAULT_LOG_DIR,
        help="pipeline 的 log 目錄",
    )
    parser.add_argument(
        "--out", type=pathlib.Path, default=DEFAULT_OUT_DIR, help="輸出目錄"
    )
    parser.add_argument(
        "--scrub",
        action="append",
        default=[],
        metavar="字串",
        help="另外要清除的字串（例如 Asana 上沒有的本名），可重複指定",
    )
    args = parser.parse_args(argv)
    try:
        summary = export(
            Asana(load_token()), args.project, args.log_dir, args.out, args.scrub
        )
    except ExportError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 1
    print(f"任務：{summary['tasks']} 筆 → {args.out / 'tasks.jsonl'}")
    print(
        f"run：{summary['runs']} 筆 → {args.out / 'runs.jsonl'}（讀了 {summary['log_files']} 個 log 檔）"
    )
    print(f"已清除 email、家目錄帳號，以及 {summary['names']} 個名稱")
    return 0


if __name__ == "__main__":
    sys.exit(main())
