# R84B V2 原件逐格重演

主範圍 662 格，現行規則可採 0、規則拒絕 68、值未獲證實 162、衍生輸入未通過 348、正式來源缺件 84。擴大範圍 396 格，現行規則可採 0、規則拒絕 41、值未獲證實 326、衍生輸入未通過 29、正式來源缺件 0。1,058 格逐格處置，無未執行格。決定清單有 **9 項**。兩套 CAS 已執行 **218 項**替代方案檢查，截至固定原件可證實解鎖 **0 格**。 [逐格清冊](v2_replay_r84_v1.csv.gz) · [決定清單](v2_replay_decision_list_r84_v1.json)

以 R83 的實際 Census 判定擴大範圍，排除基準清冊原列為空值、R83 已有值的 79 格。27 案的 V2 資源原件在歷史清冊中有 24 案入列，R83 實際有 25 案，差異來自 Yttria 的封存原件入列。仍缺 Splinter 與 Mt Stirling–Yttria 的特定 V2 原件。兩套本機 CAS 各讀回 140 個對照 SHA，其中 134 個屬於現行來源清冊。 [V2 基準](census_v2_recovery_baseline_v1.csv.gz) · [R83 候選](census_mre_diagnosis_release_manifest_v1.json)

- **Kennedy**。V2 採 325 ppm cutoff 的 150 Mt、1,000 ppm TREO。原始公告也明列 475 ppm cutoff，對應 88 Mt、1,200 ppm TREO。前者雖是公告主標，原件仍把兩個 cutoff 列為報告門檻。即使選用 325 ppm，R83 清冊仍缺可供重述連結的原始公告版次。
- **Dubbo**。V2 將原表分列的 0.74% TREO 及 0.14% Y₂O₃ 相加為 0.88%。2025 與 2018 的原表讀值一致。試算放開重述日期後，仍缺核准 cutoff，Measured＋Inferred 的組合也未達現行規則。
- **Sandy Mitchell**。V2 的 0.034% 對應原件明列的 340 ppm TREO。1,957 ppm 才是 Monazite Equivalent 的 cutoff。原件將兩者分列。 [原件與關卡證據](v2_replay_decision_list_r84_v1.json)

維持方案已對 109 個直接拒絕格執行現行診斷，連結到 173 個經去重的衍生格。每個直接拒絕格各跑兩種替代方案。98 項有足夠原件可判定仍無增量，120 項查到尚未具備的必要前提，完整方案解鎖數維持 **BLOCKED**。例如 Donald 同版確實證明 MIN5532 Phase 1 的 BFS 已完成，現行階段用途缺 BFS 對應；Yangibana 的 Stage 1 DFS 有原始日期，仍需整體專案範圍證據。現行規則可採而僅缺擷取的工程待辦實證為 0 格。 [方案狀態](v2_replay_decision_list_r84_v1.json)

兩次獨立讀回的逐格 CSV 位元組相同。本機解析、比對、寫出分別為 28.58、2.11、0.09 秒，總計 31.11 秒，峰值 114.7 MiB。正式 Census、MCDA、網站沿用 R83 候選科學產物。F0–F4 沿用 R83 的驗收證據，本輪未重跑全候選。F5 維持受阻。初版診斷提交的 Static、Exact resource integration 及 Development governance 均通過，後續收據提交的 CI 以 PR 紀錄為準。 [輪次摘要](round_summary_r84b.json)
