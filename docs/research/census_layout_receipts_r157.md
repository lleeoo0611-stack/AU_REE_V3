# R157 同版原件的表格綁定重播

研究截日為 **2026-12-01（Asia/Taipei）**。逐格對照 R156 的 93 案、4,185 格，候選 `d73d735f625fb52baa77f6e74c55e52fc35cbfef0a3e8d316b29e3baba3f6f47` 的展示有值由 **1,376 增至 1,381**。

| 專案 | 展示差異 |
|---|---|
| Mangaroon — Yin | 補估算範圍及 `0.20 % TREO` 邊界品位。[原件第 11 頁](https://hermes-cdn.investorhub.com/announcement-pdfs/asx/5449464.pdf?v=63941956896#page=11) |
| West Arunta — Luni | 補 MRE 狀態、估算範圍及 `> 0.25 % Nb2O5` 邊界品位。[原件第 40 頁](https://announcements.asx.com.au/asxpdf/20261118/pdf/076qf44chzh356.pdf#page=40) |
| Wimmera — Iluka WIM100 | 範圍更新為原報 2026 年資源估算表。`1.0 % HM` 保持數值和基準，證據定位由組成表轉至同版資源表。[發行人公佈的同 SHA 文件第 3 頁](https://www.iluka.com/media/0o0novln/29jan26-wim100-mineral-resource-estimate-increase.pdf#page=3) |

本次核驗五案的同版取件鏈，重播 12 個原表位置。既有綁定仍以凍結的取得收據核驗原始表格，展示證據另記錄現用取得收據。原件 SHA、來源定位、專案歸屬和截日資格均須相符。不同版本的表格維持各自的綁定。PyMuPDF 另核對變動欄格的標題及截值。既有 91 筆正式值和血緣逐位元相等，9 個 MCDA 可比較鍵及 2 案完整 R1＋S1 保持相等。

兩次冷重播的六項產物逐位元相等，耗時 99.534／99.649 秒，峰值 RSS 448,040／449,228 KiB。全套本機測試共 1,028 項，903 項通過，125 項選配跳過。Chromium 四種桌面、手機及網路情境均載入 93 案並打開三案截值證據。靜態相依 952、循環 0、最大 AST 分支 49、重複群組 4，`tools/` 淨增 0。

剩 **2,804 格**，1,701 格待證據綁定、429 格待欄義核驗、540 格沿用資料缺口、134 格沿用來源主機阻擋。F2／F4 仍缺固定 CAS 物件，F5 仍缺獨立故障域。F0、F1、F3 的最新正式完整情境未執行。[逐格差異](census_layout_receipts_delta_r157.json.gz) · [餘項清冊](census_remaining_cells_r157.json.gz) · [阻礙預報](blocker_forecast_r157.json) · [輪次摘要](round_summary_r157.json)
