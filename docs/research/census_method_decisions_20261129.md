# Census 研究方法決定與實際採納

本輪依 2026-11-29 的研究者授權執行七項方法，起跑基準為 PR #72 的 `ebb6b8edd312b6ea845a9275f60d7fa57779665c` 及候選 `30c4143937493d18896c592c7e9e3a38857d92ed158bc9aaa8e4efa4dbcf9f7c`。固定研究截日為 2026-11-28（Asia/Taipei）。保留 93 案、51 欄、475 個封存處理鍵及其中 152 個數值／揭露目標。既有原件、凍結版本與歷史選值保留原指紋。 [方法索引](../development/research_method_decisions_v1.md)

## 原件查核

- ASX 補查涵蓋 132 個不重複主鍵，其中 123 格執行現況欄位查核，19 格執行同版公開時間查核，重疊 10 格。44 組代碼中 38 組取得發行人索引及最新公告。Kalkaroo 的 `未上市公司=否` 由 Havilah 2026-11-27 的最新公告證明。另有 83 格主體關係不明、17 格官方索引返回 HTTP 400、13 格尚缺已核對的 ASX 索引路徑及 9 格無法在最新 PDF 核對發行人。Voyager 的同版公開證據通過時間關卡，原文仍未支持適用的正式開發里程碑。 [現況及時間收據](census_issuer_current_verification_v1.json)
- 政府資料回查 26 案的 52 個座標格。GA 版本為 2025-12，WA MINEDEX 原報版本為 2026-11-26。52 格通過同版、截日、CRS 與原報精度檢查。9 案的 18 格通過唯一代表點與專案驗證，其餘 28 格為既有位置角色限制，6 格缺符合整個 Project 的唯一點位。座標供 Census 與地圖使用。 [政府資料版本收據](government_point_dataset_receipt_v1.json)
- R1 盤點 93 案、147 份基準來源，原件中的 21 種報告門檻可追溯至 15 份文件。固定 32 個 Inferred-only 目標重綁 33 個原件數字位置。下游仍有 Nb₂O₅ 或 NdPr 門檻、估算日期不足、印刷 Ce₂O₃ 化學物種衝突。Splinter Rock 兩處同版分類不一致的證據保留。 [93 案 R1 原件收據](census_r1_method_original_audit_v1.json)
- Cowalinya 原件於第 16 頁列出 2023-09-30 的 Inferred 資源 `158.9 Mt`、全 TREO `870.3 ppm`，cutoff 則是另列的 `400.0 ppm TREO−CeO₂`。同版第 1 頁直報 `138,290 t TREO`，與表列噸數及全 TREO 品位在印刷精度內相容。乾基與原報 15 成員另有可定位的同版證據。Wudinna 在既有合格用途保留其正式結果，其複合資源聲明含去鈰 cutoff 與另一作業範圍的經濟門檻，按該實際基準參與分組。 [版本化資源原件綁定](../../config/research_profiles/resource_bindings_v7.json)
- 礦床規則以唯讀 V2 凍結提交的詞表及實際決策函式核對，27 格在相同條件下結果一致。五案的核驗型態與代碼產生 10 格描述值，另外 22 筆原文保留為審閱資料。Grass Patch 的 `iac` 保留離子吸附未確認的限定。Yangibana 原件的單礦床敘述保留原有範圍。開發階段維持有原件、有日期、有 Scope 的里程碑規則。 [27 格礦床驗證](deposit_classification_verification_v1.json)
- 120 個原缺公式的目標分屬 13 類可執行公式或型別化揭露；152 個原始數值／揭露鍵按現行正式輸入重算。Wolverine 的 Table 5 確認揭露 15 種氧化物，保留 PR #72 的 14 個正式含量結果。原件間 Dy₂O₃ 和 Y₂O₃ 精度衝突持續阻擋衍生質量。 [版本化公式](../../config/research_profiles/census_composition_formulas_v1.json)

## 重現輸入

新版 `au_ree_census_evidence_fill_v4.json` 選用 `resource_bindings_v7.json`、整合來源清冊 SHA `05985012ab987ca45e67ec63e4872fc83d28280a8a272aa904e0cedcc74d3950` 及其 CAS。來源清冊保留 152 個原捕捉並補入 Havilah、Voyager 和 Yangibana 已核驗的原件，總計 155 個捕捉、150 個不同 SHA。使用 `research build`、`research archive`、`research replay --offline` 和 `research compare` 驗證，跨政策比較供應兩個實際的 `--decision-policy-transition` 指紋。

候選網站由 `research build-display` 產生，採同組原件的 `resource_statement_review_v3.json`、`resource_table_geometry_review_v3.json`、`production_forecast_bindings_v3.json` 及原有預測 Oracle。新設定將原件審查及歷史對照繫於本候選的資料清冊。原件 SHA、輸入角色與先前保留的數值均沿用其既有驗證。

## 科學輸出

候選版 `819a776349e3f2430154295d296adcef0862cebed903f3d9ef9fc6a503df6217` 固定科學提交 `4086813149f9e50ab24cf8daa488a1a444dbfb32`。正式科學值由 36 增至 40，增加 Cowalinya 的噸數、全 TREO 品位、直報含量及 Wolverine 的揭露成員數。來源觀測候選／驗證／正式選值從 55／39／33 增為 58／42／36。可比較鍵從 6 增為 7。新增鍵為 Cowalinya R1。

| R1 准入組 | 可比較 R1 | R1＋S1 完整案 | 六構面完整案 |
| --- | ---: | ---: | ---: |
| 全部合格案 | 5 | 2 | 0 |
| 排除 Inferred-only | 4 | 2 | 0 |
| 排除 TREO−CeO₂ cutoff | 3 | 1 | 0 |
| 同時排除兩類 | 3 | 1 | 0 |

前兩組各執行既有三個權重情境及 PROMETHEE II、SAW、TOPSIS，完整面板的 Wudinna 和 Wolverine 順序維持第一與第二。後兩組僅 Wolverine 達 R1＋S1，面板以樣本不足記錄。各組以相同權重與面板門檻重算，保留原有候選排名。

| 投影指標 | 基準 | 本輪 |
| --- | ---: | ---: |
| 51 欄 Census 有值格 | 1,171 | 1,206 |
| 已驗證描述 | 42 | 71 |
| 51 欄候選網站有效展示格 | 1,205 | 1,240 |
| 擴充展示格 | 52 | 55 |
| 原件審閱紀錄 | 101 | 123 |

逐格稽核比對 4,743 格，新增 4 個正式數值及 29 個已驗證描述，6 格展示值變更，25 格語境或原因變更，431 格只有血緣紀錄變更，4,248 格完全一致。候選網站新增 35 個核心可用格，原有填值均保留。

## 固定 475 格

同一漏斗重播覆蓋 475／475。固定母體內正式科學格 21→22、已驗證描述 2→26、原件展示維持 19 格。原始漏斗另標記 367 格受阻、40 格未通過關卡及一格衍生選值未執行。獨立原件 Oracle 將該格判定為衝突受阻，因此合併證據後 368 格受阻。逐格收據保留兩項檢查的個別狀態。母體外的正式增量為 Cowalinya 三格。

32 個 Inferred-only 目標仍保持原報證據角色。就確切首關，12 格使用 NdPr cutoff，20 格未能把原件估算有效日綁定至目標聲明。另列的 31 個既有開發階段目標維持現行規則的阻擋。兩份固定歷史 PDF 從唯讀 V2 重新驗證了 SHA 與原文定位，仍缺同版公開證據。另兩份原件未能取得。Wolverine 的 Dy₂O₃ 衍生選值未執行，獨立原件比較確認 Table 2 與 Table 5 的精度衝突。保留 Scientific Conflict 及該次選值的執行狀態。

兩份本地 CAS 的固定漏斗及同版、資源、文字與數值檢查收據逐位元一致。 [逐格治理與差異收據](census_method_decisions_production_receipt_v1.json)

## 驗收與工程成本

| Gate | 結果 | 執行證據 |
| --- | --- | --- |
| F0 | PASS | 93 案固定登錄及版本化清冊。 |
| F1 | PASS | 150 個來源 SHA 完整且符合各自時間規則。 |
| F2 | PASS | 58 筆抽取、42 筆核驗與 36 筆 SQLite 正式選值，四組結果經獨立 SQLite／Decimal 對照。 |
| F3 | PASS | 科學 Census 93×51，完整比較 4,743 格。 |
| F4 | PASS | 兩份本地 CAS 離線重播各驗證 8 項產物，逐位元相同。固定 475 格另重播兩次。 |
| F5 | BLOCKED | 尚無獨立故障域及讀回證據。網站維持候選預覽。 |

瀏覽器以 Chromium 156 實際驗證新舊版、雙語、搜尋、篩選、科學與候選分層、四組 MCDA、下載及原件定位。新網站有 9 個可用官方礦址、18 條座標原件證據連結，完整測試 18.30 秒，峰值 286,596 KiB。候選公開清冊 SHA `3fa3b43d5a418d5977991ea8f6df0b3bee9df121e3849c242374ac48c97e4648`，候選預覽壓縮檔 SHA `ee377b28f95f48ff7b30362b46bbc8680f01364570a0a526ab47f68d95aa41df`。薄 CAS 封存 SHA `5e9579d9990277e2483ef9176348fddeb703cf817d99e0d2715f321bf29c8a94`，須與收據所列已保存的既有物件一起讀回。

在同一主機的兩個獨立子程序依序重建並核對各自八項輸出。全流程 13.51→26.06 秒，峰值 RSS 94,760→95,880 KiB。新流程包含七項方法及新增三份來源。兩次本地冷重播各約 30.8 秒，峰值 95,104 和 95,128 KiB。應用程式程序及 CAS 起點獨立，作業系統頁快取未清除。固定母體兩次稽核總計 101.76 秒及峰值 134,640 KiB。

對相同 Python 來源範圍進行靜態掃描。模組 86→92、函式 1,292→1,404、內部依賴 436→493，最大 AST 分支分數 86→85，第 90 百分位維持 19，跨模組完全重複組維持 4。循環依賴從一個 6 模組群組增至 10 和 2 模組的兩個群組，維護成本仍須追蹤。精確原件本地測試執行 570 項，其中 569 項通過，Cowalinya 的環境條件測試另以實際原件獨立通過。

本輪新增 32 個檔案、修改 44 個。新檔保存核准政策、原件綁定、驗證程式、回歸測試及研究收據。修改集中在既有證據、SQLite、科學投影、決策及網站介面。封存採新候選版本及薄 CAS，未刪除或改名已追蹤檔案。 [PR 檔案清冊](https://github.com/lleeoo0611-stack/AU_REE_V3/pull/73/files)
