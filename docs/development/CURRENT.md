# AU_REE_V3 現行研究入口

研究截日為 **2026-11-30（Asia/Taipei）**，R83 候選為 `3976ea48c524944df07bcce77a456ad02b926249d7a01c62a2a751779af6d1a9`，科學封存提交為 `e33845185d0a0eadf367638821c89b75f7b17542`。候選網站清冊 SHA-256 為 `4cdec68afb82a8a65ac7a7198476af4da6f0821f581286d3b7d6da18fc7ac017`。F5 維持 BLOCKED，現行結果供候選研究與網站預覽。[R83 報告](../research/census_mre_diagnosis_r83_20261130.md) · [不可變候選](../research/census_mre_diagnosis_release_manifest_v1.json)

| 執行角色 | 固定版本 |
|---|---|
| 截日、來源與研究設定 | [研究設定 v12](../../config/research_profiles/au_ree_census_evidence_fill_v12.json) · [固定來源取得清冊](../../config/research_profiles/acquisition_freeze_capture_edition_v1.json) |
| 資源與公式 | [原件綁定 v14](../../config/research_profiles/resource_bindings_v14.json) · [Census 組成公式](../../config/research_profiles/census_composition_formulas_v1.json) |
| 資源逐案與逐格清冊 | [27 案診斷](../research/mre_diagnosis_r83_v1.csv) · [1,180 格逐格驗證](../research/census_rolling_cutoff_audit_v3.json) · [阻礙預報](../research/blocker_forecast_r83.json) |
| 收據與工程變化 | [輪次摘要](../research/round_summary_r83.json) · [科學與網站驗證](../research/census_mre_diagnosis_release_receipt_v1.json) · [重播包](../research/census_mre_diagnosis_replay_v1.tar.gz) · [檔案生命週期](file_lifecycle_r83.csv) |
| 治理 | [規範 v3.4](au_ree_development_governance_v3.4.txt) · [方法決定索引](research_method_policies_v2.md) · [通用雙語原因碼 v2](reason_codes_v2.md) |

Census 有值 1,401 格，候選網站有值 1,435 格，核驗描述與位置 265 格，正式科學值 52 格。正式 MCDA 有 9 個可比較鍵，完整 R1＋S1 有 2 案。固定清冊為 110 PASS、1060 BLOCKED、10 FAIL、0 NOT_RUN。

R77–R82 延續原始封存。R83 原件使用相同的取得清冊及截止時間。依研究收據的補充 CAS 物件與封存程式還原候選並核對 SHA，使用兩份已核驗的本機清冊執行冷重播。F0–F4 通過。

R84A 維持 R83 的凍結研究。在新建候選網站目錄中，以 `research build-display --web-out … --compact-mcda` 產生現行、嚴格兩個 MCDA 比較面板與數值附表。保存該次網站清冊 SHA，使用原清冊重播已封存網站。

## 每輪固定流程

1. 開工時固定研究截日、封存候選、工作格主鍵及輸入 SHA。根據上一輪阻礙預報集中處理研究方法授權。按現行決定自動採納可核驗證據，逐格保存最終狀態、阻礙關卡和實際原因。
2. 收尾時依每個 `blocking_reason` 統計仍有阻礙的格，保存 `docs/research/blocker_forecast_rNN.json`。需要研究者決定的類別列出受影響格數、兩至三個可回讀的 SHA／頁碼／引文、維持與調整方案，以及各方案的條件式格數估算。缺件與取得路徑另記，預報估算與實際增量分開。
3. 開發中執行受影響的單元及原件測試。重用已驗證的中間產物時記錄其輸入與輸出指紋。準備合併時集中執行一次 F0–F4、雙 CAS 冷重播、完整測試、獨立 Oracle 和 Chromium 版本回歸。記錄執行次數、經過時間、驗證結果及提交；後續變更按影響範圍補驗。
4. 保存 `docs/research/round_summary_rNN.json`。平行工作單元以小寫字母標識，例如 `round_summary_r84a.json`。CI 檢查固定欄位及狀態；已執行的 CI 結論附受驗提交和實際 Actions 連結。主線合併後的 CI 以 GitHub 紀錄核對實際合併提交。
5. 依 v3.4 檢查完整阻礙清冊。剩餘阻礙全部屬於資料缺口（`DATA_GAP`）或主機阻擋（`ACCESS_BLOCK`）時才結束本輪的持續解鎖流程。用途相符且已有可採納證據的項目繼續處理，規則限制與工程阻礙繼續列入待處理清單。
