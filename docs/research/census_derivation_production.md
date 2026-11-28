# Census 衍生路徑的產量與證據

本輪以 `3984bf5f96f2d29e2b638584d3d1efe0c03650e7` 及候選版 `e39745143da27f534c38cba8092dfa9511ba9b620fca852374a16e231fd07e2d` 為基準。指定母體為 PR #71 的 4 個原件算術角色已齊及 120 個欄位缺核准公式的 Project×Census 格。逐項判定及新流程產出的其他格須分開計數。

## 工作與驗收

- 採用治理規範 v3.1。逐項保留證據、實際執行的檢查、採納用途與產量差額。主要目標為最大化符合現行科學規則的正式 Census 增量。
- 4 條原件算術路線跑到治理選值與衍生使用資格，保留有正當證據的展示用途。來源不同、發行年代不同及同版矛盾各自記錄。
- 120 條原缺公式的路線按實際算式與科學前提分類。每格保留有無候選輸入、已選輸入、真正適用的公式與下個阻礙。對可由相容正式來源支援的路線執行正式公式、投影及重播。

## 原件對照

- Nolans 的 2017 原報聲明已選定，正式 TREO 含量為 1,456 kt。2019 文件的數字轉載保留該版血緣，估算事件日仍須在原件判定。
- Splinter Rock 的原報總量 682 Mt 與 TREO 品位 1,338 ppm 可定位。原件對個別 prospect 與合計資源分類的關係仍有衝突，後來的簡報沿用原公告的假設。
- Koppamurra 原件的 243 Mt 與 751 ppm TREO 屬採用 325 ppm TREO−CeO₂ 門檻的聲明。不同門檻影響納入估算的礦量。現行正式 R1 適用原報純 TREO cutoff。
- Circle Valley 的 98 Mt 與 890 ppm TREO 屬同一原報總計列，資源為 Inferred，原報 cutoff 是 430 ppm TREO−CeO₂。原件 JORC 說明確認乾基噸數。任何可展示的估計含量必須保留上述條件及輸入精度。
- Wolverine 的固定 SHA 原件提供 2025-01-15 的同一 Total 資源在第 5 頁 Table 2 和第 6 頁 Table 5 的對照，原報純 TREO cutoff 0.15%，表列噸數 7.3 Mt 與 7,300 kt 相符。第 39 頁的資源估算說明確認乾基。逐項採用已核驗的氧化物、對照兩表基準，原件精度衝突留在原狀態。

## 正式資料增量

經現行正式選值跑查的 4 條原件路徑新增正式科學格 0。Circle Valley 的兩項輸入可投影為約 87 kt TREO 的候選衍生展示，保留 Inferred、不同 cutoff 基準和估算條件。其原報 98 Mt 與 890 ppm 的名目乘積是 87.220 kt。

固定的 120 條缺公式路徑已全部分組及核對。基準中的已選或已擷取資料有 15 條具完整輸入角色，105 條至少缺一個角色。新增正式公式後，原母體有 6 條獲正式衍生值、50 條仍在新增公式的已核准適用範圍之外、64 條缺適用的正式公式。其餘原件、Scope、材料及化學的採納前提依 [120 路徑清冊](census_derivation_route_inventory.md) 逐格保留。

| 正式 Census 指標 | 基準 | 本輪 |
| --- | ---: | ---: |
| 正式科學格 | 22 | 36 |
| 本輪優先母體中的新增正式格 | 0 | 6 |
| 同一 Wolverine 聲明的補充正式格 | 0 | 8 |
| 來源觀測候選／已驗證／已選 | 55／39／33 | 55／39／33 |
| 正式 MCDA Project × Criterion | 6 | 6 |
| 完整 R1＋S1／六構面案例 | 2／0 | 2／0 |

Wolverine 新增 13 個個別氧化物含量與 NdPr 合計。用 Decimal 計算原報乾基全礦量乘以原報單一氧化物 ppm，再乘 0.001 得 kt。NdPr 使用原報 Nd₂O₃ 和 Pr₆O₁₁，得到 2.482 kt，原報精度傳遞區間為 2.45775 至 2.50635 kt。基準 22 個正式數值均保留。兩張原表的 Dy₂O₃ 與 Y₂O₃ 報值精度有衝突，仍無可正式採用的含量；需要所有成員的組合也保留其缺件狀態。

## 檔案處置

- 新增治理 v3.1、方法決定索引、v3 研究設定、v2 公式與候選展示設定。採用現有 v1 政策和 CAS 版本格式保留歷史發布。
- 新增原報組成衍生、候選衍生展示及 120 路徑盤點。重用既有 SQLite 衍生契約、正式選值和驗證器、Census、出版驗證與網站證據面板。
- 新增產量清冊、原報算術 Oracle、專項測試及本輪研究收據。修改既有治理入口、研究投影與差異審查、數字路徑稽核和網站驗證。沒有合併或移除歷史檔案。

## 重現

使用 `config/research_profiles/au_ree_census_evidence_fill_v3.json`、既有固定來源清冊和原件 CAS 執行 `research build`，其後以原有 `research archive`、兩次 `research replay --offline` 及 `research compare` 驗證適用科學範圍。以同設定重跑歷史候選來源與 SQLite，將 `--resource-statement-review config/research_profiles/resource_statement_review_v2.json` 加入 `research build-display`。設定 v1 可獨立重播舊展示。

固定缺公式母體的盤點程式及逐格收據見 [120 路徑清冊](census_derivation_route_inventory.md)。Wolverine 的原件定位、目標欄、點值和印刷精度區間見[原件算術 Oracle](../../tests/fixtures/census_component_derivation_oracle_v1.json)。其區間依原報字面精度傳遞，表內一般四捨五入說明保留在證據中。
