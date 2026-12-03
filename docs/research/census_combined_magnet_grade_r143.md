# R143 Splinter Rock 原報磁性氧化物品位

截日 **2026-12-01（Asia/Taipei）**。候選 `7a42c4ad22ffe0096fc429b123aaa1233684c2d40dbc8559348aba1058b8f569`。93 案、4,185 格逐一比對。展示由 **1,316 增至 1,317**，只改動 Splinter Rock 的 `magnet_reo` 一格。

發行人 2024 年 5 月 29 日公告 SHA `56b1bb55bef057af81a1d31faa701e69bef70c9eb95fc7d46ffd1174f5186ca9`。第 2 頁表 1 在 `Indicated & Inferred` 的 `Total` 列、`1,000 ppm TREO` 截值下列印磁性氧化物品位 **307 ppm**。同一列有另一欄 **22.9% MREO/TREO**。程式按原報欄位及單位定位 ppm，並保存原件定義 `Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3` 及同份候選的資源聲明識別。獨立 PyMuPDF Oracle 分別按原件第 2 頁總列及第 3 頁相同截值的比較列檢驗兩個不同欄位的物理位置。程式沒有把跨列的分級數字相加。來源 SHA、頁碼、引文及項目分類均在逐格收據。[發行人公告](https://announcements.asx.com.au/asxpdf/20240529/pdf/06417k4y9k396s.pdf)

91 筆正式值的逐筆驗證 CSV 完全相同。9 個 MCDA 可比較鍵及 2 個 R1＋S1 完整案均維持。新增零正式觀測。單元測試覆蓋欄位移動、單位錯置、類別替換、其他範圍及來源引文字面不符。1,002 項測試，877 項通過、125 項環境選配測試跳過。Chromium 以桌面與手機寬度打開數值與原件證據。依賴圖無新增模組，最大 AST 分支分數維持 49，`tools/` 淨增零。

2,868 格仍空白，其中 1,743 格待查證證據綁定，450 格待查欄義；541 格記錄資料缺口，134 格記錄主機阻擋。固定上市清冊物件仍缺，F2、F4 維持受阻。F0、F1、F3 未重跑最新正式情境。F5 仍缺獨立備份故障域。正式發布維持受阻。[逐格差異](census_combined_magnet_grade_delta_r143.json.gz) · [輪次摘要](round_summary_r143.json)
