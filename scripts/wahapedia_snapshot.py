"""下載 Wahapedia 匯出資料（CSV）的快照到 data/，並寫出 manifest。

Wahapedia 會原地更新匯出檔，不保留舊版，所以每次下載都存成以
Last_update 時間戳命名的快照目錄，已存在就不覆蓋。

用法見 scripts/README.md 的 wahapedia_snapshot.py 一節。只用標準函式庫。
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

TOOL_VERSION = "1"
BASE = "https://wahapedia.ru/wh40k{edition}ed/"
SPEC_NAME = "Export Data Specs.xlsx"
USER_AGENT = "rules-lawyer-snapshot/1 (+https://github.com/Taylor34/rules-lawyer)"
DEFAULT_OUT = Path("data/w40k/wahapedia")
TIMEOUT = 60


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def spec_csv_names(spec: bytes, edition: int) -> list[str]:
    """從規格 xlsx 的超連結取出 CSV 檔名（只收該版次目錄下的 .csv）。"""
    pattern = re.compile(
        rf"https?://wahapedia\.ru/wh40k{edition}ed/([A-Za-z0-9_]+\.csv)"
    )
    names: set[str] = set()
    with zipfile.ZipFile(io.BytesIO(spec)) as z:
        for n in z.namelist():
            if n.endswith(".rels") or n == "xl/sharedStrings.xml":
                names.update(pattern.findall(z.read(n).decode("utf-8", "replace")))
    return sorted(names)


def parse_last_update(data: bytes) -> str:
    """Last_update.csv：BOM + 標頭 last_update| + 一列 'YYYY-MM-DD HH:MM:SS|'。"""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter="|"))
    value = rows[1][0].strip()
    dt.datetime.strptime(value, "%Y-%m-%d %H:%M:%S")  # 格式不符就丟例外
    return value


def count_rows(data: bytes) -> int:
    """資料列數（不含標頭）。欄位內可能有換行，所以用 csv 模組計算。"""
    text = data.decode("utf-8-sig", "replace")
    return max(sum(1 for _ in csv.reader(io.StringIO(text), delimiter="|")) - 1, 0)


def snapshot(edition: int, out_root: Path, delay: float) -> int:
    base = BASE.format(edition=edition)
    first = parse_last_update(fetch(base + "Last_update.csv"))
    stamp = first.replace("-", "").replace(":", "").replace(" ", "T")
    dest = out_root / f"{edition}ed" / stamp
    print(f"[{edition}ed] Last_update = {first}")
    if (dest / "manifest.json").exists():
        print(f"[{edition}ed] 快照已存在，略過：{dest}")
        return 0
    if dest.exists():
        print(
            f"[{edition}ed] 目錄已存在但沒有 manifest.json（可能是中斷的下載），請人工檢查：{dest}",
            file=sys.stderr,
        )
        return 1

    spec_url = base + SPEC_NAME.replace(" ", "%20")
    spec = fetch(spec_url)
    names = spec_csv_names(spec, edition)
    if "Last_update.csv" not in names:
        names.append("Last_update.csv")
    print(f"[{edition}ed] 規格列出 {len(names)} 個 CSV")

    tmp = Path(tempfile.mkdtemp(prefix=f".tmp-{edition}ed-", dir=out_root))
    try:
        files = []
        (tmp / SPEC_NAME).write_bytes(spec)
        files.append(entry(SPEC_NAME, spec_url, spec, rows=None))
        for name in names:
            time.sleep(delay)
            url = base + name
            data = fetch(url)
            (tmp / name).write_bytes(data)
            files.append(entry(name, url, data, rows=count_rows(data)))
            print(f"  {name}: {len(data)} bytes")

        last = parse_last_update((tmp / "Last_update.csv").read_bytes())
        if last != first:
            print(
                f"[{edition}ed] 下載期間 Last_update 改變（{first} → {last}），放棄本次快照，請重跑",
                file=sys.stderr,
            )
            return 1

        factions = (
            count_rows((tmp / "Factions.csv").read_bytes())
            if (tmp / "Factions.csv").exists()
            else None
        )
        datasheets = (
            count_rows((tmp / "Datasheets.csv").read_bytes())
            if (tmp / "Datasheets.csv").exists()
            else None
        )
        manifest = {
            "source": "wahapedia",
            "source_type": "unofficial",
            "edition": f"{edition}th",
            "base_url": base,
            "last_update": first,
            "downloaded_at": dt.datetime.now(dt.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "tool": f"scripts/wahapedia_snapshot.py v{TOOL_VERSION}",
            "counts": {"factions": factions, "datasheets": datasheets},
            "files": files,
        }
        (tmp / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp.rename(dest)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    print(
        f"[{edition}ed] 已寫入 {dest}（factions={factions}, datasheets={datasheets}）"
    )
    return 0


def entry(name: str, url: str, data: bytes, rows: int | None) -> dict:
    return {
        "name": name,
        "url": url,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "rows": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="下載 Wahapedia 匯出 CSV 快照")
    ap.add_argument(
        "--edition",
        type=int,
        action="append",
        choices=[10, 11],
        help="版次，可重複指定；預設 11 與 10",
    )
    ap.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help=f"快照根目錄，預設 {DEFAULT_OUT}"
    )
    ap.add_argument(
        "--delay", type=float, default=1.0, help="每個檔案之間等待秒數，預設 1.0"
    )
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rc = 0
    for edition in args.edition or [11, 10]:
        try:
            rc |= snapshot(edition, args.out, args.delay)
        except (urllib.error.URLError, OSError, ValueError, IndexError) as e:
            print(f"[{edition}ed] 失敗：{e}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
