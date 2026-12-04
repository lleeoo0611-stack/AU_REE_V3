# R200 資源估算首次公開日上界

R200 新增兩格估算日期，展示有值從 1,472 增至 **1,474／4,185**。兩格均保存實際估算日未知的狀態，並依既有 C-8、C-24 及 C-30 適用條件使用同範圍首次公開日作為時間上界。截日維持 2026-12-01（Asia/Taipei）。[逐格差異](census_resource_publication_dates_delta_r200.json.gz) · [研究收據](round_summary_r200.json)

| 專案 | 估算日期上界 | 來源繫結 |
| --- | --- | --- |
| Cannie | ≤ 2023-05-16 | 第 1 頁公告首次 Inferred 估算，第 2 頁指向第 7 頁的表 3。程式核對同表的 Material（Mt）及 THM（%）實體欄，確認礦量及品位。 [VHM 原公告](https://announcements.asx.com.au/asxpdf/20230516/pdf/05pqwkp4jszx7d.pdf) |
| Cummins Range | ≤ 2023-05-01 | 2023-08-22 報告第 39 頁表 7-1 指向 2023-05-01 的原公告。程式核對公告腳註、發行人未重大變更聲明、兩表標題所列的 P2O5 截值、九個欄頭與單位，以及 Indicated、Inferred、Total 三列的 27 個原報量測。TREO 與 Y2O3 保留為原報共同化學基準。 [RareX 原公告](https://announcements.asx.com.au/asxpdf/20230501/pdf/05p7grkh7l8j7v.pdf#page=2) · [後續報告](https://announcements.asx.com.au/asxpdf/20230822/pdf/05swq0gwm2w86n.pdf#page=39) |

兩份 CAS 離線執行的六項輸出逐位元相同，獨立 PyMuPDF 座標檢查通過。OCR、模型預測與 V2 數值均未用於本次採納。91 筆正式值及其證據逐筆相同，9 組可比較鍵與 2 案完整 R1＋S1 維持。Cannie 的 192 Mt 對應首次公告，後續更新為獨立估算。Cummins Range 日期繫結只適用於該組 2023 年整體資源估算，未重新判定截值或新增正式科學值。

先以 55 格未填估算日期為母體。39 格無已綁定的資源範圍，回讀 70 份原件，未產出新的唯一範圍。現有資源範圍以 18 條證據路徑核對。Lyons 的發行人原件及後續報告有相同估算量測，仍缺能把原始版次繫結至確切公開日的時間證據。此結果保留待證據綁定。

全表尚有 2,711 個空格，1,449 格待證據綁定，263 格待欄義判定，865 格為資料缺口，134 格為來源存取受阻。F2、F4 缺正式重播固定輸入，F5 缺獨立故障域。網站提供候選預覽。 [逐格清冊](census_remaining_cells_r200.json.gz)
