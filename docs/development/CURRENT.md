# AU_REE_V3 現行研究入口

研究截日為 2026-11-28（Asia/Taipei）。目前的可重播研究候選是 `76019e1f3d269aa3d90ece61f488b5de8badad00cfbe27fec6244876b8950f81`，封存程式為 `b59bcdaf76ea5d5792bce55ef1943faa54b238fd`。F5 仍待獨立故障域讀回驗證。候選網站清冊 SHA 為 `c3720a500a82b6abe476437be62bbc6262a7897ffb6bf615bfc04f7fe5b442e1`。[本輪原件與研究收據](../research/census_v2_recovery_release_receipt_v1.json)

## 固定設定

| 角色 | 現行版本 |
| --- | --- |
| 研究設定 | [Census evidence fill v7](../../config/research_profiles/au_ree_census_evidence_fill_v7.json) |
| 原件綁定 | [Resource bindings v9](../../config/research_profiles/resource_bindings_v9.json) |
| 來源清冊 | `f2026e2fca68695309b0fb3473e7320a625d0b13abeb574a4a7c1eb43d10ac2f`，194 個唯一來源 SHA，201 個捕捉 |
| Census 與選值 | [51 欄契約](../../config/research_profiles/census_columns_v1.json)、[資源選值政策](../../src/au_ree_v3/resource_policy.py)、[MCDA v3](../../src/au_ree_v3/fresh_decision_policy_v3.json) |
| 文字及位置 | [屬性 v8](../../config/research_profiles/census_attribute_bindings_v8.json)、[屬性批次 v6](../../config/research_profiles/census_attribute_batches_v6.json)、[里程碑 v8](../../config/research_profiles/development_milestone_bindings_v8.json)、[礦床 v4](../../config/research_profiles/deposit_classification_v4.json)、[發行人 v4](../../config/research_profiles/issuer_current_bindings_v4.json)、[官方點位 v2](../../config/research_profiles/government_point_dataset_bindings_v2.json) |
| 科學衍生 | [組成公式 v1](../../config/research_profiles/census_composition_formulas_v1.json)、[氧化物 v2](../../config/research_profiles/census_oxide_derivations_v2.json) |
| 候選展示 | [原報聲明 v6](../../config/research_profiles/resource_statement_review_v6.json)、[原報表格 v7](../../config/research_profiles/resource_table_geometry_review_v7.json)、[預測 v6](../../config/research_profiles/production_forecast_bindings_v6.json) |
| 不適用 | [目的專屬證據 v1](../../config/research_profiles/census_applicability_bindings_v1.json) |

## 執行順序

1. 按原候選 manifest 的 `required_object_sha256` 從內容定址儲存（CAS）還原原件和證據。核對來源清冊、設定與本機工具環境，再以乾淨輸出目錄執行 `research build`。正式執行須把目前實際提交傳給 `--code-commit`。等價驗收另在隔離環境固定比較歸因。[研究輸入和計算](../research/census_v2_evidence_recovery_20261130.md#核准決定與原件)
2. 使用 `research replay --offline` 對封存候選重播。`--release-root` 指向保存 `releases/` 的根目錄，`--store` 指向已還原的 CAS。`research compare` 驗證逐格輸出、MCDA 與版本對照。新研究有授權建立候選時使用 `research archive`。[候選封存與重播收據](../research/census_v2_recovery_release_receipt_v1.json)
3. 用固定網站輸入與建置收據執行 `research build-display`，依序執行 `research build-site --mode candidate` 與 `research verify-site --mode candidate`，再跑 Chromium 互動驗收。完整候選含原報聲明、原表、歷史原件、經核驗預測與官方點位。[網站版本與證據](../research/census_v2_evidence_recovery_20261130.md#驗收及工程成本)

```bash
profile=config/research_profiles/au_ree_census_evidence_fill_v7.json
bindings=config/research_profiles/resource_bindings_v9.json
candidate=76019e1f3d269aa3d90ece61f488b5de8badad00cfbe27fec6244876b8950f81

au-ree-v3 research build --profile "$profile" --bindings "$bindings" \
  --sources "$SOURCE_MANIFEST" --assets "$RESTORED_CAS" \
  --out "$NEW_BUILD_DIR" --code-commit "$(git rev-parse HEAD)"
au-ree-v3 research replay --offline --release-root "$RELEASE_ROOT" \
  --release-id "$candidate" --store "$RESTORED_CAS" --out "$NEW_REPLAY_DIR"
```

## 查核結果與阻擋

- 93 案 × 51 欄的正式 Census 有值 1,291 格，候選網站有值 1,323 格。已核驗描述為 170 格，正式科學值 43 格。MCDA 可比較鍵 7 個，完整 R1＋S1 案 2，六構面完整案 0。[本輪科學結果](../research/census_v2_evidence_recovery_20261130.md)
- 40 個待補 SHA 和 1,218 個歷史缺格保留逐來源、逐格收據。R76 候選 `c8f9dd81440239c86a695c37af577be2b1d40877d9f7c968a39653fe19f5eb1c` 繼續供歷史切換。[來源收據](../research/v2_source_recovery_v1.json) · [缺格清冊](../research/census_v2_recovery_residual_v1.csv)
- 雙 CAS 冷重播及候選網站驗證已完成。F5 依決定 13 維持 BLOCKED。[方法決定](research_method_decisions_v1.md) · [檔案生命週期](file_lifecycle_r77.csv)
