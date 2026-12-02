# R102 Census 第一優先級預測投影

基準為 `8fa80fd81c69ce78332ee8c2b2055e0e1e7ec8c2` 的 R101，截日 2026-12-01（Asia/Taipei）。本輪固定 12 案 16 個 Project×欄位，完成逐格處理。11 案新增 14 個候選展示格，包含產品 11 格、TREO 年產預測 1 格與 NdPr 年產預測 2 格。93×51 候選投影有值由 1,509 增至 1,523。封存科學 Census 及 MCDA 沿用 R101。 [逐格與驗證收據](round_summary_r102.json)

12 份同 SHA 的原件以現有公開取件流程讀回，依 `DocumentCache`、`forecast` 原生情境規則、Temporal Gate、固定 Oracle v4 和既有網站投影執行。預測驗證讀回 15 筆情境，保留原報單位、研究、期間、材料、化學基準、PDF 位置及 SHA。全程由程式執行資料判定。Nolans 與 Dubbo 保留各自年份或全礦期平均情境。Charley Creek 保留混合碳酸鹽內含 TREO 年產。North Stanmore 的濕精礦只補產品格。

Jupiter 的產品與 TREO 年產共兩格繼續受阻。原供應主機的公開取件檢查回傳 HTTP 403。ASX 官方公告可下載，但內容 SHA 與封存版不同，本輪保留兩份身分，展示仍要求固定原件。明列的缺件可供獨立證據批次繼續，雜湊衝突、Oracle 不符及科學衝突繼續中斷。 [ASX 的另一個版本](https://announcements.asx.com.au/asxpdf/20261020/pdf/075j4vp119gyhn.pdf)

以 [預測綁定 v12](../../config/research_profiles/production_forecast_bindings_v12.json) 與 [Oracle v4](../../tests/fixtures/production_forecast_context_oracle_v4.json) 對 R101 固定來源清冊執行既有 `forecast_display_facts`。使用完整封存建置及 CAS 時，可用原本的 `research build-display` 指令加上 `--forecast config/research_profiles/production_forecast_bindings_v12.json tests/fixtures/production_forecast_context_oracle_v4.json`。本輪候選 CSV 用 R99 的 SHA 固定逐格輸出、R100 和 R101 的紀錄重建基準，再由既有網站程式逐格套用預測。4,743 格核對後只變更 P1 的 14 格。兩份本機 CAS 離線投影的產物一致。這次提供獨立候選投影，完整網站匯出與科學封存重播的狀態列為 NOT_RUN。F5 維持 BLOCKED。
