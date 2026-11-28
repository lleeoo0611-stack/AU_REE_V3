# 研究方法決定索引 v1

此索引列出已在正式主線執行的用途決定，初始依據為 `3984bf5f96f2d29e2b638584d3d1efe0c03650e7`。執行規則與可比性驗證依各列所指的版本。新授權須記錄研究者決定及日期、涵蓋的用途與母體、規則版本、驗證收據和生效範圍，核准後再更新索引。

| 方法 | 適用用途與範圍 | 核准實作與驗證 |
| --- | --- | --- |
| 原報資源限定條件 | Census 原件展示。保留來源角色、原報資源類別、cutoff 及材料和估算條件。 | [候選展示設定](../../config/research_profiles/resource_statement_review_v1.json) · [雙版證據](../research/resource_statement_relationships.md) |
| 資源分類 | 正式可比資源選值。採用既有核准的 JORC 合計類別。Inferred-only 依現有原報用途處理。 | [正式資源規則](../../src/au_ree_v3/resource_selection.py) · [原件驗證](../../tests/test_resource_comparability_challenge.py) |
| 資源估算 cutoff | 正式資源用途要求原報純 TREO 門檻。原報 `TREO−CeO₂` 保留其估算範圍及用途。 | [正式資源規則](../../src/au_ree_v3/resource_selection.py) · [原件回讀](../../tests/test_resource_relationships.py) |
| 正式 Census 衍生值 | 使用正式選定、同一聲明和相容材料化學基準的輸入。公式依註冊版本及適用範圍執行。 | [公式登錄](../../src/au_ree_v3/derivations.py) · [核准氧化物公式](../../config/research_profiles/census_oxide_derivations_v1.json) · [逐格回讀](../research/cohort_admission_replay.md) |
| 同聲明個別氧化物含量與 NdPr | v3 Census 研究設定。既有正式乾基噸數及同聲明已驗證的個別氧化物 ppm 須通過原件和輸入血緣核對。NdPr 要求 Nd₂O₃ 和 Pr₆O₁₁ 兩個成分俱全。 | [氧化物政策 v2](../../config/research_profiles/census_oxide_derivations_v2.json) · [適用設定](../../config/research_profiles/au_ree_census_evidence_fill_v3.json) · [原件獨立對照](../../tests/fixtures/census_component_derivation_oracle_v1.json) |
| MCDA 可比較性及權重 | 正式 MCDA 採用既有的準則、門檻、權重與各研究用途的相容性驗證。 | [MCDA 政策](../../src/au_ree_v3/fresh_decision_policy_v1.json) · [可比性規則](../../src/au_ree_v3/comparability.py) |
