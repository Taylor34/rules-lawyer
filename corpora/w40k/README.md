# corpora/w40k

Warhammer 40,000 語料的設定與盤點（T07，2026-11-12）。語料本身放在 `data/w40k/`，不進版控；這裡只放來源、版本、生效日與 sha256。

| 檔案 | 內容 |
|---|---|
| `corpus.toml` | 語料設定草案：每份文件的來源、版本、生效日、角色（primary／distractor）、路徑、sha256 |
| `SHA256SUMS` | `data/w40k/` 下所有語料檔的 sha256（`sha256sum -c` 格式） |
| `snapshots/*.json` | Wahapedia 快照的 manifest 副本：逐檔 URL、大小、sha256、列數 |

## 盤點

| 類別 | 文件 | 來源 | 版本 | 生效日 | 角色 |
|---|---|---|---|---|---|
| 核心規則 | 11th Core Rules | 官方 PDF | 2026-06-01（上架日；PDF 未印版次） | 2026-06-01 | primary |
| FAQ／勘誤 | Universal Rules Updates | 官方 PDF | 1.1 | 2026-08-26 | primary |
| 數據卡 | Wahapedia 11th 匯出（25 陣營、1513 張 datasheet） | Wahapedia CSV（非官方） | Last_update 2026-10-30 22:19:16 | 不適用 | primary |
| 干擾（舊版） | 10th Core Rules | 官方 PDF（Asana 附件） | 2023-05-31（PDF metadata） | 未確認 | distractor |
| 干擾（舊版） | Wahapedia 10th 匯出（26 陣營、1712 張 datasheet） | Wahapedia CSV（非官方） | Last_update 2026-06-13 12:02:41（已停止更新） | 不適用 | distractor |

### 這次沒有納入的文件

| 文件 | 原因 |
|---|---|
| Balance Dataslate | 2026-11-12 查 Warhammer Community 官方下載區（40k，英文，共 39 份）沒有這份文件。第三方報導提到 2026-09 的 v1.3，但沒有找到官方檔案，未確認。第一版不納入，留作語料更新 |
| Munitorum Field Manual | 11th 改成線上頁面，不再提供 PDF。點數已包含在 Wahapedia 的 `Datasheets_models_cost.csv` |
| Faction Pack（各陣營） | 官方下載區有 2026-09-30、2026-10-14 的更新版。第一版不納入：第一版目標是建立可疊代的語料，不追求最新；之後當作「RAG 語料更新」的依據（新增文件、標記生效日、驗證版本過濾） |

## 下載與驗證

```sh
# Wahapedia 快照（已存在的快照會略過，不會覆蓋）
python3 -I scripts/wahapedia_snapshot.py

# 驗證 data/w40k/ 的檔案與記錄一致
cd data/w40k && sha256sum -c ../../corpora/w40k/SHA256SUMS
```

官方 PDF 沒有下載腳本，URL 記在 `corpus.toml` 的 `source_url`。10th Core Rules 只能從 T07 的 Asana 附件取得。

## 授權

- 官方 PDF 與 Wahapedia 資料的版權屬於原權利人，只放在 `data/`，不進 repo。
- Wahapedia 匯出頁沒有正式授權條款，只建議標註「powered by Wahapedia」；demo 時要標註來源。
