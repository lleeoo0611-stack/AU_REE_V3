# R192 Yttria 的 ASX 公告索引證據

從 GA8 的 ASX 2026 年官方公告表讀取 103 筆索引紀錄。兩筆在截止日前明確點名 Yttria。現有公告歸屬與時間規則採最新的 **2026-07-27**，索引列 `03118202`，標題是 “Yttria Aircore Program Discovers Two Major Gold Trends”。來源既保留官方索引的原始位元組 SHA，也記錄實際取得時間與原報公告日期。

4,185 格逐格比對，只有 Mt Stirling — Yttria 的最新公告格變動。展示有值 **1,464→1,465**，空白 **2,720**，待判定仍是 **1,766** 格。原有來源缺件的展示格藉官方索引取得足夠證據。這項資料的角色是公告目錄，資源、正式值 91 筆、MCDA 9 個比較鍵及 2 案完整 R1＋S1 均維持原結果。

候選 `8686508f6303196e29638817528c9588833215e6f420fc2bf1afa3a8fd87ab2c`，截日維持 2026-12-01（Asia/Taipei）。獨立 lxml 讀取原始公告表，核對兩筆具名日期與公告識別碼。雙離線 CAS 冷重播的六份產物逐位元一致，耗時 94.675／94.677 秒，峰值 RSS 467,332／461,492 KiB。桌面與手機、線上與離線均查看公告標題及原始索引連結。程式、測試與 workflow 位元組相同，重用已核驗的本機套件結果。

重播沿用原固定清冊與 R191 的 CAS 源件，加入 [公開索引取件收據](census_asx_archive_index_intake_r192.json)及該收據所釘的原始 HTML。合併的公開來源設定 SHA 為 `7e22ab5c7674929e7fc989d4d21840ec13fb1b3f6274d01b762d27cc36cbfee3`。設定在原同版 `annual_asx_archive_intakes` 加入新取件 SHA，使用既有 `--disclosure-bundle-sha256` 參數。F2、F4 及 F5 維持受阻。[取件計畫](census_asx_archive_index_plan_v1.json) · [差異](census_scoped_asx_announcement_delta_r192.json.gz) · [剩餘清冊](census_remaining_cells_r192.json.gz) · [阻礙預報](blocker_forecast_r192.json) · [輪次收據](round_summary_r192.json)
