"""評測框架：評測集的格式定義、loader、validator，以及範圍覆蓋的檢索評分。

用法見同目錄的 README.md；格式依 docs/adr/0001-eval-dataset-format.md。
"""

from .answer import AnswerAborted, AnswerConfig, AnswerError, run_answers
from .evaluate import (
    ChunkProvider,
    EvalConfig,
    Retriever,
    SanityError,
    evaluate,
    sanity_check,
)
from .issues import Issue
from .loader import DatasetError, load_dataset
from .schema import (
    QUOTAS,
    SCHEMA_VERSION,
    Dataset,
    DatasetMeta,
    Document,
    OldAnswer,
    Passage,
    Position,
    Question,
    Quota,
    Source,
)
from .scoring import (
    THRESHOLDS,
    Cutoff,
    Required,
    ResultError,
    Retrieved,
    Span,
    parse_results,
    score_cutoff,
)
from .stats import PairedComparison, exact_mcnemar, paired_compare
from .textlayer import PageSpan, TextLayer, TextLayerProvider, span_check, text_sha256
from .validator import Report, TypeCount, count_by_type, validate_file, validate_raw

__all__ = [
    "QUOTAS",
    "SCHEMA_VERSION",
    "THRESHOLDS",
    "AnswerAborted",
    "AnswerConfig",
    "AnswerError",
    "ChunkProvider",
    "Cutoff",
    "EvalConfig",
    "PairedComparison",
    "Required",
    "ResultError",
    "Retrieved",
    "Retriever",
    "SanityError",
    "Span",
    "evaluate",
    "exact_mcnemar",
    "paired_compare",
    "parse_results",
    "run_answers",
    "sanity_check",
    "score_cutoff",
    "Dataset",
    "DatasetError",
    "DatasetMeta",
    "Document",
    "Issue",
    "OldAnswer",
    "PageSpan",
    "Passage",
    "Position",
    "Question",
    "Quota",
    "Report",
    "Source",
    "TextLayer",
    "TextLayerProvider",
    "TypeCount",
    "count_by_type",
    "load_dataset",
    "span_check",
    "text_sha256",
    "validate_file",
    "validate_raw",
]
