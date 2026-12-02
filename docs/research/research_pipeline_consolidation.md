# 第 74 輪研究管線整理與等價驗收

基準是 `8ffd7097dd6d88d9dd208f9fc58cfc60ce31520a`（PR #73）。本輪的實際重構程式為 `6c0cc9d4460ec32f7f3b5b1367a6db193101f3a3`。研究截日 2026-11-28（Asia/Taipei），固定 93 案、51 欄、150 個唯一來源 SHA 和 `au_ree_census_evidence_fill_v4.json`。已封存的研究候選 `819a776349e3f2430154295d296adcef0862cebed903f3d9ef9fc6a503df6217` 使用科學提交 `4086813149f9e50ab24cf8daa488a1a444dbfb32`。[固定原件與科學基準](census_method_decisions_production_receipt_v1.json)

## 工程實作與量測

第一個提交 `f387266` 先以 Mt Weld、Cowalinya、Wudinna、Redlings、Wolverine 五份 SHA 固定的原件保護七個模組。正反例涵蓋正式與展示並存、估算日、Scope、Temporal Gate、伴隨影像、原表定位和欄頭證據。基準 5／5 通過，GitHub Actions 沿用既有的原件下載與 SHA 核驗。

研究輸入使用結構化讀取介面，SQLite 的直接衍生值寫入仍透過原有科學規則重算。原件資源記錄及精度驗證位於抽取與聲明綁定共用的底層模組，原報文字、表格和幾何定位透過明確介面供抽取及展示共用。把 92 個私有符號引用從執行鏈移除，涵蓋 31 個 AST 匯入敘述。相依邊的符號、檔名、行號及兩組基準強連通分量逐條留在收據。[架構掃描收據](../development/research_pipeline_architecture_v1.json)

| 同一全 `src/` 掃描 | 基準 | 本輪 |
| --- | ---: | ---: |
| Python 模組 | 92 | 96 |
| 內部 import 邊 | 493 | 503 |
| 強連通分量（至少兩模組） | 2（10＋2） | 0 |
| 跨模組私有符號引用 | 92 | 0 |
| 函式 | 1,404 | 1,447 |
| 最高 AST 分支分數 | 85 | 49 |
| AST 分支分數 P90 | 19 | 19 |
| 跨模組完全重複函式體群組 | 4 | 4 |

| 基準前五入口 | 基準 → 本輪 | 降幅 |
| --- | ---: | ---: |
| `web_publication._check_census` | 85 → 16 | 81.2% |
| `research_delta._census` | 82 → 32 | 61.0% |
| `normalization.normalize_measurement` | 61 → 33 | 45.9% |
| `source_inventory.inventory_sources` | 58 → 25 | 56.9% |
| `census_science._derive_components` | 57 → 28 | 50.9% |

另將 `project_attributes.review_attributes` 從 57 降至 26，`comparability.contained_mass_shadow` 從 51 降至 27，使全域最高值低於 50。分數下降主要來自將原本共用的流程分配給可獨立驗證的責任。附表另列出各拆分函式及組內分支總量。新介面增加了模組及直接邊，但兩組循環均解除。SQLite 為維持既有寫入驗證，仍經由單一衍生准入介面使用科學公式。

| 拆分責任 | 新入口及各輔助函式分數 | 組內分支總量 |
| --- | --- | ---: |
| Web Census | 16、18、16、17、20 | 84 → 82 |
| 研究差異 | 32、5、8、12、9、21 | 81 → 81 |
| 正規化 | 33、16、6、11 | 60 → 62 |
| 來源盤點 | 25、7、7、8、8、8 | 57 → 57 |
| 氧化物組合 | 28、9、22 | 56 → 56 |
| 文字屬性 | 26、23、4、7 | 56 → 56 |
| 影子含量 | 27、26 | 50 → 51 |

組內分支總量按各函式的 AST 分支分數減去各自的基本分 1 後加總。仍保留判斷流程中的科學與資料完整性條件。

## 檔案生命週期

固定清冊 222 路徑包括 `src/` 98、`tools/` 55、研究設定 69。封存兩份只用於歷史比較的工具與兩份單次原件重取得設定，保存位元及原 Git 路徑的取回方式。新增可重跑的架構掃描工具，現行 `tools/` 55→54、研究設定 69→67。逐檔記本輪分類、作用、相依和原路徑，保留所有現行研究設定及資料證據。[逐檔處置](../development/file_lifecycle_r74.csv) · [封存取回方式](../../archive/README.md) · [現行研究入口](../development/CURRENT.md)

```bash
PYTHONPATH=src python -B tools/architecture_audit.py \
  --baseline 8ffd7097dd6d88d9dd208f9fc58cfc60ce31520a \
  --candidate HEAD --out /tmp/au_ree_architecture.json
```

本機逐一核驗 55 個既有 V3 發布閉包。四份封存檔皆無直接路徑或內容 SHA 依賴，且從基準 Git 版本取回的位元與新封存路徑一致。兩支歷史工具實際恢復並執行，兩份歷史重取得設定在固定清冊下離線驗證。測量提交 `76e031d` 的 `src/` 增刪 1,376／1,038 行、`tools/` 297／300、設定 0／35，涵蓋介面換用、責任拆分、掃描器與封存。[逐檔及恢復收據](../development/research_pipeline_architecture_v1.json)

## 封存與重構後的科學等價

封存候選 `819a…` 各以兩份不同 inode 的本地 CAS 冷重播，兩份都核對完整 352 物件、原始科學提交及 8 份科學輸出。上一候選 `30c4143…` 也從其原封存成功重播。完成四檔封存後，使用 `76e031d` 再次核對雙份 F4、重算八項輸出與起跑收據，並驗證原有候選網站。

重構程式另於兩份獨立還原的 CAS 實際建置，以相同固定科學歸因與 R73 執行結果比較 8／8 科學產物，全部逐位元一致。4,743／4,743 格逐欄結果與證據血緣相同。SQLite 完整性、外鍵、結構及逐表邏輯列雜湊一致。獨立 MCDA Oracle 四組與基準相同，R1 比較數為 5／4／3／3，完整 R1＋S1 為 2／2／1／1，六構面完整案皆為 0。保留 40 格正式科學值、71 格已核驗描述及 7 個可比較鍵。

固定 475 格在兩份 CAS 重新執行。狀態、時間、聲明、文字、數值及漏斗共六份收據，在兩個工作目錄與 R73 原收據逐位元相同，合計耗時 70.32 秒，峰值 136,920 KiB。逐格原因可以用同一份已封存收據查回。[固定母體逐格證據](census_method_decisions_production_receipt_v1.json)

另用實際執行的重構提交做正常身分建置，並以 R73 程式及同一歸因重算控制組。兩者 8／8 科學產物及 SQLite 均一致。相對於原封存身分，6 項原始檔的 SHA 受 Observation Release ID 血緣改變。兩組完整 SHA 及對照結果均入收據。此驗證在隔離工作區執行。

兩次獨立歷史原件回讀及候選展示建置相符，網站產物重現清冊 SHA `3fa3b43d5a418d5977991ea8f6df0b3bee9df121e3849c242374ac48c97e4648`。Chromium 156 通過新舊候選切換、證據、雙語、錯誤快取、9 個 GIS 點位及四組 MCDA。完整瀏覽器測試為 22.80 秒、峰值 305,756 KiB。實際候選預覽及其資料清冊保持原版本指紋。

| 驗收 | 結果 | 驗證範圍 |
| --- | --- | --- |
| F0 | PASS | 核對固定 93 案登錄及其版本。 |
| F1 | PASS | 固定來源清冊、150 個唯一來源及 CAS 物件。 |
| F2 | PASS | 驗證觀測、正式選值、SQLite 與四組獨立 MCDA。 |
| F3 | PASS | 八項科學產物和完整 93×51 Census。 |
| F4 | PASS | 兩份本地 CAS 中的原封存逐位元重播及同歸因實際重構建置。 |
| F5 | BLOCKED | 兩份本地 CAS 處於同一故障域，尚缺獨立故障域及讀回證據。 |

## 執行成本

同機、相同輸入及科學歸因，依序以新子程序重建。基準 24.07 秒、峰值 RSS 95,756 KiB，重構 25.39 秒、95,756 KiB。另一份還原 CAS 的重構建置為 24.61 秒、95,500 KiB。原封存冷重播分別為 30.50 及 31.03 秒，峰值 95,156 與 94,900 KiB，兩次同時啟動。量測保留實際 Linux 頁快取狀態限制，同機亦執行其他驗收工作。

本機完整原件測試 581 項全部通過，無跳過，耗時 301.93 秒、峰值 195,460 KiB。PR #74 原件整合實際執行五項新增固定原件測試，五項均通過。首個 PR CI 的五項適用作業消耗 187 runner-seconds，PR #73 為 197 runner-seconds。[PR #74](https://github.com/lleeoo0611-stack/AU_REE_V3/pull/74) · [五項原件 CI 日誌](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46288049416/job/141425091395)

程序以 `research build`、`research replay --offline`、`research compare`、`research build-display`、`research build-site`、`research verify-site` 依現有契約執行。重構與基準的實際執行 SHA、固定測試歸因、輸入與實際輸出 SHA 分別保存。[現行操作](../development/CURRENT.md) · [科學驗收收據](research_pipeline_consolidation_receipt_v1.json)
