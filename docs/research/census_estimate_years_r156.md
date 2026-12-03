# R156 原報資源估算年份

研究截日為 **2026-12-01（Asia/Taipei）**。逐格對照 R155 的 93 案、4,185 格，候選 `a246966aa1c38a5478018a1616b5531ff5226a73ed6902f4c6afa31f3764ada4` 的展示有值由 **1,374 增至 1,376**。

| 專案 | 原件的估算標題 | 展示值 |
|---|---|---|
| Koppamurra | 第 28 頁 Table 3，Global Mineral Resource estimate for the Koppamurra Project 2026。[ASX 原件](https://announcements.asx.com.au/asxpdf/20260625/pdf/070zynmdxyzqzd.pdf#page=28) | `2026` |
| Wimmera — Iluka WIM100 | 第 3 頁 Table 1，2026 WIM100 Mineral Resource estimate。同頁另列 2024 年舊版。[ASX 原件](https://announcements.asx.com.au/asxpdf/20260129/pdf/06vp24p9b4nzmq.pdf#page=3) | `2026` |

年份綁定重用同一資源表範圍驗證器。兩格均保留來源 SHA、實體頁、行號、原文及 Temporal Gate 判定 ID，正規化日期欄維持空白。Koppamurra 舊表格綁定的取得收據與本次實際採用的同 SHA 收據不同。WIM100 舊表格綁定使用另一個 SHA。本次各自讀回實際核驗的 ASX 版次，原表數字及舊綁定保持原樣。WIM100 的同版公告日與舊估算引文仍待原始更新公告上界規則核驗。

PyMuPDF 獨立定位標題及年份。兩次冷重播的六項產物逐位元相等，耗時 99.317／99.167 秒，峰值 RSS 447,804／442,276 KiB。全套本機測試共 1,027 項，902 項通過，125 項因選配環境跳過。四種 Chromium 桌面、手機及網路情境均可載入 93 案並查閱兩格證據。91 筆正式值與血緣逐位元一致，9 個 MCDA 可比較鍵及 2 案完整 R1＋S1 不變。靜態相依 950 → 952，循環與跨模組私有引用均為 0，最大 AST 分支 49，重複群組 4，`tools/` 淨增 0。

剩 **2,809 格**，1,706 格待證據綁定、429 格待欄義核驗、540 格沿用資料缺口、134 格沿用來源主機阻擋。正式 F2／F4 仍缺固定 CAS 物件，F5 仍缺獨立故障域。F0、F1、F3 的最新正式完整情境未執行。[逐格差異](census_estimate_years_delta_r156.json.gz) · [餘項清冊](census_remaining_cells_r156.json.gz) · [阻礙預報](blocker_forecast_r156.json) · [輪次摘要](round_summary_r156.json)
