"""評測集 loader：讀檔、檢查、回傳 `Dataset`。

載入時會跑 validator 的結構與規則檢查（不需要文字層），有錯誤就不回傳資料，
避免實驗用到格式不對的評測集。位置檢查需要文字層，請另外執行 validator。

回傳的 `Dataset` 用 `select()` 取題目：預設只給 dev、只給 `ready`；
要讀 test 必須明確寫 `split="test"`（ADR-0001 第 6 節）。
"""

import os

from .schema import Dataset
from .validator import Report, validate_file

# 例外訊息最多列出幾筆錯誤；完整清單在 `DatasetError.report`
_MAX_LISTED = 10


class DatasetError(ValueError):
    """評測集檔案沒有通過檢查。`report` 是完整的檢查結果。"""

    def __init__(self, path: str | os.PathLike[str], report: Report) -> None:
        self.report = report
        errors = report.errors
        lines = [f"{os.fspath(path)} 沒有通過檢查（{len(errors)} 個錯誤）："]
        lines += [f"  {issue}" for issue in errors[:_MAX_LISTED]]
        if len(errors) > _MAX_LISTED:
            lines.append(f"  …其餘 {len(errors) - _MAX_LISTED} 個省略")
        super().__init__("\n".join(lines))


def load_dataset(path: str | os.PathLike[str]) -> Dataset:
    """讀取並檢查一個評測集檔案。

    有錯誤時丟出 `DatasetError`；讀不到檔案時丟出 `OSError`。
    回傳的 `Dataset.file_sha256` 是檔案內容的 sha256。
    """
    report = validate_file(path)
    if not report.ok or report.dataset is None:
        raise DatasetError(path, report)
    return report.dataset
