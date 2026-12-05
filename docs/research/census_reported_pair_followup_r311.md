# R311 Dy＋Tb 明示配對回讀

截日 2026-12-01（Asia/Taipei）。**新增有值 0 格，展示改判 0 格，研究清冊僅改判 1 格。** Census 維持 **1,667／4,185**。重跑 81 個 Dy＋Tb 空格，包括 69 個優先證據未綁定格。兩份 CAS 各讀 212 份 PDF、9,533 頁。明示配對掃描在 24 案定位 82 處，有 9 頁原生文字為空，另有 4 個已登錄 SHA 缺件。每格記錄已讀原件、位置及現有首道關卡。新增的掃描選項可單獨查找發行人原報配對縮寫或氧化物公式。

- North Stanmore 2024 年 7 月原報第 1 頁列明 **3,010 噸 Dy₂O₃＋Tb₄O₇**，限當時 Indicated 資源。公司與交易所資料端點的檔案分別驗得不同 SHA。ASX 2024 年清冊把 7 月 16 日的公告登為 `02828945`，可下載副本的鍵為 `02828204`。前者的公開 PDF 路徑回傳 HTTP 404，Wayback 查無同版備份。9 月年報的發行人頁有日期和 PDF 連結，該連結受 robots 政策限制，已讀的年報 PDF 副本使用另一 ID。這一格在研究清冊改判為 `PUBLICATION_DATE_UNBOUND`，網站維持待查。實驗 CAS 保存精確回讀的發行人 PDF，SHA `63df1d34771aeec42853accc943cf521d2fc35bddba7d19b762912b44717638f`。[7 月原報](https://victorymetalsaustralia.com/wp-content/uploads/2025/11/02828204.pdf#page=1) · [ASX 2024 年清冊](https://www.asx.com.au/asx/v2/statistics/announcements.do?by=asxCode&asxCode=VTM&timeframe=Y&year=2024)
- 2023 年 Inferred 的同窗範圍出現 **3.6% 與 4.2% TREYO** 兩個原報比例，保留為衝突。2025 年的估算與此不同，未作跨版次替代。Aileron 已定位的 ppm 資料屬鑽探交段。Sybella 有原報 Dy＋Tb 表，超出固定 93 案範圍。[2023 年原報](https://victorymetalsaustralia.com/wp-content/uploads/2025/11/02693394.pdf#page=2) · [半年報](https://victorymetalsaustralia.com/wp-content/uploads/2025/11/02782703.pdf#page=3)

首道關卡為 LOCATOR 49 格、RESOURCE_STATEMENT 13 格、FORMULA_INPUTS 11 格、PROJECT_SCOPE 3 格、MATERIAL_BASIS 2 格、PUBLICATION_DATE 2 格、COLUMN_ROLE 1 格。距 50 格目標差 50 格。全表仍有 2,518 個缺格，其中 1,530 格尚有缺件與主機阻擋以外的問題。North Stanmore 若取得能確認同版的公開證據，最多可補 1 格，現已確定的可採納增量為 0。

明示配對掃描耗時 49.3／49.8 秒。兩次展示冷重播耗時 112.3／113.7 秒，RSS 峰值 482.9／483.6 MiB。本地測試 1114 項通過，125 項條件式測試跳過。兩次冷重播的六份產物與 R310 逐位元一致，91 筆正式值、9 個可比較鍵和 2 案完整 R1＋S1 未變。Chrome 桌面、手機重新檢查既有預覽及逐筆 CSV 雜湊。離線瀏覽器沿用 R310 同輸出收據。F0、F1、F3 未執行正式發布驗收，F2、F4、F5 受阻。模組相依、循環、AST 最大分支與重複組維持原值。

使用 `tools/survey_census_oxide_panels.py --column hree_dytb --reported-pair-only`。傳入 R310 的 Census JSON、逐格清冊及兩份獨立 CAS。逐格收據內的 `documents` 欄可另存為工具的 `--source-audit` 輸入，格式為帶有 `documents` 鍵的 gzip JSON。

[逐格與原件收據](census_reported_pair_followup_r311.json.gz) · [研究清冊](census_remaining_cells_r311.json.gz) · [輪次摘要](round_summary_r311.json)
