# R336 來源版次與 Census 全量重算

基準 main `46bc752`，截日 2026-12-01，Asia/Taipei。展示候選 `9b27da2b5d8ffd4cb2fdff4a9a720c113231157c34c85dc892bdbcca344b081b`。93 案 4,185 格中保護 1,860 格，逐格重查 2,325 格。新增 20 格，涵蓋 14 案，展示有值由 1,726 增至 1746。本次增量均來自既有證據。新取得的七個 SHA 在截日前尚無同版公開證明。

## 阻礙與預報

|處置|剩餘格數|下一步|
|---|---:|---|
|已查範圍未找到適用資料|1726|補具名發行人原報與完整同範圍組成，維持查閱範圍限定|
|規則或證據仍有歧義|479|依[決策清單](decision_queue_r336.json)逐類核對實例和情境上限|
|固定版次仍缺件|100|需要同 SHA 或獨立通過截止時間的新版，不繼承舊公告日|

不適用 134 格。沒有尚待選定 MRE 的舊請求。仍有政策與資料問題，尚未達成只剩缺件的條件。主要待決分布為 COLUMN_ROLE 113, APPLICABILITY_UNPROVEN 107, FIELD_BINDING_UNBOUND 74, SOURCE_NOT_DISCLOSED 72, JORC_CLASSIFICATION_UNBOUND 45, PROJECT_SCOPE_UNBOUND 38, PUBLICATION_DATE_UNBOUND 12, EVIDENCE_UNBOUND 10, VALUE_CONFLICT 6, RESOURCE_STATEMENT_UNBOUND 2。

## 來源生命週期

原清冊 291 個登錄、259 個不同 SHA。逐份讀回，保留 249 個可讀原件。對缺失的 10 個 SHA 按登錄 URL 去重後執行 7 次公開取得，取回 4 份 PDF 共 342 頁、2 份政府資料共 428 筆圖徵與 1 份網頁 85 段。原生資源列辨識為 0。這只描述目前讀法。資料存入雙 CAS、重驗取得證明、重新解析後重跑時間判定。現用清冊移出 10 個不可恢復的舊 SHA，納入 7 個新版本，共 256 個可讀 SHA。原清冊、封存、歷史缺件引用及原始 CAS 均保留。未對 249 份已核驗舊檔另做網路更新。下表單位依序為頁、圖徵或段落。

|移出 SHA 前綴|新 SHA 前綴|解析量|關聯案數|截日判定原因|
|---|---|---|---:|---|
|8b7fc66683, b8884d3785|0c061fb119fc|html · 85|1|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|
|960a2d39cb|23ef347c4e93|pdf · 292|1|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|
|a49418e547|245185f579cd|json · 415|11|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|
|cbf50bc93c, dd2479fb85|28d9469a3f3b|pdf · 2|1|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|
|6e27df83ed, 8300cd6ad0|2d27a2849e7b|pdf · 30|2|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|
|8c210f088e|4c4a08ada3a3|pdf · 18|1|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|
|ee0e3447e2|b83fda14e3b6|json · 13|1|PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING|

新取得時使用空輸出目錄。取得收據依 CAS 位址固定，另一次連線會產生獨立版本。表中完整 SHA、事件、原件網址及解析結果見[檢核清冊](census_review_evidence_r336.json.gz)的 `refresh`。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census refresh-sources --sources "$SOURCE_MANIFEST" --assets "$SOURCE_CAS" --out "$NEW_REFRESH"
```

## 展示計算與差異

93 案逐一檢查 M&I 和 Inferred 的 TREO 含量、NdPr、Dy＋Tb、四種磁性氧化物及逐聲明元素數，合計 558 個位置。各案每欄的輸入缺口、拒收及重算值保存在 `projects[project_id].recalculation`。元素計數按聲明分開列出。既有值只核對，沒有把不同聲明的元素湊成一筆。計算依原報末位傳遞區間，表中保留運算精度，顯示時應併讀區間。礦石量 Mt 乘品位 ppm 再除 1,000 或乘百分數再乘 10 得 kt。元素只合計同版、同類別及同分母的完整輸入。篩分組分、重礦物及 TREO 內比例各自保留分母。

|欄位|已重算或有可計元素|缺輸入|未通過同版或語境核對|新填格|
|---|---:|---:|---:|---:|
|elements_reported|28|65|0|0|
|hree_dytb|8|68|17|3|
|inf_treo_kt|10|61|22|5|
|magnet_reo|7|68|18|6|
|mi_treo_kt|5|78|10|4|
|ndpr|7|67|19|2|

已重算包含既有非空欄的交叉檢查，不代表全數覆寫或與舊欄同量綱。原缺口中 17 格待決、2 格缺原件、1 格查無適用證據改為有值。2 格從現存同範圍原件取得輸入，歷史缺件並未找回。

Wolverine 同句直報 55,400 t TREO，折合 55.4 kt。5.0 Mt 與 1.13% 的計算值 56.5 kt，末位區間 55.6875 至 57.3175 kt，無法解釋全部差距。僅展示可定位的直報並保存差異，無正式晉升。其餘 19 格為展示衍生值。

|專案|欄位|值|材料|原件與定位|
|---|---|---|---|---|
|Nolans Project|magnet_reo|26.78 % of TREO|REPORTED_TREO|63bc0386c935 · PDF page 37, line 15, columns 116-119|
|Nowie Rare Earths and Mineral Sands Project — VHM|magnet_reo|0.39 %|HEAVY_MINERAL · THM|77097e83c943 · PDF page 17, line 32, columns 92-96|
|Splinter Rock Rare Earth Project|inf_treo_kt|717.825 kt|WHOLE_ORE|48c566db442d · PDF page 6, lines 10-12|
|Donald Rare Earth and Mineral Sands Project — MIN5532 resource scope|magnet_reo|0.3012 %|HEAVY_MINERAL|82a4a37bf3a0 · PDF page 6, line 20, columns 209-212|
|Sandy Mitchell Rare Earths and Heavy Minerals Project — As at 22 September 2026 resource scope|inf_treo_kt|3.346280 kt|WHOLE_ORE|4ed22ad39457 · PDF page 55, line 24, columns 46-50|
|Burracoppin Project|hree_dytb|14.3 ppm|SCREENED_SIZE_FRACTION · −45 µm|fa734539ef76 · PDF page 2, line 63|
|Burracoppin Project|magnet_reo|281.0 ppm|SCREENED_SIZE_FRACTION · −45 µm|fa734539ef76 · PDF page 2, line 63|
|Burracoppin Project|ndpr|266.7 ppm|SCREENED_SIZE_FRACTION · −45 µm|fa734539ef76 · PDF page 2, line 63|
|Goschen — Area 1 resource scope|magnet_reo|0.63 %|HEAVY_MINERAL · in situ THM|5f8f642b6c9b · PDF page 12, line 29, columns 80-83|
|Cummins Range Rare Earths-Phosphate Project|hree_dytb|1.0 % of TREO|REPORTED_TREO|e85d5345b06d · PDF page 2, line 50|
|Browns Range Project — Wolverine scope|mi_treo_kt|55.4 kt|WHOLE_ORE|e29ab1305c8e · PDF page 1, line 20|
|Salazar Critical Minerals Project|mi_treo_kt|54.076 kt|WHOLE_ORE|6fc10fc0475c · PDF page 7, mi, Tonnes TREO* Pr6O11 Nd2O3 Dy2O3 Tb4O7 (TREO Deposit Category (Mt) (ppm), 44 Mt|
|Kennedy Rare Earths Project|hree_dytb|25.7 ppm|WHOLE_ORE|d631b0e9edbc · PDF page 65, line 17, columns 101-102|
|Kennedy Rare Earths Project|inf_treo_kt|150.000 kt|WHOLE_ORE|79fb3bcab351 · PDF page 1, line 35|
|Kennedy Rare Earths Project|ndpr|152 ppm|WHOLE_ORE|d631b0e9edbc · PDF page 65, line 17, columns 64-66|
|Mt Stirling — Yttria resource scope|inf_treo_kt|3.6500 kt|WHOLE_ORE|c016a2d9fae3 · PDF page 16, line 38, columns 37-39|
|Mt Stirling — Yttria resource scope|mi_treo_kt|3.6960 kt|WHOLE_ORE|c016a2d9fae3 · PDF page 16, line 37, columns 37-39|
|Jupiter development study within Brothers|inf_treo_kt|2550.000 kt|WHOLE_ORE|bc93c9d96bcc · PDF page 19, line 21, columns 36-39|
|Jupiter development study within Brothers|mi_treo_kt|272.000 kt|WHOLE_ORE|bc93c9d96bcc · PDF page 19, line 12, columns 37-39|
|Wimmera Mineral Sands Project — Iluka WIM100|magnet_reo|0.418 %|HEAVY_MINERAL|c2a8b91970be · PDF page 4, line 22, columns 101-104|

[逐格清冊](census_missing_cells_r336.json.gz)及[研究收據](round_summary_r336.json)保存處置分布、版本指紋和檔案生命週期。正式核驗 91 筆逐位元相同，9 個比較鍵及完整 R1＋S1 兩案不變。未改 SQLite、MCDA、舊版或正式發布指標。

## 查驗成本

兩次最終冷重播各 369.777 和 370.271 秒，最高 RSS 946.2 MiB。兩根目錄共享不可變原件，不具獨立故障域。獨立有理數驗算覆核 15 份原件 15 個頁面，與原報文字逐一比對。桌面與手機各查連線、離線版及 CSV 指紋。單元測試 1202 通過、125 跳過。開發途中修正舊擷取匯入及命令列分支超限，試跑不列為最終驗收。

模組 [219, 221]，內部相依 [1393, 1406]，循環、私有引用、最大分支、重複群分別為 0、0、49、4。src、tools、tests 的 Python 淨行數分別為 354、0、208。F0、F1、F3 本輪未執行。F2、F4 缺一致的正式重播產物，F5 缺獨立備份。CI 結論以提交上的 GitHub Checks 為準，費用未量測。

## 離線重建

```bash
OMP_THREAD_LIMIT=1 PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R335" --reopen-from "$R335" --settle-open \
  --refresh-sha256 fbb89a702d7eb2592db2b05af6669755e2d33b557394b00b491f0e1fca2eb676 \
  --assets "$SOURCE_CAS" --sources "$SOURCE_MANIFEST" --out "$OUTPUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 f2ca712ad5f1d2e71393791580d7250a891a1cd4804e892f9049dd5de3d5c2fa \
  --positioned-ocr-sha256 bbe69ff1465c736819e79839f2132d0b470a34864892b87fdf9cddc435436643
PYTHONPATH=src python -B tests/test_census_recalculation.py "$SOURCE_CAS" "$R335" "$OUTPUT"
```

第一個命令因 exact_latest_science 受阻回傳 2。核對候選 ID、清冊及檔案 SHA 後獨立執行第二個命令。
