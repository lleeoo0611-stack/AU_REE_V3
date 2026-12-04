# R191 凍結原件取回與發行人網站

從凍結來源清冊的未取得項使用現有 Scrapling 公開擷取管線檢查 34 個網址，核對 SHA-256 後取回五份原件。另有九個網址回傳不同位元組，十一個在主機回應時受阻，九個在 robots 檢查未能取得。凍結來源缺件 37→32 份，版次證據核驗未完成的紀錄 78→74。所有後續取得均以實際取得時間保存，舊研究截日仍為 2026-12-01（Asia/Taipei）。[固定取件計畫](census_frozen_source_intake_plan_v1.json) · [逐網址取件與 SHA 比較](census_frozen_source_intake_r191.json)

GoldArc Resources 年報原件 `436db5f4…` 第 2 頁列出的發行人網站適用於 Mt Stirling — Yttria。沿用既有來源角色、專案歸屬與 Temporal Gate。獨立 PyMuPDF 從兩份 CAS 核對同一 SHA、封面名稱與原印網站位置。4,185 格逐格核對，新增一格網站，展示有值 **1,463→1,464**，尚待判定仍為 **1,766** 格，另解除一格已知缺件。91 筆正式值與血緣相同，9 個 MCDA 比較鍵與 2 案完整 R1＋S1 不變。

候選 `73e965a8d04faca36b82678f31af05eb297f4f90b46e5dd9aba21545375863b7`。兩次離線 CAS 重播的六份產物逐位元一致，耗時 89.878／92.798 秒，峰值 RSS 467,540／467,996 KiB。瀏覽器在桌面及手機、網站及離線各核對新增格與原件連結。程式、測試、規則及 workflow 相同，重用 R190 的本機測試收據。

重播沿用 R190 的固定清冊及 Census 指令，在兩個 CAS 補入取件收據的五個同版 SHA。取得物有不同 SHA 時，該原件維持缺件。F2／F4 的 R101 正式重播仍缺固定物件，ASX 清冊取得收據 `03a60bc4…` 仍缺。F5 缺獨立故障域。[逐格差異](census_frozen_source_readback_delta_r191.json.gz) · [剩餘清冊](census_remaining_cells_r191.json.gz) · [阻礙預報](blocker_forecast_r191.json) · [輪次收據](round_summary_r191.json)
