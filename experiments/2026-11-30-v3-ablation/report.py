"""T39a：把 data/runs/v3/ 的 score、compare 輸出與追蹤紀錄整理成 README 用的 Markdown。

在 repo 根目錄執行（要切四組 chunk，需要 bge-m3 的 tokenizer；要查 pgvector 的版次統計）：

    PYTHONPATH=. uv run --group model python experiments/2026-11-30-v3-ablation/report.py \\
        --rerun temp/t39a/s1-bm25.json > /tmp/t39a-report.md

- 只讀評測集的位置、語料設定、score／compare 的輸出、建索引的統計與追蹤紀錄；輸出只有 ID、位置、
  數字與雜湊，不含題目、答案或語料原文。
- 只做描述：不套用 T32 第 5.5 節的判定規則，不對照第 9 節的預測。
- 設定的代號、檔名與參數照 experiments/2026-11-26-v3/README.md 第 3 節與同目錄的 run.sh；
  這裡會檢查每份輸出的 retriever 與參數和 run.sh 寫的相同。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
import statistics
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.harness import Cutoff, Retrieved, load_dataset, score_cutoff  # noqa: E402
from eval.harness.evaluate import VARIANTS as VARIANT_ATTRS  # noqa: E402
from eval.harness.evaluate import to_required  # noqa: E402
from rules_lawyer.retrieval import (  # noqa: E402
    BM25Config,
    RerankerConfig,
)
from scripts import experiment_retrievers as er  # noqa: E402

DATASET = ROOT / "eval" / "dataset" / "w40k.toml"
RUNS = Path("data/runs/v3")
S1_INDEX_REPORT = Path("data/runs/v1v2/index/chunks_s1_256.json")
HERE = Path(__file__).resolve().parent

R = "scripts.experiment_retrievers"
H = {"lexical": "bm25", "rrf_k": 60, "depth": 100}
VF = {"version_filter": True}
# 代號 →（檔名、進入點、--retriever-params），與 run.sh 相同
SETTINGS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "C1": ("c1-dense", "dense", {"chunker": "s1"}),
    "C2": ("c2-hybrid", "hybrid", {"chunker": "s1", **H}),
    "C3": (
        "c3-dense-rr",
        "rerank",
        {"chunker": "s1", "upstream": "dense", "candidates": 100},
    ),
    "C4": ("c4-dense-vf", "dense", {"chunker": "s1", **VF}),
    "C5": (
        "c5-hybrid-rr",
        "rerank",
        {"chunker": "s1", "upstream": "hybrid", **H, "candidates": 100},
    ),
    "C6": ("c6-hybrid-vf", "hybrid", {"chunker": "s1", **H, **VF}),
    "C7": (
        "c7-dense-rr-vf",
        "rerank",
        {"chunker": "s1", "upstream": "dense", "candidates": 100, **VF},
    ),
    "C8": (
        "c8-hybrid-rr-vf",
        "rerank",
        {"chunker": "s1", "upstream": "hybrid", **H, "candidates": 100, **VF},
    ),
    "A1": (
        "a1-noprefix",
        "rerank",
        {"chunker": "s1_noprefix", "upstream": "hybrid", **H, "candidates": 100, **VF},
    ),
    "A2": (
        "a2-noheading",
        "rerank",
        {
            "chunker": "s1_noheading",
            "upstream": "hybrid",
            **H,
            "candidates": 100,
            **VF,
        },
    ),
    "A3": (
        "a3-merge",
        "rerank",
        {"chunker": "s1_merge", "upstream": "hybrid", **H, "candidates": 100, **VF},
    ),
    "A4": (
        "a4-sparse-leg",
        "rerank",
        {
            "chunker": "s1",
            "upstream": "hybrid",
            **H,
            "lexical": "sparse",
            "candidates": 100,
            **VF,
        },
    ),
    "B1": ("b1-noprefix-norr", "hybrid", {"chunker": "s1_noprefix", **H, **VF}),
    "B2": ("b2-noheading-norr", "hybrid", {"chunker": "s1_noheading", **H, **VF}),
    "B3": ("b3-merge-norr", "hybrid", {"chunker": "s1_merge", **H, **VF}),
    "B4": (
        "b4-sparse-leg-norr",
        "hybrid",
        {"chunker": "s1", **H, "lexical": "sparse", **VF},
    ),
    "R0": ("s1-bm25", "bm25", {"chunker": "s1"}),
}
# T32 3.1～3.3 的名稱與內容
DESCRIPTION = {
    "C1": "`dense`（基準）：hybrid 關、rerank 關、過濾關",
    "C2": "`hybrid`：hybrid 開",
    "C3": "`dense-rr`：rerank 開",
    "C4": "`dense-vf`：版本過濾開",
    "C5": "`hybrid-rr`：hybrid 開、rerank 開",
    "C6": "`hybrid-vf`：hybrid 開、過濾開",
    "C7": "`dense-rr-vf`：rerank 開、過濾開",
    "C8": "`hybrid-rr-vf`（全開）",
    "A1": "`noprefix`：C8 但 chunk 不加文件層的前綴",
    "A2": "`noheading`：C8 但接續的塊不重複標題行",
    "A3": "`merge`：C8 但合併 datasheet 的相鄰小區段",
    "A4": "`sparse-leg`：C8 但詞彙那一路用 bge-m3 sparse",
    "B1": "C6 但不加前綴（A1 關 rerank）",
    "B2": "C6 但不重複標題行（A2 關 rerank）",
    "B3": "C6 但合併 datasheet 小區段（A3 關 rerank）",
    "B4": "C6 但詞彙那一路用 sparse（A4 關 rerank）",
    "R0": "`s1-bm25`：v1 的 BM25（參考列）",
}
PAIRS = [
    ("C2", "C1", "基準加 hybrid"),
    ("C3", "C1", "基準加 rerank"),
    ("C4", "C1", "基準加版本過濾"),
    ("C8", "C7", "全開裡的 hybrid"),
    ("C8", "C6", "全開裡的 rerank"),
    ("C8", "C5", "全開裡的版本過濾"),
    ("C8", "C1", "全開對基準"),
    ("C5", "C3", "hybrid（rerank 開、過濾關）"),
    ("C6", "C4", "hybrid（rerank 關、過濾開）"),
    ("C5", "C2", "rerank（hybrid 開、過濾關）"),
    ("C7", "C4", "rerank（hybrid 關、過濾開）"),
    ("C6", "C2", "版本過濾（hybrid 開、rerank 關）"),
    ("C7", "C3", "版本過濾（hybrid 關、rerank 開）"),
    ("A1", "C8", "不加前綴"),
    ("A2", "C8", "不重複標題行"),
    ("A3", "C8", "合併 datasheet 的相鄰小區段"),
    ("A4", "C8", "詞彙那一路用 sparse"),
    ("B1", "C6", "同 14，rerank 關閉"),
    ("B2", "C6", "同 15，rerank 關閉"),
    ("B3", "C6", "同 16，rerank 關閉"),
    ("B4", "C6", "同 17，rerank 關閉"),
    ("C1", "R0", "dense 對 BM25"),
]
# 實作檢查 2：rerank 開與關的四對
RERANK_PAIRS = [("C1", "C3"), ("C2", "C5"), ("C4", "C7"), ("C6", "C8")]
CHUNKERS = ["s1", "s1_noprefix", "s1_noheading", "s1_merge"]
CUTOFFS = ["tokens=512", "tokens=1024", "tokens=2048", "k=1", "k=3", "k=5", "k=10"]
VARIANTS = ["clear", "vague"]
THRESHOLDS = ["1.0", "0.5"]
MAIN = "tokens=1024"
PACKAGES = [
    "torch",
    "transformers",
    "FlagEmbedding",
    "bm25s",
    "numpy",
    "psycopg",
]
MODELS = ["BAAI/bge-m3", "BAAI/bge-reranker-v2-m3"]


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def nearest_rank(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def fmt_ids(ids: list[str]) -> str:
    return "、".join(ids) if ids else "無"


def load_old_evidence() -> Any:
    """T32 的 old_evidence.py（語料設定的 role 查表），不複製一份。"""
    path = ROOT / "experiments" / "2026-11-26-v3" / "old_evidence.py"
    spec = importlib.util.spec_from_file_location("t32_old_evidence", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source_of(doc: str) -> str:
    if doc.startswith("gw:core-rules:11th"):
        return "11th Core Rules"
    if doc.startswith("gw:core-rules:10th"):
        return "10th Core Rules"
    if doc.startswith("gw:rules-updates"):
        return "Rules Updates"
    if doc.startswith("wahapedia:11th:"):
        return "11th datasheet"
    if doc.startswith("wahapedia:10th:"):
        return "10th datasheet"
    return "其他"


def retrieved(results: list[dict[str, Any]]) -> list[Retrieved]:
    return [
        Retrieved(
            rank=r["rank"],
            doc=r["doc"],
            spans=tuple((int(s), int(e)) for s, e in r["spans"]),
            tokens=r["tokens"],
        )
        for r in results
    ]


def chunk_keys(results: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(r["doc"], tuple(tuple(s) for s in r["spans"])) for r in results]


def package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "未安裝"


def model_revision(name: str) -> str:
    """Hugging Face 快取裡這個模型的 snapshot（refs/main 的 commit）。"""
    cache = Path.home() / ".cache" / "huggingface" / "hub"
    ref = cache / f"models--{name.replace('/', '--')}" / "refs" / "main"
    return ref.read_text().strip() if ref.exists() else "不明"


def gpu_info() -> str:
    try:
        out = subprocess.run(
            [
                "/usr/lib/wsl/lib/nvidia-smi",
                "--query-gpu=name,driver_version",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        return out
    except OSError, subprocess.CalledProcessError:
        return "不明"


def main() -> None:
    global RUNS, S1_INDEX_REPORT
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--rerun",
        type=Path,
        help="R0 重跑的輸出（AC2 的 temp/t39a/s1-bm25.json），和存檔逐位元組比對",
    )
    parser.add_argument(
        "--runs",
        type=Path,
        default=RUNS,
        help="score、compare 輸出與追蹤紀錄的目錄（預設 data/runs/v3；換評測集版本重跑時指到新的目錄）",
    )
    parser.add_argument(
        "--index-dir",
        type=Path,
        help="A1、A2、A3 建索引統計的目錄（預設 <runs>/index；重跑沒有重建索引時指回原本的目錄）",
    )
    parser.add_argument(
        "--s1-index-report",
        type=Path,
        default=S1_INDEX_REPORT,
        help="S1 建索引統計的檔案（預設 data/runs/v1v2/index/chunks_s1_256.json）",
    )
    args = parser.parse_args()
    RUNS = args.runs
    S1_INDEX_REPORT = args.s1_index_report
    index_dir = args.index_dir or RUNS / "index"

    dataset = load_dataset(DATASET)
    questions = [q for q in dataset.select(split="dev") if q.evidence]
    qids = [q.id for q in questions]
    n_passages = sum(len(q.evidence) for q in questions)
    required = {q.id: tuple(to_required(p) for p in q.evidence) for q in questions}
    query_of = {
        (q.id, v): getattr(q, VARIANT_ATTRS[v])
        for q in questions
        for v in VARIANTS
        if getattr(q, VARIANT_ATTRS[v])
    }
    sha_to_qv = {er.query_sha256(text): key for key, text in query_of.items()}
    assert len(sha_to_qv) == len(query_of), "兩個查詢的雜湊相同"

    runs = {
        code: load_json(RUNS / f"{name}.json")
        for code, (name, _, _) in SETTINGS.items()
    }
    for code, (_name, entry, params) in SETTINGS.items():
        cfg = runs[code]["config"]
        assert cfg["retriever"] == f"{R}:{entry}", code
        assert cfg["retriever_params"] == params, (code, cfg["retriever_params"])
        assert runs[code]["dataset"]["split"] == "dev", code
    shas = {r["dataset"]["sha256"] for r in runs.values()}
    assert shas == {dataset.file_sha256}, shas

    old_ev = load_old_evidence()
    role_table = old_ev.roles()
    roles: dict[str, str] = {}

    def role(doc: str) -> str:
        if doc not in roles:
            roles[doc] = old_ev.role_of(doc, role_table)[1]
        return roles[doc]

    def qrec(code: str, qid: str) -> dict[str, Any]:
        return next(x for x in runs[code]["questions"] if x["id"] == qid)

    def var(code: str, qid: str, variant: str) -> dict[str, Any] | None:
        v = qrec(code, qid).get("variants", {}).get(variant)
        return v if v and v.get("scored") else None

    def found_list(
        code: str, qid: str, variant: str = "clear", cutoff: str = MAIN, th: str = "1.0"
    ) -> list[bool]:
        v = var(code, qid, variant)
        return [p["found"][th] for p in v["scores"][cutoff]["passages"]]

    def hit(
        code: str, qid: str, variant: str = "clear", cutoff: str = MAIN, th: str = "1.0"
    ) -> bool:
        v = var(code, qid, variant)
        return v["scores"][cutoff]["hit"][th]

    def upper(code: str, qid: str, variant: str) -> Any:
        v = var(code, qid, variant)
        return score_cutoff(
            retrieved(v["results"]),
            required[qid],
            Cutoff(k=max(1, len(v["results"]))),
            thresholds=(1.0, 0.5),
        )

    out: list[str] = []
    w = out.append

    # ================================================================ 5. 版本與重現資訊
    w("## 5. 評測集、文字層、chunk 與參數\n")
    w(
        f"- 評測集：`{DATASET.relative_to(ROOT)}` {dataset.meta.version}，sha256 `{dataset.file_sha256}`；17 份輸出的 `dataset.sha256` 都是這個值，`dataset.split` 都是 `dev`"
    )
    w(
        f"- dev 可計分 {len(questions)} 題、必要段落 {n_passages} 個；清楚版 {sum(1 for q in qids if (q, 'clear') in query_of)} 題、模糊版 {sum(1 for q in qids if (q, 'vague') in query_of)} 題有查詢"
    )
    w(f"- 文字層的總雜湊：`{er.text_layers_digest()}`\n")

    # ---- chunk 集合
    w("### 5.1 chunk 集合（T32 第 7 節第 12 項）\n")
    chunk_sets = {c: er.chunk_set(c, 256) for c in CHUNKERS}
    index_reports = {"s1": load_json(S1_INDEX_REPORT)}
    for c in CHUNKERS[1:]:
        index_reports[c] = load_json(index_dir / f"chunks_{c}_256.json")
    w(
        "| chunk 集合 | 用在 | chunk 數 | 平均 | 中位數 | p90 | 最大 | 超過上限 | embedding 被截斷 | chunk 集合的雜湊 | pgvector 表 |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    used_in = {
        "s1": "C1～C8、A4、B4、R0",
        "s1_noprefix": "A1、B1",
        "s1_noheading": "A2、B2",
        "s1_merge": "A3、B3",
    }
    for c, cs in chunk_sets.items():
        rep = index_reports[c]
        assert rep["chunk_set_sha256"] == cs.sha256, c
        assert rep["chunks"] == len(cs.chunks), c
        tokens = [ch.tokens for ch in cs.chunks]
        w(
            f"| {c} | {used_in[c]} | {len(tokens):,} | {statistics.mean(tokens):.2f} | {statistics.median(tokens):g} "
            f"| {nearest_rank(tokens, 0.9):g} | {max(tokens)} | {cs.over_limit} | {rep['truncated']} | `{cs.sha256}` | `{rep['table']}` |"
        )
    w("")
    w(
        "和 S1 相比，文字或範圍不同的 chunk（以文件 ID、`start`、`end`、`text` 四項比對）：\n"
    )
    w(
        "| chunk 集合 | 不在 S1 裡的 chunk | S1 裡不在這一組的 chunk | 範圍與 S1 相同、只有文字不同 | 其中 `part` ≥ 2 的 |"
    )
    w("|---|---|---|---|---|")
    s1_full = {(c.doc, c.start, c.end, c.text) for c in chunk_sets["s1"].chunks}
    s1_span = {(c.doc, c.start, c.end): c for c in chunk_sets["s1"].chunks}
    for c in CHUNKERS[1:]:
        cs = chunk_sets[c]
        full = {(x.doc, x.start, x.end, x.text) for x in cs.chunks}
        new = [x for x in cs.chunks if (x.doc, x.start, x.end, x.text) not in s1_full]
        same_span = [x for x in new if (x.doc, x.start, x.end) in s1_span]
        cont = sum(1 for x in same_span if x.part is not None and x.part >= 2)
        w(
            f"| {c} | {len(new):,} | {len(s1_full - full):,} | {len(same_span):,} | {cont:,} |"
        )
    w("")

    # ---- 版本過濾留下的文件
    w("### 5.2 版本過濾留下的文件數\n")
    edition_of = er.edition_of()
    current = er.current_edition()
    by_edition = Counter(edition_of.values())
    primary_docs = {d for d in edition_of if role(d) == "primary"}
    current_docs = {d for d, e in edition_of.items() if e == current}
    w(
        f"- 規則：只留 `edition` 等於現行版 `{current}`（`corpora/w40k/corpus.toml` 的 `[corpus] current_edition`）的文件切出來的 chunk，每一路在取前 100 筆之前過濾（T36）。"
    )
    w(
        f"- 文字層 {len(edition_of):,} 份文件："
        + "、".join(f"{e} {n:,} 份" for e, n in sorted(by_edition.items()))
        + f"；留下 {len(current_docs):,} 份，排除 {len(edition_of) - len(current_docs):,} 份。"
    )
    w(
        f'- 和 T32 2.4 的 `role = "primary"` 留下的文件集合{"相同" if primary_docs == current_docs else "**不同**"}（primary {len(primary_docs):,} 份）。'
    )
    w(
        "- BM25 用同一份對照表（`er.edition_of()`），IDF 與平均長度仍來自完整的 3,228 份文件。"
    )
    w("- pgvector 表的 `edition` 欄位（`PgVectorIndex.editions()`）：\n")
    w("| 表 | 版次 | 文件數 | chunk 數 |")
    w("|---|---|---|---|")
    for c in CHUNKERS:
        index = er.open_index(er.table_name(c, 256))
        for edition, stats in sorted(
            index.editions().items(), key=lambda kv: str(kv[0])
        ):
            w(
                f"| `{index.name}` | {edition} | {stats['docs']:,} | {stats['chunks']:,} |"
            )
    w("")

    # ---- 每個設定的參數
    w("### 5.3 每個設定實際用的參數\n")
    w("`--retriever-params` 原樣列出；沒列出的照進入點的預設值（見表下）。\n")
    w("| 代號 | 進入點 | `--retriever-params` | config_hash |")
    w("|---|---|---|---|")
    for code, (_name, entry, params) in SETTINGS.items():
        w(
            f"| {code} | `{entry}` | `{json.dumps(params, ensure_ascii=False)}` | `{runs[code]['config_hash']}` |"
        )
    w("")
    rcfg = RerankerConfig()
    bcfg = BM25Config()
    w("共用的設定：\n")
    w(
        f"- 每一路回傳 {er.TOP_K} 筆（`TOP_K`）。BM25：`BM25Config()` 預設值（{bcfg}）。dense／sparse：`{er.EMBEDDING.model_name}`，`max_length` {er.EMBEDDING.max_length}、batch {er.EMBEDDING.batch_size}、fp16 {er.EMBEDDING.use_fp16}，pgvector 精確搜尋。"
    )
    w(
        f"- hybrid（T34 `HybridRetriever`）：RRF 的 k {er.V3_RRF_K}、兩路各取 {er.V3_DEPTH} 筆、融合後留 {er.TOP_K} 筆、同分時向量那一路優先。sparse 那一路只回傳分數大於 0 的。"
    )
    w(
        f"- rerank（T35 `RerankRetriever` + `BgeReranker`）：`{rcfg.model_name}`，fp16 {rcfg.use_fp16}，`max_length` {rcfg.max_length}、batch {rcfg.batch_size}；候選 {er.V3_CANDIDATES} 筆（上一步的全部），輸出全部候選，同分維持上游順序；打分的文字是 chunk 的 `text`（前綴加範圍內的原文）。"
    )
    w("- 版本過濾：見 5.2。")
    w(
        "- harness：`score` 的預設值，查詢版本 clear、vague；前 k 名 1、3、5、10；token 預算 512、1024、2048；門檻 1.0、0.5。\n"
    )

    w("### 5.4 套件、模型與環境\n")
    w("| 項目 | 版本 |")
    w("|---|---|")
    w(f"| Python | {platform.python_version()} |")
    for p in PACKAGES:
        w(f"| {p} | {package_version(p)} |")
    for m in MODELS:
        w(f"| {m}（Hugging Face snapshot） | `{model_revision(m)}` |")
    conn = er.open_index(er.table_name("s1", 256)).conn
    with conn.cursor() as cur:
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ext = cur.fetchone()
        cur.execute("SHOW server_version")
        pg = cur.fetchone()
    conn.commit()
    w(
        f"| pgvector extension | {ext[0] if ext else '不明'}（PostgreSQL {pg[0] if pg else '不明'}） |"
    )
    w(f"| GPU（名稱、驅動） | {gpu_info()} |")
    w("")

    # ================================================================ 6. 結果表
    w("## 6. 結果表（T32 第 7 節第 1 項）\n")
    w(
        "每格是「命中題數（recall）」。主要指標是預算 1024、門檻 1.0、清楚版那一欄（T32 5.1）。\n"
    )
    w("| 代號 | 設定 | config_hash | 輸出檔 |")
    w("|---|---|---|---|")
    for code, (name, _, _) in SETTINGS.items():
        w(
            f"| {code} | {DESCRIPTION[code]} | `{runs[code]['config_hash']}` | `{RUNS / (name + '.json')}` |"
        )
    w("")
    for variant in VARIANTS:
        for th in THRESHOLDS:
            n = runs["C1"]["summary"]["variants"][variant]["n"]
            w(f"### {variant}，門檻 {th}（n = {n}）\n")
            w("| 代號 | " + " | ".join(CUTOFFS) + " |")
            w("|---|" + "---|" * len(CUTOFFS))
            for code, run in runs.items():
                m = run["summary"]["variants"][variant]["metrics"]
                cells = [
                    f"{m[c][th]['hits']}（{m[c][th]['recall']:.3f}）" for c in CUTOFFS
                ]
                w(f"| {code} | " + " | ".join(cells) + " |")
            w("")

    # ================================================================ 7. 配對比較
    w("## 7. 配對比較（T32 第 6 節，第 7 節第 2 項）\n")
    w(
        "預算 1024、門檻 1.0、清楚版。A 是有那個環節（或改動）的一方。第 1 到 6 組是 T32 5.5 的主要比較。\n"
    )
    w(
        "| # | A 對 B | 量什麼 | 勝 | 負 | 平（都命中） | 平（都未命中） | exact McNemar p | 勝的題目 | 負的題目 | 都命中的題目 | 都未命中的題目 |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|---|---|")
    compares: dict[tuple[str, str], dict[str, Any]] = {}
    for i, (a, b, label) in enumerate(PAIRS, start=1):
        path = RUNS / "compare" / f"{SETTINGS[a][0]}_vs_{SETTINGS[b][0]}.json"
        cmp = load_json(path)
        assert cmp["cutoff"] == {"token_budget": 1024} and cmp["threshold"] == "1.0"
        assert cmp["variant"] == "clear" and cmp["n"] == len(qids)
        assert cmp["a"]["config_hash"] == runs[a]["config_hash"]
        assert cmp["b"]["config_hash"] == runs[b]["config_hash"]
        compares[(a, b)] = cmp
        ids = cmp["ids"]
        w(
            f"| {i} | {a} 對 {b} | {label} | {cmp['wins']} | {cmp['losses']} | {len(ids['ties_both_hit'])} | "
            f"{len(ids['ties_both_miss'])} | {cmp['mcnemar_exact_p']:.4g} | {fmt_ids(ids['wins'])} | "
            f"{fmt_ids(ids['losses'])} | {fmt_ids(ids['ties_both_hit'])} | {fmt_ids(ids['ties_both_miss'])} |"
        )
    w("")
    w(f"比較檔在 `{RUNS}/compare/<A 的檔名>_vs_<B 的檔名>.json`。\n")

    # ================================================================ 8. 段落層級
    w("## 8. 段落層級與題目分組（T32 第 7 節第 3、4 項）\n")
    passages = [
        (q.id, i, p.primary.doc) for q in questions for i, p in enumerate(q.evidence)
    ]
    src = {(qid, i): source_of(doc) for qid, i, doc in passages}
    labels = sorted(set(src.values()))
    w(f"### 8.1 預算 1024 內找到的必要段落（門檻 1.0，共 {n_passages} 個）\n")
    w(
        "| 代號 | 清楚版 | 模糊版 | "
        + " | ".join(
            f"清楚版：{s}（n = {sum(1 for v in src.values() if v == s)}）"
            for s in labels
        )
        + " |"
    )
    w("|---|---|---|" + "---|" * len(labels))
    for code in SETTINGS:
        tot = {}
        for variant in VARIANTS:
            tot[variant] = sum(
                sum(found_list(code, qid, variant))
                for qid in qids
                if var(code, qid, variant)
            )
        cells = []
        for s in labels:
            keys = [k for k, v in src.items() if v == s]
            f = sum(found_list(code, qid)[i] for qid, i in keys)
            cells.append(f"{f}（{f / len(keys):.3f}）")
        w(
            f"| {code} | {tot['clear']}（{tot['clear'] / n_passages:.3f}） | {tot['vague']} | "
            + " | ".join(cells)
            + " |"
        )
    w("")
    w("模糊版的分母是有模糊版查詢的題目的必要段落數。\n")

    groups = {"1 個": [], "2 個": [], "3 個以上": []}
    for q in questions:
        n = len(q.evidence)
        groups["1 個" if n == 1 else "2 個" if n == 2 else "3 個以上"].append(q.id)
    w("### 8.2 依必要段落數分組的命中題數（預算 1024、門檻 1.0）\n")
    w(
        "| 代號 | "
        + " | ".join(f"清楚版 {g}（n = {len(ids)}）" for g, ids in groups.items())
        + " | "
        + " | ".join(f"模糊版 {g}" for g in groups)
        + " |"
    )
    w("|---|" + "---|" * (2 * len(groups)))
    for code in SETTINGS:
        cells = []
        for variant in VARIANTS:
            for ids in groups.values():
                cells.append(
                    str(
                        sum(hit(code, q, variant) for q in ids if var(code, q, variant))
                    )
                )
        w(f"| {code} | " + " | ".join(cells) + " |")
    w("")
    w(
        "各組的題目："
        + "；".join(f"{g}：{fmt_ids(ids)}" for g, ids in groups.items())
        + "\n"
    )

    # ================================================================ 9. 逐題總表
    w("## 9. 逐題總表（T32 第 7 節第 5 項）\n")
    w(
        "預算 1024、門檻 1.0、清楚版。每格是「找到的必要段落數／必要段落數」，命中的加 ✓。\n"
    )
    for title, codes in (
        (
            "9.1 全組合（C1～C8）與 R0",
            ["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "R0"],
        ),
        (
            "9.2 消融表與補充列（A、B 列，附 C8、C6 對照）",
            ["C8", "A1", "A2", "A3", "A4", "C6", "B1", "B2", "B3", "B4"],
        ),
    ):
        w(f"### {title}\n")
        w("| 題目 | 必要段落數 | " + " | ".join(codes) + " |")
        w("|---|---|" + "---|" * len(codes))
        for qid in qids:
            cells = []
            for code in codes:
                fl = found_list(code, qid)
                cells.append(f"{sum(fl)}/{len(fl)}{' ✓' if hit(code, qid) else ''}")
            w(f"| {qid} | {len(required[qid])} | " + " | ".join(cells) + " |")
        hits = [str(sum(hit(code, q) for q in qids)) for code in codes]
        w("| 命中題數 | | " + " | ".join(hits) + " |")
        w("")

    # ================================================================ 10. 候選上限
    w("## 10. 候選上限（T32 第 7 節第 6 項）\n")
    w(
        "回傳的全部結果（不限預算，最多 100 筆）裡找到的必要段落數與命中題數，門檻 1.0。\n"
    )
    w(
        "| 代號 | 清楚版：找到的段落 | 清楚版：命中題數 | 模糊版：找到的段落 | 模糊版：命中題數 |"
    )
    w("|---|---|---|---|---|")
    uppers: dict[tuple[str, str, str], Any] = {}
    for code in SETTINGS:
        cells = []
        for variant in VARIANTS:
            f = h = 0
            for qid in qids:
                if not var(code, qid, variant):
                    continue
                u = upper(code, qid, variant)
                uppers[(code, qid, variant)] = u
                f += sum(p.found[1.0] for p in u.passages)
                h += u.hit[1.0]
            cells += [str(f), str(h)]
        w(f"| {code} | " + " | ".join(cells) + " |")
    w("")

    # ================================================================ 11. 版本干擾
    w("## 11. 版本干擾（T32 5.3，第 7 節第 7 項）\n")
    w("### 11.1 harness 的 `old`：受干擾的題數與找到的舊版段落數\n")
    w(
        "每格是「受干擾的題數／有舊版段落的題數；找到的舊版段落／舊版段落數」，門檻 1.0。\n"
    )
    for variant in VARIANTS:
        w(f"#### {variant}\n")
        w("| 代號 | " + " | ".join(CUTOFFS) + " |")
        w("|---|" + "---|" * len(CUTOFFS))
        for code, run in runs.items():
            m = run["summary"]["variants"][variant]["metrics"]
            cells = []
            for c in CUTOFFS:
                old = m[c]["1.0"]["old"]
                cells.append(
                    f"{old['interfered']}/{old['questions']}；{old['old_passages_found']}/{old['old_passages']}"
                )
            w(f"| {code} | " + " | ".join(cells) + " |")
        w("")

    w("### 11.2 預算 1024 內舊版 chunk 的 token 占比\n")
    w(
        '每題預算 1024 內的 chunk 裡，來自 `role = "distractor"` 文件的 token 數除以預算內全部 chunk 的 token 數。\n'
    )
    w(
        "| 代號 | 清楚版：平均 | 中位數 | 最大 | 至少有一塊的題數 | 模糊版：平均 | 中位數 | 最大 | 至少有一塊的題數 |"
    )
    w("|---|---|---|---|---|---|---|---|---|")
    for code in SETTINGS:
        cells = []
        for variant in VARIANTS:
            shares, with_any = [], 0
            for qid in qids:
                v = var(code, qid, variant)
                if not v:
                    continue
                ranks = set(v["scores"][MAIN]["included_ranks"])
                inc = [r for r in v["results"] if r["rank"] in ranks]
                total = sum(r["tokens"] for r in inc)
                old_t = sum(r["tokens"] for r in inc if role(r["doc"]) == "distractor")
                shares.append(old_t / total if total else 0.0)
                with_any += any(role(r["doc"]) == "distractor" for r in inc)
            cells += [
                f"{statistics.mean(shares):.3f}",
                f"{statistics.median(shares):.3f}",
                f"{max(shares):.3f}",
                str(with_any),
            ]
        w(f"| {code} | " + " | ".join(cells) + " |")
    w("")

    w("### 11.3 過濾開與關的配對比較\n")
    w(
        "第 7 節裡只差版本過濾的四組，加上段落層級（預算 1024、門檻 1.0、清楚版）找到的必要段落數。\n"
    )
    w(
        "| A 對 B | 勝 | 負 | A 找到的段落 | B 找到的段落 | 只有 A 找到的段落 | 只有 B 找到的段落 |"
    )
    w("|---|---|---|---|---|---|---|")
    for a, b in [("C4", "C1"), ("C8", "C5"), ("C6", "C2"), ("C7", "C3")]:
        cmp = compares[(a, b)]
        fa = {(q, i) for q in qids for i, f in enumerate(found_list(a, q)) if f}
        fb = {(q, i) for q in qids for i, f in enumerate(found_list(b, q)) if f}

        def ps(keys: set[tuple[str, int]]) -> str:
            return "、".join(f"{q}#{i}" for q, i in sorted(keys)) or "無"

        w(
            f"| {a} 對 {b} | {cmp['wins']} | {cmp['losses']} | {len(fa)} | {len(fb)} | {ps(fa - fb)} | {ps(fb - fa)} |"
        )
    w("")
    w("段落寫成「題目 ID#段落序號」，序號從 0 起算，依評測集裡 `evidence` 的順序。\n")

    # ================================================================ 12. 預算內塊數、回傳量
    w("## 12. 預算內的塊數與回傳量（T32 第 7 節第 8、9 項）\n")
    w(
        "| 代號 | 預算 1024 內的塊數（清楚版：最小／中位數／最大） | （模糊版） | 回傳 token 總數不足 2048 的題數（清楚版／模糊版） | 回傳筆數的最小值（清楚版／模糊版） |"
    )
    w("|---|---|---|---|---|")
    for code in SETTINGS:
        blocks, short, mins = [], [], []
        for variant in VARIANTS:
            counts, totals, ns = [], [], []
            for qid in qids:
                v = var(code, qid, variant)
                if not v:
                    continue
                counts.append(len(v["scores"][MAIN]["included_ranks"]))
                totals.append(sum(r["tokens"] for r in v["results"]))
                ns.append(len(v["results"]))
            blocks.append(
                f"{min(counts)}／{statistics.median(counts):g}／{max(counts)}"
            )
            short.append(str(sum(1 for t in totals if t < 2048)))
            mins.append(str(min(ns)))
        w(
            f"| {code} | {blocks[0]} | {blocks[1]} | {'／'.join(short)} | {'／'.join(mins)} |"
        )
    w("")

    # ================================================================ 13. hybrid 的兩路來源、rerank 的截斷與耗時
    traces: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
    for code, (name, entry, _) in SETTINGS.items():
        path = RUNS / "trace" / f"{name}.jsonl"
        if entry not in ("hybrid", "rerank"):
            continue
        recs = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]
        assert len(recs) == len(query_of), (code, len(recs))
        by_q: dict[tuple[str, str], dict[str, Any]] = {}
        for i, rec in enumerate(recs):
            key = sha_to_qv[rec["query_sha256"]]
            rec["_order"] = i
            by_q[key] = rec
        traces[code] = by_q

    w("## 13. hybrid 的兩路來源（T32 第 7 節第 10 項）\n")
    w(
        "hybrid 開啟的設定：融合後的前 100 筆與預算 1024 內的 chunk，各有多少來自兩路都有、只有向量、只有詞彙。每格是各題的中位數（清楚版／模糊版）。rerank 開啟的設定，前 100 筆是 rerank 的候選（與融合後的前 100 筆是同一批）。\n"
    )
    w(
        "| 代號 | 詞彙那一路 | 前 100 筆：兩路都有 | 只有向量 | 只有詞彙 | 預算 1024 內：兩路都有 | 只有向量 | 只有詞彙 |"
    )
    w("|---|---|---|---|---|---|---|---|")
    for code, (_, entry, params) in SETTINGS.items():
        if entry == "hybrid" or params.get("upstream") == "hybrid":
            cols: dict[str, list[str]] = {
                k: [] for k in ("ab", "v", "l", "ib", "iv", "il")
            }
            for variant in VARIANTS:
                vals: dict[str, list[int]] = {k: [] for k in cols}
                for qid in qids:
                    v = var(code, qid, variant)
                    if not v:
                        continue
                    routes = traces[code][(qid, variant)]["routes"]
                    assert len(routes) == len(v["results"])
                    inc = set(v["scores"][MAIN]["included_ranks"])

                    def cls(rt: list[Any]) -> str:
                        lex, vec = rt
                        return "b" if lex and vec else "v" if vec else "l"

                    allc = Counter(cls(rt) for rt in routes)
                    incc = Counter(
                        cls(rt) for i, rt in enumerate(routes, start=1) if i in inc
                    )
                    vals["ab"].append(allc["b"])
                    vals["v"].append(allc["v"])
                    vals["l"].append(allc["l"])
                    vals["ib"].append(incc["b"])
                    vals["iv"].append(incc["v"])
                    vals["il"].append(incc["l"])
                for k in cols:
                    cols[k].append(f"{statistics.median(vals[k]):g}")
            w(
                f"| {code} | {params.get('lexical', 'bm25')} | "
                + " | ".join(
                    "／".join(cols[k]) for k in ("ab", "v", "l", "ib", "iv", "il")
                )
                + " |"
            )
    w("")

    w("## 14. rerank 的截斷與耗時（T32 第 7 節第 11 項）\n")
    w(
        "被截斷的（題目，chunk）組數來自 `RerankRetriever.last_truncated`（reranker 的 tokenizer 算出的長度超過 `max_length` 1,024 的組數）。耗時是每次查詢 rerank 那一步（打分與算長度）的秒數，不含上游的檢索，在追蹤紀錄裡另外量、不寫進評分輸出。每個設定是一個新程序，第一次查詢含載入 reranker 的時間，所以另外列，統計用其餘的查詢。\n"
    )
    w(
        "| 代號 | 打分的組數 | 被截斷的組數 | 第一次查詢（秒，含載入模型） | 其餘查詢數 | 平均（秒） | 中位數 | 最大 | 上游檢索的中位數（秒） |"
    )
    w("|---|---|---|---|---|---|---|---|---|")
    for code, (_, entry, _) in SETTINGS.items():
        if entry != "rerank":
            continue
        recs = sorted(traces[code].values(), key=lambda r: r["_order"])
        secs = [r["rerank_seconds"] for r in recs[1:]]
        ups = [r["upstream_seconds"] for r in recs[1:]]
        w(
            f"| {code} | {sum(r['pairs'] for r in recs):,} | {sum(r['truncated'] for r in recs)} | {recs[0]['rerank_seconds']:.2f} | {len(secs)} "
            f"| {statistics.mean(secs):.3f} | {statistics.median(secs):.3f} | {max(secs):.3f} | {statistics.median(ups):.3f} |"
        )
    w("")
    w(f"追蹤紀錄在 `{RUNS}/trace/<檔名>.jsonl`（每次查詢一行，查詢只記 sha256）。\n")

    # ================================================================ 15. 實作檢查
    w("## 15. 實作檢查（T32 第 7 節的四項）\n")
    # 1：C4 對 C1
    c4c1 = compares[("C4", "C1")]
    superset_fail: list[str] = []
    checked = 0
    for variant in VARIANTS:
        for cutoff in CUTOFFS:
            for th in THRESHOLDS:
                for qid in qids:
                    if not var("C1", qid, variant):
                        continue
                    checked += 1
                    a = found_list("C4", qid, variant, cutoff, th)
                    b = found_list("C1", qid, variant, cutoff, th)
                    if any(fb and not fa for fa, fb in zip(a, b, strict=True)):
                        superset_fail.append(f"{qid}（{variant}、{cutoff}、門檻 {th}）")
    ok1 = c4c1["losses"] == 0 and not superset_fail
    w(
        f"1. **C4 對 C1 沒有「負」的題目，C4 找到的必要段落包含 C1 找到的全部**：{'成立' if ok1 else '**不成立**'}。"
    )
    w(
        f"   - 主要指標的配對比較：負 {c4c1['losses']} 題（{fmt_ids(c4c1['ids']['losses'])}）。"
    )
    w(
        f"   - 段落包含關係：檢查了清楚版與模糊版、7 種截斷、2 個門檻，共 {checked} 個（題目，條件）組合；C1 找到而 C4 沒找到的：{fmt_ids(superset_fail)}。"
    )

    # 2：rerank 開與關的候選集合
    diff2: list[str] = []
    up2: list[str] = []
    for a, b in RERANK_PAIRS:
        for variant in VARIANTS:
            for qid in qids:
                va, vb = var(a, qid, variant), var(b, qid, variant)
                if not va:
                    continue
                if sorted(chunk_keys(va["results"])) != sorted(
                    chunk_keys(vb["results"])
                ):
                    diff2.append(f"{a}／{b} {qid}（{variant}）")
                ua, ub = uppers[(a, qid, variant)], uppers[(b, qid, variant)]
                if [p.found for p in ua.passages] != [p.found for p in ub.passages]:
                    up2.append(f"{a}／{b} {qid}（{variant}）")
    ok2 = not diff2 and not up2
    w(
        f"2. **C1 與 C3、C2 與 C5、C4 與 C7、C6 與 C8，每題回傳的 chunk 集合相同，候選上限也相同**：{'成立' if ok2 else '**不成立**'}。"
    )
    w(
        f"   - 四對 × 清楚版與模糊版 × 每題比對（文件 ID 與範圍的集合）；集合不同的：{fmt_ids(diff2)}。候選上限（第 10 節，逐段落的找到與否）不同的：{fmt_ids(up2)}。"
    )

    # 3：過濾開啟的設定沒有 distractor
    filtered = [code for code, (_, _, p) in SETTINGS.items() if p.get("version_filter")]
    bad3: list[str] = []
    n_results = 0
    for code in filtered:
        for variant in VARIANTS:
            for qid in qids:
                v = var(code, qid, variant)
                if not v:
                    continue
                for r in v["results"]:
                    n_results += 1
                    if role(r["doc"]) == "distractor":
                        bad3.append(f"{code} {qid}（{variant}）")
                        break
    ok3 = not bad3
    w(
        f"3. **過濾開啟的設定，回傳的結果沒有任何一筆來自 `distractor` 文件**：{'成立' if ok3 else '**不成立**'}。"
    )
    w(
        f"   - 檢查的設定：{'、'.join(filtered)}，共 {n_results:,} 筆結果；來自 distractor 的：{fmt_ids(bad3)}。"
    )

    # 4：R0 重跑
    saved = RUNS / "s1-bm25.json"
    saved_sha = hashlib.sha256(saved.read_bytes()).hexdigest()
    if args.rerun is not None and args.rerun.exists():
        same = args.rerun.read_bytes() == saved.read_bytes()
        w(f"4. **R0 重跑的輸出與存檔逐字相同**：{'成立' if same else '**不成立**'}。")
        w(
            f"   - `{args.rerun}` 與 `{saved}` 逐位元組比對{'相同' if same else '不同'}；存檔的 sha256 `{saved_sha}`。"
        )
    else:
        w(
            f"4. **R0 重跑的輸出與存檔逐字相同**：沒有給 `--rerun`，未檢查。存檔的 sha256 `{saved_sha}`。"
        )
    w("")

    print("\n".join(out))


if __name__ == "__main__":
    main()
