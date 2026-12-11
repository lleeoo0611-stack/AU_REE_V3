# R331 Census 缺格與政府圖層回讀

基準 `8c507e2`，研究截日 **2026-12-01（Asia/Taipei）**。候選 `e177d5e56350bf10b85e9acbabc8881d40584114f969477c8a248a040704866d`。重判 2,464 格，其中展示有值由 **1,688 → 1,694（+6）**、新增數值 **5**。91 筆正式科學值、9 個 MCDA 可比較鍵及 2 案完整 R1＋S1 與基準相同。

| 工作 | 預計範圍 | 重判缺格 | 新值 | 其他改判 |
| --- | ---: | ---: | ---: | ---: |
| 政府圖層 | 505 | 505 | 6 | 293 |
| MRE 與元素表格 | 1,949 | 1,949 | 0 | 1066 |
| 描述欄原有範圍候選 | 122 | 119 | 1 | 16 |
| 描述欄結構化來源 | 380 | 380 | 1 | 101 |
| 35 案的 MRE 與元素欄 | 1,015 | 1,015 | 0 | 987 |
| 未選定 MRE | 298 | 298 | 0 | 61 |
| 適用性未證明 | 146 | 146 | 0 | 68 |

五份政府圖層均回讀到最後一頁。三份 GA 回應 SHA 與原件相同，WA 和 VIC 的新 SHA 另存。完整查詢與 `GOV_LAYER_REQUERY` 收據固定至 `f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa`。新增數值位置為 Avonbank Mineral Sands Project (feature=2286)、Balranald Mineral Sands Project (feature=2262)、Splinter (feature=S0236174)、Coburn Mineral Sands Project (feature=2676)、Aileron Niobium–REE Project (feature=2419)。Wudinna 第 15 頁獨立重建同列 **90.23 Mt、402 ppm TREO、36,274 t**，以原報精度核對通過。

35 案 MRE 狀態 NO_MRE_IN_REVIEWED_SOURCES 34、NO_SOURCE 1。核心覆蓋率按是否排除未見 MRE 格位分別計算，exclude_reviewed_no_mre 1292/1918 · include_reviewed_no_mre 1292/2563。終態為 NEEDS_RESEARCHER_DECISION 0、NOT_APPLICABLE 134、NOT_IN_SOURCES 1067、PRESENT 1694、UNRESOLVED 1289、UNRESOLVED_ORIGINAL_MISSING 1。未落定首要原因為 `EVIDENCE_UNBOUND` 256、`NO_SELECTED_MRE` 247、`SOURCE_NOT_DISCLOSED` 192、`RESOURCE_STATEMENT_UNBOUND` 173、`FIELD_BINDING_UNBOUND` 95、`APPLICABILITY_UNPROVEN` 78、`COLUMN_ROLE` 74、`PROJECT_SCOPE_UNBOUND` 55、`JORC_CLASSIFICATION_UNBOUND` 49、`LOCATION_UNBOUND` 40、`PUBLICATION_DATE_UNBOUND` 19、`VALUE_CONFLICT` 11。仍有 8 份原件缺失，涉及 151 個不同格位。停止條件與逐格狀態見收據。 例如 Nowie 的維州圖層核實 `EL6666` 為現行礦權，發行人文件另外出現跨 Nowie、Cannie 的礦權與鑽孔範圍。這格仍列 `VALUE_CONFLICT`，保留原件與分區紀錄。

雙 CAS 重播的 10 件產物逐位元一致。R331 兩次重播 384／385 秒，峰值 1017／988 MiB。F2、F4、F5 維持 `BLOCKED`，F0、F1、F3 本輪 `NOT_RUN`。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R330" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_CANDIDATE" --ocr-cache "$CENSUS_OCR_CACHE" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa
```

五份圖層的原始回應與候選證據均按 SHA 保存在 CAS。可用 `census requery-government-layers --baseline "$R330" --assets "$SOURCE_CAS" --out "$NEW_TRANSCRIPT"` 取得獨立的新時點回應。完整逐筆收據 SHA-256 `4e470c1cc4cf2dcde0defaa9ee92ebab54ad6492bc6c67acb083fe8e95c79ce5`。

[輪次摘要](round_summary_r331.json) · [逐格結果](census_missing_cells_r331.json.gz) · [官方圖層取得收據](census_government_requery_r331.json)
