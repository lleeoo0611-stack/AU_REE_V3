# R335 資源估算選定複核

以 R334 主線 `8aac470` 為基準，截日 2026-12-01（Asia/Taipei）。候選 `7db8e891e99c2fcfd8e6f6dbeeef85b285319e34a628381f123a7eea78a28766`。原先要求研究者選定估算的 **21 案 139 格已全部逐格查核**。沒有任何一案存在多張合格估算待選。撤回原試算的 20 格，新增展示值與正式數值均為 0。

|93 案的估算範圍|案數|處置|
|---|---:|---|
|已有範圍條目|44|保留原值，範圍條目本身不保證所有下游欄位均可用|
|已查原件未見同範圍估算|47|1,350 格保留展示狀態，原有 1,211 格與本輪 139 格均附來源及排除依據|
|缺指定版本原件|2|Voyager、Kenny 保留缺件，不能判定沒有估算|

舊流程將未選定的展示原因直接當成研究者決策。這次先核對每份文件的文字、OCR、表格、範圍、實際陳述與競爭估算。Durack 和 Rocky Gully 文件包含有條件的里程碑，Southern Cross 文件提到尚在進行的估算，Arunta West 有金礦數字。四案合計 112 格。另 17 案共 27 格。原 21 案 71 張表均未綁定專案或估算。原件讀取不全、存在未解數字、有效候選或同分表格時，不能據此下否定結論。

獨立讀取 47 份原件 1,467 頁，207 筆定位含重複引用。107 筆屬其他專案或礦床，100 筆屬其他礦種。PyMuPDF 正規化後 205 筆整行一致，2 筆 OCR 有邊緣雜字，另核對包含量值與單位的內文。抽查 223 格與終查 200 格均未發現遺漏。另查登記外 35 份文件的 87 個名稱命中頁次，仍有 5 處未綁定。重取公開網址 5 個，均與 8 個缺件 SHA 不符。兩案新版文字另查，Voyager 第 204 頁仍有一處待核對的引用。不同版本或未綁定的命中均不得替代原件。

重查 252 份文件、11,403 頁及 2,325 個缺格。全表 1,726 格有值、134 格不適用、1,727 格查無同用途證據、496 格待決、102 格缺原件。原有 91 筆正式值核對檔逐位元相同，可比較鍵 9、R1＋S1 完整 2 案。下一步優先回查欄義 121 格與適用性 107 格。詳見[逐格結果](census_missing_cells_r335.json.gz)、[原件核查](census_review_evidence_r335.json.gz)、[決策試算](decision_queue_r335.json)及[逐案與工程收據](round_summary_r335.json)。

合併前雙 CAS 展示重播 355.576／354.218 秒，最高 RSS 939.3 MiB。Chromium 桌面、手機各跑連線與離線版共 556 次證據核對。單元測試 1,196 通過、125 跳過。首次維護檢查分支達 50，拆出物種查核後重播，最大分支維持 49。模組 219，內部依賴 1,392 → 1,393，循環與私有引用 0，重複組 4，src +181、tests +178、tools +0 行。正式最新檔僅 1／6 相符。F0、F1、F3 未執行，F2、F4 受阻，F5 缺獨立故障域，未變更發布指標。

## 離線重建

```bash
OMP_THREAD_LIMIT=1 PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R334" --reopen-from "$R334" --settle-open \
  --assets "$SOURCE_CAS" --sources "$SOURCE_MANIFEST" --out "$OUTPUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa \
  --positioned-ocr-sha256 bbe69ff1465c736819e79839f2132d0b470a34864892b87fdf9cddc435436643
PYTHONPATH=src python -B tests/test_census_mre_review.py "$SOURCE_CAS" "$R334" "$OUTPUT"
```

第一個命令因 exact_latest_science 受阻回傳 2。核對候選 ID、清冊及檔案 SHA 後獨立執行第二個命令。
