# 資源聲明與原件限定條件

本輪以 PR #69 合併提交 `82bf812e3391446e75bf3eb815decaf61a72aed2`、候選版本 `10a879673d744d186b29254fc37321486328effc11b15289e569d8b187c25b68` 和研究截日 2026-11-28（Asia/Taipei）為基準。來源清冊、候選 SQLite 及研究規則的 SHA 保存在[研究收據](resource_statement_relationship_receipt_v1.json)。

## 做法

- 沿用原件 SHA、`DocumentCache`、原生欄列驗證、Source Manifest 與 Temporal Gate。只有重現候選 SQLite 的儲存格、表頭、單位與列之後，才嘗試綁定表題及註解。各限定條件分別記錄原文、頁行、SHA、歸屬依據及未解狀態。
- 限定條件可以來自同一表的題名、適用的腳註或明確指向該表的原文。跨頁重複表的比對使用同版 SHA、具名 Scope、全列數值及對得上的型別化欄位。發行日、估算日及來源最早可證明公開日各自保留。
- 確認後的限定條件沿用既有 Census 候選證據清冊。網站可顯示原文位置、引文與截日證據。沒有明載發行日的來源以同版最早公開證據驗證研究截日，發行日欄位仍留空。

## 原件案例

- Koppamurra 第 8 頁 Table 2 與第 28 頁資源表的完整 Total 數字列一致。第 28 頁原文明確引用資源表，故可將 `>325 ppm TREO-CeO2` 連回 243 Mt 和 751 ppm TREO 的聲明。第 8 頁也有編為 Table 3 的儲量表，其有效日屬另一筆聲明。
- Barkly 第 189 頁兩個資源表各自印有 `>430 ppm NdPr`，第 9-2 表明載 2025-11-17。第 183 頁有同時引用兩表的原件段落。獨立核對已確認該關係，本版的重播規則仍只綁定第 9-2 表的估算日。
- Cummins Range 表題用 `≥2.5% P2O5`，腳註用 `>2.5% P2O5`。收據保留兩筆原文與比較運算子，候選數值仍可回查。
- Aileron 的表題在原件文字順序位於兩個不同 cutoff 的面板之後。原始欄格可回查，限定條件維持待綁定。完整資源面板範圍與發行人合併聲明仍有待驗證。

## 實測結果

| 指標 | PR #69 | 本輪 |
| --- | ---: | ---: |
| 可在網站核對的固定位置 | 44 | 44 |
| 網站位置具有可回查的正確 cutoff | 8 | 27 |
| 網站位置具有可回查的正確估算日 | 0 | 2 |
| 候選證據清冊記錄 | 90 | 100 |
| 93×51 網站有值格 | 1,187 | 1,187 |
| 展延欄有值格 | 52 | 52 |
| 正式科學值 | 22 | 22 |
| 正式 Project×Criterion | 6 | 6 |
| 完整 R1＋S1／六構面 | 2／0 | 2／0 |

重播清冊共 70 個物理位置，涵蓋固定確認表 55 個位置、11 份原件與 12 筆聲明。55 個值的表、表頭、單位與定位皆吻合。50 個位置確認 cutoff，2 個位置保留運算子衝突，3 個留待驗證。有估算日證據的 22 個位置中，13 個完成原件綁定，9 個 Barkly 氧化物位置仍缺跨表接線。37 個位置確認完整 Scope，5 個只確認表題，13 個未綁定 Scope。28 個位置確認資源分類。

候選版本 `8e05f4c398fa4303a49fdacfb7630d319f7c4d1aa9c2469428ea2fb270e80954` 新增 7 案共 10 張限定條件證據，既有 9 案共 40 張證據更新上下文。候選表和正式表都保留全部 4,743 個欄格，正式表只有 66 格的版本血緣更新。SQLite 的候選觀測、驗證與正式選值計數為 55、39、33，與基準相同。F0–F4 通過，F5 因備份位於同一故障域受阻。

同一工具量測的套件模組由 77 增至 79、依賴由 377 增至 388、AST 分支分數 Max／P90 由 82／20 變為 82／19。循環 1 組，跨模組完全重複 3 組。科學建置 13.53 秒，兩次離線冷重播 16.56／19.79 秒。候選顯示建置 41.87 秒，峰值 RSS 133.66 MiB。PR #69 顯示建置為 59.74 秒、133.81 MiB，兩輪快取狀態未控制，耗時差不作為加速證據。

`b4c6e53` 同版原件環境下 500 項測試通過，零跳過，耗時 237.61 秒，峰值 RSS 191.44 MiB。其後 `d013957` 的獨立 Barkly 日期標註更新另實測 5 項測試。候選網站在 Chromium 查核原文、SHA、證據頁碼及歷史版本切換，兩次冷重播的四份展示產物逐位元一致。

## 檔案生命週期

- 新增 `resource_relationships.py` 與 `resource_statement_qualifiers.py`，分別負責表列與證據的連接以及原報限定條件的判定。新增 `resource_statement_review_v1.json` 固定須獨立重讀的跨表引用。
- 擴充 `cli.py`、`display_package.py`、`census_resource_display.py`、`table_geometry_review.py`，沿用現有候選展示及歷史資料重讀。Exact CI 沿用已固定 SHA 的 PDF，驗證新接線。
- 新增三個測試模組與一份原件獨立標註，並加入評估工具、本說明及機器收據。本輪沒有檔案合併、封存或移除。

## 離線重現

在固定候選來源清冊及 CAS 上，以下參數併入既有 `research build-display` 命令。

```sh
--historical-cohort "$RECOVERY_RECEIPT" "$CANDIDATE_SQLITE" \
--table-geometry-review config/research_profiles/resource_table_geometry_review_v2.json \
--resource-statement-review config/research_profiles/resource_statement_review_v1.json
```

評估器從固定的 11 份原件重新核對獨立讀出的原文 SHA，分開計算原件位置重現和實際網站證據覆蓋。

```sh
PYTHONPATH=src python tools/evaluate_resource_relationships.py \
  --display "$NEW_DISPLAY" --baseline-display "$PR69_DISPLAY" \
  --objects "$CAS/objects" --out "$EVALUATION"
```

55 個位置來自固定的 PR #69 確認表。這組是原件核對樣本，和原有的 120 列模型留出分開。未量測任意新文件的端到端精確率，也未執行 SciBERT。本輪剩餘缺口集中在表與原文的歸屬，尤其同版不同面板及跨表日期。

## R75 的 32 格原件回核

使用 2026-11-28 截日、Asia/Taipei 與已核准的 R1 資源政策重新讀取五份固定原件。32 格對應 33 個明確的 PDF 頁、行、欄位置，逐一核對數字、原報精度、同版時間資格及已有的限定條件引文。32 格的正式准入仍受阻。同格可以有多項原因，共有 18 格 cutoff 不合、17 格估算日期缺證、12 格涉及氧化物化學基準衝突。逐格可追至原件 SHA、截日判定及定位。[機器收據](jorc_resource_evidence_replay_v1.json)

| 專案 | 固定格 | 原件與補充查核 |
| --- | ---: | --- |
| Circle Valley | 2 | 2023 年原報第 2 頁與年報第 7 頁可交叉核對 `98 Mt @ 890 ppm TREO`。年報寫明 2023 年 6 月已公開，固定兩格仍缺可綁定同一聲明的估算有效日。年報 SHA `d413df91d19ec8bdb153fc1244d4274b4fe499c26ebecf46873e4356e5039431`。[ASX 年報](https://announcements.asx.com.au/asxpdf/20230928/pdf/05vcvx915sxxmp.pdf) |
| Brockman | 3 | 固定原報第 14 頁 Table 4 與年報第 18 頁 Table 23 均指向 `700 ppm Nb₂O₅`。年報將 2021 年 1 月稱為估算編製時間。年報 SHA `c426341a6036734ad9eb520c898ed12ac402229068ca3cc30d3434bea36db071`。[ASX 年報](https://announcements.asx.com.au/asxpdf/20210930/pdf/4512tq2rh2x8f0.pdf) |
| Aileron | 3 | 固定原件第 9 頁 Table 1 明載 `April 2026` 與 `0.25% Nb₂O₅`。估算日期保持月精度，cutoff 基準仍未符合 R1。 |
| Mount Ridley | 12 | 發行人提供的另一版 PDF 第 6、58 頁表頭印為 `Ce₂O₃`，第 22、53 頁 TREO 定義及換算資料明寫 `CeO₂`，仍缺能消解同表衝突的發行人證據。另一版 SHA `3366aad6ce079cc79b4d93d03169e14cced883f741b80d95f7734575c5897028`。[發行人 PDF](https://docs.relait.com.au/Major-Heavy-Rare-Earth-Resource-at-Mount-Ridley-Project-1774307593.pdf) |
| Barkly | 12 | 固定版本第 189 頁原報 `430 ppm NdPr`，有效日為 2025-11-17。另取得原件 SHA `a966ac9e0071c85edea997ed13d360f2243b7a3e0b802b56ebca094f3767e3f6`，ASX 索引證明 2026-11-27 已公開。其第 5 頁 `Total Inferred` 提供 `205 Mt`、`2,100 ppm TREO`、`420,000 t`，原報 cutoff 為 `>570 ppm MREO`。三筆可在候選展示驗證，R1 cutoff 仍不合。表題日期 2026-11-26 原樣保留。[ASX 原件](https://asx.api.markitdigital.com/asx-research/1.0/file/2924-03167651-6A1357479) |

固定 32 格可在已有 CAS 離線重現。Barkly 新版以 `resource_table_geometry_review_v5.json` 進入既有候選展示的替代版審閱區，原文、表頭、單位和截日證據可回查。

```sh
PYTHONPATH=src python tools/audit_resource_statement_holds.py \
  --profile config/research_profiles/au_ree_census_evidence_fill_v4.json \
  --manifest "$R74_SOURCE_MANIFEST" --assets "$R74_CAS" \
  --rebound-review docs/research/census_r1_method_original_audit_v1.json \
  --out "$REPLAY_OUTPUT"
```
