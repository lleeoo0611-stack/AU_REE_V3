# Census 發行人原件重讀與型別化採納

研究截日為 2026-11-28（Asia/Taipei）。固定 R77 對照 `76019e1f3d269aa3d90ece61f488b5de8badad00cfbe27fec6244876b8950f81`。R78 研究候選為 `4deb8bd7ce2e6ffa46eabeffc07b07b83d758d90325d3f252b447625f70354ad`，封存程式 `4e456b900dca552e3795893eb8972b346e24bf84`。F5 維持 BLOCKED。[整合收據](census_original_reread_release_receipt_v1.json) · [候選 manifest](census_original_reread_release_manifest_v1.json) · [PR #78](https://github.com/lleeoo0611-stack/AU_REE_V3/pull/78)

## 科學與展示變化

| 指標 | R77 | R78 |
| --- | --- | --- |
| Census 有值 | 1291 | 1351 |
| 候選網站 51 欄有值 | 1323 | 1390 |
| 已核驗描述與位置 | 170 | 212 |
| 正式科學值 | 43 | 46 |
| 目的專屬不適用 | 0 | 0 |
| MCDA Project × Criterion | 7 | 8 |
| 完整 R1＋S1 案 | 2 | 2 |
| 完整六構面案 | 0 | 0 |

原有 43 格正式科學值逐格保留。R78 科學值共 30 格原始正式觀測及 16 格衍生值。SQLite 候選／已核驗／正式選值由 64／44／38 增為 67／47／41。Redlings 新增一個 R1 鍵，S1 缺符合用途的同聲明輸入，兩案排名面板、權重和門檻維持既有版本。獨立比較驗證七組方法旗標對照。逐格比對 4,743 格。[逐格差異](census_original_reread_delta_v1.tar.gz) · [獨立 MCDA Oracle](census_original_reread_mcda_oracle_v1.json)

## 2,500 格 V2 歷史對照

| 指標 | R77 | R78 |
| --- | --- | --- |
| 原值對照相符 | 805 | 822 |
| 原件支持的更新 | 504 | 543 |
| 參照或格式差異 | 11 | 20 |
| 仍空白 | 1180 | 1115 |
| 不適用 | 0 | 0 |

1,180 個固定原空白鍵的工作分類，初始為 `3b` 834、`3c` 265、`1` 81，結案為 `3c` 861、`3b` 175、`1` 79、`RESOLVED` 65。已回填或可展示 65 格。實際執行狀態為 `BLOCKED` 940、`NOT_RUN` 175、`PASS` 65。175 個仍未執行的驗證保留 `NOT_RUN`，本輪逐格處置清冊已覆蓋全部 1,180 格，尚未執行歸零目標為 `BLOCKED`。[始末清冊](census_v2_reread_ledger_receipt.json) · [逐格處置](census_v2_reread_dispositions.csv.gz) · [剩餘格](census_v2_reread_residual.csv) · [增補母體](census_v2_reread_supplemental.csv)

尚未解決的首個關卡為 `ORIGINAL` 705、`COLUMN_ROLE` 334、`CUTOFF` 43、`SCOPE` 33。尚未執行的用途按欄族為 `stage` 65、`resource` 59、`deposit` 38、`forecast` 13，按首關為 `ORIGINAL` 103、`COLUMN_ROLE` 58、`CUTOFF` 14，欄位以 `development_stage` 23、`has_treo_resource` 23、`development_stage_category` 21、`development_stage_code` 21、`deposit_type` 20、`deposit_type_code` 18、`contained_treo_kt` 15、`treo_grade_pct` 11 為主。原件核讀觸及 263 個目標 SHA。實際核對 253 份相符 bytes，成功讀取 252 份，涵蓋 11,124 個物理 PDF 頁及 93 個原生資源列。OCR 處理 12 頁，其中 9 頁產生候選文字。1,180 個固定鍵至少重讀一份來源。[逐格原件證據](census_v2_reread_evidence.json.gz)

最終來源清冊 `9768cbdb955e50bb344e819c7467ddb8a2c1bce062be58445d594ba75af56bba`。涵蓋 241 個唯一來源、260 筆擷取，229 筆符合時間，211 個唯一來源符合正式建置的時間資格。R77 基準為 194 個唯一 SHA、201 筆擷取。[來源清冊](census_original_source_manifest_v1.json.gz)

## 原件與用途

- 發行人搜尋涵蓋 93 案。358 個公開請求有 347 筆取得、10 筆 HTTP 400、1 筆 503。該路徑實際讀了 166 次文件定位及 3,638 個發行人 PDF 頁。原件增補包有 46 筆經案別文字定位的擷取，其中 40 筆符合截日，6 筆候選。納入 R77 後，至少一份合格、近期且具名原件的案數由 16 增至 26。其餘 67 案的索引覆蓋、缺件與範圍問題按案保存。獨立 CAS 原件包重播產物逐位元相同。[發行人原件查核](issuer_current_pack_v1.json)
- 型別化路線讀回 230 份 PDF、2 份 HTML 和 10,962 個物理頁，核對 744 個屬性鍵。兩套獨立 PDF 讀取器對 13 項新增案別屬性均在同一物理頁找到原文及 Scope。D17 核准的開發商驗證仍只有 Balranald 1 案，其餘保留公司索引、案別或法律營運角色缺證。[型別化查核](census_original_attribute_reread_v1.json) · [獨立原件 Oracle](census_original_attribute_readback_oracle_v1.json)
- D15 新增 Mukinbudin、Achilles、Kenny 的官方礦權代表點，共 6 格。先前 24 個座標格及主證據逐項核對一致。Franklyn、Charley Creek South-East、Peak Charles 各有兩格仍缺符合用途的官方位置證據。預測核驗涵蓋 13 份 PDF、258 頁、17 個可查核情境及一筆拒絕情境。新增的 Charley Creek 年產展示保留 3,645 tpa、混合稀土碳酸鹽所含 TREO 的用語。Donald 約 7,100 tpa 依原件保留稀土元素精礦基準。[逐格 GIS、產品、年產與歸屬](census_original_context_r78_v1.json)
- 121 個缺選定 MRE 的歷史鍵涵蓋 6 案，逐案重讀 17 份原件及 901 頁。Redlings 的 11 Mt、1,130 ppm TREO 和 12,430 t TREO 通過正式選值。原件頁 2–3 的單位、資源類別、800 ppm 門檻和材料語境可追溯。獨立 Decimal 核對 11 Mt × 1,130 ppm = 12,430 t；Census 以核准單位存 11 Mt、0.1130% 及 12.430 kt。Sandy Mitchell 的 379.4 Mt 和 1,957 ppm MzEq 門檻保留在候選展示。Goschen 和 WIM 有物料分母差異，Yin 的同 cutoff 兩處 NdPr 含量仍有衝突。[資源聲明原件收據](resource_original_reread_receipt_v1.json)
- 決定 18 涵蓋的 26 份 SHA、41 案、115 既有鍵已逐項核對。兩個 V2 固定版本均讀出 11 份同版 blob，10 份另有同提交取得登錄，後者含 5 份 V2 產製的政府聚合。另有 1 份缺取得 URL，15 份缺固定 Git blob，5 份收據具備待審的同版證據。採納授權仍 BLOCKED，依賴此提案的正式格為 0，MCDA 排除此旗標為 NOT_RUN。既有 D4 仍獨立核驗政府資料版次。[時間原件審計](census_v2_temporal_archive_audit_v1.json)

## 驗收及工程成本

F0–F4 通過。兩份各自還原的本機 CAS 以序列執行冷重播，各核對八份科學輸出。兩側的網站資料、歷史回讀和固定 475 格也各自重算。Chromium 驗證新舊候選、雙語、搜尋、證據及正式指標隔離。本次可開啟 15 格發行人原文與頁碼。通過 654 項本機測試，跳過 0 項。F5 對獨立故障域的要求留為 BLOCKED。[雜湊、量測與測試](census_original_reread_release_receipt_v1.json)

| 實測路徑 | 耗時／峰值 RSS |
| --- | --- |
| R77 控制建置 | 32.82 秒／105.4 MiB |
| R78 建置 | 76.38 秒／106.1 MiB |
| R78 冷重播 A | 60.15 秒／106.0 MiB |
| R78 冷重播 B | 62.53 秒／105.7 MiB |
| R78 歷史原件回讀 A | 98.33 秒／133.7 MiB |
| R78 歷史原件回讀 B | 94.19 秒／133.8 MiB |
| R78 產生網站展示 | 57.11 秒／149.4 MiB |
| Chromium 候選互動 | 28.12 秒／327.8 MiB |
| 完全測試與原件套件 | 345.20 秒／193.1 MiB |
| 雙次 1,180 格證據查核 | 253.29 秒／264.4 MiB |

| 指標 | R77 | R78 |
| --- | --- | --- |
| Python 模組 | 98 | 100 |
| 靜態依賴邊 | 547 | 563 |
| 函式 | 1605 | 1668 |
| 依賴循環 | 0 | 0 |
| 跨模組私有引用 | 0 | 0 |
| 最大 AST 分支分數 | 49 | 49 |
| P90 AST 分支分數 | 19 | 19 |
| 跨模組重複函式組 | 4 | 4 |

本輪淨變動為 `src` +1,272 行、`tests` +1,193 行、`tools` +413 行。本機計時使用 CPython 3.12.14、SQLite 3.53.1。Linux 檔案頁快取未受控，部分路徑同時執行測試。來源與研究輸入母體不同，封存兩版的資源負載與計算耗時供查核。完整檔案處置與候選封存指紋可查詢。[檔案生命週期](../development/file_lifecycle_r78.csv) · [驗收收據](census_original_reread_release_receipt_v1.json)
