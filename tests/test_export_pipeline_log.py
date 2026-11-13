"""scripts/export_pipeline_log.py 的單元測試。

scripts/ 不是套件，所以用檔案路徑載入模組。評論、log、姓名、email、token 都是假資料，
不連 Asana，也不讀本機的 ~/.asana-pipeline。
"""

import importlib.util
import io
import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "export_pipeline_log.py"

_spec = importlib.util.spec_from_file_location("export_pipeline_log", SCRIPT)
epl = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = epl
_spec.loader.exec_module(epl)

PROJECT = "900000000000001"
BOT = "Example_bot"
DEV = "Dana Example"
FAKE_TOKEN = "fake-token-do-not-print"
# 匯出結果裡不該出現的字串
PRIVATE = (BOT, DEV, "Dana", "@example.com", "/home/dana", FAKE_TOKEN)

T_REWORK, T_KILLED, T_NEEDS_HUMAN, T_RUNNING, T_OVER_LIMIT, T_HUMAN, T_GONE = (
    "900000000000101",
    "900000000000102",
    "900000000000103",
    "900000000000104",
    "900000000000105",
    "900000000000106",
    "900000000000199",
)

HANDLER_LOG = f"""\
2026-01-05 09:00:00 [handler] 專案：demo（{PROJECT}）
2026-01-05 09:00:00 [handler] bot：{BOT} <bot@example.com>
2026-01-05 09:00:00 [handler] 開發者：{DEV} <dana@example.com>
2026-01-05 09:00:00 [handler] 區間：To Do → Doing → Verification
2026-01-05 09:00:00 [handler] 工作目錄：/home/dana/demo-repo
2026-01-05 09:00:00 [handler] 開始輪詢「To Do」
2026-01-05 09:01:00 [handler] 開始處理：A01 範例任務（含括號）（{T_REWORK}）
2026-01-05 09:05:30 [handler] claude 結束：exit=0 turns=12 cost=$0.5125 session=11111111-aaaa 被拒絕的工具=無
2026-01-05 09:05:31 [handler] 處理完成，移到 Verification
2026-01-05 09:20:00 [handler] 工作目錄正被另一個角色使用，等它做完
2026-01-05 09:21:00 [handler] 開始修正：A01 範例任務（含括號）（{T_REWORK}）
2026-01-05 09:24:00 [handler] claude 結束：exit=0 turns=8 cost=$0.25 session=22222222-bbbb 被拒絕的工具=Bash、mcp__asana__update_tasks
2026-01-05 09:24:01 [handler] 處理完成，移到 Verification
2026-01-05 10:00:00 [handler] 開始處理：A02 被中止的任務（{T_KILLED}）
2026-01-05 10:02:00 [handler] claude 結束：exit=143 turns=None cost=$None session=None
2026-01-05 10:02:01 [handler] 已交給 {DEV}：Handler 沒有完成處理
2026-01-05 10:30:00 [handler] 開始處理：A03 {DEV} 交辦的任務（{T_NEEDS_HUMAN}）
2026-01-05 10:40:00 [handler] claude 結束：exit=0 turns=20 cost=$1.5 session=33333333-cccc 被拒絕的工具=無
2026-01-05 10:40:01 [handler] 已交給 {DEV}：Handler 有部分工作需要人處理
2026-01-05 11:00:00 [handler] 已停止
Traceback (most recent call last):
  這幾行不是 log 的格式，要略過

2026-01-05 12:00:00 [handler] 開始處理：A04 匯出時還在跑的任務（{T_RUNNING}）
"""

VERIFIER_LOG = f"""\
2026-01-05 09:06:00 [verifier] bot：{BOT} <bot@example.com>
2026-01-05 09:06:00 [verifier] 開發者：{DEV} <dana@example.com>
2026-01-05 09:06:30 [verifier] 開始驗證：A01 範例任務（含括號）（{T_REWORK}）
2026-01-05 09:10:00 [verifier] claude 結束：exit=0 turns=9 cost=$0.4 session=44444444-dddd 被拒絕的工具=無
2026-01-05 09:10:01 [verifier] 驗證不通過（第 1 次），退回 To Do 重做
2026-01-05 09:25:00 [verifier] 開始驗證：A01 範例任務（含括號）（{T_REWORK}）
2026-01-05 09:28:00 [verifier] claude 結束：exit=0 turns=7 cost=$0.3 session=55555555-eeee 被拒絕的工具=無
2026-01-05 09:28:01 [verifier] 驗證通過，指派給 {DEV}
2026-01-05 13:00:00 [verifier] 開始驗證：A05 超過重做上限的任務（{T_OVER_LIMIT}）
2026-01-05 13:05:00 [verifier] claude 結束：exit=0 turns=6 cost=$0.2 session=66666666-ffff 被拒絕的工具=無
2026-01-05 13:05:01 [verifier] 已交給 {DEV}：驗證累計 3 次不通過，超過重做上限（2 輪）
2026-01-05 14:00:00 [verifier] 開始驗證：A99 已經不在專案裡的任務（{T_GONE}）
2026-01-05 14:03:00 [verifier] claude 結束：exit=0 turns=5 cost=$0.1 session=77777777-abab 被拒絕的工具=無
2026-01-05 14:03:01 [verifier] 已交給 {DEV}：驗證不通過，這個任務是人做的，依設定退回給開發者修正
"""


# --- 假評論 ---


def handler(kind=""):
    return (
        f"🤖 我是 Handling Agent{kind}\n\n【摘要】\n做完了。\n\n【交付內容】\n1. 範例"
    )


def verifier(result):
    tail = f"\n\nRESULT: {result}" if result else ""
    return f"🔍 我是 Verification Agent\n\n【摘要】\n驗證結果如下。\n\n【結論】\n說明。{tail}"


def handoff(summary="驗證累計 3 次不通過，超過重做上限（2 輪）"):
    return (
        f"⚙️ 我是 Pipeline\n\n【摘要】\n{summary}，已停止自動處理。\n\n"
        f"【原因】\n見上一則評論。\n\n【後續】\n已指派給 {DEV}，需要人工接手。"
    )


def waiting():
    return (
        "⚙️ 我是 Pipeline\n\n【摘要】\n這個任務還有前置任務沒有完成，Handler 先跳過。\n\n"
        "【原因】\n還沒完成的前置任務：\n- A00 前置（900000000000100）\n\n【後續】\n標成完成後會自動接手。"
    )


def comments(*texts, author=BOT, start=0):
    """依序排好時間的假評論，第一則在 01:<start> 分，之後每則隔一分鐘。"""
    return [
        {
            "gid": str(700 + i),
            "resource_subtype": "comment_added",
            "created_at": f"2026-01-05T01:{i:02d}:00.000Z",
            "created_by": {"name": author},
            "text": text,
        }
        for i, text in enumerate(texts, start)
    ]


def task(gid, name, tags=(), section="Verification", completed=False):
    return {
        "gid": gid,
        "name": name,
        "completed": completed,
        "completed_at": "2026-01-06T00:00:00.000Z" if completed else None,
        "created_at": f"2026-01-01T00:00:00.{gid[-3:]}Z",
        "tags": [{"gid": "1", "name": t} for t in tags],
        "assignee": {"name": DEV},
        "memberships": [
            {
                "project": {"gid": "900000000000002"},
                "section": {"name": "別的專案的區間"},
            },
            {"project": {"gid": PROJECT}, "section": {"name": section}},
        ],
    }


class FakeApi:
    """假的 Asana：只認得「專案的任務」與「任務的 stories」兩種路徑。"""

    def __init__(self, tasks, stories):
        self.tasks, self.stories, self.paths = tasks, stories, []

    def get_all(self, path, **params):
        self.paths.append(path)
        if path == f"/projects/{PROJECT}/tasks":
            return self.tasks
        gid = re.fullmatch(r"/tasks/(\d+)/stories", path).group(1)
        return self.stories.get(gid, [])


REVIEW = f"""\
📋 審閱紀錄
失敗分類：實作錯誤
verifier 漏放：無
verifier 誤退：第一輪把格式問題當成錯誤
人工時間：25
筆記：{DEV} 審過了，聯絡 dana@example.com。
第二行筆記。"""


@pytest.fixture
def fake_api():
    tasks = [
        task(
            T_REWORK,
            "A01 範例任務（含括號）",
            tags=["agent"],
            section="Done",
            completed=True,
        ),
        task(T_KILLED, "A02 被中止的任務", tags=["agent"]),
        task(T_NEEDS_HUMAN, f"A03 {DEV} 交辦的任務", tags=["agent", "decision"]),
        task(T_RUNNING, "A04 匯出時還在跑的任務", tags=["agent"], section="Doing"),
        task(T_OVER_LIMIT, "A05 超過重做上限的任務", tags=["agent"]),
        task(T_HUMAN, "A06 人做的任務，沒有 tag，也沒進 pipeline", section="To Do"),
    ]
    story = {
        "gid": "600",
        "resource_subtype": "assigned",
        "created_at": "2026-01-05T00:00:00.000Z",
        "text": "",
    }
    stories = {
        T_REWORK: [story]
        + comments(handler(), verifier("FAIL"), handler("（修正）"), verifier("PASS"))
        + comments(REVIEW, author=DEV, start=30),
        T_NEEDS_HUMAN: comments(
            handler("（需要人處理）"), handoff("Handler 有部分工作需要人處理")
        ),
        T_OVER_LIMIT: comments(
            handler(),
            verifier("FAIL"),
            handler("（修正）"),
            verifier("FAIL"),
            handler("（修正）"),
            verifier("FAIL"),
            handoff(),
            handler(),
            verifier("FAIL"),
            handler("（修正）"),
            verifier("PASS"),
        ),
        T_HUMAN: comments("一般的留言，不是 pipeline 評論。", author=DEV),
    }
    return FakeApi(tasks, stories)


@pytest.fixture
def log_dir(tmp_path):
    path = tmp_path / "logs"
    path.mkdir()
    (path / f"handler-{PROJECT}.log").write_text(HANDLER_LOG, encoding="utf-8")
    (path / f"verifier-{PROJECT}.log").write_text(VERIFIER_LOG, encoding="utf-8")
    (path / "handler-900000000000002.log").write_text(
        "2026-01-05 09:01:00 [handler] 開始處理：別的專案的任務（900000000000201）\n",
        encoding="utf-8",
    )
    return path


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def exported(fake_api, log_dir, tmp_path):
    out = tmp_path / "out"
    summary = epl.export(fake_api, PROJECT, log_dir, out)
    tasks = {t["task_gid"]: t for t in read_jsonl(out / "tasks.jsonl")}
    return out, summary, tasks, read_jsonl(out / "runs.jsonl")


# --- log：一次 claude -p 一筆 ---


def test_normal_run_fields() -> None:
    run = epl.parse_log(HANDLER_LOG.splitlines())[0]
    assert run == {
        "role": "handler",
        "kind": "handle",
        "task_gid": T_REWORK,
        "task_name": "A01 範例任務（含括號）",
        "started_at": "2026-01-05T09:01:00",
        "ended_at": "2026-01-05T09:05:30",
        "duration_s": 270,
        "exit_code": 0,
        "turns": 12,
        "cost_usd": 0.5125,
        "session_id": "11111111-aaaa",
        "denied_tools": [],
        "outcome": "to_verify",
        "handoff_reason": None,
    }


def test_rework_run_and_denied_tools() -> None:
    run = epl.parse_log(HANDLER_LOG.splitlines())[1]
    assert (run["kind"], run["outcome"]) == ("rework", "to_verify")
    assert run["denied_tools"] == ["Bash", "mcp__asana__update_tasks"]


def test_abnormal_end_line_keeps_record_with_nulls() -> None:
    """卡上的例子：claude 被中止時數值欄位是 None，該筆要留著。"""
    run = epl.parse_log(HANDLER_LOG.splitlines())[2]
    assert run["task_gid"] == T_KILLED
    assert run["exit_code"] == 143
    assert (run["turns"], run["cost_usd"], run["session_id"]) == (None, None, None)
    # 這一行沒有「被拒絕的工具」欄位：記成 None（沒有紀錄），不是空清單
    assert run["denied_tools"] is None
    assert (run["ended_at"], run["duration_s"]) == ("2026-01-05T10:02:00", 120)
    assert (run["outcome"], run["handoff_reason"]) == ("failed", "Handler 沒有完成處理")


def test_abnormal_end_line_with_denied_tools_field() -> None:
    lines = [
        f"2026-01-05 10:00:00 [handler] 開始處理：A02 被中止的任務（{T_KILLED}）",
        "2026-01-05 10:02:00 [handler] claude 結束：exit=143 turns=None cost=$None session=None 被拒絕的工具=無",
    ]
    (run,) = epl.parse_log(lines)
    assert (run["exit_code"], run["turns"], run["cost_usd"], run["session_id"]) == (
        143,
        None,
        None,
        None,
    )
    assert run["denied_tools"] == []


@pytest.mark.parametrize(
    "fields",
    ["exit=None turns=x cost=$nan session=None", "exit=-9 turns=1.5 cost=$ session=s"],
)
def test_unparseable_numbers_become_null(fields) -> None:
    lines = [
        f"2026-01-05 10:00:00 [handler] 開始處理：任務（{T_KILLED}）",
        f"2026-01-05 10:02:00 [handler] claude 結束：{fields}",
    ]
    runs = epl.parse_log(lines)
    assert len(runs) == 1
    assert runs[0]["turns"] is None and runs[0]["cost_usd"] is None
    json.dumps(runs, allow_nan=False)


def test_handoff_reason_keeps_text_without_name() -> None:
    runs = epl.parse_log(HANDLER_LOG.splitlines()) + epl.parse_log(
        VERIFIER_LOG.splitlines()
    )
    reasons = {
        r["task_gid"]: (r["outcome"], r["handoff_reason"])
        for r in runs
        if r["handoff_reason"]
    }
    assert reasons == {
        T_KILLED: ("failed", "Handler 沒有完成處理"),
        T_NEEDS_HUMAN: ("needs_human", "Handler 有部分工作需要人處理"),
        T_OVER_LIMIT: ("over_limit", "驗證累計 3 次不通過，超過重做上限（2 輪）"),
        T_GONE: (
            "back_to_human",
            "驗證不通過，這個任務是人做的，依設定退回給開發者修正",
        ),
    }


def test_verifier_outcomes() -> None:
    runs = epl.parse_log(VERIFIER_LOG.splitlines())
    assert [(r["role"], r["kind"], r["outcome"]) for r in runs[:2]] == [
        ("verifier", "verify", "rework"),
        ("verifier", "verify", "passed"),
    ]


def test_run_still_in_progress_is_kept() -> None:
    run = epl.parse_log(HANDLER_LOG.splitlines())[-1]
    assert run["task_gid"] == T_RUNNING
    assert (run["ended_at"], run["exit_code"], run["outcome"]) == (None, None, None)


def test_start_without_outcome_is_closed_by_next_start() -> None:
    lines = [
        "2026-01-05 10:00:00 [handler] 開始處理：第一個（900000000000301）",
        "2026-01-05 10:05:00 [handler] 開始處理：第二個（900000000000302）",
        "2026-01-05 10:06:00 [handler] 停止中，任務放回 To Do",
    ]
    assert [(r["task_gid"], r["outcome"]) for r in epl.parse_log(lines)] == [
        ("900000000000301", None),
        ("900000000000302", "stopped"),
    ]


def test_parse_log_registers_names_from_log() -> None:
    scrubber = epl.Scrubber()
    epl.parse_log(HANDLER_LOG.splitlines(), scrubber)
    assert scrubber(f"{BOT} 交給 {DEV}") == "<bot> 交給 <developer>"


def test_find_logs_orders_rotated_file_first(tmp_path) -> None:
    for name in (
        f"verifier-{PROJECT}.log",
        f"handler-{PROJECT}.log",
        f"handler-{PROJECT}.log.1",
    ):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "handler-900000000000002.log").write_text("", encoding="utf-8")
    (tmp_path / f"handler-{PROJECT}.log.tmp").write_text("", encoding="utf-8")
    assert [p.name for p in epl.find_logs(tmp_path, PROJECT)] == [
        f"handler-{PROJECT}.log.1",
        f"handler-{PROJECT}.log",
        f"verifier-{PROJECT}.log",
    ]


# --- 評論：FAIL 次數 ---


def test_fail_count_covers_whole_task_across_handoff(exported) -> None:
    """交給人之後 pipeline 腳本的重做計數會歸零（只剩 1），匯出要算整張任務的 4 次。"""
    record = exported[2][T_OVER_LIMIT]
    assert record["fail_count"] == 4
    assert record["verdicts"] == ["FAIL", "FAIL", "FAIL", "FAIL", "PASS"]
    assert record["handoff_count"] == 1


def test_task_events_in_order(exported) -> None:
    record = exported[2][T_REWORK]
    assert [e["kind"] for e in record["events"]] == [
        "handler",
        "verifier",
        "handler_rework",
        "verifier",
        "review",
    ]
    assert [e.get("verdict") for e in record["events"]] == [
        None,
        "FAIL",
        None,
        "PASS",
        None,
    ]
    assert record["events"][0]["at"] == "2026-01-05T01:00:00.000Z"
    assert (record["fail_count"], record["handoff_count"]) == (1, 0)


def test_verdict_uses_last_result_line() -> None:
    text = "🔍 我是 Verification Agent\n\n前一輪 RESULT: FAIL，這一輪重驗。\nRESULT: FAIL\n\n更正：\nRESULT: PASS"
    assert epl.classify_comment(text) == ("verifier", "PASS")


def test_verifier_comment_without_result_is_not_a_fail() -> None:
    record = epl.task_record(
        task("1", "任務"), PROJECT, comments(handler(), verifier(None))
    )
    assert (record["verdicts"], record["fail_count"]) == ([None], 0)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (handler(), "handler"),
        (handler("（修正）"), "handler_rework"),
        (handler("（需要人處理）"), "handler_needs_human"),
        (handoff(), "pipeline_handoff"),
        (waiting(), "pipeline_waiting"),
        (REVIEW, "review"),
        ("一般留言，提到 🤖 我是 Handling Agent 但不是署名", None),
        ("", None),
        (None, None),
    ],
)
def test_classify_comment(text, kind) -> None:
    assert epl.classify_comment(text) == (kind, None)


def test_waiting_comment_is_not_a_handoff() -> None:
    record = epl.task_record(
        task("1", "任務"), PROJECT, comments(waiting(), handler(), verifier("PASS"))
    )
    assert record["handoff_count"] == 0
    assert [e["kind"] for e in record["events"]] == [
        "pipeline_waiting",
        "handler",
        "verifier",
    ]


# --- 評論：審閱紀錄 ---


def test_parse_review_plan_format() -> None:
    assert epl.parse_review(REVIEW) == {
        "failure_category": "實作錯誤",
        "verifier_missed": "無",
        "verifier_false_reject": "第一輪把格式問題當成錯誤",
        "human_minutes": 25,
        "human_minutes_raw": "25",
        "notes": f"{DEV} 審過了，聯絡 dana@example.com。\n第二行筆記。",
    }


def test_parse_review_blank_lines_and_multiline_notes() -> None:
    text = (
        "📋 審閱紀錄\n\n失敗分類:無\n\nVerifier漏放 ： 少驗一項\n\nverifier 誤退：無\n\n人工時間：約 30 分鐘\n\n"
        "筆記：\n\n第一段。\n待辦：補測試\n失敗分類：這一行在筆記裡，不是欄位\n"
    )
    review = epl.parse_review(text)
    assert review["failure_category"] == "無"
    assert review["verifier_missed"] == "少驗一項"
    assert (review["human_minutes"], review["human_minutes_raw"]) == (30, "約 30 分鐘")
    assert (
        review["notes"] == "第一段。\n待辦：補測試\n失敗分類：這一行在筆記裡，不是欄位"
    )


def test_parse_review_only_category_filled() -> None:
    """簡單的 PR 只填失敗分類（docs/plan.md 4.1），其餘欄位是 None。"""
    assert epl.parse_review("📋 審閱紀錄\n失敗分類：無") == {
        "failure_category": "無",
        "verifier_missed": None,
        "verifier_false_reject": None,
        "human_minutes": None,
        "human_minutes_raw": None,
        "notes": None,
    }


@pytest.mark.parametrize(
    ("raw", "minutes"),
    [
        ("60", 60),
        ("12.5", 12.5),
        ("45 分", 45),
        ("20min", 20),
        ("1.5h", None),
        ("半小時", None),
        ("10–15", None),
    ],
)
def test_parse_review_minutes(raw, minutes) -> None:
    review = epl.parse_review(f"📋 審閱紀錄\n人工時間：{raw}")
    assert (review["human_minutes"], review["human_minutes_raw"]) == (minutes, raw)


def test_reviews_are_exported_and_scrubbed(exported) -> None:
    (review,) = exported[2][T_REWORK]["reviews"]
    assert review["at"] == "2026-01-05T01:30:00.000Z"
    assert (review["failure_category"], review["human_minutes"]) == ("實作錯誤", 25)
    assert review["notes"] == "<developer> 審過了，聯絡 <email>。\n第二行筆記。"
    assert exported[2][T_KILLED]["reviews"] == []


# --- 清除姓名與 email ---


def make_scrubber(**names):
    scrubber = epl.Scrubber()
    for name, placeholder in names.items():
        scrubber.add(name.replace("_SP_", " "), placeholder)
    return scrubber


def test_scrub_email_and_home_path() -> None:
    scrubber = epl.Scrubber()
    assert scrubber(
        "寄給 dana.x+tag@mail.example.com，目錄 /home/dana/demo-repo 與 /Users/dana"
    ) == ("寄給 <email>，目錄 ~/demo-repo 與 ~")
    assert (
        scrubber("https://example.com/home/page 不是家目錄")
        == "https://example.com/home/page 不是家目錄"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 路徑緊接在中文字或全形標點後面也要清除
        ("放在/home/dana/repo 底下", "放在~/repo 底下"),
        ("路徑是/Users/dana/x", "路徑是~/x"),
        ("（/home/dana）", "（~）"),
        # 網址路徑裡的 /home/、/Users/ 不是家目錄，前面是中文也一樣
        ("見https://example.com/home/page", "見https://example.com/home/page"),
        ("https://example.com/Users/dana/x", "https://example.com/Users/dana/x"),
    ],
)
def test_scrub_home_path_right_after_cjk(text, expected) -> None:
    assert epl.Scrubber()(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "家目錄是 /home/dana，然後繼續說明這一段",
            "家目錄是 ~，然後繼續說明這一段",
        ),
        ("在/home/dana底下", "在~底下"),
        # 結尾的點是句點，不是帳號的一部分
        ("路徑是 /home/dana.", "路徑是 ~."),
        ("/home/dana.x-01/demo 與 /Users/dana_x", "~/demo 與 ~"),
    ],
)
def test_scrub_home_path_keeps_text_after_account(text, expected) -> None:
    assert epl.Scrubber()(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("在 /mnt/c/Users/dana/repo 底下", "在 ~/repo 底下"),
        # /mnt/<磁碟>/ 後面的 Users 不分大小寫
        ("/mnt/d/users/dana", "~"),
        ("放在/mnt/c/Users/dana，其餘不動", "放在~，其餘不動"),
    ],
)
def test_scrub_wsl_mount_home_path(text, expected) -> None:
    assert epl.Scrubber()(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Users\\dana\\repo",
        "c:\\users\\dana，其餘不動",
        # log 裡跳脫過的反斜線
        "D:\\\\Users\\\\dana\\\\x",
        # 磁碟代號前面是什麼都一樣不清
        ".C:\\Users\\dana",
        "-C:\\Users\\dana",
        "xC:\\Users\\dana",
        "放在C:\\Users\\dana\\x",
        "（D:\\Users\\dana）",
        # 正斜線但 users 是小寫：不是 /Users/<帳號> 的寫法
        "c:/users/dana/x",
    ],
)
def test_scrub_windows_native_path_is_kept(text) -> None:
    """scripts/README.md 寫明的限制：Windows 原生路徑不清，原樣保留。"""
    assert epl.Scrubber()(text) == text


def test_scrub_windows_path_with_forward_slashes_matches_users_form() -> None:
    """正斜線的 C:/Users/<帳號> 裡有 /Users/<帳號>，前面的冒號不在前方邊界內，照樣清除。"""
    scrubber = epl.Scrubber()
    assert scrubber("C:/Users/dana/repo") == "C:~/repo"
    assert scrubber("xC:/Users/dana") == "xC:~"


HOME_FORMS = ["/home/dana", "/Users/dana", "/mnt/c/Users/dana"]


@pytest.mark.parametrize("path", HOME_FORMS)
@pytest.mark.parametrize("before", ["x", "Z", "9", "_", ".", "-"])
def test_scrub_home_path_kept_after_ascii_word_dot_or_hyphen(before, path) -> None:
    """三種寫法共用同一條前方邊界：緊接 ASCII 英數字、底線、點、連字號時不清。"""
    text = f"{before}{path}/x"
    assert epl.Scrubber()(text) == text


@pytest.mark.parametrize("path", HOME_FORMS)
@pytest.mark.parametrize("before", ["", " ", "在", "（", "，", ":", "=", '"', "("])
def test_scrub_home_path_replaced_after_anything_else(before, path) -> None:
    """三種寫法共用同一條前方邊界：字串開頭，或緊接其他字元時照樣清除。"""
    assert epl.Scrubber()(f"{before}{path}/x") == f"{before}~/x"


def test_scrub_url_path_is_not_home() -> None:
    text = "https://users/dana、https://example.com/mnt/c/Users/dana/x"
    assert epl.Scrubber()(text) == text


def test_scrub_home_path_limits_need_explicit_scrub() -> None:
    """scripts/README.md 寫明的限制：這些帳號認不出來，要用 --scrub 指定。"""
    scrubber = epl.Scrubber()
    # 帳號開頭是點或連字號：整段不清
    for text in ["/home/.dana/x", "/Users/-dana/x", "/mnt/c/Users/.dana/x"]:
        assert scrubber(text) == text
    # 非 ASCII 開頭的帳號整段不清；含空白的只清到空白為止；其他位置的帳號不清
    text = (
        "/home/王小明/x、/Users/Dana Example/x、/media/dana/disk、"
        "C:\\Users\\dana\\x、\\\\wsl$\\Demo\\home\\dana"
    )
    assert scrubber(text) == (
        "/home/王小明/x、~ Example/x、/media/dana/disk、"
        "C:\\Users\\dana\\x、\\\\wsl$\\Demo\\home\\dana"
    )
    explicit = make_scrubber(
        王小明="<redacted>", Example="<redacted>", dana="<redacted>"
    )
    assert explicit(text) == (
        "/home/<redacted>/x、~ <redacted>/x、/media/<redacted>/disk、"
        "C:\\Users\\<redacted>\\x、\\\\wsl$\\Demo\\home\\<redacted>"
    )


@pytest.mark.parametrize(
    "text",
    [
        "改用 astral-sh/setup-uv@v10.3.3 後才交付",
        "套件 lodash@4.17.21 ",
        "@types/node@20.1.0、node@18.x、python@3.12.dev0、demo@1.0.0-alpha.1",
        # 五段數字是版本號，不是 IPv4 位址
        "demo@1.2.3.4.5",
    ],
)
def test_scrub_version_marker_is_not_email(text) -> None:
    assert epl.Scrubber()(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("寄給dana@example.com之後", "寄給<email>之後"),
        ("dana.x+tag@mail.example.com.tw。", "<email>。"),
        ("聯絡 dana@example.com.", "聯絡 <email>."),
        ("ssh dana@192.0.2.15 連線", "ssh <email> 連線"),
    ],
)
def test_scrub_email_still_replaced(text, expected) -> None:
    assert epl.Scrubber()(text) == expected


def test_scrub_names_longest_first_and_case_insensitive() -> None:
    scrubber = make_scrubber(
        Example_bot="<bot>", Dana_SP_Example="<developer>", Example="<user>"
    )
    assert (
        scrubber("Example_bot、dana example、EXAMPLE") == "<bot>、<developer>、<user>"
    )


def test_scrub_ascii_name_matches_whole_word_only() -> None:
    scrubber = make_scrubber(Al="<developer>")
    assert (
        scrubber("Al 寫的 Algorithm，Al：很好，final")
        == "<developer> 寫的 Algorithm，<developer>：很好，final"
    )


def test_scrub_cjk_name_inside_text() -> None:
    scrubber = make_scrubber(王小明="<developer>")
    assert scrubber("已交給王小明處理") == "已交給<developer>處理"


def test_scrub_does_not_rescan_placeholders() -> None:
    scrubber = make_scrubber(Example_bot="<bot>", bot="<user>", email="<user>")
    assert scrubber("Example_bot <x@example.com>") == "<bot> <<email>>"


def test_scrub_first_placeholder_wins_and_blank_names_ignored() -> None:
    scrubber = epl.Scrubber()
    for name, placeholder in (
        (DEV, "<developer>"),
        (DEV, "<user>"),
        ("", "<user>"),
        (None, "<user>"),
    ):
        scrubber.add(name, placeholder)
    assert scrubber.name_count == 1
    assert scrubber(DEV) == "<developer>"


def test_scrub_recurses_but_leaves_keys_and_non_strings() -> None:
    scrubber = make_scrubber(Dana="<developer>")
    value = {"Dana": ["Dana", {"n": 1, "ok": None, "who": "Dana", "flag": True}]}
    assert scrubber(value) == {
        "Dana": [
            "<developer>",
            {"n": 1, "ok": None, "who": "<developer>", "flag": True},
        ]
    }


# --- 匯出整體 ---


def test_export_writes_both_files(exported) -> None:
    out, summary, tasks, runs = exported
    assert sorted(p.name for p in out.iterdir()) == ["runs.jsonl", "tasks.jsonl"]
    # handler 的 log 有 5 筆、verifier 的有 4 筆
    assert summary == {"tasks": 6, "runs": 9, "log_files": 2, "names": 2}
    assert len(tasks) == 6 and len(runs) == 9


def test_every_task_has_tag_list_and_nothing_is_filtered(exported) -> None:
    tasks = exported[2]
    assert tasks[T_REWORK]["tags"] == ["agent"]
    assert tasks[T_NEEDS_HUMAN]["tags"] == ["agent", "decision"]
    # 沒有 tag 的任務也要輸出，tag 是空清單
    assert tasks[T_HUMAN]["tags"] == []
    assert (tasks[T_HUMAN]["events"], tasks[T_HUMAN]["fail_count"]) == ([], 0)
    assert all(isinstance(t["tags"], list) for t in tasks.values())


def test_task_fields_from_asana(exported) -> None:
    record = exported[2][T_REWORK]
    assert (record["section"], record["completed"], record["completed_at"]) == (
        "Done",
        True,
        "2026-01-06T00:00:00.000Z",
    )
    assert exported[2][T_RUNNING]["section"] == "Doing"


def test_runs_carry_tags_and_are_sorted(exported) -> None:
    runs = exported[3]
    assert [r["started_at"] for r in runs] == sorted(r["started_at"] for r in runs)
    by_task = {r["task_gid"]: r["tags"] for r in runs}
    assert by_task[T_REWORK] == ["agent"]
    # 任務不在專案裡：查不到 tag，記 None
    assert by_task[T_GONE] is None
    assert "900000000000201" not in by_task  # 別的專案的 log 不讀


def test_output_has_no_names_emails_or_home_paths(exported) -> None:
    out, _, tasks, runs = exported
    text = (out / "tasks.jsonl").read_text(encoding="utf-8") + (
        out / "runs.jsonl"
    ).read_text(encoding="utf-8")
    for private in PRIVATE:
        assert private not in text
    # 姓名清掉了，其餘文字還在
    assert tasks[T_NEEDS_HUMAN]["name"] == "A03 <developer> 交辦的任務"
    assert {r["task_name"] for r in runs if r["task_gid"] == T_NEEDS_HUMAN} == {
        "A03 <developer> 交辦的任務"
    }


def test_extra_scrub_strings(fake_api, log_dir, tmp_path) -> None:
    epl.export(fake_api, PROJECT, log_dir, tmp_path, extra_scrub=["範例任務"])
    assert "A01 <redacted>（含括號）" in (tmp_path / "tasks.jsonl").read_text(
        encoding="utf-8"
    )


def test_export_is_deterministic(fake_api, log_dir, tmp_path) -> None:
    epl.export(fake_api, PROJECT, log_dir, tmp_path)
    first = [(tmp_path / n).read_bytes() for n in ("tasks.jsonl", "runs.jsonl")]
    fake_api.tasks.reverse()
    epl.export(fake_api, PROJECT, log_dir, tmp_path)
    assert [(tmp_path / n).read_bytes() for n in ("tasks.jsonl", "runs.jsonl")] == first
    assert not list(tmp_path.glob("*.tmp"))


def test_export_without_logs_fails_and_keeps_existing_output(
    fake_api, tmp_path
) -> None:
    (tmp_path / "runs.jsonl").write_text("先前的結果\n", encoding="utf-8")
    with pytest.raises(epl.ExportError, match="沒有專案"):
        epl.export(fake_api, PROJECT, tmp_path / "no-logs", tmp_path)
    assert (tmp_path / "runs.jsonl").read_text(encoding="utf-8") == "先前的結果\n"
    assert fake_api.paths == []


# --- token 與 Asana 讀取 ---


def test_load_token_prefers_env(monkeypatch, tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("# 註解\nASANA_PAT='from-file'\n", encoding="utf-8")
    monkeypatch.setattr(epl, "ENV_FILE", env_file)
    monkeypatch.setenv("ASANA_PAT", "from-env")
    assert epl.load_token() == "from-env"
    monkeypatch.delenv("ASANA_PAT")
    assert epl.load_token() == "from-file"


def test_load_token_missing(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(epl, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.delenv("ASANA_PAT", raising=False)
    with pytest.raises(epl.ExportError, match="找不到 ASANA_PAT"):
        epl.load_token()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_asana_get_all_follows_pagination(monkeypatch) -> None:
    pages = [
        {"data": [{"gid": "1"}], "next_page": {"offset": "abc"}},
        {"data": [{"gid": "2"}], "next_page": None},
    ]
    requests = []

    def fake_urlopen(req, timeout):
        requests.append(req)
        return FakeResponse(json.dumps(pages[len(requests) - 1]).encode())

    monkeypatch.setattr(epl.urllib.request, "urlopen", fake_urlopen)
    assert epl.Asana(FAKE_TOKEN).get_all("/projects/1/tasks", opt_fields="name") == [
        {"gid": "1"},
        {"gid": "2"},
    ]
    assert [r.get_method() for r in requests] == ["GET", "GET"]
    assert "offset=abc" in requests[1].full_url
    # token 只在標頭，不在網址
    assert all(FAKE_TOKEN not in r.full_url for r in requests)
    assert requests[0].get_header("Authorization") == "Bearer " + FAKE_TOKEN


def test_asana_http_error_message_has_no_token(monkeypatch) -> None:
    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(
            req.full_url, 404, "Not Found", {}, io.BytesIO(b'{"errors":[]}')
        )

    monkeypatch.setattr(epl.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(epl.ExportError) as info:
        epl.Asana(FAKE_TOKEN).get_all("/projects/1/tasks")
    assert "HTTP 404" in str(info.value)
    assert FAKE_TOKEN not in str(info.value)


# --- CLI ---


def test_main_success_prints_summary_without_private_data(
    monkeypatch, capsys, fake_api, log_dir, tmp_path
) -> None:
    monkeypatch.setenv("ASANA_PAT", FAKE_TOKEN)
    monkeypatch.setattr(epl, "Asana", lambda token: fake_api)
    out = tmp_path / "nested" / "out"
    assert (
        epl.main(["--project", PROJECT, "--log-dir", str(log_dir), "--out", str(out)])
        == 0
    )
    captured = capsys.readouterr()
    assert "任務：6 筆" in captured.out and "run：9 筆" in captured.out
    for private in PRIVATE:
        assert private not in captured.out + captured.err
    assert len(read_jsonl(out / "tasks.jsonl")) == 6


def test_main_error_exits_1_without_output(
    monkeypatch, capsys, fake_api, tmp_path
) -> None:
    monkeypatch.setenv("ASANA_PAT", FAKE_TOKEN)
    monkeypatch.setattr(epl, "Asana", lambda token: fake_api)
    out = tmp_path / "out"
    assert (
        epl.main(
            [
                "--project",
                PROJECT,
                "--log-dir",
                str(tmp_path / "none"),
                "--out",
                str(out),
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert captured.err.startswith("錯誤：")
    assert FAKE_TOKEN not in captured.out + captured.err
    assert not out.exists()
