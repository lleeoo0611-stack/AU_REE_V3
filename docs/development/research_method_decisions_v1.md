# 研究方法決定索引 v1

> 現行索引已由 [研究方法主題政策 v2](research_method_policies_v2.md) 取代。此頁保存 v1 的授權與封存參照。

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

## 2026-11-30 的 Census 研究方法授權

本次使用者交付並指示執行的附件《AU_REE_V3 第 76 輪：方法決定 8–12 的產量輪》載明研究者賴力維於 2026-11-30 確認。原附件 SHA-256 為 `dad23518a51d4265ddd98c6eaccccc9c08d6772a40544fbb7370e7eaeb3eea0a`，起點為 `4a9bf79442d4f6403cf4bb8759b71ee5ee7f490d`。規則於引用各項版本並完成科學驗證的新候選中生效。第 11 項只替代決定 5 中 Census 對探勘階段的使用範圍，決定 5 的原里程碑驗證、B1 以上代碼與 D1 繼續生效。

| # | 決定 | 原附件內容 |
| --- | --- | --- |
| 8 | 估算有效日的替代 | 原件沒有明示估算有效日時，若該原件就是此資源聲明的**首次公布**（不是引用舊估算），以原件公開日當「不晚於」上界，標 `ESTIMATE_DATE_UPPER_BOUND_PUBLICATION`。引用、重述或摘要舊估算的原件不適用。MCDA 另報排除此旗標的對照。 |
| 9 | 非 TREO 主 cutoff | 主 cutoff 為 MREO、NdPr、Nb₂O₅ 等非 TREO 定義時，比照決定 3：保留原報定義、數值、Scope，不換算，標 `CUTOFF_BASIS_NON_TREO`。MCDA 另報排除此旗標的對照。 |
| 10 | 發行人屬性拆兩段 | 上市狀態、ASX 代碼是**發行人**的屬性，拆成兩段證據：(a) Project→發行人連結：截日前 12 個月內，該發行人公告、季報或年報以名稱或礦權號點名此 Project；(b) 發行人→屬性：由發行人公告索引本身證明。兩段都成立就通過。**開發商／營運角色不適用**，維持現行規則，仍需 Project 營運證據。 |
| 11 | 探勘階段 | 改變 R73 決定 5：移植 V2 的探勘階段代碼，不另創新代碼。來源是 V2 commit `8b45191` 的 `src/au_ree_v2/stage_rules.py`：`A1`＝EXPLORATION_WITHOUT_SELECTED_MRE、`A2`＝EXPLORATION_WITH_SELECTED_MRE，類別都是「探勘」。A1／A2 的分界沿用 V3 現行的選定資源（有選定 MRE 就是 A2）。V3 的證據門檻不放寬：要有日期、有 Project Scope 的探勘活動證據（鑽探、化驗、地化調查）。只有探勘、沒有日期的，仍然受阻。A1／A2 不進 D1，也不進 MCDA。B1 以上的代碼和 V3 現行里程碑規則不動。 |
| 12 | Ce₂O₃ 印刷物種 | 以鈰質量守恆換算 Ce₂O₃→CeO₂（係數 2·M(CeO₂)/M(Ce₂O₃) ≈ 1.0487，由 config 的原子量表計算並標出處，不寫死）。品位與含量乘係數，礦量不變。TREO 只替換鈰分項（TREO − Ce₂O₃ ＋ CeO₂）；缺 Ce 分項、或原件沒寫 TREO 用哪種鈰氧化物加總的，維持受阻，不猜。cutoff 不換算，保留原報值，加旗標。換算後保留原印刷精度區間（區間跟著乘係數）。標 `SPECIES_CONVERTED_CE2O3_TO_CEO2`，原值與係數一起保留。本輪只做 Ce；Pr₆O₁₁、Tb₄O₇ 不動。V2 時期 Splinter 換算（2026-11-11 研究者核准）是先例。 |
| 13 | F5 | 本輪不排 F5。等研究者提供已核准的外部儲存設定與身分，或另定第二故障域的定義，再另開一輪。 |

| 決定 | 生效設定與驗證 |
| --- | --- |
| 8、9 | [資源綁定 v8](../../config/research_profiles/resource_bindings_v8.json)、[政策與旗標](../../src/au_ree_v3/resource_policy.py)、[93 案原件驗證](../research/census_resource_method_scope_r76_v1.json) |
| 10 | [發行人綁定 v3](../../config/research_profiles/issuer_current_bindings_v3.json)、[223 鍵驗證](../research/census_issuer_current_verification_v3.json) |
| 11 | [階段綁定 v7](../../config/research_profiles/development_milestone_bindings_v7.json)、[原件與 V2 等價驗證](../research/census_exploration_stage_receipt_v1.json) |
| 12 | [鈰原子量與化學式](../../src/au_ree_v3/cerium_atomic_weights_v1.json)、[物種及印刷精度驗證](../research/census_cerium_evidence_receipt_v1.json) |
| 13 | [本輪驗收與候選狀態](../research/census_method_decisions_r76_production_receipt_v1.json) |

上述決定在 [研究設定 v6](../../config/research_profiles/au_ree_census_evidence_fill_v6.json) 及 [MCDA 政策 v3](../../src/au_ree_v3/fresh_decision_policy_v3.json) 生效。原版本照其各自的封存程式與政策重播。

## 2026-11-30 的歷史原件尋回方法授權

本次使用者交付並指示執行的《AU_REE_V3 第 77 輪：V2 歷史值一次重抓、一次重核》載明研究者賴力維於 2026-11-30 確認。原附件 SHA-256 為 `a3159d85f5c6ae5c23c16d3bfa67b35ece501c4cd80907be272083472befb7b0`。起點為 `ebc7bd94513e07e53d9fc5acea81bb49689a9272`，適用研究截日 2026-11-28（Asia/Taipei）的 93 案。各方法依對應的新設定和用途驗證生效。

| # | 決定 | 原附件內容 |
| --- | --- | --- |
| 14 | 同聲明印刷精度衝突 | 同一份聲明、同一 Scope 與資源分類內，同一量值在不同位置（表格、內文、摘要）印出不同精度時，取**小數位數最多**的那個。若數值在各自的印刷精度區間內**互不相容**（不只是四捨五入差異），以**表格**為準。標 `PRINTED_PRECISION_RECONCILED` 或 `TABLE_PRECEDENCE`，所有版本的原件位置一起保留。不同聲明、不同 Scope 之間不適用。 |
| 15 | 礦權中心點當代表點 | 沒有礦場或礦床點時，可用該 Project 礦權的中心點當座標，標 `REPRESENTATIVE_POINT_TENEMENT`，記礦權號與資料集版本日（時間證據比照決定 4）。進 Census 展示，**不進 MCDA**。一個 Project 有多個礦權時，只在礦權清單可由原件綁定到該 Project 時才算，記錄用了哪幾個礦權與計算方式。 |
| 16 | 不適用路徑 | 資源與組成類欄位在有**正面證據**時記為 `NOT_APPLICABLE`：(a) 發行人在截日前 12 個月內的公告明示該 Project 尚無資源估算；或 (b) 該 Project 已核驗為 A1（決定 11），且發行人公告索引在同一期間內查無該 Project 的資源估算公告。兩者都要記證據位置。沒有正面證據的仍是 `UNKNOWN`，不得因為「查不到」就記不適用。 |
| 17 | 開發商角色 | 發行人在截日前 12 個月內的原件中，同時 (a) 持有該 Project 礦權權益，且 (b) 自述為該 Project 的 operator 或 manager，就算開發商，標 `ISSUER_SELF_DESCRIBED_OPERATOR`，記兩段證據位置。只持有權益、沒有自述營運角色的，維持受阻。 |

## 2026-11-30 的 V2 封存時間證據授權

本次授權來自使用者在 R79 開發對話中要求「開始進行r79開發」，並按其採用的 R79 執行稿實施。執行稿 SHA-256 為 `3676ef058a6d49baf193067c793a3ff2bfc7780ed28d60aa138d0ec29b43073d`，基準為 PR #78 合併提交 `e7f3823c2158256d8202b40bbe398a28279069b7`。適用範圍為 R79 研究截日、五個固定原件 SHA 與其 30 個關聯格，證據契約為 `v2-archived-publication-v1`。[適用範圍與逐件原件驗證](../research/census_archived_publication_originals_v1.json)

| # | 決定 | 原附件內容 |
| --- | --- | --- |
| 18 | V2 封存同版原件的時間證據 | 原件位元組的 SHA 與公開 repo `lleeoo0611-stack/AU_REE_V2` 已封存快照的 SHA 完全相同，該快照的 commit 早於研究截日，且 V2 記錄了取得時的公開 URL，就視為截日前已公開，標 `V2_ARCHIVED_PRECUTOFF_CAPTURE`。要記 V2 commit、快照路徑、URL。進 Census；MCDA 另報排除此旗標的對照。不同 SHA 的版本不適用。 |

經核准的五份原件已在兩個重播場景保留相同原始位元組和 Git 血緣。決定 18 的開啟場景將確切版次的封存日作為公開時間上界，排除場景在選值前移除該時間證據。現行數值、Scope、材料、化學及 MCDA 用途驗證繼續執行。[時間證據驗證器](../../src/au_ree_v3/archived_publication.py) · [時間關卡](../../src/au_ree_v3/contracts/temporal.py)

## 2026-11-30 的持有人與 Census 用途授權

研究者賴力維 2026-11-30 決定。使用者交付 R80 附件，並授權在符合開發治理規範 v3.1 時執行。附件 SHA-256 為 `f3d7c9641e73ae96f00f33d41af31ddb2636f5927292f2bd98f64d89a297098b`，基準為 `2cbed5e8e29fc3cc4caafc99e57c9d7a689e0c3c`。適用於 2026-11-28（Asia/Taipei）截日的 93 案，並以 R79 的 1,180 格凍結清冊核對證據。

| # | 決定 | 原附件內容 |
|---|---|---|
| 19 | 礦床類型的地質解釋句 | 接受發行人或合資格人士的地質解釋句（interpreted to be／hosted in／associated with），用固定的同義詞表對到既有核准代碼，標 `INTERPRETED_DEPOSIT_STYLE`。同義詞表寫進礦床設定檔的新版本，逐條附出處例句。否定句、比較句不算，例如「not … comparable with conventional clay-hosted」。同頁引文不唯一時，改用版面區塊（`NATIVE_PDF_LAYOUT_REGION`）定位，仍不唯一才擋。 |
| 20 | 里程碑公告即完成事件 | 發行人發布 MRE、Scoping、PFS、DFS 報告的公告，視為該里程碑已完成，事件日期取「不晚於公告日」，標 `MILESTONE_BY_PUBLICATION`。只適用於報告本身的發布；「計畫進行」「預計完成」不算。 |
| 21 | 年產預測只報 NdPr oxide | 不進 TREO 欄，51 欄不變。網站候選在該格加註「原件只報 NdPr oxide：X t/yr」，附原件 SHA、頁碼、引文。 |
| 22 | TREO 不含 Y₂O₃ | 接受為 TREO，標 `TREO_EXCLUDES_Y2O3`。MCDA 另報排除此旗標的對照。 |
| 23 | 重礦物基準品位 | 原件同時給出重礦物品位（HM %）時，換算成全礦石品位＝ TREO%（of HM）× HM%，標 `CONVERTED_FROM_HM_BASIS`。沒給 HM % 就維持空白。 |
| 24 | 重述的舊估算 | 後續報告重述的 MRE，若數字與原始估算一致，就接受。有效日期取原始估算日，來源記重述文件，標 `REAFFIRMED_ESTIMATE`。原始估算日查不到就擋。 |
| 25 | 多個邊界品位 | 取發行人標示為 reported 或 base case 的那一個；沒有標示就擋。 |
| 26 | 同列計算含量 | 同一列有噸數與 TREO 品位時，照決定 7 的核准公式算含量（噸數 × 品位），標 `DERIVED_CONTAINED`。不同列、不同 Scope 的數字不得相乘。 |

`TREO%` 與 `HM%` 均以比例相乘，使用百分點資料時除以 100。里程碑公告日保存為完成日期上界。原估算有效日、公開日期、抵達系統的取得日期維持各自語義。礦權持有人與上市發行人各有證據及日期，D1 依既有規則。

決定 19–26 在 [研究設定 v10](../../config/research_profiles/au_ree_census_evidence_fill_v10.json)、[資源綁定 v11](../../config/research_profiles/resource_bindings_v11.json)及 [MCDA 政策 v4](../../src/au_ree_v3/fresh_decision_policy_v4.json)的候選內執行。[逐條驗證與增益](../research/census_holder_purpose_r80_20261130.md) · [固定版本及雙 CAS 收據](../research/census_holder_purpose_release_receipt_v1.json)

## 2026-11-30 的滾動截日與公告窗口授權

研究者賴力維 2026-11-30 決定。使用者交付 R81 附件並指示審核後執行，原附件 SHA-256 為 `954e1c04afb1f69832b498c7dcf87aebc1433648d0232f833d1435e2b35cd6a2`，基準為 `52ebb0e9627916582b17f7668bddb429f1ebd10d`。

| # | 決定 | 原附件內容 |
|---|---|---|
| 27 | 每輪截日 | 研究截日不再是常數，改成每一輪候選版本的參數。每輪先完成全部對外抓取，以最後一次抓取的日期（Asia/Taipei）為該輪截日，稱為「抓取凍結日」。凍結後不再對外抓取，所以本輪取得的證據必然不晚於截日。時間關卡改用該輪截日判斷：原件公開日、資料集版本日、交易所清單日期都不得晚於截日。決定 1 的窗口改為 36 個月，並跟著截日移動（見決定 28）。截日寫進候選清冊、Census 來源紀錄與網站版本資訊。舊版本保留各自的截日，不追溯改寫。 |
| 28 | 發行人公告窗口 36 個月 | 決定 1 的「截日前 12 個月內」改為「截日前 36 個月內」。窗口內有多則已核驗、點名該 Project 的公告時，Census 一律取最新的一則（公告日最晚者）；不得因為較舊的值在 R80 已選定就保留。每格記錄公告日與截日的間隔月數，網站證據框顯示「資料距截日 N 個月」。MCDA 另報只用近 12 個月證據的對照。 |

生效範圍為引用抓取凍結清冊的[研究設定 v11](../../config/research_profiles/au_ree_census_evidence_fill_v11.json)。原件公布日、資料集版本日、取得時間及估算有效日各依自身證據驗證。決定 18 的同版封存旗標沿用；決定 16、17 各自授權的 12 個月期間沿用。決定 10 的專案與發行人連結沿用兩段證據，公告窗口依決定 28 更新。

## 2026-11-30 的政府登記版次與估算日期授權

研究者賴力維 2026-11-30 決定。使用者交付並指示執行 R82 附件，SHA-256 為 `32a0cef1d7d3e1b007a817608db4f096c416fd4fa9c40d9d610a79b423f3e8f3`，基準為 `9f155ded89d4334c0898fbb0709bb81fa1942fec`。

| # | 決定 | 原附件內容 |
|---|---|---|
| 29 | 抓取即版次 | 該輪凍結期內，從政府官方網域的即時服務（WFS、REST、KML、CSV 下載等）抓到的回應，以「抓取時間（Asia/Taipei）＋完整回應位元組的 SHA」作為該資料集在截日的版次，標 `CAPTURE_AS_EDITION`。出版者沒有標版次日期也適用。條件：完整回應進 CAS，並記錄請求 URL、HTTP 狀態與回應標頭。出版者若有標版次日期，照決定 4 用出版者的日期，兩者都記。只適用於登記狀態類資料（礦權、持有人、礦權狀態、座標），不適用於報告或公告的公開日。 |
| 30 | 估算有效日取「不晚於公告日」 | 資源估算的原件沒有寫有效日時，以原始估算公告的公開日作為有效日的上界，標 `EFFECTIVE_DATE_BY_PUBLICATION`，和決定 20 一致。只適用於能證明是「原始估算公告」或「與原始公告數字一致的重述」（決定 24）的情況。原件明寫有效日時，一律用原件的日期。 |

本輪生效範圍為 [R82 研究設定 v12](../../config/research_profiles/au_ree_census_evidence_fill_v12.json)。政府發現的截日登記使用 [決定 29 原件綁定](../../config/research_profiles/government_title_editions_v1.json)，有出版者版次時沿用決定 4。原始估算的公開日上界與原報有效日分欄保留，決定 30 綁在 [資源輸入 v13](../../config/research_profiles/resource_bindings_v13.json)。Census 展示、正式科學輸入及 MCDA 依各自用途驗證。
