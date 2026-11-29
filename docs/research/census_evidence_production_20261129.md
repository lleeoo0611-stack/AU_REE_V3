# 第 75 輪 Census 原件核查與採納

基準為 `7a639b2c31272615ad729177e308349130d061eb`（PR #74），研究截日為 2026-11-28（Asia/Taipei）。原候選 `819a776349e3f2430154295d296adcef0862cebed903f3d9ef9fc6a503df6217` 保留。本輪研究提交為 `01eb6d9530b634d3f916da8dcb8df1b655e77c14`，研究候選為 `a1593053647847e9f208f4c475489e97ba402a16575dfc45cb229973ba1fc793`。[原基準收據](census_method_decisions_production_receipt_v1.json)

## 原件與用途

- 發行人查核涵蓋 122 個固定待解鍵及 1 個既有通過鍵。44 個官方索引實際返回 38 份最新 PDF，6 個 HTTP 400 請求影響 17 格。Franklyn 的歷史原件第 2 頁把該礦床連到 `EL 6160`，iTech 最新精確版季度公告第 8–9 頁分別提供礦權權益與上市資訊，新增 `未上市公司=否`、`ASX 代碼=ITM`。礦權證據保留其權益語義，開發商欄等待核驗 Project 營運角色。Kalkaroo 的既有選值保留。[發行人逐格收據](census_issuer_current_verification_v2.json)
- 32 個 Inferred-only 目標復核 5 份原件、33 個數字位置。17 格缺足以綁定的估算有效日，18 格帶未獲准的 cutoff，12 格有化學基準問題，三類可重疊。Circle Valley 的 June 2023 公開月份仍缺同一聲明的估算有效日。Aileron 原標題的 April 2026 月份得到原件定位，仍有 Nb₂O₅ cutoff。Barkly 歷史聲明的 `430 ppm NdPr` 保留，公式與 MCDA 沿用核准政策。[JORC 原件逐格重播](jorc_resource_evidence_replay_v1.json)
- Barkly 官方 2026-11-27 更新的資源表第 5 頁原報 `205 Mt`、`2,100 ppm TREO`、`420,000 t TREO`，cutoff 為 `570 ppm MREO`。三個原表精確候選保留欄、列、bbox、單位、聲明、來源 SHA 與時間錨點，可由網站的原報審閱區查閱。歷史表沿用原本的主欄顯示優先順序。此表的候選資料保留獨立的來源版本與門檻。[版本化原表設定](../../config/research_profiles/resource_table_geometry_review_v5.json)
- Luni 的同一份 ASX 原件於 2026-11-18 明示公布有範圍的 PFS 結果。既有日期化里程碑角色採用此發布事件，區分原件另列的月份粒度完成時間。六個同 SHA 原件錨點與 Project 範圍經重播。31 格逐格保留事件類別、Scope、日期及證據。[里程碑綁定](../../config/research_profiles/development_milestone_bindings_v6.json) · [里程碑逐格收據](census_milestone_recovery_receipt_v1.json)
- Wolverine 同一聲明 Table 2 與 Table 5 的 Dy₂O₃ 仍有互不重疊的印刷精度區間。另行回查發行人公告及年報，保留兩版及缺少明確更正的原因。原衍生選值維持研究阻擋。[Wolverine 兩表衝突](census_wolverine_dy2o3_review_v1.json)

## 固定來源與工程變更

`au_ree_census_evidence_fill_v5.json` 使用相同內部 profile ID、93 案登錄、51 欄、原選值和 MCDA 政策。來源清冊 SHA `d459f4ffc00ed3b07032941dfff05cc62c36e20a5db26a0566bab39083b13a8c` 核對原有 155 個捕捉及三份新增證據，共 158 個捕捉、153 個唯一來源 SHA。`resource_bindings_v7.json` 沿用。新版文字、礦床及展示綁定重新固定在同一清冊。原件保存於 CAS，新候選的重播閉包包含 Release manifest，共 361 件。[現行研究入口](../development/CURRENT.md)

`research compare --net-change-only` 可獨立回報實測增量，舊有 `+10` 欄位依原呼叫相容性保留。24 支工具實際盤點 21 支保留、3 支同位元封存。56 份可取得的既有本地封存清冊經 SHA 核對，封存的三支工具無直接閉包依賴，原指令於固定 Git ref 實際恢復執行。Frozen 完整性改由 `main` push 或既有手動驗證觸發。F5 遠端設定仍缺可用的已核准 S3 設定與身分，現行環境也未安裝對應 AWS CLI。[作業收據](../development/operations_receipt_r75.json) · [檔案生命週期](../development/file_lifecycle_r75.csv)

## 逐格查核與研究增量

| 指標 | 基準 | 本輪 |
| --- | ---: | ---: |
| 母體 | 93 案 × 51 欄 | 93 案 × 51 欄 |
| 科學 Census 有值格 | 1,206 | 1,210 |
| 已核驗描述 | 71 | 76 |
| 主要 Census 展示有效格 | 1,240 | 1,244 |
| 正式科學格 | 40 | 40 |
| R1／S1 正式可比較 Project × Criterion | 7 | 7 |
| 完整 R1＋S1 案 | 2 | 2 |
| 六構面完整案 | 0 | 0 |

Franklyn 的 ASX 代碼從登錄快照升為已驗證描述，顯示文字仍為 ITM。一格上市狀態與 Luni 的里程碑、代碼及類別共填入四個空格。三個專案摘要同步反映其原件清冊增加。正式科學格仍含 21 格原報、19 格衍生。四種 R1 政策的可比較 R1 案數為 5／4／3／3，與 S1 完整重疊為 2／2／1／1。獨立 Oracle 比對 18 筆排名和 24 個敏感度結果。

475 個固定鍵均重跑。發行人 122 個固定鍵中兩格經核驗、120 格仍有逐格受阻原因。另核對原已通過的 Kalkaroo。JORC 32 格均有原件處置。里程碑 31 個固定鍵中 Luni 一格通過、30 格仍待合格證據，另外兩個 Luni 描述欄由同一核驗事件投影。原始漏斗中 367→364 受阻、40→40 未通過、1→1 未執行、22→22 正式科學、19→19 原件展示、26→29 已驗證描述。獨立查核證實 Wolverine 的原件內兩表衝突後，受阻口徑由 368 降至 365。各格保留原與新關卡、日期、來源用途與實際處置。[475 格與 185 個重點鍵收據](census_evidence_production_cohort_receipt_v1.json)

4,743 格差異中，4,267 格完全相符，468 格只更新血緣收據，4 格新增核驗屬性，3 格改變展示值，1 格改變資料狀態。逐格比對、出處與版本指紋保存於候選收據及其差異包。[研究差異與輸出指紋](census_evidence_production_release_receipt_v1.json)

## 驗收與工程成本

| Gate | 結果 | 證據 |
| --- | --- | --- |
| F0 | PASS | 93 案固定登錄與新版本研究輸入。 |
| F1 | PASS | 153 個來源 SHA 逐件讀回，158 個捕捉各有合格時間判定。 |
| F2 | PASS | SQLite 有 58 筆候選、42 筆核驗與 36 筆正式選值。獨立 Oracle 核對四組 MCDA。 |
| F3 | PASS | 重建 93×51 科學 Census，完成 4,743 格差異。 |
| F4 | PASS | 雙 CAS 各驗八項科學產物，另重跑 475 格漏斗，收據逐位元一致。 |
| F5 | BLOCKED | 缺已核准的外部儲存設定及 AWS CLI。遠端讀回、重播與回滾尚未執行。 |

同一主機的基準與本輪建置為 27.31／28.60 秒，峰值 RSS 為 95,496／95,696 KiB。兩次冷重播耗時 32.72／33.27 秒，峰值 RSS 為 95,116／95,112 KiB。冷重播使用獨立程序及不同 inode 的 CAS，Linux 檔案頁面快取未清除。

本機固定程式版共 589 項測試通過。主測試執行 583 項，另將其中因清冊設定跳過的 6 項，讀回 5 份固定原件並單獨通過。主測試耗時 293.26 秒及峰值 RSS 205,672 KiB，原件補測試 1.65 秒。固定 475 格雙份稽核合計 25.76 秒，峰值 RSS 131,648 KiB。

同一 `src/` 範圍的 AST 掃描得到 96 個模組、503 條內部相依、0 個循環相依、0 個跨模組私有符號相依與 4 組完全重複，兩版結果一致。函式數由 1,447 增至 1,456，分支分數第 90 百分位由 19 增至 20，最大值為 49。三支工具移至封存路徑，重新執行成功，完整生命週期按原 Git tree 記錄。未刪除原件或正式歷史成果。[作業收據](../development/operations_receipt_r75.json) · [檔案生命週期](../development/file_lifecycle_r75.csv)

Chromium 在兩個研究候選間實測切換、雙語、篩選、排序、下載與證據開啟，驗證 Barkly 三筆審閱證據、既有主值及候選發布防護。歷史審閱 123 筆保留，新原表增加三筆。擴充欄為 55／837 格，核心展示 1,240→1,244 格。瀏覽器耗時 20.66 秒，峰值 RSS 307,828 KiB。候選公開清冊 SHA 為 `eaaaa76f493dbd54e024054cf948db622687b6a364e453401bc6a2b9644ca60c`。[網站指紋與收據](census_evidence_production_release_receipt_v1.json)

## 重現本輪

以研究收據的固定程式版本、清冊和候選驗收產物恢復 CAS，按現行入口執行 `research replay --offline`。用兩個研究建置目錄執行 `research compare --net-change-only`，逐件核對比較收據所列的輸出 SHA。網站兩個候選配合 `resource_statement_review_v4.json`、`resource_table_geometry_review_v5.json`、`production_forecast_bindings_v4.json` 及既有的原報與官方地理資產重建。475 格合併收據由 `tools/audit_production_cohort.py` 接入兩份原漏斗及三組獨立工作集產出。歷史研究原件時序與獨立遠端還原的狀態分別記錄。[現行重播指令](../development/CURRENT.md) · [候選研究收據](census_evidence_production_release_receipt_v1.json) · [PR #75](https://github.com/lleeoo0611-stack/AU_REE_V3/pull/75)
