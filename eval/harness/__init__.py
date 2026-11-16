"""評測框架：評測集的格式定義、loader 與 validator。

用法見同目錄的 README.md；格式依 docs/adr/0001-eval-dataset-format.md。
"""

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
from .textlayer import PageSpan, TextLayer, TextLayerProvider, span_check, text_sha256
from .validator import Report, TypeCount, count_by_type, validate_file, validate_raw

__all__ = [
    "QUOTAS",
    "SCHEMA_VERSION",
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
