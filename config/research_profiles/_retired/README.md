# 退役研究設定

依《AU_REE 開發治理規範 v3.2》保存已退出現行執行鏈的設定。原始位元組未變。右欄指定現行工作所用的後續設定。個別歷史探查設定保留原有資料契約，重播該輪時須使用原版路徑與原始程式。

R77–R81 的凍結候選各以原來的程式提交、研究設定與 CAS 重播。詳見[凍結版本的設定輸入清冊](../../../docs/research/census_frozen_profile_input_manifest_v1.json)。較早回讀若需要原始路徑，可在該研究程式提交的獨立 `git worktree` 執行。相同檔案在基準 `9f155de` 的舊路徑仍可用 `git show 9f155de:config/research_profiles/<原檔名>` 取回並核對 SHA。

R84A 把只由 R77–R81 凍結輸入清冊引用的 9 份展示設定移入此目錄。每個舊設定依清冊的 `input_tree_commit:path` 恢復，原始路徑和 SHA 以該提交的 Git blob 核對。現行設定、程式、工具與測試的引用仍須保留在現行路徑。

| 退役原檔 | 現行後續設定 | 處置理由 |
| --- | --- | --- |
| `au_ree_census_evidence_fill_v3.json` | `au_ree_census_evidence_fill_v5.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `au_ree_census_evidence_fill_v4.json` | `au_ree_census_evidence_fill_v5.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `au_ree_census_evidence_fill_v6.json` | `au_ree_census_evidence_fill_v7.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `census_attribute_batches_v3.json` | `census_attribute_batches_v4.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `census_attribute_batches_v5.json` | `census_attribute_batches_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `census_attribute_bindings_v5.json` | `census_attribute_bindings_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `census_attribute_bindings_v7.json` | `census_attribute_bindings_v8.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `composition_source_editions_v1.json` | `resource_bindings_v12.json` | 組成原件取得的早期候選清單，現行值以固定版本資源綁定、現行組成公式與逐案證據核對。 |
| `deposit_classification_v3.json` | `deposit_classification_v4.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `development_milestone_bindings_v5.json` | `development_milestone_bindings_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `development_milestone_bindings_v7.json` | `development_milestone_bindings_v8.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `issuer_current_bindings_v1.json` | `issuer_current_bindings_v2.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `issuer_current_bindings_v3.json` | `issuer_current_bindings_v4.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `lyons_recovered_resource_review_v1.json` | `resource_statement_review_v9.json` | Lyons 的單案原件回讀保留歷史；現行原報聲明使用統一核驗設定。 |
| `native_geography_source_seeds_v1.json` | `government_point_dataset_bindings_v4.json` | 保留歷史地理探查入口；現行官方點位使用已固定資料集與查核規則。 |
| `production_forecast_bindings_v3.json` | `production_forecast_bindings_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `production_forecast_bindings_v4.json` | `production_forecast_bindings_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `production_forecast_bindings_v5.json` | `production_forecast_bindings_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `public_source_version_candidates_v1.json` | `resource_bindings_v12.json` | 歷史公開版本探查清單保留；現行已查證資源由正式原件綁定引用。 |
| `public_source_version_native_review_v1.json` | `resource_statement_review_v9.json` | 現行原報聲明以統一逐表設定查核來源版本與 Scope。 |
| `resource_original_edition_candidates_v1.json` | `resource_bindings_v12.json` | 保留原件補件試驗清單；現行資源選值使用固定 SHA 的核准綁定。 |
| `resource_source_exact_recovery_v1.json` | `au_ree_census_evidence_fill_v11.json` | 保留舊版精確 SHA 補件試驗；現行建置以版本化來源清冊保全同版原件。 |
| `resource_statement_review_v3.json` | `resource_statement_review_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `resource_statement_review_v4.json` | `resource_statement_review_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `resource_statement_review_v5.json` | `resource_statement_review_v6.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `resource_table_geometry_review_v3.json` | `resource_table_geometry_review_v7.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `resource_table_geometry_review_v4.json` | `resource_table_geometry_review_v7.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `resource_table_geometry_review_v5.json` | `resource_table_geometry_review_v7.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `resource_table_geometry_review_v6.json` | `resource_table_geometry_review_v7.json` | 由同功能的後續設定接手，舊證據與規則設定留供歷史回讀。 |
| `source_edition_recovery_v1.json` | `au_ree_census_evidence_fill_v11.json` | 保留歷史搜尋及補件參數；現行研究以完整來源清冊和 CAS 重播。 |
| `yangibana_reacquired_resource_review_v1.json` | `resource_bindings_v12.json` | 現行綁定保留 Yangibana 專案總資源的 Scope、表格位置及原件 SHA。 |
| `yangibana_resource_source_routes_v1.json` | `resource_bindings_v12.json` | Yangibana 的探查路徑保留歷史；現行統一綁定使用真實所選原件。 |
| `yin_resource_source_routes_v1.json` | `resource_bindings_v12.json` | Yin 的探查路徑保留歷史；現行統一綁定原件和 Yin Ironstone Complex 資源範圍。 |
| `yttria_reacquired_resource_review_v1.json` | `resource_table_geometry_review_v10.json` | 保留歷史單案回讀設定；現行原生表格複核統一依幾何欄位與 Scope 規則。 |
| `production_forecast_bindings_v6.json` | `production_forecast_bindings_v11.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `production_forecast_bindings_v8.json` | `production_forecast_bindings_v11.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `production_forecast_bindings_v9.json` | `production_forecast_bindings_v11.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `resource_statement_review_v6.json` | `resource_statement_review_v10.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `resource_statement_review_v7.json` | `resource_statement_review_v10.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `resource_statement_review_v8.json` | `resource_statement_review_v10.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `resource_statement_review_v9.json` | `resource_statement_review_v10.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `resource_table_geometry_review_v7.json` | `resource_table_geometry_review_v11.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
| `resource_table_geometry_review_v9.json` | `resource_table_geometry_review_v11.json` | 只供已封存展示重播，由原始版本的 Git 路徑及指紋還原。 |
