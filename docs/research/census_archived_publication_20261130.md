# R79 Census 封存時間證據與用途驗證

研究截日為 2026-11-28（Asia/Taipei），母體為 93 案、4,743 個 Census 格鍵。R79 候選為 `6ae789d2afb781bfb8f4f5f1558f242e2fe02ddbfe70ba49b79cf9f9b8905b07`，封存程式為 `e3b4d79839b9058362fd8cd506e2db14b8493eb3`。排除決定 18 的分析候選為 `2e73873684c8116f38c7403f9a0025771004be685b8b12c62e5be4a931200568`。F5 為 BLOCKED。[驗收收據](census_archived_publication_release_receipt_v1.json) · [候選 manifest](census_archived_publication_release_manifest_v1.json) · [排除場景 manifest](census_archived_publication_exclusion_manifest_v1.json) · [PR #79](https://github.com/lleeoo0611-stack/AU_REE_V3/pull/79)

## Census 和 MCDA

| 指標 | R77 | R78 | R79 |
| --- | ---: | ---: | ---: |
| Census 有值 | 1,291 | 1,351 | 1,363 |
| 候選網站 51 欄有值 | 1,323 | 1,390 | 1,402 |
| 驗證描述與位置 | 170 | 212 | 224 |
| 正式科學值（直接／衍生） | 43 （23／20） | 46 （26／20） | 46 （26／20） |
| MCDA Project × Criterion | 7 | 8 | 8 |
| 完整 R1＋S1 案 | 2 | 2 | 2 |
| 完整六構面案 | 0 | 0 | 0 |

新增 12 格驗證描述，對應 Barkly、Meeka Cascade、Narraburra 和 Charley Creek South 的探勘活動。每案新增階段代碼、類別及文字，由有日期原文、Project Scope 與型別化用途共同支持。46 格原有正式科學值的內容、Scope、來源、公式及精度逐格保留。SQLite 候選 67、驗證通過 47、正式選值 41。MCDA R1 6、S1 2，完整 R1＋S1 兩案的排名及敏感度與 R78 等價。六構面完整案為 0。[逐格差異](census_archived_publication_census_delta_v1.tar.gz) · [獨立 MCDA 核對與實際矩陣](census_archived_publication_replay_v1.tar.gz)

## 決定 18

26 份歷史 SHA 的清冊中，五份同版原件具有可驗證的固定 Git 提交、完整樹路徑、原始 bytes 與公開取得 URL。另有 15 份缺固定樹中的同版 blob、五份是 V2 產製的政府聚合、一份缺公開取得 URL。核准五份原件的封存上界皆為臺北日 2026-11-25。研究保留各自的發行人日期、觀測日期、實際取得時間與近期公告資格。兩個場景的原始來源版次相同，保留 R78 的 260 筆 HTTP 取得事件，另有五筆從固定 Git 物件復原。新增網路原件取得為 0。兩側皆核驗 244 個唯一 SHA，開啟場景 216 個符合時間資格，排除側 211 個。[原件與 Git 證據](census_archived_publication_originals_v1.json) · [開啟清冊](census_archived_publication_sources_on_v1.json.gz) · [排除清冊](census_archived_publication_sources_off_v1.json.gz)

固定 30 格取得文件時間資格，30 格仍因對應用途證據受阻。用途首關包括 16 格同聲明資源 Scope、4 格原報內容、3 格礦床分類、3 格階段、2 格上市歸屬及 2 格位置。Census 的五案 overview_note 增列經驗證的來源資訊。兩個場景的 837 個 MCDA 準則判定相同，無替代選值、排名、敏感度或科學格增減。[固定 30 格時間證據](census_archived_publication_temporal_cells_v1.json) · [用途逐格清冊](census_r79_purpose_dispositions_v1.csv.gz) · [排除場景逐格差異](census_archived_publication_exclusion_delta_v1.tar.gz)

## R78 待驗證格

| 固定母體 | PASS | FAIL | BLOCKED | NOT_RUN |
| --- | ---: | ---: | ---: | ---: |
| R78 待驗證 175 格 | 12 | 10 | 153 | 0 |
| 決定 18 的 30 格 | 0 | 0 | 30 | 0 |
| 去重聯集 198 格 | 12 | 10 | 176 | 0 |
| 歷史固定清冊 1,180 格 | 77 | 10 | 1,093 | 0 |

12 格階段文字經實際候選確認。10 格預測在型別化驗證因產品或量測基準被拒。其餘受阻保留已查的原件版本、頁／位置、首個阻礙及尚未進入的後續關卡。R78 固定 1,180 格中的 65 個既有通過格保留，本輪再補 12 格。 在 2,500 格 V2 歷史有值對照中，R78 的剩餘空白為 1,115 格，R79 為 1,103 格。查核覆蓋 198 個聯集格，144 個引用 SHA 在兩套 CAS 分別驗證。用途分類和證據輸出兩次相同。原始候選探索收據分別保存，冷重播重新核對其中引用的原件與實際投影。[逐格證據與驗證](census_r79_purpose_evidence_v1.json.gz) · [用途收據](census_r79_purpose_receipt_v1.json)

- 資源與公式檢查 75 格，核對 98 份原件和 4,711 頁，辨識 65 列原生資源表，重查 55 列的科學限定條件。兩頁 OCR 只產生封面或標誌線索。Lyons 已定位 0.69 Mt、0.33% 及 2,266 t，對應的物種組成基準仍缺證。Wudinna 在原始 LSE 頁面定位 150 Mt、470 ppm、70,400 t，歷史衍生公式需要的同一聲明個別氧化物輸入仍不完整。[資源原件檢查](census_r79_resource_original_reread_v1.json.gz)
- 階段、礦床及預測檢查 119 格，主要清冊讀回 125 份 PDF、3 份 HTML，合計 6,383 頁或片段。另檢查一份歷史 PDF 首頁及 23 條既有替代路徑。七次 OCR 中六次產生候選文字、一筆受阻。[文字原件檢查](census_r79_text_original_reread_v1.json.gz)

## 發行人近期原件缺口

固定缺口 67 案按案分類。近期原件視窗為 2025-11-29 至 2026-11-28，原有具名原件涵蓋 26／93 案。缺口中，53 案缺同案或同 Scope 的近期原文，8 案仍缺發行人或公開日期證明，3 案文件的點名證據不足，另外發行人與 Scope、可取得位置、原始請求 503 各 1 案。58 案有 174 筆索引紀錄，9 案缺索引證據。索引完整性未獲證明，決定 16 保留 63 個 UNKNOWN 及 4 個既存狀態，本輪新增不適用為 0。一份較早的 iTech 索引原件讀回受阻，對應案別及 SHA 留在收據。[67 案缺口表](issuer_gap_classification_v1.csv) · [來源讀回與適用性收據](issuer_gap_classification_receipt_v1.json)

## 驗收及工程成本

F0–F4 通過。兩份本機 CAS 各自冷重播 8 份科學產物並逐位元比對，排除場景也重播 8 份。固定 475 格與凍結留出各自核驗，SQLite 完整性及外鍵檢查通過。本機套件共執行 673 項測試，跳過 0 項。Chromium 核對新舊候選切換、雙語、證據鏈與正式指標隔離，另在五案的網站證據框核查封存提交、URL、原件 SHA 及日期上界。獨立 Oracle 的三案完整面板、淨增一個 R1/S1 鍵兩項假設皆為 FAIL，觀測結果分別為兩案與零個新增鍵。175 格結案狀態為 PASS。

GitHub Actions 的科學程式提交已執行 Static and unit、Exact resource integration、Browser interaction and release integrity、治理及網站驗證。五項合計 174 runner 秒。[遷移驗證](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46406532253) · [瀏覽器驗證](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46406532277)

| 本機路徑 | 秒 | 峰值 RSS（MiB） |
| --- | ---: | ---: |
| R78 受控重建 | 106.12 | 106.0 |
| R79 開啟場景建置 | 54.71 | 106.3 |
| R79 排除場景建置 | 46.75 | 106.5 |
| R79 冷重播 A | 55.08 | 106.6 |
| R79 冷重播 B | 56.64 | 106.6 |
| R79 排除場景冷重播 | 57.94 | 106.3 |
| R79 歷史原件回讀 A | 64.18 | 134.6 |
| R79 歷史原件回讀 B | 62.71 | 134.7 |
| R79 產生網頁展示 | 58.28 | 155.6 |
| R79 Chromium 一般驗收 | 18.50 | 309.2 |
| R79 Chromium 封存來源查核 | 5.05 | 185.4 |
| R79 測試與真實原件套件 | 312.03 | 226.3 |

受控 R78 重建與 R79 使用同一工作區，但來源規模、同時執行負載與 Linux 頁面快取不同。額外開啟與排除場景的重建時間單獨列出。Python 模組 100→102，靜態依賴邊 563→572，循環及跨模組私有引用均為 0。最大 AST 分支 49、P90 19、跨模組重複函式組 4。程式淨行數為 `src` +834、`tools` +382、`tests` +393。[檔案生命週期](../development/file_lifecycle_r79.csv) · [指紋與各路徑量測](census_archived_publication_release_receipt_v1.json)

封存政策適用本輪固定的五份 SHA。對照確認其他同 SHA 擷取只有較晚取得時間，現行相關的發行人公告資料未提出衝突。本輪的四案階段證據由獨立原件支持。若未來將封存證據擴用至新來源或探勘階段，須先驗證跨擷取的發行日矛盾及階段屬性的日期來源。F5 缺正式獨立故障域讀回證據，保留候選預覽。
