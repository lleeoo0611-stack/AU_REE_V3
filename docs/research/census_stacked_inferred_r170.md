# R170 Sandy Mitchell 跨列 Inferred 資源欄

新版 Census 有值從 1,416 增至 **1,418／4,185 格**。Sandy Mitchell 的原報 **9,842 kt** 以精確單位換算展示為 **9.842 Mt**，同列的全礦石 **340 ppm TREO** 保留原值。研究截日維持 2026-12-01（Asia/Taipei），候選為 `da0ab792e53536e8ad7c9b847f2a3a161e33bbf0d5b1653225f595eb9e853489`。

原件第 55 頁的 2026-09-22 聲明將 `Inferred` 與 `Resource` 印在數字列上下。程式要求同 SHA、同物理頁、同版已核驗估算日、三類原報資源列及同一 Total 表頭欄位。以獨立 PDF 座標確認 2025-06-30 舊表、379,421 kt Total 及相鄰 TREO＋Y 欄皆未混入。原件 SHA `4ed22ad39457baf2ec0904d2199ec8f59199f2b1cd39535c232a74fdd6b2ca79`。[年報第 55 頁](https://announcements.asx.com.au/asxpdf/20260930/pdf/074ptqy2vylmy7.pdf#page=55) · [已核驗欄位設定](../../config/research_profiles/resource_table_geometry_review_v13.json)

逐格差異只有兩格。雙 CAS 離線重播六項產物逐位元一致，耗時 107.549／109.212 秒，峰值 RSS 477,996／467,056 KiB。四種 Chromium 預覽情境通過。1,048 項本機測試有 923 項通過，125 項選配環境跳過。靜態相依 987→988，循環 0，最大 AST 分支 49，工具淨增 0 行。91 筆凍結值、9 個 MCDA 比較鍵與 2 案 R1＋S1 保持一致。

尚有 2,767 格空白，其中 2,099 格待證據綁定或欄義核驗。另以現有模組回讀 411 格欄義線索的 35 份原件、54 頁，以及缺完成研究的 79 案，兩項掃描均未新增合格項目。F2／F4 受阻於固定重播原件，F5 受阻於獨立儲存，F0／F1／F3 未執行完整正式情境。[逐格差異](census_stacked_inferred_delta_r170.json.gz) · [剩餘工作](census_remaining_cells_r170.json.gz) · [阻礙預報](blocker_forecast_r170.json) · [輪次收據](round_summary_r170.json)
