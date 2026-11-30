"""需要 pgvector 的測試共用的 fixture。

`conn`：連上 pgvector（`rules_lawyer.retrieval.connect`），每個測試模組一條連線。連不上時：

- 預設：這個模組裡用到 `conn` 的測試全部 skip，原因是「連不上 pgvector」（`-rs` 看得到）。
  沒有開 pgvector 的環境（例如本機忘了 `docker compose up -d`）照樣能跑完其他測試。
- 環境變數 `RULES_LAWYER_REQUIRE_PGVECTOR=1`：改成失敗（用到 `conn` 的測試是 error），
  不准跳過。CI 的 test job 有設這個變數，pgvector 沒有啟動時 CI 會是紅燈。

變數只接受沒有設定、空字串、`0`、`1`；其他值（例如 `true`）一律當成設定錯誤，讓測試失敗，
避免以為打開了開關、其實沒有。
"""

import os

import psycopg
import pytest

from rules_lawyer.retrieval import connect

REQUIRE_PGVECTOR_ENV = "RULES_LAWYER_REQUIRE_PGVECTOR"


def require_pgvector() -> bool:
    """`RULES_LAWYER_REQUIRE_PGVECTOR` 是否為 1。不是 ""／0／1 的值直接讓測試失敗。"""
    value = os.environ.get(REQUIRE_PGVECTOR_ENV, "").strip()
    if value not in ("", "0", "1"):
        pytest.fail(
            f"{REQUIRE_PGVECTOR_ENV} 只接受 0 或 1（或不設定），收到 {value!r}",
            pytrace=False,
        )
    return value == "1"


@pytest.fixture(scope="module")
def conn():
    required = require_pgvector()
    reason = None
    try:
        connection = connect()
    except psycopg.OperationalError as exc:
        # 錯誤訊息只留第一行（不含連線參數），避免把設定印進 log
        first = (
            str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        )
        reason = f"連不上 pgvector（docker compose ps 要顯示 healthy）：{first}"
    # 在 except 外面 fail／skip：輸出只有上面那一行，不會連帶印出原本的例外
    if reason is not None:
        if required:
            pytest.fail(
                f"{reason}（{REQUIRE_PGVECTOR_ENV}=1，不准跳過）", pytrace=False
            )
        pytest.skip(reason)
    with connection:
        yield connection
