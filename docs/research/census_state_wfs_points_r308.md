# R308 維州與新州政府點位回讀

研究截日 2026-12-01（Asia/Taipei）。**新增有值 0 格，僅改判 0 格。Census 維持 1,664／4,185。** 比對 261 份雙 CAS 原件後，Dy＋Tb、NdPr、MREO 的 EVIDENCE_UNBOUND 分組依序有 69、65、64 格。重讀 R305–R307 的證據後，查核仍有獨立原件路徑的全部 70 個座標缺格，其中 51 格原為 EVIDENCE_UNBOUND。

新增維州 MINSITE 與新州 MetIndEx 的確定性 WFS 讀取，保留原始本地欄位、點位角色、回應的 CRS 與 JSON 位置。兩個官方回應共 31 筆，依固定 ID 讀回 7 案的 9 筆，GDAL 獨立核對同批點位。其中 4 案有 Census 座標缺格。

| 專案 | 核對結果 |
| --- | --- |
| Avonbank | 維州資料的資源中心可定位。缺本次取得的相同版次在研究截日前公開的證據。 |
| Donald MIN5532 | 維州資料共名點位尚無 MIN5532 範圍證據。 |
| Dubbo | 新州原始欄位標為靠近礦床中心的鑽孔。 |
| Narraburra | 新州原始欄位標為 GRAC03 空氣反循環鑽孔。 |

33 次公開取件中 18 件通過媒體型別與擷取驗證。另保存來源限制、大小限制及媒體型別不符的結果。新增 6 份政府原件共 994 頁，雙 CAS 續讀一頁 OCR，政府環評的區域圖、邊界或地點敘述未提供可採納的點位。70 格首道關卡為定位 36、驗證 17、公開版次 15、範圍 2。距目標差 50 格。現有 4 案中，Avonbank 有一個已定位的資源中心，取得同版截日證據後有機會解鎖 1 格。Donald 還需核驗礦權範圍，兩個鑽孔仍需另找原報礦址點。重讀原件的 SHA、頁碼及剩餘關卡均在收據。

兩次離線 Census 重播耗時 109.170／109.652 秒，峰值 RSS 492.7／492.3 MiB。六份產物與 R307 逐位元相同，4,185 格無差異。91 筆正式科學值、9 個 MCDA 比較鍵、2 案完整 R1＋S1 維持原值。重用同一候選版本及網站 SHA 的桌機和手機測試。正式發布 F0、F1、F3 未執行，F2、F4、F5 受阻。仍有 1,533 格尚未達到只剩資料缺口或主機阻擋的停止條件。

[維州 MINSITE](https://discover.data.vic.gov.au/dataset/mines-and-mineral-occurrence-sites) · [新州 MetIndEx](https://data.nsw.gov.au/data/en/dataset/nsw-mineral-occurrences) · [逐格收據](census_state_wfs_points_r308.json.gz) · [輪次摘要](round_summary_r308.json)
