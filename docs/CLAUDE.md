# docs/ 規則

## 文件索引

- `index.html` 是 docs/ 所有 Markdown 文件的索引頁，由 `index.py` **自動產生，不得手動修改**。
- 新增、修改、刪除、搬移 docs/ 下的 `.md` 後，必須讓 `index.html` 保持最新：
  - 用 Write／Edit 工具改 `.md` 時，`.claude/settings.json` 的 PostToolUse hook 會自動執行 `index.py`，不需另外處理。
  - 用其他方式異動（例如 `git mv`、`rm`、腳本產生檔案），hook 不會觸發，要手動執行：`python3 docs/index.py`。
- commit 前執行 `python3 docs/index.py --check` 確認索引為最新；過期時 exit 1。
- `index.html` 與 `.md` 一起 commit。
- 要改索引頁的外觀或行為，改 `index.py` 裡的範本後重新產生，不要改 `index.html`。

## 撰寫規則

- 一律使用 Markdown（`.md`），檔名用小寫英文加連字號。
- 第一行寫 `# 標題`：索引用它當文件標題，沒有時改用檔名。
- 標題後第一段一般文字會成為索引中的摘要，寫成一句說明這份文件管什麼。
- 文件之間用相對路徑連結（例如 `[ADR](adr/README.md)`），索引頁會轉成頁內導覽。
- 子目錄放一份 `README.md` 說明該目錄用途，索引會把它排在該目錄第一個。
- `CLAUDE.md` 不列入索引。
