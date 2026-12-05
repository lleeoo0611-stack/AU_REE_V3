# R301 發行人年報分類資源列

研究截日 2026-12-01（Asia/Taipei）。**新增有值 4 格，原因改判 0 格，Census 1,643 → 1,647／4,185。**

| Mt Stirling — Yttria 分類 | 原報資源量 | 原報 TREO 品位 |
|---|---:|---:|
| Indicated（所在原報表完整列示 Indicated 與 Inferred） | 7.7 Mt | 480 ppm |
| Inferred | 7.3 Mt | 500 ppm |

四格原件為 GoldArc 年報第 16 頁，使用原件標頭、單位和列的位置提取。完整兩類與原報 Total 15.0 Mt、490 ppm 的原始精度相容。核對發行人、礦床範圍、JORC 2012 與同表 200 ppm TREO−Ce 截值。獨立讀取以 PyMuPDF 原生字元座標重現四個值。原證據的時間角色保持為同版公開證據。衍生含量需要另證乾基及公式適用性。

盤點 438 個待填資源欄格，涉及 90 案。核對 253 份雙 CAS 原件、10,855 頁，找到 12 處同類版面線索，另有 6 個已知 SHA 未在兩座 CAS 齊全。前輪已讀的同版證據按欄保留。關卡分布為 LOCATOR 318 格、JORC_CATEGORY 40 格、RESOURCE_STATEMENT 38 格、PROJECT_SCOPE 20 格、MATERIAL_BASIS 6 格、COLUMN_ROLE 4 格、PUBLICATION_DATE 3 格、FORMULA_INPUTS 2 格、ARITHMETIC 1 格、COMPATIBILITY 1 格、EVIDENCE 1 格。距 50 格目標差 46 格。Mt Weld 的既有表需要另外核對 Measured 與 Indicated 加權範圍，最多可增加 2 格，尚未採納。

兩次離線重播耗時 106.817／106.765 秒，峰值 RSS 480.4／474.0 MiB，六個輸出逐位元相同。桌面及手機在伺服器和離線版均能核對四格來源。正式值 91 筆、MCDA 9 組與 2 案完整 R1＋S1 均相同。F0、F1、F3 為 NOT_RUN，F2、F4、F5 維持 BLOCKED。全表尚有 2,538 格空白，其中 1,539 格仍有缺件或主機阻擋以外的待解原因。

公開模組共用類別加權範圍驗證，`tools/` 淨增 0 行。循環 0、私有引用 0、最大 AST 分支 49，重複函式組 4。

[核對收據](census_annual_classified_resources_r301.json.gz) · [剩餘格清冊](census_remaining_cells_r301.json.gz) · [輪次摘要](round_summary_r301.json)
