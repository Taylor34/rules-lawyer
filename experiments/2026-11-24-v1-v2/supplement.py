"""T30：v1／v2 結果的補充分析，印出 supplement.md 用的 Markdown 表格。

在 repo 根目錄執行（要切三組 chunk，需要 bge-m3 的 tokenizer，不需要 GPU）：

    PYTHONPATH=. uv run --group model python experiments/2026-11-24-v1-v2/supplement.py \\
        data/runs/v1v2 --cases w40k-002 w40k-003 w40k-007 w40k-019 w40k-020 w40k-011 w40k-005 w40k-008

- 第一個參數是 score 輸出的目錄（README 第 6 節的 `$V`）。`--cases` 後面是要列出個案細節的題目 ID，可省略。
- 只讀 score 的輸出與評測集；輸出只有 ID、位置、條文或段落的標籤、題目與數字，不含語料內文。
- 都是清楚版、預算 1024、門檻 1.0。只做描述，不下結論。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.harness import load_dataset  # noqa: E402
from eval.harness.scoring import Retrieved, Span, coverage  # noqa: E402
from scripts import experiment_retrievers as er  # noqa: E402

DATASET = ROOT / "eval" / "dataset" / "w40k.toml"
RUNS = [
    "s1-bm25",
    "s1-sparse",
    "s1-dense",
    "f2-bm25",
    "f2-dense",
    "f2a-bm25",
    "f2a-dense",
]
# chunk 集合的名稱 → (切塊器, token 上限)，與 README 第 1 節相同
SETS = {"s1": ("s1", 256), "f2": ("f2", 256), "f2a": ("f2", 99)}
BUDGET = 1024
CUT = f"tokens={BUDGET}"
THRESHOLD = "1.0"
OLD_EDITION = ":10th"


def load_runs(root: Path) -> dict[str, dict[str, Any]]:
    return {
        name: {
            q["id"]: q
            for q in json.loads((root / f"{name}.json").read_text())["questions"]
        }
        for name in RUNS
    }


def clear(runs: dict[str, dict[str, Any]], run: str, qid: str) -> dict[str, Any]:
    return runs[run][qid]["variants"]["clear"]


def score(runs: dict[str, dict[str, Any]], run: str, qid: str) -> dict[str, Any]:
    return clear(runs, run, qid)["scores"][CUT]


def found_flags(runs: dict[str, dict[str, Any]], run: str, qid: str) -> list[bool]:
    return [p["found"][THRESHOLD] for p in score(runs, run, qid)["passages"]]


def results_of(runs: dict[str, dict[str, Any]], run: str, qid: str) -> list[Retrieved]:
    return [
        Retrieved(r["rank"], r["doc"], tuple(tuple(s) for s in r["spans"]), r["tokens"])
        for r in clear(runs, run, qid)["results"]
    ]


def short(doc: str) -> str:
    return doc.split("@")[0]


def table(header: list[str], rows: list[list[Any]]) -> None:
    print("| " + " | ".join(header) + " |")
    print("|" + "---|" * len(header))
    for row in rows:
        print("| " + " | ".join(str(cell) for cell in row) + " |")
    print()


# ---------------------------------------------------------------- 只用 score 輸出的表


def per_question(runs: dict[str, dict[str, Any]], ids: list[str]) -> None:
    print("## 逐題：找到的必要段落數（`*` 表示命中）\n")
    rows = []
    for qid in ids:
        q = runs["s1-dense"][qid]
        cells = []
        for run in RUNS:
            hit = score(runs, run, qid)["hit"][THRESHOLD]
            cells.append(f"{sum(found_flags(runs, run, qid))}{'*' if hit else ''}")
        rows.append([qid, q["type"], q["required_passages"], *cells])
    totals = [sum(sum(found_flags(runs, run, qid)) for qid in ids) for run in RUNS]
    total_required = sum(runs["s1-dense"][qid]["required_passages"] for qid in ids)
    rows.append(["合計", "", total_required, *totals])
    table(["題目", "類型", "必要段落", *RUNS], rows)

    print("## 預算內放進去的塊數（各題的最小值到最大值）\n")
    rows = []
    for run in RUNS:
        counts = [len(score(runs, run, qid)["included_ranks"]) for qid in ids]
        rows.append([run, min(counts), max(counts)])
    table(["設定", "最少", "最多"], rows)


def by_required(runs: dict[str, dict[str, Any]], ids: list[str]) -> None:
    print("## 依必要段落數分組的命中題數\n")
    groups: dict[str, list[str]] = defaultdict(list)
    for qid in ids:
        n = runs["s1-dense"][qid]["required_passages"]
        groups["3 個以上" if n >= 3 else f"{n} 個"].append(qid)
    rows = []
    for label in sorted(groups):
        qids = groups[label]
        hits = [
            sum(score(runs, run, qid)["hit"][THRESHOLD] for qid in qids) for run in RUNS
        ]
        rows.append([label, len(qids), *hits])
    table(["必要段落數", "題數", *RUNS], rows)


def union_of_s1(runs: dict[str, dict[str, Any]], ids: list[str]) -> None:
    print("## S1 三個檢索器的聯集\n")
    print("各自在預算內找到的必要段落取聯集，等於用了三份預算，只能當上限參考。\n")
    passages = hits = dense_passages = dense_hits = none = 0
    extra = []
    for qid in ids:
        flags = [
            found_flags(runs, run, qid) for run in ("s1-bm25", "s1-sparse", "s1-dense")
        ]
        union = [any(x) for x in zip(*flags, strict=True)]
        dense = flags[2]
        passages += sum(union)
        hits += all(union)
        dense_passages += sum(dense)
        dense_hits += all(dense)
        none += len(union) - sum(union)
        more = sum(1 for u, d in zip(union, dense, strict=True) if u and not d)
        if more:
            extra.append(f"{qid}（多 {more} 個）")
    table(
        ["項目", "dense", "三者的聯集"],
        [
            ["找到的必要段落", dense_passages, passages],
            ["命中題數", dense_hits, hits],
        ],
    )
    print(f"- 聯集比 dense 多找到段落的題目：{'、'.join(extra) or '無'}")
    print(f"- 三種方法都沒有找到的必要段落：{none} 個\n")


# ---------------------------------------------------------------- 要用到 chunk 的表


class Chunks:
    """三組 chunk，依文件分組。"""

    def __init__(self) -> None:
        self.by_doc: dict[str, dict[str, list[Any]]] = {}
        self.sha256: dict[str, str] = {}
        for name, (chunker, limit) in SETS.items():
            chunk_set = er.chunk_set(chunker, limit)
            docs: dict[str, list[Any]] = defaultdict(list)
            for chunk in chunk_set.chunks:
                docs[chunk.doc].append(chunk)
            self.by_doc[name] = docs
            self.sha256[name] = chunk_set.sha256

    def overlapping(self, name: str, doc: str, start: int, end: int) -> list[Any]:
        return [
            c for c in self.by_doc[name].get(doc, []) if c.start < end and c.end > start
        ]

    def labels(self, doc: str, start: int, end: int) -> list[str]:
        """範圍內碰到的 S1 條文或段落的標籤，依原文順序、不重複。"""
        out: list[str] = []
        seen: set[int] = set()
        for c in self.overlapping("s1", doc, start, end):
            key = c.section.start if c.section else -1
            if key not in seen:
                seen.add(key)
                out.append(c.section.label if c.section else "（無條文）")
        return out

    def landing(self, name: str, position: Any) -> str:
        """必要段落在這組 chunk 的落點：A 一塊且只含一個條文、B 一塊但跨條文、C 被切開。"""
        chunks = self.overlapping(name, position.doc, position.start, position.end)
        if len(chunks) > 1:
            return "C：被切成兩塊以上"
        c = chunks[0]
        if len(self.labels(c.doc, c.start, c.end)) == 1:
            return "A：一塊，那一塊只含一個條文"
        return "B：一塊，那一塊跨兩個以上條文"


def passage_rows(
    runs: dict[str, dict[str, Any]], questions: dict[str, Any], ids: list[str]
) -> list[tuple[str, Any, dict[str, bool]]]:
    """每個必要段落一筆：題目 ID、主要位置、各設定是否在預算內找到。"""
    rows = []
    for qid in ids:
        flags = {run: found_flags(runs, run, qid) for run in RUNS}
        for index, passage in enumerate(questions[qid].evidence):
            rows.append(
                (qid, passage.primary, {run: flags[run][index] for run in RUNS})
            )
    return rows


def paired_passages(rows: list[tuple[str, Any, dict[str, bool]]]) -> None:
    print("## 段落層級的配對：S1 對 F2\n")
    out = []
    lists = []
    for retriever in ("dense", "bm25"):
        a, b = f"s1-{retriever}", f"f2-{retriever}"
        both = sum(1 for _, _, f in rows if f[a] and f[b])
        neither = sum(1 for _, _, f in rows if not f[a] and not f[b])
        only_a = [f"{qid}〔{pos.label}〕" for qid, pos, f in rows if f[a] and not f[b]]
        only_b = [f"{qid}〔{pos.label}〕" for qid, pos, f in rows if f[b] and not f[a]]
        out.append([retriever, both, len(only_a), len(only_b), neither])
        lists.append(f"- {retriever} 只有 S1 找到：{'；'.join(only_a) or '無'}")
        lists.append(f"- {retriever} 只有 F2 找到：{'；'.join(only_b) or '無'}")
    table(["檢索器", "兩邊都找到", "只有 S1 找到", "只有 F2 找到", "都沒找到"], out)
    print("\n".join(lists) + "\n")


def by_landing(chunks: Chunks, rows: list[tuple[str, Any, dict[str, bool]]]) -> None:
    for name in ("f2", "f2a"):
        print(f"## 依必要段落在 {name} 的落點分組：找到的段落數\n")
        groups: dict[str, list[dict[str, bool]]] = defaultdict(list)
        for _, position, flags in rows:
            groups[chunks.landing(name, position)].append(flags)
        out = [
            [label, len(items), *(sum(f[run] for f in items) for run in RUNS)]
            for label, items in sorted(groups.items())
        ]
        table([f"在 {name} 的落點", "段落數", *RUNS], out)


def rank_of(results: list[Retrieved], chunk: Any) -> tuple[int | None, int | None]:
    """這一塊在結果裡的名次與累計 token；不在前 100 名時是 (None, None)。"""
    total = 0
    for r in results:
        total += r.tokens
        if r.doc == chunk.doc and (chunk.start, chunk.end) in r.spans:
            return r.rank, total
    return None, None


def identical_chunks(
    runs: dict[str, dict[str, Any]],
    chunks: Chunks,
    rows: list[tuple[str, Any, dict[str, bool]]],
) -> None:
    print("## S1 與 F2 切出範圍完全相同的塊\n")
    out = []
    for qid, pos, _ in rows:
        s1 = chunks.overlapping("s1", pos.doc, pos.start, pos.end)
        f2 = chunks.overlapping("f2", pos.doc, pos.start, pos.end)
        if [(c.start, c.end) for c in s1] != [(c.start, c.end) for c in f2]:
            continue
        for a, b in zip(s1, f2, strict=True):
            cells = []
            for run, chunk in (
                ("s1-bm25", a),
                ("f2-bm25", b),
                ("s1-dense", a),
                ("f2-dense", b),
            ):
                rank, _ = rank_of(results_of(runs, run, qid), chunk)
                cells.append("前 100 名外" if rank is None else f"#{rank}")
            out.append([qid, pos.label, f"{a.start}–{a.end}", *cells])
    table(
        ["題目", "必要段落", "塊的範圍", "s1-bm25", "f2-bm25", "s1-dense", "f2-dense"],
        out,
    )


def locate(passage: Any, results: list[Retrieved]) -> str:
    """完整蓋住這個段落（主要或替代位置）時的名次與累計 token。"""
    spans = [Span(p.doc, p.start, p.end) for p in (passage.primary, *passage.alts)]
    total = 0
    touch = None
    for index, r in enumerate(results):
        total += r.tokens
        if touch is None and any(coverage(s, [r]) > 0 for s in spans):
            touch = r.rank
        if any(coverage(s, results[: index + 1]) == 1 for s in spans):
            single = any(
                coverage(s, [x]) == 1 for s in spans for x in results[: index + 1]
            )
            return f"#{r.rank}@{total}{'*' if total <= BUDGET else ''}{'' if single else '+'}"
    return "—" if touch is None else f"—（碰到 #{touch}）"


def passage_ranks(
    runs: dict[str, dict[str, Any]], questions: dict[str, Any], ids: list[str]
) -> None:
    print("## 逐段落：完整蓋住時的名次與累計 token\n")
    print(
        "每格是 `#名次@累計 token`；`*` 表示在預算內；`+` 表示要兩塊以上才蓋住；"
        "`—` 表示前 100 名蓋不住（括號是第一個碰到該段落的名次）。有替代位置的段落，任何一個位置蓋住就算。\n"
    )
    out = []
    for qid in ids:
        results = {run: results_of(runs, run, qid) for run in RUNS}
        for passage in questions[qid].evidence:
            pos = passage.primary
            out.append(
                [
                    qid,
                    f"{pos.label}（{short(pos.doc)}）",
                    pos.end - pos.start,
                    *(locate(passage, results[run]) for run in RUNS),
                ]
            )
    table(["題目", "必要段落", "字元數", *RUNS], out)


def question_words(text: str) -> list[str]:
    """題目裡 4 個字母以上的英文字（小寫、不重複、依出現順序）。"""
    out: list[str] = []
    for word in re.findall(r"[A-Za-z]{4,}", text):
        if word.lower() not in out:
            out.append(word.lower())
    return out


def case(
    runs: dict[str, dict[str, Any]], chunks: Chunks, questions: dict[str, Any], qid: str
) -> None:
    question = questions[qid]
    words = question_words(question.question_clear)
    count_tokens = er.token_counter()
    layers = {layer.doc: layer for layer in er.layers()}
    print(f"## 個案 {qid}（{question.type}）\n")
    print(f"題目（清楚版）：{question.question_clear}\n")
    for passage in question.evidence:
        pos = passage.primary
        size = ""
        if layers[pos.doc].record.get("sections") is not None:
            size = f"；這份文件全文 {count_tokens(layers[pos.doc].text)} token"
        print(
            f"### {pos.label}（{short(pos.doc)}，{pos.start}–{pos.end}，"
            f"{pos.end - pos.start} 字元{size}）\n"
        )
        for name in SETS:
            for chunk in chunks.overlapping(name, pos.doc, pos.start, pos.end):
                labels = chunks.labels(chunk.doc, chunk.start, chunk.end)
                part = (
                    f"，第 {chunk.part}/{chunk.parts} 塊"
                    if chunk.parts and chunk.parts > 1
                    else ""
                )
                overlap = min(chunk.end, pos.end) - max(chunk.start, pos.start)
                share = overlap / (chunk.end - chunk.start)
                present = [w for w in words if w in chunk.text.lower()]
                print(
                    f"- {name}：{chunk.start}–{chunk.end}（{chunk.tokens} token{part}），"
                    f"含 {len(labels)} 個條文：{'／'.join(labels)}；"
                    f"必要段落占這一塊的 {share:.0%}；"
                    f"題目裡的英文字出現在這一塊（含前綴）的：{'、'.join(present) or '無'}"
                )
                for run in RUNS:
                    if run.split("-")[0] != name:
                        continue
                    results = results_of(runs, run, qid)
                    rank, total = rank_of(results, chunk)
                    if rank is None:
                        print(f"  - {run}：前 100 名外")
                        continue
                    ahead = results[: rank - 1]
                    old = [r for r in ahead if OLD_EDITION in r.doc]
                    new_tokens = sum(
                        r.tokens for r in ahead if OLD_EDITION not in r.doc
                    )
                    print(
                        f"  - {run}：#{rank}（累計 {total} token）；前面有 10th 的 {len(old)} 塊、"
                        f"其他 {len(ahead) - len(old)} 塊（合計 {new_tokens} token）"
                    )
        print()
    print("### 預算內放進去的結果\n")
    for run in RUNS:
        included = score(runs, run, qid)["included_ranks"]
        items = []
        for r in results_of(runs, run, qid)[: len(included)]:
            labels = chunks.labels(r.doc, r.spans[0][0], r.spans[-1][1])
            more = "…" if len(labels) > 3 else ""
            items.append(
                f"#{r.rank} {short(r.doc)}〔{'／'.join(labels[:3])}{more}〕{r.tokens}"
            )
        print(f"- {run}（{len(included)} 塊）：{'；'.join(items)}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("runs", type=Path, help="score 輸出的目錄")
    parser.add_argument(
        "--cases", nargs="*", default=[], help="要列出個案細節的題目 ID"
    )
    args = parser.parse_args()

    runs = load_runs(args.runs)
    dataset = load_dataset(DATASET)
    questions = {q.id: q for q in dataset.all_questions}
    ids = sorted(qid for qid, q in runs["s1-dense"].items() if q["scored"])

    print(
        f"評測集 {dataset.meta.version}；清楚版、預算 {BUDGET}、門檻 {THRESHOLD}；{len(ids)} 題\n"
    )
    per_question(runs, ids)
    by_required(runs, ids)
    union_of_s1(runs, ids)

    chunks = Chunks()
    print("## chunk 集合的雜湊\n")
    table(
        ["chunk 集合", "sha256"], [[name, f"`{chunks.sha256[name]}`"] for name in SETS]
    )
    rows = passage_rows(runs, questions, ids)
    paired_passages(rows)
    by_landing(chunks, rows)
    identical_chunks(runs, chunks, rows)
    passage_ranks(runs, questions, ids)
    for qid in args.cases:
        case(runs, chunks, questions, qid)


if __name__ == "__main__":
    main()
