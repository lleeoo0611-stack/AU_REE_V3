# Census 缺公式路徑與原件條件

以 PR #71 合併後的 `3984bf5f96f2d29e2b638584d3d1efe0c03650e7` 為基準，以 2026-11-28（Asia/Taipei）為研究截日。稽核涵蓋固定數值漏斗中 120 個 `NO_REGISTERED_FORMULA_FOR_FIELD` 的 Project×Census 欄位。每格的原件 SHA、列定位、欄位角色與語境證據狀態可在[版本化收據](census_derivation_route_inventory_v1.json)查核。

| 路徑 | 格數 | 尚需的主要證據 |
|---|---:|---|
| 個別氧化物質量 | 51 | 有證據的同聲明乾礦量、TREO 和指定全礦氧化物品位與精度 |
| 齊全的 NdPr、HREE8、磁性四氧化物質量 | 8／5／7 | 完整成員、共同分母和成員區間，與同聲明成分無衝突 |
| 磁性四氧化物揭露 | 7 | 同一適用聲明的四個原文欄位。可使用已核驗的型別化描述 |
| 揭露成員數、已揭露質量、已揭露質量占 TREO | 10／10／10 | 明列已揭露成員與缺項、按化學物種去重，比例需匹配正值 TREO |
| 磁性四氧化物占 TREO | 7 | 四成員及同一聲明的正值 TREO 分母 |
| 具名氧化物群組質量對帳 | 2 | 逐區塊原報總量、個別成員及剩餘所有成員。標籤矛盾需先排除 |
| 同聲明互斥區塊氧化物質量加總 | 1 | 完整區塊、礦量、品位、分區總值與捨入區間 |
| 以 TREO 與去鈰品位差推算 CeO₂ | 1 | 同列同分母，且兩個品位的唯一定義差異為 CeO₂ |
| 原報 NdPr 群組質量 | 1 | 原件明列 Nd₂O₃ 和 Pr₆O₁₁ 的群組定義、全礦分母及相容的報值精度 |

15 格在固定候選 SQLite 的同一原件列找到所有列示角色，105 格在這批候選證據仍缺至少一個角色。角色足夠的 15 格包括 7 格成員數、5 格部分質量、2 格揭露旗標和 1 格完整 NdPr 候選。這項檢查涵蓋已綁定的數值位置，缺少角色可能需要讀取出刊原件的其他已驗證表列。表格角色齊全仍須通過正式證據准入。

Wolverine 有六個與 120 格目標吻合且已驗證的影子計算，包括 La₂O₃、Lu₂O₃、Nd₂O₃、Pr₆O₁₁、Tm₂O₃ 與 NdPr。該案另已有一格型別化揭露。五格涉及相關科學衝突，其中部分資料的衝突證據來自同聲明的完整成員檢查。此清冊的正式增益為 0。它以原件與 V3 影子驗證篩出可考慮核准的獨立公式，正式候選的通過數量由後續發布重播驗證。

七個磁性四氧化物占 TREO 欄位使用的 V2 標籤 `SOURCE_TREO_PLUS_Y_MINUS_CE2O3_PLUS_CEO2` 也出現在一般比例程式。真正的化學計量例外固定於另一份 2015 版 Splinter 原件。以唯讀 V2 `2af6f611e51eb4ac9dda73419d1afeba70d1307e` 的 `src/au_ree_v2/census.py`（SHA `b6c21b9ff644d57724c90646cc677d22e0bcacd97c709db8a6c8b562d94cf97b`）、`src/au_ree_v2/evidence.py`（SHA `2abd8e703493ff8655d92f94290c331b83ae25a2d3b1eb5d387e63f0ac641ed8`）和 `config/summary_rules.json`（SHA `1d8d7a4a83657eaf81550886423f997313fcf5fb2139608d7607d4b02d9cf753`）核對歷史公式語義。

```bash
PYTHONPATH=src python tools/audit_census_derivation_routes.py \
  --numeric "$REPLAY/audit-inputs/numeric-a.json" \
  --expected-numeric-sha256 9870df882ce4223242807983b3a061986eaf89ecc3c0df03928a2c2f60ed3fec \
  --build "$REPLAY/build" --display "$REPLAY/display" \
  --out "$RESULT"
```

使用第二套冷重播的 `numeric-b.json`、`cold-b/rebuilt` 和 `display-cold-b` 重建的收據逐位元一致。兩輪均讀取已驗證的中間產物，無需再次解碼原始 PDF。
