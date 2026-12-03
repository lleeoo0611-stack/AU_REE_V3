# R171 磁材氧化物原報品位

新版 Census 有值從 1,418 增至 **1,421／4,185 格**。四筆原報 MREO 品位投影至三格。研究截日維持 2026-12-01（Asia/Taipei），候選為 `9ce9442fd3ba050e9a24729be50f38ce62222850689867faae4f50697838652e`。

| 案別 | 原報 MREO 品位 | 原件定位 |
| --- | --- | --- |
| Barkly | Inferred 702 ppm | `a966ac9e…` 第 20 頁，570 ppm MREO cutoff 的原報列 |
| Narraburra | Inferred 135.34 ppm | `716da939…` 第 94 頁，風化層 `ALL Inferred`，表頭註腳 4 |
| Yttria | Inferred 110 ppm、Indicated 100 ppm | `eb73f284…` 第 14 頁，四種原報氧化物品位與分組名稱均可重播 |

讀值維持同一 SHA、研究範圍、資源類別與原報 ppm 單位。Yttria 原報列舉元素，程式確認同列四種氧化物與原報精度相容。Barkly 的發行日期證明檔 `5c25aa33…` 缺失。同版公開取得收據證明最遲已於 2026-11-30 公開，精確發布日未定。網站證據卡顯示原報組成定義及可證公開日期上界。[版面定位設定](../../config/research_profiles/census_native_magnet_groups_v1.json)

雙 CAS 離線重播六項產物逐位元一致，耗時 110.535／110.431 秒，峰值 RSS 467,180／467,040 KiB。四種 Chromium 預覽情境通過。1,052 項本機測試有 927 項通過，125 項選配環境跳過。靜態相依 988→998，循環 0，最大 AST 分支 49，工具淨增 0 行。91 筆凍結值、9 個 MCDA 比較鍵及 2 案 R1＋S1 相同。

尚有 2,764 格空白。F2／F4 受阻於正式重播固定物件，F5 受阻於獨立儲存，F0／F1／F3 完整正式情境未執行。[逐格差異](census_native_magnet_delta_r171.json.gz) · [剩餘工作](census_remaining_cells_r171.json.gz) · [阻礙預報](blocker_forecast_r171.json) · [輪次收據](round_summary_r171.json)
