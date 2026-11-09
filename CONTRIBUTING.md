# 貢獻指南

## 分支

| 分支 | 用途 |
|---|---|
| `main` | 穩定版本，只從 `develop` 合併進來 |
| `develop` | 開發主線，功能分支從這裡開出、合併回這裡 |
| `feature/<名稱>` | 新功能 |
| `fix/<名稱>` | 修正錯誤 |
| `docs/<名稱>` | 文件 |

分支名稱用小寫英文加連字號，例如 `docs/setup-structure`。

## Commit 訊息

格式：`<類型>: <簡短說明>`

| 類型 | 用途 |
|---|---|
| `feat` | 新功能 |
| `fix` | 修正錯誤 |
| `docs` | 文件 |
| `refactor` | 重構，不改行為 |
| `chore` | 雜項，例如設定、相依套件 |

例：`docs: 建立文件目錄結構`

## 合併流程

1. 從 `develop` 開分支。
2. 完成後發 Pull Request 到 `develop`。
3. 審查通過後合併，並刪除該分支。

## 文件

文件放在 [docs/](docs/)，結構與撰寫規則見 [docs/README.md](docs/README.md)。
