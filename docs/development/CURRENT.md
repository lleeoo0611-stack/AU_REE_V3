# AU_REE_V3 現行研究入口

研究截日為 2026-11-28（Asia/Taipei）。目前可重播的研究候選是 `c8f9dd81440239c86a695c37af577be2b1d40877d9f7c968a39653fe19f5eb1c`，封存程式為 `5f2f2623270bcb9f83667c2ba5e9609f55d894bc`。F5 尚缺獨立故障域及讀回證據，網站資料維持候選預覽。候選公開資料清冊 SHA 為 `7dcc89f55e30453a58ceee9bfe63ffc1311ed48e156c9bb5e3a9098aa42cddfc`。[原件及候選收據](../research/census_method_decisions_r76_production_receipt_v1.json)

## 固定設定

| 角色 | 現行版本 |
| --- | --- |
| 研究設定 | [Census evidence fill v6](../../config/research_profiles/au_ree_census_evidence_fill_v6.json) |
| 原件綁定 | [Resource bindings v8](../../config/research_profiles/resource_bindings_v8.json) |
| 來源清冊 | `d375f45336c3ca5345cdb6cabdd8b816fb2d53b91c812f1df20e2ee484a59a30`，167 個唯一來源 SHA，173 個捕捉 |
| Census 與選值 | [51 欄契約](../../config/research_profiles/census_columns_v1.json)、[資源選值政策](../../src/au_ree_v3/resource_policy.py)、[MCDA v3](../../src/au_ree_v3/fresh_decision_policy_v3.json) |
| 文字及位置 | [屬性 v7](../../config/research_profiles/census_attribute_bindings_v7.json)、[屬性批次 v5](../../config/research_profiles/census_attribute_batches_v5.json)、[里程碑 v7](../../config/research_profiles/development_milestone_bindings_v7.json)、[礦床 v3](../../config/research_profiles/deposit_classification_v3.json)、[發行人 v3](../../config/research_profiles/issuer_current_bindings_v3.json)、[官方點位 v1](../../config/research_profiles/government_point_dataset_bindings_v1.json) |
| 科學衍生 | [組成公式 v1](../../config/research_profiles/census_composition_formulas_v1.json)、[氧化物 v2](../../config/research_profiles/census_oxide_derivations_v2.json) |
| 候選展示 | [原報聲明 v5](../../config/research_profiles/resource_statement_review_v5.json)、[原報表格 v6](../../config/research_profiles/resource_table_geometry_review_v6.json)、[預測 v5](../../config/research_profiles/production_forecast_bindings_v5.json) |

## 執行順序

1. 按原候選 manifest 的 `required_object_sha256` 從內容定址儲存（CAS）還原原件和證據。核對來源清冊、設定與本機工具環境，再以乾淨輸出目錄執行 `research build`。正式執行須把目前實際提交傳給 `--code-commit`。等價驗收另在隔離環境固定比較歸因。[研究輸入和計算](../research/census_method_decisions_20261130.md#科學採納與證據範圍)
2. 使用 `research replay --offline` 對封存候選重播。`--release-root` 指向保存 `releases/` 的根目錄，`--store` 指向已還原的 CAS。`research compare` 驗證逐格輸出、MCDA 與版本對照。新研究有授權建立候選時使用 `research archive`。[候選封存與重播收據](../research/census_method_decisions_r76_production_receipt_v1.json)
3. 用固定網站輸入與建置收據執行 `research build-display`，依序執行 `research build-site --mode candidate` 與 `research verify-site --mode candidate`，再跑 Chromium 互動驗收。完整候選含原報聲明、原表、歷史原件、經核驗預測與官方點位。[網站版本與證據](../research/census_method_decisions_20261130.md#驗收與工程成本)

```bash
profile=config/research_profiles/au_ree_census_evidence_fill_v6.json
bindings=config/research_profiles/resource_bindings_v8.json
candidate=c8f9dd81440239c86a695c37af577be2b1d40877d9f7c968a39653fe19f5eb1c

au-ree-v3 research build --profile "$profile" --bindings "$bindings" \
  --sources "$SOURCE_MANIFEST" --assets "$RESTORED_CAS" \
  --out "$NEW_BUILD_DIR" --code-commit "$(git rev-parse HEAD)"
au-ree-v3 research replay --offline --release-root "$RELEASE_ROOT" \
  --release-id "$candidate" --store "$RESTORED_CAS" --out "$NEW_REPLAY_DIR"
```

## 查核結果與阻擋

- 固定候選包含 43 格正式科學值、163 格已核驗描述、7 個可比較 Project × Criterion、2 個完整 R1＋S1 案及 0 個六構面完整案。七組 R1 對照按全部納入、排除 Inferred-only、排除 TREO−CeO₂ cutoff、排除非 TREO cutoff、排除日期上界、排除鈰換算及排除全部的順序為 5／4／3／4／5／5／2。[本輪原件與投影實測](../research/census_method_decisions_20261130.md)
- 固定 475 格與依賴的逐鍵結果保存在版本化收據。Circle Valley 新增兩個原報及一個正式含量衍生格，Barkly 異版原報保留審閱，Mount Ridley 的鈰物種仍有原件衝突。Cannie 證據保留為候選。[固定母體](../research/census_method_decisions_r76_fixed_cohort_v1.json.gz) · [原件證據](../research/census_resource_method_scope_r76_v1.json)
- R75 候選與其網站原報審閱設定繼續保留。R76 已進入新版研究候選，F5 依決定 13 維持受阻。[R75 研究收據](../research/census_evidence_production_release_receipt_v1.json) · [R76 檔案生命週期](file_lifecycle_r76.csv) · [歷史執行入口](../../archive/README.md)
