# 貢獻指南

專案的開發規則統一寫在 [CLAUDE.md](CLAUDE.md)，人與 agent 遵守同一份，這裡不重複，避免兩邊不一致。

| 想知道 | 看 CLAUDE.md 的 |
|---|---|
| 分支、PR、合併流程 | 「Git 工作流程」 |
| commit 訊息格式、語言 | 「慣例」 |
| 評測集、語料、依賴方向等限制 | 「規則」 |
| 目錄用途 | 「目錄」 |

## 快速摘要

1. 從 `develop` 開分支，不直接 commit 到 `main` 或 `develop`。分支命名 `<類型>/<gid>-<簡述>`，commit 加 `Asana-Task: <gid>` trailer。
2. 完成後發 PR 到 `develop`，由人審查後合併。
3. 不修改 `eval/dataset/`，語料不進版控。
