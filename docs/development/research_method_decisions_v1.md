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

## 2026-11-29 的 Census 研究方法授權

授權來自研究者於 2026-11-29（Asia/Taipei）交付並指示執行的《AU_REE_V3 Census 研究方法決定與正式採納》。基準為 PR #72 合併版 `ebb6b8edd312b6ea845a9275f60d7fa57779665c`，研究截日為 2026-11-28（Asia/Taipei）。母體是 [475 個封存格](../research/cohort_admission_replay_receipt_v1.json) 及 [PR #72 現行候選結果](../research/census_derivation_production_receipt_v1.json)。新增用法於引用對應版本、完成其研究驗收的研究設定內生效。

| 決定 | 用途、母體與准入 | 版本與本輪驗證 |
| --- | --- | --- |
| 1．發行人截日現況 | 2025-11-29 至截日的最近一則已核驗發行人公告。逐格驗證上市狀態、代碼、開發商角色及 Project 主體。逐格回查缺少同版公開證據的 19 格。 | [現況驗證 v1](../research/census_issuer_current_verification_v1.json)含 132 鍵，新增 Kalkaroo 上市屬性一格。 |
| 2．Inferred-only | 在新版 R1 判斷中允許核驗的 Inferred-only 資源，保留分類旗標並比較含／不含案例。重跑 32 個已定位格。 | [研究設定 v4](../../config/research_profiles/au_ree_census_evidence_fill_v4.json)與 [R1 原件驗證](../research/census_r1_method_original_audit_v1.json)。Cowalinya 新增三格及一個 R1 鍵。 |
| 3．TREO−CeO₂ cutoff | 93 案聲明的新版 R1 用途。以原報 cutoff 定義、數值、Scope 及證據保留原有口徑，並與決定 2 合併產出四個 MCDA 對照組。 | [資源綁定 v7](../../config/research_profiles/resource_bindings_v7.json)及 [四組獨立 MCDA 結果](../research/census_method_decisions_production_receipt_v1.json)。 |
| 4．政府點位同版時間 | 原 26 案的 52 格。以同一資料集版本日通過時間 Gate 後，驗證對應 Project、位置角色及 Scope。 | [資料集版本收據 v1](../research/government_point_dataset_receipt_v1.json)記錄 52 格同版驗證及 18 格採納。 |
| 5．開發階段 | 維持現行有日期、有 Scope 的里程碑驗證，繼續採納符合現行證據規則的來源。 | [既有里程碑規則](../../src/au_ree_v3/development.py)及 [當輪 31 格逐格結果](../research/census_method_decisions_production_receipt_v1.json)，無新增階段值。 |
| 6．V2 礦床語義 | 回讀 27 個格並移植四組版本化詞表與順序，區分原報型態、普通黏土與探勘模型。 | [礦床設定 v1](../../config/research_profiles/deposit_classification_v1.json)與 [原件驗證](../research/deposit_classification_verification_v1.json)，新增五案的十格型態及代碼。 |
| 7．Census 衍生及揭露 | 以既有科學證據及正式輸入逐格處理 120 個公式清冊鍵，重算共 152 個數值／揭露目標。 | [組成公式 v1](../../config/research_profiles/census_composition_formulas_v1.json)與 [獨立原件及公式驗證](../research/census_method_decisions_production_receipt_v1.json)，新增 Wolverine 氧化物揭露計數一格。 |
