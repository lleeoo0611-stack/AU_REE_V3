# R90 Census 補值與公開來源取得

截日維持 2026-11-30（Asia/Taipei），基準為 R89 `d67644e6…`。本輪候選為 `8dc85586b96d0455736a8db4ccb47c3c4e6cbb20a262fecde096676409320185`，固定科學編譯提交 `65f8971518eefe62e51d1f36fbe19d9d9cf230b5`。[輪次收據](round_summary_r90.json) · [原件、差異與重播收據](census_source_coverage_r90_v1.tar.gz)

| 指標 | R89 | R90 |
|---|---:|---:|
| Census 與網站 51 欄有值格 | 1,435 | 1,441 |
| 正式科學格 | 85 | 91 |
| 原始觀測／核驗／選值 | 84／67／61 | 88／71／65 |
| 已核驗描述 | 265 | 265 |
| 可比較 Project × Criterion | 9 | 9 |
| 完整 R1＋S1／六構面案例 | 2／0 | 2／0 |
| 固定 1,180 工作格通過／受阻／失敗／未執行 | 144／1,026／10／0 | 150／1,020／10／0 |

Splinter Rock 原件第 2 頁、Table 1、1,000 ppm TREO 截點的 Indicated＋Inferred Total 明列 682 Mt 及 Pr₆O₁₁ 64、Nd₂O₃ 226、Tb₄O₇ 3、Dy₂O₃ 14 ppm。Tb₄O₇ 的單位數曾與相鄰欄黏連。修正核定表格切分後，透過原有同範圍、同列全礦分母與精度規則得到四個氧化物質量 43.648、154.132、2.046、9.548 kt，以及 NdPr 197.780 kt 和四磁性氧化物合計 209.374 kt。獨立 Poppler 與 Decimal Oracle 符合全部六格。其餘 4,737 格的值與科學血緣一致。MCDA 的準則、完整矩陣及所有排名與敏感度在各版本血緣重新識別後一致。[發行人原件](https://announcements.asx.com.au/asxpdf/20240529/pdf/06417k4y9k396s.pdf)

公開來源入口實測 3 次 HTTP 200。Playwright 渲染西澳 MINEDEX 目錄，HTTP 讀取同目錄的公開 CKAN API 與 Geoscience Australia 圖層目錄。MINEDEX 登錄 CC BY 4.0 及八種資料入口。真實來源回應與 DOM 分別依 SHA 保存及離線讀回。三次均晚於原封存擷取截止，保留為尋回線索。研究清冊仍為 257 個合格 SHA。拒絕存取、CAPTCHA 及限流的停止路徑已測試。[執行方法](../development/CURRENT.md#公開來源尋回) · [MINEDEX](https://catalogue.data.wa.gov.au/dataset/minedex-dmirs-001)

93×51 全數列入證據盤點。剩下 3,302 個未填格中，1,040 格已有既往逐格診斷，2,262 格完成路由盤點，逐格原件擷取仍待執行。增益為 1 案 6 格，低於 25 案 150 格目標。固定工作表的主要阻礙為 Project / Scope 歸屬、表內衍生運算所需輸入、原始估算與重述的版次關係。[阻礙預報](blocker_forecast_r90.json)

F0–F4 通過。868 項本地固定來源測試全數通過。兩份本機 CAS 的八個科學產物逐位元一致。Chromium 驗證了新舊候選選單、六格之一的原件證據與候選警示。F5 仍待獨立故障域，網站候選供驗證。可由證據包中的補充 CAS 物件、既有來源 CAS 及固定提交的 Git 封存物件重建。Git 封存物件的 SHA 須與候選清冊一致。網站 JSON 由 `research export-web --compact-mcda` 重新產生，並以收據中的網站清冊 SHA 查核。

本地候選建置 85.9 秒，雙冷重播經過 101.6 秒，程序峰值 RSS 約 266 MiB。AST 最大分支 49、重複組 4、循環及跨模組私有引用皆為 0。正式模組相依 764 → 769，`src` 與 `tools` Python 淨增 232 行，其中 `tools` 淨增 0。
