# 關卡與原因代碼 v1

這份索引由 web/assets/reason_codes_v1.json 產生。網站證據框採用相同說明。
新增程式輸出代碼時，先更新登錄檔，再執行 python -B tools/check_reason_codes.py --write-doc。
掃描範圍包含程式中明確的原因欄與關卡輸出，以及本輪新增或修改的研究收據。
使用 --receipt PATH 可驗證額外的實際執行收據，使用 --all-receipts 可驗證歷史收據。
歷史文字說明與證據原文不受代碼檢查影響。

| 代碼 | 類別 | 說明 | Description |
| --- | --- | --- | --- |
| A1_ATTRIBUTE_RECORDS_KNOWN_RESOURCE | RULE_LIMIT | 研究規則判定：a1 屬性 records known 資源。 | A1 attribute records known resource. |
| ACCESS_CHALLENGE_OR_TERMS | ACCESS_BLOCK | 來源存取問題：access challenge 或 terms。 | Source access issue: access challenge or terms. |
| ACCESS_REQUIRES_ACCOUNT_LOGIN | ACCESS_BLOCK | 來源存取問題：access requires account login。 | Source access issue: access requires account login. |
| ADMINISTRATIVE_REGION_ONLY | RULE_LIMIT | 來源只確認行政區域。這可用於州別展示，但無法定位礦床。 | The source identifies an administrative region only. This can describe the jurisdiction but cannot locate a deposit. |
| AILERON_ANNUAL_REPORT_NIOBIUM_CUTOFF_AND_DISTINCT_PANELS | RULE_LIMIT | 研究規則判定：aileron annual 報告 niobium 截日或邊界值 與 distinct panels。 | Aileron annual report niobium cutoff and distinct panels. |
| AMBIGUOUS_INTERPRETATION_AUTHORITY | DATA_GAP | 證據無法唯一確認「interpretation authority」。 | The evidence does not uniquely identify interpretation authority. |
| AMBIGUOUS_OR_CONFLICTING_COLUMN_ALIGNMENT | RULE_LIMIT | 證據無法唯一確認「或 conflicting 欄位對齊」。 | The evidence does not uniquely identify or conflicting column alignment. |
| AMBIGUOUS_OXIDE_SELECTION | DATA_GAP | 證據無法唯一確認「氧化物 選值」。 | The evidence does not uniquely identify oxide selection. |
| AMBIGUOUS_TYPED_NATIVE_POSITION | DATA_GAP | 證據無法唯一確認「typed 原件 position」。 | The evidence does not uniquely identify typed native position. |
| ANNOUNCEMENT_ISSUER_UNPROVEN | DATA_GAP | 尚無充分證據確立「公告 發行人」。 | The evidence does not yet establish announcement issuer. |
| ANNUAL_PRODUCTION_RATE_MUST_BE_POSITIVE | RULE_LIMIT | 研究規則判定：年產率 must be positive。 | Annual production rate must be positive. |
| APPROVED_CENSUS_PAIR_WITH_NO_EXACT_SELECTED_DIRECT_CONTAINED | DATA_GAP | 證據缺口：已核准 Census pair 含 無 可精確比對的 selected 直接 蘊藏量。 | Evidence gap: approved census pair with no exact selected direct contained. |
| APPROVED_CURRENT_PROJECT_FEATURE_BINDING_MISSING | DATA_GAP | 檢查找不到「已核准 現行 專案 地理資料項目 綁定」。 | The check could not find approved current project feature binding. |
| APPROVED_CUTOFF_UNBOUND | DATA_GAP | 證據尚未確立「已核准 截日或邊界值」的對應關係。 | The evidence does not establish a link to approved cutoff. |
| APPROVED_EDITION_DECISION_LINK | RULE_LIMIT | 研究規則判定：已核准 版次 decision 連結。 | Approved edition decision link. |
| APPROVED_FORECAST_PRODUCT_BASIS_DOES_NOT_MATCH_REQUESTED_CENSUS_COLUMN | RULE_LIMIT | 研究規則判定：已核准 預測 產品 基準 does 未 match requested Census 欄位。 | Approved forecast product basis does not match requested census column. |
| APPROVED_RESOURCE_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「已核准 資源範圍」的對應關係。 | The evidence does not establish a link to approved resource scope. |
| ARCHIVED_MARKERS_PRESENT_BUT_LOCATOR_AMBIGUOUS | DATA_GAP | 證據缺口：archived 標記 present but 定位 ambiguous。 | Evidence gap: archived markers present but locator ambiguous. |
| ARCHIVED_MARKERS_REBOUND_TO_EXACT_NATIVE_PAGE | RULE_LIMIT | 研究規則判定：archived 標記 rebound to 可精確比對的 原件 頁面。 | Archived markers rebound to exact native page. |
| ARCHIVED_MARKER_MISMATCH_ON_EXACT_NATIVE_PAGE | RULE_LIMIT | 研究規則判定：archived 標記 mismatch on 可精確比對的 原件 頁面。 | Archived marker mismatch on exact native page. |
| ARUNTA_WEST_ASSAY_CONVERSION_FACTOR_NOT_RESOURCE_COMPONENT | RULE_LIMIT | 研究規則判定：arunta west 化驗 conversion factor 未 資源 component。 | Arunta west assay conversion factor not resource component. |
| ATTACHED_EXCHANGE_NOTICE_POLICY_UNBOUND | DATA_GAP | 證據尚未確立「attached 交易所 notice 規則」的對應關係。 | The evidence does not establish a link to attached exchange notice policy. |
| ATTRIBUTE_EDITION_HAS_MULTIPLE_PROJECT_SUBJECTS | RULE_LIMIT | 研究規則判定：屬性 版次 has 多個 專案 subjects。 | Attribute edition has multiple project subjects. |
| ATTRIBUTE_EVENT_DATE_INVALID | RULE_LIMIT | 驗證駁回「屬性 event 日期」。 | Validation rejected attribute event date. |
| ATTRIBUTE_HISTORY_SUBJECT_NOT_EXPLICIT | DATA_GAP | 證據缺口：屬性 history subject 未 explicit。 | Evidence gap: attribute history subject not explicit. |
| ATTRIBUTE_ISSUER_PUBLICATION_DATE_UNBOUND | DATA_GAP | 證據尚未確立「屬性 發行人 公開日期」的對應關係。 | The evidence does not establish a link to attribute issuer publication date. |
| ATTRIBUTE_JORC_COMMENTARY_COLUMN_UNBOUND | DATA_GAP | 證據尚未確立「屬性 JORC commentary 欄位」的對應關係。 | The evidence does not establish a link to attribute JORC commentary column. |
| ATTRIBUTE_JORC_REGION_CROSSES_CRITERION | RULE_LIMIT | 研究規則判定：屬性 JORC 地區 crosses criterion。 | Attribute JORC region crosses criterion. |
| ATTRIBUTE_JORC_ROW_UNBOUND | DATA_GAP | 證據尚未確立「屬性 JORC 資料列」的對應關係。 | The evidence does not establish a link to attribute JORC row. |
| ATTRIBUTE_JORC_TABLE_HEADER_UNBOUND | DATA_GAP | 證據尚未確立「屬性 JORC 表格 表頭」的對應關係。 | The evidence does not establish a link to attribute JORC table header. |
| ATTRIBUTE_NATIVE_HISTORY_HEADING_UNBOUND | DATA_GAP | 證據尚未確立「屬性 原件 history heading」的對應關係。 | The evidence does not establish a link to attribute native history heading. |
| ATTRIBUTE_NATIVE_REGION_OUT_OF_BOUNDS | RULE_LIMIT | 研究規則判定：屬性 原件 地區 out 的 bounds。 | Attribute native region out of bounds. |
| ATTRIBUTE_NATIVE_SUBJECT_NOT_IN_CLASSIFICATION | DATA_GAP | 證據缺口：屬性 原件 subject 未 於 分類。 | Evidence gap: attribute native subject not in classification. |
| ATTRIBUTE_NATIVE_SUBJECT_NOT_IN_STUDY | DATA_GAP | 證據缺口：屬性 原件 subject 未 於 study。 | Evidence gap: attribute native subject not in study. |
| ATTRIBUTE_NATIVE_SUBJECT_UNBOUND | DATA_GAP | 證據尚未確立「屬性 原件 subject」的對應關係。 | The evidence does not establish a link to attribute native subject. |
| ATTRIBUTE_PUBLICATION_DATE_INVALID | RULE_LIMIT | 驗證駁回「屬性 公開日期」。 | Validation rejected attribute publication date. |
| ATTRIBUTE_QUOTE_NOT_UNIQUE_IN_LAYOUT_REGION | DATA_GAP | 證據缺口：屬性 引文 未 unique 於 layout 地區。 | Evidence gap: attribute quote not unique in layout region. |
| ATTRIBUTE_SELECTION | RULE_LIMIT | 研究規則判定：屬性 選值。 | Attribute selection. |
| ATTRIBUTE_SOURCE_EDITION_OR_PROJECT_MISMATCH | RULE_LIMIT | 證據與預期的「屬性 來源版次 或 專案」不相符。 | The evidence does not match the expected attribute source edition or project. |
| ATTRIBUTE_SOURCE_OR_PROOF_BYTES_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「屬性 來源 或 證據 bytes」。 | The check could not obtain attribute source or proof bytes. |
| ATTRIBUTE_SOURCE_OR_PROOF_SHA_MISMATCH | RULE_LIMIT | 證據與預期的「屬性 來源 或 證據 SHA」不相符。 | The evidence does not match the expected attribute source or proof SHA. |
| ATTRIBUTE_SUBJECT_UNBOUND | DATA_GAP | 證據尚未確立「屬性 subject」的對應關係。 | The evidence does not establish a link to attribute subject. |
| AU_FIXED_RESEARCH_COHORT | RULE_LIMIT | 研究規則判定：AU fixed research cohort。 | AU fixed research cohort. |
| AWS_CLI_AND_AUTHORIZED_REMOTE_REPLICA_NOT_CONFIGURED | ACCESS_BLOCK | 來源存取問題：aws cli 與 authorized remote 備份副本 未 configured。 | Source access issue: aws cli and authorized remote replica not configured. |
| AXIS_ALIGNED_NO_GEOREFERENCE | DATA_GAP | 座標缺少座標參考系統或其他定位所需資訊。 | The coordinates lack a reference system or other information needed to position them on the map. |
| BANKABLE_FEASIBILITY_STUDY_DATED_NO_APPROVED_BFS_TO_DFS_MAPPING | DATA_GAP | 證據缺口：bankable feasibility study dated 無 已核准 BFS to DFS mapping。 | Evidence gap: bankable feasibility study dated no approved BFS to DFS mapping. |
| BARKLY_BOUND_TYPED_AMOUNTS_FAIL_REPORTED_ROUNDING | RULE_LIMIT | 研究規則判定：barkly 上界或連結 typed 數量 fail 原報 捨入。 | Barkly bound typed amounts fail reported rounding. |
| BASELINE_PANEL_BELOW_MINIMUM | RULE_LIMIT | 研究規則判定：基準 panel below minimum。 | Baseline panel below minimum. |
| BASELINE_PROJECT_LOST_CURRENT_COMPLETENESS | RULE_LIMIT | 研究規則判定：基準 專案 lost 現行 completeness。 | Baseline project lost current completeness. |
| BASELINE_SELF_COMPARISON | RULE_LIMIT | 研究規則判定：基準 self comparison。 | Baseline self comparison. |
| BASE_CASE_USES_ECONOMIC_US_DOLLARS_PER_TONNE_IN_COMBINED_RESOURCE | RULE_LIMIT | 研究規則判定：base case uses economic us dollars per tonne 於 combined 資源。 | Base case uses economic us dollars per tonne in combined resource. |
| BASIS_MISMATCH | RULE_LIMIT | 證據與預期的「基準」不相符。 | The evidence does not match the expected basis. |
| BLOCKED | ENGINEERING | 有已記錄的前置條件阻止檢查完成。 | A documented prerequisite prevented the check from finishing. |
| BODY_SIZE_LIMIT | ENGINEERING | 管線或驗證檢查：內文 size limit。 | Pipeline or verification check: body size limit. |
| BOUNDED_METADATA_SUMMARY | RULE_LIMIT | 研究規則判定：bounded 中繼資料 summary。 | Bounded metadata summary. |
| BROCKMAN_PRINTED_TREO_WITH_SEPARATE_YTTRIUM_AND_NO_CONTAINED_COLUMN | DATA_GAP | 證據缺口：brockman printed TREO 含 separate 釔 與 無 蘊藏量 欄位。 | Evidence gap: brockman printed TREO with separate yttrium and no contained column. |
| BUILD_GATES_INCOMPLETE | ENGINEERING | 證據只涵蓋部分「build gates」。 | The evidence covers only part of build gates. |
| C4-0 | RULE_LIMIT | 固定驗收關卡 C4-0。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-0. Its checks and result are listed in the corresponding receipt. |
| C4-1 | RULE_LIMIT | 固定驗收關卡 C4-1。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-1. Its checks and result are listed in the corresponding receipt. |
| C4-2 | RULE_LIMIT | 固定驗收關卡 C4-2。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-2. Its checks and result are listed in the corresponding receipt. |
| C4-3 | RULE_LIMIT | 固定驗收關卡 C4-3。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-3. Its checks and result are listed in the corresponding receipt. |
| C4-4 | RULE_LIMIT | 固定驗收關卡 C4-4。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-4. Its checks and result are listed in the corresponding receipt. |
| C4-5 | RULE_LIMIT | 固定驗收關卡 C4-5。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-5. Its checks and result are listed in the corresponding receipt. |
| C4-6 | RULE_LIMIT | 固定驗收關卡 C4-6。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate C4-6. Its checks and result are listed in the corresponding receipt. |
| CANDIDATE | RULE_LIMIT | 證據保留於候選層，待通過適用的研究驗證。 | The evidence is retained for review until the applicable research checks pass. |
| CANDIDATE_QUANTITIES_LACK_SELECTED_STATEMENT_PROOF | DATA_GAP | 已找到候選數量，但仍缺少其隸屬於已選資源聲明的證據。 | The quantities are recoverable but their link to the selected resource statement is unverified. |
| CANNIE_MULTI_PANEL_STATEMENT_REQUIRES_CANONICAL_TREO_MEMBER_AND_ORIGINAL_QUANTITY_BINDING | RULE_LIMIT | 研究規則判定：cannie multi panel 聲明 requires canonical treo 組成 與 原件 量 綁定。 | Cannie multi panel statement requires canonical TREO member and original quantity binding. |
| CANNIE_NATIVE_RECALCULATION_AND_HEAVY_MINERAL_CUTOFF_NOT_REGISTERED_SCIENCE | RULE_LIMIT | 研究規則判定：cannie 原件 recalculation 與 重礦物 截日或邊界值 未 registered science。 | Cannie native recalculation and heavy mineral cutoff not registered science. |
| CANONICAL_TYPED_ATTRIBUTE_VALIDATION | RULE_LIMIT | 研究規則判定：canonical typed 屬性 驗證。 | Canonical typed attribute validation. |
| CAPTURE_AS_EDITION | RULE_LIMIT | 政府即時登記服務的完整回應，以記錄的抓取時間作為資料版次。 | An official live register response is treated as the dataset edition at the recorded capture time. |
| CAPTURE_PROOF_UNAVAILABLE_OR_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「抓取 證據 unavailable 或」。 | The run has not verified capture proof unavailable or. |
| CENSUS_CANONICAL_OXIDE_DISCLOSURE_COUNT | RULE_LIMIT | 研究規則判定：Census canonical 氧化物 disclosure count。 | Census canonical oxide disclosure count. |
| CENSUS_CONTRACT_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「Census contract」。 | The run has not verified census contract. |
| CENSUS_FORMAL_DERIVATION | RULE_LIMIT | 研究規則判定：Census formal 衍生計算。 | Census formal derivation. |
| CENSUS_FORMAL_NATIVE_OXIDE_MASS | RULE_LIMIT | 研究規則判定：Census formal 原件 氧化物 質量。 | Census formal native oxide mass. |
| CENSUS_FORMAL_REPORTED_MREO_MASS | RULE_LIMIT | 研究規則判定：Census formal 原報 MREO 質量。 | Census formal reported MREO mass. |
| CENSUS_RESOURCE_QUANTITY_OUT_OF_RANGE | RULE_LIMIT | 研究規則判定：Census 資源 量 out 的 range。 | Census resource quantity out of range. |
| CERIUM_AGGREGATE_ORIGINAL_QUANTITY_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「鈰 合計 原件 量」。 | Conflicting evidence prevents a unique result for cerium aggregate original quantity. |
| CERIUM_COMPONENT_EXCEEDS_REPORTED_TREO | RULE_LIMIT | 研究規則判定：鈰 component exceeds 原報 TREO。 | Cerium component exceeds reported TREO. |
| CERIUM_COMPONENT_QUANTITY_OR_UNIT_UNSUPPORTED | RULE_LIMIT | 目前規則或實作尚不支援「鈰 component 量 或 單位」。 | The current rules or implementation do not support cerium component quantity or unit. |
| CERIUM_COMPONENT_REQUIRED_FOR_EACH_TREO_QUANTITY | RULE_LIMIT | 研究規則判定：鈰 component required 用於 each TREO 量。 | Cerium component required for each TREO quantity. |
| CERIUM_COMPONENT_SCOPE_OR_SPECIES_UNBOUND | DATA_GAP | 證據尚未確立「鈰 component 適用範圍 或 物種」的對應關係。 | The evidence does not establish a link to cerium component scope or species. |
| CERIUM_COMPONENT_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「鈰 component 單位」的對應關係。 | The evidence does not establish a link to cerium component unit. |
| CERIUM_CORRECTED_TREO_OUTSIDE_PHYSICAL_RANGE | RULE_LIMIT | 研究規則判定：鈰 corrected TREO outside physical range。 | Cerium corrected TREO outside physical range. |
| CERIUM_EXCLUDED_TREO_CUTOFF_NOT_TREO | RULE_LIMIT | 研究規則判定：鈰 excluded TREO 截日或邊界值 未 TREO。 | Cerium excluded TREO cutoff not TREO. |
| CERIUM_MATERIAL_PARENT_HEADER_UNBOUND | DATA_GAP | 證據尚未確立「鈰 物料 母公司 表頭」的對應關係。 | The evidence does not establish a link to cerium material parent header. |
| CERIUM_ORIGINAL_AGGREGATE_WITNESS_CHANGED | RULE_LIMIT | 研究規則判定：鈰 原件 合計 見證證據 changed。 | Cerium original aggregate witness changed. |
| CERIUM_ORIGINAL_COMPONENT_UNBOUND | DATA_GAP | 證據尚未確立「鈰 原件 component」的對應關係。 | The evidence does not establish a link to cerium original component. |
| CERIUM_ORIGINAL_COMPONENT_WITNESS_CHANGED | RULE_LIMIT | 研究規則判定：鈰 原件 component 見證證據 changed。 | Cerium original component witness changed. |
| CERIUM_ORIGINAL_QUANTITY_ROLE_UNBOUND | DATA_GAP | 證據尚未確立「鈰 原件 量 角色」的對應關係。 | The evidence does not establish a link to cerium original quantity role. |
| CERIUM_PRIMARY_MINERAL_RESOURCE_REQUIRED | RULE_LIMIT | 此用途需要「鈰 主要 礦產資源」。 | This use requires cerium primary mineral resource. |
| CERIUM_SAME_ROW_SPECIES_AND_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「鈰 相同 資料列 物種 與 單位」的對應關係。 | The evidence does not establish a link to cerium same row species and unit. |
| CERIUM_TREO_DEFINITION_QUOTE_UNBOUND | DATA_GAP | 證據尚未確立「鈰 TREO 定義 引文」的對應關係。 | The evidence does not establish a link to cerium TREO definition quote. |
| CERIUM_TREO_INCLUSION_UNPROVEN | DATA_GAP | 尚無充分證據確立「鈰 TREO inclusion」。 | The evidence does not yet establish cerium TREO inclusion. |
| CERIUM_WHOLE_ORE_MATERIAL_OR_DENOMINATOR_UNBOUND | DATA_GAP | 證據尚未確立「鈰 全礦 物料 或 分母」的對應關係。 | The evidence does not establish a link to cerium whole ore material or denominator. |
| CHEMICAL_BASIS | RULE_LIMIT | 驗證數值所對應的化學物種或明確定義的氧化物總和。 | Checks which chemical species or defined oxide sum the number measures. |
| CHEMICAL_SPECIES_OR_TREO_MEMBERS_UNKNOWN | DATA_GAP | 證據無法辨識「chemical 物種 或 TREO 組成元素」。 | The evidence does not identify chemical species or TREO members. |
| CITED_CUTOFF_COMPANION_TABLES_DISAGREE | RULE_LIMIT | 「cited 截日或邊界值 伴隨 表格」的不同報值不一致。 | The readings for cited cutoff companion tables do not agree. |
| CITED_CUTOFF_DECLARED_AMOUNTS_DISAGREE | RULE_LIMIT | 「cited 截日或邊界值 declared 數量」的不同報值不一致。 | The readings for cited cutoff declared amounts do not agree. |
| CITED_CUTOFF_DECLARED_AMOUNTS_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 declared 數量」的對應關係。 | The evidence does not establish a link to cited cutoff declared amounts. |
| CITED_CUTOFF_ESTIMATE_DATE_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 估算日期」的對應關係。 | The evidence does not establish a link to cited cutoff estimate date. |
| CITED_CUTOFF_JORC_ANNEX_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 JORC annex」的對應關係。 | The evidence does not establish a link to cited cutoff JORC annex. |
| CITED_CUTOFF_OXIDE_COMPONENTS_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 氧化物 components」的對應關係。 | The evidence does not establish a link to cited cutoff oxide components. |
| CITED_CUTOFF_POLICY_OR_PUBLICATION_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 規則 或 publication」的對應關係。 | The evidence does not establish a link to cited cutoff policy or publication. |
| CITED_CUTOFF_PROJECT_TITLE_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 專案 title」的對應關係。 | The evidence does not establish a link to cited cutoff project title. |
| CITED_CUTOFF_SCOPE_CATEGORY_OR_BASIS_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 適用範圍 分類 或 基準」的對應關係。 | The evidence does not establish a link to cited cutoff scope category or basis. |
| CITED_CUTOFF_STATEMENT_WITNESS_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 聲明 見證證據」的對應關係。 | The evidence does not establish a link to cited cutoff statement witness. |
| CITED_CUTOFF_TABLE_COLUMN_ALIGNMENT_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 表格 欄位對齊」的對應關係。 | The evidence does not establish a link to cited cutoff table column alignment. |
| CITED_CUTOFF_TABLE_COLUMN_ROLES_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 表格 欄位 roles」的對應關係。 | The evidence does not establish a link to cited cutoff table column roles. |
| CITED_CUTOFF_TABLE_HEADER_CHANGED | RULE_LIMIT | 研究規則判定：cited 截日或邊界值 表格 表頭 changed。 | Cited cutoff table header changed. |
| CITED_CUTOFF_TABLE_OR_HEADER_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 表格 或 表頭」的對應關係。 | The evidence does not establish a link to cited cutoff table or header. |
| CITED_CUTOFF_TABLE_THRESHOLD_ROW_NOT_UNIQUE | DATA_GAP | 證據指出「cited 截日或邊界值 表格 threshold 資料列」有多個可能對應。 | The evidence identifies more than one possible match for cited cutoff table threshold row. |
| CITED_CUTOFF_TABLE_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「cited 截日或邊界值 表格 單位」的對應關係。 | The evidence does not establish a link to cited cutoff table unit. |
| CITED_CUTOFF_TREO_COMPONENT_INTERVAL_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「cited 截日或邊界值 TREO component interval」。 | Conflicting evidence prevents a unique result for cited cutoff TREO component interval. |
| CLASSIFICATION_SECTION_TOTAL_UNBOUND | DATA_GAP | 證據尚未確立「分類 章節 合計」的對應關係。 | The evidence does not establish a link to classification section total. |
| CLASSIFICATION_TABLE_UNITS_UNBOUND | DATA_GAP | 證據尚未確立「分類 表格 單位」的對應關係。 | The evidence does not establish a link to classification table units. |
| COLD_SCIENTIFIC_ARTIFACTS_MATCH | RULE_LIMIT | 研究規則判定：cold scientific artifacts match。 | Cold scientific artifacts match. |
| COLUMN_ROLE | RULE_LIMIT | 依原件表頭、單位及表格結構確認數值量別。 | Checks the original header, unit, and table structure to establish what the number means. |
| COMMENCEMENT_LANGUAGE_REQUIRES_APPROVED_SCOPED_DATED_STAGE | RULE_LIMIT | 研究規則判定：commencement language requires 已核准 有明確範圍的 dated stage。 | Commencement language requires approved scoped dated stage. |
| COMPANION_AND_LOCAL_CUTOFF_DIFFER | RULE_LIMIT | 研究規則判定：伴隨 與 local 截日或邊界值 differ。 | Companion and local cutoff differ. |
| COMPANION_OXIDE_DENOMINATOR_UNBOUND | DATA_GAP | 證據尚未確立「伴隨 氧化物 分母」的對應關係。 | The evidence does not establish a link to companion oxide denominator. |
| COMPANY_INVENTORY_COMBINES_MULTIPLE_NATIVE_FILTERS | RULE_LIMIT | 研究規則判定：company 蘊藏量 combines 多個 原件 filters。 | Company inventory combines multiple native filters. |
| COMPLETE_DIRECT_REPORTED_RESOURCE_BUNDLE | RULE_LIMIT | 研究規則判定：完整 直接 原報 資源 bundle。 | Complete direct reported resource bundle. |
| COMPLETE_ORIGINAL_ROLES_WITHOUT_FORMAL_INPUTS | DATA_GAP | 證據缺口：完整 原件 roles without formal 輸入。 | Evidence gap: complete original roles without formal inputs. |
| COMPLETE_SUM_REQUIRES_EXACT_CENSUS_TREO_MEMBERS | RULE_LIMIT | 研究規則判定：完整 加總 requires 可精確比對的 Census TREO 組成元素。 | Complete sum requires exact census TREO members. |
| COMPLETE_TITLE_GEOMETRY_SET | RULE_LIMIT | 研究規則判定：完整 title 幾何 set。 | Complete title geometry set. |
| COMPOSITION_FORMULA_EVIDENCE_MISSING | DATA_GAP | 檢查找不到「組成 公式 證據」。 | The check could not find composition formula evidence. |
| COMPOSITION_RESOURCE_TABLE_UNBOUND | DATA_GAP | 證據尚未確立「組成 資源 表格」的對應關係。 | The evidence does not establish a link to composition resource table. |
| COMPOSITION_SOURCE_PRECISION_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「組成 來源 精度」。 | Conflicting evidence prevents a unique result for composition source precision. |
| COMPOSITION_SUMMARY_COLUMNS_UNBOUND | DATA_GAP | 證據尚未確立「組成 summary 欄位」的對應關係。 | The evidence does not establish a link to composition summary columns. |
| COMPOSITION_SUMMARY_MEASUREMENTS_MISMATCH | RULE_LIMIT | 證據與預期的「組成 summary measurements」不相符。 | The evidence does not match the expected composition summary measurements. |
| COMPOSITION_SUMMARY_TOTAL_UNBOUND | DATA_GAP | 證據尚未確立「組成 summary 合計」的對應關係。 | The evidence does not establish a link to composition summary total. |
| CONDITIONAL_UNSCOPED_BANKABLE_FEASIBILITY_STUDY | RULE_LIMIT | 研究規則判定：conditional unscoped bankable feasibility study。 | Conditional unscoped bankable feasibility study. |
| CONFLICT | RULE_LIMIT | 證據互相衝突，現行規則無法消解差異。 | The evidence conflicts and the applicable rules do not resolve the difference. |
| CONFLICTING_CONTAINED_TREO_IN_SAME_STATEMENT | RULE_LIMIT | 現有紀錄對「蘊藏量 TREO 於 相同 聲明」的記載不一致。 | The available records disagree about contained TREO in same statement. |
| CONFLICTING_CURRENT_LISTING_EVIDENCE | RULE_LIMIT | 現有紀錄對「現行上市證據」的記載不一致。 | The available records disagree about current listing evidence. |
| CONFLICTING_NATIVE_MEASUREMENT | RULE_LIMIT | 現有紀錄對「原件 量測」的記載不一致。 | The available records disagree about native measurement. |
| CONFLICTING_ORIGINAL_OXIDE_PRECISION | RULE_LIMIT | 現有紀錄對「原件 氧化物 精度」的記載不一致。 | The available records disagree about original oxide precision. |
| CONFLICTING_QUALIFYING_PRINTED_READINGS | RULE_LIMIT | 現有紀錄對「qualifying printed readings」的記載不一致。 | The available records disagree about qualifying printed readings. |
| CONFLICTING_REPORTED_RESOURCE_CUTOFF | RULE_LIMIT | 現有紀錄對「原報 資源邊界品位」的記載不一致。 | The available records disagree about reported resource cutoff. |
| CONFLICTING_SCOPED_ESTIMATE_DATES | RULE_LIMIT | 現有紀錄對「有明確範圍的 estimate dates」的記載不一致。 | The available records disagree about scoped estimate dates. |
| CONFLICTING_TITLE_HOLDER_ISSUER_LINKS | RULE_LIMIT | 存在多個符合連結條件的發行人，但證據不足以確立唯一控制鏈。 | More than one issuer link qualifies and the evidence does not establish a unique owner chain. |
| CONTEMPORANEOUS_DIFFERING_CUTOFF_ROWS_AND_CONTAINED_QUANTITY_INDEPENDENT_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「contemporaneous differing 截日或邊界值 資料列 與 蘊藏量 量 independent」。 | Conflicting evidence prevents a unique result for contemporaneous differing cutoff rows and contained quantity independent. |
| CONTINUED_RESOURCE_CAPTION_UNAVAILABLE | DATA_GAP | 檢查無法取得「continued 資源 caption」。 | The check could not obtain continued resource caption. |
| COORDINATE_TRANSFORM_NOT_VERIFIED | ENGINEERING | 此次執行尚未驗證「座標 轉換」。 | The run has not verified coordinate transform. |
| CORPORATE_FORM_DOES_NOT_ESTABLISH_CURRENT_PRIVATE_LISTING_STATUS | RULE_LIMIT | 研究規則判定：公司 form does 未 establish 現行 private 上市狀態 狀態。 | Corporate form does not establish current private listing status. |
| COVERAGE_NOT_ATTESTED_FOR_ABSENCE | DATA_GAP | 證據缺口：coverage 未 attested 用於 absence。 | Evidence gap: coverage not attested for absence. |
| CRITERION_ADMISSION_ADAPTER_NOT_MIGRATED | ENGINEERING | 管線尚未移植「criterion admission adapter」。 | The pipeline does not yet include the migrated criterion admission adapter. |
| CROSS_PAGE_TABLE_CONTINUATION_MISMATCH | RULE_LIMIT | 證據與預期的「cross 頁面 表格 continuation」不相符。 | The evidence does not match the expected cross page table continuation. |
| CRS_PRECISION | RULE_LIMIT | 研究規則判定：CRS 精度。 | CRS precision. |
| CSV_COLUMN_AMBIGUOUS_OR_MISSING | DATA_GAP | 檢查找不到「CSV 欄位 ambiguous 或」。 | The check could not find CSV column ambiguous or. |
| CSV_PARSE_FAILED | ENGINEERING | 管線或驗證檢查：CSV parse failed。 | Pipeline or verification check: CSV parse failed. |
| CSV_ROW_WIDTH_MISMATCH | ENGINEERING | 證據與預期的「CSV 資料列 width」不相符。 | The evidence does not match the expected CSV row width. |
| CUMMINS_COMPETING_CUTOFF_SCOPE_AND_REPORTED_CHEMICAL_LABEL | RULE_LIMIT | 研究規則判定：cummins competing 截日或邊界值 適用範圍 與 原報 chemical label。 | Cummins competing cutoff scope and reported chemical label. |
| CURRENT_LISTING_STATUS_NOT_ESTABLISHED | DATA_GAP | 證據缺口：現行上市狀態 未 established。 | Evidence gap: current listing status not established. |
| CURRENT_OPERATOR_OR_DEVELOPER_ROLE_NOT_ATTESTED | DATA_GAP | 來源未證明「現行 營運商 或 開發商 角色」。 | The source does not attest current operator or developer role. |
| CURRENT_PDF_NAMES_GOLD_PROJECT_REE_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「現行 PDF names gold 專案 REE 適用範圍」的對應關係。 | The evidence does not establish a link to current PDF names gold project REE scope. |
| CURRENT_PRESENTATION_RESTATES_2025_NDPR_SCOPE | RULE_LIMIT | 研究規則判定：現行 簡報 restates 2025 ndpr 適用範圍。 | Current presentation restates 2025 ndpr scope. |
| CURRENT_PROJECT_ISSUER_AND_EXCHANGE_PROOFS | RULE_LIMIT | 研究規則判定：現行 專案 發行人 與 交易所 證據。 | Current project issuer and exchange proofs. |
| CURRENT_PROJECT_SCOPE_NOT_ATTESTED | DATA_GAP | 來源未證明「現行 專案範圍」。 | The source does not attest current project scope. |
| CURRENT_REGION_OR_GOLD_SUBSCOPE_REE_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「現行 地區 或 gold subscope REE 適用範圍」的對應關係。 | The evidence does not establish a link to current region or gold subscope REE scope. |
| CURRENT_REPLAYED_PROJECTION | ENGINEERING | 管線或驗證檢查：現行 replayed 投影。 | Pipeline or verification check: current replayed projection. |
| CURRENT_TITLE_HOLDER_AND_LISTED_PARENT_UNBOUND | DATA_GAP | 目前尚無可驗證證據將持有人連至上市母公司。 | The title holder has no verified link to a listed parent issuer. |
| CURRENT_TITLE_HOLDER_CONTROLLED_BY_LISTED_ISSUER | RULE_LIMIT | 發行人原始申報資料證明法定礦權持有人為其子公司。 | The issuer's own filing names the legal title holder as its subsidiary. |
| CURRENT_TITLE_HOLDER_MATCHES_ASX_DIRECTORY | RULE_LIMIT | 法定礦權持有人以法定名稱或登記識別碼與發行人名錄完全相符。 | The legal title holder matches the issuer directory by legal name or registration identifier. |
| CUTOFF | RULE_LIMIT | 確認該原件版次是否符合研究截日。 | Checks that the exact source edition qualifies at the research cutoff. |
| CUTOFF_DETAIL_CLASSIFICATIONS_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 detail classifications」的對應關係。 | The evidence does not establish a link to cutoff detail classifications. |
| CUTOFF_DETAIL_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 detail 適用範圍」的對應關係。 | The evidence does not establish a link to cutoff detail scope. |
| CUTOFF_DETAIL_TOTAL_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 detail 合計」的對應關係。 | The evidence does not establish a link to cutoff detail total. |
| CUTOFF_DETAIL_UNITS_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 detail 單位」的對應關係。 | The evidence does not establish a link to cutoff detail units. |
| CUTOFF_EVIDENCE_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 證據」的對應關係。 | The evidence does not establish a link to cutoff evidence. |
| CUTOFF_SERIES_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 series 適用範圍」的對應關係。 | The evidence does not establish a link to cutoff series scope. |
| CUTOFF_SERIES_UNITS_UNBOUND | DATA_GAP | 證據尚未確立「截日或邊界值 series 單位」的對應關係。 | The evidence does not establish a link to cutoff series units. |
| CW0 | RULE_LIMIT | 固定驗收關卡 CW0。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate CW0. Its checks and result are listed in the corresponding receipt. |
| CW1 | RULE_LIMIT | 固定驗收關卡 CW1。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate CW1. Its checks and result are listed in the corresponding receipt. |
| CW2 | RULE_LIMIT | 固定驗收關卡 CW2。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate CW2. Its checks and result are listed in the corresponding receipt. |
| CW3 | RULE_LIMIT | 固定驗收關卡 CW3。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate CW3. Its checks and result are listed in the corresponding receipt. |
| CW4 | RULE_LIMIT | 固定驗收關卡 CW4。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate CW4. Its checks and result are listed in the corresponding receipt. |
| CW5 | RULE_LIMIT | 固定驗收關卡 CW5。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate CW5. Its checks and result are listed in the corresponding receipt. |
| DATASET_VERSION_DATE_UNPROVEN | DATA_GAP | 尚無充分證據確立「資料集 version 日期」。 | The evidence does not yet establish dataset version date. |
| DATED_MRE_NO_APPROVED_DEVELOPMENT_MILESTONE | DATA_GAP | 證據缺口：dated MRE 無 已核准 development milestone。 | Evidence gap: dated MRE no approved development milestone. |
| DATE_NOT_BOUND_TO_STUDY_EVENT | RULE_LIMIT | 研究規則判定：日期 未 上界或連結 to study event。 | Date not bound to study event. |
| DECISION_10_CURRENT_LISTING_REVIEW | RULE_LIMIT | 研究規則判定：decision 10 現行 上市狀態 審查。 | Decision 10 current listing review. |
| DECLARED_RESOURCE_STATEMENTS_BOUND | RULE_LIMIT | 證據已辨識並連結「declared 資源 statements」。 | The evidence identifies and links declared resource statements. |
| DECLARED_STAGE_NOT_IN_EVIDENCE | DATA_GAP | 證據缺口：declared stage 未 於 證據。 | Evidence gap: declared stage not in evidence. |
| DEEP_LEADS_ASSAY_CONVERSION_DICTIONARY_NOT_RESOURCE_COMPONENT | RULE_LIMIT | 研究規則判定：deep leads 化驗 conversion dictionary 未 資源 component。 | Deep leads assay conversion dictionary not resource component. |
| DEEP_LEADS_ECONOMIC_AND_COMBINED_SCOPE_NOT_NUMERIC_TREO_CUTOFF | RULE_LIMIT | 研究規則判定：deep leads economic 與 combined 適用範圍 未 numeric TREO 截日或邊界值。 | Deep leads economic and combined scope not numeric TREO cutoff. |
| DEPLOYMENT_NOT_AUTHORIZED | RULE_LIMIT | 研究規則判定：deployment 未 authorized。 | Deployment not authorized. |
| DEPOSIT_SCOPE_NOT_IN_TYPE_QUOTE | DATA_GAP | 證據缺口：礦床 適用範圍 未 於 型別 引文。 | Evidence gap: deposit scope not in type quote. |
| DEPOSIT_TYPE_OUTSIDE_CENSUS_DISPLAY_POLICY | RULE_LIMIT | 研究規則判定：礦床 型別 outside Census display 規則。 | Deposit type outside census display policy. |
| DEPOSIT_TYPE_SECTION_NOT_LOCAL_TO_CLAIM | RULE_LIMIT | 研究規則判定：礦床 型別 章節 未 local to claim。 | Deposit type section not local to claim. |
| DERIVED_RESOURCE_USE_CONTRACT_NOT_MET | RULE_LIMIT | 研究規則判定：derived 資源 use contract 未 met。 | Derived resource use contract not met. |
| DESCRIBED_CURRENT_OR_RESTATED_ESTIMATE_WITH_DIFFERENT_CUTOFF_CONTEXT | RULE_LIMIT | 研究規則判定：described 現行 或 restated estimate 含 different 截日或邊界值 context。 | Described current or restated estimate with different cutoff context. |
| DESCRIPTIVE_SELECTION_CENSUS_DISPLAY_ONLY | RULE_LIMIT | 研究規則判定：descriptive 選值 Census display only。 | Descriptive selection census display only. |
| DIFFERENT_EDITION_NO_EXACT_HISTORICAL_BYTES | DATA_GAP | 證據缺口：different 版次 無 可精確比對的 歷史 bytes。 | Evidence gap: different edition no exact historical bytes. |
| DIFFERENT_TITLE_ROLE_OR_EVIDENCE_DATE | RULE_LIMIT | 研究規則判定：different title 角色 或 證據 日期。 | Different title role or evidence date. |
| DIRECTORY_NATIVE_DATE_2026_11_30_AFTER_CUTOFF_PROJECT_ISSUER_SCOPE_NOT_PROVEN | RULE_LIMIT | 研究規則判定：名錄 原件 日期 2026 11 30 after 截日或邊界值 專案 發行人 適用範圍 未 proven。 | Directory native date 2026 11 30 after cutoff project issuer scope not proven. |
| DIRECT_ORIGINAL_VALUE_CANDIDATE | RULE_LIMIT | 研究規則判定：直接 原件 value 候選資料。 | Direct original value candidate. |
| DIRECT_REPORTED_MREO_MASS_TAKES_PRECEDENCE | RULE_LIMIT | 研究規則判定：直接 原報 MREO 質量 takes precedence。 | Direct reported MREO mass takes precedence. |
| DISCLOSED_NOT_EXTRACTED | ENGINEERING | 原件已揭露此資訊，目前的擷取方法尚未取回。 | The source discloses the information but the available extraction did not recover it. |
| DISPLAY | RULE_LIMIT | 確認證據能否用於所請求的 Census 或研究展示。 | Checks whether the evidence can be shown in the requested Census or research display. |
| DISPLAY_ORDER_CHANGED_WITH_IDENTICAL_REPORTED_FACTS | RULE_LIMIT | 研究規則判定：display order changed 含 identical 原報 facts。 | Display order changed with identical reported facts. |
| DISTINCTIVE_NATIVE_SUBSITE_IDENTIFIER_UNBOUND | DATA_GAP | 證據尚未確立「distinctive 原件 subsite identifier」的對應關係。 | The evidence does not establish a link to distinctive native subsite identifier. |
| DISTINCT_MEASUREMENT_OBSERVATIONS_REQUIRED | RULE_LIMIT | 此用途需要「distinct 量測 observations」。 | This use requires distinct measurement observations. |
| DISTINCT_ORDERED_ORE_AND_GRADE_REQUIRED | RULE_LIMIT | 此用途需要「distinct ordered 礦石 與 品位」。 | This use requires distinct ordered ore and grade. |
| DOCUMENT_ENCODING_UNSUPPORTED | ENGINEERING | 目前規則或實作尚不支援「文件 encoding」。 | The current rules or implementation do not support document encoding. |
| DONALD_TREO_PERCENT_OF_HEAVY_MINERAL_NOT_ORE | RULE_LIMIT | 研究規則判定：donald TREO percent 的 重礦物 未 礦石。 | Donald TREO percent of heavy mineral not ore. |
| DO_NOT_INFER_PROJECT_IDENTITY | DATA_GAP | 證據缺口：do 未 infer 專案 identity。 | Evidence gap: do not infer project identity. |
| DO_NOT_JOIN_DIFFERENT_SOURCE_EDITIONS | RULE_LIMIT | 研究規則判定：do 未 join different 來源 editions。 | Do not join different source editions. |
| DUBBO_REPUBLISHED_TREO_EXCLUDES_YTTRIUM_AND_NO_CONTAINED_COLUMN | DATA_GAP | 證據缺口：dubbo republished TREO excludes 釔 與 無 蘊藏量 欄位。 | Evidence gap: dubbo republished TREO excludes yttrium and no contained column. |
| EDITION_OR_PROJECT_ID_MISMATCH | RULE_LIMIT | 證據與預期的「版次 或 專案 識別碼」不相符。 | The evidence does not match the expected edition or project id. |
| EFFECTIVE_DATE_BY_PUBLICATION | RULE_LIMIT | 資源估算未明示有效日時，以原始估算公告日作為上界。 | The original estimate announcement date supplies an upper bound when the estimate has no stated effective date. |
| ELEMENT_OXIDE_TRANSFORM_UNAUTHORIZED | RULE_LIMIT | 研究規則判定：element 氧化物 轉換 unauthorized。 | Element oxide transform unauthorized. |
| ELIGIBLE | RULE_LIMIT | 研究規則判定：eligible。 | Eligible. |
| EMBEDDED_ARTICLE_DOCUMENT_UNBOUND | DATA_GAP | 證據尚未確立「embedded 文章 文件」的對應關係。 | The evidence does not establish a link to embedded article document. |
| EMBEDDED_ARTICLE_ENCODING_UNSUPPORTED | ENGINEERING | 目前規則或實作尚不支援「embedded 文章 encoding」。 | The current rules or implementation do not support embedded article encoding. |
| EMBEDDED_ARTICLE_IS_NOT_A_SINGLE_LITERAL | RULE_LIMIT | 研究規則判定：embedded 文章 is 未 a single literal。 | Embedded article is not a single literal. |
| ENVIRONMENT_PROXY_REFUSED_HOST_ROUTE | ACCESS_BLOCK | 來源存取問題：environment proxy refused host 路徑。 | Source access issue: environment proxy refused host route. |
| ESTIMATE_DATE | RULE_LIMIT | 驗證本次資源估算的有效日或規則允許的日期上界。 | Checks the effective date, or an authorised upper bound, for this resource estimate. |
| ESTIMATE_DATE_EVIDENCE_UNBOUND | DATA_GAP | 證據尚未確立「估算日期 證據」的對應關係。 | The evidence does not establish a link to estimate date evidence. |
| ESTIMATE_DATE_INCONSISTENT_WITH_EDITION_PUBLIC_DATE | RULE_LIMIT | 研究規則判定：估算日期 inconsistent 含 版次 public 日期。 | Estimate date inconsistent with edition public date. |
| ESTIMATE_TITLE_OR_EFFECTIVE_DATE_UNBOUND | DATA_GAP | 證據尚未確立「estimate title 或 有效日期」的對應關係。 | The evidence does not establish a link to estimate title or effective date. |
| EVENT_DATE_NOT_BOUND_TO_QUOTE | RULE_LIMIT | 研究規則判定：event 日期 未 上界或連結 to 引文。 | Event date not bound to quote. |
| EVIDENCE_BOUND_CERIUM_RECONCILIATION | RULE_LIMIT | 研究規則判定：證據 上界或連結 鈰 調和檢核。 | Evidence bound cerium reconciliation. |
| EVIDENCE_BOUND_NUMERIC_TRANSFORM | RULE_LIMIT | 研究規則判定：證據 上界或連結 numeric 轉換。 | Evidence bound numeric transform. |
| EVIDENCE_INSUFFICIENT | DATA_GAP | 現有證據不足以確立此用途需要的事實。 | The available evidence does not establish the facts required for this purpose. |
| EVIDENCE_NOT_DISCLOSED | DATA_GAP | 已查閱的揭露中未明述所需證據。 | The reviewed disclosure does not state the required evidence. |
| EVIDENCE_ONLY | RULE_LIMIT | 研究規則判定：證據 only。 | Evidence only. |
| EXACT_ANNUAL_TREO_PRODUCT_AND_SCENARIO_UNBOUND | DATA_GAP | 證據尚未確立「可精確比對的 annual TREO 產品 與 情境」的對應關係。 | The evidence does not establish a link to exact annual TREO product and scenario. |
| EXACT_BYTES_FROM_LIBRARY_WITHOUT_REPLAYABLE_SAME_EDITION_PUBLICATION | ENGINEERING | 管線或驗證檢查：可精確比對的 bytes from library without replayable 相同 版次 publication。 | Pipeline or verification check: exact bytes from library without replayable same edition publication. |
| EXACT_CAPTURE_OR_TEMPORAL_PROOF_UNBOUND | DATA_GAP | 證據尚未確立「可精確比對的 抓取 或 temporal 證據」的對應關係。 | The evidence does not establish a link to exact capture or temporal proof. |
| EXACT_CELL_HAS_GOVERNED_SCIENTIFIC_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「可精確比對的 cell has 已依規則治理 scientific」。 | Conflicting evidence prevents a unique result for exact cell has governed scientific. |
| EXACT_CENSUS_DESCRIPTION_PRESENT | RULE_LIMIT | 此欄格已有具證據支持的 Census 說明。 | The Census already displays an evidence-backed description at this coordinate. |
| EXACT_CURRENT_ISSUER_PUBLICATION_UNPROVEN | DATA_GAP | 尚無充分證據確立「可精確比對的 現行 發行人 publication」。 | The evidence does not yet establish exact current issuer publication. |
| EXACT_CUTOFF_DIRECTORY_HAS_NO_CODE_DELISTING_NEEDS_AFFIRMATIVE_EVIDENCE | DATA_GAP | 證據缺口：可精確比對的 截日或邊界值 名錄 has 無 code delisting needs affirmative 證據。 | Evidence gap: exact cutoff directory has no code delisting needs affirmative evidence. |
| EXACT_CUTOFF_DIRECTORY_MATCH_NEEDS_PROJECT_ISSUER_LINK | DATA_GAP | 證據缺口：可精確比對的 截日或邊界值 名錄 match needs 專案 發行人 連結。 | Evidence gap: exact cutoff directory match needs project issuer link. |
| EXACT_CUTOFF_EXCHANGE_DIRECTORY_UNAVAILABLE | DATA_GAP | 檢查無法取得「可精確比對的 截日或邊界值 交易所名錄」。 | The check could not obtain exact cutoff exchange directory. |
| EXACT_DATASET_EDITION_BY_CUTOFF | RULE_LIMIT | 已驗證政府資料集版次符合研究截日。 | The government dataset edition is verified as eligible at the cutoff. |
| EXACT_DIRECT_CENSUS_RESOURCE_OBSERVATION | RULE_LIMIT | 研究規則判定：可精確比對的 直接 Census 資源 observation。 | Exact direct census resource observation. |
| EXACT_DISCLOSURE_BODY | RULE_LIMIT | 研究規則判定：可精確比對的 disclosure 內文。 | Exact disclosure body. |
| EXACT_EDITION_BYTES_AVAILABLE_PUBLIC_DATE_UNPROVEN | DATA_GAP | 尚無充分證據確立「確切原件版次 bytes available public 日期」。 | The evidence does not yet establish exact edition bytes available public date. |
| EXACT_EDITION_BYTES_UNAVAILABLE | ACCESS_BLOCK | 目前無法取得所需版次的原始位元組，因此無法讀回驗證。 | The bytes of the required edition are unavailable for read-back verification. |
| EXACT_EDITION_CUTOFF_QUALIFICATION_UNPROVEN | DATA_GAP | 尚無充分證據確立「確切原件版次 截日或邊界值 qualification」。 | The evidence does not yet establish exact edition cutoff qualification. |
| EXACT_EDITION_PROJECT_LINK_MISSING | DATA_GAP | 檢查找不到「確切原件版次 專案 連結」。 | The check could not find exact edition project link. |
| EXACT_EDITION_PUBLIC_BY_CUTOFF | RULE_LIMIT | 獨立證據證明同一原件版次於截日前已公開。 | Independent evidence places this exact source edition in the public record by the cutoff. |
| EXACT_EDITION_PUBLIC_BY_CUTOFF_UNDER_ENABLED_D18 | RULE_LIMIT | 研究規則判定：確切原件版次 public 經由 截日或邊界值 under enabled d18。 | Exact edition public by cutoff under enabled D18. |
| EXACT_EDITION_PUBLIC_PROOF_MISSING | DATA_GAP | 檢查找不到「確切原件版次 public 證據」。 | The check could not find exact edition public proof. |
| EXACT_EDITION_TIME_ELIGIBLE_SUBJECT_TO_TYPED_PURPOSE | RULE_LIMIT | 研究規則判定：確切原件版次 time eligible subject to typed 用途。 | Exact edition time eligible subject to typed purpose. |
| EXACT_ELIGIBLE_PROJECT_EDITION_UNBOUND | DATA_GAP | 證據尚未確立「可精確比對的 eligible 專案 版次」的對應關係。 | The evidence does not establish a link to exact eligible project edition. |
| EXACT_EMBEDDED_ARTICLE_DECLARATION_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 embedded 文章 declaration」。 | This use requires exact embedded article declaration. |
| EXACT_EXCHANGE_QUOTE_CONTAINS_ISSUER_NO_AS_OF_CUTOFF_LISTING_RECORD | DATA_GAP | 證據缺口：可精確比對的 交易所 引文 contains 發行人 無 as 的 截日或邊界值 上市狀態 record。 | Evidence gap: exact exchange quote contains issuer no as of cutoff listing record. |
| EXACT_FEATURE_PROJECT_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「可精確比對的 地理資料項目 專案範圍」的對應關係。 | The evidence does not establish a link to exact feature project scope. |
| EXACT_FIFTEEN_TREO_MEMBER_DEFINITION | RULE_LIMIT | 研究規則判定：可精確比對的 fifteen treo 組成 定義。 | Exact fifteen TREO member definition. |
| EXACT_FIRST_PUBLICATION_UPPER_BOUND_2023_06_14 | RULE_LIMIT | 研究規則判定：可精確比對的 first publication upper 上界或連結 2023 06 14。 | Exact first publication upper bound 2023 06 14. |
| EXACT_GOVERNED_OBSERVATION_VALIDATED_AND_SELECTED | RULE_LIMIT | 此觀測已通過對應用途的驗證與選值。 | The observation passed the applicable validation and is selected for this use. |
| EXACT_GOVERNED_VALUE_NOT_SELECTED | RULE_LIMIT | 研究規則判定：可精確比對的 已依規則治理 value 未 selected。 | Exact governed value not selected. |
| EXACT_GOVERNMENT_FACT_SHEET_HAS_NO_APPROVED_PROJECT_EDITION_ROUTE | DATA_GAP | 證據缺口：可精確比對的 政府 fact sheet has 無 已核准 專案 版次 路徑。 | Evidence gap: exact government fact sheet has no approved project edition route. |
| EXACT_HISTORICAL_EDITION_NOT_TIME_ELIGIBLE | RULE_LIMIT | 共用時間關卡未認定「可精確比對的 歷史 版次」符合截日資格。 | The temporal gate did not qualify exact historical edition. |
| EXACT_MARKER_REQUIRES_PURPOSE_SPECIFIC_ROLE_AND_SCOPE | RULE_LIMIT | 研究規則判定：可精確比對的 標記 requires 用途 specific 角色 與 適用範圍。 | Exact marker requires purpose specific role and scope. |
| EXACT_NATIVE_DRY_WHOLE_ORE_COMPONENT_MASS | RULE_LIMIT | 研究規則判定：可精確比對的 原件 dry 全礦 component 質量。 | Exact native dry whole ore component mass. |
| EXACT_NATIVE_FEATURE_EDITION_DATE_UNATTESTED | DATA_GAP | 來源未證明「可精確比對的 原件 地理資料項目 版次 日期」。 | The source does not attest exact native feature edition date. |
| EXACT_NATIVE_FEATURE_EDITION_DATE_UNATTESTED_AND_RESOURCE_FOOTPRINT_NOT_PROVEN | DATA_GAP | 證據缺口：可精確比對的 原件 地理資料項目 版次 日期 unattested 與 資源 footprint 未 proven。 | Evidence gap: exact native feature edition date unattested and resource footprint not proven. |
| EXACT_NATIVE_VALUE_HEADER_AND_UNIT | RULE_LIMIT | 研究規則判定：可精確比對的 原件 value 表頭 與 單位。 | Exact native value header and unit. |
| EXACT_OFFICIAL_EDITION_NOT_PROVEN_BY_CUTOFF | DATA_GAP | 證據缺口：可精確比對的 官方 版次 未 proven 經由 截日或邊界值。 | Evidence gap: exact official edition not proven by cutoff. |
| EXACT_OFFICIAL_NATIVE_FEATURE | RULE_LIMIT | 研究規則判定：可精確比對的 官方 原件 地理資料項目。 | Exact official native feature. |
| EXACT_ORE_AND_GRADE_PAIR_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 礦石 與 品位 pair」。 | This use requires exact ore and grade pair. |
| EXACT_ORE_TREO_AND_REPORTED_MREO_SELECTIONS_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 礦石 TREO 與 原報 MREO selections」。 | This use requires exact ore TREO and reported MREO selections. |
| EXACT_ORIGINAL_MISSING | ACCESS_BLOCK | 檢查找不到「確切原件」。 | The check could not find exact original. |
| EXACT_ORIGINAL_QUOTE_ANCHOR | RULE_LIMIT | 研究規則判定：確切原件 引文 anchor。 | Exact original quote anchor. |
| EXACT_ORIGINAL_QUOTE_ANCHOR_REPLAYED | RULE_LIMIT | 研究規則判定：確切原件 引文 anchor replayed。 | Exact original quote anchor replayed. |
| EXACT_ORIGINAL_SELECTED_CENSUS_FORMULA | RULE_LIMIT | 研究規則判定：確切原件 selected Census 公式。 | Exact original selected census formula. |
| EXACT_ORIGINAL_SHA_MISMATCH | RULE_LIMIT | 證據與預期的「確切原件 SHA」不相符。 | The evidence does not match the expected exact original SHA. |
| EXACT_ORIGINAL_TEXT_REBOUND | RULE_LIMIT | 研究規則判定：確切原件 text rebound。 | Exact original text rebound. |
| EXACT_ORIGINAL_TOKEN_ANCHOR | RULE_LIMIT | 可在原件中以可重播的定位找到完全相符的報值。 | The exact printed token is identified at a reproducible location in the original document. |
| EXACT_ORIGINAL_TREO_RESOURCE_WITHOUT_DRY_DENOMINATOR_OR_CONTAINED_ROW | DATA_GAP | 證據缺口：確切原件 TREO 資源 without dry 分母 或 蘊藏量 資料列。 | Evidence gap: exact original TREO resource without dry denominator or contained row. |
| EXACT_ORIGINAL_UNREADABLE | RULE_LIMIT | 研究規則判定：確切原件 unreadable。 | Exact original unreadable. |
| EXACT_PDF_BYTES_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「可精確比對的 pdf 原始位元組」。 | The check could not obtain exact PDF bytes. |
| EXACT_PRIMARY_TREO_CUTOFF_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 主要 TREO 截日或邊界值」。 | This use requires exact primary TREO cutoff. |
| EXACT_PROJECT_AND_GOVERNMENT_SITE_SCOPE | RULE_LIMIT | 研究規則判定：可精確比對的 專案 與 政府 site 適用範圍。 | Exact project and government site scope. |
| EXACT_PROJECT_ISSUER_AND_AFFIRMATIVE_EXCHANGE_REMOVAL | RULE_LIMIT | 研究規則判定：可精確比對的 專案 發行人 與 affirmative 交易所 removal。 | Exact project issuer and affirmative exchange removal. |
| EXACT_PROJECT_TENEMENT_REFERENCE_NOT_ELIGIBLE | RULE_LIMIT | 研究規則判定：可精確比對的 專案 礦權 reference 未 eligible。 | Exact project tenement reference not eligible. |
| EXACT_PROJECT_TENEMENT_REFERENCE_UNAVAILABLE | DATA_GAP | 檢查無法取得「可精確比對的 專案 礦權 reference」。 | The check could not obtain exact project tenement reference. |
| EXACT_RELEASE_CENSUS_SELECTIONS_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 release Census selections」。 | This use requires exact release census selections. |
| EXACT_REPORTED_MREO_MASS | RULE_LIMIT | 研究規則判定：可精確比對的 原報 MREO 質量。 | Exact reported MREO mass. |
| EXACT_REPORTED_MREO_QUARTET_ROLE_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 原報 MREO quartet 角色」。 | This use requires exact reported MREO quartet role. |
| EXACT_RESOURCE_SCOPE_ALIAS_UNAVAILABLE | DATA_GAP | 檢查無法取得「可精確比對的 資源範圍 alias」。 | The check could not obtain exact resource scope alias. |
| EXACT_RESOURCE_SCOPE_STATEMENT | RULE_LIMIT | 研究規則判定：可精確比對的 資源範圍 聲明。 | Exact resource scope statement. |
| EXACT_SAME_EDITION_PUBLIC_PROOF_UNBOUND | DATA_GAP | 確切原件版次尚未與可驗證的公開日期證據建立連結。 | There is no verified link between the exact source edition and the evidence of when it was public. |
| EXACT_SAME_ROW_AND_DISTINCT_FIELDS_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 相同 資料列 與 distinct fields」。 | This use requires exact same row and distinct fields. |
| EXACT_SAME_STATEMENT_CONTEXT_NOT_REBOUND | RULE_LIMIT | 研究規則判定：可精確比對的 相同 聲明 context 未 rebound。 | Exact same statement context not rebound. |
| EXACT_SOURCE_AND_RESOURCE_EVIDENCE | RULE_LIMIT | 研究規則判定：精確原件 與 資源 證據。 | Exact source and resource evidence. |
| EXACT_SOURCE_ROW_FORMAL_OBSERVATION | RULE_LIMIT | 研究規則判定：精確原件 資料列 formal observation。 | Exact source row formal observation. |
| EXACT_SOURCE_SHA256_MISMATCH | RULE_LIMIT | 證據與預期的「精確原件 sha256」不相符。 | The evidence does not match the expected exact source sha-256. |
| EXACT_STUDY_AGGREGATE_OTHER_OXIDE_RATE | RULE_LIMIT | 研究規則判定：可精確比對的 study 合計 other 氧化物 速率。 | Exact study aggregate other oxide rate. |
| EXACT_STUDY_COMPANION_LOM_OXIDE_RATE | RULE_LIMIT | 研究規則判定：可精確比對的 study 伴隨 礦山壽命期 氧化物 速率。 | Exact study companion LOM oxide rate. |
| EXACT_STUDY_TREO_ANNUAL_RATE | RULE_LIMIT | 研究規則判定：可精確比對的 study TREO annual 速率。 | Exact study TREO annual rate. |
| EXACT_TECHNICAL_SOURCE_QUOTE | RULE_LIMIT | 研究規則判定：可精確比對的 technical 來源 引文。 | Exact technical source quote. |
| EXACT_TREO_MEMBER_DEFINITION_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 treo 組成 定義」。 | This use requires exact TREO member definition. |
| EXACT_TREO_MEMBER_SET_REQUIRED | RULE_LIMIT | 此用途需要「可精確比對的 treo 組成 set」。 | This use requires exact TREO member set. |
| EXACT_TREO_MEMBER_SET_UNBOUND_FOR_WHOLE_MIN5532_ESTIMATE | DATA_GAP | 證據缺口：可精確比對的 treo 組成 set unbound 用於 whole min5532 estimate。 | Evidence gap: exact TREO member set unbound for whole MIN5532 estimate. |
| EXACT_VERIFIED_PUBLISHER_EDITION_WITH_MATCHING_ORIGINAL_FRONT_PAGE_DATE | RULE_LIMIT | 研究規則判定：可精確比對的 已驗證 出版者 版次 含 matching 原件 front 頁面 日期。 | Exact verified publisher edition with matching original front page date. |
| EXCHANGE_MATCH_NEEDS_VALIDATED_CENSUS_ISSUER_ASSERTIONS | DATA_GAP | 證據缺口：交易所 match needs validated Census 發行人 assertions。 | Evidence gap: exchange match needs validated census issuer assertions. |
| EXHAUSTIVE_SAME_STATEMENT_ORIGINAL_PROOF_NOT_ESTABLISHED | DATA_GAP | 證據缺口：exhaustive 相同 聲明 原件 證據 未 established。 | Evidence gap: exhaustive same statement original proof not established. |
| EXISTING_EXACT_ROW_FORMAL_SELECTION | RULE_LIMIT | 研究規則判定：existing 可精確比對的 資料列 formal 選值。 | Existing exact row formal selection. |
| EXISTING_FROZEN_REVIEWED_MEASUREMENT | RULE_LIMIT | 研究規則判定：existing 凍結 已審查 量測。 | Existing frozen reviewed measurement. |
| EXISTING_GOVERNED_TYPED_OXIDE_DISCLOSURE | RULE_LIMIT | 研究規則判定：existing 已依規則治理 typed 氧化物 disclosure。 | Existing governed typed oxide disclosure. |
| EXISTING_PFS_MILESTONE_RETAINED | RULE_LIMIT | 研究規則判定：existing PFS milestone retained。 | Existing PFS milestone retained. |
| EXISTING_REVIEWED_RESOURCE_STRATEGY_REREAD | RULE_LIMIT | 研究規則判定：existing 已審查 資源 策略 reread。 | Existing reviewed resource strategy reread. |
| EXISTING_REVIEWED_STATEMENT_FORMAL_DERIVATION | RULE_LIMIT | 研究規則判定：existing 已審查 聲明 formal 衍生計算。 | Existing reviewed statement formal derivation. |
| EXISTING_VERIFIED_FORMAL_COMPOSITION_FORMULA | RULE_LIMIT | 研究規則判定：existing 已驗證 formal 組成 公式。 | Existing verified formal composition formula. |
| EXPLICIT_ADOPTION_AUTHORIZATION_PENDING | DATA_GAP | 證據缺口：explicit adoption authorization pending。 | Evidence gap: explicit adoption authorization pending. |
| EXPLICIT_IN_PROGRESS_LANGUAGE | RULE_LIMIT | 研究規則判定：explicit 於 progress language。 | Explicit in progress language. |
| EXPLICIT_NATIVE_ATTRIBUTE_SCOPE_BOUND | RULE_LIMIT | 證據已辨識並連結「explicit 原件 屬性 適用範圍」。 | The evidence identifies and links explicit native attribute scope. |
| EXPLICIT_STUDY_SCENARIOS_BOUND | RULE_LIMIT | 證據已辨識並連結「explicit study scenarios」。 | The evidence identifies and links explicit study scenarios. |
| EXPLORATION_ACTIVITY_DATE_OR_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「探勘 activity 日期 或 適用範圍」的對應關係。 | The evidence does not establish a link to exploration activity date or scope. |
| EXPLORATION_ACTIVITY_NOT_APPROVED_PROJECT_MILESTONE | RULE_LIMIT | 研究規則判定：探勘 activity 未 已核准 專案 milestone。 | Exploration activity not approved project milestone. |
| EXPLORATION_ASSAY_OR_DRILLING_ONLY | RULE_LIMIT | 研究規則判定：探勘 化驗 或 鑽探 only。 | Exploration assay or drilling only. |
| EXPLORATION_DATES_APPEAR_IN_REFERENCE_LIST | RULE_LIMIT | 研究規則判定：探勘 dates appear 於 reference list。 | Exploration dates appear in reference list. |
| EXPLORATION_DRILLING_ONLY | RULE_LIMIT | 研究規則判定：探勘 鑽探 only。 | Exploration drilling only. |
| EXPLORATION_MODEL_OR_TARGET_NOT_CONFIRMED_DEPOSIT_TYPE | RULE_LIMIT | 研究規則判定：探勘 model 或 target 未 confirmed 礦床 型別。 | Exploration model or target not confirmed deposit type. |
| EXPLORATION_ONLY_ARAMAC_INDEX_HIT_NOT_TRANSFERABLE | RULE_LIMIT | 研究規則判定：探勘 only aramac 索引 hit 未 transferable。 | Exploration only aramac index hit not transferable. |
| EXPLORATION_ONLY_DISCLOSED_CURRENT_INDEX_UNAVAILABLE | DATA_GAP | 檢查無法取得「探勘 only disclosed 現行 索引」。 | The check could not obtain exploration only disclosed current index. |
| EXPLORATION_ONLY_NO_DATED_PROJECT_MILESTONE | DATA_GAP | 證據缺口：探勘 only 無 dated 專案 milestone。 | Evidence gap: exploration only no dated project milestone. |
| EXPLORATION_OUTSIDE_CENSUS_DISPLAY_POLICY | RULE_LIMIT | 研究規則判定：探勘 outside Census display 規則。 | Exploration outside census display policy. |
| EXTRACTED_FAILED_VALIDATION | RULE_LIMIT | 已擷取候選資料，但未通過適用的證據驗證。 | A candidate was recovered, but it failed an applicable evidence validation. |
| F0 | RULE_LIMIT | 驗證新研究基準及固定輸入。 | Checks the fresh research baseline and its pinned inputs. |
| F1 | RULE_LIMIT | 驗證研究輸入的來源及證據鏈。 | Checks the source and evidence chain for the research inputs. |
| F2 | RULE_LIMIT | 驗證研究資料及其科學准入證據。 | Checks the research data and its evidence-based scientific admission. |
| F3 | RULE_LIMIT | 驗證研究版本的 Census 投影及多準則決策輸入。 | Checks the Census projection and decision inputs for the research release. |
| F4 | ENGINEERING | 驗證研究產物可獨立離線重播。 | Checks independent offline replay of the research artifacts. |
| F5 | ACCESS_BLOCK | 正式發布前，驗證可以從獨立備份還原。 | Checks restoration from an independent backup before formal publication. |
| FAIL | RULE_LIMIT | 證據或執行結果未通過所列驗證。 | The evidence or run failed the stated validation. |
| FILED_ISSUER_STUDY_RESULTS_UNBOUND | DATA_GAP | 證據尚未確立「filed 發行人 study results」的對應關係。 | The evidence does not establish a link to filed issuer study results. |
| FINAL_RELEASE_BUILD_PENDING | DATA_GAP | 證據缺口：final release build pending。 | Evidence gap: final release build pending. |
| FIRST_PUBLICATION_DAY_NOT_VERIFIED_FOR_EDITION | RULE_LIMIT | 無法核實此一確切版次的首次公開日期。 | The first publication date of this exact edition could not be verified. |
| FIXED_ORIGINAL_ROUTE_NOT_REPRODUCED_ON_PINNED_INPUTS | RULE_LIMIT | 研究規則判定：fixed 原件 路徑 未 reproduced on pinned 輸入。 | Fixed original route not reproduced on pinned inputs. |
| FIXED_ORIGINAL_SHA_AND_LOCATORS_REOPENED | RULE_LIMIT | 研究規則判定：fixed 原件 SHA 與 定位 reopened。 | Fixed original SHA and locators reopened. |
| FIXED_ORIGINAL_SHA_AND_NATIVE_QUOTE_LOCATORS_REPRODUCED | RULE_LIMIT | 重新讀取固定 SHA 的原件後，在相同位置重新確認引文。 | A second read located the same quotes at the pinned original SHA. |
| FIXED_ORIGINAL_SHA_OR_QUOTE_LOCATOR_NOT_REPRODUCED | RULE_LIMIT | 研究規則判定：fixed 原件 SHA 或 引文 定位 未 reproduced。 | Fixed original SHA or quote locator not reproduced. |
| FIXED_PAGE_MISSING_IN_NATIVE_INDEX | DATA_GAP | 證據缺口：fixed 頁面 missing 於 原件 索引。 | Evidence gap: fixed page missing in native index. |
| FORECAST_SCENARIO_BINDING | RULE_LIMIT | 研究規則判定：預測 情境 綁定。 | Forecast scenario binding. |
| FORMAL_INPUT_SCOPE | RULE_LIMIT | 研究規則判定：formal 輸入 適用範圍。 | Formal input scope. |
| FORMAL_OBSERVATION_RELEASE_REQUIRED | RULE_LIMIT | 此用途需要「formal observation release」。 | This use requires formal observation release. |
| FORMAL_POINTER_ADVANCED | RULE_LIMIT | 研究規則判定：formal pointer advanced。 | Formal pointer advanced. |
| FORMAL_REFERENCE_REPLAY_NOT_VERIFIED | ENGINEERING | 此次執行尚未驗證「formal reference 重播」。 | The run has not verified formal reference replay. |
| FORMAL_RELEASE_NOT_AUTHORIZED | RULE_LIMIT | 研究規則判定：formal release 未 authorized。 | Formal release not authorized. |
| FORMAL_TEMPORALLY_GOVERNED_RELEASE_REQUIRED | RULE_LIMIT | 此用途需要「formal temporally 已依規則治理 release」。 | This use requires formal temporally governed release. |
| FORMULA_INPUTS | RULE_LIMIT | 計算衍生值前，先驗證必要輸入與其適用範圍。 | Checks the required inputs and their scope before executing a derivation. |
| FOUR_MAGNET_OXIDES_IN_SCOPED_ORIGINAL | RULE_LIMIT | 研究規則判定：four magnet 氧化物 於 有明確範圍的 原件。 | Four magnet oxides in scoped original. |
| FOUR_OXIDE_DEFINITION_UNBOUND | DATA_GAP | 證據尚未確立「four 氧化物 定義」的對應關係。 | The evidence does not establish a link to four oxide definition. |
| FRESH_COLUMN_INPUT_NOT_IMPLEMENTED | ENGINEERING | 管線尚未實作「fresh 欄位 輸入」。 | The pipeline does not yet implement fresh column input. |
| FUTURE_OR_CONDITIONAL_LANGUAGE | RULE_LIMIT | 研究規則判定：future 或 conditional language。 | Future or conditional language. |
| GDAL_TRANSFORM_TO_WGS84_AT_NATIVE_DECIMAL_PRECISION | RULE_LIMIT | 研究規則判定：GDAL 轉換 to WGS84 at 原件 decimal 精度。 | GDAL transform to WGS84 at native decimal precision. |
| GEOGRAPHIC_REGION_OR_ISSUER_NAME_IS_NOT_EXACT_PROJECT_SCOPE | RULE_LIMIT | 研究規則判定：geographic 地區 或 發行人 名稱 is 未 可精確比對的 專案範圍。 | Geographic region or issuer name is not exact project scope. |
| GEOGRAPHIC_ROLE_OR_TYPE_IS_NOT_A_MINE_OR_DEPOSIT_POINT | RULE_LIMIT | 研究規則判定：geographic 角色 或 型別 is 未 a mine 或 礦床 點位。 | Geographic role or type is not a mine or deposit point. |
| GEOMETRY_PDF_ENCRYPTED | ENGINEERING | 管線或驗證檢查：幾何 PDF encrypted。 | Pipeline or verification check: geometry PDF encrypted. |
| GEOMETRY_PDF_UNREADABLE | ENGINEERING | 管線或驗證檢查：幾何 PDF unreadable。 | Pipeline or verification check: geometry PDF unreadable. |
| GEOMETRY_ROLE | RULE_LIMIT | 研究規則判定：幾何 角色。 | Geometry role. |
| GOVERNED_BUILD_EXACT_SOURCE_LINEAGE | RULE_LIMIT | 研究規則判定：已依規則治理 build 精確原件 lineage。 | Governed build exact source lineage. |
| GOVERNED_BUILD_PURPOSE_SPECIFIC_ADMISSION | RULE_LIMIT | 研究規則判定：已依規則治理 build 用途 specific admission。 | Governed build purpose specific admission. |
| GOVERNED_BUILD_SCOPE_LINEAGE | RULE_LIMIT | 研究規則判定：已依規則治理 build 適用範圍 lineage。 | Governed build scope lineage. |
| GOVERNED_BUILD_TEMPORAL_DECISION | RULE_LIMIT | 研究規則判定：已依規則治理 build temporal decision。 | Governed build temporal decision. |
| GOVERNED_CENSUS_RESOURCE_OBSERVATION | RULE_LIMIT | 原報資源量測已通過 Census 用途的證據規則。 | The original resource measurement passed the Census-specific evidence rules. |
| GOVERNED_DATED_EXPLORATION_TYPED_VALIDATED_PENDING_RELEASE_PROJECTION | ENGINEERING | 管線或驗證檢查：已依規則治理 dated 探勘 typed validated pending release 投影。 | Pipeline or verification check: governed dated exploration typed validated pending release projection. |
| GOVERNED_OFFICIAL_SITE_SELECTED | RULE_LIMIT | 研究規則判定：已依規則治理 官方 site selected。 | Governed official site selected. |
| GOVERNED_RESOURCE_CONTEXT_UNRESOLVED | DATA_GAP | 證據無法確定「已依規則治理 資源 context」。 | The evidence does not resolve governed resource context. |
| GOVERNED_RESOURCE_EXISTS | RULE_LIMIT | 研究規則判定：已依規則治理 資源 exists。 | Governed resource exists. |
| GOVERNED_SELECTION | RULE_LIMIT | 此量測由適用的研究規則選定。 | This is the measurement selected using the applicable research rules. |
| GOVERNED_SELECTION_EXACT_UNIT_CONVERSION | RULE_LIMIT | 此欄格顯示規則選定量測，並精確轉換為 Census 單位。 | This is the selected measurement displayed in the Census unit using an exact conversion. |
| GOVERNED_STATEMENT_CHECK_NOT_EXECUTED | ENGINEERING | 此次未執行「已依規則治理 聲明 check」的檢查。 | The run did not perform the check for governed statement check. |
| GOVERNED_STATEMENT_OR_EDITION_NOT_REBOUND | RULE_LIMIT | 目前版次尚未驗證其與適用聲明或來源版次的連結。 | This version has no verified link to the governed statement or source edition. |
| GOVERNED_TYPED_ROUTE_BELOW_PURPOSE_GATE | RULE_LIMIT | 研究規則判定：已依規則治理 typed 路徑 below 用途 gate。 | Governed typed route below purpose gate. |
| GOVERNMENT_HOLDER_FIELD_AT_DATASET_EDITION | RULE_LIMIT | 研究規則判定：政府 持有人 欄位 at 資料集 版次。 | Government holder field at dataset edition. |
| GOVERNMENT_REGISTERED_HOLDER_PRECEDENCE | RULE_LIMIT | 就法定礦權而言，優先採政府登記的持有人。 | The holder recorded in the government register takes precedence for legal title. |
| GOVERNMENT_TITLE_HOLDER_EDITION_UNAVAILABLE | ACCESS_BLOCK | 無法取得驗證礦權持有人所需的確切政府登記版次。 | The exact government register edition needed to verify the title holder is unavailable. |
| GRADE_DENOMINATOR_MUST_BE_WHOLE_ORE | RULE_LIMIT | 研究規則判定：品位 分母 must be 全礦。 | Grade denominator must be whole ore. |
| GROUPED_RARE_EARTH_EXPLORATION_PROJECTS | RULE_LIMIT | 研究規則判定：grouped rare earth 探勘 projects。 | Grouped rare earth exploration projects. |
| HEADERS_OUTSIDE_REVIEWED_CAPTION | RULE_LIMIT | 研究規則判定：表頭 outside 已審查 caption。 | Headers outside reviewed caption. |
| HEADER_CONTINUATION_NOT_ADJACENT | RULE_LIMIT | 研究規則判定：表頭 continuation 未 adjacent。 | Header continuation not adjacent. |
| HEADER_OR_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「表頭 或 單位」的對應關係。 | The evidence does not establish a link to header or unit. |
| HEAVY_MINERAL_GRADE_CONVERSION_INVALID | RULE_LIMIT | 驗證駁回「重礦物 品位 conversion」。 | Validation rejected heavy mineral grade conversion. |
| HISTORICAL_CELL_HAS_NO_EXACT_DOCUMENT_IDENTIFIER | DATA_GAP | 證據缺口：歷史 cell has 無 可精確比對的 文件 identifier。 | Evidence gap: historical cell has no exact document identifier. |
| HISTORICAL_DATE_PRECISION_SPANS_CUTOFF | RULE_LIMIT | 研究規則判定：歷史 日期 精度 spans 截日或邊界值。 | Historical date precision spans cutoff. |
| HISTORICAL_EXACT_CAPTURE_CANNOT_BE_VERIFIED | RULE_LIMIT | 檢查確認「歷史 可精確比對的 抓取 cannot be」。 | The check verified historical exact capture cannot be. |
| HISTORICAL_EXACT_EDITION_NOT_IN_SCOPED_READ_SET | DATA_GAP | 證據缺口：歷史 確切原件版次 未 於 有明確範圍的 read set。 | Evidence gap: historical exact edition not in scoped read set. |
| HISTORICAL_EXACT_EDITION_NOT_LINKED_AT_NEW_CUTOFF | RULE_LIMIT | 研究規則判定：歷史 確切原件版次 未 linked at new 截日或邊界值。 | Historical exact edition not linked at new cutoff. |
| HISTORICAL_EXACT_EDITION_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「歷史 確切原件版次」。 | The check could not obtain historical exact edition. |
| HISTORICAL_EXPLORATION_AFTER_ISSUER_PUBLICATION | RULE_LIMIT | 研究規則判定：歷史 探勘 after 發行人 publication。 | Historical exploration after issuer publication. |
| HISTORICAL_FIELD_LINK_EXACT_EDITION_UNRECOVERED | RULE_LIMIT | 研究規則判定：歷史 欄位 連結 確切原件版次 unrecovered。 | Historical field link exact edition unrecovered. |
| HISTORICAL_ID_REPLAY_REQUIRES_APPROVED_CURRENT_PROJECT_FEATURE_BINDING | ENGINEERING | 管線或驗證檢查：歷史 識別碼 重播 requires 已核准 現行 專案 地理資料項目 綁定。 | Pipeline or verification check: historical id replay requires approved current project feature binding. |
| HISTORICAL_ISSUER_PDF_VERIFIED_BUT_EXACT_EDITION_PUBLICATION_PROOF_UNBOUND | DATA_GAP | 證據尚未確立「歷史 發行人 PDF 已驗證 but 確切原件版次 publication 證據」的對應關係。 | The evidence does not establish a link to historical issuer PDF verified but exact edition publication proof. |
| HISTORICAL_LISTING_CODE_ONLY | RULE_LIMIT | 研究規則判定：歷史 上市狀態 code only。 | Historical listing code only. |
| HISTORICAL_MEASUREMENT_REQUIRED | RULE_LIMIT | 此用途需要「歷史 量測」。 | This use requires historical measurement. |
| HISTORICAL_NDPR_SCOPE_DISTINCT_FROM_NEWER_MREO_SCOPE | RULE_LIMIT | 研究規則判定：歷史 ndpr 適用範圍 distinct from newer MREO 適用範圍。 | Historical ndpr scope distinct from newer MREO scope. |
| HISTORICAL_OBSERVATION_DATE_MISSING | DATA_GAP | 檢查找不到「歷史 observation 日期」。 | The check could not find historical observation date. |
| HISTORICAL_OPERATOR_NEEDS_CURRENT_SCOPE_AND_DATE | DATA_GAP | 證據缺口：歷史 營運商 needs 現行 適用範圍 與 日期。 | Evidence gap: historical operator needs current scope and date. |
| HISTORICAL_PDF_VERSION_NOT_REGISTERED | RULE_LIMIT | 研究規則判定：歷史 PDF version 未 registered。 | Historical PDF version not registered. |
| HISTORICAL_PRIVATE_STATUS_NEEDS_CUTOFF_EVIDENCE | DATA_GAP | 證據缺口：歷史 private 狀態 needs 截日或邊界值 證據。 | Evidence gap: historical private status needs cutoff evidence. |
| HISTORICAL_QUOTE_DOES_NOT_BIND_CURRENT_CENSUS_SUBJECT | RULE_LIMIT | 研究規則判定：歷史 引文 does 未 bind 現行 Census subject。 | Historical quote does not bind current census subject. |
| HISTORICAL_RELINQUISHMENT_OUTSIDE_APPROVED_DEVELOPMENT_MILESTONES | RULE_LIMIT | 研究規則判定：歷史 relinquishment outside 已核准 development milestones。 | Historical relinquishment outside approved development milestones. |
| HISTORICAL_STUDY_EVENT_AFTER_ISSUER_PUBLICATION | RULE_LIMIT | 研究規則判定：歷史 study event after 發行人 publication。 | Historical study event after issuer publication. |
| HISTORICAL_TICKER_NEEDS_CUTOFF_LISTING_EVIDENCE | DATA_GAP | 證據缺口：歷史 交易代號 needs 截日或邊界值 上市狀態 證據。 | Evidence gap: historical ticker needs cutoff listing evidence. |
| HISTORICAL_TRANSFORM_REQUIRES_SEPARATE_REVIEW | RULE_LIMIT | 研究規則判定：歷史 轉換 requires separate 審查。 | Historical transform requires separate review. |
| HISTORIC_TICKER_UNMATCHED_IN_POST_CUTOFF_DIRECTORY_NO_EXACT_DELISTING_OR_CHANGE_NOTICE | DATA_GAP | 證據缺口：歷史 交易代號 unmatched 於 post 截日或邊界值 名錄 無 可精確比對的 delisting 或 change notice。 | Evidence gap: historic ticker unmatched in post cutoff directory no exact delisting or change notice. |
| HM_ASSEMBLAGE_IS_NOT_WHOLE_ORE_TREO | RULE_LIMIT | 研究規則判定：hm assemblage is 未 全礦 TREO。 | Hm assemblage is not whole ore TREO. |
| HOLDER_EFFECTIVE_DATE_AFTER_CUTOFF | RULE_LIMIT | 「持有人 有效日期」的日期晚於研究截日。 | The date for holder effective date falls after the research cutoff. |
| HOLDER_NATIVE_FIELD_PRESENT_DATASET_VERSION_OR_HOLDER_EFFECTIVE_DATE_NOT_ATTESTED | DATA_GAP | 來源未證明「持有人 原件 欄位 present 資料集 version 或 持有人 有效日期」。 | The source does not attest holder native field present dataset version or holder effective date. |
| HOLDER_PROJECT_TITLE_SCOPE_NOT_ATTESTED | DATA_GAP | 來源未證明「持有人 專案 title 適用範圍」。 | The source does not attest holder project title scope. |
| HOLDER_SCOPED_SOURCE_EDITION_NOT_ATTESTED | DATA_GAP | 來源未證明「持有人 有明確範圍的 來源版次」。 | The source does not attest holder scoped source edition. |
| HOST_DESCRIPTION_REQUIRES_APPROVED_NAMED_DEPOSIT_CLASSIFICATION | RULE_LIMIT | 研究規則判定：host description requires 已核准 named 礦床 分類。 | Host description requires approved named deposit classification. |
| HTTP_400 | ACCESS_BLOCK | 來源存取問題：HTTP 400。 | Source access issue: HTTP 400. |
| HTTP_RESPONSE_DOES_NOT_ATTEST_ISSUER_OR_WINDOW_COVERAGE | ACCESS_BLOCK | 來源存取問題：HTTP response does 未 attest 發行人 或 window coverage。 | Source access issue: HTTP response does not attest issuer or window coverage. |
| HYPOTHESIS_NOT_SUPPORTED | RULE_LIMIT | 研究規則判定：hypothesis 未 supported。 | Hypothesis not supported. |
| IMMUTABLE_EDITION_MISSING | DATA_GAP | 檢查找不到「immutable 版次」。 | The check could not find immutable edition. |
| IMMUTABLE_SOURCE_ATTRIBUTION_AND_ELIGIBLE_CAPTURE | RULE_LIMIT | 研究規則判定：immutable 來源 attribution 與 eligible 抓取。 | Immutable source attribution and eligible capture. |
| IMMUTABLE_STUDY_EDITION_MISSING | DATA_GAP | 檢查找不到「immutable study 版次」。 | The check could not find immutable study edition. |
| INCOMPLETE_SELECTED_RESOURCE_BUNDLE | DATA_GAP | 證據缺口：incomplete selected 資源 bundle。 | Evidence gap: incomplete selected resource bundle. |
| INCONSISTENT_LINKED_NATIVE_QUALIFIERS | RULE_LIMIT | 研究規則判定：inconsistent linked 原件 qualifiers。 | Inconsistent linked native qualifiers. |
| INCONSISTENT_OXIDE_AND_TREO_ROUNDING_INTERVALS | RULE_LIMIT | 研究規則判定：inconsistent 氧化物 與 TREO 捨入 intervals。 | Inconsistent oxide and TREO rounding intervals. |
| INCUMBENT_EXACT_REPORTED_THM_CUTOFF_ANNOTATED | RULE_LIMIT | 研究規則判定：incumbent 可精確比對的 原報 THM 截日或邊界值 annotated。 | Incumbent exact reported THM cutoff annotated. |
| INDEPENDENT_REMOTE_RESTORE_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「independent remote restore」。 | The run has not verified independent remote restore. |
| INDEX_AND_NATIVE_PROJECT_VERIFIED | RULE_LIMIT | 檢查確認「索引 與 原件 專案」。 | The check verified index and native project. |
| INFERRED_ONLY_ADMITTED_BY_R1_POLICY_V2 | RULE_LIMIT | 研究規則判定：inferred only admitted 經由 R1 規則 v2。 | Inferred only admitted by R1 policy V2. |
| INFERRED_ONLY_CATEGORY_OUTSIDE_PRESENT_FORMAL_RULE | RULE_LIMIT | 研究規則判定：inferred only 分類 outside present formal rule。 | Inferred only category outside present formal rule. |
| INFERRED_ONLY_NOT_APPROVED_FOR_FORMAL_RESOURCE | RULE_LIMIT | 研究規則判定：inferred only 未 已核准 用於 formal 資源。 | Inferred only not approved for formal resource. |
| INPUT_ROLE | RULE_LIMIT | 研究規則判定：輸入 角色。 | Input role. |
| INPUT_TRANSFORM_RECEIPT_DIGEST_MISMATCH | RULE_LIMIT | 證據與預期的「輸入 轉換 receipt digest」不相符。 | The evidence does not match the expected input transform receipt digest. |
| INTERPRETATION_ISSUER_DATE_OR_AUTHORITY_UNBOUND | DATA_GAP | 證據尚未確立「interpretation 發行人 日期 或 authority」的對應關係。 | The evidence does not establish a link to interpretation issuer date or authority. |
| INTERPRETED_DEPOSIT_STYLE | RULE_LIMIT | 研究規則判定：interpreted 礦床 style。 | Interpreted deposit style. |
| INVALID_NATIVE_TITLE_HOLDER_RECORD | RULE_LIMIT | 政府登記回應中的持有人資料不符合礦權持有人證據契約。 | The returned register record does not meet the title-holder evidence contract. |
| INVALID_PHYSICAL_MASS_OR_GRADE_INTERVAL | RULE_LIMIT | 研究規則判定：invalid physical 質量 或 品位 interval。 | Invalid physical mass or grade interval. |
| INVALID_PRIMARY_TREO_CUTOFF | RULE_LIMIT | 研究規則判定：invalid 主要 TREO 截日或邊界值。 | Invalid primary TREO cutoff. |
| INVENTORY_NATIVE_LOCATOR_UNBOUND | DATA_GAP | 證據尚未確立「蘊藏量 原件 定位」的對應關係。 | The evidence does not establish a link to inventory native locator. |
| IN_WINDOW_OFFICIAL_INDEX_AND_NATIVE_PROJECT_SCOPE_VERIFIED | RULE_LIMIT | 檢查確認「於 window 官方 索引 與 原件 專案範圍」。 | The check verified in window official index and native project scope. |
| ISSUER_AFFIRMATION_ALREADY_VERIFIED | RULE_LIMIT | 檢查確認「發行人 affirmation already」。 | The check verified issuer affirmation already. |
| ISSUER_AND_CALENDAR_TITLE_VERIFIED_ALL_ARTICLE_TEXT_NOT_REVIEWED | RULE_LIMIT | 研究規則判定：發行人 與 calendar title 已驗證 all 文章 text 未 已審查。 | Issuer and calendar title verified all article text not reviewed. |
| ISSUER_AND_RETURNED_ITEMS_VERIFIED_PAGINATION_COMPLETENESS_NOT_ESTABLISHED | DATA_GAP | 證據缺口：發行人 與 returned 項目 已驗證 pagination completeness 未 established。 | Evidence gap: issuer and returned items verified pagination completeness not established. |
| ISSUER_DESIGNATED_CUTOFF_DIFFERS_FROM_NATIVE_ROW | RULE_LIMIT | 研究規則判定：發行人 designated 截日或邊界值 differs from 原件 資料列。 | Issuer designated cutoff differs from native row. |
| ISSUER_DEVELOPER_NOT_VERIFIED_AT_ROUND76 | DATA_GAP | 證據缺口：發行人 開發商 未 已驗證 at round76。 | Evidence gap: issuer developer not verified at ROUND76. |
| ISSUER_DISCLOSURE_DATE_MISMATCH | RULE_LIMIT | 證據與預期的「發行人 disclosure 日期」不相符。 | The evidence does not match the expected issuer disclosure date. |
| ISSUER_DISCLOSURE_DATE_UNBOUND | DATA_GAP | 證據尚未確立「發行人 disclosure 日期」的對應關係。 | The evidence does not establish a link to issuer disclosure date. |
| ISSUER_EDITION_READBACK_FAILED | ENGINEERING | 管線或驗證檢查：發行人 版次 readback failed。 | Pipeline or verification check: issuer edition readback failed. |
| ISSUER_INDEX | RULE_LIMIT | 確認發行人公告索引涵蓋適當期間，且包含所需公告。 | Checks that the issuer's announcement index covers the proper period and contains the relevant publication. |
| ISSUER_INDEX_ANNOUNCEMENTS_UNAVAILABLE | DATA_GAP | 檢查無法取得「發行人 索引 announcements」。 | The check could not obtain issuer index announcements. |
| ISSUER_INDEX_NARROW_SCOPE_PARENT_UNBOUND | DATA_GAP | 證據尚未確立「發行人 索引 narrow 適用範圍 母公司」的對應關係。 | The evidence does not establish a link to issuer index narrow scope parent. |
| ISSUER_INDEX_PROJECT_DOCUMENT_KEY_MISMATCH | RULE_LIMIT | 證據與預期的「發行人 索引 專案 文件 鍵值」不相符。 | The evidence does not match the expected issuer index project document key. |
| ISSUER_INDEX_PROJECT_EDITION_MISMATCH | RULE_LIMIT | 證據與預期的「發行人 索引 專案 版次」不相符。 | The evidence does not match the expected issuer index project edition. |
| ISSUER_INDEX_PROJECT_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「發行人 索引 專案範圍」的對應關係。 | The evidence does not establish a link to issuer index project scope. |
| ISSUER_INDEX_PUBLICATION_DAY_UNBOUND | DATA_GAP | 證據尚未確立「發行人 索引 公開日」的對應關係。 | The evidence does not establish a link to issuer index publication day. |
| ISSUER_INDEX_SCOPE_OR_MRE_UNRESOLVED | DATA_GAP | 證據無法確定「發行人 索引 適用範圍 或 MRE」。 | The evidence does not resolve issuer index scope or MRE. |
| ISSUER_INDEX_SCOPE_OUTSIDE_WINDOW | RULE_LIMIT | 研究規則判定：發行人 索引 適用範圍 outside window。 | Issuer index scope outside window. |
| ISSUER_INDEX_TENEMENT_PROJECT_UNBOUND | DATA_GAP | 證據尚未確立「發行人 索引 礦權 專案」的對應關係。 | The evidence does not establish a link to issuer index tenement project. |
| ISSUER_INDEX_TENEMENT_SCHEDULE_UNBOUND | DATA_GAP | 證據尚未確立「發行人 索引 礦權 schedule」的對應關係。 | The evidence does not establish a link to issuer index tenement schedule. |
| ISSUER_INDEX_WINDOW_INCOMPLETE | DATA_GAP | 證據只涵蓋部分「發行人 索引 window」。 | The evidence covers only part of issuer index window. |
| ISSUER_LICENCE_LINK_NOT_YET_VERIFIED | RULE_LIMIT | 檢查確認「發行人 礦權號 連結 未 yet」。 | The check verified issuer licence link not yet. |
| ISSUER_LINK_NOT_TIME_ELIGIBLE | RULE_LIMIT | 共用時間關卡未認定「發行人 連結」符合截日資格。 | The temporal gate did not qualify issuer link. |
| ISSUER_LISTING_PURPOSE | RULE_LIMIT | 研究規則判定：發行人 上市狀態 用途。 | Issuer listing purpose. |
| ISSUER_NAME | RULE_LIMIT | 研究規則判定：發行人 名稱。 | Issuer name. |
| ISSUER_NAMES_BOTH_325_AND_475_PPM_THRESHOLDS_FOR_REPORTING | RULE_LIMIT | 研究規則判定：發行人 names both 325 與 475 PPM thresholds 用於 reporting。 | Issuer names both 325 and 475 PPM thresholds for reporting. |
| ISSUER_OPERATOR_AND_TENEMENT_PAIR_UNBOUND | DATA_GAP | 證據尚未確立「發行人與營運商 與 礦權 pair」的對應關係。 | The evidence does not establish a link to issuer operator and tenement pair. |
| ISSUER_OPERATOR_DOCUMENT_KEY_MISMATCH | RULE_LIMIT | 證據與預期的「發行人與營運商 文件 鍵值」不相符。 | The evidence does not match the expected issuer operator document key. |
| ISSUER_OPERATOR_IDENTITY_UNBOUND | DATA_GAP | 證據尚未確立「發行人與營運商 identity」的對應關係。 | The evidence does not establish a link to issuer operator identity. |
| ISSUER_OPERATOR_INDEPENDENT_ANCHORS_UNAVAILABLE | DATA_GAP | 檢查無法取得「發行人與營運商 independent anchors」。 | The check could not obtain issuer operator independent anchors. |
| ISSUER_OPERATOR_PLANNING_PORTAL_WITNESS_UNBOUND | DATA_GAP | 證據尚未確立「發行人與營運商 planning portal 見證證據」的對應關係。 | The evidence does not establish a link to issuer operator planning portal witness. |
| ISSUER_OPERATOR_PROJECT_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「發行人與營運商 專案範圍」的對應關係。 | The evidence does not establish a link to issuer operator project scope. |
| ISSUER_OPERATOR_PUBLICATION_DAY_UNBOUND | DATA_GAP | 證據尚未確立「發行人與營運商 公開日」的對應關係。 | The evidence does not establish a link to issuer operator publication day. |
| ISSUER_POINT_LINK_EVIDENCE_UNAVAILABLE | DATA_GAP | 檢查無法取得「發行人 點位 連結 證據」。 | The check could not obtain issuer point link evidence. |
| ISSUER_PROJECT_LINK_NOT_PROVEN_BY_CUTOFF | DATA_GAP | 證據缺口：發行人 專案 連結 未 proven 經由 截日或邊界值。 | Evidence gap: issuer project link not proven by cutoff. |
| ISSUER_PROJECT_RELATIONSHIP_NOT_ATTESTED | DATA_GAP | 來源未證明「發行人 專案 relationship」。 | The source does not attest issuer project relationship. |
| ISSUER_PUBLICATION_REQUIRES_REPORTED_DAY | RULE_LIMIT | 研究規則判定：發行人 publication requires 原報 日。 | Issuer publication requires reported day. |
| ISSUER_REAFFIRMATION_AND_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「發行人 reaffirmation 與 適用範圍」的對應關係。 | The evidence does not establish a link to issuer reaffirmation and scope. |
| ISSUER_REPORTED_BASE_CUTOFF_REQUIRED | RULE_LIMIT | 須有發行人原件證據確認資源估算採用的基準邊界品位。 | The baseline cut-off grade requires evidence from the issuer. |
| ISSUER_REPORT_PUBLICATION_OR_OUTCOME_UNBOUND | DATA_GAP | 證據尚未確立「發行人 報告 publication 或 outcome」的對應關係。 | The evidence does not establish a link to issuer report publication or outcome. |
| ISSUER_ROLE_PROSPECTIVE | RULE_LIMIT | 研究規則判定：發行人 角色 prospective。 | Issuer role prospective. |
| ISSUER_SCOPE_EDITION_NOT_TIME_ELIGIBLE | RULE_LIMIT | 共用時間關卡未認定「發行人 適用範圍 版次」符合截日資格。 | The temporal gate did not qualify issuer scope edition. |
| ISSUER_STATES_NO_RESOURCE | DATA_GAP | 證據缺口：發行人 states 無 資源。 | Evidence gap: issuer states no resource. |
| ISSUER_STUDY_RESULTS_RELEASE_UNBOUND | DATA_GAP | 證據尚未確立「發行人 study results release」的對應關係。 | The evidence does not establish a link to issuer study results release. |
| ISSUER_TENEMENT_INTEREST_WITHOUT_OPERATOR_ATTESTATION | DATA_GAP | 證據缺口：發行人 礦權 interest without 營運商 attestation。 | Evidence gap: issuer tenement interest without operator attestation. |
| JORC_2012_UNBOUND | DATA_GAP | 證據尚未確立「JORC 2012」的對應關係。 | The evidence does not establish a link to JORC 2012. |
| JORC_CATEGORY | RULE_LIMIT | 驗證原報資源量的 JORC 分類。 | Checks the JORC reporting category of the original resource quantity. |
| JORC_MINERAL_RESOURCE_REQUIRED | RULE_LIMIT | 此用途需要「JORC 礦產資源」。 | This use requires JORC mineral resource. |
| JORC_RESOURCE_TONNAGES_REPORTED_DRY | RULE_LIMIT | 研究規則判定：JORC 資源 噸位 原報 dry。 | JORC resource tonnages reported dry. |
| JORC_RESOURCE_TONNAGES_REPORTED_IN_SITU_DRY | RULE_LIMIT | 研究規則判定：JORC 資源 噸位 原報 於 situ dry。 | JORC resource tonnages reported in situ dry. |
| JUPITER_FORECAST_SOURCE_REPRINT_AND_APPROVED_CENSUS_PAIR_WITHOUT_DIRECT_CONTAINED | DATA_GAP | 證據缺口：jupiter 預測 來源 reprint 與 已核准 Census pair without 直接 蘊藏量。 | Evidence gap: jupiter forecast source reprint and approved census pair without direct contained. |
| KENNEDY_ALTERNATIVE_CUTOFFS_AND_REAFFIRMED_ESTIMATE | RULE_LIMIT | 研究規則判定：kennedy alternative cutoffs 與 reaffirmed estimate。 | Kennedy alternative cutoffs and reaffirmed estimate. |
| KENNEDY_MATCHED_RESTATEMENT_BUT_ORIGINAL_ESTIMATE_EFFECTIVE_DAY_UNSTATED | RULE_LIMIT | 研究規則判定：kennedy matched restatement but 原件 estimate effective 日 unstated。 | Kennedy matched restatement but original estimate effective day unstated. |
| KOPPAMURRA_DIRECT_ORE_GRADE_NO_CONTAINED_AND_NO_EXACT_ORIGINAL_EFFECTIVE_DATE | DATA_GAP | 證據缺口：koppamurra 直接 礦石 品位 無 蘊藏量 與 無 確切原件 有效日期。 | Evidence gap: koppamurra direct ore grade no contained and no exact original effective date. |
| LEGAL_BOUNDARIES_CANNOT_LOCATE_MINE_OR_DEPOSIT | RULE_LIMIT | 研究規則判定：legal boundaries cannot locate mine 或 礦床。 | Legal boundaries cannot locate mine or deposit. |
| LEXICAL_ROUNDING_INTERVAL_REPRODUCED | RULE_LIMIT | 研究規則判定：lexical 捨入區間 reproduced。 | Lexical rounding interval reproduced. |
| LICENCE_ABSENT_OR_AMBIGUOUS_IN_LAYER | DATA_GAP | 證據缺口：礦權號 absent 或 ambiguous 於 layer。 | Evidence gap: licence absent or ambiguous in layer. |
| LICENSE_OR_EXACT_ATTESTATION_UNAVAILABLE | DATA_GAP | 檢查無法取得「礦權號 或 可精確比對的 attestation」。 | The check could not obtain license or exact attestation. |
| LIFETIME_PRODUCT_MASS_IS_NOT_ANNUAL_CONTAINED_TREO | RULE_LIMIT | 研究規則判定：lifetime 產品 質量 is 未 annual 蘊藏量 TREO。 | Lifetime product mass is not annual contained TREO. |
| LINKED_NATIVE_QUALIFIER | RULE_LIMIT | 研究規則判定：linked 原件 qualifier。 | Linked native qualifier. |
| LINKED_RESOURCE_CHEMICAL_RECONCILIATION_INCOMPLETE | DATA_GAP | 證據只涵蓋部分「linked 資源 chemical 調和檢核」。 | The evidence covers only part of linked resource chemical reconciliation. |
| LINKED_RESOURCE_DRY_JORC_SCOPE_NOT_BOUND | RULE_LIMIT | 證據已辨識並連結「linked 資源 dry JORC 適用範圍 未」。 | The evidence identifies and links linked resource dry JORC scope not. |
| LINKED_RESOURCE_ORIGINAL_WITNESS_CHANGED | RULE_LIMIT | 研究規則判定：linked 資源 原件 見證證據 changed。 | Linked resource original witness changed. |
| LINKED_RESOURCE_POLICY_OR_PUBLICATION_UNBOUND | DATA_GAP | 證據尚未確立「linked 資源 規則 或 publication」的對應關係。 | The evidence does not establish a link to linked resource policy or publication. |
| LINKED_RESOURCE_REQUIRES_THREE_DIRECT_ROLE_WITNESSES | RULE_LIMIT | 研究規則判定：linked 資源 requires three 直接 角色 見證證據。 | Linked resource requires three direct role witnesses. |
| LINKED_RESOURCE_REVIEWED_DEFINITION_NOTE_CHANGED | RULE_LIMIT | 研究規則判定：linked 資源 已審查 定義 note changed。 | Linked resource reviewed definition note changed. |
| LINKED_RESOURCE_SCOPE_DATE_GRADE_OR_CUTOFF_MISMATCH | RULE_LIMIT | 證據與預期的「linked 資源範圍 日期 品位 或 截日或邊界值」不相符。 | The evidence does not match the expected linked resource scope date grade or cutoff. |
| LINKED_RESOURCE_SUMMARY_AND_DETAILED_VALUES_DISAGREE | RULE_LIMIT | 「linked 資源 summary 與 detailed values」的不同報值不一致。 | The readings for linked resource summary and detailed values do not agree. |
| LINKED_RESOURCE_TREO_COMPONENT_INTERVAL_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「linked 資源 TREO component interval」。 | Conflicting evidence prevents a unique result for linked resource TREO component interval. |
| LINKED_RESOURCE_TREO_SPECIES_DEFINITION_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「linked 資源 TREO 物種 定義」。 | Conflicting evidence prevents a unique result for linked resource TREO species definition. |
| LISTING_CODE_NOT_RECORDED_IN_SNAPSHOT | DATA_GAP | 證據缺口：上市狀態 code 未 recorded 於 snapshot。 | Evidence gap: listing code not recorded in snapshot. |
| LOCATION_EVIDENCE_INCOMPLETE | DATA_GAP | 證據只涵蓋部分「位置 證據」。 | The evidence covers only part of location evidence. |
| LOCATION_PURPOSE | RULE_LIMIT | 研究規則判定：位置 用途。 | Location purpose. |
| LOCATION_ROLE | RULE_LIMIT | 研究規則判定：位置 角色。 | Location role. |
| LOCATOR_DIFFERS | RULE_LIMIT | 研究規則判定：定位 differs。 | Locator differs. |
| LOCKED_ENVIRONMENT_DIFFERS | RULE_LIMIT | 研究規則判定：locked environment differs。 | Locked environment differs. |
| LSE_QUOTE_CORROBORATES_ISSUER_CUTOFF_LISTING_RECORD_NOT_ATTESTED | DATA_GAP | 來源未證明「LSE 引文 corroborates 發行人 截日或邊界值 上市狀態 record」。 | The source does not attest LSE quote corroborates issuer cutoff listing record. |
| LUNI_DRILL_HOLE_ASSAYS_NOT_MINERAL_RESOURCE | RULE_LIMIT | 研究規則判定：luni drill hole assays 未 礦產資源。 | Luni drill hole assays not mineral resource. |
| MASS_BALANCE_GRADES_UNBOUND | DATA_GAP | 證據尚未確立「質量 balance grades」的對應關係。 | The evidence does not establish a link to mass balance grades. |
| MASS_DENOMINATOR_UNKNOWN | DATA_GAP | 證據無法辨識「質量 分母」。 | The evidence does not identify mass denominator. |
| MASS_FRACTION_OUTSIDE_PHYSICAL_RANGE | RULE_LIMIT | 研究規則判定：質量 fraction outside physical range。 | Mass fraction outside physical range. |
| MATCHED_SELECTED_STATEMENT | RULE_LIMIT | 研究規則判定：matched selected 聲明。 | Matched selected statement. |
| MATCH_AT_HISTORICAL_PRECISION | RULE_LIMIT | 研究規則判定：match at 歷史 精度。 | Match at historical precision. |
| MATERIAL_BASIS | RULE_LIMIT | 驗證量測以全礦、精礦或其他明示物料為基準。 | Checks whether the measurement is for whole ore, concentrate, or another reported material. |
| MCDA | RULE_LIMIT | 驗證已選量測是否符合特定比較準則。 | Checks whether the selected measurement satisfies the specific comparison criterion. |
| MEASUREMENT_CONTEXT_CHANGED | RULE_LIMIT | 研究規則判定：量測 context changed。 | Measurement context changed. |
| MEASUREMENT_DIMENSION_OR_QUANTITY_KIND_MISMATCH | RULE_LIMIT | 證據與預期的「量測 dimension 或 量 kind」不相符。 | The evidence does not match the expected measurement dimension or quantity kind. |
| MEASUREMENT_ROLE_OUTSIDE_REPLAY | ENGINEERING | 管線或驗證檢查：量測 角色 outside 重播。 | Pipeline or verification check: measurement role outside replay. |
| MEASUREMENT_SCOPE_OR_MATERIAL_UNKNOWN | DATA_GAP | 證據無法辨識「量測 適用範圍 或 物料」。 | The evidence does not identify measurement scope or material. |
| MEASUREMENT_UNIT_CONTEXT_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「量測 單位 context」。 | Conflicting evidence prevents a unique result for measurement unit context. |
| MEASUREMENT_UNIT_UNKNOWN | DATA_GAP | 證據無法辨識「量測 單位」。 | The evidence does not identify measurement unit. |
| MILESTONE | RULE_LIMIT | 研究規則判定：milestone。 | Milestone. |
| MILESTONE_BY_PUBLICATION | RULE_LIMIT | 研究規則判定：milestone 經由 publication。 | Milestone by publication. |
| MILESTONE_OUTSIDE_PROJECT_SCOPE_SECTION | RULE_LIMIT | 研究規則判定：milestone outside 專案範圍 章節。 | Milestone outside project scope section. |
| MINERAL_RESOURCE_SCOPE_REQUIRED | RULE_LIMIT | 此用途需要「礦產資源 適用範圍」。 | This use requires mineral resource scope. |
| MISSING | DATA_GAP | 證據缺口：missing。 | Evidence gap: missing. |
| MISSING_BOUND_DIRECT_QUANTITY | DATA_GAP | 檢查未找到「上界或連結 直接 量」。 | The check could not find bound direct quantity. |
| MISSING_EXACT_RELEASE_ORE_AND_GRADE_PAIR | DATA_GAP | 檢查未找到「可精確比對的 release 礦石 與 品位 pair」。 | The check could not find exact release ore and grade pair. |
| MISSING_GOVERNED_SAME_STATEMENT_REPORTED_MAGNET_OXIDE_INPUT | DATA_GAP | 檢查未找到「已依規則治理 相同 聲明 原報 magnet 氧化物 輸入」。 | The check could not find governed same statement reported magnet oxide input. |
| MISSING_REGISTERED_COMPOSITION_FORMULA_OPERANDS | DATA_GAP | 檢查未找到「registered 組成 公式 operands」。 | The check could not find registered composition formula operands. |
| MISSING_REQUIRED_ORIGINAL_FORMULA_ROLE | DATA_GAP | 檢查未找到「required 原件 公式 角色」。 | The check could not find required original formula role. |
| MISSING_SAME_ROW_FORMULA_INPUTS | DATA_GAP | 檢查未找到「相同 資料列 公式 輸入」。 | The check could not find same row formula inputs. |
| MIXED_OR_UNSCOPED_MILESTONE_LANGUAGE | RULE_LIMIT | 研究規則判定：mixed 或 unscoped milestone language。 | Mixed or unscoped milestone language. |
| MONTVIEL_CANADIAN_RESOURCE_RESTATEMENT_WITHOUT_REPORTED_CE2O3_QUANTITY | DATA_GAP | 證據缺口：montviel canadian 資源 restatement without 原報 ce2o3 量。 | Evidence gap: montviel canadian resource restatement without reported CE2O3 quantity. |
| MREO_SCOPE_PROVEN_DIRECT_BUNDLE_ROUNDING_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「MREO 適用範圍 proven 直接 bundle 捨入」。 | Conflicting evidence prevents a unique result for MREO scope proven direct bundle rounding. |
| MRE_AND_TESTWORK_DO_NOT_ATTEST_DATED_EXPLORATION | RULE_LIMIT | 研究規則判定：MRE 與 testwork do 未 attest dated 探勘。 | MRE and testwork do not attest dated exploration. |
| MT_CLERE_PUBLICATION_DAY_IS_NOT_BOUND_ESTIMATE_DAY_OR_MATERIAL_BASIS | RULE_LIMIT | 研究規則判定：MT clere 公開日 is 未 上界或連結 estimate 日 或 物料基準。 | MT clere publication day is not bound estimate day or material basis. |
| MT_CLERE_TABLE_IS_REAFFIRMATION_WITH_UNPROVEN_MATERIAL_AND_NO_CONTAINED | DATA_GAP | 證據缺口：MT clere 表格 is reaffirmation 含 unproven 物料 與 無 蘊藏量。 | Evidence gap: MT clere table is reaffirmation with unproven material and no contained. |
| MT_CRAIG_ASSAY_METHOD_NO_LINKED_RESOURCE_COMPONENT | DATA_GAP | 證據缺口：MT craig 化驗 方法 無 linked 資源 component。 | Evidence gap: MT craig assay method no linked resource component. |
| MULTIPLE_MILESTONE_STAGES_IN_REVIEW_SPAN | RULE_LIMIT | 研究規則判定：多個 milestone stages 於 審查 span。 | Multiple milestone stages in review span. |
| MULTIPLE_STYLES | RULE_LIMIT | 研究規則判定：多個 styles。 | Multiple styles. |
| MULTIPROJECT_PROMOTION_CATALOG_NOT_SOURCE_DECLARED_SINGLE_STATEMENT | RULE_LIMIT | 研究規則判定：multiproject promotion catalog 未 來源 declared single 聲明。 | Multiproject promotion catalog not source declared single statement. |
| NAMED_ORIGINAL_NOT_ADMITTED_BY_SCOPE_OR_PUBLICATION | RULE_LIMIT | 研究規則判定：named 原件 未 admitted 經由 適用範圍 或 publication。 | Named original not admitted by scope or publication. |
| NAMED_SARIG_RECORD_IS_A_PROSPECT | RULE_LIMIT | 研究規則判定：named sarig record is a prospect。 | Named sarig record is a prospect. |
| NARRABURRA_MONTH_DATE_AND_SAME_STATEMENT_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「narraburra month 日期 與 相同 聲明 適用範圍」的對應關係。 | The evidence does not establish a link to narraburra month date and same statement scope. |
| NARRABURRA_MULTIPLE_REPORTING_SCOPES_AND_REAFFIRMED_ESTIMATE | RULE_LIMIT | 研究規則判定：narraburra 多個 reporting scopes 與 reaffirmed estimate。 | Narraburra multiple reporting scopes and reaffirmed estimate. |
| NARRABURRA_RESOURCE_TOTAL_AND_ELEMENT_REPORT_SCOPES_NOT_EQUIVALENT | RULE_LIMIT | 研究規則判定：narraburra 資源 合計 與 element 報告 scopes 未 equivalent。 | Narraburra resource total and element report scopes not equivalent. |
| NARRATIVE_AND_PPM_TOTAL_MISMATCH | RULE_LIMIT | 證據與預期的「narrative 與 PPM 合計」不相符。 | The evidence does not match the expected narrative and PPM total. |
| NARROWER_REPORT_SCOPE_THAN_CENSUS_PROJECT | RULE_LIMIT | 研究規則判定：narrower 報告 適用範圍 than Census 專案。 | Narrower report scope than census project. |
| NATIVE_ANNUAL_STUDY_RATE_VERIFIED | RULE_LIMIT | 檢查確認「原件 annual study 速率」。 | The check verified native annual study rate. |
| NATIVE_CANDIDATE_REQUIRES_EXPLICIT_NONSEARCH_SCOPE_BINDING | RULE_LIMIT | 研究規則判定：原件 候選資料 requires explicit nonsearch 適用範圍 綁定。 | Native candidate requires explicit nonsearch scope binding. |
| NATIVE_CELL_EVIDENCE_REQUIRED | RULE_LIMIT | 此用途需要「原件 cell 證據」。 | This use requires native cell evidence. |
| NATIVE_DATE_AND_SOURCE_MANIFEST_DISAGREE | RULE_LIMIT | 「原件 日期 與 來源 manifest」的不同報值不一致。 | The readings for native date and source manifest do not agree. |
| NATIVE_FEATURE_CUTOFF_ELIGIBILITY_NOT_ESTABLISHED | DATA_GAP | 證據缺口：原件 地理資料項目 截日或邊界值 eligibility 未 established。 | Evidence gap: native feature cutoff eligibility not established. |
| NATIVE_FORECAST_PRODUCT_CONTEXT_REPLAYED | RULE_LIMIT | 研究規則判定：原件 預測 產品 context replayed。 | Native forecast product context replayed. |
| NATIVE_GOVERNMENT_PROJECT_ID_MISMATCH | RULE_LIMIT | 證據與預期的「原件 政府 專案 識別碼」不相符。 | The evidence does not match the expected native government project id. |
| NATIVE_HOLDER_COUNT_OR_FIELDS_INCOMPLETE | DATA_GAP | 登記回應缺少一位以上的已申報持有人，或缺少核驗所需的法定當事人欄位。 | The register response is missing one or more reported title holders or the legal-party fields needed to verify them. |
| NATIVE_LAYOUT_METHODS_DISAGREE | RULE_LIMIT | 「原件 layout methods」的不同報值不一致。 | The readings for native layout methods do not agree. |
| NATIVE_MENTION_REQUIRES_EXACT_PROJECT_SCOPE | RULE_LIMIT | 研究規則判定：原件 mention requires 可精確比對的 專案範圍。 | Native mention requires exact project scope. |
| NATIVE_PDF_TEXT_UNAVAILABLE | DATA_GAP | 檢查無法取得「原件 PDF text」。 | The check could not obtain native PDF text. |
| NATIVE_POINT_COORDINATE_WITH_RETAINED_ROLE | RULE_LIMIT | 研究規則判定：原件 點位 座標 含 retained 角色。 | Native point coordinate with retained role. |
| NATIVE_POINT_ID_NOT_LOCATED | DATA_GAP | 證據缺口：原件 點位 識別碼 未 located。 | Evidence gap: native point id not located. |
| NATIVE_RESOURCE_GRID_FOUND_SCOPE_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「原件 資源 grid found 適用範圍」。 | The run has not verified native resource grid found scope. |
| NATIVE_RESOURCE_TABLE_ROUTER_REQUIRES_PDF | RULE_LIMIT | 研究規則判定：原件 資源 表格 router requires PDF。 | Native resource table router requires PDF. |
| NATIVE_ROLE_OUTSIDE_MINE_OR_DEPOSIT_POINT | RULE_LIMIT | 研究規則判定：原件 角色 outside mine 或 礦床 點位。 | Native role outside mine or deposit point. |
| NATIVE_SITE_NAME_NOT_READ_IN_ELIGIBLE_ISSUER_CONTEXT | RULE_LIMIT | 研究規則判定：原件 site 名稱 未 read 於 eligible 發行人 context。 | Native site name not read in eligible issuer context. |
| NATIVE_STUDY_PRODUCT_SCENARIO | RULE_LIMIT | 研究規則判定：原件 study 產品 情境。 | Native study product scenario. |
| NATIVE_STUDY_PROJECT_IDENTITY_MISMATCH | RULE_LIMIT | 證據與預期的「原件 study 專案 identity」不相符。 | The evidence does not match the expected native study project identity. |
| NATIVE_TABLE_CAPTION_UNBOUND | DATA_GAP | 證據尚未確立「原件 表格 caption」的對應關係。 | The evidence does not establish a link to native table caption. |
| NATIVE_TEXT_UNAVAILABLE_ON_ARCHIVED_PAGE | DATA_GAP | 證據缺口：原件 text unavailable on archived 頁面。 | Evidence gap: native text unavailable on archived page. |
| NATIVE_TITLE_IS_NOT_LIVE_AT_ATTESTED_EDITION | RULE_LIMIT | 政府登記資料顯示此礦權在已證明的版次日期並未有效。 | The government register does not show the title as active at the attested edition date. |
| NATIVE_TOKEN_NOT_A_UNIQUE_NUMERIC_CELL | RULE_LIMIT | 研究規則判定：原件 原文數字或詞 未 a unique numeric cell。 | Native token not a unique numeric cell. |
| NATIVE_TYPED_ATTRIBUTE_ROLE_REPLAYED | RULE_LIMIT | 研究規則判定：原件 typed 屬性 角色 replayed。 | Native typed attribute role replayed. |
| NEEDS_NEW_SOURCE_BOUND_ROW_EXTRACTION | ENGINEERING | 管線或驗證檢查：needs new 來源 上界或連結 資料列 extraction。 | Pipeline or verification check: needs new source bound row extraction. |
| NEW_EDITION_MREO_CUTOFF_AND_PRECISION_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「new 版次 MREO 截日或邊界值 與 精度」。 | Conflicting evidence prevents a unique result for new edition MREO cutoff and precision. |
| NEW_OR_UPDATED_VERIFIED_EVIDENCE | RULE_LIMIT | 研究規則判定：new 或 updated 已驗證 證據。 | New or updated verified evidence. |
| NIOBIUM_MRE_RESTATED_IN_DRILL_PROGRAM_UPDATE | RULE_LIMIT | 研究規則判定：niobium MRE restated 於 drill program update。 | Niobium MRE restated in drill program update. |
| NIOBIUM_OXIDE_CUTOFF_NOT_TREO | RULE_LIMIT | 研究規則判定：niobium 氧化物 截日或邊界值 未 TREO。 | Niobium oxide cutoff not TREO. |
| NIOBIUM_PHOSPHATE_MRE_DOES_NOT_REPORT_TREO_QUANTITIES | RULE_LIMIT | 研究規則判定：niobium phosphate MRE does 未 報告 TREO quantities。 | Niobium phosphate MRE does not report TREO quantities. |
| NOLANS_CENSUS_PAIR_AND_NONSELECTED_HISTORICAL_DFS_RESOURCE | RULE_LIMIT | 研究規則判定：nolans Census pair 與 nonselected 歷史 DFS 資源。 | Nolans census pair and nonselected historical DFS resource. |
| NON_CANONICAL_TREO_VALUE_COLUMNS | RULE_LIMIT | 研究規則判定：non canonical TREO value 欄位。 | Non canonical TREO value columns. |
| NON_WHOLE_ORE_DENOMINATOR_PROVED_BY_LINKED_NOTE | RULE_LIMIT | 研究規則判定：non 全礦 分母 proved 經由 linked note。 | Non whole ore denominator proved by linked note. |
| NORTH_DAM_ROCK_CHIP_ASSAYS_NOT_MINERAL_RESOURCE | RULE_LIMIT | 研究規則判定：north dam rock chip assays 未 礦產資源。 | North dam rock chip assays not mineral resource. |
| NORTH_STANMORE_CENSUS_PAIR_WITHOUT_DIRECT_CONTAINED | DATA_GAP | 證據缺口：north stanmore Census pair without 直接 蘊藏量。 | Evidence gap: north stanmore census pair without direct contained. |
| NOT_APPLICABLE | RULE_LIMIT | 有針對此用途的正面證據，證明本欄不適用。 | Purpose-specific affirmative evidence establishes that this field does not apply. |
| NOT_APPLICABLE_NO_MRE | RULE_LIMIT | V2 因沒有當時選定的礦產資源估算，將此欄記為不適用。 | The V2 record treated this field as inapplicable because it had no selected mineral resource estimate. |
| NOT_APPLICABLE_STAGE | RULE_LIMIT | 研究規則判定：未 applicable stage。 | Not applicable stage. |
| NOT_APPLICABLE_UNLISTED_DEVELOPER | RULE_LIMIT | 研究規則判定：未 applicable unlisted 開發商。 | Not applicable unlisted developer. |
| NOT_DISCLOSED | DATA_GAP | 證據缺口：未 disclosed。 | Evidence gap: not disclosed. |
| NOT_FOUND_AFTER_SEARCH | RULE_LIMIT | 研究規則判定：未 found after search。 | Not found after search. |
| NOT_RUN | ENGINEERING | 尚未執行所列檢查。 | The stated check was not executed. |
| NOT_SEARCHED | DATA_GAP | 此專案與欄位尚無涵蓋正確範圍的來源搜尋紀錄。 | A scoped source search for this project and field has not been documented. |
| NOWIE_EXACT_SCOPED_TITLE_ROW_CURRENT_CAPTURE_PROJECT_BINDING_NOT_ATTESTED | DATA_GAP | 來源未證明「nowie 可精確比對的 有明確範圍的 title 資料列 現行 抓取 專案 綁定」。 | The source does not attest nowie exact scoped title row current capture project binding. |
| NOWIE_TVHM_SCOPE_DISTINCT_FROM_ADJACENT_THM_SCOPE | RULE_LIMIT | 研究規則判定：nowie tvhm 適用範圍 distinct from adjacent THM 適用範圍。 | Nowie tvhm scope distinct from adjacent THM scope. |
| NO_ACCEPTED_OBSERVATION | DATA_GAP | 檢查未找到「accepted observation」。 | The check found no accepted observation. |
| NO_AFFIRMATIVE_PROJECT_STATEMENT_IN_READ_ISSUER_ORIGINALS | DATA_GAP | 檢查未找到「affirmative 專案 聲明 於 read 發行人 originals」。 | The check found no affirmative project statement in read issuer originals. |
| NO_ANNOUNCEMENT_IN_WINDOW | DATA_GAP | 檢查未找到「公告 於 window」。 | The check found no announcement in window. |
| NO_APPROVED_CENSUS_COMBINED_NDPR_MASS_FORMULA | DATA_GAP | 檢查未找到「已核准 Census combined ndpr 質量 公式」。 | The check found no approved census combined ndpr mass formula. |
| NO_APPROVED_CENSUS_DERIVATION_SELECTION | DATA_GAP | 檢查未找到「已核准 Census 衍生計算 選值」。 | The check found no approved census derivation selection. |
| NO_APPROVED_CENSUS_INDIVIDUAL_OXIDE_MASS_FORMULA | DATA_GAP | 檢查未找到「已核准 Census individual 氧化物 質量 公式」。 | The check found no approved census individual oxide mass formula. |
| NO_APPROVED_CENSUS_MREO_MASS_FORMULA | DATA_GAP | 檢查未找到「已核准 Census MREO 質量 公式」。 | The check found no approved census MREO mass formula. |
| NO_APPROVED_MILESTONE | DATA_GAP | 檢查未找到「已核准 milestone」。 | The check found no approved milestone. |
| NO_APPROVED_R1_SOURCE_BINDING_FOR_THIS_RESOURCE_STATEMENT | DATA_GAP | 檢查未找到「已核准 R1 來源 綁定 用於 this 資源聲明」。 | The check found no approved R1 source binding for this resource statement. |
| NO_APPROVED_SAME_STATEMENT_FORMULA_INPUT_SET | DATA_GAP | 檢查未找到「已核准 相同 聲明 公式 輸入 set」。 | The check found no approved same statement formula input set. |
| NO_APPROVED_SELECTION | DATA_GAP | 檢查未找到「已核准 選值」。 | The check found no approved selection. |
| NO_AUTHORIZED_NATIVE_RESOURCE_USE | DATA_GAP | 檢查未找到「authorized 原件 資源 use」。 | The check found no authorized native resource use. |
| NO_BINARY_EVIDENCE_ROUTE_REPRODUCED | DATA_GAP | 檢查未找到「binary 證據 路徑 reproduced」。 | The check found no binary evidence route reproduced. |
| NO_BOUND_TARGET_FOUND_IN_ORIGINAL_REREAD | DATA_GAP | 檢查未找到「上界或連結 target found 於 原件 reread」。 | The check found no bound target found in original reread. |
| NO_COMPARABLE_REPORTED_R1_HOLDOUT | DATA_GAP | 檢查未找到「comparable 原報 R1 holdout」。 | The check found no comparable reported R1 holdout. |
| NO_COMPLETION_OR_COMMENCEMENT_CLAIM | DATA_GAP | 檢查未找到「completion 或 commencement claim」。 | The check found no completion or commencement claim. |
| NO_COMPOSITION_SELECTION | DATA_GAP | 檢查未找到「組成 選值」。 | The check found no composition selection. |
| NO_CONFIRMED_NATIVE_RESOURCE_GRID | DATA_GAP | 檢查未找到「confirmed 原件 資源 grid」。 | The check found no confirmed native resource grid. |
| NO_CONTEXT_EXACT_TEXT_MAPPING | DATA_GAP | 檢查未找到「context 可精確比對的 text mapping」。 | The check found no context exact text mapping. |
| NO_CURRENT_PROJECT_TITLE_HOLDER_SNAPSHOT | DATA_GAP | 目前無可驗證的政府登記截點可確認此專案的現行礦權持有人。 | There is no verified government snapshot identifying the current title holder for this project. |
| NO_CUTOFF_APPLIED_TO_THE_RESTATED_TOONGI_MINERAL_RESOURCE | DATA_GAP | 檢查未找到「截日或邊界值 applied to the restated toongi 礦產資源」。 | The check found no cutoff applied to the restated toongi mineral resource. |
| NO_DATED_ACTIVITY_IN_SCOPE | DATA_GAP | 檢查未找到「dated activity 於 適用範圍」。 | The check found no dated activity in scope. |
| NO_DEFENSIBLE_A_TO_F_PREDICATE | DATA_GAP | 檢查未找到「defensible a to f predicate」。 | The check found no defensible a to f predicate. |
| NO_DIRECT_VALUE_ROLE_FOR_TARGET_FIELD | DATA_GAP | 檢查未找到「直接 value 角色 用於 target 欄位」。 | The check found no direct value role for target field. |
| NO_ELIGIBLE_EXACT_PROJECT_PDF | DATA_GAP | 檢查未找到「eligible 可精確比對的 專案 PDF」。 | The check found no eligible exact project PDF. |
| NO_ELIGIBLE_MILESTONE_WITNESS | DATA_GAP | 檢查未找到「eligible milestone 見證證據」。 | The check found no eligible milestone witness. |
| NO_ELIGIBLE_VERIFIED_CAPTURE_FOR_PROJECT | DATA_GAP | 檢查未找到「eligible 已驗證 抓取 用於 專案」。 | The check found no eligible verified capture for project. |
| NO_EXACT_BLOB_AT_EITHER_FIXED_REF | DATA_GAP | 檢查未找到「可精確比對的 blob at either fixed ref」。 | The check found no exact blob at either fixed ref. |
| NO_EXACT_DATED_ACTIVITY_BOUND_TO_GILBERTON_REE_SCOPE | DATA_GAP | 檢查未找到「可精確比對的 dated activity 上界或連結 to gilberton REE 適用範圍」。 | The check found no exact dated activity bound to gilberton REE scope. |
| NO_EXACT_DATED_ACTIVITY_BOUND_TO_MUNBINIA_SCOPE | DATA_GAP | 檢查未找到「可精確比對的 dated activity 上界或連結 to munbinia 適用範圍」。 | The check found no exact dated activity bound to munbinia scope. |
| NO_EXACT_GOVERNED_VALUE_ASSESSMENT | DATA_GAP | 檢查未找到「可精確比對的 已依規則治理 value assessment」。 | The check found no exact governed value assessment. |
| NO_EXACT_NATIVE_ANNUAL_RATE_OR_PRODUCT_ROLE_SURVIVED_BINDING | DATA_GAP | 檢查未找到「可精確比對的 原件 annual 速率 或 產品 角色 survived 綁定」。 | The check found no exact native annual rate or product role survived binding. |
| NO_EXACT_OFFICIAL_ISSUER_INDEX | DATA_GAP | 檢查未找到「可精確比對的 官方 發行人 索引」。 | The check found no exact official issuer index. |
| NO_EXACT_RECENT_PROJECT_ISSUER_ANNOUNCEMENT | DATA_GAP | 檢查未找到「可精確比對的 recent 專案 發行人 公告」。 | The check found no exact recent project issuer announcement. |
| NO_EXACT_RELEASE_SELECTION_FOR_THIS_ROUTE | DATA_GAP | 檢查未找到「可精確比對的 release 選值 用於 this 路徑」。 | The check found no exact release selection for this route. |
| NO_EXACT_SOURCE_BYTES_AFTER_RECORDED_ROUTES | DATA_GAP | 檢查未找到「精確原件 bytes after recorded routes」。 | The check found no exact source bytes after recorded routes. |
| NO_EXACT_TREO_MEMBER_SET_AND_SPLIT_NAMED_RESOURCE_ROW | DATA_GAP | 檢查未找到「可精確比對的 treo 組成 set 與 split named 資源 資料列」。 | The check found no exact TREO member set and split named resource row. |
| NO_EXACT_V3_PROJECT_SOURCE_ASSOCIATION | DATA_GAP | 檢查未找到「可精確比對的 v3 專案 來源 association」。 | The check found no exact V3 project source association. |
| NO_EXCHANGE_CODE_LEAD | DATA_GAP | 檢查未找到「交易所 code lead」。 | The check found no exchange code lead. |
| NO_EXHAUSTIVE_RELEVANCE_OR_ADMISSION_LABELS_FOR_SEARCH_RESULTS | DATA_GAP | 檢查未找到「exhaustive relevance 或 admission labels 用於 search results」。 | The check found no exhaustive relevance or admission labels for search results. |
| NO_FORMAL_REGISTRY_FOR_THIS_OXIDE_USE | DATA_GAP | 檢查未找到「formal 登錄 用於 this 氧化物 use」。 | The check found no formal registry for this oxide use. |
| NO_GOVERNED_MINE_OR_DEPOSIT_SITE_BINDING | DATA_GAP | 檢查未找到「已依規則治理 mine 或 礦床 site 綁定」。 | The check found no governed mine or deposit site binding. |
| NO_GOVERNED_REQUESTED_PROJECT_STUDY_AND_MATERIAL_SCENARIO | DATA_GAP | 檢查未找到「已依規則治理 requested 專案 study 與 物料 情境」。 | The check found no governed requested project study and material scenario. |
| NO_GOVERNED_VALUES_FOR_SOURCE_TO_CENSUS_COMPARISON | DATA_GAP | 檢查未找到「已依規則治理 values 用於 來源 to Census comparison」。 | The check found no governed values for source to census comparison. |
| NO_INDEPENDENTLY_BOUND_DATED_COMPLETED_OR_COMMENCED_MILESTONE | DATA_GAP | 檢查未找到「independently 上界或連結 dated completed 或 commenced milestone」。 | The check found no independently bound dated completed or commenced milestone. |
| NO_INDEPENDENTLY_COMPLETE_PURPOSE_STATEMENT_FROM_ENUMERATED_SOURCE_ROUTES | DATA_GAP | 檢查未找到「independently 完整 用途 聲明 from enumerated 來源 routes」。 | The check found no independently complete purpose statement from enumerated source routes. |
| NO_INDEPENDENT_FORMAL_POSITIVES | DATA_GAP | 檢查未找到「independent formal positives」。 | The check found no independent formal positives. |
| NO_INDEPENDENT_SAME_SCOPE_TENEMENT_AND_OPERATOR_WITNESSES | DATA_GAP | 檢查未找到「independent 相同 適用範圍 礦權 與 營運商 見證證據」。 | The check found no independent same scope tenement and operator witnesses. |
| NO_INDEX_RECORD | DATA_GAP | 檢查未找到「索引 record」。 | The check found no index record. |
| NO_IN_WINDOW_TOPICAL_ISSUER_DOCUMENT_DISCOVERED | DATA_GAP | 檢查未找到「於 window topical 發行人 文件 discovered」。 | The check found no in window topical issuer document discovered. |
| NO_LINKED_ESTIMATE_EFFECTIVE_DATE | DATA_GAP | 檢查未找到「linked 估算有效日期」。 | The check found no linked estimate effective date. |
| NO_LINKED_NATIVE_QUALIFIER | DATA_GAP | 檢查未找到「linked 原件 qualifier」。 | The check found no linked native qualifier. |
| NO_LINKED_RESOURCE_CUTOFF | DATA_GAP | 檢查未找到「linked 資源邊界品位」。 | The check found no linked resource cutoff. |
| NO_MATCHING_CAPTURED_EDITION | DATA_GAP | 檢查未找到「matching captured 版次」。 | The check found no matching captured edition. |
| NO_MATCHING_COMPARABLE_CRITERION_LINEAGE | DATA_GAP | 檢查未找到「matching comparable criterion lineage」。 | The check found no matching comparable criterion lineage. |
| NO_MATCHING_ORIGINAL_OPERAND | DATA_GAP | 檢查未找到「matching 原件 operand」。 | The check found no matching original operand. |
| NO_MATCHING_SOURCE_VERIFIED_DISPLAY_FACT | DATA_GAP | 檢查未找到「matching 來源 已驗證 display fact」。 | The check found no matching source verified display fact. |
| NO_NATIVE_TEXT_ON_REQUESTED_PAGE | DATA_GAP | 檢查未找到「原件 text on requested 頁面」。 | The check found no native text on requested page. |
| NO_NEW_EVIDENCE_QUALIFIED_FORMAL_KEYS | DATA_GAP | 檢查未找到「new 證據 qualified formal keys」。 | The check found no new evidence qualified formal keys. |
| NO_ORIGINAL_BOUND_TO_THIS_INDEPENDENT_PURPOSE_RESULT | DATA_GAP | 檢查未找到「原件 上界或連結 to this independent 用途 result」。 | The check found no original bound to this independent purpose result. |
| NO_PANEL_HAS_SUFFICIENT_COMPARABLE_PROJECTS | DATA_GAP | 檢查未找到「panel has sufficient comparable projects」。 | The check found no panel has sufficient comparable projects. |
| NO_PHYSICAL_PAGE_HINTS | DATA_GAP | 檢查未找到「physical 頁面 hints」。 | The check found no physical page hints. |
| NO_QUALIFIED_TEXT_ASSERTION_TO_COMPARE | DATA_GAP | 檢查未找到「qualified text assertion to compare」。 | The check found no qualified text assertion to compare. |
| NO_QUALIFYING_FIELD_ACTIVITY | DATA_GAP | 檢查未找到「qualifying 欄位 activity」。 | The check found no qualifying field activity. |
| NO_REGISTERED_ASX_ISSUER_INDEX | DATA_GAP | 檢查未找到「registered ASX 發行人 索引」。 | The check found no registered ASX issuer index. |
| NO_REGISTERED_ASX_TICKER_OR_EXACT_EXCHANGE_STATUS_AT_CUTOFF | DATA_GAP | 檢查未找到「registered ASX 交易代號 或 可精確比對的 交易所 狀態 at 截日或邊界值」。 | The check found no registered ASX ticker or exact exchange status at cutoff. |
| NO_REGISTERED_FORMULA_FOR_FIELD | DATA_GAP | 檢查未找到「registered 公式 用於 欄位」。 | The check found no registered formula for field. |
| NO_REPORTED_NUMERIC_VALUE | DATA_GAP | 檢查未找到「原報 numeric value」。 | The check found no reported numeric value. |
| NO_RESOURCE_TABLE_LEAD_IN_CURRENT_ORIGINALS | DATA_GAP | 檢查未找到「資源 表格 lead 於 現行 originals」。 | The check found no resource table lead in current originals. |
| NO_RETRIEVABLE_ORIGINAL_LOCATOR_IN_REVIEWED_INDEXES | DATA_GAP | 檢查未找到「retrievable 原件 定位 於 已審查 indexes」。 | The check found no retrievable original locator in reviewed indexes. |
| NO_SAME_EDITION_PUBLIC_EVIDENCE | DATA_GAP | 檢查未找到「相同 版次 public 證據」。 | The check found no same edition public evidence. |
| NO_SCOPED_CLAIM_IN_NATIVE_VIEW_SEARCH | DATA_GAP | 檢查未找到「有明確範圍的 claim 於 原件 view search」。 | The check found no scoped claim in native view search. |
| NO_SCOPED_NATIVE_ASSERTION_LOCATED_BY_REREAD | DATA_GAP | 檢查未找到「有明確範圍的 原件 assertion located 經由 reread」。 | The check found no scoped native assertion located by reread. |
| NO_SCOPED_SAME_ROW_TOTAL_TREO_AND_HM_FRACTION | DATA_GAP | 檢查未找到「有明確範圍的 相同 資料列 合計 TREO 與 hm fraction」。 | The check found no scoped same row total TREO and hm fraction. |
| NO_SELECTED_MATCHED_MINERAL_RESOURCE_STATEMENT | DATA_GAP | 檢查未找到「selected matched 礦產資源 聲明」。 | The check found no selected matched mineral resource statement. |
| NO_SELECTED_MRE | DATA_GAP | 檢查未找到「selected MRE」。 | The check found no selected MRE. |
| NO_SELECTED_SAME_STATEMENT_FORMULA_OPERANDS_OR_EXACT_WHOLE_ORE_DENOMINATOR | DATA_GAP | 檢查未找到「selected 相同 聲明 公式 operands 或 可精確比對的 全礦 分母」。 | The check found no selected same statement formula operands or exact whole ore denominator. |
| NO_SUPPORTED_NATIVE_STRUCTURE_VIEW | DATA_GAP | 檢查未找到「supported 原件 structure view」。 | The check found no supported native structure view. |
| NO_UNIQUE_CONFIRMED_DEPOSIT_TYPE | DATA_GAP | 檢查未找到「unique confirmed 礦床 型別」。 | The check found no unique confirmed deposit type. |
| NO_UNIQUE_DATED_COMPLETION | DATA_GAP | 檢查未找到「unique dated completion」。 | The check found no unique dated completion. |
| NO_USABLE_ARCHIVED_MARKER | DATA_GAP | 檢查未找到「usable archived 標記」。 | The check found no usable archived marker. |
| NO_VALIDATED_A1_ATTRIBUTE | DATA_GAP | 檢查未找到「validated a1 屬性」。 | The check found no validated A1 attribute. |
| NO_VALIDATED_ACTIVE_ROUTE_FOR_FROZEN_ORIGINAL | DATA_GAP | 檢查未找到「validated active 路徑 用於 凍結 原件」。 | The check found no validated active route for frozen original. |
| NO_VERIFIED_INDEPENDENT_REMOTE_FAILURE_DOMAIN | DATA_GAP | 檢查未找到「已驗證 independent remote failure domain」。 | The check found no verified independent remote failure domain. |
| NO_VERIFIED_ISSUER_LISTING_ATTRIBUTE | DATA_GAP | 檢查未找到「已驗證 發行人 上市狀態 屬性」。 | The check found no verified issuer listing attribute. |
| NO_VERIFIED_MINE_OR_DEPOSIT_POINT | DATA_GAP | 檢查未找到「已驗證 mine 或 礦床 點位」。 | The check found no verified mine or deposit point. |
| NO_VERIFIED_PROJECT_TENEMENT_LIST | DATA_GAP | 檢查未找到「已驗證 專案 礦權 list」。 | The check found no verified project tenement list. |
| NO_VERIFIED_REPRESENTATIVE_ORIGIN | DATA_GAP | 檢查未找到「已驗證 representative origin」。 | The check found no verified representative origin. |
| NO_VERSIONED_EXACT_GOVERNMENT_PROJECT_TITLE_LINK | DATA_GAP | 檢查未找到「versioned 可精確比對的 政府 專案 title 連結」。 | The check found no versioned exact government project title link. |
| NT_REPORT_MAP_AND_PARTIAL_RELINQUISHMENT_WITHOUT_GOVERNED_MINE_OR_DEPOSIT_POINT | DATA_GAP | 證據缺口：NT 報告 map 與 partial relinquishment without 已依規則治理 mine 或 礦床 點位。 | Evidence gap: NT report map and partial relinquishment without governed mine or deposit point. |
| O0 | RULE_LIMIT | 固定驗收關卡 O0。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate O0. Its checks and result are listed in the corresponding receipt. |
| O1 | RULE_LIMIT | 固定驗收關卡 O1。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate O1. Its checks and result are listed in the corresponding receipt. |
| O2 | RULE_LIMIT | 固定驗收關卡 O2。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate O2. Its checks and result are listed in the corresponding receipt. |
| O2_HISTORICAL | RULE_LIMIT | 研究規則判定：o2 歷史。 | O2 historical. |
| O3 | RULE_LIMIT | 固定驗收關卡 O3。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate O3. Its checks and result are listed in the corresponding receipt. |
| O4 | RULE_LIMIT | 固定驗收關卡 O4。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate O4. Its checks and result are listed in the corresponding receipt. |
| OCR_CANDIDATE_MISSING | ENGINEERING | 檢查找不到「OCR 候選資料」。 | The check could not find OCR candidate. |
| OCR_FALLBACK_NOT_A_NATIVE_TYPED_ASSERTION | ENGINEERING | 管線或驗證檢查：OCR fallback 未 a 原件 typed assertion。 | Pipeline or verification check: OCR fallback not a native typed assertion. |
| OCR_RUNTIME_OR_MODEL_UNAVAILABLE | ENGINEERING | 檢查無法取得「OCR runtime 或 model」。 | The check could not obtain OCR runtime or model. |
| OCR_TEXT_EMPTY | ENGINEERING | 管線或驗證檢查：OCR text empty。 | Pipeline or verification check: OCR text empty. |
| OCR_UNAVAILABLE | ENGINEERING | 檢查無法取得「OCR」。 | The check could not obtain OCR. |
| OFFICIAL_ANNOUNCEMENT_REPLAY_BLOCKED | ENGINEERING | 管線或驗證檢查：官方 公告 重播 blocked。 | Pipeline or verification check: official announcement replay blocked. |
| OFFICIAL_ARCHIVE_EXPLICIT_COMPANY_CODE_CHANGE | RULE_LIMIT | 研究規則判定：官方 archive explicit company code change。 | Official archive explicit company code change. |
| OFFICIAL_ARCHIVE_EXPLICIT_ISSUER_CODE_NOT_INDEXED | DATA_GAP | 證據缺口：官方 archive explicit 發行人 code 未 indexed。 | Evidence gap: official archive explicit issuer code not indexed. |
| OFFICIAL_ARCHIVE_EXPLICIT_NO_ANNOUNCEMENTS_IN_REQUESTED_CALENDAR_SLICE | DATA_GAP | 證據缺口：官方 archive explicit 無 announcements 於 requested calendar slice。 | Evidence gap: official archive explicit no announcements in requested calendar slice. |
| OFFICIAL_ARCHIVE_INDEX_DOES_NOT_RECOGNIZE_REQUESTED_CODE | RULE_LIMIT | 研究規則判定：官方 archive 索引 does 未 recognize requested code。 | Official archive index does not recognize requested code. |
| OFFICIAL_DATED_MRE_AND_ASSAY_NO_APPROVED_DEVELOPMENT_MILESTONE | DATA_GAP | 證據缺口：官方 dated MRE 與 化驗 無 已核准 development milestone。 | Evidence gap: official dated MRE and assay no approved development milestone. |
| OFFICIAL_DEPOSIT_POINT | RULE_LIMIT | 研究規則判定：官方 礦床 點位。 | Official deposit point. |
| OFFICIAL_GEOCHEMICAL_EXPLORATION_RESULTS_ONLY | RULE_LIMIT | 研究規則判定：官方 geochemical 探勘 results only。 | Official geochemical exploration results only. |
| OFFICIAL_INDEX_REQUEST_LIMIT_EXCLUDES_REQUIRED_PERIOD | RULE_LIMIT | 研究規則判定：官方 索引 request limit excludes required period。 | Official index request limit excludes required period. |
| OFFICIAL_ISSUER_INDEX_WITNESS_UNAVAILABLE | DATA_GAP | 檢查無法取得「官方 發行人 索引 見證證據」。 | The check could not obtain official issuer index witness. |
| OFFICIAL_LAYER_OR_PROJECT_DISCOVERY_SCOPE_MISMATCH | RULE_LIMIT | 證據與預期的「官方 layer 或 專案 discovery 適用範圍」不相符。 | The evidence does not match the expected official layer or project discovery scope. |
| OFFICIAL_SCOPE_POINT | RULE_LIMIT | 研究規則判定：官方 適用範圍 點位。 | Official scope point. |
| OFFICIAL_SOURCE_OR_FEATURE_UNAVAILABLE | DATA_GAP | 檢查無法取得「官方 來源 或 地理資料項目」。 | The check could not obtain official source or feature. |
| ONLY_ONE_OF_SIX_ISSUER_DISCLOSED_TITLES_PRESENT_IN_EXACT_2025_LAYER | RULE_LIMIT | 研究規則判定：only one 的 six 發行人 disclosed titles present 於 可精確比對的 2025 layer。 | Only one of six issuer disclosed titles present in exact 2025 layer. |
| OPERATOR_AND_TENURE_LEADS_DO_NOT_BIND_SAME_LEGAL_ENTITY | RULE_LIMIT | 研究規則判定：營運商 與 tenure leads do 未 bind 相同 legal entity。 | Operator and tenure leads do not bind same legal entity. |
| OPERATOR_IS_DECLARED_BY_ANOTHER_ISSUER | RULE_LIMIT | 研究規則判定：營運商 is declared 經由 another 發行人。 | Operator is declared by another issuer. |
| OPERATOR_LEAD_PREDATES_WINDOW | RULE_LIMIT | 研究規則判定：營運商 lead predates window。 | Operator lead predates window. |
| ORE_DENOMINATOR_MUST_BE_ABSOLUTE_RESOURCE_MASS | RULE_LIMIT | 研究規則判定：礦石 分母 must be absolute 資源 質量。 | Ore denominator must be absolute resource mass. |
| ORE_GRADE_AND_OPTIONAL_REPORTED_MASS_REQUIRED | RULE_LIMIT | 此用途需要「礦石 品位 與 optional 原報 質量」。 | This use requires ore grade and optional reported mass. |
| ORIGINAL | RULE_LIMIT | 核對確切版次的原始位元組與證據定位。 | Checks the source bytes and the evidence locator in the exact edition. |
| ORIGINAL_ANNUAL_RATE_HAS_DIFFERENT_MATERIAL_OR_CHEMISTRY | RULE_LIMIT | 研究規則判定：原件 annual 速率 has different 物料 或 化學。 | Original annual rate has different material or chemistry. |
| ORIGINAL_ANNUAL_RATE_MATCHES_CENSUS_DISPLAY_ROLE | RULE_LIMIT | 研究規則判定：原件 annual 速率 matches Census display 角色。 | Original annual rate matches census display role. |
| ORIGINAL_BOUND_AND_VALIDATED_UNDER_EXISTING_ATTRIBUTE_POLICY | RULE_LIMIT | 研究規則判定：原件 上界或連結 與 validated under existing 屬性 規則。 | Original bound and validated under existing attribute policy. |
| ORIGINAL_BYTES_REHASHED_AND_NATIVE_VIEW_READ | RULE_LIMIT | 研究規則判定：原件 bytes rehashed 與 原件 view read。 | Original bytes rehashed and native view read. |
| ORIGINAL_CAS_BYTES_MISSING | ACCESS_BLOCK | 檢查找不到「原件 CAS bytes」。 | The check could not find original CAS bytes. |
| ORIGINAL_CAS_PDF_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「原件 CAS PDF」。 | The check could not obtain original CAS PDF. |
| ORIGINAL_EFFECTIVE_DATE_NOT_STATED_IN_KENNEDY_MAIDEN_EDITION | DATA_GAP | 證據缺口：原件 有效日期 未 stated 於 kennedy maiden 版次。 | Evidence gap: original effective date not stated in kennedy maiden edition. |
| ORIGINAL_ESTIMATE_AND_FULL_REPORTED_CHEMICAL_BASIS_UNBOUND | DATA_GAP | 證據尚未確立「原件 estimate 與 full 原報 化學基準」的對應關係。 | The evidence does not establish a link to original estimate and full reported chemical basis. |
| ORIGINAL_ESTIMATE_EFFECTIVE_DATE_AND_DRY_WHOLE_ORE_BASIS_UNBOUND | DATA_GAP | 證據尚未確立「原件 估算有效日期 與 dry 全礦 基準」的對應關係。 | The evidence does not establish a link to original estimate effective date and dry whole ore basis. |
| ORIGINAL_EVIDENCE_NOT_BOUND | RULE_LIMIT | 證據已辨識並連結「原件 證據 未」。 | The evidence identifies and links original evidence not. |
| ORIGINAL_FORECAST_DISPLAY_ONLY | RULE_LIMIT | 研究規則判定：原件 預測 display only。 | Original forecast display only. |
| ORIGINAL_HEADER_AND_UNIT_FOR_CENSUS_FIELD | RULE_LIMIT | 研究規則判定：原件 表頭 與 單位 用於 Census 欄位。 | Original header and unit for census field. |
| ORIGINAL_HEADER_UNIT_AND_ROW_BOUND | RULE_LIMIT | 證據已辨識並連結「原件 表頭 單位 與 資料列」。 | The evidence identifies and links original header unit and row. |
| ORIGINAL_IDENTIFIED_BY_INDEPENDENT_NATIVE_EVIDENCE | RULE_LIMIT | 研究規則判定：原件 identified 經由 independent 原件 證據。 | Original identified by independent native evidence. |
| ORIGINAL_INFERRED_TOTAL_LOCATED_NO_TYPED_BASELINE_OBSERVATION | DATA_GAP | 證據缺口：原件 inferred 合計 located 無 typed 基準 observation。 | Evidence gap: original inferred total located no typed baseline observation. |
| ORIGINAL_JORC_RESOURCE_DRY_IN_SITU_TONNAGE_AND_GRADES | RULE_LIMIT | 研究規則判定：原件 JORC 資源 dry 於 situ 噸位 與 grades。 | Original JORC resource dry in situ tonnage and grades. |
| ORIGINAL_LINE_UNAVAILABLE | DATA_GAP | 檢查無法取得「原件 行」。 | The check could not obtain original line. |
| ORIGINAL_PDF_SHA_MISMATCH | RULE_LIMIT | 證據與預期的「原件 PDF SHA」不相符。 | The evidence does not match the expected original PDF SHA. |
| ORIGINAL_PUBLICATION_DAY_IS_KNOWN_BUT_EXACT_ESTIMATE_EFFECTIVE_DAY_NOT_DECLARED | DATA_GAP | 證據缺口：原件 公開日 is known but 可精確比對的 estimate effective 日 未 declared。 | Evidence gap: original publication day is known but exact estimate effective day not declared. |
| ORIGINAL_QUOTE_REQUIRES_TYPED_ATTRIBUTE_ASSERTION | RULE_LIMIT | 研究規則判定：原件引文 requires typed 屬性 assertion。 | Original quote requires typed attribute assertion. |
| ORIGINAL_RESOURCE_ESTIMATE_CAPTION_MONTH | RULE_LIMIT | 研究規則判定：原件 資源 estimate caption month。 | Original resource estimate caption month. |
| ORIGINAL_RESOURCE_ESTIMATE_DATE_IN_SCOPE | RULE_LIMIT | 研究規則判定：原件 資源 估算日期 於 適用範圍。 | Original resource estimate date in scope. |
| ORIGINAL_SHA_AND_LOCATOR | RULE_LIMIT | 研究規則判定：原件 SHA 與 定位。 | Original SHA and locator. |
| ORIGINAL_STATEMENT_QUALIFIER_DISPLAY_ONLY | RULE_LIMIT | 研究規則判定：原件 聲明 qualifier display only。 | Original statement qualifier display only. |
| ORIGINAL_STUDY_PRODUCT_ROLE | RULE_LIMIT | 研究規則判定：原件 study 產品 角色。 | Original study product role. |
| ORIGINAL_TABLE_VALUE_NAMED_SCOPE_DISPLAY_ONLY | RULE_LIMIT | 研究規則判定：原件 表格 value named 適用範圍 display only。 | Original table value named scope display only. |
| ORIGINAL_TABLE_VALUE_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「原件 表格 value 適用範圍」的對應關係。 | The evidence does not establish a link to original table value scope. |
| ORIGINAL_TOKEN_HINT_MISSING | DATA_GAP | 檢查找不到「原件 原文數字或詞 hint」。 | The check could not find original token hint. |
| ORIGINAL_TOKEN_ROUNDING_INTERVAL | RULE_LIMIT | 研究規則判定：原件 原文數字或詞 捨入區間。 | Original token rounding interval. |
| ORIGINAL_UNIT_HINT_MISSING | DATA_GAP | 檢查找不到「原件 單位 hint」。 | The check could not find original unit hint. |
| ORIGINAL_WORDING_DOES_NOT_ASSERT_APPROVED_DEPOSIT_TYPE | RULE_LIMIT | 研究規則判定：原件 wording does 未 assert 已核准 礦床 型別。 | Original wording does not assert approved deposit type. |
| OTHER_COMMODITY_OR_PROJECT_STUDY_NOT_TRANSFERABLE | RULE_LIMIT | 研究規則判定：other commodity 或 專案 study 未 transferable。 | Other commodity or project study not transferable. |
| OTHER_PROJECT_DFS_NOT_TRANSFERABLE | RULE_LIMIT | 研究規則判定：other 專案 DFS 未 transferable。 | Other project DFS not transferable. |
| OTHER_PROJECT_RESOURCE_OR_CONSTRUCTION_AND_INDEX_UNAVAILABLE | DATA_GAP | 檢查無法取得「other 專案 資源 或 construction 與 索引」。 | The check could not obtain other project resource or construction and index. |
| OWNERSHIP_REFERENCE_DOES_NOT_ESTABLISH_CURRENT_DEVELOPER | RULE_LIMIT | 研究規則判定：ownership reference does 未 establish 現行 開發商。 | Ownership reference does not establish current developer. |
| OXIDE_COMPANION_RESOURCE_TONNAGE_MISMATCH | RULE_LIMIT | 證據與預期的「氧化物 伴隨 資源 噸位」不相符。 | The evidence does not match the expected oxide companion resource tonnage. |
| OXIDE_COMPANION_TABLE_UNBOUND | DATA_GAP | 證據尚未確立「氧化物 伴隨 表格」的對應關係。 | The evidence does not establish a link to oxide companion table. |
| OXIDE_MEMBER_UNDEFINED | RULE_LIMIT | 研究規則判定：氧化物 成員 undefined。 | Oxide member undefined. |
| OXIDE_PPM_COLUMNS_UNBOUND | DATA_GAP | 證據尚未確立「氧化物 PPM 欄位」的對應關係。 | The evidence does not establish a link to oxide PPM columns. |
| OXIDE_RESOURCE_CLASSIFICATIONS_UNBOUND | DATA_GAP | 證據尚未確立「氧化物 資源 classifications」的對應關係。 | The evidence does not establish a link to oxide resource classifications. |
| OXIDE_SCOPE_DATE_OR_CUTOFF_MISMATCH | RULE_LIMIT | 證據與預期的「氧化物 適用範圍 日期 或 截日或邊界值」不相符。 | The evidence does not match the expected oxide scope date or cutoff. |
| OXIDE_TABLE_PAGE_UNAVAILABLE | DATA_GAP | 檢查無法取得「氧化物 表格 頁面」。 | The check could not obtain oxide table page. |
| OXIDE_TOTAL_HAS_UNREPORTED_COMPONENT | RULE_LIMIT | 研究規則判定：氧化物 合計 has unreported component。 | Oxide total has unreported component. |
| OXIDE_TOTAL_ROW_UNBOUND | DATA_GAP | 證據尚未確立「氧化物 合計 資料列」的對應關係。 | The evidence does not establish a link to oxide total row. |
| OXIDE_TOTAL_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「氧化物 合計 適用範圍」的對應關係。 | The evidence does not establish a link to oxide total scope. |
| PARTIAL_DISCLOSURE | DATA_GAP | 現有揭露缺少產生此值所需的一項或多項輸入。 | The available disclosure lacks one or more inputs required for this value. |
| PASS | RULE_LIMIT | 證據或執行結果已通過所列驗證。 | The evidence or run passed the stated validation. |
| PDF_BLOCK_LOCATOR_SCHEMA_CHANGED | ENGINEERING | 管線或驗證檢查：PDF block 定位 schema changed。 | Pipeline or verification check: PDF block locator schema changed. |
| PDF_PARSER_UNAVAILABLE | ENGINEERING | 檢查無法取得「PDF parser」。 | The check could not obtain PDF parser. |
| PDF_SIGNATURE_MISSING | DATA_GAP | 檢查找不到「PDF signature」。 | The check could not find PDF signature. |
| PDF_TEXT_UNAVAILABLE | DATA_GAP | 檢查無法取得「PDF text」。 | The check could not obtain PDF text. |
| PFS_IN_PROGRESS_OTHER_PROJECT_COMPLETIONS_NOT_TRANSFERABLE | RULE_LIMIT | 研究規則判定：PFS 於 progress other 專案 completions 未 transferable。 | PFS in progress other project completions not transferable. |
| PHASED_OR_CONDITIONAL_MILESTONE | RULE_LIMIT | 研究規則判定：phased 或 conditional milestone。 | Phased or conditional milestone. |
| PHOSPHATE_FILTER_MUST_NOT_ATTACH_TO_TREO_ZONE | RULE_LIMIT | 研究規則判定：phosphate filter must 未 attach to TREO zone。 | Phosphate filter must not attach to TREO zone. |
| PHYSICAL_PAGE_MISSING | DATA_GAP | 檢查找不到「physical 頁面」。 | The check could not find physical page. |
| PHYSICAL_PAGE_UNAVAILABLE | DATA_GAP | 檢查無法取得「physical 頁面」。 | The check could not obtain physical page. |
| PILOT_OR_LAB_ACTIVITY_NOT_PROJECT_START | RULE_LIMIT | 研究規則判定：pilot 或 lab activity 未 專案 start。 | Pilot or lab activity not project start. |
| PINNED_NATIVE_ROW_DIFFERS_FROM_ORIGINAL | RULE_LIMIT | 研究規則判定：pinned 原件 資料列 differs from 原件。 | Pinned native row differs from original. |
| PINNED_NATIVE_TOKEN_DIFFERS_FROM_ORIGINAL | RULE_LIMIT | 研究規則判定：pinned 原件 原文數字或詞 differs from 原件。 | Pinned native token differs from original. |
| PINNED_V2_INPUTS_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「pinned v2 輸入」。 | The run has not verified pinned V2 inputs. |
| POSITIONED_ORIGINAL_OPERAND_NOT_FORMALLY_SELECTED | RULE_LIMIT | 研究規則判定：positioned 原件 operand 未 formally selected。 | Positioned original operand not formally selected. |
| POSITIONED_TABLE_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「positioned 表格 適用範圍」的對應關係。 | The evidence does not establish a link to positioned table scope. |
| POSITIONED_TABLE_UNITS_UNBOUND | DATA_GAP | 證據尚未確立「positioned 表格 單位」的對應關係。 | The evidence does not establish a link to positioned table units. |
| POSITIONED_TOTAL_ROW_UNBOUND | DATA_GAP | 證據尚未確立「positioned 合計 資料列」的對應關係。 | The evidence does not establish a link to positioned total row. |
| POSITIVE_ORE_MASS_AND_TREO_REQUIRED | RULE_LIMIT | 此用途需要「positive 礦石 質量 與 TREO」。 | This use requires positive ore mass and TREO. |
| POSITIVE_RESOURCE_MASS_AND_GRADE_REQUIRED | RULE_LIMIT | 此用途需要「positive 資源 質量 與 品位」。 | This use requires positive resource mass and grade. |
| POST_CUTOFF_EXCHANGE_DIRECTORY_MATCH_PRIOR_SCOPED_STATUS_NEEDS_PROOF | DATA_GAP | 證據缺口：post 截日或邊界值 交易所名錄 match prior 有明確範圍的 狀態 needs 證據。 | Evidence gap: post cutoff exchange directory match prior scoped status needs proof. |
| PPM_NARRATIVE_QUANTITIES_UNBOUND | DATA_GAP | 證據尚未確立「PPM narrative quantities」的對應關係。 | The evidence does not establish a link to PPM narrative quantities. |
| PPM_RESOURCE_TOTAL_ROW_UNBOUND | DATA_GAP | 證據尚未確立「PPM 資源 合計 資料列」的對應關係。 | The evidence does not establish a link to PPM resource total row. |
| PPM_TABLE_CAPTION_UNBOUND | DATA_GAP | 證據尚未確立「PPM 表格 caption」的對應關係。 | The evidence does not establish a link to PPM table caption. |
| PPM_TABLE_HEADER_UNBOUND | DATA_GAP | 證據尚未確立「PPM 表格 表頭」的對應關係。 | The evidence does not establish a link to PPM table header. |
| PRECISION | RULE_LIMIT | 驗證原報精度及捨入區間。 | Checks the printed precision and its rounding interval. |
| PREDICTED_PRODUCT_REQUIRES_EXPLICIT_STUDY_SCENARIO | RULE_LIMIT | 研究規則判定：predicted 產品 requires explicit study 情境。 | Predicted product requires explicit study scenario. |
| PRESENT | RULE_LIMIT | 研究規則判定：present。 | Present. |
| PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING | DATA_GAP | 檢查找不到「pre 截日或邊界值 public 證據」。 | The check could not find pre cutoff public evidence. |
| PRIMARY_REPORTED_CUTOFF_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「主要 原報 截日或邊界值 適用範圍」的對應關係。 | The evidence does not establish a link to primary reported cutoff scope. |
| PRINTED_ADMISSIBLE_RESOURCE_TOTAL_CATEGORY | RULE_LIMIT | 研究規則判定：printed admissible 資源 合計 分類。 | Printed admissible resource total category. |
| PRINTED_CE2O3_CONFLICTS_WITH_DECLARED_LREO_CEO2 | RULE_LIMIT | 研究規則判定：printed ce2o3 conflicts 含 declared lreo CEO2。 | Printed CE2O3 conflicts with declared lreo CEO2. |
| PRINTED_CE2O3_REQUIRES_EXACT_SPECIES_RECONCILIATION | RULE_LIMIT | 研究規則判定：printed ce2o3 requires 可精確比對的 物種 調和檢核。 | Printed CE2O3 requires exact species reconciliation. |
| PRINTED_CERIUM_SPECIES_CONFLICTS_WITH_TREO_DEFINITION | RULE_LIMIT | 研究規則判定：printed 鈰 物種 conflicts 含 TREO 定義。 | Printed cerium species conflicts with TREO definition. |
| PRINTED_CE_SPECIES_AND_HEADLINE_PRECISION_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「printed CE 物種 與 headline 精度」。 | Conflicting evidence prevents a unique result for printed CE species and headline precision. |
| PRINTED_INDICATED_INFERRED_TOTAL | RULE_LIMIT | 研究規則判定：printed indicated inferred 合計。 | Printed indicated inferred total. |
| PRINTED_MEASURED_INDICATED_INFERRED_TOTAL | RULE_LIMIT | 研究規則判定：printed measured indicated inferred 合計。 | Printed measured indicated inferred total. |
| PRINTED_OXIDE_SUM_OUTSIDE_TREO_PRECISION | RULE_LIMIT | 研究規則判定：printed 氧化物 加總 outside TREO 精度。 | Printed oxide sum outside TREO precision. |
| PRINTED_PRECISION_NATIVE_QUANTITY_UNBOUND | DATA_GAP | 證據尚未確立「原報精度 原件 量」的對應關係。 | The evidence does not establish a link to printed precision native quantity. |
| PRINTED_PRECISION_NATIVE_STATEMENT_CONTEXT_UNBOUND | DATA_GAP | 證據尚未確立「原報精度 原件 聲明 context」的對應關係。 | The evidence does not establish a link to printed precision native statement context. |
| PRINTED_PRECISION_ORIGINAL_LOCATION_UNBOUND | DATA_GAP | 證據尚未確立「原報精度 原件 位置」的對應關係。 | The evidence does not establish a link to printed precision original location. |
| PRINTED_PRECISION_UNBOUND | DATA_GAP | 證據尚未確立「原報精度」的對應關係。 | The evidence does not establish a link to printed precision. |
| PRINTED_RESOURCE_TOTAL_NOT_FOUND | RULE_LIMIT | 研究規則判定：printed 資源 合計 未 found。 | Printed resource total not found. |
| PRIOR_PROJECTION_ABSENT_AFTER_CURRENT_REPLAY | ENGINEERING | 管線或驗證檢查：prior 投影 absent after 現行 重播。 | Pipeline or verification check: prior projection absent after current replay. |
| PRIVATE_LISTING_STATUS_NOT_ATTESTED_AT_CUTOFF | DATA_GAP | 證據缺口：private 上市狀態 狀態 未 attested at 截日或邊界值。 | Evidence gap: private listing status not attested at cutoff. |
| PRODUCTION_ROLE_AND_SCENARIO_MISMATCH | RULE_LIMIT | 證據與預期的「產量 角色 與 情境」不相符。 | The evidence does not match the expected production role and scenario. |
| PRODUCT_MATERIAL_AND_OUTPUT_ROLE_NOT_SOURCE_BOUND | RULE_LIMIT | 證據已辨識並連結「產品 物料 與 output 角色 未 來源」。 | The evidence identifies and links product material and output role not source. |
| PRODUCT_REFERENCE_REQUIRES_TYPED_STUDY_SCENARIO_OR_ACTUAL_OUTPUT | RULE_LIMIT | 研究規則判定：產品 reference requires typed study 情境 或 actual output。 | Product reference requires typed study scenario or actual output. |
| PROJECT_INTEREST_REPORTED_BUT_NARRABURRA_TITLE_ID_AND_CUTOFF_TRANSFER_HISTORY_NOT_ATTESTED | DATA_GAP | 來源未證明「專案 interest 原報 but narraburra title 識別碼 與 截日或邊界值 transfer history」。 | The source does not attest project interest reported but narraburra title id and cutoff transfer history. |
| PROJECT_ISSUER_SCOPE_REQUIRES_VERIFIED_ROLLING_ANNOUNCEMENT | RULE_LIMIT | 須有滾動查核期間內符合資格的公告，證明發行人與具名專案的關係。 | A qualifying announcement in the rolling review period must establish the issuer’s link to the named project. |
| PROJECT_LICENCE_QUOTE_MISSING | DATA_GAP | 檢查找不到「專案 礦權號 引文」。 | The check could not find project licence quote. |
| PROJECT_OPERATOR | RULE_LIMIT | 研究規則判定：專案 營運商。 | Project operator. |
| PROJECT_OWNER_AND_TITLE_KINDS_REPORTED_BUT_REGISTERED_TITLE_IDS_NOT_ATTESTED | DATA_GAP | 來源未證明「專案 owner 與 title kinds 原報 but registered title ids」。 | The source does not attest project owner and title kinds reported but registered title ids. |
| PROJECT_ROLE_HAS_DIFFERENT_SCOPE_OR_ACTOR | RULE_LIMIT | 研究規則判定：專案 角色 has different 適用範圍 或 actor。 | Project role has different scope or actor. |
| PROJECT_ROLE_IS_EQUIPMENT_OPERATOR | RULE_LIMIT | 研究規則判定：專案 角色 is equipment 營運商。 | Project role is equipment operator. |
| PROJECT_SCOPE | RULE_LIMIT | 研究規則判定：專案範圍。 | Project scope. |
| PROJECT_SCOPE_MULTIPLE_NAMED_DEPOSITS_WITHOUT_REPRESENTATIVE_POINT | DATA_GAP | 證據缺口：專案範圍 多個 named deposits without representative 點位。 | Evidence gap: project scope multiple named deposits without representative point. |
| PROJECT_SCOPE_NOT_LOCAL_TO_MILESTONE | RULE_LIMIT | 研究規則判定：專案範圍 未 local to milestone。 | Project scope not local to milestone. |
| PROJECT_TENEMENT_LIST_ABSENT_OR_AMBIGUOUS_IN_EDITION | DATA_GAP | 證據缺口：專案 礦權 list absent 或 ambiguous 於 版次。 | Evidence gap: project tenement list absent or ambiguous in edition. |
| PROJECT_TENEMENT_OR_CENTROID_VERIFICATION_FAILED | RULE_LIMIT | 研究規則判定：專案 礦權 或 centroid verification failed。 | Project tenement or centroid verification failed. |
| PROJECT_TITLE_SCOPE_MISSING_OR_UNVERIFIED | DATA_GAP | 現有證據不足以驗證政府礦權記錄適用於此專案。 | The available evidence does not verify that the government title applies to this project. |
| PROJECT_TO_CURRENT_OFFICIAL_ISSUER_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「專案 to 現行 官方 發行人」。 | The run has not verified project to current official issuer. |
| PROPOSED_ACQUISITION_OR_PLANNED_ACTIVITY | RULE_LIMIT | 研究規則判定：proposed acquisition 或 planned activity。 | Proposed acquisition or planned activity. |
| PROVISIONAL_PRIVATE_PARENT_CHAIN_UNVERIFIED | DATA_GAP | 可能的非上市母公司鏈尚未驗證，此分類為暫定。 | The possible private ownership chain remains unverified. The classification is provisional. |
| PROVISIONAL_PROJECT_ISSUER_SCOPE_UNVERIFIED | DATA_GAP | 潛在來源尚未連結確切專案及發行人，此分類為暫定。 | The potential source has not been tied to the exact project and issuer. The classification is provisional. |
| PROVISIONAL_SCOPED_DISCLOSURE_SEARCH_UNVERIFIED | DATA_GAP | 尚無涵蓋應查揭露範圍的可驗證搜尋紀錄，此分類為暫定。 | There is no verified record of a search covering the required disclosure scope. The classification is provisional. |
| PROVISIONAL_SOURCE_ACCESS_ROUTE_UNVERIFIED | ACCESS_BLOCK | 尚未驗證可取得潛在來源的途徑，此分類為暫定。 | Access to the potential source has not been verified. The classification is provisional. |
| PUBLICATION_DATE_NOT_BOUND_TO_QUOTE | RULE_LIMIT | 研究規則判定：公開日期 未 上界或連結 to 引文。 | Publication date not bound to quote. |
| PUBLICATION_DATE_NOT_PROOF_OF_ESTIMATE_EFFECTIVE_DATE | RULE_LIMIT | 研究規則判定：公開日期 未 證據 的 估算有效日期。 | Publication date not proof of estimate effective date. |
| PUBLIC_DATE_UNPROVEN | DATA_GAP | 尚無充分證據確立「public 日期」。 | The evidence does not yet establish public date. |
| PUBLIC_EVIDENCE_MISSING | DATA_GAP | 檢查找不到「public 證據」。 | The check could not find public evidence. |
| PUBLISHER_EDITION_LINK_UNCONFIRMED | DATA_GAP | 證據缺口：出版者 版次 連結 unconfirmed。 | Evidence gap: publisher edition link unconfirmed. |
| PUBLISHER_PACKAGING_TIME_CORROBORATED_NATIVE_EFFECTIVE_EDITION_TIME_NOT_EXPLICITLY_ATTESTED | DATA_GAP | 證據缺口：出版者 packaging time corroborated 原件 effective 版次 time 未 explicitly attested。 | Evidence gap: publisher packaging time corroborated native effective edition time not explicitly attested. |
| PURPOSE_COMPATIBLE_DERIVATION | RULE_LIMIT | 研究規則判定：用途 compatible 衍生計算。 | Purpose compatible derivation. |
| PURPOSE_DIMENSIONS_INCOMPATIBLE | RULE_LIMIT | 研究規則判定：用途 dimensions incompatible。 | Purpose dimensions incompatible. |
| PURPOSE_PREREQUISITE_OPEN | RULE_LIMIT | 研究規則判定：用途 prerequisite open。 | Purpose prerequisite open. |
| PURPOSE_REVIEW_INSUFFICIENT | DATA_GAP | 證據缺口：用途 審查 insufficient。 | Evidence gap: purpose review insufficient. |
| PURPOSE_SPECIFIC_MATERIAL_OR_CHEMISTRY | RULE_LIMIT | 研究規則判定：用途 specific 物料 或 化學。 | Purpose specific material or chemistry. |
| QUALIFIED_ASSERTION_IS_AT_A_DIFFERENT_ORIGINAL_LOCATION | RULE_LIMIT | 研究規則判定：qualified assertion is at a different 原件 位置。 | Qualified assertion is at a different original location. |
| QUALIFIER_CAPTION_DOES_NOT_REPLAY | ENGINEERING | 管線或驗證檢查：qualifier caption does 未 重播。 | Pipeline or verification check: qualifier caption does not replay. |
| QUALIFIER_CAPTION_NOT_CONTIGUOUS | RULE_LIMIT | 研究規則判定：qualifier caption 未 contiguous。 | Qualifier caption not contiguous. |
| QUALIFIER_CONTINUATION_NOT_ESTABLISHED | DATA_GAP | 證據缺口：qualifier continuation 未 established。 | Evidence gap: qualifier continuation not established. |
| QUALIFIER_ROW_DOES_NOT_REPLAY | ENGINEERING | 管線或驗證檢查：qualifier 資料列 does 未 重播。 | Pipeline or verification check: qualifier row does not replay. |
| QUALIFIER_ROW_OUTSIDE_CAPTION_TABLE | RULE_LIMIT | 研究規則判定：qualifier 資料列 outside caption 表格。 | Qualifier row outside caption table. |
| QUOTE_DOES_NOT_BIND_EXCHANGE_TICKER_TO_PROJECT_ISSUER | RULE_LIMIT | 研究規則判定：引文 does 未 bind 交易所 交易代號 to 專案 發行人。 | Quote does not bind exchange ticker to project issuer. |
| R81_WFS_504_AND_EDITION_UNBOUND_TO_R80_FEATURE_BYTES | DATA_GAP | 證據缺口：r81 WFS 504 與 版次 unbound to r80 地理資料項目 bytes。 | Evidence gap: R81 WFS 504 and edition unbound to R80 feature bytes. |
| REAFFIRMED_PUBLICATION_ORDER_UNBOUND | DATA_GAP | 證據尚未確立「reaffirmed publication order」的對應關係。 | The evidence does not establish a link to reaffirmed publication order. |
| REFERENCE_TO_ADJACENT_SCOPE | RULE_LIMIT | 研究規則判定：reference to adjacent 適用範圍。 | Reference to adjacent scope. |
| REFERENCE_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「reference」。 | The run has not verified reference. |
| REGISTERED_COMPOSITION_FORMULA_LACKS_FORMAL_SCOPE_OR_INPUTS | DATA_GAP | 證據缺口：registered 組成 公式 lacks formal 適用範圍 或 輸入。 | Evidence gap: registered composition formula lacks formal scope or inputs. |
| REGISTERED_FORMULA_FOR_OTHER_ORIGINAL_SCOPE | RULE_LIMIT | 研究規則判定：registered 公式 用於 other 原件 適用範圍。 | Registered formula for other original scope. |
| REGISTRY_IDENTITY | RULE_LIMIT | 研究規則判定：登錄 identity。 | Registry identity. |
| REGISTRY_SNAPSHOT | RULE_LIMIT | 研究規則判定：登錄 snapshot。 | Registry snapshot. |
| RELEASE_BOUND_COMPARABLE_SELECTION | RULE_LIMIT | 研究規則判定：release 上界或連結 comparable 選值。 | Release bound comparable selection. |
| RELEASE_LINEAGE | RULE_LIMIT | 研究規則判定：release lineage。 | Release lineage. |
| RELEASE_PROJECT_OR_EVIDENCE_CHAIN_MISMATCH | RULE_LIMIT | 證據與預期的「release 專案 或 證據 chain」不相符。 | The evidence does not match the expected release project or evidence chain. |
| REMOTE_RELEASE_DIGEST_OR_SCHEMA_MISMATCH | ENGINEERING | 證據與預期的「remote release digest 或 schema」不相符。 | The evidence does not match the expected remote release digest or schema. |
| REMOTE_RELEASE_UNAVAILABLE | DATA_GAP | 檢查無法取得「remote release」。 | The check could not obtain remote release. |
| REPLAY_ENVIRONMENT_MISMATCH | ENGINEERING | 證據與預期的「重播 environment」不相符。 | The evidence does not match the expected replay environment. |
| REPLAY_OBJECT_UNAVAILABLE | ENGINEERING | 檢查無法取得「重播 object」。 | The check could not obtain replay object. |
| REPLAY_VERIFICATION_FAILED | ENGINEERING | 管線或驗證檢查：重播 verification failed。 | Pipeline or verification check: replay verification failed. |
| REPLICA_ATTESTATION_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「備份副本 attestation」。 | The check could not obtain replica attestation. |
| REPLICA_DIGEST_MISMATCH | ACCESS_BLOCK | 證據與預期的「備份副本 digest」不相符。 | The evidence does not match the expected replica digest. |
| REPLICA_INDEPENDENCE_UNVERIFIED | ACCESS_BLOCK | 此次執行尚未驗證「備份副本 independence」。 | The run has not verified replica independence. |
| REPLICA_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「備份副本」。 | The check could not obtain replica. |
| REPORTED_ACTIVITY_REQUIRES_SCOPED_DATED_MILESTONE | RULE_LIMIT | 研究規則判定：原報 activity requires 有明確範圍的 dated milestone。 | Reported activity requires scoped dated milestone. |
| REPORTED_BASE_CUTOFF_DOES_NOT_BIND_NATIVE_ROW | RULE_LIMIT | 研究規則判定：原報 base 截日或邊界值 does 未 bind 原件 資料列。 | Reported base cutoff does not bind native row. |
| REPORTED_CERIUM_EXCLUDED_RESOURCE_CUTOFF | RULE_LIMIT | 研究規則判定：原報 鈰 excluded 資源邊界品位。 | Reported cerium excluded resource cutoff. |
| REPORTED_CONTAINED_MASS_CONTRADICTS_DERIVATION | RULE_LIMIT | 研究規則判定：原報 蘊藏量 質量 contradicts 衍生計算。 | Reported contained mass contradicts derivation. |
| REPORTED_CONTAINED_OUTSIDE_ROUNDING_INTERVAL | RULE_LIMIT | 研究規則判定：原報 蘊藏量 outside 捨入區間。 | Reported contained outside rounding interval. |
| REPORTED_CONTAINED_TREO_TAKES_PRECEDENCE | RULE_LIMIT | 研究規則判定：原報 蘊藏量 TREO takes precedence。 | Reported contained TREO takes precedence. |
| REPORTED_DECIMAL_REQUIRED | RULE_LIMIT | 此用途需要「原報 decimal」。 | This use requires reported decimal. |
| REPORTED_EXPLORATION_ACTIVITY_NO_SCOPED_DATED_STUDY | DATA_GAP | 證據缺口：原報 探勘 activity 無 有明確範圍的 dated study。 | Evidence gap: reported exploration activity no scoped dated study. |
| REPORTED_GROUP_SCOPE_OR_SOURCE_MISMATCH | RULE_LIMIT | 證據與預期的「原報 group 適用範圍 或 來源」不相符。 | The evidence does not match the expected reported group scope or source. |
| REPORTED_MASS_BALANCE_IMPLIES_OVER_100_PERCENT | RULE_LIMIT | 研究規則判定：原報 質量 balance implies over 100 percent。 | Reported mass balance implies over 100 percent. |
| REPORTED_MREO_DEFINITION_OR_COMPANION_EVIDENCE_UNBOUND | DATA_GAP | 證據尚未確立「原報 MREO 定義 或 伴隨 證據」的對應關係。 | The evidence does not establish a link to reported MREO definition or companion evidence. |
| REPORTED_MREO_FORMULA_REGISTRY_UNPINNED | RULE_LIMIT | 研究規則判定：原報 MREO 公式 登錄 unpinned。 | Reported MREO formula registry unpinned. |
| REPORTED_MRE_OR_PILOT_NOT_SCOPED_DATED_DEVELOPMENT_MILESTONE | RULE_LIMIT | 研究規則判定：原報 MRE 或 pilot 未 有明確範圍的 dated development milestone。 | Reported MRE or pilot not scoped dated development milestone. |
| REPORTED_NIOBIUM_CUTOFF_SUPPORTED_ESTIMATE_DATE_NOT_IN_SCOPE | DATA_GAP | 證據缺口：原報 niobium 截日或邊界值 supported 估算日期 未 於 適用範圍。 | Evidence gap: reported niobium cutoff supported estimate date not in scope. |
| REPORTED_NIOBIUM_CUTOFF_SUPPORTED_EXACT_TREO_MEMBER_DEFINITION_MISSING | DATA_GAP | 檢查找不到「原報 niobium 截日或邊界值 supported 可精確比對的 treo 組成 定義」。 | The check could not find reported niobium cutoff supported exact TREO member definition. |
| REPORTED_PRIMARY_TREO_CUTOFF | RULE_LIMIT | 研究規則判定：原報 主要 TREO 截日或邊界值。 | Reported primary TREO cutoff. |
| REPORTED_REAFFIRMATION_QUANTITIES_OR_SCOPE_DIFFER | RULE_LIMIT | 研究規則判定：原報 reaffirmation quantities 或 適用範圍 differ。 | Reported reaffirmation quantities or scope differ. |
| REPORTED_VALUE_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「原報 value」。 | Conflicting evidence prevents a unique result for reported value. |
| REPORTED_VALUE_STATE_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「原報 value state」。 | Conflicting evidence prevents a unique result for reported value state. |
| REPORT_CAPTION_AND_CAPTURE_PROJECT_BIND_SAME_RESOURCE_SCOPE | RULE_LIMIT | 研究規則判定：報告 caption 與 抓取 專案 bind 相同 資源範圍。 | Report caption and capture project bind same resource scope. |
| REPRESENTATIVE_POINT_TENEMENT | RULE_LIMIT | 研究規則判定：representative 點位 礦權。 | Representative point tenement. |
| REPRESENTATIVE_RESEARCH_SITE_APPLICABILITY_UNBOUND | DATA_GAP | 證據尚未確立「representative research site applicability」的對應關係。 | The evidence does not establish a link to representative research site applicability. |
| REPUBLISHED_PRIOR_STATEMENT_NOT_A_NEW_EFFECTIVE_DATE | RULE_LIMIT | 研究規則判定：republished prior 聲明 未 a new 有效日期。 | Republished prior statement not a new effective date. |
| REQUESTED_PHYSICAL_PAGE_MISSING | DATA_GAP | 檢查找不到「requested physical 頁面」。 | The check could not find requested physical page. |
| REQUIRED_OXIDE_MEMBERS_NOT_SELECTED | RULE_LIMIT | 研究規則判定：required 氧化物 組成元素 未 selected。 | Required oxide members not selected. |
| REQUIRED_SHADOW_STAGE_INCOMPLETE | DATA_GAP | 證據只涵蓋部分「required shadow stage」。 | The evidence covers only part of required shadow stage. |
| REQUIRES_CONTEXT_OR_DISCLOSURE_PROOF | RULE_LIMIT | 研究規則判定：requires context 或 disclosure 證據。 | Requires context or disclosure proof. |
| REQUIRES_ORIGINAL_ESTIMATE_EFFECTIVE_DATE | RULE_LIMIT | 研究規則判定：requires 原件 估算有效日期。 | Requires original estimate effective date. |
| RESEARCH_CUTOFF_ADVANCED | RULE_LIMIT | 研究規則判定：研究截日 advanced。 | Research cutoff advanced. |
| RESEARCH_CUTOFF_NOT_BOUND | RULE_LIMIT | 證據已辨識並連結「研究截日 未」。 | The evidence identifies and links research cutoff not. |
| RESOURCE_CATEGORY_MISMATCH | RULE_LIMIT | 證據與預期的「資源 分類」不相符。 | The evidence does not match the expected resource category. |
| RESOURCE_CATEGORY_OR_CUTOFF_MISMATCH | RULE_LIMIT | 證據與預期的「資源 分類 或 截日或邊界值」不相符。 | The evidence does not match the expected resource category or cutoff. |
| RESOURCE_CLASS_UNKNOWN | DATA_GAP | 證據無法辨識「資源 分類」。 | The evidence does not identify resource class. |
| RESOURCE_CUTOFF | RULE_LIMIT | 驗證此資源量採用的報告邊界品位。 | Checks the grade threshold used to report this resource quantity. |
| RESOURCE_QUANTITY_DENOMINATOR_MISMATCH | RULE_LIMIT | 證據與預期的「資源 量 分母」不相符。 | The evidence does not match the expected resource quantity denominator. |
| RESOURCE_STATEMENT_SCOPE_OR_SOURCE_MISMATCH | RULE_LIMIT | 證據與預期的「資源聲明 適用範圍 或 來源」不相符。 | The evidence does not match the expected resource statement scope or source. |
| RESOURCE_TREO_QUANTITY_CHEMISTRY_MISMATCH | RULE_LIMIT | 證據與預期的「資源 TREO 量 化學」不相符。 | The evidence does not match the expected resource TREO quantity chemistry. |
| RESOURCE_WHOLE_ORE_MATERIAL_AND_DENOMINATOR_REQUIRED | RULE_LIMIT | 此用途需要「資源 全礦 物料 與 分母」。 | This use requires resource whole ore material and denominator. |
| RESTATEMENT_COMBINES_REVISED_NEWMONT_AND_HISTORICAL_OCONNOR_SCOPE | RULE_LIMIT | 研究規則判定：restatement combines revised newmont 與 歷史 oconnor 適用範圍。 | Restatement combines revised newmont and historical oconnor scope. |
| REVIEWED_BINDING_REQUIRES_DAY_PRECISION | RULE_LIMIT | 研究規則判定：已審查 綁定 requires 日 精度。 | Reviewed binding requires day precision. |
| REVIEWED_BINDING_REQUIRES_PDF | RULE_LIMIT | 研究規則判定：已審查 綁定 requires PDF。 | Reviewed binding requires PDF. |
| REVIEWED_COLUMN_HEADER_TERM_UNBOUND | DATA_GAP | 證據尚未確立「已審查 欄位 表頭 用詞」的對應關係。 | The evidence does not establish a link to reviewed column header term. |
| REVIEWED_COLUMN_OR_UNIT_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 欄位 或 單位」有多個可能對應。 | The evidence identifies more than one possible match for reviewed column or unit. |
| REVIEWED_COLUMN_QUANTITY_OR_CHEMISTRY_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 欄位 量 或 化學」不相符。 | The evidence does not match the expected reviewed column quantity or chemistry. |
| REVIEWED_COLUMN_VARIABLE_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 欄位 variable」有多個可能對應。 | The evidence identifies more than one possible match for reviewed column variable. |
| REVIEWED_COMPOSITION_EDITION_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 組成 版次」不相符。 | The evidence does not match the expected reviewed composition edition. |
| REVIEWED_COMPOSITION_IMAGE_FINGERPRINT_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 組成 image fingerprint」不相符。 | The evidence does not match the expected reviewed composition image fingerprint. |
| REVIEWED_COMPOSITION_IMAGE_UNAVAILABLE | DATA_GAP | 檢查無法取得「已審查 組成 image」。 | The check could not obtain reviewed composition image. |
| REVIEWED_COMPOSITION_SCOPE_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 組成 適用範圍」不相符。 | The evidence does not match the expected reviewed composition scope. |
| REVIEWED_COMPOSITION_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「已審查 組成 單位」的對應關係。 | The evidence does not establish a link to reviewed composition unit. |
| REVIEWED_COMPOSITION_VALUES_DO_NOT_CORROBORATE | RULE_LIMIT | 研究規則判定：已審查 組成 values do 未 corroborate。 | Reviewed composition values do not corroborate. |
| REVIEWED_HEADER_LINES_UNBOUND | DATA_GAP | 證據尚未確立「已審查 表頭 lines」的對應關係。 | The evidence does not establish a link to reviewed header lines. |
| REVIEWED_HEADER_LINE_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 表頭 行」有多個可能對應。 | The evidence identifies more than one possible match for reviewed header line. |
| REVIEWED_HEADER_LINE_ORDER_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 表頭 行 order」不相符。 | The evidence does not match the expected reviewed header line order. |
| REVIEWED_IMAGE_CUTOFF_OR_CHEMICAL_RELATION_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image 截日或邊界值 或 chemical relation」的對應關係。 | The evidence does not establish a link to reviewed image cutoff or chemical relation. |
| REVIEWED_IMAGE_ESTIMATE_MONTH_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image estimate month」的對應關係。 | The evidence does not establish a link to reviewed image estimate month. |
| REVIEWED_IMAGE_GRADE_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image 品位 單位」的對應關係。 | The evidence does not establish a link to reviewed image grade unit. |
| REVIEWED_IMAGE_IDENTITY_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image identity」的對應關係。 | The evidence does not establish a link to reviewed image identity. |
| REVIEWED_IMAGE_MEMBER_TOKEN_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image 成員 原文數字或詞」的對應關係。 | The evidence does not establish a link to reviewed image member token. |
| REVIEWED_IMAGE_RESOURCE_SCOPE_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 image 資源範圍」不相符。 | The evidence does not match the expected reviewed image resource scope. |
| REVIEWED_IMAGE_STATEMENT_OR_DEFINITION_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image 聲明 或 定義」的對應關係。 | The evidence does not establish a link to reviewed image statement or definition. |
| REVIEWED_IMAGE_TOTAL_UNIT_OR_MEMBER_TOKEN_UNBOUND | DATA_GAP | 證據尚未確立「已審查 image 合計 單位 或 成員 原文數字或詞」的對應關係。 | The evidence does not establish a link to reviewed image total unit or member token. |
| REVIEWED_IMAGE_TREO_MEMBER_SET_MISMATCH | RULE_LIMIT | 證據與預期的「已審查 image treo 組成 set」不相符。 | The evidence does not match the expected reviewed image TREO member set. |
| REVIEWED_IMAGE_TREO_SUM_OUTSIDE_PRINTED_PRECISION | RULE_LIMIT | 研究規則判定：已審查 image TREO 加總 outside 原報精度。 | Reviewed image TREO sum outside printed precision. |
| REVIEWED_NUMERIC_COLUMN_ALIGNMENT_UNBOUND | DATA_GAP | 證據尚未確立「已審查 numeric 欄位對齊」的對應關係。 | The evidence does not establish a link to reviewed numeric column alignment. |
| REVIEWED_ORIGINALS_LACK_A_CURRENT_SCOPED_WITNESS | DATA_GAP | 證據缺口：已審查 originals lack a 現行 有明確範圍的 見證證據。 | Evidence gap: reviewed originals lack a current scoped witness. |
| REVIEWED_PARENT_HEADER_UNBOUND | DATA_GAP | 證據尚未確立「已審查 母公司 表頭」的對應關係。 | The evidence does not establish a link to reviewed parent header. |
| REVIEWED_RESOURCE_TABLES_DO_NOT_EXPRESS_MATCHING_MAGNET_OXIDE_TOTAL | RULE_LIMIT | 研究規則判定：已審查 資源 表格 do 未 express matching magnet 氧化物 合計。 | Reviewed resource tables do not express matching magnet oxide total. |
| REVIEWED_ROW_IDENTITY_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 資料列 identity」有多個可能對應。 | The evidence identifies more than one possible match for reviewed row identity. |
| REVIEWED_SOURCE_SHA_UNBOUND | DATA_GAP | 證據尚未確立「已審查 源檔 sha」的對應關係。 | The evidence does not establish a link to reviewed source SHA. |
| REVIEWED_STATEMENT_CONTEXT_UNBOUND | DATA_GAP | 證據尚未確立「已審查 聲明 context」的對應關係。 | The evidence does not establish a link to reviewed statement context. |
| REVIEWED_TABLE_CAPTION_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 表格 caption」有多個可能對應。 | The evidence identifies more than one possible match for reviewed table caption. |
| REVIEWED_TABLE_CAPTION_UNBOUND | DATA_GAP | 證據尚未確立「已審查 表格 caption」的對應關係。 | The evidence does not establish a link to reviewed table caption. |
| REVIEWED_TABLE_END_BOUNDARY_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 表格 end boundary」有多個可能對應。 | The evidence identifies more than one possible match for reviewed table end boundary. |
| REVIEWED_TOTAL_OR_CLASSIFICATION_ROW_NOT_UNIQUE | DATA_GAP | 證據指出「已審查 合計 或 分類 資料列」有多個可能對應。 | The evidence identifies more than one possible match for reviewed total or classification row. |
| REVIEWED_YTTRIA_PRECISION_CONFLICT_NOT_REPRODUCED | RULE_LIMIT | 研究規則判定：已審查 yttria 精度 conflict 未 reproduced。 | Reviewed yttria precision conflict not reproduced. |
| REVIEW_QUOTE_CONTEXT_NOT_UNIQUE_ON_PAGE | DATA_GAP | 證據缺口：審查 引文 context 未 unique on 頁面。 | Evidence gap: review quote context not unique on page. |
| REVIEW_QUOTE_NOT_UNIQUE_ON_PAGE | DATA_GAP | 證據缺口：審查 引文 未 unique on 頁面。 | Evidence gap: review quote not unique on page. |
| ROW_OUTSIDE_SOURCE_TABLE | RULE_LIMIT | 研究規則判定：資料列 outside 來源 表格。 | Row outside source table. |
| S3-0 | RULE_LIMIT | 固定驗收關卡 S3-0。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate S3-0. Its checks and result are listed in the corresponding receipt. |
| S3-1 | RULE_LIMIT | 固定驗收關卡 S3-1。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate S3-1. Its checks and result are listed in the corresponding receipt. |
| S3-2 | RULE_LIMIT | 固定驗收關卡 S3-2。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate S3-2. Its checks and result are listed in the corresponding receipt. |
| S3-3 | RULE_LIMIT | 固定驗收關卡 S3-3。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate S3-3. Its checks and result are listed in the corresponding receipt. |
| S3-4 | RULE_LIMIT | 固定驗收關卡 S3-4。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate S3-4. Its checks and result are listed in the corresponding receipt. |
| S3-5 | RULE_LIMIT | 固定驗收關卡 S3-5。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate S3-5. Its checks and result are listed in the corresponding receipt. |
| S6-0 | RULE_LIMIT | 研究規則判定：s6-0。 | S6-0. |
| S6-1 | RULE_LIMIT | 研究規則判定：s6-1。 | S6-1. |
| S6-2 | RULE_LIMIT | 研究規則判定：s6-2。 | S6-2. |
| S6-3 | RULE_LIMIT | 研究規則判定：s6-3。 | S6-3. |
| S6-4 | RULE_LIMIT | 研究規則判定：s6-4。 | S6-4. |
| S6-5 | RULE_LIMIT | 研究規則判定：s6-5。 | S6-5. |
| SALAZAR_COMBINED_NEW_AND_REAFFIRMED_ESTIMATE_SCOPE | RULE_LIMIT | 研究規則判定：salazar combined new 與 reaffirmed estimate 適用範圍。 | Salazar combined new and reaffirmed estimate scope. |
| SALAZAR_NEW_AND_HISTORICAL_SCOPE_DO_NOT_IDENTIFY_ONE_ORIGINAL_ESTIMATE | RULE_LIMIT | 研究規則判定：salazar new 與 歷史 適用範圍 do 未 identify one 原件 estimate。 | Salazar new and historical scope do not identify one original estimate. |
| SAME_DOCUMENT_PROSPECT_CLASSIFICATION_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「相同 文件 prospect 分類」。 | Conflicting evidence prevents a unique result for same document prospect classification. |
| SAME_DRY_RESOURCE_ROW_ARITHMETIC_DISPLAY_ONLY | RULE_LIMIT | 研究規則判定：相同 dry 資源 資料列 arithmetic display only。 | Same dry resource row arithmetic display only. |
| SAME_EDITION_SCENARIO_RATES_DISAGREE | RULE_LIMIT | 「相同 版次 情境 rates」的不同報值不一致。 | The readings for same edition scenario rates do not agree. |
| SAME_EDITION_TEMPORAL_PROOF_OR_PROJECT_BINDING_UNPROVEN | DATA_GAP | 尚無充分證據確立「相同 版次 temporal 證據 或 專案 綁定」。 | The evidence does not yet establish same edition temporal proof or project binding. |
| SAME_NATIVE_VALUE_HAS_MULTIPLE_GOVERNED_MATCHES | RULE_LIMIT | 研究規則判定：相同 原件 value has 多個 已依規則治理 matches。 | Same native value has multiple governed matches. |
| SAME_PAGE_RESOURCE_CAPTION_HEADER_AND_PRINTED_TOTAL_ROW | RULE_LIMIT | 研究規則判定：相同 頁面 資源 caption 表頭 與 printed 合計 資料列。 | Same page resource caption header and printed total row. |
| SAME_PHYSICAL_ROW_AND_DISTINCT_VALUE_SPANS_REQUIRED | RULE_LIMIT | 此用途需要「相同 physical 資料列 與 distinct value spans」。 | This use requires same physical row and distinct value spans. |
| SAME_QUANTITY_SCIENTIFIC_IDENTITY_UNBOUND | DATA_GAP | 證據尚未確立「相同 量 scientific identity」的對應關係。 | The evidence does not establish a link to same quantity scientific identity. |
| SAME_ROW_ARITHMETIC_MATERIAL_AND_SCOPE_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「相同 資料列 arithmetic 物料 與 適用範圍」。 | The run has not verified same row arithmetic material and scope. |
| SAME_ROW_HEAVY_MINERAL_GRADE_AND_BULK_FRACTION_UNBOUND | DATA_GAP | 證據尚未確立「相同 資料列 重礦物 品位 與 bulk fraction」的對應關係。 | The evidence does not establish a link to same row heavy mineral grade and bulk fraction. |
| SAME_SCOPE_COMPANION_OXIDE_PRECISION_DISAGREEMENT | RULE_LIMIT | 研究規則判定：相同 適用範圍 伴隨 氧化物 精度 disagreement。 | Same scope companion oxide precision disagreement. |
| SAME_SHA_NOT_ACQUIRED | RULE_LIMIT | 研究規則判定：相同 SHA 未 acquired。 | Same SHA not acquired. |
| SAME_STATEMENT_APPROVED_CENSUS_TREO_DERIVATION | RULE_LIMIT | 研究規則判定：相同 聲明 已核准 Census TREO 衍生計算。 | Same statement approved census TREO derivation. |
| SAME_STATEMENT_DYTB_PAIR_DOES_NOT_BIND_FULL_HREE8 | RULE_LIMIT | 研究規則判定：相同 聲明 dytb pair does 未 bind full hree8。 | Same statement dytb pair does not bind full HREE8. |
| SAME_STATEMENT_FOUR_OXIDE_DERIVATION | RULE_LIMIT | 研究規則判定：相同 聲明 four 氧化物 衍生計算。 | Same statement four oxide derivation. |
| SAME_STATEMENT_INPUT_ROLE | RULE_LIMIT | 研究規則判定：相同 聲明 輸入 角色。 | Same statement input role. |
| SAME_STATEMENT_ORE_GRADE_ROUNDING_CHECKED | RULE_LIMIT | 研究規則判定：相同 聲明 礦石 品位 捨入 checked。 | Same statement ore grade rounding checked. |
| SAME_STATEMENT_RESOURCE_REQUIRED | RULE_LIMIT | 此用途需要「相同 聲明 資源」。 | This use requires same statement resource. |
| SAME_URL_DIFFERENT_SOURCE_EDITION | RULE_LIMIT | 研究規則判定：相同 URL different 來源版次。 | Same URL different source edition. |
| SANDY_MITCHELL_MONAZITE_EQUIVALENT_IS_NOT_TREO | RULE_LIMIT | 研究規則判定：sandy mitchell monazite equivalent is 未 TREO。 | Sandy mitchell monazite equivalent is not TREO. |
| SCIENTIFIC_ARTIFACT_MISMATCH | RULE_LIMIT | 證據與預期的「scientific artifact」不相符。 | The evidence does not match the expected scientific artifact. |
| SCIENTIFIC_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「scientific」。 | Conflicting evidence prevents a unique result for scientific. |
| SCOPE | RULE_LIMIT | 確認證據適用於具名專案、礦床或資源聲明。 | Checks that the evidence applies to the named project, deposit, or resource statement. |
| SCOPED_AND_DATED_FILED_ISSUER_STUDY_RESULTS | RULE_LIMIT | 研究規則判定：有明確範圍的 與 dated filed 發行人 study results。 | Scoped and dated filed issuer study results. |
| SCOPED_ASSERTION | RULE_LIMIT | 研究規則判定：有明確範圍的 assertion。 | Scoped assertion. |
| SCOPED_ESTIMATE_EFFECTIVE_2025_11_17 | RULE_LIMIT | 研究規則判定：有明確範圍的 estimate effective 2025 11 17。 | Scoped estimate effective 2025 11 17. |
| SCOPED_LEGAL_HOLDER_TITLE_AND_EFFECTIVE_DAY_REQUIRE_VERIFICATION | RULE_LIMIT | 研究規則判定：有明確範圍的 legal 持有人 title 與 effective 日 require verification。 | Scoped legal holder title and effective day require verification. |
| SCOPED_NATIVE_LEADS_REMAIN_UNBOUND_AT_TYPED_PURPOSE_GATE | DATA_GAP | 證據缺口：有明確範圍的 原件 leads remain unbound at typed 用途 gate。 | Evidence gap: scoped native leads remain unbound at typed purpose gate. |
| SCOPED_NOWIE_RESOURCE_AND_SEPARATE_GOSCHEN_DFS | RULE_LIMIT | 研究規則判定：有明確範圍的 nowie 資源 與 separate goschen DFS。 | Scoped nowie resource and separate goschen DFS. |
| SCOPED_OPERATOR_LOCATORS | RULE_LIMIT | 研究規則判定：有明確範圍的 營運商 定位。 | Scoped operator locators. |
| SCOPED_ORIGINAL_REPORTS_AGGREGATES_NOT_ALL_INDIVIDUAL_OXIDE_OPERANDS | RULE_LIMIT | 研究規則判定：有明確範圍的 原件 reports aggregates 未 all individual 氧化物 operands。 | Scoped original reports aggregates not all individual oxide operands. |
| SCOPE_BINDING_MISMATCH | RULE_LIMIT | 證據與預期的「適用範圍 綁定」不相符。 | The evidence does not match the expected scope binding. |
| SEARCHED_NOT_DISCLOSED | DATA_GAP | 在已記錄的搜尋範圍與來源中，未找到此欄揭露。 | A scoped search found no disclosure for this field in the covered sources. |
| SEARCH_HISTORY_UNKNOWN | DATA_GAP | 證據無法辨識「search history」。 | The evidence does not identify search history. |
| SELECTED_MRE_STATUS_UNVERIFIED | DATA_GAP | 此次執行尚未驗證「selected MRE 狀態」。 | The run has not verified selected MRE status. |
| SELECTION | RULE_LIMIT | 驗證證據是否符合指定選值用途。 | Checks whether the evidence is eligible for the requested selection purpose. |
| SESSION_REDIRECT_NOT_FOLLOWED | RULE_LIMIT | 研究規則判定：session redirect 未 followed。 | Session redirect not followed. |
| SHADOW_POLICY_NOT_APPROVED_FOR_FORMAL_ADMISSION | RULE_LIMIT | 研究規則判定：shadow 規則 未 已核准 用於 formal admission。 | Shadow policy not approved for formal admission. |
| SHA_VERIFIED_NATIVE_DOCUMENT_READ | RULE_LIMIT | 研究規則判定：SHA 已驗證 原件 文件 read。 | SHA verified native document read. |
| SHA_VERIFIED_NATIVE_ORIGINAL_READ | RULE_LIMIT | 研究規則判定：SHA 已驗證 原件 原件 read。 | SHA verified native original read. |
| SIGNALS_REQUIRE_PURPOSE_VALIDATION | RULE_LIMIT | 研究規則判定：signals require 用途 驗證。 | Signals require purpose validation. |
| SIGNED_ISSUER_LEASE_SCHEDULE_UNBOUND | DATA_GAP | 證據尚未確立「signed 發行人 lease schedule」的對應關係。 | The evidence does not establish a link to signed issuer lease schedule. |
| SINGLE_DEPOSIT_POINT_DOES_NOT_COVER_FIXED_COMBINED_SCOPE | RULE_LIMIT | 研究規則判定：single 礦床 點位 does 未 cover fixed combined 適用範圍。 | Single deposit point does not cover fixed combined scope. |
| SITE_LOCATION_EVIDENCE_MISSING | DATA_GAP | 檢查找不到「site 位置 證據」。 | The check could not find site location evidence. |
| SITE_READY_FOR_OFFICIAL_SOURCE_AND_INFRASTRUCTURE_REVIEW | RULE_LIMIT | 研究規則判定：site ready 用於 官方 來源 與 infrastructure 審查。 | Site ready for official source and infrastructure review. |
| SOME_VERIFIED_ORIGINALS_HAVE_NO_SCOPED_WITNESS | DATA_GAP | 證據缺口：some 已驗證 originals have 無 有明確範圍的 見證證據。 | Evidence gap: some verified originals have no scoped witness. |
| SOURCE_AND_SCOPE_PROVEN_MULTI_PANEL_CHEMICAL_BINDING_PENDING | DATA_GAP | 證據缺口：來源 與 適用範圍 proven multi panel chemical 綁定 pending。 | Evidence gap: source and scope proven multi panel chemical binding pending. |
| SOURCE_ATTRIBUTION_NOT_RECORDED | DATA_GAP | 證據缺口：來源 attribution 未 recorded。 | Evidence gap: source attribution not recorded. |
| SOURCE_BYTES_NOT_READ | RULE_LIMIT | 研究規則判定：來源位元組 未 read。 | Source bytes not read. |
| SOURCE_BYTES_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「來源位元組」。 | The check could not obtain source bytes. |
| SOURCE_CONFIRMED_ATTRIBUTE_FOR_CENSUS_DISPLAY | RULE_LIMIT | 研究規則判定：來源 confirmed 屬性 用於 Census display。 | Source confirmed attribute for census display. |
| SOURCE_CONFIRMED_NATIVE_ATTRIBUTE | RULE_LIMIT | 研究規則判定：來源 confirmed 原件 屬性。 | Source confirmed native attribute. |
| SOURCE_DATE_EVIDENCE_MISSING | DATA_GAP | 檢查找不到「來源 日期 證據」。 | The check could not find source date evidence. |
| SOURCE_EVIDENCE_IN_VERIFIED_CANDIDATE_WEBSITE | RULE_LIMIT | 研究規則判定：來源 證據 於 已驗證 候選資料 website。 | Source evidence in verified candidate website. |
| SOURCE_EXCEEDS_DOCUMENT_BYTE_LIMIT | RULE_LIMIT | 研究規則判定：來源 exceeds 文件 byte limit。 | Source exceeds document byte limit. |
| SOURCE_KIND_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「來源 kind」。 | Conflicting evidence prevents a unique result for source kind. |
| SOURCE_LOCATOR_WITHOUT_VERIFIED_DOCUMENT | DATA_GAP | 證據缺口：來源 定位 without 已驗證 文件。 | Evidence gap: source locator without verified document. |
| SOURCE_NOT_ACQUIRED | ACCESS_BLOCK | 尚未取得已辨識的來源原件。 | The identified source was not acquired. |
| SOURCE_OBJECT_HASH_MISMATCH | RULE_LIMIT | 證據與預期的「來源 object 雜湊」不相符。 | The evidence does not match the expected source object hash. |
| SOURCE_OBJECT_MISSING | DATA_GAP | 檢查找不到「來源 object」。 | The check could not find source object. |
| SOURCE_OBJECT_OR_PROOF_MISMATCH | RULE_LIMIT | 證據與預期的「來源 object 或 證據」不相符。 | The evidence does not match the expected source object or proof. |
| SOURCE_OBJECT_UNAVAILABLE | DATA_GAP | 檢查無法取得「來源 object」。 | The check could not obtain source object. |
| SOURCE_OR_PROOF_BYTES_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「來源 或 證據 bytes」。 | The check could not obtain source or proof bytes. |
| SOURCE_OR_PROOF_DIGEST_MISMATCH | RULE_LIMIT | 證據與預期的「來源 或 證據 digest」不相符。 | The evidence does not match the expected source or proof digest. |
| SOURCE_PROVENANCE_ABSENT | DATA_GAP | 證據缺口：來源 provenance absent。 | Evidence gap: source provenance absent. |
| SOURCE_ROW_AND_GOVERNED_CATEGORY_DIFFER | RULE_LIMIT | 研究規則判定：來源 資料列 與 已依規則治理 分類 differ。 | Source row and governed category differ. |
| SOURCE_SHA_MISMATCH | RULE_LIMIT | 證據與預期的「源檔 sha」不相符。 | The evidence does not match the expected source SHA. |
| SOURCE_SHA_OR_LENGTH_MISMATCH | RULE_LIMIT | 證據與預期的「源檔 sha 或 length」不相符。 | The evidence does not match the expected source SHA or length. |
| SOURCE_STATEMENT_SCOPE_DATE_OR_NATIVE_ROW_MISMATCH | RULE_LIMIT | 證據與預期的「來源 聲明 適用範圍 日期 或 原件 資料列」不相符。 | The evidence does not match the expected source statement scope date or native row. |
| SOURCE_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「來源」。 | The check could not obtain source. |
| SOURCE_VERSION_DIFFERS_FROM_DEPENDENCY_SHA | RULE_LIMIT | 研究規則判定：來源 version differs from dependency SHA。 | Source version differs from dependency SHA. |
| SPECULATIVE_DEPOSIT_STYLE | RULE_LIMIT | 研究規則判定：speculative 礦床 style。 | Speculative deposit style. |
| SPLINTER_ISSUER_OR_TENEMENT_POINT_LINK_NOT_AVAILABLE | RULE_LIMIT | 研究規則判定：splinter 發行人 或 礦權 點位 連結 未 available。 | Splinter issuer or tenement point link not available. |
| SPLINTER_ORIGINAL_UPDATE_REFERENCE_AND_NO_SAME_ROW_CONTAINED_MASS | DATA_GAP | 證據缺口：splinter 原件 update reference 與 無 相同 資料列 蘊藏量 質量。 | Evidence gap: splinter original update reference and no same row contained mass. |
| SQLITE_FTS5_UNAVAILABLE | DATA_GAP | 檢查無法取得「sqlite fts5」。 | The check could not obtain sqlite FTS5. |
| STAGE_OUTSIDE_CENSUS_DISPLAY_POLICY | RULE_LIMIT | 研究規則判定：stage outside Census display 規則。 | Stage outside census display policy. |
| STATEMENT_EVIDENCE_MISSING | DATA_GAP | 檢查找不到「聲明 證據」。 | The check could not find statement evidence. |
| STRUCTURAL_REDISCOVERY_NOT_REQUESTED | RULE_LIMIT | 研究規則判定：structural rediscovery 未 requested。 | Structural rediscovery not requested. |
| STUDY_BINDING_OR_RECEIPT_REQUIRED_FIELD_MISSING | DATA_GAP | 檢查找不到「study 綁定 或 receipt required 欄位」。 | The check could not find study binding or receipt required field. |
| STUDY_EDITION_OR_PROJECT_MISMATCH | RULE_LIMIT | 證據與預期的「study 版次 或 專案」不相符。 | The evidence does not match the expected study edition or project. |
| STUDY_EXACT_PUBLIC_PROOF_MISSING | DATA_GAP | 檢查找不到「study 可精確比對的 public 證據」。 | The check could not find study exact public proof. |
| STUDY_RELEASE_DATE_NOT_BOUND_TO_QUOTE | RULE_LIMIT | 研究規則判定：study release 日期 未 上界或連結 to 引文。 | Study release date not bound to quote. |
| STUDY_RESULTS_RELEASE_DATE_UNBOUND | DATA_GAP | 證據尚未確立「study results release 日期」的對應關係。 | The evidence does not establish a link to study results release date. |
| STUDY_SCOPE_NOT_LOCAL_TO_PRODUCTION_CLAUSE | RULE_LIMIT | 研究規則判定：study 適用範圍 未 local to 產量 clause。 | Study scope not local to production clause. |
| SUBJECT_AMBIGUOUS | DATA_GAP | 證據缺口：subject ambiguous。 | Evidence gap: subject ambiguous. |
| SY0 | RULE_LIMIT | 固定驗收關卡 SY0。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate SY0. Its checks and result are listed in the corresponding receipt. |
| SY1 | RULE_LIMIT | 固定驗收關卡 SY1。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate SY1. Its checks and result are listed in the corresponding receipt. |
| SY2 | RULE_LIMIT | 固定驗收關卡 SY2。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate SY2. Its checks and result are listed in the corresponding receipt. |
| SY3 | RULE_LIMIT | 固定驗收關卡 SY3。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate SY3. Its checks and result are listed in the corresponding receipt. |
| SY4 | RULE_LIMIT | 固定驗收關卡 SY4。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate SY4. Its checks and result are listed in the corresponding receipt. |
| SY5 | RULE_LIMIT | 固定驗收關卡 SY5。其對應的檢查及結果列於該輪收據。 | Fixed acceptance gate SY5. Its checks and result are listed in the corresponding receipt. |
| T1D_SAME_TEST_TARGET_UNBOUND | DATA_GAP | 證據尚未確立「t1d 相同 test target」的對應關係。 | The evidence does not establish a link to T1D same test target. |
| TABLE_CUTOFF_OR_VINTAGE_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「表格 截日或邊界值 或 vintage」。 | Conflicting evidence prevents a unique result for table cutoff or vintage. |
| TABLE_HEADERS_CE2O3_BUT_ESTIMATE_METHOD_CONVERTS_CE_TO_CEO2 | RULE_LIMIT | 研究規則判定：表格 表頭 ce2o3 but estimate 方法 converts CE to CEO2。 | Table headers CE2O3 but estimate method converts CE to CEO2. |
| TABLE_NARRATIVE_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「表格 narrative」。 | Conflicting evidence prevents a unique result for table narrative. |
| TABLE_ROW_PROJECT_RESOURCE_SCOPE_UNBOUND | DATA_GAP | 證據尚未確立「表格 資料列 專案 資源範圍」的對應關係。 | The evidence does not establish a link to table row project resource scope. |
| TABLE_SCHEMA_MISMATCH | ENGINEERING | 證據與預期的「表格 schema」不相符。 | The evidence does not match the expected table schema. |
| TECHNICAL_MEASUREMENT_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「technical 量測 單位」的對應關係。 | The evidence does not establish a link to technical measurement unit. |
| TECHNICAL_SPAN_PAGE_UNBOUND | DATA_GAP | 證據尚未確立「technical span 頁面」的對應關係。 | The evidence does not establish a link to technical span page. |
| TECHNICAL_SPAN_UNBOUND | DATA_GAP | 證據尚未確立「technical span」的對應關係。 | The evidence does not establish a link to technical span. |
| TECHNICAL_TABLE_UNIT_UNBOUND | DATA_GAP | 證據尚未確立「technical 表格 單位」的對應關係。 | The evidence does not establish a link to technical table unit. |
| TEMPORALLY_ELIGIBLE_NATIVE_ORIGINAL_AVAILABLE | RULE_LIMIT | 研究規則判定：temporally eligible 原件 原件 available。 | Temporally eligible native original available. |
| TEMPORAL_ELIGIBILITY_NOT_BOUND | RULE_LIMIT | 證據已辨識並連結「temporal eligibility 未」。 | The evidence identifies and links temporal eligibility not. |
| TEMPORAL_EVIDENCE_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「時間證據」。 | Conflicting evidence prevents a unique result for temporal evidence. |
| TEMPORAL_MEASUREMENT_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「temporal 量測」。 | Conflicting evidence prevents a unique result for temporal measurement. |
| TENEMENT_INTEREST_DOES_NOT_ATTEST_CURRENT_PROJECT_OPERATOR | RULE_LIMIT | 研究規則判定：礦權 interest does 未 attest 現行 專案 營運商。 | Tenement interest does not attest current project operator. |
| TENTATIVE_GEOLOGICAL_INTERPRETATION | RULE_LIMIT | 研究規則判定：tentative geological interpretation。 | Tentative geological interpretation. |
| TEST_PRODUCT_DOES_NOT_ESTABLISH_COMMERCIAL_OUTPUT | RULE_LIMIT | 研究規則判定：test 產品 does 未 establish commercial output。 | Test product does not establish commercial output. |
| TEXT_COLUMN_MISSING | DATA_GAP | 檢查找不到「text 欄位」。 | The check could not find text column. |
| TITLE_EDITION_OUTSIDE_NATIVE_GRANTED_INTERVAL | RULE_LIMIT | 研究規則判定：title 版次 outside 原件 granted interval。 | Title edition outside native granted interval. |
| TITLE_HOLDER_OR_INTEREST_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「礦權持有人 或 interest」。 | Conflicting evidence prevents a unique result for title holder or interest. |
| TITLE_HOLDING_EFFECTIVE_DAY_NOT_ATTESTED | DATA_GAP | 來源未證明「title holding effective 日」。 | The source does not attest title holding effective day. |
| TITLE_LEGAL_HOLDER_OR_REPORTED_INTEREST_NOT_ATTESTED | DATA_GAP | 來源未證明「title legal 持有人 或 原報 interest」。 | The source does not attest title legal holder or reported interest. |
| TITLE_NOT_RETURNED_BY_PINNED_GOVERNMENT_QUERY | RULE_LIMIT | 研究規則判定：title 未 returned 經由 pinned 政府 query。 | Title not returned by pinned government query. |
| TONNAGE_DENSITY_DISCLOSED_WITHOUT_MOISTURE_BASIS | DATA_GAP | 證據缺口：噸位 density disclosed without moisture 基準。 | Evidence gap: tonnage density disclosed without moisture basis. |
| TONNAGE_GRADE_CONTAINED_MISMATCH | RULE_LIMIT | 證據與預期的「噸位 品位 蘊藏量」不相符。 | The evidence does not match the expected tonnage grade contained. |
| TOTAL_RESOURCE_CATEGORY_UNRESOLVED | DATA_GAP | 證據無法確定「合計 資源 分類」。 | The evidence does not resolve total resource category. |
| TOTAL_RESOURCE_CLASS_ROWS_NOT_BOUND_TO_TABLE | RULE_LIMIT | 研究規則判定：合計 資源 分類 資料列 未 上界或連結 to 表格。 | Total resource class rows not bound to table. |
| TRANSFORMED_MASS_FRACTION_OUTSIDE_PHYSICAL_RANGE | RULE_LIMIT | 研究規則判定：transformed 質量 fraction outside physical range。 | Transformed mass fraction outside physical range. |
| TRANSFORM_TARGET_SPECIES_EVIDENCE_REQUIRED | RULE_LIMIT | 此用途需要「轉換 target 物種 證據」。 | This use requires transform target species evidence. |
| TREO_CHEMICAL_DEFINITION_UNBOUND | DATA_GAP | 證據尚未確立「TREO chemical 定義」的對應關係。 | The evidence does not establish a link to TREO chemical definition. |
| TREO_DEFINITION_UNBOUND | DATA_GAP | 證據尚未確立「TREO 定義」的對應關係。 | The evidence does not establish a link to TREO definition. |
| TREO_MEMBER_DEFINITIONS_DISAGREE | RULE_LIMIT | 「treo 組成 definitions」的不同報值不一致。 | The readings for TREO member definitions do not agree. |
| TREO_PLUS_Y2O3_DISTINCT_CHEMICAL_LABEL | RULE_LIMIT | 研究規則判定：TREO plus y2o3 distinct chemical label。 | TREO plus Y2O3 distinct chemical label. |
| TRIAL_ACTIVITY_DOES_NOT_ESTABLISH_PROJECT_STAGE | RULE_LIMIT | 研究規則判定：trial activity does 未 establish 專案 stage。 | Trial activity does not establish project stage. |
| TYPED_ATTRIBUTE_CONFLICT_ASSESSMENT_NOT_EXECUTED | ENGINEERING | 此次未執行「typed 屬性 conflict assessment」的檢查。 | The run did not perform the check for typed attribute conflict assessment. |
| TYPED_ATTRIBUTE_OUTSIDE_AUTHORIZED_PURPOSE | RULE_LIMIT | 研究規則判定：typed 屬性 outside authorized 用途。 | Typed attribute outside authorized purpose. |
| TYPED_ATTRIBUTE_VALIDATED_FOR_CENSUS_DISPLAY | RULE_LIMIT | 研究規則判定：typed 屬性 validated 用於 Census display。 | Typed attribute validated for census display. |
| TYPED_DEPOSIT_PURPOSE | RULE_LIMIT | 研究規則判定：typed 礦床 用途。 | Typed deposit purpose. |
| TYPED_FORECAST_CENSUS_PURPOSE | RULE_LIMIT | 研究規則判定：typed 預測 Census 用途。 | Typed forecast census purpose. |
| TYPED_LANE_NOT_LOCATED | DATA_GAP | 證據缺口：typed lane 未 located。 | Evidence gap: typed lane not located. |
| TYPED_STAGE_PURPOSE | RULE_LIMIT | 研究規則判定：typed stage 用途。 | Typed stage purpose. |
| UNAMBIGUOUS_RELEASE_BOUND_TEXT_SELECTION | DATA_GAP | 證據缺口：unambiguous release 上界或連結 text 選值。 | Evidence gap: unambiguous release bound text selection. |
| UNAPPROVED_COMPANION_OXIDE_MEMBERS | RULE_LIMIT | 研究規則判定：unapproved 伴隨 氧化物 組成元素。 | Unapproved companion oxide members. |
| UNIQUE_REPORTED_BASE_CUTOFF_NOT_ESTABLISHED | DATA_GAP | 證據缺口：unique 原報 base 截日或邊界值 未 established。 | Evidence gap: unique reported base cutoff not established. |
| UNIQUE_TOTAL_RESOURCE_CLASS_ROWS_REQUIRED | RULE_LIMIT | 此用途需要「unique 合計 資源 分類 資料列」。 | This use requires unique total resource class rows. |
| UNIT_TREO_LABEL_REQUIRES_DEFINED_TREO_MASS | RULE_LIMIT | 研究規則判定：單位 TREO label requires defined TREO 質量。 | Unit TREO label requires defined TREO mass. |
| UNKNOWN | DATA_GAP | 現有證據無法確立數值或狀態。 | The available evidence does not establish a value or status. |
| UNMEASURED | RULE_LIMIT | 研究規則判定：unmeasured。 | Unmeasured. |
| UNREADABLE_NATIVE_PRECISION_OR_LINEAGE | RULE_LIMIT | 研究規則判定：unreadable 原件 精度 或 lineage。 | Unreadable native precision or lineage. |
| UNREADABLE_SCIENTIFIC_CONTEXT | RULE_LIMIT | 研究規則判定：unreadable scientific context。 | Unreadable scientific context. |
| UNRECOGNIZED_DATED_STUDY_POLICY | RULE_LIMIT | 研究規則判定：unrecognized dated study 規則。 | Unrecognized dated study policy. |
| UNREGISTERED_GRADE_UNIT | RULE_LIMIT | 研究規則判定：unregistered 品位 單位。 | Unregistered grade unit. |
| UNSUPPORTED_OR_CONFLICTING_DOCUMENT_KIND | RULE_LIMIT | 研究規則判定：unsupported 或 conflicting 文件 kind。 | Unsupported or conflicting document kind. |
| UNSUPPORTED_REPORTED_NUMBER_TOKEN | RULE_LIMIT | 研究規則判定：unsupported 原報 number 原文數字或詞。 | Unsupported reported number token. |
| USE_ARCHIVED_VERIFICATION_PROGRAM | RULE_LIMIT | 研究規則判定：use archived verification program。 | Use archived verification program. |
| V2_ARCHIVE_PROOF_REVIEWED_AUTHORIZATION_PENDING | DATA_GAP | 證據缺口：v2 archive 證據 已審查 authorization pending。 | Evidence gap: V2 archive proof reviewed authorization pending. |
| V2_GENERATED_GOVERNMENT_AGGREGATE_IS_NOT_ORIGINAL_HTTP_BYTES | ACCESS_BLOCK | 來源存取問題：v2 generated 政府 合計 is 未 原件 HTTP bytes。 | Source access issue: V2 generated government aggregate is not original HTTP bytes. |
| V2_ORIGINAL_INFERRED_ONLY_CATEGORY_AUTHORIZED | RULE_LIMIT | 研究規則判定：v2 原件 inferred only 分類 authorized。 | V2 original inferred only category authorized. |
| V2_ORIGINAL_TOKEN_NOT_REPORTED | RULE_LIMIT | 研究規則判定：v2 原件 原文數字或詞 未 原報。 | V2 original token not reported. |
| V2_REPORTED_PRIMARY_RESOURCE_CUTOFF | RULE_LIMIT | 研究規則判定：v2 原報 主要 資源邊界品位。 | V2 reported primary resource cutoff. |
| V2_SNAPSHOT_ACQUISITION_URL_RECORD_MISSING | DATA_GAP | 檢查找不到「v2 snapshot acquisition URL record」。 | The check could not find V2 snapshot acquisition URL record. |
| V3_SCIENTIFIC_REPLAY_NOT_EXECUTED | ENGINEERING | 此次未執行「v3 scientific 重播」的檢查。 | The run did not perform the check for V3 scientific replay. |
| VALIDATED_ORIGINAL_PUBLICATION_DAY_OUTSIDE_WINDOW | RULE_LIMIT | 研究規則判定：validated 原件 公開日 outside window。 | Validated original publication day outside window. |
| VERIFIED_ARCHIVED_PUBLICATION_TIME | RULE_LIMIT | 研究規則判定：已驗證 archived publication time。 | Verified archived publication time. |
| VERIFIED_ATTRIBUTE_SOURCE_CAPTURE_MISSING | DATA_GAP | 檢查找不到「已驗證 屬性 來源 抓取」。 | The check could not find verified attribute source capture. |
| VERIFIED_CAPTURE_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「已驗證 抓取」。 | The check could not obtain verified capture. |
| VERIFIED_FORECAST_CENSUS_DISPLAY_ONLY | RULE_LIMIT | 研究規則判定：已驗證 預測 Census display only。 | Verified forecast census display only. |
| VERIFIED_FORECAST_SCENARIOS_RETAINED_INDEPENDENTLY | RULE_LIMIT | 研究規則判定：已驗證 預測 scenarios retained independently。 | Verified forecast scenarios retained independently. |
| VERIFIED_GOVERNMENT_SITE_POINT | RULE_LIMIT | 研究規則判定：已驗證 政府 site 點位。 | Verified government site point. |
| VERIFIED_LOCAL_RESTORE | RULE_LIMIT | 研究規則判定：已驗證 local restore。 | Verified local restore. |
| VERIFIED_MINE_OR_DEPOSIT_POINT_TAKES_PRECEDENCE | RULE_LIMIT | 研究規則判定：已驗證 mine 或 礦床 點位 takes precedence。 | Verified mine or deposit point takes precedence. |
| VERIFIED_ORIGINAL_CURRENT_ATTRIBUTE | RULE_LIMIT | 研究規則判定：已驗證 原件 現行 屬性。 | Verified original current attribute. |
| VERIFIED_PROJECT_SOURCE | RULE_LIMIT | 研究規則判定：已驗證 專案 來源。 | Verified project source. |
| VERIFIED_REPRESENTATIVE_POINT | RULE_LIMIT | 研究規則判定：已驗證 representative 點位。 | Verified representative point. |
| VERIFIED_REPRESENTATIVE_POINT_TENEMENT | RULE_LIMIT | 研究規則判定：已驗證 representative 點位 礦權。 | Verified representative point tenement. |
| VERIFIED_SCOPED_ISSUER_ANNOUNCEMENT | RULE_LIMIT | 研究規則判定：已驗證 有明確範圍的 發行人 公告。 | Verified scoped issuer announcement. |
| VERIFIED_SOURCE_INVENTORY_COUNT_CHANGED | RULE_LIMIT | 研究規則判定：已驗證 來源 蘊藏量 count changed。 | Verified source inventory count changed. |
| VERIFIED_TREO_RESOURCE_STATEMENT | RULE_LIMIT | 研究規則判定：已驗證 TREO 資源聲明。 | Verified TREO resource statement. |
| VERSIONED_FORMULA_METHOD | RULE_LIMIT | 研究規則判定：versioned 公式 方法。 | Versioned formula method. |
| WHOLE_ORE_AND_EXACT_TREO_MEMBER_DEFINITION_UNBOUND | DATA_GAP | 證據尚未確立「全礦 與 可精確比對的 treo 組成 定義」的對應關係。 | The evidence does not establish a link to whole ore and exact TREO member definition. |
| WHOLE_ORE_CANONICAL_TREO_SELECTION_REQUIRED | RULE_LIMIT | 此用途需要「全礦 canonical TREO 選值」。 | This use requires whole ore canonical TREO selection. |
| WIM100_IS_HEAVY_MINERAL_RESOURCE_WITHOUT_WHOLE_ORE_TREO_GRADE | DATA_GAP | 證據缺口：wim100 is 重礦物 資源 without 全礦 TREO 品位。 | Evidence gap: WIM100 is heavy mineral resource without whole ore TREO grade. |
| WITHDRAWAL_OR_EXIT_REQUIRES_DATED_PROJECT_EVENT | RULE_LIMIT | 研究規則判定：withdrawal 或 exit requires dated 專案 event。 | Withdrawal or exit requires dated project event. |
| WOLVERINE_ORIGINAL_UNAVAILABLE | ACCESS_BLOCK | 檢查無法取得「wolverine 原件」。 | The check could not obtain wolverine original. |
| WRONG_SHA | RULE_LIMIT | 研究規則判定：wrong SHA。 | Wrong SHA. |
| YANGIBANA_EXACT_ORIGINAL_DAY_AND_SAME_SCOPE_CHEMISTRY_UNBOUND | DATA_GAP | 證據尚未確立「yangibana 確切原件 日 與 相同 適用範圍 化學」的對應關係。 | The evidence does not establish a link to yangibana exact original day and same scope chemistry. |
| YANGIBANA_NAMED_MRE_REAFFIRMED_NO_EXACT_CHEMICAL_BASIS | DATA_GAP | 證據缺口：yangibana named MRE reaffirmed 無 可精確比對的 化學基準。 | Evidence gap: yangibana named MRE reaffirmed no exact chemical basis. |
| YIN_MULTIPLE_CUTOFFS_WITH_TYPED_AMOUNT_CONFLICT | RULE_LIMIT | 證據互相衝突，無法得出唯一的「yin 多個 cutoffs 含 typed 數量」。 | Conflicting evidence prevents a unique result for yin multiple cutoffs with typed amount. |
| ZIP_DECLARED_SIZE_LIMIT | RULE_LIMIT | 研究規則判定：zip declared size limit。 | Zip declared size limit. |
| ZIP_MEMBER_POLICY_REJECTED | RULE_LIMIT | 研究規則判定：zip 成員 規則 rejected。 | Zip member policy rejected. |
