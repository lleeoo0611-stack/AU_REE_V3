# R343｜Census 展示候選，2026-12-13（Asia/Taipei）

**30 案新增 60 格，共 61 個條目。** [Excel](census_fill_r343.xlsx) 的「新增值」列出全部值，「原件證據」可按案號及欄位查完整 SHA、網址、頁次、原文與計算依據。Splinter Rock 回收 11 種歷史 TREO 分布（308f6b6b，頁 32），Brockman 的 186 ppm Dy₂O₃ 屬 2011 年 9 月 JORC 2004（08f89b1b，頁 29），Dubbo 的 NdPr 0.145% 及 DyTb 0.022% 限 Toongi 全礦（dbd08433，頁 392）。Nowie 的 Inferred 0.0684% 與 11.2176 kt 沿用 TREO＋Y₂O₃（77097e83，頁 15）。

| 優先查核 | 新增／目標 | 原件與處置 |
|---|---:|---|
| E01 Fingerboards | 3/6 | af0a8ff9 頁 36。Inferred 690 Mt、0.04% TREO＋Y₂O₃、276 kt。三類合計 1,175.8 Mt 與 1,170 Mt 的列印精度不合，M&I 三格保留缺值。 |
| E02 Salazar | 1/3 | 6fc10fc0 頁 7。Inferred 186 Mt。Newmont 小計品位超出加權區間，隔離品位及含量。 |
| E03 Sandy Mitchell | 2/2 | 4ed22ad3 頁 55。M&I 加權約 343.86 ppm、127.08444 kt。兩格均標示捨入敏感。 |
| E04–07 | 4/4 | Avonbank 精礦設計 500,000 tpa、Fingerboards 可研 2021 年並於 2025 年 2 月更新（af0a8ff9 頁 46、36）。Goschen Area 1 的 DFS 2023 年（5f8f642b 頁 8），Diemals 公告 2023-09-29（9e263ac3 頁 8）。 |
| E08–11 | 3/4 | Barkly 賦存原文不足以指定核准類別（a966ac9e 頁 44）。Fingerboards、Avonbank 為未上市私人公司，Copi 為未上市公眾公司，均限原報時點（af0a8ff9 頁 36、46、47）。 |

另有疑義 8 格補 4 格、錯配 5 格補 0 格。Wimmera 的 M&I 490 Mt 也對捨入敏感。扣除全部 3 格敏感值，仍有 1,890 格。Mount Ridley 2026-12-02 新版的 Indicated 與組成讀數列在附表，保留舊版 3 格 M&I 不適用。新舊估算不拼接。

**全表對帳。** 93×45 有值 1,833 → 1,893（43.80% → 45.23%），超過 45% 門檻 9 格，距 50% 尚差 200 格。原報 14、衍生 10、描述與識別 19、工程預測 3、位置 14（1 筆官方點位、13 筆礦權代表點）。32 個不同的主要證據 SHA。缺格 2,212 全數有處置，取得值 2.71%，另 21 格有不適用證據，不適用共 161。原有值降級或替換 0，11 格增列另版、351 格只更新查閱、附表 29 筆，均不計增益。重算 92 案，完整保留 Jupiter。正式科學值 91、比較鍵 9、完整 R1＋S1 兩案僅引用 R342。

**仍缺 2,131 格，未達 §8.3。** 資料缺口 1,806、存取受阻 260、規則限制 33（賦存分類 23、分域合計 10）、工程 32（Southern Cross 31、Brockman 1，影像仍未讀清）。47 案共 1,350 格受同範圍 MRE 牽動，含直接 1,290 與連動 60。查閱擴展至 11 案的 17 項關聯。49 條公告讀回 8 條點名及 7 條交叉查核，34 條受阻。8 個舊 SHA 均找回收據、同版位元組 0，另得 4 個相異 PDF 及一份 HTML。逐格依據、調整選項與取得紀錄見證據檔。

**僅限候選。** 程式基準 `be7fd1243914cdc49349d009bd0828d50f44c053`，資料基準 `bb5381669c1debd8173bea132dc2b9a1e0f5fcc2`，分支 `data/census-complete-recovery`，程式提交 `3b1f5187bdcb0c1df2ee3e2fad47f6c99d12e157`。候選 ID `9fa52f58796ccce96bef765ad7596488869beca4436b10b056fca86cd0145bf9`。[重建入口](../../research/census_recovery/README.md) 的輸入包 SHA-256 為 `55944359452f2a36b918ce75b24a5d463b672ed5ca65aedcadda2eaa539b3f67`，另需私有 CAS。至收據計時 2355 秒，最高單一讀取程序 601,952 KiB，整體峰值和解碼總數未量測。619 個 PDF 共 26,037 頁為清冊範圍。OCR 3,281 頁中重用 2,240 頁限 MRE 調查。依委託未做測試、重播、CI、PR 或合併。F0–F4 未執行，F5 受阻。詳見[主要收據](round_summary_r343.json)。

| 資料檔 | SHA-256 |
|---|---|
| [census_candidate_r343.json.gz](census_candidate_r343.json.gz) | `d07c2ce8bc5cfee859828ede1713d66f724aa70485f5d1f4619961409e6751e7` |
| [census_evidence_r343.json.gz](census_evidence_r343.json.gz) | `8e6f2b0dce7f19296496b17268ca49db2ead7416d68a47e6802f2bdc331806de` |
| [census_fill_r343.csv](census_fill_r343.csv) | `e4894a84920b239a21050461ebcc82bfb4a04ed7365189abd1894cfdb3ee49d0` |
| [census_fill_r343.xlsx](census_fill_r343.xlsx) | `29377516fa4ae5f5039a89390aad876dada609cff8f9f55dcfb92f007dcc2314` |
