# R136 Wudinna 封存 RNS 的展示補值

研究截日為 **2026-12-01（Asia/Taipei）**。候選 `92e9f31bc9712fb77c8af819292bb237980ed3f949dfd1e7b884a0c522bfd6da`。比較基準為 [R135](round_summary_r135.json) 與 [PR #135](https://github.com/lleeoo0611-stack/AU_REE_V3/pull/135)。逐格比較 93 案、4,185 格，展示有值 1,280 → **1,283**。91 筆正式值與逐筆對照 CSV 逐位元相同。9 個 Project × Criterion、2 個完整 R1＋S1 案維持原封存結果。

| 新增展示欄 | 原件值 |
| --- | --- |
| 發行人網站 | `https://investors.cobraplc.com/`，發行人在公告明示的投資人網站 |
| 最新公告日 | `2026-10-26`，交易所封存頁與內文皆標示 RNS `4065A` |
| 礦權號 | Head `EL6742`、Boland `EL7074`，各礦床與礦權由 JORC 地權一節明確連結 |

## 兩份獨立來源的核對

- 讀取 V2 固定提交 `0dff6beb5aca52e565c37289e3ab295737e76942` 的原始 HTML。原件 `e41fa365bd85fe16c468809804da59a3918326cd9990997e0c9ce8535b5e0950`。沿用 A‑18 核准的 Git 封存證明 `3c468e5380d9f7c157d131cd915e4aba2c87585a17afb4f96b1cdb24ebcda3ec`，Temporal Gate 判定 `ELIGIBLE`。封存證明提供 2026-11-25 的公開上界。2026-10-26 是交換所頁面與 RNS 內文明載的公告日。
- 獨立驗證使用標準庫解析[發行人所載的同公告](https://investors.cobraplc.com/announcements/VQ0lGG-cobra-resources-plc-maiden-rare-earth-mineral-resource-estimate) `15ab49a74455f7415fc2f00258a1780a4fdca0d113476a9cc544674929e15c14`。檢查發布服務、代碼、日期、兩組礦床與礦權及原文所列網站。1 次公告日、2 組礦權關係、1 個網站均相符。原始 PDF `89467aedb62238c6a98902633fba1bcaf4ccd0f081beaa736facf71533ac3864` 仍缺，保留原有 SHA 及受阻格位。

## 重播與剩餘阻礙

將封存 HTML、A‑18 證明及 [補充清冊](census_public_disclosures_r136.json) 置入兩份 CAS。向 `census build-display-standard` 提供原有凍結來源與 `--disclosure-bundle-sha256 1203c671575a1910f0054f649875ccc3bacafd2a40c01d1293bb88629c96bfae`。禁止網路的兩次獨立讀回各產生六份逐位元相同的產物，耗時 89.990 及 90.180 秒，峰值 RSS 為 438,544 及 439,004 KiB。Chromium 在 1366 與 390 像素寬度各驗證三欄的證據詳情。單元測試 990 項，865 通過、125 個選配環境案例跳過。`tools/` 淨增零。

逐格清冊剩 2,902 格，其中 545 格列資料缺口、138 格列主機阻擋，仍有 2,219 格待處理欄義或證據綁定。當前未達停止條件。F2、F4 仍缺固定研究 CAS 收據。F0、F1、F3 在本輪展示工作未重跑完整正式情境。F5 維持受阻。

| 類別 | 格數 |
| --- | ---: |
| 證據綁定待處理 | 1,756 |
| 欄義待處理 | 463 |
| 資料缺口 | 545 |
| 主機阻擋 | 138 |

本輪程式變更集中於既有展示資料入口、證據投影及測試。新增封存清冊、逐格收據、本文與[輪次摘要](round_summary_r136.json)。研究歷史、正式科學層及發布版本指標保持原封存。
