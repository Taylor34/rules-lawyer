"""檢查結果的資料結構。"""

from dataclasses import dataclass
from typing import Literal

type Severity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class Issue:
    """一筆檢查結果。

    `code` 是固定的代號（清單見 README.md），測試與工具用它判斷，不比對訊息文字。
    `where` 是欄位路徑，例如 `questions[w40k-003].evidence[#2].alt[#1].check`；
    `[#n]` 代表陣列的第 n 項（從 1 起算）。
    """

    severity: Severity
    code: str
    where: str
    message: str

    def __str__(self) -> str:
        label = "錯誤" if self.severity == "error" else "警告"
        return f"{label} [{self.code}] {self.where}：{self.message}"
