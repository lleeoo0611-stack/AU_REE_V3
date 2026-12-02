# R112 Census 原件回讀與剩餘缺口

研究截日為 2026-12-01（Asia/Taipei）。R111 的 3,173 個空格全部納入本輪差異。93 案、45 欄的展示候選由 1,012 增為 1,050／4,185 格（24.18% → 25.09%），6 案共新增 38 格。原有有值格無一變空。ABx 的 13 格既有組成值改用原件的 Total 列，更新前的 Inferred 值可由 R111 版本回查。91 筆正式值與 lineage 收據逐位元相同，正式比較仍是 9 鍵與 2 個完整 R1＋S1 案。

| 專案 | 新增 | 原件證據 |
| --- | ---: | --- |
| Mount Ridley – Blocks 1 and 2 | 18 | 同頁組成表的成員精確等於 Blocks 1、2。原表 Inferred 122,546,251 t（精確換算 122.546251 Mt）、889 ppm TREO、>300 ppm TREO cutoff，及 14 種原報展示物種。Ce₂O₃ 保留其物種，CeO₂ 展示格維持缺值。 |
| Cummins Range | 5 | 全區資源估算的 Inferred 452.7 Mt、Total 540 ppm Nd₂O₃、160 ppm Pr₆O₁₁，附估算範圍及元素揭露條目。Rare Dyke 和 Phos Dyke 各自的數字依其分區。 |
| Deep Leads – Rubble Mound – Wind Break | 3 | ABx 年報第 6 頁的 41.4 Mt Inferred，在兩層表頭明示 Million／Tonnes。另補發行人網站及公告日。 |
| North Stanmore | 2 | PFS 第 97 頁以同表前的具名 MRE 敘述確認 300 ppm TREO 全區的 124.04 Mt 與 434.50 ppm；同頁 600 ppm 高品位子區維持獨立。 |
| Yttria REE | 9 | 年報第 14 頁的具名 JORC 資源估算。Inferred 7.3 Mt、500 ppm TREO，以及 Total 鏑、釹、鐠、鋱四種氧化物，均保留原列與單位。 |
| Dubbo | 1 | 原表註明該估算未套用 cutoff。保存逐字引文。 |

關鍵值可在 ASX 版次原件回查。[Mount Ridley](https://announcements.asx.com.au/asxpdf/20260324/pdf/06xr6340xhqhn0.pdf#page=6) · [Cummins Range](https://announcements.asx.com.au/asxpdf/20230822/pdf/05swq0gwm2w86n.pdf#page=39) · [ABx](https://announcements.asx.com.au/asxpdf/20250331/pdf/06h5xf7r8n9rq1.pdf#page=6) · [North Stanmore](https://announcements.asx.com.au/asxpdf/20260818/pdf/072w8qbl7kfy0n.pdf#page=97)

## 停止判定

| 本輪狀態 | 格 |
| --- | ---: |
| 已補值 | 38 |
| 缺原件 | 77 |
| 已記錄主機或來源限制 | 145 |
| 缺同版公開日期證據 | 195 |
| 缺適用研究、JORC 或政府版次／點位的證據 | 318 |
| 原件曾定位到氧化物名稱，待核對數值、欄義及聲明 | 594 |
| 已定位原報數值，仍待驗證欄位用途／材料 | 1 |
| 尚無足以確認首要阻礙的證據 | 1,805 |

仍有 3,135 個空格。2,400 格尚不能確認只缺來源或受到主機限制，停止條件未達。實際定位的氧化物名稱可出現在定義、試驗、對照研究或其他估算，初篩只保留逐格線索。查無關鍵字不足以證明未揭露，本輪沒有格可依完整回讀及同範圍資源聲明證明未揭露。

## 重播

新增的公開取件計畫共 3 個 HTTPS 請求，3 個 PDF 的原始 bytes 均已核 SHA，其中 ABx 年報經日期與專案範圍驗證後可投影。另兩份保留取件收據。其正文尚未核成可投影的 Project 範圍。[公開取件收據](census_public_disclosure_capture_receipt_r112.json.gz) · [版本化補充來源](census_public_disclosure_intakes_v2.json)

沿用 R111 的三份恢復 pin、Census 展示建置輸入和指令。兩套 CAS 分別加入本輪原件、取件收據及 v2 補充來源清冊，使用新版 disclosure bundle 的 SHA 與空白輸出目錄重播。兩輪輸出六份檔案逐位元一致。PyMuPDF 獨立回讀 28 筆原件數字位置，再以桌面和手機寬度核對網站證據框。候選、規則提交、逐格差異、SHA、各 Gate 與耗時均保存在收據。[輪次摘要](round_summary_r112.json) · [3,173 格逐筆處置](census_remaining_cells_r112.json.gz)

固定 R101 正式研究仍缺 5 份精確輸出，包括 Census、缺值狀態與 3 份決策產物，F2 與 F4 維持 BLOCKED。F5 仍缺獨立故障域驗證。展示候選可離線重播。
