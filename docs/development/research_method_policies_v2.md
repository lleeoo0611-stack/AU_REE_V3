# 研究方法主題政策 v2

研究者賴力維 2026-12-01 決定。以 R83 候選 `3976ea48c524944df07bcce77a456ad02b926249d7a01c62a2a751779af6d1a9` 和原有核准規則為基準。主題設定保存原有執行檔的依賴及指紋。研究建置以候選清冊及其既有設定欄位載入相同內容。

後續授權以主題新增子規則，保留已封存規則代號。歷史原文與先前驗證見 [v1 索引](research_method_decisions_v1.md)。

## A．時間證據

[主題設定](../../config/research_policies/time_evidence_v1.json) 按規則驗證順序列出現行行為。

- **A-27 抓取凍結日**。以凍結清冊記錄的末次抓取時間換算臺北日期，作為候選版截日。舊候選沿用各自清冊及時間。 [執行規則](../../src/au_ree_v3/study_freeze.py)
- **A-4 出版者同版日期**。優先使用政府資料集原報版次。結合同版完整位元組、Project、位置角色及範圍驗證截日資格。 [執行規則](../../src/au_ree_v3/official_geography.py)
- **A-29 官方登記即時抓取版次**。凍結期內官方即時服務的完整登記回應可用臺北抓取時間與 SHA 登錄版次。請求 URL、HTTP 狀態、回應標頭及實際回應均須保存。出版者有版次日期時保留兩者並按 A-4 採出版者日期。用途限礦權、持有人、礦權狀態及座標登記。 [執行規則](../../src/au_ree_v3/government_title_editions.py)
- **A-18 V2 封存早於截日的同版證據**。在現行候選以封存提交、快照路徑、原公開 URL 及一致的原件 SHA 證明時間上界。封存提交須早於該候選截日。只有實際依賴封存證據取得資格時才在展示標記，保留獨立時間證據與原件的實際公開日期。 [執行規則](../../src/au_ree_v3/archived_publication.py)

## B．發行人與持有人

[主題設定](../../config/research_policies/issuer_holders_v1.json) 按規則驗證順序列出現行行為。

- **B-1 近 36 個月的最新合格發行人原件**。依每輪截日移動 36 個月窗口。從已核驗且點名專案的發行人原件採最新公開的一則並保存距截日月數。12 個月僅為既有對照方式。 [執行規則](../../src/au_ree_v3/issuer_status.py)
- **B-10 專案、持有人、發行人與上市屬性**。先核驗專案所屬發行人，再核驗交易所索引中的發行人屬性。受核准連結涵蓋精確的官方登記法定實體及有原件支持的母子公司關係。沿用個別礦權、公佈日期、公司法定名稱及適用範圍。 [執行規則](../../src/au_ree_v3/project_holders.py)
- **B-17 獨立營運角色**。在截日前 12 個月的發行人原件，分別核驗持有專案礦權權益與自述 operator 或 manager 的原句。兩個條件都是正式開發商屬性所需證據。 [執行規則](../../src/au_ree_v3/issuer_status.py)

## C．資源估算選值

[主題設定](../../config/research_policies/resource_selection_v1.json) 按規則驗證順序列出現行行為。

- **C-8 直接首次公布的有效日上界**。無明示估算日，且同版原件與定位引文證明首次公布該聲明時，以精確的可證公開日作上界。保留空的估算有效日，並保存首次聲明與當日證明。 [執行規則](../../src/au_ree_v3/resource_statement_binding.py)
- **C-2 JORC 類別及 Inferred-only**。先核驗 Primary JORC Mineral Resource 和原報類別。在該版本准入可核驗的 Inferred-only 資源並保留旗標。 [執行規則](../../src/au_ree_v3/resource_selection.py)
- **C-25 多 cutoff 的主報告數值**。同一聲明多門檻時，使用原件標示 reported 或 base case 的對應原始資源列。缺少核驗的指定列時維持受阻。 [執行規則](../../src/au_ree_v3/resource_extraction.py)
- **C-3 原報 TREO−CeO₂ cutoff**。保留 TREO−CeO₂ cutoff 的量、單位、成分及作用範圍，並和原報全礦石 TREO 品位各自核驗。 [執行規則](../../src/au_ree_v3/resource_selection.py)
- **C-9 其他核准的非 TREO cutoff**。在核准用途內保留 MREO、NdPr、Nb₂O₅、P₂O₅、THM、TREO＋Y₂O₃ 的原報成分、單位、門檻值和 Scope。 [執行規則](../../src/au_ree_v3/resource_selection.py)
- **C-12 鈰物種換算**。用已固定原子量守恆，將已核驗的 Ce₂O₃ 分項轉成 CeO₂，且只替換 TREO 的鈰分項。保留原報分項、印刷區間、原 cutoff 及公式。 [執行規則](../../src/au_ree_v3/cerium_reconciliation.py)
- **C-22 原報 TREO 排除 Y₂O₃**。有原件明示不含 Y₂O₃ 的成分證據時，依該版本核准用途採認報告的 TREO 並保留原組成。 [執行規則](../../src/au_ree_v3/resource_basis.py)
- **C-23 同列重礦物分母換算**。同列具有重礦物品位與原礦中的重礦物質量比例證據時，依印刷精度換算成全礦石品位。百分比資料以百分點乘積再除以 100。 [執行規則](../../src/au_ree_v3/resource_basis.py)
- **C-14 同聲明印刷精度與表格優先**。在同一聲明、Scope、類別與材料的相符欄位，比較原報印刷精度區間。區間相容採較精細者，區間衝突採經核驗的原報表格並保留所有定位。 [執行規則](../../src/au_ree_v3/resource_statement_binding.py)
- **C-24 與原始數值一致的重述**。同一估算的重述須核驗原聲明範圍、原件、有效日或 C-30 依賴的同版原始發布證據及一致量值。使用重述來源呈現，保存原聲明的時間與量值血緣。 [執行規則](../../src/au_ree_v3/resource_adjudication.py)
- **C-30 原始估算公告的有效日上界**。缺有效日且能核實原始公布者，以出版者確切版次的公開日作上界。更新版需證明是該估算的原始公告。C-24 重述需另有適用同一截日而獨立合格的原始同版決定。原報有效日存在時保留該日期。 [執行規則](../../src/au_ree_v3/resource_statement_binding.py)

## D．衍生與含量

[主題設定](../../config/research_policies/derived_quantities_v2.json) 按規則驗證順序列出現行行為。

- **D-7 已核准衍生及組成揭露公式**。先核驗使用的正式選值、同一原聲明、材料和化學基準，再由公式登錄指定適用欄位及必要的組成輸入。版本 v2 登記同估算、同 cutoff 及互斥 JORC 類別的全礦同物種氧化物質量合計，並保存原報精度。 [執行規則](../../src/au_ree_v3/derivations.py)
- **D-26 同列礦量與品位含量**。同列礦石量及 TREO 品位具備同聲明正式 Census 血緣時，以 D-7 核准的公式和印刷精度計算含量。此衍生用途保留自已選直報量值的血緣。 [執行規則](../../src/au_ree_v3/derivations.py)

## E．開發階段

[主題設定](../../config/research_policies/development_stage_v1.json) 按規則驗證順序列出現行行為。

- **E-5 現行探勘與有證據的里程碑**。有日期且可綁定專案範圍的探勘活動可展示 A1 或 A2。分界依有無正式選定 MRE。A1、A2 供 Census，B1 以上及 D1 依既有驗證。 [執行規則](../../src/au_ree_v3/development.py)
- **E-20 已發布研究結果的完成上界**。證明發行人實際發布具範圍的 MRE、Scoping、PFS、DFS 結果後，以公布日作為完成事件上界。未完成的計畫或進度敘述須保留原角色。 [執行規則](../../src/au_ree_v3/development.py)

## F．礦床類型

[主題設定](../../config/research_policies/deposit_type_v1.json) 按規則驗證順序列出現行行為。

- **F-6 固定的原報礦床語義**。依版本化詞表、順序及可核驗 Scope 判斷具證據的礦床型態，保留普通黏土、探勘模型與已證明地質類型的區別。 [執行規則](../../src/au_ree_v3/deposit_classification.py)
- **F-19 地質解釋句與精確定位**。可引用發行人或合資格人士針對指定礦床的地質解釋句，經同義詞表判定。需核對原文肯定語義，同頁文字不唯一時以版面區塊驗證原件定位。 [執行規則](../../src/au_ree_v3/deposit_classification.py)

## G．位置

[主題設定](../../config/research_policies/location_v1.json) 按規則驗證順序列出現行行為。

- **G-15 可核驗礦權中心代表點**。先查適用的礦場或礦床點。當缺少核驗點位且原件證明專案礦權清單時，以已核驗的官方版次/礦權算中心點並保留所有參與礦權及計算方法。用途限 Census 展示。 [執行規則](../../src/au_ree_v3/geography.py)

## H．不適用與預測

[主題設定](../../config/research_policies/applicability_forecast_v1.json) 按規則驗證順序列出現行行為。

- **H-16 用途明確的不適用正面證據**。資源及組成格須有截日前 12 個月原件明示尚無資源估算，或核驗 A1 加同期完整發行人索引查無該專案估算公告，才能記 NOT_APPLICABLE。其他證據不足依缺值狀態處理。 [執行規則](../../src/au_ree_v3/census_applicability.py)
- **H-21 只報 NdPr oxide 的候選註記**。若原件只報 NdPr oxide 年產，候選網站依核驗的原件、位置、產品與期間顯示原報 NdPr oxide 文字。TREO 欄保留既有產品基準規則。 [執行規則](../../src/au_ree_v3/forecast.py)

## C-8 和 C-30 行為比對

兩條規則共用有效日上界主題並各自保留執行路徑。單一路徑合併為 `BLOCKED`。以同一公開日、SHA、截日的證據讀入 Temporal Gate，得到以下實測結果。

| 既有輸入 | C-8 | C-30 |
| --- | --- | --- |
| 同版、同日的封存公開擷取 | `ELIGIBLE` | `CANDIDATE`，缺出版者同版證明 |
| 同版、同日的出版者版次證明 | `ELIGIBLE`，不加 C-30 方法欄 | `ELIGIBLE`，保留方法欄 |
| 後續同聲明重述依原始合格定案 | 原始上界路徑拒絕轉用 | 保留原始上界和獨立決定 ID |
| 旗標驗證 | `ESTIMATE_DATE_UPPER_BOUND_PUBLICATION` 為已核准 R1 旗標 | `EFFECTIVE_DATE_BY_PUBLICATION` 可供 Census 證據用途，現行 R1 旗標驗證拒絕 |

以上是時間及旗標驗證結果。正式資源選值仍須通過同一套科學條件。參考 [配對回歸](../../tests/test_research_method_policies.py)、[首次公布原件](../../tests/test_resource_method_decisions.py) 和 [原始公告及重述回歸](../../tests/test_resource_publication_bound.py)。

## 舊決定編號對照

| v1 | v2 或治理去處 |
| --- | --- |
| 1 | `B-1` |
| 2 | `C-2` |
| 3 | `C-3` |
| 4 | `A-4` |
| 5 | `E-5` |
| 6 | `F-6` |
| 7 | `D-7` |
| 8 | `C-8` |
| 9 | `C-9` |
| 10 | `B-10` |
| 11 | `E-5` |
| 12 | `C-12` |
| 13 | [治理規範 v3.4 F5 排程](au_ree_development_governance_v3.4.txt) |
| 14 | `C-14` |
| 15 | `G-15` |
| 16 | `H-16` |
| 17 | `B-17` |
| 18 | `A-18` |
| 19 | `F-19` |
| 20 | `E-20` |
| 21 | `H-21` |
| 22 | `C-22` |
| 23 | `C-23` |
| 24 | `C-24` |
| 25 | `C-25` |
| 26 | `D-26` |
| 27 | `A-27` |
| 28 | `B-1` |
| 29 | `A-29` |
| 30 | `C-30` |

決定 13 由治理規範管理。現行執行仍引用各自定案的原設定及封存候選，未有可安全退役的已定案執行設定。


## Census 展示的原件綁定

研究者 `lleeoo0611` 於 2026-12-10 核准五條展示規則。適用於全部 93 案的固定 R317 餘額清冊，研究截日 2026-12-01（Asia/Taipei）。正式 SQLite、選值及 MCDA 依原有規則執行。[版本化決定](../../config/researcher_rule_decisions.json)

| 規則 | 展示採納條件 |
| --- | --- |
| `R-EVID-LABEL-IMAGE` | 允許定位後的圖片標籤、表格結構及疊層欄名。OCR 數值以同版同頁文字或同表算術核對。 |
| `R-SRC-RESTATEMENT` | 辨識同一估算後記錄重述來源，原始公告一致時優先採原件，數值衝突時保留兩份證據並停用該格。 |
| `R-SCOPE-PROJECT-TOTAL` | 採發行人原報專案合計，或有證據的單一礦床。多礦床缺合計時保存各自位置。 |
| `R-DATE-UPPER-BOUND` | 保留原報估算日。缺精確估算日而合格公告可證明上界時，展示原件未載明及實際公告日。 |
| `R-CUTOFF-AS-REPORTED` | 保留發行人原報截值、單位與基準。缺基準時標註原件未另註。 |

R320 核准四條欄位綁定規則，研究截日沿用 2026-12-01（Asia/Taipei）。[決策原文](../../config/researcher_rule_decisions.json)

| 規則 | 展示採納條件 |
| --- | --- |
| `R-BIND-DESCRIPTIVE` | 採有專案歸屬及受控欄義的登記原件。最新合格公告同日衝突時保留待查。 |
| `R-BIND-COORD-PAIR` | 採專案或礦床本身的成對座標。平面座標須確認 datum 與分帶。 |
| `R-BIND-TENEMENT` | 採專案同名句或專屬礦權表的礦權號。 |
| `R-MI-NA-INFERRED-ONLY` | 已選定的同範圍資源表明示僅有 Inferred 時，三個 M&I 格標不適用並附原件。 |

R330 依研究者 `lleeoo0611` 2026-12-11 的決定新增 `R-OCR-UNCHECKED-LABELLED`。已定位且通過欄義、範圍、單位與時間資格的原件 OCR 讀值可在 Census 展示，保留 `OCR_UNCHECKED`、數字 token 最低信心值、裁切圖 SHA 和座標框。獨立核對相符的值記為 `VERIFIED`。正式選值與 MCDA 使用原有門檻。來源已通過 Temporal Gate 而精確公告日缺失時，Census 記同版可證明公開的日期上界及證據。[版本化決定](../../config/researcher_rule_decisions.json)

R331 依研究者 `lleeoo0611` 2026-12-12 的決定啟用 `R-GOV-LAYER-REQUERY`。Census 展示可採用同一官方即時圖層及同一查詢條件的完整重取回應，固定代表截日 2026-12-01。收據保留實際取得時點、原查詢、原 SHA、每頁回應 SHA，並標 `GOV_LAYER_REQUERY`。資料須以原生欄、位置角色與專案／礦權證據重新綁定。[版本化決定](../../config/researcher_rule_decisions.json)

R332 研究者 lleeoo0611 於 2026-12-12 核准 [R-TENEMENT-LIST-LATEST](../../config/researcher_rule_decisions.json)。展示礦權清單限截日前最新一份列出礦權的公告，逐號通過 R-BIND-TENEMENT 後正規化、去重、排序。保留逐號原文，同日不同公告若有歧異則提請判斷。

### 開發事件的原報與年報

R368 研究者於 2026-12-16 核准 [D1 開發階段原報優先](../../config/study_event_policy_v2.json)。同發行人、專案、研究範圍與版本，若開發階段原報與總整型年報的完成時間不同，採階段原報，保留年報異議、引用定位及日期精度。自動核對以年報明列原報標題和發布日為版本證據。更正、修訂、不同範圍或多份原報互斥另行審查。不能以發布日代替完成日。規則只影響 D1，不授予資源估算、S1 或公式的跨文件替代資格。截日仍為 2026-12-15，舊版依原規則重播。
