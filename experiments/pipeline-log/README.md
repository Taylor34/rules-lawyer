# pipeline 行為數據

- Asana 任務：T06 pipeline 行為數據匯出腳本（GID 1220413676312650）
- 定義與用途：[docs/plan.md](../../docs/plan.md) 2.3「pipeline 行為數據」、4.2「Milestone check」

這個目錄的 JSONL 由 `scripts/export_pipeline_log.py` 產生，**不要手動修改**。要更新就重跑腳本，整個檔案會被覆寫：

```sh
python3 -I scripts/export_pipeline_log.py
```

**JSONL 預設不在版控裡**：由人在 milestone check 時自己跑，要不要 commit 也由人決定。`tasks.jsonl` 含審閱紀錄的「筆記」全文，commit 前先讀過，有不該進版控的內容就不要 commit。

| 檔案 | 一筆代表 | 來源 |
|---|---|---|
| `tasks.jsonl` | 專案內的一張任務 | Asana 評論 |
| `runs.jsonl` | 一次 `claude -p` | 本機 log `~/.asana-pipeline/logs/` |

欄位說明、清除姓名與 email 的規則見 [scripts/README.md](../../scripts/README.md) 的「export_pipeline_log.py」一節。

## 使用時要注意

- **匯出時沒有過濾任務類型。** 專案內每張任務都在 `tasks.jsonl`；統計 pipeline 數據時，用 `tags` 只留 `agent` 任務（plan.md 第 2 節）。
- **「一次通過」要自己判斷**，腳本沒有算。依 plan.md 2.3 的定義，需要同時看 `verdicts[0]` 是不是 `PASS`，以及審閱紀錄是否表示合併前不需要修改。
- **`fail_count` 是整張任務的 FAIL 次數**，從評論計算，不受中途交給人影響。
- **兩個檔的時間基準不同**：`tasks.jsonl` 是 UTC，`runs.jsonl` 是執行 pipeline 那台機器的本地時間（沒有時區）。
- **`runs.jsonl` 只有常駐模式的執行紀錄。** 互動模式或單一任務模式做的任務不會寫 log，在這裡沒有紀錄，但評論仍在 `tasks.jsonl`。
- **匯出時還在執行的那一次**，`ended_at`、`exit_code`、`outcome` 等欄位是 `null`，下次匯出才會補上。
- 這是快照：內容是匯出當下的狀態。有 commit 的話，匯出時間看 git 歷史。
