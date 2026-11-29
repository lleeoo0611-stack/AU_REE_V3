# AU_REE_V3 現行研究入口

研究截日為 2026-11-28（Asia/Taipei）。目前可重播的研究候選是 `a1593053647847e9f208f4c475489e97ba402a16575dfc45cb229973ba1fc793`，封存程式為 `01eb6d9530b634d3f916da8dcb8df1b655e77c14`。F5 尚缺獨立故障域及讀回證據，網站資料維持候選預覽。候選公開資料清冊 SHA 為 `eaaaa76f493dbd54e024054cf948db622687b6a364e453401bc6a2b9644ca60c`。[原件及候選收據](../research/census_evidence_production_release_receipt_v1.json)

## 固定設定

| 角色 | 現行版本 |
| --- | --- |
| 研究設定 | [Census evidence fill v5](../../config/research_profiles/au_ree_census_evidence_fill_v5.json) |
| 原件綁定 | [Resource bindings v7](../../config/research_profiles/resource_bindings_v7.json) |
| 來源清冊 | `d459f4ffc00ed3b07032941dfff05cc62c36e20a5db26a0566bab39083b13a8c`，153 個唯一來源 SHA，158 個捕捉 |
| Census 與選值 | [51 欄契約](../../config/research_profiles/census_columns_v1.json)、[資源選值政策](../../src/au_ree_v3/resource_policy.py)、[MCDA v2](../../src/au_ree_v3/fresh_decision_policy_v2.json) |
| 文字及位置 | [屬性 v6](../../config/research_profiles/census_attribute_bindings_v6.json)、[屬性批次 v4](../../config/research_profiles/census_attribute_batches_v4.json)、[里程碑 v6](../../config/research_profiles/development_milestone_bindings_v6.json)、[礦床 v2](../../config/research_profiles/deposit_classification_v2.json)、[發行人 v2](../../config/research_profiles/issuer_current_bindings_v2.json)、[官方點位 v1](../../config/research_profiles/government_point_dataset_bindings_v1.json) |
| 科學衍生 | [組成公式 v1](../../config/research_profiles/census_composition_formulas_v1.json)、[氧化物 v2](../../config/research_profiles/census_oxide_derivations_v2.json) |
| 候選展示 | [原報聲明 v4](../../config/research_profiles/resource_statement_review_v4.json)、[原報表格 v5](../../config/research_profiles/resource_table_geometry_review_v5.json)、[預測 v4](../../config/research_profiles/production_forecast_bindings_v4.json) |

## 執行順序

1. 按原候選 manifest 的 `required_object_sha256` 從內容定址儲存（CAS）還原原件和證據。核對來源清冊、設定與本機工具環境，再以乾淨輸出目錄執行 `research build`。正式執行須把目前實際提交傳給 `--code-commit`。等價驗收另在隔離環境固定比較歸因。[研究輸入和計算](../research/census_evidence_production_20261129.md#固定來源與工程變更)
2. 使用 `research replay --offline` 對封存候選重播。`--release-root` 指向保存 `releases/` 的根目錄，`--store` 指向已還原的 CAS。`research compare` 驗證逐格輸出、MCDA 與版本對照。新研究有授權建立候選時使用 `research archive`。[候選封存與重播收據](../research/census_evidence_production_release_receipt_v1.json)
3. 用固定網站輸入與建置收據執行 `research build-display`，依序執行 `research build-site --mode candidate` 與 `research verify-site --mode candidate`，再跑 Chromium 互動驗收。完整候選含原報聲明、原表、歷史原件、經核驗預測與官方點位。[網站版本與證據](../research/census_evidence_production_20261129.md#驗收與工程成本)

```bash
profile=config/research_profiles/au_ree_census_evidence_fill_v5.json
bindings=config/research_profiles/resource_bindings_v7.json
candidate=a1593053647847e9f208f4c475489e97ba402a16575dfc45cb229973ba1fc793

au-ree-v3 research build --profile "$profile" --bindings "$bindings" \
  --sources "$SOURCE_MANIFEST" --assets "$RESTORED_CAS" \
  --out "$NEW_BUILD_DIR" --code-commit "$(git rev-parse HEAD)"
au-ree-v3 research replay --offline --release-root "$RELEASE_ROOT" \
  --release-id "$candidate" --store "$RESTORED_CAS" --out "$NEW_REPLAY_DIR"
```

## 查核結果與阻擋

- 固定資料包含 40 格正式科學值、76 格已驗證描述、7 個可比較 Project × Criterion、2 個完整 R1＋S1 案及 0 個六構面完整案。四組 R1 比較案為 5／4／3／3，完整 R1＋S1 案為 2／2／1／1。[本輪原件與投影實測](../research/census_evidence_production_20261129.md)
- 固定 475 格原始漏斗有 364 格受阻及 40 格未通過關卡。Wolverine 另有同一聲明的 Dy₂O₃ 衝突，合併口徑為 365 格受阻。32 個 Inferred-only 目標保留其逐格科學准入理由。31 個固定里程碑鍵有一格通過、30 格尚待合格證據。[固定母體逐格證據](../research/census_evidence_production_cohort_receipt_v1.json)
- R73 研究候選保留原封存。R74 的跨模組介面與原驗收指紋維護於工程整理報告。歷史工具與設定的還原命令附於生命週期清冊。[R73 研究收據](../research/census_method_decisions_production_receipt_v1.json) · [R74 工程整理](../research/research_pipeline_consolidation.md) · [R75 檔案生命週期](file_lifecycle_r75.csv) · [歷史執行入口](../../archive/README.md)
