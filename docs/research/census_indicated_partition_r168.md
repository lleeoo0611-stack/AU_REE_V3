# R168 原報 Indicated 資源分類

新版 Census 有值從 1,409 增至 **1,414／4,185 格**。新增資料的原報分類是 **Indicated**。證據框顯示原件列、欄名、來源 SHA，以及資源表的三類噸數。研究截日為 2026-12-01（Asia/Taipei），候選為 `451b0bac31104bc49884fd655ca75584e18d66bac0ae77b60ff3e488974112dc`。

| 專案 | 新增展示 | 原件 |
| --- | --- | --- |
| Cummins Range | 66.6 Mt | [第 39 頁](https://announcements.asx.com.au/asxpdf/20230822/pdf/05swq0gwm2w86n.pdf#page=39) |
| Mt Clere — Tower | 40 Mt、824 ppm TREO | [第 7 頁](https://announcements.asx.com.au/asxpdf/20230808/pdf/05sf46x92l83s0.pdf#page=7) |
| Yttria | 7.7 Mt、480 ppm TREO | [第 14 頁](https://announcements.asx.com.au/asxpdf/20250731/pdf/06mdccyq4dppkh.pdf#page=14) |

同一資源表、同一噸數欄須包含 Indicated、Inferred 和 Total。程式以印刷精度檢查兩類噸數之和與 Total 的區間相容。測試拒絕帶有 Measured 列或超出同一範圍的候選。正式數值、比較鍵和 R1＋S1 均逐項核對，91／9／2 維持 R167 結果。

雙 CAS 冷重播六項展示產物逐位元一致，耗時 104.901／104.515 秒，峰值 RSS 467,592／460,740 KiB。桌面與手機均可在連線及離線預覽查閱五筆證據。1,045 項本機測試中 920 項通過、125 項選配環境跳過。來源靜態相依 986 → 987，循環 0，最大 AST 分支 49，工具淨增 0 行。

F2／F4 缺正式重播的固定物件，F5 缺獨立故障域。[逐格差異](census_indicated_partition_delta_r168.json.gz) · [剩餘工作](census_remaining_cells_r168.json.gz) · [阻礙預報](blocker_forecast_r168.json) · [輪次收據](round_summary_r168.json)
