#!/usr/bin/env python3
"""依開發計畫在 Asana 專案建立任務（冪等，可重跑）。

任務資料對應 docs/plan.md v1.1 第 5 節（T00–T45 與 C1–C5 milestone，共 51 張）。
資料集中在本檔「任務資料」區塊；要新增或細化任務時改那裡，不必動下方的程式邏輯。

每張任務會設定：
  - 名稱（`T07 語料組成決策…` 形式，編號前綴即識別依據）、說明（html_notes）、到期日
  - tag：agent / hands-on / decision / review（milestone 一律用 decision）
  - 區段：To Do
  - 指派：人的任務與 milestone 指派給 --assign-to；
    **🤖（agent）任務一律不指派**。pipeline 只接「指派給 bot」的任務，而且不看
    dependency；agent 任務要由人在前置任務完成、確認可以開跑時再手動指派給 bot。
  - dependency：本次新建的任務，依資料中的 deps 設定前置任務

2026-12-02 註：Asana 試用結束後，免費方案不能建 milestone（API 回
「Milestones are not available for free users or guests」）。C1–C5 當初已經建立，重跑時
只要它們還在專案內就會被略過；不在的話，建立 milestone 那一步會失敗。C2–C5 已決定不做
（docs/plan.md 4.2），要重跑請先把 C 開頭的任務資料拿掉，或把 kind 改成 decision。

冪等行為：
  - 任務編號前綴（`T00`、`C1`…）已存在於專案內（含已完成的任務）就略過，不會更新內容。
  - dependency 只對本次新建的任務設定；已存在的任務不會被動到。

用法：
  python3 -I scripts/asana_create_tasks.py [--project <GID>] [--assign-to <user GID 或 email>]
                                           [--gids-out <路徑>] [--dry-run]

前置條件：專案已有 To Do 區段，且 workspace 已有 agent、hands-on、decision、review 四個 tag
（依名稱查出 GID，找不到就報錯）。缺少時先執行 scripts/asana_setup.py。

token 來源（依序）：環境變數 ASANA_PAT，或 ~/.asana-pipeline/.env 的 ASANA_PAT= 一行。
token 只放在記憶體中的 Authorization 標頭，不會被輸出、寫檔或放進指令列參數。

只使用標準函式庫。結尾會把「編號 → GID」印到 stdout；--gids-out 可另存成 JSON。
"""
import argparse
import html
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://app.asana.com/api/1.0"
ENV_FILE = pathlib.Path.home() / ".asana-pipeline" / ".env"

# rules-lawyer 專案與 Taylor 的 GID；可用 --project、--assign-to 覆寫
DEFAULT_PROJECT = "1220196655459846"
DEFAULT_ASSIGNEE = "1220196927621449"

TODO_SECTION = "To Do"
TAG_NAMES = ["agent", "hands-on", "decision", "review"]
PLAN = "https://github.com/Taylor34/rules-lawyer/blob/develop/docs/plan.md"

PAGE_LIMIT = 100
WRITE_DELAY = 0.3  # 每次寫入後暫停，避免觸發 Asana 的速率限制

# ======================================================================
# 任務資料（對應 docs/plan.md v1.1 第 5 節）
#
# 要新增任務：在下方加一行 add(...)。要細化 D7–10 的粗粒度任務（COARSE 區塊）：
# 把該編號改成獨立的 add(...)，補上 goal、deps、accept 等欄位。
# 注意：已存在於 Asana 的任務不會被更新，改資料只影響「尚未建立」的任務；
# 已建立的任務要細化請直接在 Asana 上修改。
#
# add 的欄位：
#   id_ 編號；kind 為 agent / hands-on / decision / review / milestone；
#   name 名稱（不含編號）；due 到期日 YYYY-MM-DD；hours 人的工時估計；goal 目標；
#   deps 前置任務編號；accept 驗收條件（以 ` 包住的片段會轉成 <code>）；
#   選用：tech 技術選型、out 輸出位置、note 備註、coarse 粗粒度（說明用簡版格式）
# ======================================================================
BRANCH_PR = [
    "從 <code>origin/develop</code> 開分支 <code>&lt;類型&gt;/&lt;本任務 GID&gt;-&lt;簡述&gt;</code>；開始前工作目錄須乾淨",
    "PR 的 base 為 <code>develop</code>；commit 加 <code>Asana-Task: &lt;本任務 GID&gt;</code> trailer",
    "交付時在評論附 PR 連結；<code>gh pr checks</code> 全綠（CI 建立後）",
    "verifier 必須實際執行驗收指令並貼出輸出",
]
FORBID = [
    "不得修改 <code>eval/dataset/</code>、<code>tests/golden/</code>、<code>notebooks/</code>",
    "語料原文不得寫進 repo：檢索快取與模型輸出放 <code>data/</code>，<code>experiments/</code> 只寫位置與 ID",
    "卡上未指定的技術選型，在 PR 備註列出替代方案，由人裁決",
]

CHECK = [
    "實際工時與計畫工時的差距",
    "過關條件的達成狀況（見 plan.md 第 4 節）",
    "pipeline 數據：完成幾張、一次通過幾張、退回原因、verifier 漏放與誤退",
    "決策：照原計畫、啟動刪減（4.4）、或調整手做比例",
]

T = []


def add(id_, kind, name, due, hours, goal, deps=(), accept=(), **kw):
    T.append(dict(id=id_, kind=kind, name=f"{id_} {name}", due=due, hours=hours, goal=goal,
                  deps=list(deps), accept=list(accept), **kw))


# D1–2
add("T00", "hands-on", "WSL 環境建置與冒煙測試", "2026-11-11", "3h",
    "把開發與 pipeline 環境全部搬到 WSL，並用一張冒煙任務確認 pipeline 能完整跑完", accept=[
        "WSL 內兩份 clone：`~/rules-lawyer`（人用）、`~/rules-lawyer-bot`（pipeline 用，repo 層級設 bot 的 git 身分，email 用假的）",
        "claude、gh、Asana MCP 授權、PAT、uv、Docker、NVIDIA 驅動可用；`nvidia-smi` 與 `docker run hello-world` 成功",
        "`.wslconfig` 設 `vmIdleTimeout=-1`；Windows 關閉自動睡眠；Mac 以金鑰 SSH 登入 WSL",
        "pipeline 預算上限調低（例如 handler 10、verifier 5 美元，冒煙後依實測調整）",
        "`.claude/settings.json` deny 規則加入 `tests/golden/**`、`notebooks/**`（由人修改）",
        "一張冒煙任務走完 handler → verifier，確認 auto 權限模式能 `git push`、`gh pr create`",
    ])
add("T01", "decision", "Asana 設定：任務卡模板、check 模板、Pipeline 觀察專案", "2026-11-11", "1h",
    "完成 pipeline 執行前需要的 Asana 設定與定義", accept=[
        "任務卡模板（plan.md 2.2）與 check 模板",
        "確認本專案的 dependency 與 milestone 在免費方案可用（建立腳本已試建，看結果即可）",
        "建立「Pipeline 觀察」專案",
        "「一次通過」定義與審閱紀錄評論格式（plan.md 2.3）寫進專案說明",
    ])
add("T02", "agent", "Python 套件骨架（uv、pyproject、pytest、ruff）", "2026-11-11", "0.25h",
    "建立 rules_lawyer 套件骨架與開發工具", deps=["T00"],
    tech=["uv 管理環境與依賴，產生 `uv.lock`", "Python 版本固定（`.python-version`），版本由 handler 提議並說明理由",
          "pytest、ruff"],
    accept=["`uv sync` 成功", "`uv run pytest` 通過（至少一個 smoke test）", "`uv run ruff check .` 通過",
            "`uv run python -c \"import rules_lawyer\"` 成功"],
    out=["`pyproject.toml`、`uv.lock`、`.python-version`", "`src/rules_lawyer/__init__.py`", "`tests/`"])
add("T03", "agent", "Docker Compose：pgvector service", "2026-11-11", "0.25h",
    "以 Docker Compose 提供 pgvector 資料庫", deps=["T00"],
    tech=["官方 pgvector image，tag 固定版本（由 handler 提議）", "資料用 named volume 保存"],
    accept=["`docker compose up -d` 後 60 秒內 `docker compose ps` 顯示 healthy",
            "在容器內執行 `CREATE EXTENSION IF NOT EXISTS vector` 成功",
            "連接埠與密碼由 `.env` 設定；`.env` 不進版控，提交 `.env.example`"],
    out=["`docker-compose.yml`、`.env.example`"])
add("T04", "agent", "CI 與受保護路徑檢查", "2026-11-12", "0.5h",
    "PR 自動跑測試，並擋下動到受保護路徑的變更", deps=["T02"],
    tech=["GitHub Actions", "受保護路徑：`eval/dataset/`、`tests/golden/`、`notebooks/`",
          "bot 的 commit 作者以設定檔列出（不寫死在程式裡）"],
    accept=["檢查腳本以「變更檔案清單與 commit 作者」為輸入，單元測試涵蓋：bot 的 commit 動到受保護路徑 → 失敗；同一 PR 混合受保護路徑與其他路徑 → 失敗；人只動受保護路徑 → 通過；完全不動 → 通過",
            "workflow 在 PR 到 develop 時執行 pytest、ruff 與檢查腳本",
            "本任務自己的 PR `gh pr checks` 全綠",
            "腳本放 `scripts/` 並同步更新 `scripts/README.md`"],
    out=["`.github/workflows/`", "`scripts/` 與對應測試"])
add("T05", "agent", "依賴方向測試", "2026-11-12", "0.25h",
    "確保 retrieval、ingest 不 import mcp_server", deps=["T02"],
    accept=["測試掃描 `src/rules_lawyer/retrieval/`、`src/rules_lawyer/ingest/` 的 import",
            "含一個故意違規的測試案例（用暫存目錄），證明違規時會失敗", "`uv run pytest` 通過"],
    out=["`tests/`"])
add("T07", "decision", "語料組成決策與盤點，下載到 data/", "2026-11-11", "1.5h",
    "決定語料範圍，並刻意納入能測出版本問題的干擾文件", accept=[
        "涵蓋 11th core rules、FAQ／勘誤、數據卡",
        "至少一份舊版或已被取代的文件當干擾",
        "每份記錄來源、版本、生效日",
        "寫出 `corpora/w40k/` 設定草案",
    ])
add("T08", "hands-on", "PDF 解析器選型與抽查", "2026-11-12", "1.5h",
    "選定固定版本的 PDF 解析器", deps=["T00"], accept=[
        "至少 2 個解析器，在 5–10 頁（含雙欄與表格）比較抽取結果",
        "選定並固定版本，理由寫進 ADR-001",
    ])
add("T09", "decision", "ADR-001 評測集格式", "2026-11-12", "2h",
    "定義評測集格式，作為所有評測的基礎", deps=["T07", "T08"], accept=[
        "文字層：解析器版本、PDF 與抽出文字的 sha256",
        "位置格式（字元範圍，可多段）",
        "split 在出題當下依類型分層指定（dev:test = 2:1）",
        "類型配額：用詞落差、版本、規則交互、數值表、多段答案，另含 5–8 題無答案題",
        "`lang`、清楚版／模糊版、參考答案與判定要點、版本題的舊版答案、題目來源、評測集版本號",
        "統計方式（plan.md 3.3）",
    ])
add("T10", "decision", "標註 8 題（頁碼加段落）", "2026-11-12", "2h",
    "開始標註評測集，並量測每題耗時", deps=["T09"], accept=["符合 ADR-001", "記錄每題耗時"])
add("C1", "milestone", "Milestone check #1", "2026-11-12", "0.5h",
    "D1–2 進度檢查", accept=CHECK + [
        "過關條件：冒煙任務與至少 3 張 🤖 任務走完 pipeline；ADR-001 定案；8 題",
        "由人做一次修改受保護路徑的 PR，確認 T04 會擋",
    ])

# D3–4
add("T06", "agent", "pipeline 行為數據匯出腳本", "2026-11-13", "0.5h",
    "把 pipeline 的行為數據從 Asana 評論與本機 log 匯出成 repo 內的 JSONL", deps=["T02"],
    tech=["Asana REST API（PAT 從 `ASANA_PAT` 或 `~/.asana-pipeline/.env` 讀，不得輸出）",
          "log 來源 `~/.asana-pipeline/logs/`"],
    accept=["以假的評論與 log 當測資的單元測試通過",
            "計算整張任務的全部 FAIL 次數（腳本的重做計數在交接給人後會歸零，不能直接沿用）",
            "解析 plan.md 2.3 的「📋 審閱紀錄」評論欄位",
            "輸出前清除 log 中的姓名與 email",
            "輸出 `experiments/pipeline-log/*.jsonl`；同步更新 `scripts/README.md`"],
    out=["`scripts/export_pipeline_log.py` 與測試", "`experiments/pipeline-log/`"])
add("T11", "agent", "PDF ingest（固定文字層）", "2026-11-13", "0.5h",
    "把 PDF 抽成固定、可稽核的文字層與段落", deps=["T02", "T08", "T09"],
    tech=["解析器與版本依 T08 的選定", "輸出格式依 ADR-001"],
    accept=["用自製假 PDF 的測試通過", "`text[start:end]` 可還原原文", "同一輸入的輸出雜湊相同",
            "每筆帶文件、版本、生效日、類型", "能跑完真實語料並回報頁數（真實語料不進 CI 與 repo）"],
    out=["`src/rules_lawyer/ingest/`", "抽出的文字層放 `data/`"])
add("T12", "agent", "評測集 schema、loader、validator", "2026-11-13", "0.5h",
    "讓評測集能被程式讀取與檢查", deps=["T09"],
    tech=["schema 依 ADR-001"],
    accept=["只用 `tests/` 下的假資料測試，不碰 `eval/dataset/`",
            "validator 檢查必填欄位、split 配額、位置能在文字層還原"],
    out=["`eval/harness/`"])
add("T13", "agent", "標註輔助腳本", "2026-11-16", "0.25h",
    "降低標註字元範圍的人工成本", deps=["T11", "T12"],
    accept=["輸入關鍵字或頁碼加段落，輸出候選字元範圍到 stdout",
            "不寫入 `eval/dataset/`", "同步更新 `scripts/README.md`"],
    out=["`scripts/`"])
add("T14", "hands-on", "notebook：recall@k、MRR、固定 token 預算 recall", "2026-11-13", "2h",
    "手寫評分指標，並產出 harness 的驗收依據", deps=["T09"], accept=[
        "以文件 ID 計算的部分與 `ranx` 結果一致",
        "範圍覆蓋用手算案例當 golden：完全覆蓋、部分覆蓋、未覆蓋、多段答案、部分覆蓋門檻",
        "golden 存到 `tests/golden/`",
    ], note="這些手算案例是整個專案評分正確性的最終依據")
add("T15", "agent", "recall@k harness", "2026-11-16", "0.5h",
    "以原文範圍覆蓋計分的評測框架", deps=["T11", "T12", "T14"],
    accept=["在 T14 的 golden 上結果一致", "CLI 輸出逐題結果 JSON，含設定雜湊與評測集版本",
            "同時報固定 k 的 recall 與固定 token 預算的 recall",
            "健全性檢查：以答案原文為查詢時 recall@1 ≥ 0.95",
            "配對比較：勝／負／平與 exact McNemar"],
    out=["`eval/harness/`"])
add("T16", "hands-on", "本機 LLM 架設、VRAM 實測、cosine notebook", "2026-11-13", "3.5h",
    "架好本機推論環境並取得 VRAM 實測數據", deps=["T00"], accept=[
        "實測 bge-m3 在不同 `max_length` 與 batch 的 VRAM，以及本機 LLM 的 context 長度與生成速度，寫入 `experiments/`",
        "notebook 用 numpy 手寫 cosine 與暴力 top-k，與 bge-m3 官方套件的相似度一致",
        "golden 用官方套件輸出，存到 `tests/golden/`",
    ])
add("T17", "agent", "生成器介面、本機 adapter、假 adapter", "2026-11-13", "0.5h",
    "讓生成模型可以透過設定替換", deps=["T02", "T16"],
    tech=["介面：`generate(question, contexts) -> Answer`（text、citations、usage）",
          "本機推論服務依 T16 的選定", "新增目錄時同步更新 CLAUDE.md 的目錄說明"],
    accept=["假 adapter 的單元測試通過", "本機 adapter 能回答一題（本機手動驗證，不進 CI）"],
    out=["`src/rules_lawyer/` 下的生成模組"])
add("T18", "agent", "v0 runner：不檢索直接作答", "2026-11-16", "0.5h",
    "產生 v0 baseline 的回答", deps=["T12", "T17"],
    accept=["固定 temperature 與 seed", "輸出含回答、model ID、參數、評測集版本、延遲、token",
            "預設只跑 dev 題", "用假 adapter 的測試通過"],
    out=["程式放 `eval/harness/`", "回答輸出放 `data/`"])
add("T19", "decision", "標註到 24 題（轉成字元偏移）", "2026-11-16", "4h",
    "擴充評測集", deps=["T10", "T13"], accept=["通過 T12 validator"])
add("T20", "decision", "v0 盲測評分與 failure case 整理", "2026-11-16", "1.5h",
    "取得 v0 的答對率與失敗案例", deps=["T18", "T19"], accept=[
        "只評 dev 題，打亂並隱藏版本",
        "每題標為答對／答錯／用錯版本／拒答／虛構規則",
    ])
add("C2", "milestone", "Milestone check #2", "2026-11-16", "0.5h",
    "D3–4 進度檢查", accept=CHECK + [
        "過關條件：v0 答對率；ingest 文字層凍結；24 題",
        "用實際工時重新估算後續工時",
        "決定「人與 agent 各寫一次」是否保留（影響 T23）",
    ])

# D5–6
add("T21", "hands-on", "notebook：手寫 BM25", "2026-11-17", "2h",
    "理解 BM25 並決定正式版的實作", accept=[
        "選定正式版的 library（例如 `bm25s`）、BM25 變體與斷詞方式",
        "手寫版在小例子上與該 library 的分數和排序一致",
        "golden 用 library 輸出加手算例子，存到 `tests/golden/`",
        "能解釋 `k1`、`b` 的影響",
    ])
add("T22", "decision", "切塊實驗設計與預測", "2026-11-17", "1h",
    "設計 v1 的切塊比較實驗", deps=["T11", "T15"], accept=[
        "兩種策略、控制變因、以固定 token 預算 recall 為主要指標",
        "定義切塊器的測試；預測先 commit 再跑實驗",
    ])
add("T23", "hands-on", "切塊器 A（人版）", "2026-11-17", "1.5h",
    "人與 agent 各寫一次的對照：人版", deps=["T22"], accept=[
        "在另一份 clone 的本機分支完成；T24 驗證通過前不看它的 PR",
        "保留一組兩邊都沒看過的測試", "記錄花費時間",
    ], note="待決：C2 決定是否保留")
add("T24", "agent", "切塊器 A（agent 版）", "2026-11-17", "0.5h",
    "實作切塊策略 A", deps=["T22"],
    tech=["規格與測試依 T22"], accept=["通過 T22 定義的測試", "`uv run pytest` 全部通過"],
    out=["`src/rules_lawyer/ingest/`"], note="若 C2 決定不做對照，仍需實作")
add("T25", "agent", "切塊器 B", "2026-11-17", "0.5h",
    "實作切塊策略 B", deps=["T22"],
    tech=["規格與測試依 T22"], accept=["通過 T22 定義的測試", "`uv run pytest` 全部通過"],
    out=["`src/rules_lawyer/ingest/`"])
add("T26", "agent", "BM25 檢索模組", "2026-11-17", "0.5h",
    "包裝 T21 選定的 BM25 library", deps=["T02", "T21"],
    tech=["library、變體與斷詞依 T21 的選定"], accept=["在 T21 的 golden 上結果一致"],
    out=["`src/rules_lawyer/retrieval/`"])
add("T27", "agent", "embedding 模組（bge-m3 dense 與 sparse）", "2026-11-17", "0.5h",
    "提供 dense 與 sparse 向量", deps=["T16"],
    tech=["bge-m3；`max_length` 上限依 T16 的實測", "需要 GPU 的測試只在本機跑"],
    accept=["純數學測試在 CI 跑", "模型整合測試在本機跑：與 T16 golden 容差 1e-3 且排序一致",
            "有 `max_length` 上限與 batch 設定"],
    out=["`src/rules_lawyer/retrieval/`"], note="GPU 任務：人沒在使用 GPU 時才指派")
add("T28", "agent", "pgvector 索引與向量檢索", "2026-11-18", "0.5h",
    "建立向量索引並提供檢索", deps=["T03", "T24", "T25", "T27"],
    tech=["schema 由 handler 提議並在 PR 說明"],
    accept=["pgvector 精確搜尋的 top-k 與 T16 的 numpy golden 一致", "索引建立流程可重跑"],
    out=["`src/rules_lawyer/retrieval/`"])
add("T29", "agent", "簡易生成與正確段落對照組", "2026-11-18", "0.5h",
    "讓 v1／v2 也能產生答案，並分開檢索失敗與生成失敗", deps=["T15", "T17"],
    accept=["top-k 組成 prompt 產生答案", "另一組直接給正確段落（oracle）", "用假 adapter 的測試通過",
            "輸出可重跑，放 `data/`"],
    out=["`src/rules_lawyer/` 下的生成模組"])
add("T30", "review", "跑 v1／v2 實驗，寫 ADR-002、ADR-003", "2026-11-18", "3h",
    "取得 v1／v2 數據並記錄決策", deps=["T24", "T25", "T26", "T27", "T28", "T29"], accept=[
        "ADR-002 比較 dense、sparse、BM25",
        "ADR-003 以固定 token 預算 recall 比較切塊；若做了各寫一次，附上對照",
        "含逐題配對比較",
    ])
add("T31", "decision", "標註到 40 題", "2026-11-18", "4h", "擴充評測集", deps=["T19"],
    accept=["通過 validator"])
add("C3", "milestone", "Milestone check #3（1 週 demo 驗收）", "2026-11-18", "1h",
    "D5–6 進度檢查與 1 週 demo 驗收", accept=CHECK + [
        "過關條件：v0 答對率、v1／v2 檢索數據、ADR-002、ADR-003；40 題",
        "判定 C→B gate（plan.md 4.3）",
        "細化 D7–10 的任務",
    ])

# D7–10（粗粒度）
COARSE = "粗粒度任務，C3 時細化驗收條件與前置"
for id_, kind, name, due, hours in [
    ("T32", "decision", "v3 實驗設計與預測", "2026-11-19", "0.5h"),
    ("T33", "hands-on", "notebook：手寫 RRF（與 ranx 比對）", "2026-11-19", "1h"),
    ("T34", "agent", "hybrid 檢索（BM25 + 向量）", "2026-11-19", "0.5h"),
    ("T35", "agent", "reranker 整合（附 VRAM 預算）", "2026-11-19", "0.5h"),
    ("T36", "hands-on", "版本過濾（自己寫，依 plan.md 2.4 交給 verifier）", "2026-11-20", "3h"),
    ("T37", "agent", "雲端 adapter 與 v0 雲端閉卷（需通過 gate）", "2026-11-19", "0.5h"),
    ("T38", "decision", "標註到 60 題並凍結 test", "2026-11-20", "5h"),
    ("T39", "review", "v3 消融解讀與 ADR-004", "2026-11-20", "2h"),
    ("T40", "agent", "agent 三組對照（不檢索／固定一次／agent 自行檢索）", "2026-11-23", "0.5h"),
    ("T41", "agent", "引用格式與端到端 runner（test set）", "2026-11-23", "0.5h"),
    ("T42", "agent", "MCP 薄殼：search_rules", "2026-11-23", "0.25h"),
    ("T43", "decision", "test set 盲測評分、2×2 表與失敗分類", "2026-11-24", "4h"),
    ("T44", "decision", "故障注入（3–5 個做壞的提交）", "2026-11-24", "2h"),
    ("T45", "review", "pipeline 設計 ADR、回顧、demo 腳本", "2026-11-24", "3h"),
]:
    add(id_, kind, name, due, hours, f"見 plan.md 第 5 節 {id_}", coarse=True, note=COARSE)
add("C4", "milestone", "Milestone check #4", "2026-11-20", "0.5h", "D7–8 進度檢查",
    accept=CHECK + ["過關條件：v3 的 dev 數據；雲端 v0；60 題且 test 凍結"])
add("C5", "milestone", "Milestone check #5（面試版驗收）", "2026-11-24", "0.5h", "D9–10 進度檢查與面試版驗收",
    accept=CHECK + ["過關條件：plan.md 第 7 節的問題都有證據"])


# ======================================================================
# 程式邏輯
# ======================================================================

def esc(s):
    """純文字跳脫；以 ` 包住的片段轉成 <code>。"""
    parts = s.split("`")
    out = []
    for i, p in enumerate(parts):
        out.append(f"<code>{html.escape(p)}</code>" if i % 2 else html.escape(p))
    return "".join(out)


def section(title, items, raw=False):
    lis = "".join(f"<li>{i if raw else esc(i)}</li>" for i in items)
    return f"<strong>{html.escape(title)}</strong><ul>{lis}</ul>"


def agent_notes(t):
    body = [f"<strong>目標</strong>：{esc(t['goal'])}\n"]
    body.append(section("前置（PR 已合併進 develop）", [", ".join(t["deps"]) or "無"]))
    body.append(section("技術選型", t.get("tech", ["無特別指定，替代方案在 PR 備註列出"])))
    body.append(section("驗收條件", t["accept"]))
    body.append(section("輸出位置", t.get("out", ["見驗收條件"])))
    body.append(section("分支與 PR", BRANCH_PR, raw=True))
    body.append(section("禁止事項", FORBID, raw=True))
    body.append(footer(t))
    return "<body>" + "".join(body) + "</body>"


def human_notes(t):
    body = [f"<strong>目標</strong>：{esc(t['goal'])}\n"]
    if t["deps"]:
        body.append(section("前置", [", ".join(t["deps"])]))
    if t.get("accept"):
        body.append(section("驗收條件", t["accept"]))
    body.append(footer(t))
    return "<body>" + "".join(body) + "</body>"


def footer(t):
    extra = f"｜{html.escape(t['note'])}" if t.get("note") else ""
    return (f"<strong>參考</strong>：<a href=\"{PLAN}\">docs/plan.md</a> 第 5 節 {t['id']}"
            f"｜人的工時估計 {t['hours']}{extra}")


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


class ApiError(Exception):
    """Asana API 的 HTTP 或連線錯誤（訊息不含 token）。"""


class Asana:
    def __init__(self, token):
        self._headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def request(self, method, path, data=None):
        """送出請求並回傳完整 JSON（含 data 與 next_page）。失敗時丟出 ApiError。"""
        body = json.dumps({"data": data}).encode() if data is not None else None
        req = urllib.request.Request(BASE + path, data=body, method=method, headers=self._headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            summary = e.read().decode("utf-8", "replace")[:300]
            raise ApiError(f"{method} {path} -> {e.code} {summary}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"{method} {path} -> 連線失敗：{e.reason}") from None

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


def first_by_name(items):
    """名稱 -> GID；同名時取第一個。"""
    out = {}
    for item in items:
        out.setdefault(item["name"], item["gid"])
    return out


def lookup_setup(api, project, workspace):
    """依名稱查出 To Do 區段與四個 tag 的 GID；缺少就結束並提示先跑 asana_setup.py。"""
    sections = first_by_name(api.get_all(f"/projects/{project}/sections"))
    tags = first_by_name(api.get_all(f"/workspaces/{workspace}/tags"))
    missing = []
    if TODO_SECTION not in sections:
        missing.append(f"區段「{TODO_SECTION}」")
    missing += [f"tag「{n}」" for n in TAG_NAMES if n not in tags]
    if missing:
        sys.exit("找不到：" + "、".join(missing) + "。請先執行 scripts/asana_setup.py 建立區段與 tag。")
    return sections[TODO_SECTION], {n: tags[n] for n in TAG_NAMES}


def existing_tasks(api, project):
    """專案內現有任務：編號前綴（名稱第一個空白前的字串）-> GID。含已完成的任務。"""
    out = {}
    for t in api.get_all(f"/projects/{project}/tasks", fields="name"):
        out.setdefault(t["name"].split(" ", 1)[0], t["gid"])
    return out


def build_task(t, project, todo_section, tags, assignee):
    """組出建立任務的 request body。agent 任務不指派。"""
    notes = agent_notes(t) if t["kind"] == "agent" and not t.get("coarse") else human_notes(t)
    data = {"name": t["name"], "html_notes": notes, "due_on": t["due"],
            "projects": [project], "memberships": [{"project": project, "section": todo_section}]}
    if t["kind"] == "milestone":
        data["resource_subtype"] = "milestone"
        data["tags"] = [tags["decision"]]
        data["assignee"] = assignee
    else:
        data["tags"] = [tags[t["kind"]]]
        if t["kind"] != "agent":
            data["assignee"] = assignee
    return data


def create_tasks(api, args, todo_section, tags, assignee, gids):
    """建立尚未存在的任務。回傳 (新建的編號清單, 失敗的編號清單)；gids 會就地補上新 GID。"""
    created, failed = [], []
    print("任務：")
    for t in T:
        if t["id"] in gids:
            print(f"  [{t['id']}] {t['name']}：已存在，略過")
            continue
        who = "不指派" if t["kind"] == "agent" else "指派給 --assign-to"
        if args.dry_run:
            print(f"  [{t['id']}] {t['name']}：會建立（tag={t['kind']}，到期 {t['due']}，{who}，前置 {t['deps'] or '無'}）")
            gids[t["id"]] = "(dry-run)"
            created.append(t["id"])
            continue
        try:
            r = api.request("POST", "/tasks", build_task(t, args.project, todo_section, tags, assignee))
        except ApiError as e:
            print(f"  [{t['id']}] {t['name']}：建立失敗 {e}")
            failed.append(t["id"])
            continue
        gids[t["id"]] = r["data"]["gid"]
        created.append(t["id"])
        print(f"  [{t['id']}] {t['name']}：已建立（{who}）")
        time.sleep(WRITE_DELAY)
    return created, failed


def set_dependencies(api, args, created, gids):
    """只對本次新建的任務設定 dependency。回傳失敗的編號清單。"""
    print("dependency：")
    failed = []
    by_id = {t["id"]: t for t in T}
    for id_ in created:
        deps = by_id[id_]["deps"]
        if not deps:
            continue
        unknown = [d for d in deps if d not in gids]
        if unknown:
            print(f"  [{id_}] 前置 {', '.join(unknown)} 不在專案內（建立失敗或資料有誤），未設定")
            failed.append(id_)
            continue
        if args.dry_run:
            print(f"  [{id_}] 會設定前置：{', '.join(deps)}")
            continue
        try:
            api.request("POST", f"/tasks/{gids[id_]}/addDependencies", {"dependencies": [gids[d] for d in deps]})
        except ApiError as e:
            print(f"  [{id_}] dependency 設定失敗 {e}")
            failed.append(id_)
            continue
        print(f"  [{id_}] 已設定前置：{', '.join(deps)}")
        time.sleep(WRITE_DELAY)
    return failed


def main():
    parser = argparse.ArgumentParser(description="依 plan.md 在 Asana 專案建立任務（冪等）")
    parser.add_argument("--project", default=DEFAULT_PROJECT, help=f"專案 GID（預設 {DEFAULT_PROJECT}）")
    parser.add_argument("--assign-to", default=DEFAULT_ASSIGNEE, metavar="USER",
                        help=f"人的任務與 milestone 的指派對象，user GID 或 email（預設 Taylor {DEFAULT_ASSIGNEE}）")
    parser.add_argument("--gids-out", metavar="PATH", help="另存「編號 → GID」JSON 的路徑（建議放 data/；dry-run 不寫）")
    parser.add_argument("--dry-run", action="store_true", help="只讀取，列出會做的變更，不寫入")
    args = parser.parse_args()

    try:
        api = Asana(load_token())
        me = api.get("/users/me")
        print(f"token 身分：{me['name']} ({me['gid']})")
        project = api.get(f"/projects/{args.project}?opt_fields=name,workspace.gid,workspace.name")
        workspace = project["workspace"]["gid"]
        print(f"專案：{project['name']} ({args.project})；workspace：{project['workspace']['name']} ({workspace})")
        # users/{GID 或 email} 兩種寫法都能查；順便確認指派對象存在
        user = api.get(f"/users/{urllib.parse.quote(args.assign_to, safe='')}?opt_fields=name")
        print(f"指派對象：{user['name']} ({user['gid']})")
        todo_section, tags = lookup_setup(api, args.project, workspace)
        print(f"區段 {TODO_SECTION}：{todo_section}；tag：" + "、".join(f"{n}={g}" for n, g in tags.items()))
        if args.dry_run:
            print("模式：dry-run（不寫入）")

        gids = existing_tasks(api, args.project)
        known = {t["id"] for t in T}
        gids = {k: v for k, v in gids.items() if k in known}  # 只關心 plan 內的編號
        created, failed = create_tasks(api, args, todo_section, tags, user["gid"], gids)
        dep_failed = set_dependencies(api, args, created, gids)
    except ApiError as e:
        sys.exit(f"HTTP 錯誤：{e}")

    skipped = len(T) - len(created) - len(failed)
    verb = "會建立" if args.dry_run else "已建立"
    print(f"結果：{verb} {len(created)} 張，已存在略過 {skipped} 張，建立失敗 {len(failed)} 張，"
          f"dependency 失敗 {len(dep_failed)} 張" + ("（dry-run，未寫入）" if args.dry_run else ""))

    print("編號 → GID：")
    for t in T:
        print(f"  {t['id']}  {gids.get(t['id'], '（未建立）')}")
    if args.gids_out and not args.dry_run:
        out = pathlib.Path(args.gids_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(gids, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"已寫入：{out}")
    elif args.gids_out:
        print("dry-run：未寫入 --gids-out")

    if failed or dep_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
