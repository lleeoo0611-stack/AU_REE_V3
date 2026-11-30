# AU_REE_V3 現行研究入口

研究截日為 2026-11-28（Asia/Taipei）。目前的可重播研究候選是 `6ae789d2afb781bfb8f4f5f1558f242e2fe02ddbfe70ba49b79cf9f9b8905b07`，封存程式為 `e3b4d79839b9058362fd8cd506e2db14b8493eb3`。F5 仍待獨立故障域讀回驗證。候選網站清冊 SHA 為 `8326ce5719007d17c0d00809b4e475965bba93ee96f9575961d2785e16b322d3`。[本輪原件與研究收據](../research/census_archived_publication_release_receipt_v1.json)

## 固定設定

| 角色 | 現行版本 |
| --- | --- |
| 研究設定 | [Census evidence fill v9](../../config/research_profiles/au_ree_census_evidence_fill_v9.json) |
| 原件綁定 | [Resource bindings v10](../../config/research_profiles/resource_bindings_v10.json) |
| 來源清冊 | `880df84b0cfc1adbf589841c61b0f0c8d3277b8087dffa3bb01006fedb9f488f`，244 個唯一來源 SHA，260 筆 HTTP 與 5 筆封存復原 |
| Census 與選值 | [51 欄契約](../../config/research_profiles/census_columns_v1.json)、[資源選值政策](../../src/au_ree_v3/resource_policy.py)、[MCDA v3](../../src/au_ree_v3/fresh_decision_policy_v3.json) |
| 文字及位置 | [屬性 v10](../../config/research_profiles/census_attribute_bindings_v10.json)、[屬性批次 v8](../../config/research_profiles/census_attribute_batches_v8.json)、[里程碑 v10](../../config/research_profiles/development_milestone_bindings_v10.json)、[礦床 v6](../../config/research_profiles/deposit_classification_v6.json)、[發行人 v5](../../config/research_profiles/issuer_current_bindings_v5.json)、[官方點位 v3](../../config/research_profiles/government_point_dataset_bindings_v3.json) |
| 科學衍生 | [組成公式 v1](../../config/research_profiles/census_composition_formulas_v1.json)、[氧化物 v2](../../config/research_profiles/census_oxide_derivations_v2.json) |
| 候選展示 | [原報聲明 v8](../../config/research_profiles/resource_statement_review_v8.json)、[原報表格 v9](../../config/research_profiles/resource_table_geometry_review_v9.json)、[預測 v8](../../config/research_profiles/production_forecast_bindings_v8.json) |
| 不適用 | [目的專屬證據 v1](../../config/research_profiles/census_applicability_bindings_v1.json) |

## 執行順序

1. 按原候選 manifest 的 `required_object_sha256` 從內容定址儲存（CAS）還原原件和證據。核對來源清冊、設定與本機工具環境，再以乾淨輸出目錄執行 `research build`。正式執行須把目前實際提交傳給 `--code-commit`。等價驗收另在隔離環境固定比較歸因。[研究輸入和計算](../research/census_archived_publication_20261130.md#決定-18)
2. 使用 `research replay --offline` 對封存候選重播。`--release-root` 指向保存 `releases/` 的根目錄，`--store` 指向已還原的 CAS。`research compare` 驗證逐格輸出、MCDA 與版本對照。新研究有授權建立候選時使用 `research archive`。[候選封存與重播收據](../research/census_archived_publication_release_receipt_v1.json)
3. 用固定網站輸入與建置收據執行 `research build-display`，依序執行 `research build-site --mode candidate` 與 `research verify-site --mode candidate`，再跑 Chromium 互動驗收。完整候選含原報聲明、原表、歷史原件、經核驗預測與官方點位。[網站版本與證據](../research/census_archived_publication_20261130.md#驗收及工程成本)

```bash
profile=config/research_profiles/au_ree_census_evidence_fill_v9.json
bindings=config/research_profiles/resource_bindings_v10.json
candidate=6ae789d2afb781bfb8f4f5f1558f242e2fe02ddbfe70ba49b79cf9f9b8905b07

au-ree-v3 research build --profile "$profile" --bindings "$bindings" \
  --sources "$SOURCE_MANIFEST" --assets "$RESTORED_CAS" \
  --out "$NEW_BUILD_DIR" --code-commit "$(git rev-parse HEAD)"
au-ree-v3 research replay --offline --release-root "$RELEASE_ROOT" \
  --release-id "$candidate" --store "$RESTORED_CAS" --out "$NEW_REPLAY_DIR"
```

## 查核結果與阻擋

- Census 有值 1,363 格，候選網站有值 1,402 格，已核驗描述 224 格，正式科學值 46 格。MCDA 可比較鍵 8 個，完整 R1＋S1 2 案，六構面 0 案。[科學與工程結果](../research/census_archived_publication_20261130.md)
- R78 待驗證的 175 格有 12 格通過、10 格拒絕、153 格受阻，0 格未執行。候選網站可切換 R78 `4deb8bd7ce2e6ffa46eabeffc07b07b83d758d90325d3f252b447625f70354ad`。[逐格用途清冊](../research/census_r79_purpose_dispositions_v1.csv.gz) · [來源清冊](../research/census_archived_publication_sources_on_v1.json.gz)
- 決定 18 已生效，及格的五份封存原件只新增來源時間資格。雙 CAS 冷重播與候選瀏覽器檢查通過。F5 維持 BLOCKED。[方法決定](research_method_decisions_v1.md) · [檔案生命週期](file_lifecycle_r79.csv)
