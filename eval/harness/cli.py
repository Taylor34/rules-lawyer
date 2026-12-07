"""評測框架的指令列工具。在 repo 根目錄執行：

    uv run python -m eval.harness validate <評測集檔案>
    uv run python -m eval.harness score <評測集檔案> --retriever 模組:函式
    uv run python -m eval.harness sanity <評測集檔案> --retriever 模組:函式 --text-layers 模組:函式 \
        --chunks 模組:函式
    uv run python -m eval.harness compare <A.json> <B.json> --k 5
    uv run python -m eval.harness answer <評測集檔案> --adapter ollama
    uv run python -m eval.harness answer <評測集檔案> --retriever 模組:函式 --top-k 5 --text-layers 模組:函式
    uv run python -m eval.harness answer <評測集檔案> --oracle --text-layers 模組:函式
    uv run python -m eval.harness agent <評測集檔案> --retriever 模組:函式 --top-k 5 --text-layers 模組:函式
    uv run python -m eval.harness summarize <輸出檔> [<輸出檔> ...]
    uv run python -m eval.harness e2e <評測集檔案> [answer 的參數] --input-price 0 --output-price 0
    uv run python -m eval.harness cite <評測集檔案> <answer 或 agent 的輸出檔>

用法與結束碼見 README.md。
"""

import argparse
import functools
import importlib
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from rules_lawyer.generation import (
    create_agent,
    create_generator,
    supports_custom_sampling,
)
from rules_lawyer.generation.agent import AGENT_ADAPTERS, DEFAULT_MAX_TOOL_CALLS

from .agent_runs import AgentRunConfig, run_agent
from .answer import (
    CLOSED_BOOK,
    DEFAULT_ANSWER_VARIANTS,
    DEFAULT_STATUSES,
    ORACLE,
    TOP_K,
    AnswerAborted,
    AnswerConfig,
    AnswerError,
    default_out_name,
    run_answers,
)
from .citations import CitationError, score_citations
from .e2e import TABLE_HEADER as E2E_TABLE_HEADER
from .e2e import e2e_report, table_rows
from .evaluate import (
    DEFAULT_KS,
    DEFAULT_TOKEN_BUDGETS,
    DEFAULT_VARIANTS,
    FORMAT,
    SANITY_MINIMUM,
    VARIANTS,
    EvalConfig,
    SanityError,
    evaluate,
    hits_from_report,
    sanity_check,
)
from .loader import DatasetError, load_dataset
from .schema import STATUSES
from .scoring import Cutoff, ResultError, threshold_key
from .stats import paired_compare
from .summary import TABLE_HEADER, SummaryError, summarize_run, table_row
from .textlayer import TextLayerProvider
from .validator import Report, count_by_type, validate_file

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

# answer 的預設：輸出目錄（模型輸出不進版控）與固定的取樣參數
ANSWER_OUT_DIR = Path("data/answers")
# e2e 的彙總（引用計分逐題只有位置與分數，仍放 data/，和作答輸出放在一起管理）
E2E_OUT_DIR = Path("data/e2e")
DEFAULT_ADAPTER = "ollama"
DEFAULT_TEMPERATURE = 0.0
DEFAULT_SEED = 0


class _UsageError(Exception):
    """參數或輸入有問題，無法開始檢查。"""


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m eval.harness", description="評測框架的指令列工具"
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="指令")
    validate = commands.add_parser(
        "validate",
        help="檢查評測集檔案",
        description="檢查評測集檔案。沒有 --text-layers 時只做結構與規則檢查。",
    )
    validate.add_argument("path", type=Path, help="評測集檔案（TOML）")
    validate.add_argument(
        "--text-layers",
        metavar="模組:函式",
        help="提供文字層的函式（輸入完整文件 ID，回傳 TextLayer 或 None），"
        "例如 tests.eval_harness.fakes:provider；有給才檢查位置",
    )
    validate.add_argument(
        "--full-quota",
        action="store_true",
        help="每個類型的總數、dev、test 都要剛好等於配額（1.0.0 定版時用）",
    )

    score = commands.add_parser(
        "score",
        help="跑檢索評測，輸出逐題結果 JSON",
        description="用評測集的題目呼叫檢索器，依範圍覆蓋計分，輸出逐題結果與彙總（JSON）。"
        "同時報固定 k 與固定 token 預算的 recall。",
    )
    score.add_argument("path", type=Path, help="評測集檔案（TOML）")
    _add_retriever_args(score)
    score.add_argument(
        "--variant",
        action="append",
        choices=sorted(VARIANTS),
        help=f"查詢版本，可重複；預設 {' '.join(DEFAULT_VARIANTS)}",
    )
    score.add_argument(
        "--k",
        type=_positive_int,
        nargs="+",
        default=list(DEFAULT_KS),
        metavar="K",
        help=f"前 k 名截斷，可給多個；預設 {' '.join(map(str, DEFAULT_KS))}",
    )
    score.add_argument(
        "--token-budget",
        type=_non_negative_int,
        nargs="+",
        default=list(DEFAULT_TOKEN_BUDGETS),
        metavar="TOKENS",
        help="固定 token 預算截斷，可給多個；預設 "
        + " ".join(map(str, DEFAULT_TOKEN_BUDGETS)),
    )
    score.add_argument(
        "--out", type=Path, help="輸出檔案；沒給就寫到 stdout。建議放在 data/ 底下"
    )

    sanity = commands.add_parser(
        "sanity",
        help="健全性檢查：chunk 自我檢索（判定合格），另報段落級 recall@1（只當描述）",
        description="每個必要段落找出目標 chunk（完整覆蓋主要位置的 chunk；沒有時取覆蓋最多的），"
        "以它放進索引的文字為查詢，第 1 名是它或評測集的替代位置就算命中；"
        f"命中率 >= 合格線（預設 {SANITY_MINIMUM}）才合格。段落級 recall@1"
        "（以主要位置的原文為查詢）照舊算出，但不判合格。合格結束碼 0，不合格 1，無法檢查 2。",
    )
    sanity.add_argument("path", type=Path, help="評測集檔案（TOML）")
    _add_retriever_args(sanity)
    sanity.add_argument(
        "--text-layers",
        metavar="模組:函式",
        required=True,
        help="提供文字層的函式，用來取出答案原文；真實語料用 scripts.text_layers:provider",
    )
    sanity.add_argument(
        "--chunks",
        metavar="模組:函式",
        required=True,
        help="chunk provider：輸入文件 ID，回傳這份文件的 chunk（start、end、text），"
        "要和檢索器索引的是同一組 chunk；真實語料用 scripts.experiment_retrievers:chunks",
    )
    sanity.add_argument(
        "--chunks-params",
        metavar="JSON",
        help="傳給 chunk provider 的關鍵字參數（JSON 物件），會列入設定雜湊；"
        '例如 \'{"chunker": "s1"}\'',
    )
    sanity.add_argument(
        "--threshold",
        type=float,
        default=1.0,
        help="段落與替代位置「找到」的門檻（覆蓋率 >=）；預設 1.0",
    )
    sanity.add_argument(
        "--minimum",
        type=float,
        default=SANITY_MINIMUM,
        help=f"自我檢索命中率的合格線；預設 {SANITY_MINIMUM}",
    )
    sanity.add_argument("--out", type=Path, help="輸出檔案；沒給就寫到 stdout")

    compare = commands.add_parser(
        "compare",
        help="配對比較兩份 score 輸出：勝／負／平與 exact McNemar",
        description="以題為單位比較兩份 score 的輸出（A 對 B）。兩份必須是同一份評測集"
        "（sha256 相同）、同一個 split。--k 與 --token-budget 恰好給一個。",
    )
    compare.add_argument("a", type=Path, help="A 的 score 輸出（JSON）")
    compare.add_argument("b", type=Path, help="B 的 score 輸出（JSON）")
    compare.add_argument(
        "--variant",
        choices=sorted(VARIANTS),
        default="clear",
        help="查詢版本；預設 clear",
    )
    which = compare.add_mutually_exclusive_group(required=True)
    which.add_argument("--k", type=_positive_int, help="比較前 k 名的命中")
    which.add_argument(
        "--token-budget", type=_non_negative_int, help="比較固定 token 預算的命中"
    )
    compare.add_argument(
        "--threshold",
        type=float,
        default=1.0,
        help="門檻；預設 1.0（完全覆蓋）",
    )

    answer = commands.add_parser(
        "answer",
        help="作答：閉卷（v0）、檢索前 k 名、或正確段落對照組，輸出逐題回答 JSON",
        description="用評測集的題目呼叫生成器，輸出逐題的回答、放進 prompt 的段落"
        "（文件 ID 與範圍）、model ID、參數、評測集版本、延遲與 token 數（JSON）。"
        "預設不附任何參考文字（v0）；--retriever 加 --top-k 放檢索的前 k 名，"
        "--oracle 放該題必要段落的主要位置。temperature 與 seed 一律固定並記進輸出；"
        "不支援自訂取樣的 adapter（anthropic）不送取樣參數，明確給 --temperature 或 --seed 時拒絕。",
    )
    _add_answer_args(answer)

    e2e = commands.add_parser(
        "e2e",
        help="端到端：作答（檢索、生成）加上引用計分與彙總，一個指令跑完",
        description="參數與 answer 相同（閉卷、--retriever 加 --top-k、--oracle）。"
        "先照 answer 作答並寫出作答輸出，再依原文位置計算引用正確率（ADR-0001 第 11 節的覆蓋率），"
        "最後彙總引用正確率、延遲（端到端與模型，平均與中位數）、token 總數與每題成本，"
        "寫成 e2e 的 JSON，結果表的 Markdown 列印到 stderr。",
    )
    _add_answer_args(e2e)
    _add_e2e_args(e2e, default_dir=E2E_OUT_DIR)

    cite = commands.add_parser(
        "cite",
        help="引用計分：讀已有的 answer 或 agent 輸出，計算引用正確率與彙總（不呼叫 API）",
        description="依原文位置計算一份作答輸出的引用正確率：回答引用的段落覆蓋到全部必要段落才算對"
        "（ADR-0001 第 11 節的覆蓋率）。評測集的 sha256 要和作答輸出記錄的相同。"
        "輸出與 e2e 相同的 JSON，結果表的 Markdown 列印到 stderr。",
    )
    cite.add_argument("path", type=Path, help="評測集檔案（TOML）")
    cite.add_argument("answers", type=Path, help="answer 或 agent 的輸出檔")
    _add_e2e_args(cite, default_dir=None)

    agent = commands.add_parser(
        "agent",
        help="agent 組：模型用 tool use 自行決定要不要檢索、檢索幾次，輸出逐題回答與檢索軌跡 JSON",
        description="用評測集的題目讓 agent 作答（T40）。每次工具呼叫都用模型給的查詢字串查 "
        "--retriever，回傳前 --top-k 名的原文。輸出逐題的回答、取得的段落（文件 ID 與範圍）、"
        "檢索軌跡、各回合加總的 token、模型延遲與檢索耗時（JSON）。"
        "adapter anthropic 會呼叫付費 API，需要 ANTHROPIC_API_KEY；fake 不連網路。",
    )
    agent.add_argument("path", type=Path, help="評測集檔案（TOML）")
    agent.add_argument(
        "--generator-config",
        type=Path,
        metavar="JSON檔",
        help="agent 設定（JSON 物件，鍵同 rules_lawyer.generation.create_agent）；"
        "指令列的 --adapter、--model、--max-tool-calls 會覆蓋檔案裡的值。"
        "effort、max_tokens 在這裡指定",
    )
    agent.add_argument(
        "--adapter",
        choices=AGENT_ADAPTERS,
        help="anthropic（預設，呼叫付費 API）或 fake（假 client，不連網路）",
    )
    agent.add_argument(
        "--model", help="模型名稱；沒給就用 claude-sonnet-5-5（fake 是 fake）"
    )
    agent.add_argument(
        "--max-tool-calls",
        type=_positive_int,
        metavar="N",
        help=f"每題最多幾次工具呼叫；預設 {DEFAULT_MAX_TOOL_CALLS}",
    )
    agent.add_argument(
        "--split",
        choices=("dev", "test"),
        default="dev",
        help="要跑的 split；預設 dev。test 必須明確指定（ADR-0001 第 6 節）",
    )
    agent.add_argument(
        "--variant",
        action="append",
        choices=sorted(VARIANTS),
        help=f"查詢版本，可重複；預設 {' '.join(DEFAULT_ANSWER_VARIANTS)}",
    )
    agent.add_argument(
        "--status",
        action="append",
        choices=STATUSES,
        help=f"要跑的題目狀態，可重複；預設 {' '.join(DEFAULT_STATUSES)}",
    )
    agent.add_argument(
        "--retriever",
        metavar="模組:函式",
        required=True,
        help="檢索器（介面同 score）；agent 每次呼叫工具都查它",
    )
    agent.add_argument(
        "--retriever-params",
        metavar="JSON",
        help="傳給檢索器的關鍵字參數（JSON 物件），會列入設定雜湊",
    )
    agent.add_argument(
        "--top-k",
        type=_positive_int,
        metavar="K",
        required=True,
        help="每次工具呼叫回傳的段落數",
    )
    agent.add_argument(
        "--text-layers",
        metavar="模組:函式",
        required=True,
        help="提供文字層的函式，用來取出段落原文；真實語料用 scripts.text_layers:provider",
    )
    agent.add_argument(
        "--out",
        type=Path,
        help=f"輸出檔案；沒給就寫到 {ANSWER_OUT_DIR}/ 底下，檔名含設定雜湊。"
        "輸出含模型的回答，要放在 data/ 底下（不進版控）",
    )

    summarize = commands.add_parser(
        "summarize",
        help="彙總 answer 與 agent 的輸出：token、延遲、檢索次數、成本",
        description="讀 answer 或 agent 的輸出檔（不呼叫 API），每個檔案一筆彙總，"
        "JSON 寫到 stdout，實驗紀錄結果表的 Markdown 列印到 stderr。"
        "--input-price 與 --output-price（美元／百萬 token）都給時才算成本。",
    )
    summarize.add_argument(
        "paths", type=Path, nargs="+", help="answer 或 agent 的輸出檔"
    )
    summarize.add_argument(
        "--input-price",
        type=float,
        metavar="USD",
        help="input 單價（美元／百萬 token）",
    )
    summarize.add_argument(
        "--output-price",
        type=float,
        metavar="USD",
        help="output 單價（美元／百萬 token，含 thinking）",
    )

    args = parser.parse_args(argv)
    handler: Callable[[argparse.Namespace], int] = {
        "validate": _run_validate,
        "score": _run_score,
        "sanity": _run_sanity,
        "compare": _run_compare,
        "answer": _run_answer,
        "agent": _run_agent,
        "summarize": _run_summarize,
        "e2e": _run_e2e,
        "cite": _run_cite,
    }[args.command]
    return handler(args)


def _add_answer_args(sub: argparse.ArgumentParser) -> None:
    """answer 與 e2e 共用的參數。"""
    sub.add_argument("path", type=Path, help="評測集檔案（TOML）")
    sub.add_argument(
        "--generator-config",
        type=Path,
        metavar="JSON檔",
        help="生成器設定（格式見 rules_lawyer.generation.registry）；"
        "指令列的 --adapter、--model、--temperature、--seed 會覆蓋檔案裡的值。"
        "anthropic 的 effort、max_tokens 在這裡指定",
    )
    sub.add_argument(
        "--adapter",
        help=f"adapter 名稱（anthropic、fake、ollama）；預設 {DEFAULT_ADAPTER}",
    )
    sub.add_argument("--model", help="模型名稱；沒給就用 adapter 的預設")
    sub.add_argument(
        "--temperature",
        type=float,
        help=f"取樣溫度；預設 {DEFAULT_TEMPERATURE}。不支援自訂取樣的 adapter 不能給",
    )
    sub.add_argument(
        "--seed",
        type=int,
        help=f"亂數種子；預設 {DEFAULT_SEED}。不支援自訂取樣的 adapter 不能給",
    )
    sub.add_argument(
        "--split",
        choices=("dev", "test"),
        default="dev",
        help="要跑的 split；預設 dev。test 必須明確指定（ADR-0001 第 6 節）",
    )
    sub.add_argument(
        "--variant",
        action="append",
        choices=sorted(VARIANTS),
        help=f"查詢版本，可重複；預設 {' '.join(DEFAULT_ANSWER_VARIANTS)}",
    )
    sub.add_argument(
        "--status",
        action="append",
        choices=STATUSES,
        help=f"要跑的題目狀態，可重複；預設 {' '.join(DEFAULT_STATUSES)}",
    )
    source = sub.add_mutually_exclusive_group()
    source.add_argument(
        "--retriever",
        metavar="模組:函式",
        help="檢索器（介面同 score）；給了就把前 --top-k 名結果的原文放進 prompt",
    )
    source.add_argument(
        "--oracle",
        action="store_true",
        help="正確段落對照組：不檢索，放該題每個必要段落的主要位置；"
        "沒有必要段落的題目不作答，列在 summary.excluded",
    )
    sub.add_argument(
        "--retriever-params",
        metavar="JSON",
        help="傳給檢索器的關鍵字參數（JSON 物件），會列入設定雜湊；只能和 --retriever 一起用",
    )
    sub.add_argument(
        "--top-k",
        type=_positive_int,
        metavar="K",
        help="放進 prompt 的檢索結果數；--retriever 時必填",
    )
    sub.add_argument(
        "--text-layers",
        metavar="模組:函式",
        help="提供文字層的函式，用來取出段落原文；--retriever 與 --oracle 時必填。"
        "真實語料用 scripts.text_layers:provider",
    )
    sub.add_argument(
        "--out",
        type=Path,
        help=f"輸出檔案；沒給就寫到 {ANSWER_OUT_DIR}/ 底下，檔名含設定雜湊。"
        "輸出含模型的回答，要放在 data/ 底下（不進版控）",
    )


def _add_e2e_args(sub: argparse.ArgumentParser, *, default_dir: Path | None) -> None:
    """e2e 與 cite 共用的參數：單價與彙總的輸出位置。"""
    where = (
        f"沒給就寫到 {default_dir}/ 底下，檔名同作答輸出"
        if default_dir is not None
        else "沒給就寫到 stdout"
    )
    sub.add_argument(
        "--input-price",
        type=float,
        metavar="USD",
        help="input 單價（美元／百萬 token）；和 --output-price 都給才算成本。本機推論給 0",
    )
    sub.add_argument(
        "--output-price",
        type=float,
        metavar="USD",
        help="output 單價（美元／百萬 token，含 thinking）",
    )
    sub.add_argument(
        "--report",
        type=Path,
        help=f"引用計分與彙總的 JSON；{where}。逐題只有位置與分數，不含回答原文",
    )


def _add_retriever_args(sub: argparse.ArgumentParser) -> None:
    sub.add_argument(
        "--retriever",
        metavar="模組:函式",
        required=True,
        help="檢索器：輸入查詢字串，回傳依排名排好的結果（rank、doc、spans、tokens）",
    )
    sub.add_argument(
        "--retriever-params",
        metavar="JSON",
        help="傳給檢索器的關鍵字參數（JSON 物件），會列入設定雜湊",
    )
    sub.add_argument(
        "--split",
        choices=("dev", "test"),
        default="dev",
        help="要跑的 split；預設 dev。test 必須明確指定（ADR-0001 第 6 節）",
    )


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"要是正整數：{value}")
    return number


def _non_negative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError(f"要是非負整數：{value}")
    return number


def _run_validate(args: argparse.Namespace) -> int:
    try:
        provider = _load_provider(args.text_layers) if args.text_layers else None
        report = validate_file(
            args.path, text_layers=provider, require_full_quota=args.full_quota
        )
    except (_UsageError, OSError) as error:
        print(f"無法檢查：{error}", file=sys.stderr)
        return EXIT_USAGE

    _print_report(args.path, report)
    return EXIT_OK if report.ok else EXIT_INVALID


def _prepare(
    args: argparse.Namespace,
    variants: Sequence[str] | None,
    cutoffs: tuple[Cutoff, ...] | None,
) -> tuple[Any, Callable[..., Any], EvalConfig]:
    """score 與 sanity 共用：載入評測集、檢索器與設定。"""
    dataset = load_dataset(args.path)
    params = _parse_params(args.retriever_params)
    retrieve = _load_callable(args.retriever, "--retriever")
    if params:
        retrieve = functools.partial(retrieve, **params)
    config = EvalConfig(
        retriever=args.retriever,
        retriever_params=params,
        split=args.split,
        variants=tuple(variants or DEFAULT_VARIANTS),
        cutoffs=cutoffs or (Cutoff(k=1),),
    )
    if args.split == "test":
        print(
            "注意：這次跑的是 test split。依 ADR-0001 第 6 節，請把這次執行記進實驗紀錄。",
            file=sys.stderr,
        )
    return dataset, retrieve, config


def _run_score(args: argparse.Namespace) -> int:
    cutoffs = tuple(Cutoff(k=k) for k in dict.fromkeys(args.k)) + tuple(
        Cutoff(token_budget=b) for b in dict.fromkeys(args.token_budget)
    )
    try:
        dataset, retrieve, config = _prepare(
            args, list(dict.fromkeys(args.variant or ())), cutoffs
        )
        report = evaluate(dataset, retrieve, config)
    except (_UsageError, OSError, DatasetError, ResultError, ValueError) as error:
        print(f"無法評測：{error}", file=sys.stderr)
        return EXIT_USAGE
    _write_json(report, args.out)
    _print_score_summary(report)
    return EXIT_OK


def _run_sanity(args: argparse.Namespace) -> int:
    try:
        dataset, retrieve, config = _prepare(args, None, None)
        provider = _load_provider(args.text_layers)
        chunks_params = _parse_params(args.chunks_params, "--chunks-params")
        chunks = _load_callable(args.chunks, "--chunks")
        if chunks_params:
            chunks = functools.partial(chunks, **chunks_params)
        report = sanity_check(
            dataset,
            retrieve,
            provider,
            chunks,
            config,
            chunks_spec=args.chunks,
            chunks_params=chunks_params,
            threshold=args.threshold,
            minimum=args.minimum,
        )
    except (
        _UsageError,
        OSError,
        DatasetError,
        ResultError,
        SanityError,
        ValueError,
    ) as error:
        print(f"無法檢查：{error}", file=sys.stderr)
        return EXIT_USAGE
    _write_json(report, args.out)
    _print_sanity_summary(report, args)
    return EXIT_OK if report["passed"] else EXIT_INVALID


def _print_sanity_summary(report: dict[str, Any], args: argparse.Namespace) -> None:
    """彙總印到 stderr，stdout 只留 JSON。"""
    err = sys.stderr
    total = report["passages_total"]
    if total == 0:
        print("健全性檢查：沒有可以檢查的必要段落（ready 的題目）→ 不合格。", file=err)
        return
    own = report["self_retrieval"]
    paragraph = report["paragraph"]
    print(
        f"健全性檢查：自我檢索命中 {own['hits']}/{total} = {own['hit_rate']:.4f}"
        f"（其中替代位置 {own['via_alt']}，合格線 {args.minimum}）"
        f"→ {'合格' if report['passed'] else '不合格'}",
        file=err,
    )
    print(
        f"段落級 recall@1（只當描述，不判合格）：{paragraph['found']}/{total} = "
        f"{paragraph['recall_at_1']:.4f}（門檻 {args.threshold}）",
        file=err,
    )
    for miss in own["misses"]:
        where = f"  沒命中 {miss['question']}#{miss['passage']} {miss['doc']} {miss['start']}–{miss['end']}"
        rank1 = miss["rank1"]
        if miss["target"] is None:
            print(f"{where}：沒有任何 chunk 和段落重疊", file=err)
        elif rank1 is None:
            print(f"{where}：檢索器沒有回傳結果", file=err)
        else:
            spans = "、".join(f"{a}–{b}" for a, b in rank1["spans"])
            diff = miss["rank1_word_diff"]
            words = (
                "第 1 名不在 chunk provider 裡"
                if diff is None
                else f"字詞差異：目標 {diff['target_words']} 詞，只在目標 "
                f"{diff['target_only']}、只在第 1 名 {diff['rank1_only']}"
            )
            print(
                f"{where}：第 1 名 {rank1['doc']} {spans}，目標 chunk 名次 "
                f"{miss['target_rank'] or '不在結果裡'}，{words}",
                file=err,
            )


def _run_compare(args: argparse.Namespace) -> int:
    cutoff = (
        Cutoff(k=args.k)
        if args.k is not None
        else Cutoff(token_budget=args.token_budget)
    )
    try:
        a = _read_report(args.a)
        b = _read_report(args.b)
        for key in ("sha256", "split"):
            if a["dataset"].get(key) != b["dataset"].get(key):
                raise _UsageError(
                    f"兩份輸出的評測集 {key} 不同：{a['dataset'].get(key)} 與 "
                    f"{b['dataset'].get(key)}"
                )
        hits_a = hits_from_report(
            a, variant=args.variant, cutoff=cutoff, threshold=args.threshold
        )
        hits_b = hits_from_report(
            b, variant=args.variant, cutoff=cutoff, threshold=args.threshold
        )
        comparison = paired_compare(hits_a, hits_b)
    except (_UsageError, OSError, KeyError, ValueError) as error:
        print(f"無法比較：{error}", file=sys.stderr)
        return EXIT_USAGE
    output = {
        "dataset": a["dataset"],
        "variant": args.variant,
        "cutoff": cutoff.to_json(),
        "threshold": threshold_key(args.threshold),
        "a": {"path": str(args.a), "config_hash": a["config_hash"]},
        "b": {"path": str(args.b), "config_hash": b["config_hash"]},
        **comparison.to_json(),
    }
    _write_json(output, None)
    return EXIT_OK


# 不支援自訂取樣的 adapter 不能指定的參數（指令列或設定檔）
_SAMPLING_KEYS = ("temperature", "top_p", "top_k", "seed")


def _generator_config(args: argparse.Namespace) -> dict[str, Any]:
    """組出生成器設定：檔案 < 指令列；temperature 與 seed 一定會有明確的值。

    例外：不支援自訂取樣的 adapter（例如 anthropic）不補 temperature 與 seed；
    指令列或設定檔明確給了取樣參數就拒絕，不建立生成器，也就不會送出請求。
    """
    config: dict[str, Any] = {}
    if args.generator_config:
        try:
            config = json.loads(args.generator_config.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise _UsageError(
                f"{args.generator_config} 不是合法的 JSON：{error}"
            ) from error
        if not isinstance(config, dict):
            raise _UsageError(f"{args.generator_config} 要是 JSON 物件")
    for key in ("adapter", "model", "temperature", "seed"):
        value = getattr(args, key)
        if value is not None:
            config[key] = value
    config.setdefault("adapter", DEFAULT_ADAPTER)
    name = config["adapter"]
    if not isinstance(name, str) or not supports_custom_sampling(name):
        # 未知的 adapter 交給 create_generator 回報；這裡只處理不支援自訂取樣的
        given = [key for key in _SAMPLING_KEYS if key in config]
        if isinstance(name, str) and given:
            raise _UsageError(
                f"adapter {name} 不支援自訂取樣（模型不接受 temperature 等參數），"
                f"不能指定 {'、'.join(given)}"
            )
        return config
    config.setdefault("temperature", DEFAULT_TEMPERATURE)
    config.setdefault("seed", DEFAULT_SEED)
    return config


def _run_answer(args: argparse.Namespace) -> int:
    try:
        _, report = _answer_report(args)
    except AnswerAborted as aborted:
        _write_aborted(aborted, args.out, _print_answer_summary)
        return EXIT_USAGE
    except _ANSWER_ERRORS as error:
        print(f"無法作答：{error}", file=sys.stderr)
        return EXIT_USAGE

    out = args.out or ANSWER_OUT_DIR / default_out_name(report)
    _write_json(report, out)
    _print_answer_summary(report)
    return EXIT_INVALID if report["summary"]["errors"] else EXIT_OK


def _write_aborted(
    aborted: AnswerAborted,
    out: Path | None,
    print_summary: Callable[[dict[str, Any]], None],
) -> None:
    """作答途中中止（T46）：照常寫出已完成題目的輸出，印出中止的題目與原因。"""
    report = aborted.report
    path = out or ANSWER_OUT_DIR / default_out_name(report)
    _write_json(report, path)
    print_summary(report)
    where = report["aborted"]
    print(
        f"作答中止於 {where['id']}（{where['variant']}）：{where['reason']}",
        file=sys.stderr,
    )
    print(
        "已完成題目的輸出照常寫出（aborted 欄位記下中止的位置）；"
        "cite 與 summarize 不接受這份輸出，已花的 token 看它的 summary。",
        file=sys.stderr,
    )


# 結束碼 2、不寫輸出檔的錯誤。大多是作答開始前的參數、設定與載入錯誤，這時一題都還沒問。
# 不全是：作答途中的設定問題（檢索結果格式不對、取不到文字層、範圍或 check 不符）由 runner
# 轉成 AnswerAborted（AnswerError 的子類別），呼叫端要在這組之前先接住它，寫出已完成題目的
# 輸出（T46）；檢索器或文字層在作答途中丟出的其他 OSError、ValueError 仍會落到這裡，
# 那時前面的題目已經問過，但不寫輸出檔
_ANSWER_ERRORS = (
    _UsageError,
    OSError,
    DatasetError,
    AnswerError,
    ResultError,
    ValueError,
)


def _answer_report(args: argparse.Namespace) -> tuple[Any, dict[str, Any]]:
    """answer 與 e2e 共用：依參數作答，回傳 (評測集, 作答輸出)。"""
    dataset = load_dataset(args.path)
    generator = create_generator(_generator_config(args))
    mode = TOP_K if args.retriever else ORACLE if args.oracle else CLOSED_BOOK
    if args.retriever_params and mode != TOP_K:
        raise _UsageError("--retriever-params 只能和 --retriever 一起用")
    if args.top_k is not None and mode != TOP_K:
        raise _UsageError("--top-k 只能和 --retriever 一起用")
    if mode == TOP_K and args.top_k is None:
        raise _UsageError("--retriever 要同時給 --top-k")
    if mode != CLOSED_BOOK and not args.text_layers:
        raise _UsageError("--retriever 與 --oracle 要同時給 --text-layers")
    if mode == CLOSED_BOOK and args.text_layers:
        raise _UsageError("--text-layers 只能和 --retriever 或 --oracle 一起用")
    params = _parse_params(args.retriever_params)
    retrieve = None
    if mode == TOP_K:
        retrieve = _load_callable(args.retriever, "--retriever")
        if params:
            retrieve = functools.partial(retrieve, **params)
    provider = _load_provider(args.text_layers) if args.text_layers else None
    config = AnswerConfig(
        split=args.split,
        variants=tuple(dict.fromkeys(args.variant or DEFAULT_ANSWER_VARIANTS)),
        statuses=tuple(dict.fromkeys(args.status or DEFAULT_STATUSES)),
        contexts=mode,
        retriever=args.retriever,
        retriever_params=params,
        top_k=args.top_k,
        text_layers=args.text_layers,
    )
    if args.split == "test":
        print(
            "注意：這次跑的是 test split。依 ADR-0001 第 6 節，請把這次執行記進實驗紀錄。",
            file=sys.stderr,
        )
    report = run_answers(
        dataset, generator, config, retrieve=retrieve, text_layers=provider
    )
    return dataset, report


def _check_prices(args: argparse.Namespace) -> None:
    if (args.input_price is None) != (args.output_price is None):
        raise _UsageError("--input-price 與 --output-price 要一起給")


def _run_e2e(args: argparse.Namespace) -> int:
    """作答、引用計分、彙總。作答的結束碼規則與 answer 相同。

    引用計分或彙總出錯時結束碼 2（與 cite 相同），作答輸出已經寫出，保留。
    作答途中中止時（T46）作答輸出照寫，不做引用計分、不寫 e2e 報告，結束碼 2。
    """
    try:
        _check_prices(args)
        dataset, report = _answer_report(args)
    except AnswerAborted as aborted:
        _write_aborted(aborted, args.out, _print_answer_summary)
        print("作答中止，不做引用計分、不寫 e2e 報告。", file=sys.stderr)
        return EXIT_USAGE
    except _ANSWER_ERRORS as error:
        print(f"無法作答：{error}", file=sys.stderr)
        return EXIT_USAGE

    out = args.out or ANSWER_OUT_DIR / default_out_name(report)
    _write_json(report, out)
    _print_answer_summary(report)
    try:
        citations = score_citations(dataset, report)
        result = e2e_report(
            str(out),
            report,
            citations,
            input_price=args.input_price,
            output_price=args.output_price,
        )
    except (CitationError, SummaryError, KeyError, ValueError) as error:
        # 作答輸出已經寫出，保留；之後可以用 cite 重新計分
        print(f"無法計分：{error}", file=sys.stderr)
        return EXIT_USAGE
    _write_json(result, args.report or E2E_OUT_DIR / out.name)
    _print_e2e_table(result)
    return EXIT_INVALID if report["summary"]["errors"] else EXIT_OK


def _run_cite(args: argparse.Namespace) -> int:
    """已有的作答輸出：只算引用計分與彙總，不呼叫 API。"""
    try:
        _check_prices(args)
        dataset = load_dataset(args.path)
        try:
            answers = json.loads(args.answers.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise _UsageError(f"{args.answers} 不是合法的 JSON：{error}") from error
        if not isinstance(answers, dict):
            raise _UsageError(f"{args.answers} 不是 answer 或 agent 的輸出")
        citations = score_citations(dataset, answers)
        result = e2e_report(
            str(args.answers),
            answers,
            citations,
            input_price=args.input_price,
            output_price=args.output_price,
        )
    except (
        _UsageError,
        OSError,
        DatasetError,
        CitationError,
        SummaryError,
        KeyError,
        ValueError,
    ) as error:
        print(f"無法計分：{error}", file=sys.stderr)
        return EXIT_USAGE
    _write_json(result, args.report)
    _print_e2e_table(result)
    return EXIT_OK


def _print_e2e_table(result: dict[str, Any]) -> None:
    err = sys.stderr
    excluded = result["summary"]["citations_excluded"]
    if excluded:
        print(
            f"引用計分排除 {len(excluded)} 筆："
            + "、".join(f"{e['id']}（{e['reason']}）" for e in excluded),
            file=err,
        )
    print(E2E_TABLE_HEADER, file=err)
    print("|" + "---|" * E2E_TABLE_HEADER.count(" |"), file=err)
    for row in table_rows(result["answers_path"], result["summary"]):
        print(row, file=err)


def _agent_config(args: argparse.Namespace) -> dict[str, Any]:
    """組出 agent 設定：檔案 < 指令列。adapter 預設 anthropic。"""
    config: dict[str, Any] = {}
    if args.generator_config:
        try:
            config = json.loads(args.generator_config.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise _UsageError(
                f"{args.generator_config} 不是合法的 JSON：{error}"
            ) from error
        if not isinstance(config, dict):
            raise _UsageError(f"{args.generator_config} 要是 JSON 物件")
    for key, value in (
        ("adapter", args.adapter),
        ("model", args.model),
        ("max_tool_calls", args.max_tool_calls),
    ):
        if value is not None:
            config[key] = value
    config.setdefault("adapter", "anthropic")
    return config


def _run_agent(args: argparse.Namespace) -> int:
    try:
        dataset = load_dataset(args.path)
        agent = create_agent(_agent_config(args))
        params = _parse_params(args.retriever_params)
        retrieve = _load_callable(args.retriever, "--retriever")
        if params:
            retrieve = functools.partial(retrieve, **params)
        provider = _load_provider(args.text_layers)
        config = AgentRunConfig(
            retriever=args.retriever,
            retriever_params=params,
            top_k=args.top_k,
            text_layers=args.text_layers,
            split=args.split,
            variants=tuple(dict.fromkeys(args.variant or DEFAULT_ANSWER_VARIANTS)),
            statuses=tuple(dict.fromkeys(args.status or DEFAULT_STATUSES)),
        )
        if args.split == "test":
            print(
                "注意：這次跑的是 test split。依 ADR-0001 第 6 節，請把這次執行記進實驗紀錄。",
                file=sys.stderr,
            )
        report = run_agent(
            dataset, agent, config, retrieve=retrieve, text_layers=provider
        )
    except AnswerAborted as aborted:
        _write_aborted(aborted, args.out, _print_agent_summary)
        return EXIT_USAGE
    except (
        _UsageError,
        OSError,
        DatasetError,
        AnswerError,
        ResultError,
        ValueError,
    ) as error:
        print(f"無法作答：{error}", file=sys.stderr)
        return EXIT_USAGE

    out = args.out or ANSWER_OUT_DIR / default_out_name(report)
    _write_json(report, out)
    _print_agent_summary(report)
    return EXIT_INVALID if report["summary"]["errors"] else EXIT_OK


def _print_agent_summary(report: dict[str, Any]) -> None:
    dataset = report["dataset"]
    summary = report["summary"]
    params = report["generator"].get("params", {})
    contexts = report["config"]["contexts"]
    err = sys.stderr
    print(
        f"評測集：{dataset['name']} {dataset['version']}（{dataset['split']}，"
        f"sha256 {dataset['sha256'][:12]}…）設定雜湊 {report['config_hash'][:12]}…",
        file=err,
    )
    shown = "，".join(f"{key} {value}" for key, value in params.items())
    print(
        f"系統：{report['system']}，adapter {report['generator'].get('adapter')}，"
        f"model {report['model']}，不支援自訂取樣（未送 temperature、seed）；{shown}",
        file=err,
    )
    print(
        f"檢索工具：檢索器 {contexts['retriever']} 的前 {contexts['k']} 名",
        file=err,
    )
    print(
        f"題數：{summary['questions']}，回答 {summary['answers']}，"
        f"失敗 {summary['errors']}，略過 {len(summary['skipped'])}，"
        f"到達生成上限 {summary['truncated']}，"
        f"工具呼叫達上限 {summary['tool_limit_reached']}",
        file=err,
    )
    refusals = [r for r in report["results"] if r["finish_reason"] == "refusal"]
    if refusals:
        print(
            f"拒答 {len(refusals)} 題（算在回答裡）："
            + "、".join(f"{r['id']}（{r['variant']}）" for r in refusals),
            file=err,
        )
    if summary["questions"] == 0:
        print(
            "沒有符合條件的題目：預設只跑 ready 的題目，"
            "要跑 draft 的題目請加 --status draft。",
            file=err,
        )
    latency = summary["latency_s"]
    calls = summary["retrieval_calls"]
    if latency["mean"] is not None:
        print(
            f"檢索次數：平均 {calls['mean']:.2f}，最多 {calls['max']}，"
            f"不檢索就作答 {calls['zero']} 題",
            file=err,
        )
        print(
            f"模型延遲（秒）：平均 {latency['mean']:.2f}，中位數 {latency['median']:.2f}，"
            f"最大 {latency['max']:.2f}；檢索耗時（秒）：平均 "
            f"{summary['retrieval_latency_s']['mean']:.3f}；"
            f"token（各回合加總）：prompt {summary['prompt_tokens']}，"
            f"completion {summary['completion_tokens']}",
            file=err,
        )
    for result in report["results"]:
        if result["error"] is not None:
            print(
                f"失敗 {result['id']}（{result['variant']}）：{result['error']}",
                file=err,
            )


def _run_summarize(args: argparse.Namespace) -> int:
    if (args.input_price is None) != (args.output_price is None):
        print("--input-price 與 --output-price 要一起給", file=sys.stderr)
        return EXIT_USAGE
    rows = []
    try:
        for path in args.paths:
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as error:
                raise _UsageError(f"{path} 不是合法的 JSON：{error}") from error
            if not isinstance(report, dict):
                raise _UsageError(f"{path} 不是 answer 或 agent 的輸出")
            try:
                row = summarize_run(
                    report,
                    input_price=args.input_price,
                    output_price=args.output_price,
                )
            except SummaryError as error:
                raise _UsageError(f"{path}：{error}") from error
            rows.append({"path": str(path), **row})
    except (_UsageError, OSError, KeyError) as error:
        print(f"無法彙總：{error}", file=sys.stderr)
        return EXIT_USAGE
    _write_json(rows, None)
    print(TABLE_HEADER, file=sys.stderr)
    print("|" + "---|" * TABLE_HEADER.count(" |"), file=sys.stderr)
    for row in rows:
        print(table_row(row["path"], row), file=sys.stderr)
    return EXIT_OK


def _print_answer_summary(report: dict[str, Any]) -> None:
    dataset = report["dataset"]
    summary = report["summary"]
    sampling = report["sampling"]
    err = sys.stderr
    print(
        f"評測集：{dataset['name']} {dataset['version']}（{dataset['split']}，"
        f"sha256 {dataset['sha256'][:12]}…）設定雜湊 {report['config_hash'][:12]}…",
        file=err,
    )
    if sampling.get("custom_sampling") is False:
        params = report["generator"].get("params", {})
        shown = "，".join(f"{key} {value}" for key, value in params.items())
        print(
            f"系統：{report['system']}，model {report['model']}，"
            f"不支援自訂取樣（未送 temperature、seed）；{shown}",
            file=err,
        )
    else:
        print(
            f"系統：{report['system']}，model {report['model']}，"
            f"temperature {sampling['temperature']}，seed {sampling['seed']}",
            file=err,
        )
    contexts = report["config"].get("contexts")
    if contexts is None:
        print("參考文字：無（閉卷）", file=err)
    elif contexts["mode"] == TOP_K:
        print(
            f"參考文字：檢索器 {contexts['retriever']} 的前 {contexts['k']} 名",
            file=err,
        )
    else:
        print("參考文字：必要段落的主要位置（正確段落對照組）", file=err)
    print(
        f"題數：{summary['questions']}，回答 {summary['answers']}，"
        f"失敗 {summary['errors']}，略過 {len(summary['skipped'])}，"
        f"不作答 {len(summary['excluded'])}，到達生成上限 {summary['truncated']}",
        file=err,
    )
    # 拒答（finish_reason 為 refusal，雲端 adapter 才有）算回答、不算失敗；有才印，
    # summary 的欄位不變，fake 與 ollama 的輸出格式也就不變
    refusals = [r for r in report["results"] if r["finish_reason"] == "refusal"]
    if refusals:
        print(
            f"拒答 {len(refusals)} 題（算在回答裡）："
            + "、".join(f"{r['id']}（{r['variant']}）" for r in refusals),
            file=err,
        )
    if summary["questions"] == 0:
        print(
            "沒有符合條件的題目：預設只跑 ready 的題目，"
            "要跑 draft 的題目請加 --status draft。",
            file=err,
        )
    latency = summary["latency_s"]
    if latency["mean"] is not None:
        print(
            f"延遲（秒）：平均 {latency['mean']:.2f}，中位數 {latency['median']:.2f}，"
            f"最大 {latency['max']:.2f}；token：prompt {summary['prompt_tokens']}，"
            f"completion {summary['completion_tokens']}",
            file=err,
        )
    for result in report["results"]:
        if result["error"] is not None:
            print(
                f"失敗 {result['id']}（{result['variant']}）：{result['error']}",
                file=err,
            )


def _read_report(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise _UsageError(f"{path} 不是合法的 JSON：{error}") from error
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise _UsageError(f"{path} 不是 score 的輸出（format 應為 {FORMAT}）")
    return data


def _parse_params(
    raw: str | None, option: str = "--retriever-params"
) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        params = json.loads(raw)
    except json.JSONDecodeError as error:
        raise _UsageError(f"{option} 不是合法的 JSON：{error}") from error
    if not isinstance(params, dict):
        raise _UsageError(f"{option} 要是 JSON 物件")
    return params


def _write_json(data: Any, out: Path | None) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if out is None:
        sys.stdout.write(text)
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"已寫入 {out}", file=sys.stderr)


def _print_score_summary(report: dict[str, Any]) -> None:
    """彙總印到 stderr，stdout 只留 JSON。"""
    dataset = report["dataset"]
    summary = report["summary"]
    err = sys.stderr
    print(
        f"評測集：{dataset['name']} {dataset['version']}（{dataset['split']}，"
        f"sha256 {dataset['sha256'][:12]}…）設定雜湊 {report['config_hash'][:12]}…",
        file=err,
    )
    print(
        f"題數：{summary['questions']}，無答案題不計分 "
        f"{len(summary['excluded_unanswerable'])} 題",
        file=err,
    )
    for variant, data in summary["variants"].items():
        print(f"[{variant}] n = {data['n']}", file=err)
        for key, metric in data["metrics"].items():
            parts = []
            for t in report["config"]["thresholds"]:
                recall = metric[threshold_key(t)]["recall"]
                shown = "—" if recall is None else f"{recall:.3f}"
                parts.append(f"門檻 {t}：{shown}")
            print(f"  recall {key:<12} " + "  ".join(parts), file=err)


def _load_callable(spec: str, option: str) -> Callable[..., Any]:
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise _UsageError(f"{option} 的格式是「模組:函式」：{spec!r}")
    try:
        target = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as error:
        raise _UsageError(f"載入 {option} {spec!r} 失敗：{error}") from error
    if not callable(target):
        raise _UsageError(f"{option} {spec!r} 不是可呼叫的函式")
    return target


def _load_provider(spec: str) -> TextLayerProvider:
    return _load_callable(spec, "--text-layers")


def _print_report(path: Path, report: Report) -> None:
    print(f"檔案：{path}")
    if report.file_sha256:
        print(f"sha256：{report.file_sha256}")

    dataset = report.dataset
    if dataset is None:
        print("結構有錯誤，split、配額與位置都沒有檢查。")
    else:
        meta = dataset.meta
        print(f"評測集：{meta.name} {meta.version}（schema {meta.schema}）")
        statuses = [question.status for question in dataset.all_questions]
        print(
            f"題數：{len(statuses)}（draft {statuses.count('draft')}、"
            f"ready {statuses.count('ready')}、retired {statuses.count('retired')}）"
        )
        print("各類型的題數／配額（不含 retired）：")
        for count in count_by_type(dataset):
            quota = count.quota
            print(
                f"  {count.type:<13} 總數 {count.total}/{quota.total}"
                f"  dev {count.dev}/{quota.dev}  test {count.test}/{quota.test}"
            )
        if report.positions_checked:
            print("位置：已對照文字層檢查。")
        else:
            print("位置：沒有提供文字層（--text-layers），未對照文字層檢查。")

    if report.issues:
        print()
    for issue in report.issues:
        print(issue)
    print()
    verdict = "通過" if report.ok else "未通過"
    print(
        f"結果：{verdict}（{len(report.errors)} 個錯誤、{len(report.warnings)} 個警告）"
    )
