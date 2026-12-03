# R173 原報 JORC 分類小計

新版 Census 有值增至 **1,430／4,185 格**，比 R172 多 5 格。研究截日為 2026-12-01（Asia/Taipei），候選版為 `40aac9359fd05ec19bf649cd99951ca850e12a3ceff3f6053dee1e5c88ee4504`。

| 案別 | 這次新增的原報讀值 | 版次與適用範圍 |
| --- | --- | --- |
| Narraburra | Indicated 47.6 Mt、779.86 ppm TREO | `716da939…` 第 94 頁。300 ppm 欄位一致，Indicated 和 Inferred 與原報合計在各自印刷精度內相容 |
| Narraburra | Indicated MREO 126.25 ppm | 同頁、同一 Indicated 列。已填磁鐵氧化物欄增一筆，原有 Inferred 135.34 ppm 仍可查閱 |
| Yin | Inferred 3.68 Mt、0.75 % TREO、27,600 t 含 TREO | `eb484b6f…` 第 11 頁的 Table 4。0.20% TREO 門檻、全礦石，Oxide 和 Fresh 噸數核對 Inferred Subtotal。含量在網站以 27.600 kt 展示並保留原報 27,600 t |

獨立 PDF 座標驗證全數讀值。缺少經驗證的原報合計或表界、分類成員重複或小計超出印刷精度區間時，程式不採用該組資料。Yin 的原報含量保留同欄數字，未從噸數或品位重新計算。

雙 CAS 離線重播六個產物的 SHA-256 一致。耗時 114.432／114.514 秒，峰值 RSS 478,768／478,252 KiB。Chromium 桌面及手機兩種尺寸的網站和離線版皆核對六筆值與原件。1,059 項本機測試有 934 項通過，125 項選配環境跳過。靜態相依 1007→1008，循環 0，最大 AST 分支 49，工具淨增 0 行。

91 筆凍結值及其證據逐位元相同，9 個正式 MCDA 比較鍵及 2 案 R1＋S1 相同。新版候選仍有 2,755 格空白。F2／F4 受阻於正式重播的固定物件，F5 受阻於獨立儲存，F0／F1／F3 完整正式情境未執行。[逐格差異](census_classified_subtotal_delta_r173.json.gz) · [剩餘工作](census_remaining_cells_r173.json.gz) · [阻礙預報](blocker_forecast_r173.json) · [輪次收據](round_summary_r173.json)
