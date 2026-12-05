# R314 NdPr 的原件表頭與分類列查核

截日 2026-12-01（Asia/Taipei）。**新增有值 0 格，網站原因改判 0 格，診斷關卡改判 3 格。** 展示 1,667／4,185 格，91 筆正式值、9 個 MCDA 比較鍵、2 個完整 R1＋S1 案。尚有 1,530 格的阻礙未能歸為缺資料或主機阻擋。

兩份 CAS 各讀回 202 份 PDF、8,710 頁，涵蓋 76 個缺格。NdPr 候選位置 287 → 255。在原件版面上辨識帶分區名稱及百分比的分類數值列，將後續表、儲量表與公式列分開。按專案計新增 30 個列定位、解除 109 個錯誤或未確認的連結，共 20 案的列定位改變。九頁無原生文字，OCR 保留一頁沒有可讀文字。獨立 PyMuPDF 及雙 CAS 核對三份原件的精確座標。

| 專案 | 核對到的原件與首道關卡 |
|---|---|
| Cowalinya | p17 全區 Inferred 原件列的兩項成分為 43.4、170.5 ppm。外部比較表列 214 ppm 的公開線索未能取得原件，其主機 robots 回傳 503。原報 242 ppm 屬四氧化物合計。 |
| Koppamurra | 2026 發行人原報的資源列兩項成分可以重讀，政府版次直接列 0.0167%。當前缺截日前同版證據。2021 原件的公式屬舊估算，已核 SHA 的 18.2 MB 暫讀原件尚未存入持久 CAS。 |
| Lyons 12&13 | 重讀 Inferred 列 0.15%。2022 年鑽孔附表的氧化物定義尚未與 2023 年估算同一模型綁定，2023 年鑽孔公告連結回傳 404。 |
| Nowie、Goschen Area 1 | Nowie 的原報分母為原地重礦物，Goschen 的表列屬重礦物儲量百分比。兩案都缺同一資源口徑的 NdPr 合計。 |

首道關卡為 LOCATOR 44 格、RESOURCE_STATEMENT 13 格、MATERIAL_BASIS 6 格、FORMULA_INPUTS 6 格、PROJECT_SCOPE 4 格、PUBLICATION_DATE 2 格、CHEMICAL_BASIS 1 格。距新增 50 格目標差 50 格。若取得對應證據，Cowalinya、Koppamurra、Lyons 各有 1 格可續查，目前已確認可採納 0 格。[Cowalinya 原件](https://announcements.asx.com.au/asxpdf/20231003/pdf/05vm5l8tqfcgzg.pdf#page=17) · [Koppamurra 原件](https://announcements.asx.com.au/asxpdf/20260625/pdf/070zynmdxyzqzd.pdf#page=8) · [Lyons 原件](https://wcsecure.weblink.com.au/pdf/LNR/02729838.pdf#page=1)

同原件掃描耗時 45.21 秒，更新後兩份 CAS 分別 43.36／43.12 秒。峰值 RSS 137.3 → 137.2 MiB。雙離線冷重播 124.5／124.8 秒，六件產物指紋相同。Chromium 桌面與手機通過，單元 1,108 通過、134 個環境條件式測試跳過。F2、F4、F5 BLOCKED，F0、F1、F3 本輪未重跑。模組依賴與複雜度持平，明細見收據。

[逐格原件及關卡](census_ndpr_resource_panels_r314.json.gz) · [輪次摘要](round_summary_r314.json)
