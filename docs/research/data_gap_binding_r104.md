# R104 Census 資料綁定缺口

## 逐格結果

以 R101 固定的 641 格、88 案為母體，並核對 R103 的 93×51 候選投影。研究截日為 2026-12-01（Asia/Taipei）。641 格都有處置，609 格仍受阻，32 格屬指定缺件範圍，新增格與重分類皆為 0。逐格核對保留 1,525 格既有展示值。封存 Census 1,464 格、正式科學值 91 格、MCDA 9 個可比較鍵及 2 案完整 R1＋S1 均沿用封存結果。兩份本機 CAS 的處置表、Census 投影及收據逐位元相同。來源 Gate 驗證 99／291 個清冊版次，192 個版次缺原件或證明。完整建置在讀取 ASX 名錄收據時停止。[工作清單](data_gap_worklist_r104.csv.gz) · [逐格處置](data_gap_disposition_r104.csv.gz) · [驗證收據](round_summary_r104.json)

| 任務 | 處理格 | 結果 |
| --- | ---: | --- |
| T1 專案範圍 | 144 | 76 格可讀相關原件。礦權、別名及章節證據需與指定欄位用途相連。 |
| T2 衍生輸入 | 179 | 152 格原標缺公式輸入，27 格原標未報。13 格重定位到原選值列。核對封存選值後，3 格改記用途投影待驗，2 格改記印刷精度衝突。 |
| T3 估算時間 | 68 | 查核原件表題、註腳、明確表格引文及 C-8，尚無新增日期通過同聲明核驗。 |
| T4 座標 | 64 | 查核官方版次、角色、名稱和礦權範圍，並執行 G-15 路徑。保留兩個已有座標格。 |
| T5 量測基準 | 66 | 50 格可回讀相關 PDF，仍缺同表的完整化學或材料基準鏈。 |
| T6 原件定位 | 33 | 2 格通過同頁唯一定位，仍缺能支持用途的研究與期間證據。 |
| T7 來源 | 58 | 26 格屬上市狀態欄，H-16 的資源及組成用途不適用。32 格在指定的禁止補抓範圍。 |
| T8 其他重跑 | 29 | 重跑既有欄位用途驗證，尚無新增准入。 |

## 下一關分布

609 格仍受阻。公式輸入 147、專案範圍 144、估算日期 68、官方點位 64、化學基準 50、原件定位 31、既有未報 27、材料基準 16、用途選值 15、索引 13、公告 13、事件日期 10、上市狀態 5、JORC 類別 4、印刷精度衝突 2。Fingerboards 的 NdPr 年產與產品格定位到發行人就業指南第 5 頁，仍缺適用的工程研究與期間。Wolverine 的 Dy₂O₃ 與 Y₂O₃ 同聲明表格有互不重疊的精度區間。Redlings 和 Splinter Rock 均有已選的組成輸入，適用公式與既有 Census 欄位的關係留在逐格收據。[阻礙預報](blocker_forecast_r104.json)

## 本輪不補抓的缺件

- Splinter 共 28 格，V2 指向 WAMEX A109432 第 72 頁。原件 SHA 為 428c8f759ec2f4dc393177f0fccce12cc96c9b1359638d003f7ea30b6d388df7。[WAMEX 原件登錄](https://wamex.dmp.wa.gov.au/Wamex/Search/ReportDetails?ANumber=109432)
- Fingerboards 共 4 格，歷史線索指向 Austrade 2026 年 3 月資料，仍缺受控資源證據的同版精確綁定。[Austrade 資料入口](https://international.austrade.gov.au/content/dam/austrade-assets/international/documents/reports/critical-minerals/australian-critical-minerals-prospectus-march-2026.pdf)
