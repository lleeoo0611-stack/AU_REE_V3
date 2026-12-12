# R334 · Census 重礦物組成摘要

基準 `15a4834`，截日 2026-12-01（Asia/Taipei）。[開發提示詞](../development/AU_REE_V3_R334.md)。候選 `84a605a87524c9794af508e9d1207649e1b04d66e59d55368574ba6162e4618f`。重判 93 案 2,332 個開放鍵。展示有值 1,719 → **1,726／4,185**，核心 1,324 格，排除與計入已查未見估算的分母分別為 1,918、2,563。

|專案與 PDF 物理頁|分類|Nd₂O₃＋Pr₆O₁₁|Dy₂O₃＋Tb₄O₇|
|---|---|---|---|
|Nowie · 77097e83 p17|Inferred|0.33%|0.06%|
|Donald · 82a4a37b p6|Total|保留原格|0.0462%|
|Goschen Area 1 · 5f8f642b p12|Total|0.55%|0.08%|
|Wimmera WIM100 · c2a8b919 p4|Total|0.359%|0.059%|

以上 7 格為候選展示加總，超過 6 格目標。百分比分母沿用原表的 HM 或 THM，不能當成全礦石品位、單一元素占比或噸數。Total 未分攤到分類列。Nowie、Wimmera 的原條目估算日空白，保留空白，以同版公開證據判定展示截日。Cannie 的材料分母未明，不從 THM 截值推定分母。新增原報觀測 0，正式科學 91、比較鍵 9、完整 R1＋S1 2 案均不變。未引入外部資料或模型採納。

## 證據與限制

重用封存位置及 OCR 指紋，允許用父候選自身的完整定位清冊重開工作清單，須與已核對的父清冊完全相同。舊判定與採納提案不沿用。檢查四個物種、同一聲明、分類、截值、範圍、材料及出版證據。Poppler 逐字定位，PyMuPDF 另驗欄位及唯一列，保留表頭、印刷精度及逐項定位。只對無既存磁性總量的相容百分比表格適用。既有 ppm 總量校驗不變。獨立 Oracle 以 pdfplumber 重讀原件，比對分數與半個末位單位累加的捨入區間。區間不代表地質不確定度。

回讀 252 份原件、11,403 頁。兩次抽查分別覆核 223、200 格，均未發現漏判。逐格保護 1,853 格，正式核對表逐位元相同。其餘 2,325 格分成已查範圍未找到 1,588、需研究者決定 635、缺原件 102。仍有待決證據，未達只剩來源缺口的條件。待決前三類為 NO_SELECTED_MRE 139 格（單項試算 20）、COLUMN_ROLE 121 格（單項試算 0）、APPLICABILITY_UNPROVEN 107 格（單項試算 0）。試算沒有寫入，不代表這些格都能填。原始清單與逐案結果見[逐格處置](census_missing_cells_r334.json.gz)、[差異與獨立核算](census_review_evidence_r334.json.gz)、[決策清單](decision_queue_r334.json)與[輪次收據](round_summary_r334.json)。

OCR 在缺格中 0／170 格通過欄位定位。另以 63 個受保護的原報資源格對照，對到值和單位的 3 格中 2 格通過實體定位。對照只讀，不計入缺格命中或增益。新增格全由原件數字和表頭核算，沒有 OCR 模型進步的證據。

## 工程及驗證

- 首次並行 OCR 接近逾時，兩個程序約 405 秒後中止，結果未採用。以 OMP_THREAD_LIMIT=1 重跑時兩份清冊都因定位包版本不符被拒（276.519／273.895 秒）。修復後兩次因已填格離開 OCR 標籤對照組被拒（342.773／342.403 秒）。最終沿用 R331 原始定位包與 R333 完整清冊，雙 CAS 候選離線重播 341.67／339.453 秒，峰值 RSS 892.1／899.7 MiB，11 個產物逐位元一致。兩個 CAS 共用故障域。Chromium 在 1366 與 390 px，透過 HTTP 和離線包逐一點選 7 格，核對材料、計算標記、SHA 及長表匯出。快速測試 54 項通過。單元測試 1,190 通過、125 跳過。CI 以本 PR 和合併 SHA 的檢查為準，收據內已完成的 CI 僅指基準。
- 原模組內整合共用加總、百分比證據及提案，維持單一路徑。模組 219，依賴 1,389 → 1,392，循環及私有引用 0，最大分支 49，跨模組重複組 4。src +210、tests +197、tools +0 行。修正網站計算輸入物種、分母與捨入區間顯示，新增測試與提示詞，更新入口，保留歷史產物，無檔案合併、移除或退役。
- 正式研究 6 項僅 1 項具有完全一致的最新證據。F0、F1、F3 未執行，F2、F4 受阻，F5 缺獨立故障域。完整正式發布計畫未執行。沒有改動正式發布指標。

## 離線重建

```bash
OMP_THREAD_LIMIT=1 PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R333" --reopen-from "$R333" --settle-open \
  --assets "$SOURCE_CAS" --sources "$SOURCE_MANIFEST" --out "$OUTPUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa \
  --positioned-ocr-sha256 bbe69ff1465c736819e79839f2132d0b470a34864892b87fdf9cddc435436643
PYTHONPATH=src python -B tests/test_census_panel_pairs.py "$SOURCE_CAS" "$R333" "$OUTPUT"
```

第一個命令因 exact_latest_science 受阻回傳 2。核對候選 ID、收據及檔案 SHA 後再獨立執行 Oracle。
