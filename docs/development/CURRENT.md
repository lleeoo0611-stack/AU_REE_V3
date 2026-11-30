# AU_REE_V3 現行研究入口

研究截日為 **2026-11-30（Asia/Taipei）**，R82 候選為 b61ca9bb9ff4bcb521976f5df311270b341faf9a5b61d3ff228a013bd0764b3c。科學封存提交為 122f5770a5663f892c11b5fe21eec853c5a0998f，候選網站清冊 SHA 為 606b85f7d69a84160c76dcff0de5c7d1af4b9310b5c1b7e7c888e8c3fc92b7e8。F5 為 BLOCKED，候選供離線研究與網站預覽。[R82 報告](../research/census_capture_edition_r82_20261130.md) · [不可變候選](../research/census_capture_edition_release_manifest_v1.json)

| 執行角色 | 固定版本 |
|---|---|
| 研究設定與截日 | [v12](../../config/research_profiles/au_ree_census_evidence_fill_v12.json) · [R82 凍結清冊](../../config/research_profiles/acquisition_freeze_capture_edition_v1.json) |
| 資源與公式 | [原件綁定 v13](../../config/research_profiles/resource_bindings_v13.json) · [Census 組成公式](../../config/research_profiles/census_composition_formulas_v1.json) |
| 持有人與發行人 | [持有人 v3](../../config/research_profiles/project_holders_v3.json) · [官方政府快照](../../config/research_profiles/government_title_editions_v1.json) · [49 案核驗](../research/holder_issuer_link_review_v1.json) |
| 研究輸出與比較 | [固定工作清冊](../research/census_rolling_cutoff_audit_v2.json) · [MCDA 證據旗標對照](../research/census_decision_evidence_comparison_v1.json) |
| 網站展示 | [預測 v11](../../config/research_profiles/production_forecast_bindings_v11.json) · [聲明 v10](../../config/research_profiles/resource_statement_review_v10.json) · [表格版面 v11](../../config/research_profiles/resource_table_geometry_review_v11.json) |
| 規範 | [治理 v3.2](au_ree_development_governance_v3.2.txt) · [方法決定索引](research_method_decisions_v1.md) · [原因代碼](reason_codes_v1.md) |

使用研究收據所列 CAS 與不可變清冊執行離線重播。候選包含 93 案、51 欄及兩份獨立本機 CAS 核驗。F0–F4 通過，R77–R81 可依各版的封存程式重現原有八項科學產物，同屬候選網站可切換版本。[研究收據](../research/census_capture_edition_release_receipt_v1.json) · [重播包](../research/census_capture_edition_replay_v1.tar.gz)

Census 有值 1,397 格，候選網站 1,434 格，核驗描述與位置 265 格，正式科學值 49 格。正式 MCDA 保留 8 個鍵和兩案完整 R1＋S1。現行持有人表包含 69 筆政府登記，確認上市 30 案、下市 2 案及 UNKNOWN 61 案。[持有人表](../research/project_holders_v3.csv) · [67 案缺口](../research/issuer_gap_classification_v4.csv) · [生命週期](file_lifecycle_r82.csv)
