# R154 原報資源總列的 NdPr

研究截日 **2026-12-01（Asia/Taipei）**。候選 `7d03cdf77b51f472f0833f6736f9ea04cea16a7a72fee032130e9368fb32041d`。核對 **93 案、4,185 格**，Census 展示有值 **1,369 → 1,372**。

| 專案 | 原報值 | 量測角色與原件 |
|---|---|---|
| Nolans Bore | **26.4% of TREO** | 2017-06-07 資源 Figure 1 的 Total 列。表後明示比例的分子為 Nd₂O₃＋Pr₆O₁₁、分母為 TREO。[原件第 2 頁](https://announcements.asx.com.au/asxpdf/20170607/pdf/43jsp1xldvw6rk.pdf#page=2) |
| Circle Valley | **220 ppm** | 2023-06-14 資源 Table 1 的 Total 列。原報表後定義 NdPr 為 Nd₂O₃＋Pr₆O₁₁。[原件第 2 頁](https://announcements.asx.com.au/asxpdf/20230614/pdf/05qml2ywjd3z1v.pdf#page=2) |
| Yangibana | **0.32%** | Table 2 標示 2023 年 10 月的專案資源總列。直接讀取 `% Nd2O3+Pr6O11` 欄。[原件第 14 頁](https://hermes-cdn.investorhub.com/announcement-pdfs/asx/7763164.pdf?v=63957978608#page=14) |

既有版次、Temporal Gate 與具名資源聲明約束表格範圍。欄頭、單位、Total 列及必要的物種定義須在同一張表的界線內。三筆原報值由 PyMuPDF 獨立核對實體座標。Circle Valley 的敘述段落另用了「metal」，本輪採用具有明確氧化物註解的表格品位。Cummins Range 的比例線索出自其他版次，Brockman 的同頁資源表缺對應欄位，Yin 的比例線索屬試驗精礦，均保持待核驗。

初步回讀覆蓋 NdPr 欄當時缺值的 90 案，既有清冊可讀 220 筆 PDF 版次、10,662 頁，39 筆版次在使用的 CAS 中缺 PDF，找到 53 筆頁面線索。這些計數以登錄版次為單位，包含同 SHA 的重複登錄。三筆新增資料各自帶原件 SHA、欄位定位、物種及量測角色。91 筆正式值和血緣逐位元一致，MCDA 維持 9 個比較鍵及 2 案完整 R1＋S1。

兩份離線 CAS 重播六項產物逐位元一致，耗時 94.581／93.997 秒，峰值 RSS 460,148／459,444 KiB。1,024 項本地測試中 899 項通過、125 項為環境選配跳過。Chromium 桌面與手機核對三筆資料的展示單位及原件證據。內部靜態依賴 949 → 950，循環 0，最大 AST 分支 49，跨模組重複群組 4，`tools/` 淨增 0。

尚空白 **2,813 格**，包括 1,710 格待證據綁定、429 格待欄義核驗、540 格已記錄資料缺口、134 格已記錄主機阻擋。F2／F4 仍缺正式重播的固定 CAS 物件，F5 仍欠獨立故障域驗證。F0、F1、F3 的最新正式完整情境未執行。

[逐格差異](census_reported_ndpr_delta_r154.json.gz) · [空格清冊](census_remaining_cells_r154.json.gz) · [輪次摘要](round_summary_r154.json) · [阻礙預報](blocker_forecast_r154.json)
