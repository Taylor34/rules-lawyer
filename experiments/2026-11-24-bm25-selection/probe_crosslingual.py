"""T21 選型用的探測：中文題目直接丟給 BM25，能找到多少；換成英文題目又是多少。

選型用的探測，不是正式實驗：沒有事先寫預測。紀錄見同目錄的 README.md。

- 檢索單位：PDF 一頁一個單位，datasheet 一張一個單位。**不是 chunk**（切塊器 T24、T25 還沒做），
  所以數字不能和之後 T30a 的 recall 直接比，只能看三種題目寫法之間的差距。
- 題目只讀 dev（loader 預設），不讀 test。
- 英文題目是 agent 為了這次探測自己翻的（`EN_DRAFT`），不是評測集的 `question_en`，沒有經過人審。
- 命中的定義比照 ADR-0001 第 11 節的門檻 1.0：每個必要段落的主要位置或任一替代位置，
  被前 k 名的單位完整覆蓋，整題才算命中。分數是 0 的結果不算（題目沒有任何詞對得上時不算找到）。
- 只印統計與題目的詞，不印語料原文。

執行（在 repo 根目錄）：

    uv run --with bm25s==0.3.16 --with PyStemmer==3.1.0 \\
        python experiments/2026-11-24-bm25-selection/probe_crosslingual.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("DISABLE_TQDM", "1")

import bm25s  # noqa: E402
import Stemmer  # noqa: E402

# 往上找含 pyproject.toml 的目錄當 repo 根目錄（放在 temp/t21/ 或 experiments/<日期>-<名稱>/ 都適用）
ROOT = next(
    p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()
)
sys.path.insert(0, str(ROOT))

from eval.harness.loader import load_dataset  # noqa: E402

TEXT_ROOT = ROOT / "data" / "w40k" / "text"
KS = (1, 3, 5, 10)
METHODS = ("lucene", "robertson", "atire", "bm25l", "bm25+")

# agent 為探測翻譯的英文清楚版（依 question_clear 直譯，術語沿用題目裡的英文原文）。
EN_DRAFT = {
    "w40k-001": "In 11th edition, when charging, are charge targets selected before or after making the charge roll?",
    "w40k-002": "In 11th edition, what effect does the benefit of cover have against ranged attacks?",
    "w40k-003": "Does 11th edition still have Tank Shock? After a vehicle charges, how does it inflict mortal wounds on the enemy?",
    "w40k-004": "How close must two enemy models be to each other to count as engaged?",
    "w40k-005": "In my turn my unit made a successful charge, and the enemy unit it is engaged with has Fights First. Who attacks first in the Fight phase?",
    "w40k-006": "A unit with FLY declares take to the skies when making a charge move and the charge roll is 8. How many inches can it move at most? Can it move through dense terrain and enemy models?",
    "w40k-007": "In 11th edition, after a unit attacks with a [HAZARDOUS] weapon, how many hazard rolls are made, what result fails, and what happens on a failure?",
    "w40k-008": "A rule lets a unit declare a charge after disembarking from a TRANSPORT that made a normal move this turn. Under the current rules, which type of move is used for this disembark? What restriction did the Core Rules originally place on this kind of disembark?",
    "w40k-011": "In my opponent's turn, their unit C completes a charge move against my unit A. At the end of their Charge phase I use Heroic Intervention so that unit B charges successfully and is engaged with C. Neither A nor B had Fights First. In what order do these three units attack in the Fight phase?",
    "w40k-012": "My tank (Wounds characteristic of 10 or more) has 1 wound remaining. After charging I use Crushing Impact with it, roll a 1, and the tank suffers 1 mortal wound and is destroyed. My opponent holds the secondary mission Bring It Down, which scores 5VP at the end of the turn for each enemy model with a Wounds characteristic of 10 or more destroyed this turn. Does my opponent score?",
    "w40k-014": "After a Militarum Tempestus Command Squad joins a Tempestus Scions unit as a Leader to form an attached unit, do the Storm Troopers ability of the Tempestus Scions (re-roll a wound roll of 1; re-roll the wound roll if the target is within range of an objective marker) also apply to attacks made by Command Squad models?",
    "w40k-016": "A model in an Intercessor Squad (INFANTRY) is equipped with both a bolt rifle and a bolt pistol. When the unit uses a shooting type other than close-quarters shooting, can this model shoot with both weapons?",
    "w40k-017": "I use the core stratagem EXPLOSIVES to inflict mortal wounds on an enemy unit with a 4+ Invulnerable Save. Can that unit use its Invulnerable Save against these mortal wounds?",
    "w40k-019": "Which units does Ghazghkull Thraka's Prophet of da Great Waaagh! aura affect, what bonus does it give, and what is its range? Under what condition does Meganobz' Krumpin' Time give what bonus?",
    "w40k-020": "A Tankbustas unit consists of 1 Nob and 5 Tankbustas. Does this Nob have the Leader ability? Which datasheets can be attached to Tankbustas, and how many can be attached to the same bodyguard unit by default?",
    "w40k-021": "A TRANSPORT is destroyed while a unit is still embarked within it. What test must that unit make before disembarking? What states and restrictions apply to it after disembarking?",
    "w40k-022": "A model in Acolyte Hybrids With Hand Flamers attacked with demolition charges, was then destroyed, and was later returned to the unit. Can this model's demolition charges be used again? If instead a rule adds a new unit of Acolyte Hybrids With Hand Flamers to your army, can the new unit's demolition charges be used?",
    "w40k-024": "When a unit makes a consolidation move and chooses Objective Consolidation, can models that are already within range of the selected objective marker move? What restrictions apply after the move?",
}


def load_units() -> list[dict]:
    """PDF 一頁一個單位，datasheet 一張一個單位。"""
    units = []
    for record_path in sorted(TEXT_ROOT.rglob("*.json")):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        text = record_path.with_suffix(".txt").read_text(encoding="utf-8", newline="")
        pages = record.get("pages")
        spans = [(p["start"], p["end"]) for p in pages] if pages else [(0, len(text))]
        for start, end in spans:
            body = text[start:end]
            if not body.strip():
                continue
            units.append(
                {
                    "doc": record["doc"],
                    "start": start,
                    "end": end,
                    "role": record["role"],
                    "text": body,
                }
            )
    return units


def covered(position, hits: list[dict]) -> bool:
    """位置是否被 hits 裡同一份文件的單位完整覆蓋（單位之間不重疊）。"""
    total = 0
    for unit in hits:
        if unit["doc"] != position.doc:
            continue
        total += max(
            0, min(unit["end"], position.end) - max(unit["start"], position.start)
        )
    return total >= position.end - position.start


def question_hit(question, hits: list[dict]) -> bool:
    return all(
        any(covered(position, hits) for position in passage.positions)
        for passage in question.evidence
    )


def run(units: list[dict], questions, queries: dict[str, str], stemmer, method: str):
    """回傳 {題目 id: {"matched": [...], "hit": {k: bool}}}。"""
    corpus_tokens = bm25s.tokenize(
        [u["text"] for u in units],
        stemmer=stemmer,
        return_ids=False,
        show_progress=False,
    )
    vocab = {token for doc in corpus_tokens for token in doc}
    retriever = bm25s.BM25(method=method)
    retriever.index(corpus_tokens, show_progress=False)
    out = {}
    for q in questions:
        tokens = bm25s.tokenize(
            queries[q.id], stemmer=stemmer, return_ids=False, show_progress=False
        )[0]
        matched = [t for t in dict.fromkeys(tokens) if t in vocab]
        hit = dict.fromkeys(KS, False)
        if matched:
            ids, scores = retriever.retrieve([matched], k=max(KS), show_progress=False)
            ranked = [units[i] for i, s in zip(ids[0], scores[0], strict=True) if s > 0]
            hit = {k: question_hit(q, ranked[:k]) for k in KS}
        out[q.id] = {
            "tokens": len(dict.fromkeys(tokens)),
            "matched": matched,
            "hit": hit,
        }
    return out


def main() -> None:
    dataset = load_dataset(ROOT / "eval" / "dataset" / "w40k.toml")
    questions = [
        q for q in dataset.select() if q.evidence
    ]  # 不可回答題沒有必要段落，不算
    all_units = load_units()
    primary_units = [u for u in all_units if u["role"] == "primary"]
    query_sets = {
        "clear": {q.id: q.question_clear for q in questions},
        "vague": {q.id: q.question_vague for q in questions},
        "en_draft": {q.id: EN_DRAFT[q.id] for q in questions},
    }
    stemmers = {"none": None, "snowball-en": Stemmer.Stemmer("english")}
    scopes = {"all": all_units, "primary": primary_units}

    print(
        f"評測集 {dataset.meta.version}（{dataset.file_sha256[:12]}），dev 有必要段落的題數 {len(questions)}"
    )
    print(f"檢索單位：全部 {len(all_units)}，只含 primary {len(primary_units)}")
    print(f"bm25s {bm25s.__version__}，k1=1.5、b=0.75（預設值）\n")

    results = {}
    print(
        "| 範圍 | stemmer | 變體 | 題目 | 平均對得上的詞數 | 0 個詞的題數 | hit@1 | hit@3 | hit@5 | hit@10 |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for scope_name, units in scopes.items():
        for stem_name, stemmer in stemmers.items():
            for method in METHODS:
                # 變體只在「全部、不做 stemming」下全跑；其他組合只跑 lucene，避免表太長
                if method != "lucene" and (scope_name, stem_name) != ("all", "none"):
                    continue
                for set_name, queries in query_sets.items():
                    res = run(units, questions, queries, stemmer, method)
                    results[f"{scope_name}/{stem_name}/{method}/{set_name}"] = res
                    n = len(questions)
                    mean_matched = sum(len(r["matched"]) for r in res.values()) / n
                    zero = sum(1 for r in res.values() if not r["matched"])
                    hits = [sum(r["hit"][k] for r in res.values()) for k in KS]
                    print(
                        f"| {scope_name} | {stem_name} | {method} | {set_name} | {mean_matched:.1f} | {zero} | "
                        + " | ".join(f"{h}/{n}" for h in hits)
                        + " |"
                    )

    print("\n逐題（全部、不做 stemming、lucene）：對得上的詞數／hit@10")
    print("| 題目 | clear | vague | en_draft | clear 對得上的詞 |")
    print("|---|---|---|---|---|")
    base = {s: results[f"all/none/lucene/{s}"] for s in query_sets}
    for q in questions:
        cells = []
        for s in query_sets:
            r = base[s][q.id]
            cells.append(f"{len(r['matched'])}／{'中' if r['hit'][10] else '—'}")
        print(
            f"| {q.id} | {' | '.join(cells)} | {' '.join(base['clear'][q.id]['matched'])} |"
        )

    out_path = ROOT / "data" / "t21" / "probe_results.json"  # data/ 不進版控
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"\n逐題結果寫到 {out_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
