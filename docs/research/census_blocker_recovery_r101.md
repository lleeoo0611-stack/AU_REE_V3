# R101 Census 逐案阻礙與原件補值

以 main `167c09f230c9d5ee2afbfb891b2a18bbd8336d6c` 為基準，截日維持 2026-12-01（Asia/Taipei）。R101 候選為 `b0166976ba9ea789561d3c681dcc51ed1af9e4e2c62337e887f8a8c58d1af12a`。R100 的所有既有值經逐格比對均保留。

| 指標 | R100 | R101 | 增量 |
| --- | ---: | ---: | ---: |
| 候選網站 51 欄有值 | 1,496 | 1,509 | 13 |
| 封存 Census 51 欄有值 | 1,452 | 1,464 | 12 |
| 原報證據區數值 | 19 | 27 | 8 |
| 正式科學值 | 91 | 91 | 0 |
| MCDA 可比較鍵 | 9 | 9 | 0 |
| 完整 R1＋S1 樣本 | 2 | 2 | 0 |

以現有原件快取讀取 110 份不同 SHA 的 PDF，共 4,596 個物理頁。依 R100 尚待補值的 9 案和其餘 45 案逐案稽核，8 案有新增結果，其中 5 案補主表，3 案新增原報證據。Cape／New Goldfield、Caralue Bluff、Mt Craig／Morgans Creek 及 North Dam 各有 3 格探勘階段描述，來源為原件明載的活動。Coburn 封存年報第 85 頁有同時涵蓋 Amy South 和 Amy North 的原報 1,606 Mt，並以獨立原報證據保存重礦物組成的 22% zircon。Avonbank 政府文件有 490 Mt 與 4.0% THM、Fingerboards 有 1,170 Mt 與 0.05% TREO＋Y₂O₃、Luni 有 220 Mt、1.0% Nb₂O₅ 與 10.8% P₂O₅。原報口徑依各自材料、日期與範圍獨立呈現。

| R100 未補、R101 仍待證案 | 具體阻礙 |
| --- | --- |
| Euston | 已讀到官方附件載有 43 Mt 和 14.3% HM。附件待納入固定來源清冊並核查時間資格。 |
| Gilberton | 可讀資源聲明是金礦資料，仍缺同案稀土或可用重礦物資源聲明。 |
| Kalkaroo | 原件是銅金資源，另一處 REE 提及距案址約 36 公里，仍缺同範圍證據。 |
| Mt Stirling | Yttria 的證據有獨立專案範圍，仍缺 Mt Stirling 專屬資源表。 |
| Splinter | WAMEX A109432 第 72 頁是歷史線索。標準公開取件的 robots 請求回傳 HTTP 403，尚未取得原件。 |

[54 案逐案原因、來源、欄格與重播](round_summary_r101.json) · [固定對照清單的阻礙分布](blocker_forecast_r101.json)

建置沿用 `DocumentCache`、原件表格定位、發行人探勘證據驗證，以及 Source Manifest 和 Temporal Gate。公開取得完全沿用現有模組。使用 [研究設定 v16](../../config/research_profiles/au_ree_census_evidence_fill_v16.json) 執行現有 `research build`。依 [R100 展示建置](census_resource_display_r100.md) 執行 `research build-display`，改用新的候選封存索引並指定 `--table-geometry-review config/research_profiles/resource_table_geometry_review_v13.json`。兩種預覽的清冊指紋各自保留，可透過版本選單切換。

完整科學建置耗時 74 秒，峰值 RSS 約 123.5 MiB。兩次離線冷重播約 86／84 秒，八份科學產物指紋相同。兩次獨立展示建置亦得到相同網站指紋。Chromium 驗證 51 欄、原件證據、原報證據區及 R100 版本切換。F0–F4 PASS，F5 因缺獨立故障域維持 BLOCKED。程式碼沿用現有實作，未增加模組、相依或重複解析邏輯。
