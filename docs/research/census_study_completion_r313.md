# R313 最近完成研究的全欄回讀

截日 2026-12-01（Asia/Taipei）。新增有值 **0 格**，診斷關卡改判 **1 格**，網站原因改判 **0 格**。候選仍有 1,667／4,185 格，91 筆正式值、9 個 MCDA 比較鍵及 2 個完整 R1＋S1 案。

以已入庫來源數排序，磁性稀土調查後，「最近完成研究」與 NdPr 各有 64 個可優先回讀的缺格。本輪覆蓋最近完成研究 71 個缺格，包括另外 7 格。使用原件 CAS A、B 及五份有固定 SHA 的補充 PDF 各讀回 178 份原件、6,840 頁。七個原生空頁經 OCR 後仍有兩頁無文字，收據保留頁碼與來源。六筆已知未讀來源參照也保留。新定位器找出八處明確完成句，兩處是 Fingerboards 的同一項 PFS；其餘六處的專案範圍不適用。判定沿用既有研究契約。

| 專案 | 原件與阻礙 |
|---|---|
| Fingerboards | 發行人 11 月 30 日的年報第 6、11 頁確認 PFS 完成，DFS 仍處於規劃。年報缺 PFS 完成日期與實際研究結果。政府原件第 36 頁報告修訂項目於 2026 年 8 月完成 PFS，須取得截日前相同版次的公開證據。上一年度的 Completed 註記指向開始研究的里程碑。 |
| Goschen Area 1 | 後續發行人公告指向 2023 年 DFS。3 月原始 DFS 第 11 頁同時涵蓋 Area 1 和 Area 3，4 月 2025 更新亦屬整體。個別 Area 1 須有獨立範圍證據。 |
| Nowie | VHM 年報第 46 頁的 DFS 完成句屬 Goschen，第一關更新為專案範圍。 |

首道阻礙分布為 LOCATOR 32 格、EVIDENCE 17 格、PROJECT_SCOPE 10 格、PUBLICATION_DATE 6 格、COLUMN_ROLE 4 格、RESOURCE_STATEMENT 1 格、ORIGINAL 1 格。新增 50 格目標差 50 格。Fingerboards 若取得合格版次或具日期的發行人原件，以及 Goschen 若取得 Area 1 單獨發表結果，最多各解鎖 1 格。其他欄依已入庫數接續處理。[Fingerboards 發行人說明](https://www.gippslandcriticalminerals.com/news/gcm-releases-year-4-annual-report/) · [Goschen 2023 DFS](https://announcements.asx.com.au/asxpdf/20230328/pdf/45n3b9kh3znw10.pdf#page=11)

相同原件集測得基準 40.55 秒，新增定位後兩份 CAS 為 37.91／39.17 秒，峰值 84.4 → 84.7 MiB。雙展示冷重播 120.50／120.77 秒、六件指紋與 R310 完全相同。Chromium 桌面與手機通過，獨立 PyMuPDF 核對 7 項原件引文，單元測試 1,107 通過、134 環境條件式跳過。F2、F4、F5 BLOCKED。F0、F1、F3 本輪未重跑。模組與依賴邊不變，循環及跨模組私有引用均為 0，最大 AST 分支 49，重複組 4。新增來源回應與阻擋細目見收據。

[逐格原件與關卡收據](census_study_completion_r313.json.gz) · [輪次摘要](round_summary_r313.json) · [4,185 格清冊](census_remaining_cells_r311.json.gz)
