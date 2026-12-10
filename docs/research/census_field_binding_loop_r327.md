# R327 Census 原件綁定

研究截日 2026-12-01（Asia/Taipei）。基準 `de99702`。處理 **2,325 格**，每格都有定位或缺件紀錄。展示 **1,675 → 1,678**，新增 **3 個數值格**及 0 個其他有值格，另有 0 格依原件判為不適用。

| 規則 | 預期觸及 | 實際觸及 | 通過 | 被擋 | 獨立寫入 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `R-BIND-COORD-PAIR` | 47 | 47 | 0 | 47 | 0 |
| `R-BIND-DESCRIPTIVE` | 190 | 189 | 0 | 189 | 0 |
| `R-BIND-TENEMENT` | 30 | 28 | 4 | 24 | 0 |
| `R-CUTOFF-AS-REPORTED` | — | 19 | 13 | 6 | 0 |
| `R-DATE-UPPER-BOUND` | — | 33 | 0 | 33 | 0 |
| `R-EVID-LABEL-IMAGE` | — | 116 | 0 | 116 | 0 |
| `R-MI-NA-INFERRED-ONLY` | 15 | 0 | 0 | 0 | 0 |
| `R-SCOPE-PROJECT-TOTAL` | — | 266 | 9 | 257 | 3 |
| `R-SRC-RESTATEMENT` | — | 4 | 0 | 4 | 0 |

A 寫入 3 格，B0 為 0，符合 R319 A。Mount Ridley 第 6 頁 Table 3 讀取 15 種原報氧化物，合計 **889.0 ppm**，符合原報 TREO 的精度區間。氧化鈰按原報記作 Ce₂O₃。Mount Ridley 與 Lyons 各三格 M&I 有原件證明僅 Inferred。9 案的資源估算組別、已保留結果及各組限制見逐格收據。

Koppamurra 的同表 NdPr 為 167 ppm，Deep Leads 為 184 ppm，均以原報磁性氧化物合計交叉核對。Mount Ridley 的 CeO₂ 等效值為 176.9 ppm，保留 Ce₂O₃ 原報 168.7 ppm 及乾基原位證據。

OCR 上限 0 頁，CAS 原件已有 1678 頁可讀 OCR 結果。仍有 **2,474 格**未落定。新增「原件未見」或「待研究者決策」共 0 格。稽核 NOT_RUN，抽樣 0 格。停止條件尚未達成。

清冊列出 13 個未取得的 SHA，共關聯 595 個尚未落定的格子。每份原件的網址與格位見[缺件收據](census_binding_missing_sources_r327.json)。

正式值 91 筆逐筆相等。雙 CAS 10 件逐位元一致（161.8 秒、438.4 MiB／162.0 秒、442.9 MiB），Chromium 4 組通過。本地測試 1274 項，125 項跳過。F2、F4、F5 BLOCKED；F0、F1、F3 NOT_RUN。候選 ID `f9b2ed5754df79295704b695182faec276ae145d72e0e7d382ebc11073090bb3`。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319_CANDIDATE_DIR" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_CANDIDATE_DIR" --ocr-budget 0 --checkpoint "$PREVIOUS_CANDIDATE_DIR"
```

[輪次摘要](round_summary_r327.json) · [逐格收據](census_field_binding_loop_r327.json.gz) · [決策佇列](decision_queue_r327.json)
