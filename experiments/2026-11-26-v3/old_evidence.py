"""T32 v3 實驗設計：dev、ready 題目的舊版段落落在哪些文件，以及這些文件在語料設定裡的 role。

只讀 eval/dataset/ 與 corpora/w40k/corpus.toml，只印數字與 ID，不含題目或語料原文。只看 dev，不看 test。
在 repo 根目錄執行：PYTHONPATH=. uv run python experiments/2026-11-26-v3/old_evidence.py
"""

import tomllib
from collections import Counter
from pathlib import Path

from eval.harness import load_dataset


def roles() -> dict[str, str]:
    """邏輯 ID（PDF）或 id_prefix（CSV）對應的 role。"""
    corpus = tomllib.loads(Path("corpora/w40k/corpus.toml").read_text(encoding="utf-8"))
    out = {d["id"]: d["role"] for d in corpus["documents"]}
    out.update({s["id_prefix"]: s["role"] for s in corpus["csv_sources"]})
    return out


def role_of(doc: str, table: dict[str, str]) -> tuple[str, str]:
    """回傳（來源，role）。datasheet 的文件 ID 是 <id_prefix>:<datasheet_id>@<快照>。"""
    logical = doc.split("@")[0]
    for key, role in table.items():
        if logical == key or logical.startswith(key + ":"):
            return key, role
    raise KeyError(f"語料設定裡找不到這份文件：{doc}")


def main() -> None:
    ds = load_dataset("eval/dataset/w40k.toml")
    qs = ds.select()
    table = roles()
    print(
        f"評測集 {ds.meta.version} sha256 {ds.file_sha256[:12]}；dev、ready：{len(qs)} 題"
    )

    old_sources: Counter[tuple[str, str]] = Counter()
    required_sources: Counter[tuple[str, str]] = Counter()
    alt_sources: Counter[tuple[str, str]] = Counter()
    with_old = []
    for q in qs:
        for p in q.evidence:
            required_sources[role_of(p.primary.doc, table)] += 1
            for alt in p.alts:
                alt_sources[role_of(alt.doc, table)] += 1
        if q.old is not None and q.old.evidence:
            with_old.append(q.id)
            for p in q.old.evidence:
                old_sources[role_of(p.primary.doc, table)] += 1

    print(f"必要段落：{sum(required_sources.values())} 個")
    for (source, role), n in sorted(required_sources.items()):
        print(f"  {source}（{role}）：{n}")
    print(f"必要段落的替代位置：{sum(alt_sources.values())} 個")
    for (source, role), n in sorted(alt_sources.items()):
        print(f"  {source}（{role}）：{n}")
    print(f"有舊版段落的題目：{len(with_old)} 題：{'、'.join(with_old)}")
    print(f"舊版段落：{sum(old_sources.values())} 個")
    for (source, role), n in sorted(old_sources.items()):
        print(f"  {source}（{role}）：{n}")


if __name__ == "__main__":
    main()
