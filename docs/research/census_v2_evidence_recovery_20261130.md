# Census 歷史原件尋回與逐格對照

固定截日 2026-11-28（Asia/Taipei）。R76 候選 `c8f9dd81440239c86a695c37af577be2b1d40877d9f7c968a39653fe19f5eb1c` 是逐格比較基準。R77 候選 `76019e1f3d269aa3d90ece61f488b5de8badad00cfbe27fec6244876b8950f81` 的封存程式為 `b59bcdaf76ea5d5792bce55ef1943faa54b238fd`。正式發布受 F5 約束。[候選收據](census_v2_recovery_release_receipt_v1.json)

## 實測產量

| 指標 | R76 | R77 |
| --- | --- | --- |
| Census 有值 | 1285 | 1291 |
| 候選網站 51 欄有值 | 1316 | 1323 |
| 已核驗描述，包括官方位置 | 163 | 170 |
| 正式科學值 | 43 | 43 |
| 有正面證據的不適用 | 0 | 0 |
| 排除不適用後的分母 | 4743 | 4743 |
| MCDA Project × Criterion | 7 | 7 |
| 完整 R1＋S1 案 | 2 | 2 |
| 完整六構面案 | 0 | 0 |

候選網站的 51 欄淨增 7 格，包含 6 個礦權座標格及 1 個 Mount Ridley 原報礦石量。Balranald 的既有開發商顯示格升為來源核驗描述。既有 43 格正式科學值已逐格複核。完整 MCDA 面板及七套旗標排除對照使用相同政策、權重和門檻。[逐格比較](census_v2_recovery_receipt_v1.json) · [整合收據](census_v2_recovery_release_receipt_v1.json)

## 歷史母體與來源

基準重算固定 V2 有值的 2,500 格，其中 1,218 格在 R76 的正式 Census 空白。1,017 格涉及現行清冊的原件，201 格的原件全數不在基準清冊，無歷史 SHA 為 0 格。40 個唯一待補的 SHA 含部分已找到其他原件的混合格。[封存母體](census_v2_recovery_baseline_v1.json.gz)

40 個待補 SHA 逐件處置。4 份同版且有截日前公開證據，26 份同版仍缺時間證據，6 份只取得異版，4 份未取得。最終清冊另納入 Balranald 官方發布原件後，有 194 個唯一 SHA、201 筆擷取。兩個既有輔助清冊仍缺可重驗的完整 JSON，已保留原始 SHA。[來源收據](v2_source_recovery_v1.json)

已為 1,218 格登記處置。下表以 V2 有值的 2,500 格為分母，比較 R76 與 R77 的候選網站。

| 指標 | R76 | R77 |
| --- | --- | --- |
| 原值對照相符 | 804 | 805 |
| 原件支持的更新 | 497 | 504 |
| 參照、未等價的呈現或格式差異 | 12 | 11 |
| 仍空白 | 1187 | 1180 |
| 目的專屬不適用 | 0 | 0 |

完整歷史尋回為 `BLOCKED`。1,180 格仍空白，其中 81 格缺確切原件，1,099 格的原件已可取得但仍有證據、科學准入或擷取路徑障礙。首個關卡為 `ORIGINAL` 702、`COLUMN_ROLE` 343、`CUTOFF` 102、`SCOPE` 33。266 格的後續型別化路徑維持 `NOT_RUN`，逐格保留原因。歷史定位稽核以 136 份 PDF 為目標，解碼 131 份、6,374 頁，逐頁定位 189 頁及 811 格。[逐格處置](census_v2_recovery_dispositions_v1.csv.gz) · [未回復缺格](census_v2_recovery_residual_v1.csv)

## 核准決定與原件

- 決定 14 核對 12 個 Census 欄格的 18 組精度比較。3 組保留較精確讀值，1 組用原表優先，9 組一致，5 組表內衝突候補。Mount Ridley 顯示原表 122,546,251 t，估算日期及分析物基準仍有各自的待驗證原因。此格位於候選證據。[逐位置收據](census_printed_precision_round77_v1.json)

- 決定 15 核對 93 案的 186 個座標格，3 案新增 6 格。9 案保留礦址或礦床的優先點。獨立 Decimal 質心 Oracle 的最大差異為 0.000000491 度。位置用途為 Census 與地圖展示。[逐案收據](census_tenement_representative_receipt_v1.json)

- 決定 16 對 93 案與 26 欄核對同案正面證據，0 格新判為不適用。18 個 A1 案中，6 案缺完整核准公告覆蓋，12 案缺確切索引。另有 9 案保留既有資源證據。[候選原件複核](census_applicability_receipt_v2.json)

- 決定 17 核對 93 格開發商，1 格通過、92 格受阻。Balranald 年審第 2 頁保存 Iluka Resources Limited 的營運角色、ML 1736 與 ML 1855、持有人及簽署原件證據。另保留 36 格已核驗的上市相關屬性。[逐案收據](census_issuer_operator_verification_v1.json)

- Nolans 的 4,440 t/a NdPr 氧化物及 5,013 t/a 合計 REO 來自同一份原件的穩態年產表。另保留 4,357 t/a 的舊研究情境。原表 REO 合計的產品基準按原報保存，網站資料保留日期與計量角色。[研究預測輸入](../../config/research_profiles/production_forecast_bindings_v6.json)

## 驗收及工程成本

F0–F4 均通過。F5 為 BLOCKED，待獨立故障域讀回證據。兩次各自還原的本機 CAS 重播同一候選，核對八份科學輸出。固定 475 格母體雙重回讀，保留候選或不足證據。瀏覽器驗證了兩個候選版本及正式指標隔離。完整唯一原件測試通過 636 項，跳過 0 項。[時間、雜湊及測試](census_v2_recovery_release_receipt_v1.json)

| 指標 | R76 | R77 |
| --- | --- | --- |
| Python 模組 | 97 | 98 |
| 靜態相依邊 | 524 | 547 |
| 循環 | 0 | 0 |
| 跨模組私有引用 | 0 | 0 |
| 最大 AST 分支分數 | 49 | 49 |
| P90 AST 分支分數 | 19 | 19 |
| 跨模組重複函式組 | 4 | 4 |

本輪程式淨行變化為 `src` +1,488 行、`tools` +455 行、`tests` +913 行。本輪完整母體與發布收據共 4.77 MiB。控制建置、候選建置、兩次冷重播及 Chromium 成本依序為 62.80 秒，98.1 MiB、58.93 秒，105.4 MiB、44.50 秒，105.2 MiB、44.34 秒，104.9 MiB、19.02 秒，307.8 MiB。[檔案清冊](../development/file_lifecycle_r77.csv) · [量測收據](census_v2_recovery_release_receipt_v1.json)
