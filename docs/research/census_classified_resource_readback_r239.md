# 分類資源量原件核驗

研究截日為 2026-12-01（Asia/Taipei）。候選 `b9bf60bdd246417c96e8479ea75353d22a81d551b3c8723d8bd9a43ad192770b`。

- 逐格比對 4,185 格，有值 1,552 → **1,553**。新增 **1**、僅改判 **0**。Mangaroon Yin 展示 Measured＋Indicated 原報 **26.3 Mt**。發行人同版公告第 17 頁原句由第 11 頁 Table 4 的分類礦量小計支持，截值為 0.20% TREO。91 筆正式值、9 個 MCDA 比較鍵及 2 案完整 R1＋S1 相同。
- 同句列出的 M&I 1.04% TREO 低於同截值小計驗算的 1.0770%–1.0888%。不填入有衝突的品位，也不把驗算區間當成原報值。合計含量欄仍無合格原報值及正式衍生血緣。
- 目標欄群 296 格，讀取 125 份固定 PDF、5,278 頁，共找到 288 個不同原生位置，涉及 133 格。仍空白 2,632 格，其中 1,604 格尚非資料缺口或主機阻擋。公開來源另取得一份 ASX 年報，發行人索引回傳受限的轉址。新取得原件只用於核對，採納值使用 CAS 既有同版公告。

| 逐格診斷 | 格數 |
| --- | ---: |
| `NATIVE_POSITION_NOT_ESTABLISHED` | 163 |
| `TABLE_LAYOUT` | 114 |
| `STATEMENT_QUALIFIERS` | 9 |
| `RESOURCE_SCOPE` | 4 |
| `AGGREGATE_CLASS` | 3 |
| `PRESENT` | 1 |
| `GRADE_CONFLICT` | 1 |
| `REPORTED_COMBINED_QUANTITY_UNBOUND` | 1 |

本輪距 50 格目標差 49。原生定位尚未建立者保留開放。可具體追查的下一批包括 Charley Creek：第 7 頁的分類合計有多層表頭，第 27–28 頁載明每噸美元截值及使用條件。若估算和適用截值可重播綁定，該案已登錄的 Indicated 範圍最多再開 3 格。

雙離線重播各 118.619 與 119.661 秒，RSS 各 465.4 與 471.0 MiB，六件產物逐位元相同。1,037 項本機測試通過，123 項選配跳過。四項 Chromium 檢查通過。F2、F4、F5 受阻，F0、F1、F3 未執行。

[重播和逐格差異](round_summary_r239.json) · [分類資源 296 格核驗清冊](census_classified_resource_funnel_r239.json.gz)
