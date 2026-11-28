# 固定 Census 母體的證據與准入重播

基準為 PR #70 合併提交 `19a0f1fa84409a647a0715c9df677205663eb82f`、候選版本 `8e05f4c398fa4303a49fdacfb7630d319f7c4d1aa9c2469428ea2fb270e80954`。研究母體維持 93 案、51 欄，截日為 2026-11-28（Asia/Taipei）。比較同一份歷史母體的 472 格及 3 個額外原生欄位，兩組各自彙總。

## 核驗與資料用途

- 文字路徑重讀原件定位，比對現有的型別化斷言、專案範圍及適用時間。公報的發行人、歷史股權、現行營運方和上市狀態分別判定。既有預測與工程結果仍以情境和用途呈現。
- Charley Creek 的原件第 1 頁將具名 Scoping Study 結果送交 ASX，第 2 頁明載完成聲明與原報日。版本化的附封面證據規則保留日期、主體、報告標題及同版原件。93×51 增加 3 個描述格，分別為開發階段、階段代碼與階段類別，均來自同一個通過驗證的斷言。結果公布日依其原角色保存。
- 缺公開證明的 26 個文字格重查後，7 格通過同版截日關卡，19 格仍缺合格公開證據。部分同 SHA 證明來自另一 Project 的取得紀錄，該證明只用於公開時間。
- 52 格歷史座標核對了政府點位 ID、CRS、位置角色及原報精度。四份較新回應的台北取得日為 11 月 29 日。另有 3 案、6 格可對到截日前政府版本，仍缺核准的現行專案與礦址關聯。原回應的選值保留在候選。
- 19 格類別、2 格估算日和 1 格補充類別已重跑。Nolans 的公布日不能補作缺失的估算日，Koppamurra 保留去鈰 cutoff 及未核實的估算日，Cummins 保留磷酸鹽閾值運算子衝突。Wolverine 的原件日為 2025-01-15，原報 Y₂O₃ 精度衝突仍在。既有正式 R1／S1 的類別、純 TREO cutoff 與權重維持原規則。
- 152 個數值路徑包括 4 格直接、132 格衍生輸入、16 格說明或揭露。衍生路徑須有核准且適用該聲明的公式和正式輸入。現有角色完整的同列原件組合仍保留正式輸入狀態。
- 137 筆固定原件線索全部回查。18 筆跨表 marker 僅用於導覽。其中 12 筆有既有位置，6 筆另有已固定的同表原件證據。自原件新增的 43 筆原始候選分布在 5 案，保存於同契約的補充候選 SQLite，包含來源、表列、值、單位與獨立定位。

## 實測差異

| 472 格的第一個正式關卡 | 基準 | 本輪 |
| --- | ---: | ---: |
| 欄義或用途 | 338 | 343 |
| 研究截日 | 78 | 71 |
| JORC 類別 | 53 | 34 |
| 估算日 | 2 | 11 |
| 科學衝突 | 0 | 1 |
| 精確版本選值 | 0 | 11 |
| 已有同一原件的正式選值 | 1 | 1 |

7 個取得公開日期證明的文字格進入下一關。212 個原件文字路徑共核對 104 份 PDF、1,476 個可重播前綴頁、318 個錨點。Charley Creek 有一項新型別化選擇。Dubbo 的兩個同源情境只補上既有產品展示的連結。其餘 210 個路徑各有欄義或用途理由。歷史母體的首關變化分別反映時間證據新增和已執行的類別／日期檢查。正式選值仍要求精確的例項與發布 lineage。

4 個直接數值路徑中，兩個原件列已有正式選值，一個仍是候選，一個缺原件欄義綁定。132 個衍生路徑中，4 個同列角色已齊但缺正式輸入，1 個缺數值輸入，120 個無欄位核准公式，7 個公式只適用於另一份原報聲明。137 筆 marker 複查中，43 筆為候選增量，14 筆與既有位置重合，80 筆原因分為材料分母 57、表題連結 18、欄義或單位 3、Project 歸屬 2。補充候選暫停在原始觀測層。

新候選 `e39745143da27f534c38cba8092dfa9511ba9b620fca852374a16e231fd07e2d` 的核心網站填值 **1,187→1,190**，Census 4,743 格的比較為 4,674 格一致、66 格只有版本血緣、3 格新增驗證描述。擴充展示仍為 52 格。正式科學格維持 22、正式可比較鍵維持 6、完整 R1＋S1 維持 2 案、六構面完整 0 案。

F0–F4 PASS，F5 BLOCKED。兩次科學冷重播各有 22 個可比對項目且零差異。四份展示產物、五類准入輸入及逐格漏斗的雙份 SHA 一致。Chromium 確認 Charley Creek 的原文、第 2 頁定位和歷史版本切換。兩套候選 CAS 仍在同一故障域，且文字稽核的 13 份補充歷史 PDF 共同來自唯讀參照。正式發布指標未更新。

測試在 `8ba1ec6` 完整執行 525 項、零跳過。末次產品證據接線在 `db82283` 重跑六項對應測試。科學建置 14.44 秒，兩次科學冷重播 17.00／22.26 秒。文字核驗 14.79／14.68 秒，峰值約 95 MiB。候選網站建置 46.83 秒，峰值約 134 MiB。靜態相依由 388 增至 411、套件模組由 79 增至 84，最大分支分數／P90 維持 82／19、循環 1 組及跨模組完全重複群 3 組。完整測試的單次牆鐘時間由 260.39 秒變為 266.10 秒，RSS 由 186,076 KiB 變為 188,376 KiB。

## 檔案生命週期

- 新增 `cohort_evidence.py`、`cohort_resource_review.py`、`historical_route_evidence.py`、`numeric_routes.py`、`attribute_recovery.py`，分別處理路徑比對、原報資源關卡、時間與官方點位、公式輸入及原件文字重播。
- 修改 `cohort_admission.py`、`cli.py`、`resource_selection.py`、`project_attributes.py`、`development.py` 及 `audit_resource_statement_holds.py`，使用既有准入規則和版本化資料來源。修改 Exact CI 收錄 Charley Creek 原件，並擴充既有資源與開發階段回歸測試。
- 新增 v2 研究設定、v4 屬性與里程碑設定、四個可重播的稽核入口、對應測試及本研究說明和機器收據。舊正式資料、凍結指南及設定保留，本輪沒有合併、封存或移除檔案。

## 重現

使用 `au_ree_census_evidence_fill_v2.json`、對應固定 CAS 和唯讀 V2 原件，先執行 `research recover-historical-cohort` 產生新舊候選對照。正式資料及網站採用原有 `research build`、`research replay --offline`、`research build-display` 與候選網站驗證。

```sh
PYTHONPATH=src python tools/audit_resource_statement_holds.py \
  --profile "$PROFILE" --manifest "$SOURCES" --assets "$CAS" --build "$BUILD" \
  --recovered-statements "$RECOVERY" "$CANDIDATE_SQLITE" tests/fixtures/historical_resource_statement_review_v1.json \
  --resource-statement-spec config/research_profiles/resource_statement_review_v1.json --out "$STATEMENT_REVIEW"

PYTHONPATH=src python tools/audit_historical_attributes.py \
  --recovery "$RECOVERY" --build "$BUILD" --assets "$CAS" --historical-assets "$LEGACY_ASSETS" \
  --display "$DISPLAY" --out "$TEXT_REVIEW"

PYTHONPATH=src python tools/audit_numeric_routes.py \
  --queue "$COLUMN_REVIEW_QUEUE" --database "$CANDIDATE_SQLITE" --build "$BUILD" \
  --display "$DISPLAY" --out "$NUMERIC_REVIEW"

PYTHONPATH=src python -m au_ree_v3 research audit-cohort-admission \
  --recovery "$RECOVERY" --database "$CANDIDATE_SQLITE" --baseline-recovery "$PREVIOUS_RECOVERY" \
  --baseline-build "$PREVIOUS_BUILD" --baseline-display "$PREVIOUS_DISPLAY" \
  --current-build "$BUILD" --current-display "$DISPLAY" --statement-review "$STATEMENT_REVIEW" \
  --route-evidence "$TIMELINE_REVIEW" --route-evidence "$TEXT_REVIEW" --numeric-review "$NUMERIC_REVIEW" \
  --baseline-audit "$BASELINE_AUDIT" --out "$ADMISSION_RECEIPT"
```

時間與政府點位證據由 `tools/audit_historical_route_evidence.py` 固定政府回應、發行證據和替代版本後驗證。137 筆原件回讀使用 `tools/review_native_claim_positions.py`，入參包含固定 SHA 的 V2 claims、原件定位診斷、兩份候選／正式 SQLite 及 PR #70 的原件表列收據。各參照與實測輸出指紋見[研究收據](cohort_admission_replay_receipt_v1.json)。
