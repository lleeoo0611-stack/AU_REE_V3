# R155 保留原報資源估算年月

研究截日 **2026-12-01（Asia/Taipei）**。候選 `c4fa52e1097876d6cdad8c342bd7abc0af075e84d8de7eaa2c54e8ee2aecfe82`。核對 **93 案、4,185 格**，Census 展示有值 **1,372 → 1,374**。

| 專案 | 展示值 | 原件定位 |
|---|---|---|
| Avonbank | `Dec-17` | Austrade 2026 年 3 月版第 46 頁，1% THM 截值的 Mineral Resources 表。[原件第 46 頁](https://international.austrade.gov.au/content/dam/austrade-assets/international/documents/reports/critical-minerals/australian-critical-minerals-prospectus-march-2026.pdf#page=46) |
| Fingerboards | `Aug-22` | 同版第 36 頁，A$5/t 礦口價值截值的 Mineral Resources 表。[原件第 36 頁](https://international.austrade.gov.au/content/dam/austrade-assets/international/documents/reports/critical-minerals/australian-critical-minerals-prospectus-march-2026.pdf#page=36) |

以已核驗的同版資源表格錨點讀取原報年月。展示證據逐格保存物理頁、行號、來源 SHA 與日期精度。原報年份縮寫保留在展示欄，正規化日曆欄為空。Ore Reserves、公告月及不同資源年月互相矛盾的原件候選依原規則留待核驗。PyMuPDF 獨立核對兩個月份在原件實體頁上的位置。

新取得的 Austrade PDF 另載 Avonbank 的 December 2017，以及不同截值、不同量值的 Fingerboards April 2026 估算。PDF SHA-256 為 `b4a6dab8986c33b71972340e9571daa9a8cc2a8d453a189ecc7a8bd1de3be202`，在研究截日後取得。官方發布詳情路徑回傳 302 並受現行取得規則限制。封存可用性查詢找不到 PDF 的歷史擷取，落地頁最接近的封存版是 2026-06-16。新 PDF 保存在候選來源 CAS，現行展示引用 3 月版。[新版 PDF](https://international.austrade.gov.au/content/dam/austrade-assets/international/documents/reports/critical-minerals/australian-critical-minerals-prospectus-november-2026.pdf) · [取得與封存查詢收據](census_austrade_edition_intake_r155.json)

兩份離線 CAS 重播的六項產物逐位元一致，耗時 92.226／92.987 秒，峰值 RSS 448,200／442,940 KiB。本地 1,025 項測試中 900 項通過、125 項環境選配跳過。Chromium 桌面與手機核對縮寫年月、原件連結及 93 案清冊。NdPr 的回讀移至已審查資源範圍的投影入口，本輪逐格核對確認既有 NdPr 結果相等。91 筆正式值及血緣逐位元一致，MCDA 有 9 個可比較鍵、2 案完整 R1＋S1。內部靜態依賴 950、循環 0、最大 AST 分支 49、跨模組重複群組 4，`tools/` 淨增 0。

尚空白 **2,811 格**，包括 1,708 格待證據綁定、429 格待欄義核驗、540 格已記錄資料缺口、134 格已記錄主機阻擋。正式 F2／F4 仍缺固定 CAS 物件，F5 仍欠獨立故障域驗證。F0、F1、F3 的最新正式完整情境未執行。

[逐格差異](census_reported_estimate_months_delta_r155.json.gz) · [空格清冊](census_remaining_cells_r155.json.gz) · [輪次摘要](round_summary_r155.json) · [阻礙預報](blocker_forecast_r155.json)
