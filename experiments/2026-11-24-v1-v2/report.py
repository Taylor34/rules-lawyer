"""T30a：把 data/runs/v1v2/ 與 data/answers/v1v2/ 的輸出整理成 README 用的 Markdown 表格。

在 repo 根目錄執行（要切三組 chunk，需要 bge-m3 的 tokenizer）：

    PYTHONPATH=. uv run --group model python experiments/2026-11-24-v1-v2/report.py > /tmp/t30a-report.md

- 只讀 score／sanity／compare／answer 的輸出、建索引的統計，以及評測集的位置；輸出只有 ID、位置、數字與雜湊，
  不含題目、答案或語料原文。
- 只做描述，不套用 T22 第 4 節的判定規則。
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.harness import load_dataset  # noqa: E402
from scripts import experiment_retrievers as er  # noqa: E402

DATASET = ROOT / "eval" / "dataset" / "w40k.toml"
RUNS = Path("data/runs/v1v2")
ANSWERS = Path("data/answers/v1v2")
F2A_LIMIT = 99

# 設定名稱 →（chunker、limit、檢索器）
SETTINGS = {
    "s1-bm25": ("s1", 256, "bm25"),
    "s1-dense": ("s1", 256, "dense"),
    "s1-sparse": ("s1", 256, "sparse"),
    "f2-bm25": ("f2", 256, "bm25"),
    "f2-dense": ("f2", 256, "dense"),
    "f2a-bm25": ("f2", F2A_LIMIT, "bm25"),
    "f2a-dense": ("f2", F2A_LIMIT, "dense"),
}
CHUNK_SETS = {"s1": ("s1", 256), "f2": ("f2", 256), "f2a": ("f2", F2A_LIMIT)}
PAIRS = [
    ("s1-bm25", "f2-bm25"),
    ("s1-dense", "f2-dense"),
    ("s1-bm25", "f2a-bm25"),
    ("s1-dense", "f2a-dense"),
    ("s1-dense", "s1-bm25"),
    ("s1-sparse", "s1-bm25"),
    ("s1-dense", "s1-sparse"),
]
CUTOFFS = ["tokens=512", "tokens=1024", "tokens=2048", "k=1", "k=3", "k=5", "k=10"]
VARIANTS = ["clear", "vague"]
THRESHOLDS = ["1.0", "0.5"]
MAIN = "tokens=1024"
SANITY = ["s1-bm25", "s1-dense", "s1-sparse"]
ANSWER_FILES = ["oracle", "s1-bm25-top5", "s1-dense-top5"]


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def nearest_rank(values: list[int], q: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def source_of(doc: str) -> str:
    if doc.startswith("gw:core-rules:11th"):
        return "11th Core Rules"
    if doc.startswith("gw:core-rules:10th"):
        return "10th Core Rules"
    if doc.startswith("gw:rules-updates"):
        return "Rules Updates"
    if doc.startswith("wahapedia:11th:"):
        return "datasheet（11th）"
    if doc.startswith("wahapedia:10th:"):
        return "datasheet（10th）"
    return "其他"


def overlapping(chunks_by_doc: dict[str, list], doc: str, start: int, end: int) -> list:
    return [c for c in chunks_by_doc.get(doc, ()) if c.start < end and start < c.end]


def main() -> None:
    dataset = load_dataset(DATASET)
    questions = [q for q in dataset.select() if q.evidence]
    passages = [
        (q.id, i, p.primary) for q in questions for i, p in enumerate(q.evidence)
    ]
    runs = {name: load_json(RUNS / f"{name}.json") for name in SETTINGS}
    index_reports = {
        key: load_json(RUNS / "index" / f"{er.table_name(c, lim)}.json")
        for key, (c, lim) in CHUNK_SETS.items()
    }
    chunk_sets = {key: er.chunk_set(c, lim) for key, (c, lim) in CHUNK_SETS.items()}
    by_doc: dict[str, dict[str, list]] = {}
    for key, cs in chunk_sets.items():
        d: dict[str, list] = {}
        for c in cs.chunks:
            d.setdefault(c.doc, []).append(c)
        by_doc[key] = d

    out: list[str] = []
    w = out.append

    # ---------------- 版本與雜湊
    w("### 評測集、文字層與 chunk 的雜湊\n")
    w(
        f"- 評測集：`{DATASET.relative_to(ROOT)}` {dataset.meta.version}，sha256 `{dataset.file_sha256}`"
    )
    w(f"- 文字層的總雜湊：`{er.text_layers_digest()}`")
    w(f"- dev 可計分 {len(questions)} 題、必要段落 {len(passages)} 個\n")
    w(
        "| chunk 集合 | 切塊器 | 上限 | chunk 數 | chunk 集合的雜湊 | 超過上限的塊數 | embedding 被截斷的 chunk 數 | pgvector 表 |"
    )
    w("|---|---|---|---|---|---|---|---|")
    for key, cs in chunk_sets.items():
        rep = index_reports[key]
        assert rep["chunk_set_sha256"] == cs.sha256, key
        w(
            f"| {key} | {cs.chunker} | {cs.limit} | {len(cs.chunks):,} | `{cs.sha256}` | {cs.over_limit} "
            f"| {rep['truncated']} | `{rep['table']}` |"
        )
    w("")

    # ---------------- chunk 的長度分布
    w("### chunk 的數量與 token 長度分布\n")
    w("| chunk 集合 | chunk 數 | 平均 | 中位數 | p90 | 最大 | 平均與 s1 相差 |")
    w("|---|---|---|---|---|---|---|")
    s1_mean = statistics.mean(c.tokens for c in chunk_sets["s1"].chunks)
    for key, cs in chunk_sets.items():
        tokens = [c.tokens for c in cs.chunks]
        mean = statistics.mean(tokens)
        w(
            f"| {key} | {len(tokens):,} | {mean:.2f} | {statistics.median(tokens):g} | "
            f"{nearest_rank(tokens, 0.9)} | {max(tokens)} | {100 * (mean - s1_mean) / s1_mean:+.2f}% |"
        )
    w("")

    # ---------------- 結果表
    w("### 結果表\n")
    w("每格是「命中題數（recall）」，n = 18。\n")
    w("| 設定 | config_hash | 輸出檔 |")
    w("|---|---|---|")
    for name, run in runs.items():
        w(f"| {name} | `{run['config_hash']}` | `{RUNS / (name + '.json')}` |")
    w("")
    for variant in VARIANTS:
        for th in THRESHOLDS:
            n = runs["s1-bm25"]["summary"]["variants"][variant]["n"]
            w(f"#### {variant}，門檻 {th}（n = {n}）\n")
            w("| 設定 | " + " | ".join(CUTOFFS) + " |")
            w("|---|" + "---|" * len(CUTOFFS))
            for name, run in runs.items():
                metrics = run["summary"]["variants"][variant]["metrics"]
                cells = [
                    f"{metrics[c][th]['hits']}（{metrics[c][th]['recall']:.3f}）"
                    for c in CUTOFFS
                ]
                w(f"| {name} | " + " | ".join(cells) + " |")
            w("")

    # ---------------- 配對比較
    w("### 配對比較（預算 1024、門檻 1.0、清楚版）\n")
    w(
        "| A 對 B | 勝 | 負 | 平（都命中） | 平（都未命中） | exact McNemar p | 勝的題目 | 負的題目 | 都命中的題目 |"
    )
    w("|---|---|---|---|---|---|---|---|---|")
    for a, b in PAIRS:
        cmp = load_json(RUNS / "compare" / f"{a}_vs_{b}.json")
        assert cmp["cutoff"] == {"token_budget": 1024} and cmp["threshold"] == "1.0"
        assert cmp["variant"] == "clear"
        ids = cmp["ids"]

        def fmt(xs: list[str]) -> str:
            return "、".join(xs) if xs else "無"

        w(
            f"| {a} 對 {b} | {cmp['wins']} | {cmp['losses']} | {len(ids['ties_both_hit'])} | "
            f"{len(ids['ties_both_miss'])} | {cmp['mcnemar_exact_p']:.4g} | {fmt(ids['wins'])} | "
            f"{fmt(ids['losses'])} | {fmt(ids['ties_both_hit'])} |"
        )
    w("")

    # ---------------- 切斷率
    w("### 必要段落的切斷率\n")
    w("必要段落的主要位置是否完整落在單一 chunk 內（不靠檢索）。\n")
    w("| chunk 集合 | 完整落在一塊 | 跨兩塊以上 | 切斷率 |")
    w("|---|---|---|---|")
    for key in chunk_sets:
        whole = sum(
            1
            for _, _, pos in passages
            if any(
                c.start <= pos.start and pos.end <= c.end
                for c in by_doc[key].get(pos.doc, ())
            )
        )
        cut = len(passages) - whole
        w(
            f"| {key} | {whole} | {cut} | {cut / len(passages):.3f}（{cut}/{len(passages)}） |"
        )
    w("")

    # ---------------- S1 條文內部再切開
    w("### S1 在條文或段落內部又切開的 chunk\n")
    s1 = chunk_sets["s1"]
    sections: dict[tuple[str, int], int] = {}
    for c in s1.chunks:
        if c.section is not None:
            sections[(c.doc, c.section.start)] = c.parts
    w(
        "| 文件 | 條文或段落數 | 其中切成 2 塊以上的 | 這些條文或段落的 chunk 數 | 接續的塊（part ≥ 2） | 不屬於條文的 chunk |"
    )
    w("|---|---|---|---|---|---|")
    groups = Counter()
    for c in s1.chunks:
        groups[source_of(c.doc)] += 0
    for group in sorted(groups):
        secs = [p for (doc, _), p in sections.items() if source_of(doc) == group]
        split = [p for p in secs if p >= 2]
        cont = sum(
            1
            for c in s1.chunks
            if source_of(c.doc) == group and c.part is not None and c.part >= 2
        )
        none = sum(
            1 for c in s1.chunks if source_of(c.doc) == group and c.section is None
        )
        w(
            f"| {group} | {len(secs):,} | {len(split):,} | {sum(split):,} | {cont:,} | {none:,} |"
        )
    secs = list(sections.values())
    split = [p for p in secs if p >= 2]
    cont = sum(1 for c in s1.chunks if c.part is not None and c.part >= 2)
    none = sum(1 for c in s1.chunks if c.section is None)
    w(
        f"| 合計 | {len(secs):,} | {len(split):,} | {sum(split):,} | {cont:,} | {none:,} |"
    )
    w("")

    # ---------------- 必要段落落在接續的塊
    def found(
        run: dict[str, Any],
        qid: str,
        i: int,
        cutoff: str = MAIN,
        variant: str = "clear",
        th: str = "1.0",
    ) -> bool:
        q = next(x for x in run["questions"] if x["id"] == qid)
        return q["variants"][variant]["scores"][cutoff]["passages"][i]["found"][th]

    for qid, _i, _ in passages:
        q = next(x for x in runs["s1-bm25"]["questions"] if x["id"] == qid)
        assert q["required_passages"] == len(
            next(x for x in questions if x.id == qid).evidence
        )

    w("### S1：必要段落落在接續的塊\n")
    w(
        "依 S1 裡和必要段落主要位置重疊的 chunk 分類；「找到」是預算 1024、門檻 1.0、清楚版。\n"
    )

    def kind(pos) -> str:
        cs = overlapping(by_doc["s1"], pos.doc, pos.start, pos.end)
        if any(c.part is not None and c.part >= 2 for c in cs):
            return "落在接續的塊（重疊的 chunk 有 part ≥ 2）"
        if all(c.section is None for c in cs):
            return "不屬於任何條文（section 空值）"
        return "只落在第 1 塊"

    kinds = {(qid, i): kind(pos) for qid, i, pos in passages}
    s1_runs = [n for n in SETTINGS if n.startswith("s1-")]
    w("| 分類 | 段落數 | " + " | ".join(f"{n} 找到" for n in s1_runs) + " |")
    w("|---|---|" + "---|" * len(s1_runs))
    for label in sorted(set(kinds.values())):
        keys = [k for k, v in kinds.items() if v == label]
        cells = []
        for n in s1_runs:
            f = sum(found(runs[n], qid, i) for qid, i in keys)
            cells.append(f"{f}/{len(keys)}（{f / len(keys):.3f}）")
        w(f"| {label} | {len(keys)} | " + " | ".join(cells) + " |")
    w("")

    # ---------------- 依來源
    w("### 依必要段落的來源分開\n")
    w("段落層級：找到的必要段落數／該來源的段落數（預算 1024、門檻 1.0、清楚版）。\n")
    src = {(qid, i): source_of(pos.doc) for qid, i, pos in passages}
    labels = sorted(set(src.values()))
    w(
        "| 設定 | "
        + " | ".join(
            f"{s}（n = {sum(1 for v in src.values() if v == s)}）" for s in labels
        )
        + " |"
    )
    w("|---|" + "---|" * len(labels))
    for name, run in runs.items():
        cells = []
        for s in labels:
            keys = [k for k, v in src.items() if v == s]
            f = sum(found(run, qid, i) for qid, i in keys)
            cells.append(f"{f}（{f / len(keys):.3f}）")
        w(f"| {name} | " + " | ".join(cells) + " |")
    w("")
    w("題目層級：命中題數／該組題數（預算 1024、門檻 1.0、清楚版）。\n")
    has_sheet = {
        q.id: any(source_of(p.primary.doc).startswith("datasheet") for p in q.evidence)
        for q in questions
    }
    n_sheet = sum(has_sheet.values())
    n_core = len(has_sheet) - n_sheet
    w(
        f"| 設定 | 必要段落全在 Core Rules／Rules Updates（n = {n_core}） | 含 datasheet 段落（n = {n_sheet}） |"
    )
    w("|---|---|---|")
    for name, run in runs.items():
        hit = {
            x["id"]: x["variants"]["clear"]["scores"][MAIN]["hit"]["1.0"]
            for x in run["questions"]
            if x["id"] in has_sheet
        }
        a = sum(v for k, v in hit.items() if not has_sheet[k])
        b = sum(v for k, v in hit.items() if has_sheet[k])
        w(f"| {name} | {a} | {b} |")
    w("")

    # ---------------- 版本干擾
    w("### 版本干擾\n")
    w(
        "每格是「受干擾的題數／有舊版段落的題數；找到的舊版段落／舊版段落數」，門檻 1.0。\n"
    )
    for variant in VARIANTS:
        w(f"#### {variant}\n")
        w("| 設定 | " + " | ".join(CUTOFFS) + " |")
        w("|---|" + "---|" * len(CUTOFFS))
        for name, run in runs.items():
            metrics = run["summary"]["variants"][variant]["metrics"]
            cells = []
            for c in CUTOFFS:
                old = metrics[c]["1.0"]["old"]
                cells.append(
                    f"{old['interfered']}/{old['questions']}；{old['old_passages_found']}/{old['old_passages']}"
                )
            w(f"| {name} | " + " | ".join(cells) + " |")
        w("")

    # ---------------- 回傳 token 總數
    w("### 回傳的 token 總數不足 2048 的題數\n")
    w("每題檢索回傳的全部結果（最多 100 筆）的 token 數加總，小於 2048 的題數。\n")
    w("| 設定 | clear | vague | 回傳筆數的最小值（clear／vague） |")
    w("|---|---|---|---|")
    for name, run in runs.items():
        cells, mins = [], []
        for variant in VARIANTS:
            totals, counts = [], []
            for x in run["questions"]:
                v = x.get("variants", {}).get(variant)
                if not v or not v.get("scored"):
                    continue
                totals.append(sum(r["tokens"] for r in v["results"]))
                counts.append(len(v["results"]))
            cells.append(str(sum(1 for t in totals if t < 2048)))
            mins.append(str(min(counts)))
        w(f"| {name} | {cells[0]} | {cells[1]} | {'／'.join(mins)} |")
    w("")

    # ---------------- sanity
    w("### sanity（s1）\n")
    w("| 檢索器 | recall@1 | 找到／段落數 | 合格（≥ 0.95） | 結束碼 | config_hash |")
    w("|---|---|---|---|---|---|")
    for name in SANITY:
        rep = load_json(RUNS / "sanity" / f"{name}.json")
        code = (RUNS / "sanity" / f"{name}.exit").read_text().strip()
        w(
            f"| {name} | {rep['recall_at_1']:.4f} | {rep['passages_found']}/{rep['passages_total']} | "
            f"{'是' if rep['passed'] else '否'} | {code} | `{rep['config_hash']}` |"
        )
    w("")

    # ---------------- 回答檔
    w("### 回答檔\n")
    w(
        "| 回答檔 | system | config_hash | 題數 | 回答數 | 失敗數 | 到達生成上限 | prompt token | completion token | 延遲總和（秒） | 平均 | 中位數 | 最大 |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for name in ANSWER_FILES:
        path = ANSWERS / f"{name}.json"
        rep = load_json(path)
        s = rep["summary"]
        lat = s["latency_s"]

        def f(x: float | None) -> str:
            return "—" if x is None else f"{x:.1f}"

        w(
            f"| `{path}` | {rep['system']} | `{rep['config_hash']}` | {s['questions']} | {s['answers']} | "
            f"{s['errors']} | {s['truncated']} | {s['prompt_tokens']} | {s['completion_tokens']} | "
            f"{f(lat['total'])} | {f(lat['mean'])} | {f(lat['median'])} | {f(lat['max'])} |"
        )
    w("")
    print("\n".join(out))


if __name__ == "__main__":
    main()
