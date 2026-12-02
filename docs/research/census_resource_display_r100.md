# R100 Census 原件數值展示

以 main `808fa163034265e653e32f451043a10eda02488c` 和截日 2026-12-01（Asia/Taipei）的 R99 科學候選為基準。沿用原候選的 93 案、51 欄和正式輸出，共用研究候選 ID 為 `f079b0ffd99a38cf1eed3fcb63144c1e0441153a35128e1dcf8a939bfca9f522`。R100 候選網站的版本指紋為 `dc403d39f7170ac0b82434bed96d61995de6935a3c83f12bb59b7897f4709278`。原有候選包保留於各自發布目錄。

| 指標 | R99 | R100 |
| --- | ---: | ---: |
| 網站 51 欄有值 | 1,452／4,743 | 1,496／4,743 |
| 網站新增的原報礦石量／品位／含量 |  | 23／16／5 |
| 受益專案 |  | 23 案填主表，另 4 案新增原報證據 |
| 原報證據區量值 |  | 19 筆 |
| 正式 Census 科學值 | 91 | 91 |
| MCDA 可比較鍵／完整 R1＋S1 案 | 9／2 | 9／2 |

重讀 26 份 SHA 固定的 PDF 與 27 個物理頁，逐格比對 4,743 格。Kennedy 較低 cutoff 的主報列顯示 150 million tonnes 和 1,000 ppm；475 ppm 門檻的同版替代值另列。Narraburra 顯示 94.9 Mt 和 738.95 ppm。兩案估算有效日保留未知。WIM100 顯示原報 540 Mt，4.6% HM 繼續保留重礦物量別。Burracoppin 的 36 Mt、1,356 ppm 以 −45 µm 粒級顯示於原報證據區。這輪修正 CSV 中空估算日期的讀回，並讓三筆已封存的 NSW 證據顯示可查核的官方附件 URL。

36 案逐案處理，27 案有新增可追溯展示，9 案仍有缺件、範圍或量別阻礙。Euston 的原件尚未納入本輪封存來源清冊。第一批母體之外的 45 案待後續範圍，研究來源搜尋未在本輪執行。[逐案狀態](round_summary_r100.json) · [阻礙預報](blocker_forecast_r100.json)

兩次封存科學冷重播匹配八份輸出指紋，耗時 80.69／88.05 秒。另由兩份本地 CAS 路徑回讀並重建候選展示，檔案和網站清冊 SHA 一致。Chromium 驗證 51 欄、原件證據、粒級證據區與 R91 版切換。F0–F4 PASS，F5 缺獨立故障域為 BLOCKED。封存 CSV、正式科學值和 MCDA 仍取自 R99。PR 與 main 的 CI 結論以各自 Actions 執行為準。

以 R99 的 `au_ree_census_evidence_fill_v15.json`、`resource_bindings_v17.json`、其封存來源清冊和來源 CAS、建置目錄與封存索引執行既有 `research build-display`。擴充欄定義使用 `census_display_columns_v2.json`，加入 `--table-geometry-review config/research_profiles/resource_table_geometry_review_v12.json --web-out <新的預覽目錄> --compact-mcda`。使用獨立預覽目錄可保存兩個網站清冊。完整欄格、原件位置、成本與檔案處置見輪次收據。
