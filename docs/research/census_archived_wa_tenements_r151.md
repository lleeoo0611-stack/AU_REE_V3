# R151 西澳封存礦權的 Census 代表點

研究截日 **2026-12-01（Asia/Taipei）**。候選 `0194fe329a7e559f07a1f4eb4cdc12077ba8c3f1d1b60c8bf6565e8c4658f304`。核對 93 案、4,185 格，展示有值 **1,349 → 1,350**。新增 Coondina 歷史探勘案的礦權邊界代表點 **南緯 21.908333°、東經 119.4°**，資料版次為 **2025-07-25**。

以既有公開來源模組取回西澳政府的兩份封存 ZIP，SHA-256 均與固定來源清冊一致。2025-07-25 的 GDA94（EPSG:4283）原件為 `f45f27a7d469cc71c57819461a1b5e9594ef67440a87adb8deb68a9cb467f278`（7,379,234 bytes）。2026-09-10 的 GDA2020（EPSG:7844）原件為 `0caf2754da4e2a4854fa2e8b2e450ed0585f75de985e1a393a24c590df4f3c90`（9,277,003 bytes）。重播使用原有固定收據核驗兩份歷史版次，將本次重新下載收據另外保存。[2025 封存](https://web.archive.org/web/20250727065548id_/https://warsydprdstadasc.blob.core.windows.net/downloads/dasc/Dynamic/Tenements/CurrentTenements_shp.zip) · [2026 封存](https://web.archive.org/web/20260911005540id_/https://warsydprdstadasc.blob.core.windows.net/downloads/dasc/Dynamic/Tenements/CurrentTenements_GDA2020_shp.zip?ts=20260911085537)

| 專案 | 核驗結果 |
|---|---|
| Coondina 歷史 MinRex 探勘 | 發行人原件第 1 頁確立 E45/4266。2025 版有唯一登錄圖徵，狀態 LIVE。 |
| Redlings | 2026 版有全部七個圖徵，其中五筆為 PENDING，保留待核驗。 |
| Cowalinya | 2026 版的三筆清單缺 E63/2145。 |
| Peak Charles | 2026 版找不到六筆核對圖徵，既有 2025 版同樣缺完整清單。 |

沿用 G-15 的計算方法，在澳洲 Albers 等積投影（EPSG:3577）算礦權邊界中心，再轉為 WGS84。Census 標明礦權代表點、資料版次及礦權號。獨立驗證直接讀取 ZIP 內的 DBF 及 shapefile，另行以多邊形公式重算中心，與展示座標吻合。既有座標維持原值；正式值 91、MCDA 比較鍵 9、兩案完整 R1＋S1 保持一致。[MinRex 原件](https://announcements.asx.com.au/asxpdf/20230214/pdf/45llvn7wbyt6zt.pdf)

兩份離線 CAS 重播六種產物逐位元一致，耗時 95.407／95.506 秒，峰值 RSS 441,928／448,396 KiB。1,019 項測試中 894 項通過，125 項為環境選配跳過。Chromium 桌面及手機核對座標、版次與來源。靜態內部依賴 944 → 946，循環 0、最大 AST 分支 49、跨模組重複群組 4，`tools/` 淨增零。

尚空白 **2,835 格**，1,717 格待證據綁定、444 格待欄義、540 格列資料缺口、134 格列主機阻擋。F2／F4 的正式重播仍缺固定來源，F5 仍欠獨立備份故障域，F0、F1、F3 的最新正式完整情境未執行。

[固定計畫與來源](census_archived_wa_tenement_plan_r151.json) · [重播來源套件](census_public_disclosure_intakes_r151.json) · [逐格差異](census_archived_wa_tenement_delta_r151.json.gz) · [輪次摘要](round_summary_r151.json) · [阻礙預報](blocker_forecast_r151.json)
