# R341 原件補值

93 案 × 45 欄。相較 R340（`7497a8d`），展示有值 1,795 → **1,812**（43.30%），15 案淨增 17 格。保留先前所有值和 140 格不適用。正式 91 筆、比較鍵 9 組、完整 R1＋S1 兩案均未變。正式 SQLite、51 欄歷史資料、MCDA 與發布指標未修改。

## 增量與限制

| 專案 | 展示用途 | 原件讀值或展示文字 | SHA-256 前綴與位置 |
|---|---|---|---|
| Charley Creek REE | 政府礦址點 | -23.501142, 132.874687 degrees | 521f635719be… feature=2396 |
| Sandy Mitchell Rare Earths and Heavy Minerals | 政府礦址點 | -16.330760, 143.912280 degrees | 521f635719be… feature=2257 |
| Achilles REE | 礦床型態 | 黏土賦存型（離子吸附未確認） | a8d5bb873fb8… PDF page 1, line 15 |
| Yangibana Rare Earths and Niobium | 礦床型態 | 碳酸岩寄主型稀土礦床 | a5818af310f4… PDF page 13, line 30 |
| Brockman | 已完成研究里程碑 | Scoping · 2012-09-05 | 5fd9b7d443bb… PDF page 1, bounding box 192.47, 282.002, 569.765, 344.701 |
| Coburn Mineral Sands | 已完成研究里程碑 | DFS · 2020-06-04 | 50e5d10ceec3… PDF page 2, line 8 |
| Kalkaroo | 已完成研究里程碑 | PFS · 2019-06-18 | 3a2fa1683472… PDF page 2, lines 1-3 |
| WIM150 Rare-Earth-Bearing Mineral Sands | 已完成研究里程碑 | BFS · 2014-10-01 | dee9e9a82580… PDF page 3, bounding box 84.9, 632.0, 307.0, 667.5 |
| Cascade REE | 報告當時所載網址 | `https://Zincofireland.com.au` | 9e3227e2cfbc… PDF page 2, line 52 |
| Copi Mineral Sands | 報告當時所載網址 | `https://www.rzresources.com` | cbdda7c5d969… PDF page 2, line 18 |
| Mukinbudin REE | 報告當時所載網址 | `https://CAPRICERESOURCES.COM` | 7a5887200b00… PDF page 2, line 51 |
| Rankin Dome Rare Earth | 報告當時所載網址 | `https://www.auscriticalminerals.com.au` | f6f127c62e9c… PDF page 1, line 59 |
| WIM150 Rare-Earth-Bearing Mineral Sands | 報告當時所載網址 | `https://www.auzircon.com.au` | 915ba8ed727c… PDF page 1, line 69 |
| Copi Mineral Sands | Indicated 原礦量 | 120 Mt | cbdda7c5d969… PDF page 13, line 13, columns 93-95 |
| West Arunta | Indicated 原礦量 | 93 Mt | 4ff41a689a2b… PDF page 40, line 5, columns 54-55 |
| Diemals Li–REE | 礦權號 | E77/2880 · E77/2881 · E77/2882 · E77/2883 · E77/2884 · E77/2885 | 9e263ac3d2b1… PDF page 65, line 43 |
| Franklyn Kaolin–REE | 礦權號 | EL6160 | c241e248affd… PDF page 2, line 9 |

- 以 2,250 個缺格為比較母體，另核 20 個已填格。各組新增格／重查格為候選 13／201、衍生缺項 0／71、原件缺失 0／99、16 案個別氧化物 0／240。四組共 611 個不同鍵。另 4 格來自政府圖層的兩個礦址點及原表兩筆礦量。71 個衍生缺格首要阻礙為欄義 46 格、未選定 MRE 15 格、JORC 分類 10 格。
- Copi 與 West Arunta 是分級原礦量。West Arunta 的截值為 0.25% Nb₂O₅，93 與 130 Mt 的合計不等於印刷總量 220 Mt，保留原報分項與不一致旗標。Salazar 第 7 頁無兩礦床的 Inferred 小計。Mangaroon 第 11 頁加權區間 1.07784–1.08797% 與第 17 頁原報區間 1.035–1.045% 不相交。
- 歷史網址僅描述當時聯絡資訊，未核准為現行網站。Diemals 的六個號碼當時皆為申請中。已完成研究附原事件日期，不推論現行生產狀態。政府點位核對州別、專案、估算表題、角色及原始坐標系。競爭位置保持待查。
- 5 個原始網址皆 HTTP 200。4 個 ASX PDF 版次變更，342 頁原生文字與已收版本一致。倫敦公告的內容 SHA 不變。另查 32 條公開路徑，8 個舊 SHA 均未復原。16 案搜尋中有 8 案取得共 25 份 PDF（1,522 頁），23 份新 SHA，6 份納入補充重播。另 8 案未取得新 PDF，搜尋結果不代表沒有揭露。84 條欄位線索包括 NdPr 合併欄、TREO 定義、Mt Weld 另一鈮礦估算及 Brockman 的表，不能拆分或借用。

## 驗收

重播審查 388 份、18,614 頁，其中 8 頁無法讀取。兩次獨立程序禁網重播共用同一檔案系統與已核對的輸入快取，產物逐檔一致。耗時 391.544／393.059 秒，峰值 1853268／1850484 KiB。全庫 1,257 項通過、125 項跳過，原件套件 23 項通過。逐格核對與 Chromium 桌機、手機、離線匯出通過。模組 231 個不變，靜態相依 1,471 → 1,474，循環與私有引用 0，最大分支 49、重複組 4，tools 淨增 0。

資料缺口 1537、缺原件 99、仍需處理的綁定 488、規則與衝突 109。治理 §8.3 未達。F0、F1、F3 未執行。F2、F4 正式指紋及 F5 獨立備份仍受阻。CLI 回傳 2，僅供候選展示。完整重播內建的影子訓練照常執行，未使用預測填格。摘要的 CI 欄位以基準提交為準，本次檢查以 GitHub 實際提交紀錄為準。

[提示詞](../development/census_yield_prompt_r341.md) · [摘要及逐案取件](round_summary_r341.json) · [逐格清冊](census_missing_cells_r341.json.gz) · [原件與差異](census_review_evidence_r341.json.gz) · [重播](../development/CURRENT.md#r341-原件補值)
