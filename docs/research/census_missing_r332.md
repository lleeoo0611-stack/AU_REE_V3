# R332 · 固定缺格的逐格處置

候選 `650024eb68c0fae1241e418921d9177cf0836c5cecb420942bf03209202603a9`。基準 `d2009fb`，截日 2026-12-01（Asia/Taipei）。只重判 R331 的 1,289 格。三次投影新增數值 8、0、0，已落定格另行保護。新增展示 **16 格**，包括 8 個官方點位、6 份礦權清單和 2 個黏土賦存描述。展示有值 1,694 → 1,710／4,185，核心排除與計入未見估算分別為 1308/1919、1308/2563。正式 91 筆逐位元相同，可比較鍵 9、完整 R1＋S1 維持 2。

| R331 固定組別 | 預計 | 寫入 | 落定 |
|---|---:|---:|---:|
| 表格與 OCR 線索聯集 | 392 | 13 | 392 |
| 缺選定估算 | 247 | 0 | 247 |
| JORC 類別 | 49 | 0 | 49 |
| 已過邊界品位檢查 | 5 | 0 | 5 |
| 座標 | 65 | 8 | 65 |
| 礦床詞彙 | 32 | 2 | 32 |
| 研究、階段、時程 | 48 | 0 | 48 |
| 礦權清單 | 7 | 6 | 7 |
| 選定估算未揭露 | 192 | 0 | 192 |
| 適用性未明 | 78 | 0 | 78 |
| 證據未綁定 | 256 | 0 | 256 |

各組重疊。表格聯集包括非資源欄的 OCR 命中，資源或元素表新增 **0**。R331 全表 OCR 205 格、範圍 47 格與邊界品位 16 格，限制至指定工作集後為 179、25、5 格。欄義命中分別為 2／179 及 8／25，前者包含 1 個實體表頭與 1 個明示單位及類別的行內標籤。核對 252 份 PDF 共 11,403 頁，含 895 頁固定字框。13 案中 4 案共 5 個表候選，有 4 個範圍不符，另 1 個缺資源聲明，其餘 9 案沒有可定位的資源量表。31 次表格讀法未通過類別加總，均未入表。Wudinna 第 15 頁的 90.23 Mt、402 ppm、36,274 t 通過原報精度檢查，僅作對照。

指定格中 582 格限已查來源或指定聲明未見、101 格缺原件、590 格待研究者決定。新判不適用 0，未處置 0。56 組草案中有 17 格可試列補充資訊，未採納。Ravensthorpe 已排除其他專案列，清單保留原報撤回、放棄及申請中的識別碼，不能推論現行持有。Mount Ridley 僅見歷史引文。Avonbank、Fingerboards、Copi 的四個衝突格包含多案彙編中的異案里程碑，不以年份或行序代選。Mt Clere 與 Yttria 各有兩個官方點，保留各圖層的原始幾何與識別碼，交研究者決定。

兩次離線重播 346.943／346.965 秒，峰值 1083／1050 MiB。11 件產物逐位元相同。兩個 CAS 使用相同固定輸入，共享原件儲存。抽查 118 格、終檢 195 格，均未發現漏填。Chromium 桌面及手機各測本地網站與離線檔。F0、F1、F3 未重跑，F2、F4、F5 仍受阻。CLI 結束碼 2 保留正式科學版缺件狀態。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R331" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_CANDIDATE" --ocr-cache "$CENSUS_OCR_CACHE" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa \
  --settle-open --positioned-ocr-sha256 bbe69ff1465c736819e79839f2132d0b470a34864892b87fdf9cddc435436643
```

若需重建字框，執行 `OMP_THREAD_LIMIT=1 PYTHONPATH=src python tools/rebuild_positioned_ocr.py --assets "$SOURCE_CAS" --plan docs/research/positioned_ocr_plan_r332.json.gz`。完整重播收據 SHA-256 `ac6c25a360092f19339e2933ec1e17d4f2564ca21525f3f0e2c381572e62bf82`。

[逐欄與草案實例](final_report.md) · [逐格](census_missing_cells_r332.json.gz) · [決策佇列](decision_queue.json) · [表格、位置與抽查](census_review_evidence_r332.json.gz) · [輪次與測試](round_summary_r332.json)
