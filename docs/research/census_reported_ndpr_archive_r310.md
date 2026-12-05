# R310 歷史 NdPr 原報品位

研究截日 2026-12-01（Asia/Taipei）。**新增有值 1 格，僅改判 0 格，Census 1,666 → 1,667／4,185。** North Stanmore 的原始資源公告在 2025-01-16 發布，列明 JORC 2012 全專案總量、乾礦基準、≥330 ppm TREO＋Sc₂O₃ 截值，以及 NdPr 為 Nd₂O₃ 與 Pr₆O₁₁。2025-09-16 的發行人比較表第 27 頁，在具名 `MEC Jan 2025` 列直報 **88 ppm NdPr**。原件另有 2025 年 4 月納入鎵的更新，沿用部分相同資源數量。展示依表列指回 1 月舊估算，保留兩份原件、各自公開時間及像素位置。2026 年 8 月選定估算與歷史值分列。[1 月原始公告](https://announcements.asx.com.au/asxpdf/20250116/pdf/06dkz4h2ny91y0.pdf) · [9 月比較表](https://announcements.asx.com.au/asxpdf/20250916/pdf/06p841pjcrz0yz.pdf#page=27) · [4 月更新的發行人說明](https://announcements.asx.com.au/asxpdf/20250710/pdf/06lnqry3qqlsh6.pdf#page=4)

77 個開放 NdPr 格中包括 65 個原優先證據未綁定格。雙邊原生回讀各涵蓋 209 份 PDF、9,055 頁、668 個定位，其中 172 行有相鄰的數量與單位，另外四個登錄 SHA 缺件。兩份定位收據逐位元相等。Sandy Mitchell 的 12.8% 屬選礦產物流。Aileron 的 1.5% 屬 7.3 m 鑽探交段。Koppamurra 的源表單列 Pr、Nd 氧化物，尚未核驗可採納的已報組合欄。Lyons 有原報組合值，仍缺同估算模型的氧化物定義。77 格逐筆保存本輪或既有核驗關卡及已回讀 SHA。未完整核對版面和可能的額外原件時，保留原缺值分類。

首道受阻關卡為 LOCATOR 44 格、RESOURCE_STATEMENT 13 格、FORMULA_INPUTS 9 格、MATERIAL_BASIS 4 格、PROJECT_SCOPE 4 格、CHEMICAL_BASIS 1 格、PUBLICATION_DATE 1 格。本輪距 50 格目標差 49 格。2,518 格仍空白，其中 1,530 格仍有缺件或主機阻擋以外的未解原因。下一批重新依 CAS 可讀格數排序。Lyons 原報若找到同估算的組成定義，預計可核驗 1 格，目前可確認的額外增量是 0。

兩份 CAS 冷重播的六件展示產物逐位元一致，耗時 108.9／107.3 秒，峰值 RSS 494.1／494.6 MiB。單元測試 1113 通過，125 項環境條件式測試跳過。以 Poppler 整頁渲染和 pdfplumber 原生文字獨立核對歷史列、單位、品位及原始總量。網站桌面和手機的線上及離線版，均核對 93 案、證據明細和逐筆 CSV 的 SHA。正式科學仍為 91 筆、MCDA 仍有 9 個比較鍵、完整 R1＋S1 仍有 2 案。正式驗收 F0、F1、F3 未執行，F2、F4、F5 受阻。

模組數 191，靜態模組內相依邊 1,207 → 1,208。最大 AST 分支分數 49、循環 0、跨模組私有引用 0、重複函式群 4。程式與測試淨增、CI 及重播指紋見輪次摘要。

[逐格與版次證據](census_reported_ndpr_archive_r310.json.gz) · [輪次摘要](round_summary_r310.json) · [剩餘清冊](census_remaining_cells_r310.json.gz) · [Census 候選預覽](https://c9fc4e343300819190fdc9860d21849d--3000--preview.chatgpt.site/r310/)

離線重播沿用 R309 的來源清冊、舊版投影與 CAS 輸入。把本輪原始公告、比較表及各自取得收據依 [版本化欄位設定](../../config/research_profiles/census_archived_oxide_panels_v1.json) 的 SHA 補入兩份獨立 CAS，再執行既有 `census build-display-standard`。新欄位須通過設定指定的 Tesseract、PyMuPDF、Pillow 版本與英文字模 SHA 檢查。版次、來源或 OCR 條件不符時，該格維持待查。
