# 發行人截日現況與同版公開證據

固定研究截日為 2026-11-28（Asia/Taipei）。從 475 格封存母體鎖定 113 個現況欄位原因及 19 個缺少同版公開證據的格。19 格中有 10 格屬現況欄位，故本輪共執行 123 個現況欄位判定與 19 個時間判定，涵蓋 132 個不重複主鍵。[逐格機器收據](census_issuer_current_verification_v1.json)

## 截日現況

以公開 ASX 發行人索引的官方時間依序選定 2025-11-29 至 2026-11-28 之間的最近公告。同一時間無法可靠排序的公告保留衝突。索引文件識別碼、匿名 PDF 捕捉、確切 SHA 和發布日一併交給既有 Temporal Gate。先驗證公告的發行人和 Project 關係，再分別使用明示代碼、上市證據、營運或持有角色。公告紙面定義的發行人別名也須由條文原件重現。原件若明列不同營運公司，Census 開發商只採用已核對的營運方，互斥陳述不採納。

| 現況結果 | 格數 |
| --- | ---: |
| `Kalkaroo` 的上市證據驗證通過，`未上市公司=否` | 1 |
| 最新公告無法綁定 Project，`SUBJECT_AMBIGUOUS` | 83 |
| 發行人索引返回 HTTP 400 | 17 |
| 尚無經核對的 ASX 發行人索引路徑 | 13 |
| 最新 PDF 未能核對公告發行人原文 | 9 |

44 組代碼中 38 組取得官方索引及最新生效 PDF，6 組索引收到 HTTP 400。通過的 Havilah 公告於 2026-11-27 發行。第 1 頁印出發行人名稱、其明示別名及交易所代碼，第 2 頁明示其 Kalkaroo 與 Coburn 專案交易。固定母體本次只處理 Kalkaroo 的上市欄位。程式另核對 `HAV` 的原件印刷字樣，這個非目標欄位的辨識不計作增量。開發商和目標 ASX 代碼未新增正式描述。

## 19 格同版公開證據回查

19 格分屬 12 個凍結來源 SHA。12 個原發布網址皆已嘗試，6 份取得同 SHA 原件，1 份取得不同版本，5 份回應 HTTP 503。取得同版 bytes 後仍須有可歸屬該版本的公開時間證據。Voyager 的官方 ASX `20250331` 帶日版本路徑和同版內容使 1 格通過 Temporal Gate。另 18 格保留 `PUBLIC_DATE_UNPROVEN`。

Voyager 原件第 59 頁記錄同一組稀土探勘案於 2024 年 10 月放棄。內容屬既有政策未採納的退出及群組礦權範圍，故完成時間與原文核對後仍無可選的正式開發里程碑。證據時間通過並未變更既有開發階段政策。

## 離線驗證

`issuer_current_bindings_v1.json` 保留固定 Project 及欄位規則版本。 `tools/prepare_issuer_current_sources.py` 以目前公開端點或既有下載緩存再建追加來源清冊。傳入的 `--store` 需含原來源物件，`--download-cache` 保存官方索引與下載的原 bytes 及回應收據。獲採用的時鐘證明與原件一併按 SHA 封存。

```sh
PYTHONPATH=src python tools/prepare_issuer_current_sources.py \
  --profile config/research_profiles/au_ree_census_evidence_fill_v3.json \
  --manifest "$FROZEN_SOURCE_MANIFEST" --funnel docs/research/cohort_admission_replay_receipt_v1.json \
  --v2 "$READ_ONLY_V2" --store "$SOURCE_CAS" --download-cache "$ISSUER_DOWNLOAD_CACHE" \
  --out "$ISSUER_SOURCE_OUTPUT" --bindings "$ISSUER_CURRENT_BINDINGS"
```

來源清冊回讀與 Havilah 原件型別化投影皆通過。6 項針對性測試涵蓋各欄位的正反例、截日、同日衝突、同網址異版、未連結 Project 與互斥營運方。沒有為無可用索引的 Project 推定私人狀態。非 ASX 且沒有可關聯的官方發布證據、已下架代碼及未完成主體關聯的公告繼續保留原未通過狀態。模型推估不參與屬性採納。
