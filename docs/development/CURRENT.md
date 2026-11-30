# AU_REE_V3 現行研究入口

研究截日為 2026-11-30（Asia/Taipei）。目前的可重播研究候選是 `c345711259d025dd9b86c0f0ff1f5bf0cf2730852c82586aeac99bff1df95a75`，封存程式為 `03721884eb942b8fa36d97084aeca8737cbf6044`。F5 仍待獨立故障域讀回驗證。候選網站清冊 SHA 為 `4556b97c88ec481ae9ac9fe4df957e9c63b51ece90a8e491d7ed0b0c62251d83`。[本輪原件與研究收據](../research/census_rolling_cutoff_release_receipt_v1.json)

## 固定設定

| 角色 | 現行版本 |
| --- | --- |
| 研究設定 | [Census evidence fill v11](../../config/research_profiles/au_ree_census_evidence_fill_v11.json) |
| 原件綁定 | [Resource bindings v12](../../config/research_profiles/resource_bindings_v12.json) |
| 來源清冊 | `75ae103affe21f192da814f049b8672d926a2e38945909fa7216f7b9bd378b63`，257 個唯一來源 SHA，284 筆 HTTP 版次與 5 筆封存復原 |
| Census 與選值 | [51 欄契約](../../config/research_profiles/census_columns_v1.json)、[資源選值政策](../../src/au_ree_v3/resource_policy.py)、[MCDA v4](../../src/au_ree_v3/fresh_decision_policy_v4.json) |
| 文字及位置 | [屬性 v11](../../config/research_profiles/census_attribute_bindings_v11.json)、[屬性批次 v9](../../config/research_profiles/census_attribute_batches_v9.json)、[里程碑 v12](../../config/research_profiles/development_milestone_bindings_v12.json)、[礦床 v8](../../config/research_profiles/deposit_classification_v8.json)、[發行人 v6](../../config/research_profiles/issuer_current_bindings_v6.json)、[官方點位 v4](../../config/research_profiles/government_point_dataset_bindings_v4.json) |
| 持有人 | [93 案持有人設定](../../config/research_profiles/project_holders_v2.json)、[核驗表](../research/project_holders_v2.csv) |
| 科學衍生 | [組成公式 v1](../../config/research_profiles/census_composition_formulas_v1.json)、[氧化物 v2](../../config/research_profiles/census_oxide_derivations_v2.json) |
| 候選展示 | [原報聲明 v9](../../config/research_profiles/resource_statement_review_v9.json)、[原報表格 v10](../../config/research_profiles/resource_table_geometry_review_v10.json)、[預測 v10](../../config/research_profiles/production_forecast_bindings_v10.json) |
| 不適用 | [目的專屬證據 v1](../../config/research_profiles/census_applicability_bindings_v1.json) |
| 截日與公告 | [抓取凍結清冊](../../config/research_profiles/acquisition_freeze_2026-11-30.json)、發行人窗口 36 個月、[12 個月對照](../../config/research_profiles/au_ree_census_evidence_fill_v11_12month_comparator.json) |

## 執行順序

1. 按原候選 manifest 的 `required_object_sha256` 從內容定址儲存（CAS）還原原件和證據。核對來源清冊、設定與本機工具環境，再以乾淨輸出目錄執行 `research build`。正式執行須把目前實際提交傳給 `--code-commit`。等價驗收另在隔離環境固定比較歸因。[研究輸入和計算](../research/census_rolling_cutoff_r81_20261130.md#研究者決定與抓取)
2. 使用 `research replay --offline` 對封存候選重播。`--release-root` 指向保存 `releases/` 的根目錄，`--store` 指向已還原的 CAS。`research compare` 驗證逐格輸出、MCDA 與版本對照。新研究有授權建立候選時使用 `research archive`。[候選封存與重播收據](../research/census_rolling_cutoff_release_receipt_v1.json)
3. 用固定網站輸入與建置收據執行 `research build-display`，依序執行 `research build-site --mode candidate` 與 `research verify-site --mode candidate`，再跑 Chromium 互動驗收。完整候選含原報聲明、原表、歷史原件、經核驗預測與官方點位。[網站版本與證據](../research/census_rolling_cutoff_r81_20261130.md#工程與驗收)

```bash
profile=config/research_profiles/au_ree_census_evidence_fill_v11.json
bindings=config/research_profiles/resource_bindings_v12.json
candidate=c345711259d025dd9b86c0f0ff1f5bf0cf2730852c82586aeac99bff1df95a75

au-ree-v3 research build --profile "$profile" --bindings "$bindings" \
  --sources "$SOURCE_MANIFEST" --assets "$RESTORED_CAS" \
  --out "$NEW_BUILD_DIR" --code-commit "$(git rev-parse HEAD)"
au-ree-v3 research replay --offline --release-root "$RELEASE_ROOT" \
  --release-id "$candidate" --store "$RESTORED_CAS" --out "$NEW_REPLAY_DIR"
```

## 查核結果與阻擋

- Census 有值 1,389 格，候選網站 1,428 格，已核驗描述與位置 255 格，正式科學值 46 格。MCDA 可比較鍵 8 個，完整 R1＋S1 2 案，六構面 0 案。[R81 研究報告](../research/census_rolling_cutoff_r81_20261130.md)
- 93 案持有人與上市表逐案記錄。1,180 格用途中，NOT_RUN 與 PURPOSE_REVIEW_INSUFFICIENT 均為 0；固定 475 格的值差異逐格附原因。[持有人表](../research/project_holders_v2.csv) · [67 案缺口](../research/issuer_gap_classification_v3.csv)
- 決定 27、28 隨 R81 候選生效。R77–R80 的截日為 2026-11-28，網站可自候選入口切換。F5 維持 BLOCKED。[方法決定](research_method_decisions_v1.md) · [檔案生命週期](file_lifecycle_r81.csv)
