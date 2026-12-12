# R333 · 資源表與原件回讀

基準 `25ed276`，截日 2026-12-01（Asia/Taipei），候選 `cfd9f985c60507811edea07457b8ec6b116caf586036100d24736ef0c88b5881`。重新判讀 93 案的 2,341 個缺格。候選展示 1,710 → **1,719／4,185**。新增 9 格原報數值，未達百格目標。核心有值 1,317，排除及計入已查未見估算的分母分別為 1918 和 2563。原 1,844 個有值與不適用格及 91 筆正式參照未改，正式科學、9 個可比較鍵與 2 案 R1＋S1 淨增均為 0。

|原報及物理頁|新展示值|核驗重點|
|---|---|---|
|Charley Creek · 40b37800 p7|Inferred 418.442000 Mt、289 ppm、121.100000 kt|跨行類別、分區加總、kg 與原報精度|
|Salazar · 6fc10fc0 p7|Indicated 44 Mt、1,229 ppm|敘述對表格、唯一 Indicated，排除混合合計及小計|
|Splinter Rock · 48c566db p6|Indicated 1,632、Inferred 1,275 ppm|同句核對兩類已選噸數|
|Burracoppin · fa734539 p1–2|Inferred 35.709000 Mt、−45 µm 細粒級 1,356.4 ppm|分別標示原礦與細粒級分母，未將兩值相乘|

252 份原件、11,403 頁，復用固定 OCR，重建 694 次表格讀法。78 格先前判未見但同頁有拒收表，本次新增 2 格、76 格保留失敗證據。其餘母體合計仍缺 2332 格，其中限定查閱範圍未見 1590 格、待判 640 格、缺同版原件 102 格。待判含欄義及工程問題，不能全部歸因於研究政策。59 組草案模擬只適用補充展示，未啟用。尚未達只剩缺件的停止條件。

5 個公開網址均回應，4 份 PDF 共 342 頁及 1 份 HTML 都不符合所求的 8 個 SHA。新版本存於工作區 CAS，未加入凍結研究。欄義影子實驗以 SQLite 81 筆定位和 V2 691 筆線索擴訓，訓練欄 38 → 76 → 91，固定 19 家留出答對 33 → 32 → 31／36。規則答對 23／36。樣本小，擴訓未改善，不接入寫入。

冷重播 360.763／361.958 秒，峰值 952.2／946.6 MiB。兩個 CAS 根目錄共享原件，11 件產物逐位元一致。抽查 223 格、終檢 200 格，漏判 0、0。Chromium 兩種寬度下的伺服器及離線版均驗證 93 案、9 個證據框與 CSV。正式科學 6 檔只有 1 檔吻合，CLI 回傳 2。F0／F1／F3 未重跑，F2／F4／F5 受阻，未更改正式指標。

## 離線重建

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R332" --reopen-from "$R331" --settle-open \
  --assets "$SOURCE_CAS" --sources "$SOURCE_MANIFEST" --out "$OUTPUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa \
  --positioned-ocr-sha256 bbe69ff1465c736819e79839f2132d0b470a34864892b87fdf9cddc435436643
PYTHONPATH=src python -B tools/check_column_training.py \
  --archive docs/research/table_role_experiment_r86_v1.tar.gz --sqlite "$OBSERVATION_DB" \
  --claims "$V2_CLAIMS" --cas "$SOURCE_CAS" --manifest "$SOURCE_MANIFEST" --display "$R332/census.json"
```

原件、定位與模型輸入指紋見[輪次收據](round_summary_r333.json)。[逐格處置](census_missing_cells_r333.json.gz) · [抽查、逐格差異與留出預測](census_review_evidence_r333.json.gz) · [待決條件](decision_queue_r333.json)。下一步先對照同頁已定位的分母、分類及成分表頭，再檢查缺少單一估算的多版聲明。
