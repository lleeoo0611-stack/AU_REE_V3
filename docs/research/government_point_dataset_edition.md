# 政府座標同版日期與 Census 查核

決定 4 的固定母體是 [已封存的 Census 逐格收據](cohort_admission_replay_receipt_v1.json) 中 26 案的緯度及經度，共 52 格。基準 52 格皆因晚於截日的回應而停在時間關卡。本輪逐格用原件 feature ID 與政府資料集版次回查。研究截日為 2026-11-28，時區為 Asia/Taipei。[逐格收據](government_point_dataset_receipt_v1.json)

| 查核或終態 | 格數 |
| --- | ---: |
| 政府原件、版次日期、CRS 及原報精度都通過 | 52 |
| 補入 Census 的已驗證座標描述 | 18 |
| 原件點位角色未達現行礦址／礦床用途 | 28 |
| 固定 Project 範圍或對應證據不足 | 6 |
| 新增正式科學數值或 MCDA 比較鍵 | 0 |

Geoscience Australia 的 14 個原始圖徵逐筆標明《Australian Critical Minerals Map 2025》及 DOI。三個圖層的原件中繼資料都明示 2025 年 12 月版。政府 DOI 的註冊紀錄為 2026-03-02，該日與原報的月精度版次、實際擷取時間分開保存。另讀回了三個 V2 版本原件，14 個目標圖徵的屬性及座標幾何均與本次回應相同。[GA 版次與發行證據](https://doi.org/10.26186/150802)

MINEDEX 的 12 個原始圖徵均有 2026-11-26 的 `extract_da`，其資料型別從 DMIRS-001 資料層原件核對。回查 V2 原 URL 得 HTTP 200，回傳不同 SHA 的 415 個圖徵，其中 12 個對應圖徵的屬性與幾何都相符。原件先依版本與同案綁定，逐筆查核非檔名的資料集日期、原生坐標和 CRS。26 案的原始來源限 MINEDEX 與 GA，因此這 52 格沒有 STRIKE 主來源。[DataWA 發行目錄](https://catalogue.data.wa.gov.au/en/dataset/minedex-dmirs-001)

通過的點位為 Brockman、Burracoppin、Goschen Central、Fingerboards、Kennedy、Mt Stirling–Yttria、WIM150、Copi 和 WIM100。每點使用兩個來源錨點重讀對應 Project 與政府圖徵識別。GDAL 將 GDA94 或 GDA2020 的原報軸轉為 WGS84 並保留原報小數精度。點位在候選網站及 Census 使用同一血緣。I1–I4 的用途仍要求獨立測量日期、位置精度及端點證據。

Aileron 的多礦床範圍欠缺可證明的唯一代表點。Deep Leads 圖徵地點只涵蓋三處組合中的一處。Splinter 的同版政府圖徵欠缺已核對的發行人或礦權對應。另 14 案的原報角色為探勘點、礦化出露、開發中礦場或暫停維護礦場，依既有用途規則保留原件、角色和拒收理由。兩個同時合格的獨立點位會保留 `MULTIPLE_SITES`。單元測試覆蓋日期跨界、異版 DOI、漏日期欄、軸次序錯誤和多合格點位。

## 重跑

研究設定用 `government_geography` 指向 [版本化範圍與來源綁定](../../config/research_profiles/government_point_dataset_bindings_v1.json)。CAS 中須有綁定列明的點位、來源中繼資料、DOI 登錄和各擷取收據，加上研究清冊中的 issuer 原件。現有 `research build` 與 `research replay --offline` 重新運算，不需網路。舊研究設定沿用它原有的行為。

本工作使用現行 ContentStore、來源擷取與 Temporal Gate、原件錨點及 GDAL。新增第三方依賴 0。兩次相同輸入的逐格審查輸出逐位元組一致。驗證收據記錄執行時間與原生關卡。新增檔案為本報告、逐格收據及版本化綁定。修改既有官方地理、Census 投影及測試，保留歷史資料與研究政策。
