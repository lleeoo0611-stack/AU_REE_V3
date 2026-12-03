# R172 原報 NdPr 與 Dy＋Tb 品位

新版 Census 有值從 1,421 增至 **1,425／4,185 格**。研究截日維持 2026-12-01（Asia/Taipei），候選版為 <code>c2468223014a58318ba09b9a0df1f3c36c29fe11e50f0135de5b8730d5072503</code>。

| 案別 | 原報品位 | 原件定位及適用範圍 |
| --- | --- | --- |
| Barkly | Inferred NdPr 671 ppm | <code>a966ac9e…</code> 第 20 頁，沿用 570 ppm MREO 原報門檻列，第 5 頁核對 NdPr 定義 |
| Yin | Total NdPr 2.9 kg/t | <code>eb484b6f…</code> 第 16 頁，0.20% TREO 門檻的 Table 9 與第 11 頁 Table 4 原報總量一致 |
| Yttria | Total NdPr 79 ppm，Total Dy＋Tb 27.7 ppm | <code>eb73f284…</code> 第 14 頁，摘要緊接 Total 列，原報分項的精度範圍與摘要相容 |

獨立 PDF 座標核對排除了鄰近比例、含量欄、其他門檻及舊估算。Yin 保留 kg/t 原報單位。Barkly 依同版公開取得收據，證明該原件最遲已於 2026-11-30 公開。[版面定位設定](../../config/research_profiles/census_reported_group_lanes_v1.json)

雙 CAS 離線重播六項產物逐位元一致，耗時 106.003／106.524 秒，峰值 RSS 478,128／467,044 KiB。四種 Chromium 預覽情境通過。1,055 項本機測試有 930 項通過，125 項選配環境跳過。靜態相依 998→1007，循環 0，最大 AST 分支 49，工具淨增 0 行。91 筆凍結值、9 個 MCDA 比較鍵及 2 案 R1＋S1 相同。

尚有 2,760 格空白。F2／F4 受阻於正式重播固定物件，F5 受阻於獨立儲存，F0／F1／F3 完整正式情境未執行。[逐格差異](census_reported_group_delta_r172.json.gz) · [剩餘工作](census_remaining_cells_r172.json.gz) · [阻礙預報](blocker_forecast_r172.json) · [輪次收據](round_summary_r172.json)
