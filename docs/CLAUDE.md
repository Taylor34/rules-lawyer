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
- 有狀態的文件（例如 ADR）在開頭寫一行 `- 狀態：<值>`，索引會顯示為標籤並可依狀態篩選；程式碼區塊內的不算。
- 索引顯示的更新日期由 `index.py` 決定，不需手動填寫：內容沒變就沿用原日期，內容有變就記為重新產生當天。
- 文件之間用相對路徑連結（例如 `[ADR](adr/README.md)`），索引頁會轉成頁內導覽。
- 連到標題用 GitHub 的錨點寫法（例如 `[token](#token)`、`[MRR](eval-metrics.md#mrr)`）：錨點是標題轉小寫、去掉標點、空白換成連字號，同名標題第二個起加 `-1`、`-2`。索引頁用同一套規則產生錨點，GitHub 與索引頁都能跳到該標題。
- 圖表：
  - 簡單的流程用 Mermaid，寫在 ` ```mermaid ` 程式碼區塊裡，GitHub 與索引頁都會畫成圖。索引頁從 CDN 載入 Mermaid，離線時顯示原始碼。
  - 需要控制版面的圖（多條線並排、跨區連線）用 SVG 檔，放 `docs/img/`，以 `![說明](img/檔名.svg)` 引用。Mermaid 是自動排版，這類圖排不好。
  - SVG 檔要能獨立顯示：樣式寫在檔案內、有底色，並以 `prefers-color-scheme` 提供深色版。
  - 不在 Markdown 裡內嵌 HTML 或 SVG：GitHub 會過濾掉。
- 子目錄放一份 `README.md` 說明該目錄用途，索引會把它排在該目錄第一個。
- `CLAUDE.md` 不列入索引。
