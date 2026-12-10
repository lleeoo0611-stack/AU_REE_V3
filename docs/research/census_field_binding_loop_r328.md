# R328 Census 原件綁定

研究截日 2026-12-01（Asia/Taipei）。基準 `984d488`。處理 **2,430 格**，每格都有定位或缺件紀錄。展示 **1,678 → 1,678**，新增 **0 個數值格**及 0 個其他有值格，另有 0 格依原件判為不適用。

| 規則 | 預期觸及 | 實際觸及 | 通過 | 被擋 | 獨立寫入 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `R-BIND-COORD-PAIR` | 47 | 47 | 0 | 47 | 0 |
| `R-BIND-DESCRIPTIVE` | 190 | 189 | 0 | 189 | 0 |
| `R-BIND-TENEMENT` | 30 | 28 | 4 | 24 | 0 |
| `R-CUTOFF-AS-REPORTED` | — | 19 | 13 | 6 | 0 |
| `R-DATE-UPPER-BOUND` | — | 33 | 0 | 33 | 0 |
| `R-EVID-LABEL-IMAGE` | — | 115 | 0 | 115 | 0 |
| `R-MI-NA-INFERRED-ONLY` | 15 | 0 | 0 | 0 | 0 |
| `R-SCOPE-PROJECT-TOTAL` | — | 263 | 6 | 257 | 0 |
| `R-SRC-RESTATEMENT` | — | 4 | 0 | 4 | 0 |

A 寫入 0 格，B0 為 0，符合 R319 A。Mount Ridley 第 6 頁 Table 3 讀取 15 種原報氧化物，合計 **889.0 ppm**，符合原報 TREO 的精度區間。氧化鈰按原報記作 Ce₂O₃。Mount Ridley 與 Lyons 各三格 M&I 有原件證明僅 Inferred。9 案的資源估算組別、已保留結果及各組限制見逐格收據。

缺件清冊改以完整未決母體計算，包含沿用前輪結果的格位。恢復的位元組須先通過 SHA-256 核對才自清冊移除。其餘兩頁已在雙 CAS 以稀疏 OCR、反相等替代讀法重讀。[重試收據](census_ocr_retry_r328.json)

OCR 上限 2 頁，CAS 原件已有 1678 頁可讀 OCR 結果。仍有 **2,474 格**未落定。新增「原件未見」或「待研究者決策」共 0 格。稽核 NOT_RUN，抽樣 0 格。停止條件尚未達成。

清冊列出 13 個未取得的 SHA，共關聯 634 個尚未落定的格子。每份原件的網址與格位見[缺件收據](census_binding_missing_sources_r328.json)。

正式值 91 筆逐筆相等。雙 CAS 10 件逐位元一致（158.9 秒、414.1 MiB／160.0 秒、419.9 MiB），Chromium 4 組通過。本地測試 1276 項，125 項跳過。F2、F4、F5 BLOCKED；F0、F1、F3 NOT_RUN。候選 ID `f03d62f95492bd140ea7ea38d588fc7a2fc6a243e16b057d2260df35c4bd2be3`。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319_CANDIDATE_DIR" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_CANDIDATE_DIR" --ocr-budget 2 --checkpoint "$PREVIOUS_CANDIDATE_DIR"
```

[輪次摘要](round_summary_r328.json) · [逐格收據](census_field_binding_loop_r328.json.gz) · [決策佇列](decision_queue_r328.json)
