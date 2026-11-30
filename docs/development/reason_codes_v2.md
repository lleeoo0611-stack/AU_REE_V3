# 通用關卡與原因代碼 v2 · Universal gates and reasons

這份索引由 [v2 JSON](../../web/assets/reason_codes_v2.json) 產生，網站證據框使用同一份雙語說明。
新增用途以通用代碼表示。來源、專案、引文、位置與科學語境留在欄格證據。
歷史輸出使用 [舊代碼對照](../../web/assets/reason_code_legacy_crosswalk_v1.json) 閱讀，封存內容沿用原有位元組。
逐格差異保留公式原有用途。具合格時間、公式及輸入血緣的正式組成衍生以 `FORMAL_VALUE_DERIVED` 核對。
Generate this index with `PYTHONPATH=src python -B tools/check_reason_codes.py --write-doc`.

| 代碼 | 類別 | 說明 | Description |
| --- | --- | --- | --- |
| APPLICABILITY_UNPROVEN | DATA_GAP | 目前證據無法判定這一欄是否適用。 | The evidence does not establish whether this field applies. |
| ARITHMETIC | ENGINEERING | 核對原報或計算量值在所記錄精度下是否相容。 | Check the agreement of reported or calculated quantities at their documented precision. |
| CENSUS_DISPLAY_ONLY | RULE_LIMIT | 這項證據可按原報範圍供 Census 展示。 | The evidence supports display in the Census within its original scope. |
| CENSUS_PROJECTION | ENGINEERING | 核對資料是否已投影至目前 Census。 | Check whether the value reaches the current Census projection. |
| CENSUS_VALUE_NOT_APPLICABLE | RULE_LIMIT | 原件證據證明這一欄不適用於指定用途。 | Evidence establishes that this field does not apply to the requested use. |
| CENSUS_VALUE_PRESENT | RULE_LIMIT | 目前 Census 已納入有來源的報告值或計算值。 | A reported or calculated value is available in the current Census. |
| CHEMICAL_BASIS | ENGINEERING | 核驗這筆觀測所涵蓋的成分和化學物種。 | Verify the analyte and chemical species covered by the observation. |
| CHEMICAL_BASIS_MISMATCH | RULE_LIMIT | 原報物種或量測成分與要求的化學定義不符。 | The reported species or analyte does not match the required chemical definition. |
| CHEMICAL_BASIS_UNBOUND | DATA_GAP | 來源未能證明該數值代表的化學物種或量測成分。 | The source does not establish the species or analyte represented by the value. |
| COLUMN_ROLE | ENGINEERING | 辨識原件標籤、表頭或數值欄的角色。 | Identify the role of the original label, header, or value column. |
| COMPATIBILITY | ENGINEERING | 檢查各觀測是否具有一致的必要科學語境。 | Check whether the observations share the required scientific context. |
| CURRENT_LISTING_STATUS_NOT_ESTABLISHED | DATA_GAP | 尚無足夠證據確認責任法人的目前上市狀態。 | Evidence does not establish the current listing status of the responsible entity. |
| CUTOFF | ENGINEERING | 核對資料在研究截日的資格。 | Check eligibility at the study cutoff. |
| CUTOFF_BASIS_MISMATCH | RULE_LIMIT | 報告的截止品位使用不相容的成分、基準或門檻。 | The reported cutoff uses an incompatible analyte, basis, or threshold. |
| CUTOFF_CONFLICT | RULE_LIMIT | 同一資源聲明的截止品位證據彼此不相容。 | The same resource statement has incompatible cutoff evidence. |
| CUTOFF_UNBOUND | DATA_GAP | 缺少報告的截止品位，或未能證明它適用於所選聲明。 | The reported cutoff or its connection to the selected statement is missing. |
| DATE_CONFLICT | RULE_LIMIT | 現行規則無法調和相互矛盾的日期證據。 | The date assertions cannot be reconciled under the applicable rule. |
| DATE_PRECISION_INSUFFICIENT | DATA_GAP | 原報日期的精確度不足以通過此檢查。 | The reported date is not precise enough for this check. |
| DEPOSIT_CLASSIFICATION_UNSUPPORTED | RULE_LIMIT | 原文描述不足以支持核准的礦床分類。 | The description does not support an approved deposit classification. |
| DUPLICATE_EVIDENCE | RULE_LIMIT | 這筆紀錄重複了一項已確認的事實或來源版次。 | This record repeats an already identified fact or source edition. |
| EFFECTIVE_DATE | ENGINEERING | 查核估算有效日或核准的日期上界證據。 | Check the estimate date or the accepted evidence for its upper bound. |
| ESTIMATE_DATE_UNBOUND | DATA_GAP | 這份估算缺少有效日期或核准的日期上界。 | The effective date or approved upper bound is missing for this estimate. |
| EVENT_DATE | ENGINEERING | 核驗原文所述事件的日期。 | Verify the date of the stated event. |
| EVENT_DATE_UNBOUND | DATA_GAP | 這項事件的發生日期尚未核實。 | A date for the specific event has not been established. |
| EVIDENCE | ENGINEERING | 核對這筆資料的證據及可追溯性。 | Check proof and traceability for the data item. |
| EVIDENCE_UNBOUND | DATA_GAP | 目前的證據缺少可查核所需事實的原件定位。 | The available evidence has no verified anchor for the requested fact. |
| EXPLORATION_CLAIM_UNSUPPORTED | RULE_LIMIT | 原文未能證明所需探勘活動或里程碑。 | The wording does not establish the requested exploration event or milestone. |
| FIELD_BINDING_UNBOUND | DATA_GAP | 現有證據未能確認原報數值所屬欄位。 | The evidence does not establish which field the reported value belongs to. |
| FORECAST_PRODUCT_MISMATCH | RULE_LIMIT | 預測的產品或期間超出本欄可比較範圍。 | The forecast uses a product or period outside the requested comparison. |
| FORMAL_SCOPE_MISMATCH | RULE_LIMIT | 原報範圍與正式用途要求的母體不同。 | The reported scope differs from the population required for formal use. |
| FORMAL_VALUE_DERIVED | RULE_LIMIT | 已核驗的輸入符合這項計算的版本化公式。 | Verified inputs satisfy the versioned rule for calculating this value. |
| FORMAL_VALUE_SELECTED | RULE_LIMIT | 已核驗的原件證據符合正式選值規則。 | Verified source evidence satisfies the rules for formal selection. |
| FORMULA_INPUTS | ENGINEERING | 核對公式所需各輸入的證據及相容性。 | Check the evidence and compatibility of each required formula input. |
| HOLDER_IDENTITY_UNBOUND | DATA_GAP | 尚無法從證據核實登記持有人的法定身分。 | The evidence does not establish the legal identity of the registered holder. |
| INDEPENDENT_EVIDENCE_REQUIRED | RULE_LIMIT | 此結果仍需目前證據之外的獨立佐證。 | The result requires corroboration independent of the evidence already supplied. |
| INSUFFICIENT_COHORT | RULE_LIMIT | 這項分析的完整可比較樣本不足。 | Too few complete comparable cases are available for this analysis. |
| INTEGRITY | ENGINEERING | 核驗原件位元組與指紋。 | Verify the original bytes and their fingerprint. |
| ISSUER_IDENTITY_UNBOUND | DATA_GAP | 目前無法把來源連到所屬發行人。 | The source cannot be tied to the responsible issuer. |
| JORC_CATEGORY | ENGINEERING | 驗證聲明中的資源分類與報告標準。 | Verify the declared resource class and reporting standard. |
| JORC_CLASSIFICATION_UNBOUND | DATA_GAP | 這筆觀測的報告標準或資源分類尚未確認。 | The reporting standard or resource class of the observation is unclear. |
| LOCATION_UNBOUND | DATA_GAP | 來源位置尚未能對應到所需地點或位置角色。 | The source location cannot be assigned to the required place or location role. |
| LOCATOR | ENGINEERING | 核對能否在原件重定位這項主張。 | Check that the claim can be located again in the source. |
| MATERIAL_BASIS | ENGINEERING | 核驗原報量測材料與分母。 | Verify the reported material and denominator. |
| MATERIAL_BASIS_MISMATCH | RULE_LIMIT | 這筆觀測的量測材料或分母超出核准範圍。 | The observation measures a material or denominator outside the approved scope. |
| MATERIAL_BASIS_UNBOUND | DATA_GAP | 來源未能證明量測材料或適用的分母。 | The source does not establish the material measured or the applicable denominator. |
| MISSING_REQUIRED_INPUT | DATA_GAP | 這項計算或檢查缺少一筆以上的必要觀測。 | One or more observations required for this calculation or check are missing. |
| NO_APPROVED_SELECTION | DATA_GAP | 這一欄沒有觀測符合正式選值規則。 | No observation satisfies the rules for formal selection in this field. |
| NO_CENSUS_PROJECTION | DATA_GAP | 目前 Census 在這個欄格沒有可用值。 | The current Census has no usable value for this cell. |
| NO_ISSUER_ANNOUNCEMENT | DATA_GAP | 已查的發行人資料未找到符合條件的公告。 | The reviewed issuer records did not yield a qualifying announcement. |
| NO_SELECTED_MRE | DATA_GAP | 此專案在這項用途下尚無已核驗並選定的礦產資源估算。 | No verified mineral resource estimate is selected for this project and purpose. |
| NO_VERIFIED_MINE_OR_DEPOSIT_POINT | DATA_GAP | 所需的礦場或礦床尚無已驗證座標。 | There is no verified coordinate for the requested mine or deposit. |
| NO_VERIFIED_PROJECT_SOURCE | DATA_GAP | 沒有已核驗的原件可對應到所需專案。 | No verified original source is associated with the requested project. |
| ORIGINAL | ENGINEERING | 檢查原件是否可取用並核對確切的位元組。 | Check availability and exact bytes of the source original. |
| PROJECT_SCOPE | ENGINEERING | 核對來源所描述的專案、礦床或母體。 | Check the project, deposit, or population described by the source. |
| PROJECT_SCOPE_UNBOUND | DATA_GAP | 原件內容尚無法對應到要求的專案或礦床範圍。 | The evidence cannot be assigned to the requested project or deposit scope. |
| PUBLICATION_DATE | ENGINEERING | 核驗確切版次的公開日期。 | Verify the publication date of the exact edition. |
| PUBLICATION_DATE_UNBOUND | DATA_GAP | 無法把公開日期連到確切的來源版次。 | The publication date cannot be bound to the identified source edition. |
| QUANTITY_INVALID | RULE_LIMIT | 所記錄的量值超出這類量測允許的範圍。 | The recorded quantity is outside the range allowed for this measurement. |
| RECEIPT_INCOMPLETE | ENGINEERING | 本次執行收據缺少必要輸入或檢查結果。 | The available run record is missing required inputs or check results. |
| REPLAY_MISMATCH | ENGINEERING | 重播結果與既有輸出紀錄不符。 | The replayed artifacts do not match the recorded outputs. |
| RESOURCE_CUTOFF | ENGINEERING | 核對資源聲明的截止品位及其量測成分。 | Verify the cutoff value and analyte attached to the resource statement. |
| RESOURCE_QUANTITY_PAIR_UNBOUND | DATA_GAP | 尚未在同一聲明下核驗相容的礦石量與品位。 | Compatible ore mass and grade have not both been verified for one statement. |
| RESOURCE_SCOPE_CONFLICT | RULE_LIMIT | 證據涉及不同資源母體或不同聲明邊界。 | The evidence refers to different resource populations or statement boundaries. |
| RESOURCE_STATEMENT | ENGINEERING | 核對估算聲明和其涵蓋的材料範圍。 | Check the estimate statement and the material it covers. |
| RESOURCE_STATEMENT_CONFLICT | RULE_LIMIT | 證據指向互相競合的資源聲明，現有規則無法據以選值。 | Evidence points to competing resource statements with no supported selection. |
| RESOURCE_STATEMENT_UNBOUND | DATA_GAP | 尚無法確認這些觀測出自同一資源聲明。 | A common resource statement cannot be established for these observations. |
| ROUNDING_CONFLICT | RULE_LIMIT | 各原報數值在印刷精度區間內仍無法相容。 | The reported values cannot be reconciled within their printed-precision intervals. |
| RULE_USE_UNSUPPORTED | RULE_LIMIT | 已核驗的語境超出這項證據的核准用途。 | The verified context falls outside the approved use for this evidence. |
| SCIENTIFIC_INCOMPATIBILITY | RULE_LIMIT | 這些輸入不符合此研究用途的科學比較或合併條件。 | The inputs cannot be compared or combined under the scientific rules for this use. |
| SELECTION | ENGINEERING | 核對已驗證證據是否達到正式選值資格。 | Check whether the validated evidence qualifies for formal selection. |
| SOURCE_ACCESS_BLOCKED | ACCESS_BLOCK | 請求當時主機限制存取來源。 | The host blocked access to the source at the time of the request. |
| SOURCE_AFTER_CUTOFF | RULE_LIMIT | 相關公開或事件發生於研究截日之後。 | The relevant publication or event occurred after the research cutoff. |
| SOURCE_CUTOFF_UNPROVEN | DATA_GAP | 尚無證據證明這一版原件在研究截日前已公開。 | Public availability of these exact bytes by the cutoff is unproven. |
| SOURCE_EDITION_MISMATCH | RULE_LIMIT | 取得的位元組屬於另一版，與所需版次不符。 | The recovered bytes refer to a different edition from the one required. |
| SOURCE_EVIDENCE_VERIFIED | RULE_LIMIT | 來源及其與原報事實的連結已核驗。 | The source and its link to the reported fact have been verified. |
| SOURCE_INDEX_UNBOUND | DATA_GAP | 適用的來源索引或其涵蓋範圍尚未核驗。 | A suitable source index or its coverage has not been verified. |
| SOURCE_INTEGRITY_FAILED | ENGINEERING | 取得的位元組與既有完整性指紋不符。 | The retrieved bytes do not match the recorded fingerprint. |
| SOURCE_LOGIN_REQUIRED | ACCESS_BLOCK | 主機要求具備帳號或登入後才能取得原件。 | The host requires an account or sign-in to access the original. |
| SOURCE_NOT_ACQUIRED | DATA_GAP | 已知來源位置，尚未取得原件位元組。 | The identified source bytes have not been obtained. |
| SOURCE_NOT_DISCLOSED | DATA_GAP | 已查閱的原件未揭露所需事實。 | The reviewed records did not disclose the requested fact. |
| SOURCE_NOT_LOCATED | DATA_GAP | 尚未確認這筆資料的來源位置。 | No source location has been established for this item. |
| SOURCE_PARSE_FAILED | ENGINEERING | 解析器無法辨識來源格式或結構。 | The parser could not interpret the source format or structure. |
| SOURCE_RESTATES_ESTIMATE | RULE_LIMIT | 本版重述另一份原件所發布的估算。 | This edition restates an estimate published in another document. |
| SOURCE_SERVICE_ERROR | ENGINEERING | 服務或網路錯誤使來源請求未能完成。 | The request failed because the service or network returned an error. |
| SOURCE_TERMS_RESTRICTED | ACCESS_BLOCK | 來源公告的存取條款限制自動取得。 | The source's published access terms restrict automated retrieval. |
| SOURCE_TEXT_REPORTED | RULE_LIMIT | 按來源原報呈現這項數值或敘述。 | The value or statement is shown as reported by its source. |
| SOURCE_TEXT_UNREADABLE | ENGINEERING | 已執行的擷取未產生可讀的原件文字。 | The attempted extraction did not produce readable source text. |
| SOURCE_THROTTLED | ACCESS_BLOCK | 主機限制該來源的請求頻率。 | The host limited the request rate for the source. |
| SOURCE_UNAVAILABLE | ENGINEERING | 無法從指定封存庫或服務讀取來源。 | The source could not be read from the supplied archive or service. |
| SOURCE_VERSION_UNBOUND | DATA_GAP | 現有證據未能確認受查文件的確切版次。 | The evidence does not identify the exact edition under review. |
| UNIT | ENGINEERING | 在驗證或轉換量值前核對單位。 | Verify the unit before validating or converting the quantity. |
| UNIT_MISMATCH | RULE_LIMIT | 這些原報單位無法依核准規則換算為相容單位。 | The reported units cannot be equated under the approved conversion rule. |
| UNIT_UNBOUND | RULE_LIMIT | 原報量值的單位尚未確認。 | The unit of the reported quantity has not been verified. |
| UNSUPPORTED_CUTOFF_BASIS | RULE_LIMIT | 原報截止品位的基準缺少適用於指定用途的核准規則。 | The reported cutoff basis has no approved rule for the requested use. |
| VALIDATION | ENGINEERING | 套用相應的證據或科學用途驗證規則。 | Apply the relevant evidence or scientific-use validation rule. |
| VALIDATION_INCOMPLETE | ENGINEERING | 已完成的檢查尚無法確認可驗證的結果。 | The available checks have not established a verifiable outcome. |
| VALIDATION_NOT_RUN | ENGINEERING | 相關驗證步驟尚未執行。 | The relevant validation step has not been executed. |
| VALIDATOR_ERROR | ENGINEERING | 程式實作或資料契約錯誤使檢查停止。 | The execution stopped with an implementation or contract error. |
| VALUE_CONFLICT | RULE_LIMIT | 已核驗的證據針對同一量別與範圍提供互不相容的數值。 | Verified evidence supplies incompatible values for the same quantity and scope. |
| VALUE_NOT_REPORTED | DATA_GAP | 報告未獨立列出所需量值。 | The report does not give the requested quantity as a separate value. |
