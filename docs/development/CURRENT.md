# AU_REE_V3 現行研究入口

## R366　物理量與研究資格分層

[操作手冊](sqlite_study.md) · [驗收收據](../research/round_summary_r366.json) · [階段目標](evidence_roadmap.md)

截日 2026-12-15，Store 5。先核對關閉的 R365 參照檔，另建工作庫，再執行 `research coverage --cohort fixed --database "$WORK/research.sqlite"`。原版所有 2,801 筆事實、91 筆正式值與 153 條跨文件關係保留。全庫 3,231 筆中 2,903 筆具備其量別所需的語境，2,653 筆能沿錨點或完整上游回到精確原件，578 筆候選尚缺完整追溯。已處置與已具正式資格分別計數。

| 93 案 × 研究量 | R365 舊路由 | 同口徑舊基準 | 現有觀測含實驗 | 其中語境完整 |
|---|---:|---:|---:|---:|
| 礦石量 |44|44|45|39|
| TREO 品位 |37|34|35|28|
| TREO 含量 |37|34|35|32|
| NdPr 質量 |30|4|8|8|
| DyTb 質量 |0|0|6|6|
| 磁性稀土占比 |0|0|9|9|
| 每噸礦石 REO |0|0|23|23|
| 年供應量 |25|10|10|10|
| 開發階段 |82|82|82|82|
| 可回收 REO、基礎設施距離、經濟指標（各） |0|0|0|0|
| 合計 |255|208|253|237|

原路由有 47 個組合未通過量別重驗。重新辨認 12 組、以實驗推導新增 33 組，按專案與指標去重。對照原始集合增 41、撤回 43，四組有不同來源或路徑補上。沒有刪除原觀測。單位換算須看分母，例如 NdPr 占 TREO 的百分比不能當作全礦品位。122 筆同列讀值、15 筆氧化物與 16 筆礦物組成擴充實驗輸入，直接讀值未額外增加獨立指標。290 筆實驗輸出保留原有 13 筆。已核對 212 組有相容輸入的脈絡及公式，缺件的組合另計。

原 1,077 項任務有 198 項可結束重複尋值，879 項仍受阻，其中 847 項缺同一脈絡的相容輸入。九項決策準則的 837 個狀態與數值未變，651 個排除說明改為尚無核准選值。7 案 R1、2 案 S1。Wudinna、Browns Range 在三方法和三組權重依序第一、第二。移除 S1 後固定兩案的第一名為 Browns Range，擴充至七案為 Mt Weld。兩種移除試驗皆不構成新排名政策。

| 已具 R1 的其餘專案 | 要完成 S1 仍缺的證據 |
|---|---|
| Barkly | 目前僅 Inferred，570 ppm MREO 截止品位、公告上界及同版四氧化物選值均不符合 S1。重新核發還缺原出版證明。 |
| Cowalinya | 僅 Inferred，400 ppm TREO−CeO₂ 截止基準不符，仍需合格估算與同版四氧化物。 |
| Goschen Area 1 | THM 截止基準下原報組成與含釔 15 種氧化物分母不一致，需相同聲明下完整組成。 |
| Mt Weld | 2.5% 資源聲明缺同版四氧化物或明確組合定義。2.8% 儲量表與 DyTb 合計都不能替代。 |
| Redlings | 四項組成可驗算，僅 Inferred 且只有公告日上界，仍缺合格分類和明確估算日。 |

另五案 Nolans、North Stanmore、Splinter Rock、Circle Valley、Jupiter 只有可重播的推導含量，缺同聲明正式直報選值。六個礦砂案均缺對應載體的 TREO 化驗，Avonbank、Coburn 另缺載體比例。不得把 HM 重量當成 TREO。

歷史與合併驗收分列。已恢復 06a30483 原件。WA 6f0db2a7、Yttria 6e27df83、歷史上市清冊 6ccc704a、取得收據 03a60bc4、Barkly 出版證明 5c25aa33 未恢復。舊地理驗收另缺 GA 原始取得收據 241d4f79 等物件。兩個地理測試失敗、一個歷史公告讀回事例發生錯誤。F5 受阻，禁止正式發布。私有 SQLite 及瀏覽快照不入庫。

## 歷史紀錄　R365 SQLite 統一研究入口

[資料庫操作](sqlite_study.md) · [逐檔處置](sqlite_retirement.md) · [現行階段目標](evidence_roadmap.md) · [驗收與指紋](../research/round_summary_r365.json)

R365 使用 Store 第 4 版。新工作由研究指標、材料流及證據依賴驅動。選值直接取用 SQLite 的合格觀測。舊候選只在一次遷移時讀取，舊收據及重播命令繼續保存。截日維持 2026-12-15。查詢 `research_results` 時應保留狀態、估算與分類，禁止選取任一非空觀測當成正式值。

兩次獨立建庫一致。93 案原始 2,448 筆主要條目與 222 筆其他條目可逆還原，91 筆科學值全部相符。153 條跨文件研究關係均保留原始資格。12 案 TREO、7 個 R1、2 個 S1 及兩案共同排名相符。本輪沒有新增正式科學值。歷史完整發布查核仍缺 CAS 物件，F5 受阻，未授權發布。舊研究與發布轉接器保留至必要驗收完整通過。

## 歷史紀錄

以下指令及舊目標用於重現各版本。新工作請依上方入口。

## R364　缺格原件重查與可取得下限

[逐格稽核](../research/census_gap_audit_r364.json.gz) · [逐筆增量](../research/census_evidence_r364.json.gz) · [收據](../research/round_summary_r364.json) · [重建方式](../../research/census_recovery/README.md#recovery-audit)

在 R363 主線 `9c4ff91` 重查 R362 同一母體。截日 2026-12-15，Asia/Taipei。17 案增加 18 格，原有值零變更。研究候選 `9871e04909242865a0b8e4ae156cd3a695d68f9b9202c13b80629dd0af5d88a4` 沒有寫入正式網站、SQLite 或發布指標。

|量測|原值|結果|變化|
|---|---:|---:|---:|
|展示有值／4,185|2,016|2,034|+18|
|全格覆蓋率|48.17%|48.60%|+0.43 個百分點|
|排除 161 格不適用／4,024|50.10%|50.55%|+0.45 個百分點|
|正式科學條目|91|91|0|
|已綁定估算範圍的專案|45|45|0|
|TREO 含量，M&I 加 Inferred|58|58|0|
|15 種氧化物|358|359|+1|
|NdPr、DyTb|30、26|30、26|0|
|可比較鍵、完整 R1＋S1、完整六構面|9、2、0|9、2、0|0|
|可由本次工程修復證明的漏讀|18|0|−18|
|以充分證據確認未揭露，限本次缺格|0|0|0|
|未解決|2,008|1,990|−18|
|證據不足，J|1,699|1,699|0|
|已知既有值受損、已知違規晉升|0、0|0、0|0、0|

**回收的內容**　7 格礦床描述包含 3 格明標探勘模型、3 格原報地質描述和 1 格政府圖例。7 格是礦權代表點，含 6 個歷史範圍及 1 個季度權益範圍。用另一套 OGR 幾何、EPSG:3577 投影、面積重心及反轉換核對至小數 6 位。它們不能用作礦址距離。3 格是有條件的產品或試驗副產品，不能當成已投產或年產量，其中兩個既有 ID 共用同一份公告。18 格涉及 12 個主證據 SHA，不能算成 18 份獨立文件。

**回收的資源數字**　Mt Weld 第 67 頁表 3.2 的 Central Lanthanide 與 Duncan，2011-03-16，截止品位 2.5% REO。將分離單位與分類列對回合計列，取得 Y₂O₃ 1,680 ppm。分級加權約 1,672.09 ppm。有差異標誌，僅供歷史原文展示，未用於現行估算、已揭露元素計數、衍生或排名。

**缺口如何核對**　所有缺格按 Project ID 和 Column ID 唯一計算。原來 7 格標為未報告，重讀後有值，故不將這個標籤視為未揭露證明。A 代表本輪有實際回收支持的漏讀下限，無法據此斷言工程問題已清空。B 欄義、C 同版跨文件、D 已具備運算條件、G 確認未揭露、H 新確認不適用均無足夠依據列為剩餘主因。I 有明確不相容或衝突 67 格。E 有缺失歷史版本 110 格、F 有受阻紀錄 114 格。J 仍有 1,699 格證據不足，含未能證明數字用途或同版關聯的項目。已知來源存在不保證包含目標值。

- 兩次從 PDF 原件重讀 694 份、9,089 個直接頁、含前後頁 11,770 頁，108 頁有 OCR 文字。354 格線索子集涵蓋 74 案、602 份 PDF、3,847 個直接頁和含相鄰頁 7,193 頁。命中數不能當頁碼，同 SHA 的多路線索取聯集，修正 23 格的頁碼和 27 格的命中數，不影響填值。5 格能核對目標欄位並展示，包含 4 格礦床和 1 格氧化物。其餘 349 格為 E 48、I 40、J 261。217 格氧化物另核對 943 個文件頁，僅 1 格可用，24 格不相容，192 格不確定。線索、命中及真值分開記錄。
- 48 案涉及的 1,514 格回收 12 格，剩 1,502 格。掃描 1,797 份原件、64,790 頁，在 904 份技術文件核對引用，沿用 845 份同版檢索、另查 59 份。查別稱、持有人、登記、歷史權利、公告、研究及其他礦種。Kalkaroo 的單表缺乏單列 REE，Rankin Dome 的否定陳述只到當時，46 案未知。未推論現在仍無 MRE。ASX 的一份新原報為石墨勘探目標，另一個發行人 PDF 連結轉到 HTML。沒有換版或新增採納。歷任持有人、改名及併購鏈仍不完整。
- 政府總列的日期與 1,780 Mt、2,939 kt 同時指向 Jupiter。發行人原報證明該礦床從屬較大範圍且已有更新。撤回 Greater Brothers 的 3 格試算，未重複採用。同頁相鄰表、重礦物、鈮磷和分類衝突均留痕。Yttria 可驗證 7 份重刊及公告引用，仍無該版首發日。保留日期上界。
- 378 格前置需求包含 299 格計算和 79 格研究或產品依賴。新增 3 格產品，無新計算值。跨路由重算全部 361 格待算欄，333 格缺輸入、20 格只齊部分、8 格不相容，再算無新增。按相同 91 個既有展示計算遮值回推，要求數值、單位、聲明及文件一致，從 50 提高到 68。另有 4 格數字相同但版次不符，19 格棄答。與 91 筆正式條目為不同集合。
- 正式資料以 91 筆固定 lineage 逐筆比對，額外 9 個無正式鍵的驗證標章不計入。新增值全為展示用途，未發現已具正式資格卻遺失的輸入。無新合資格的 Observation 可送 SQLite 或 MCDA。逐格保留原來的資料，沒有足夠的獨立標註量測全部誤採率。

**可取得範圍**　已驗證下限 2,034 格，已證實可立即再填的格數為 0。假設 E 每格都能找回且通過，僅這一組可到 2,144 格（51.23%）。再假設 F 也全部成功，可到 2,258 格（53.95%）。兩者皆為限制情境，不含未知組或連鎖增量。公開資料真正上限未量測，無法判斷距上限多少。各線索、估算及計算子集有交集，不得加總。

**驗證與成本**　Stage 0 的 120 題與 5 組定位及跨頁對照前後輸出相同。固定題耗時 16.70 → 21.64 秒，RSS 220,112 → 220,980 KiB，測量有並行負載。獨立發行人組仍只對 12／25。正式模組 231、靜態相依 1,474、循環和私有引用 0、最大分支 49、重複組 4 均未變。研究模組 111 → 116，相依 331 → 362，增加維護成本。沒有新增模型呼叫。完整單元 1,580 項，1,446 通過，134 跳過。新舊候選各以桌面、手機驗證。兩份 CAS 從原件重播，最後的頁碼聯集修正分別重建證據，再與完整執行核對，詳見收據。首次並行複製超出記憶體，改用逐份複製後重跑。

**正式驗收仍受阻**　歷史 R99 的 v16 重建缺 `03a60bc4…`，內容替代版本 `6ccc704a…` 亦不在可用 CAS。兩次歷史重播都回報缺物件。完整命令失敗。F0、F1、F3 未執行，F2、F4、F5 受阻，O2 沿用失敗。未更動凍結成果。治理停止條件尚未滿足。

## R363　核對數字的單位，隔離同頁異案

[逐案與逐題收據](../research/round_summary_r363.json) · [重播](../../research/census_recovery/README.md#unit-replay) · [階段驗收](evidence_roadmap.md#unit-progress)

**新增 155 個有第二讀法支持、同頁有稀土化學線索的數字與單位位置。新增合格估算、展示格、正式值、比較鍵和完整樣本均為 0。** 基準 `b252fed`，沿用 2026-12-15 台北截日與 R360 候選。網站 2,016/4,185 格有值，161 格不適用，2,008 格未決。正式科學值 91，準則鍵 9，完整 R1＋S1 兩案。

|相同輸入|主線|第一次驗收|修正後|
|---|---:|---:|---:|
|R362 的 66 個定位，已轉回歸|57|66|66|
|五份新文件的 150 個定位|76|78，首次盲測|150，已轉回歸|
|另兩家公司的 25 個版面對照|0|12|12，留出未調參|
|原報清冊的數字與單位位置，按 SHA、頁、列、欄去重|365|—|1,138|
|第二套引擎支持的原報位置|263|—|722|

新增的 459 個雙讀位置中，另 304 個所在頁沒有稀土化學線索。這些數量包括非稀土表，重刊可有不同 SHA。不得把數字的位置當成觀測或估算。舊 239 個未核對輸出已全數複查，230 個有獨立讀法支持，9 個誤用前表表頭的輸出已撤回。歷史採納沒有撤回。

48 案仍有 44 案無法將引用歸給本案原報。Duke、Durack、North Dam 及 Kalkaroo 有 58 條線索，原報仍欠可歸屬的稀土分類列。額外搜索 671 組專案與文件的 3,032 個索引頁次。62 個同頁線索有 47 個未讀到帶單位的分類量、5 個表題指向其他案、10 個來自同業對照。後者所列 MRD 兩個日期可查到 3 份同日文件，僅一份具相符的發行人登錄。不可把 MRD 的資源列轉給 OD6。詳見 `evidence.target_review.related_sections` 與 `evidence.cohort`。

固定 120 題答案不變，153 條估算關係不變。原報搜尋 24.48 → 24.18 秒，峰值 608,692 → 608,996 KiB。另花 4.32 秒複核兩批原報。離線使用同一 CAS 的 1,797 份已驗證快取，無新下載或付費推論。兩次重播一致。F0–F4 本輪未重跑，F5 仍受阻，O2 維持失敗，沒有發布。

## R362　找回三份原件，分開驗證數值位置和估算版本

[逐案、逐題收據](../research/round_summary_r362.json) · [重播](../../research/census_recovery/README.md#physical-replay) · [階段限制與下一輪](evidence_roadmap.md#physical-progress)

**這輪能判讀更多原文，新增合格估算仍為 0。** 固定主線 `85885c6`、2026-12-15 台北截日及 R360 候選。1,797 份原件的 64,790 頁已篩查。另在獨立評測目錄核回三份指定 SHA 的 ASX PDF，共 21,157,310 bytes。原清冊與選值不動。

|對照母體|舊方法|本輪|如何解讀|
|---|---:|---:|---|
|10 組估算關係|7/10|10/10|單補原件為 8/10，單改程式仍為 7/10。3 筆同估算判對，誤合併 0。|
|開發組，8 份文件|28/69|69/69|原先百分號與相鄰單位黏連。先找回 43 個，再保留多行單位並要求雙向唯一對齊。|
|獨立位置留出，6 組發行人、10 份文件、808 頁|0/66|57/66|只給 SHA。找回率 86.36%，低於 90% 目標。9 個漏讀都是讀不到單獨的 Mt 單位。標註內單位或數字誤讀 0，另 239 處未獨立評判。|
|跨頁關係，30 份文件、56 個位置|0/40 正例，16/16 反例|40/40 正例，16/16 反例|舊法只回報已繼承格線的續表。新法另記表號明示的延續關係，禁止直接帶入單位或數字。|

舊題庫 120 題均保留。公開取回的 Mt Weld 兩份年報分別在第 120、136 頁的表 2 註腳注明 2025、2026 年 6 月 30 日。原報第 2、9 頁指向 2024 年 6 月，保留兩張表的出處，不推定月末日期。即使不提示頁碼也能排除兩組跨期移植。Goschen 公司總表無法證實與 Area 1 同一範圍，保留證據不足。其餘對照維持結構 58/58、欄義 86/86、指定位置原值與單位 70/70、歸屬 58/58、展示 8/8、正式用途 9/9、MCDA 用途 7/7。修正按欄義分組重複計數，四組對照統一重評。

**為何沒補格**　48 案仍有 44 案缺可歸屬的原報。另 4 案 58 組引用的 22 份原報共 465 頁，18 份未找到目標氧化物標記，4 份缺可用分類量，另有 6 份缺專案登錄，兩類統計重疊。合併舊定位與歷史網址後，24 案有 131 組專案與原件可再讀，去重為 123 份。找到 365 處不重複的數字與單位線索。三處同頁命中分別是 Grass Patch 文件內的 Splinter Rock 表、Duke 文件內的 Cowalinya 章節、Rankin Dome 的財務條件。其餘 24 案沿用逐案找件方向。證據見 `evidence.target_review.inventory` 及 `evidence.cohort`。

Voyager 和 Kenny 的歷史網址均已取回 PDF，均不同於指定 SHA。Voyager 首次回應只存於臨時空間，重取時 SHA 又改變。用第二次的 292 頁與 Kenny 的 18 頁比對，各與相同網址既有 12 版逐頁文字相同。影像是否完全相同未量測。兩件仍缺指定版次。

**成本與研究邊界**　固定題庫 14.35 → 15.47 秒。補件後舊讀取器 15.41 秒。留出定位 6.46 → 5.76 秒。完整檢索快取同為 1,797 次命中，24.18 → 22.07 秒，RSS 608,520 → 605,888 KiB。單次耗時受執行環境影響。研究程式模組 111 不變，靜態相依 330 → 331，最高分支 49。零付費推論。相同 CAS 的原報檢索、固定題庫及三組定位重跑位元相同。網站 2,016/4,185 格、正式科學 91 格、比較鍵 9、R1＋S1 兩案均不變。未重跑正式 F0–F4，F5 仍受阻，O2 仍失敗。沒有更新發布指標。

## R361　從重述找原報，核對資源估算版次

[逐案收據與關聯](../research/round_summary_r361.json) · [重播與查詢](../../research/census_recovery/README.md#estimate-links) · [階段驗收](evidence_roadmap.md#estimate-progress)

本輪鎖定 R360 的 2026-12-15 台北截日及 1,797 份原件。R359 的 23 案有同頁線索、16 案沒欄位線索、9 案存取受限，逐案與 R360 核對均未換案。48 案檢查 4,673 個案頁組合，另對照前次的 135 處頁面定位。收據 `evidence.cohort` 逐案保存定位、判定、缺件 SHA 與下次應找的文件類型。

|同一批 8 組封存引用|找回|漏連|排序第一|全部候選|
|---|---:|---:|---:|---:|
|僅比對原表|0|8|0|19|
|加入公告引用日期|5|3|5|513|
|加上短礦床代號、封面線索及對齊單位|8|0|8|578|
|排除時序與歸屬矛盾後|8|0|8|115|

比對對象是已知有重述或原報的查找任務。選過的報告 SHA 可供查詢，原報標籤在排序後才比對。這 8 組參與過除錯，不能外推至新案。重播兩端頁面及引文後，7 組保留引用關係，僅 Nolans 由既有 C-24 讀值器複核同一估算並重算 974 kt。未標註的 107 組不具選值資格，整體精確率未量測。Brockman 的另三份文件共 6 列 M&I 或 Indicated 證據均未跨版帶入。與 Yangibana 同公告第 14 頁的兩個區段分別回到第 47、28 行。

**為何仍未補格**　44 案沒有可歸屬的原報連結。Kalkaroo 53 組、Durack 2 組、North Dam 2 組、Duke 1 組引用，對照 22 份可能原報，原生表格紀錄都缺唯一對應該案的分類列。逐句覆核的第一個障礙分為 33 組多日期、17 組無唯一局部案名、6 組沒有稀土化學基準、2 組財年日期。另有三個查找目標經核對分別為鄰句兩個、財年一個，已排除。未從這份原生文字樣本推定發行人未揭露。

**增量與成本**　未新增對外請求，新增原件、展示值、正式值及可比較鍵均為零，沿用 R360 候選 2,016／4,185 格，正式科學格 91、可比較鍵 9、完整 R1＋S1 兩案。冷讀原件 293.816 秒，重用 PDF 19.208 秒，重用判讀 5.010 秒，三次壓縮輸出 SHA 一致。同一 CAS 上的重播不能證明獨立備份。F0–F4 未重跑，F5 仍受阻，O2 仍失敗。未修改發布指標。

<a id="document-scores"></a>
### Stage 0　同題前後對照

本輪啟動後，PR #360 新增 Stage 0。以 `77f5519` 的 Git 匯出檔回溯跑相同評分器，與 `ee68eb3` 對照。題目共 120 題，涵蓋 18 組發行人及 34 份文件。同題可計入數項能力。正解只在評分時載入。[重播方式](../../research/census_recovery/README.md#document-check)與逐題輸出見收據 `stage0`。

|能力與範圍|主線|本輪|改善原因|
|---|---:|---:|---|
|結構，表題起點、表頭、單位列及無表頭控制|58/58|58/58|不涵蓋所有跨頁腳註|
|欄義，含 11 個截斷條件與 2 個變動百分比|84/86|86/86|分開增幅和品位|
|原文數字及單位，另核對原報精度及位置|55/70|70/70|五份上下分行表頭共 15 格，兩種計分結果相同|
|案別歸屬，含 3 題隔離表頭控制|55/58|58/58|辨識獨立表號下方的案名及黏連的表題，跨案誤填 0|
|成對文件的估算關係|2/10|7/10|補認兩筆有標題及日期的引用，阻斷三組不同分類。缺原件 3 題未作答|
|用途，依序為主表分類、正式直報及 R1 直報資格依據|7/8、9/9、7/7|8/8、9/9、7/7|辨識分類原文矛盾，保留 Goschen 的警示。未更動歷史選值|

同估算引用的精確率由 1/1 至 3/3，召回由 1/3 至 3/3，漏連 2 至 0，誤合併均為 0。Wolverine 的兩份文件能指回同一原報，分項數量仍有差異，禁止直接移用。用途題誤採 1 至 0，漏採均為 0。沒有由對轉錯的題目。兩版作答各耗 14.324、14.776 秒，峰值約 216、216 MiB，無模型費用。原件未掛載的三題來自 Mt Weld 與 Goschen。

數值召回是給定候選列位置後的辨識，未量測整份文件的發現率。科學用途核對封存證據及直報資格，未重新建立 MCDA。檢查過的 VTM 案全移至回歸分區，歷史留出只餘 WA1 兩題。這些成績無法估計未知發行人的準確率。

**下一輪可直接執行**　先按 `stage0.missing_sources` 找回三份同版文件，建立新發行人獨立留出和跨頁註腳題，凍結後重跑同題對照。由 `evidence.target_review.checked` 依目標 SHA 去重，檢查 22 份原報的跨頁表題、表格上方礦床名和腳註編號。用 `evidence.cohort` 中其餘 44 案的文件需求建立同預算補件對照。保留同公告不同案、不同分類、鄰句日期與財年反例。先固定獨立留出，再量測原報召回、誤合併及合格估算數。只將具原件依據且通過既有規則的結果送回採納流程。

## R360 全部空格與公開引用文件的核對

[逐格與原件紀錄](../research/census_routing_r360.json.gz) · [展示差異](../research/census_evidence_r360.json.gz) · [驗證收據](../research/round_summary_r360.json) · [重播方法](../../research/census_recovery/README.md#公開引用取件與全量離線回讀)

截日為 2026-12-15（Asia/Taipei），候選 `9093d3e7f24bc162acf768bfa70191def997a1c6cff655435f1e8c6e19331ea0`。沿用 93 案、30＋15 欄，逐格核對 R359 的 2,009 個空格。Census 有值 2,015 → 2,016，另有 161 格不適用、2,008 格未決。新增 1 格產品描述，新增資源數值 0。SQLite 正式值 91 筆、比較鍵 9、完整 R1＋S1 兩案、六構面 0 均未變動。未啟用正式發布。F0–F4 未重跑，F5 受阻，O2 沿用失敗紀錄。

- **取件**　從已取得的 PDF 追查公開引用。145 個請求中取得 128 份，扣除已知 SHA 後新增 122 份、3,420 頁。11 個連結回傳 404、4 份超過大小限制、2 個受來源政策限制。新文件中 69 份有公告日，53 份沒有可直接核實的公告日。未以下載日改寫公告日。新原件提及 27 案，其中 9 案尚缺估算範圍，沒有可直接增加的 Census 格。
- **新證據**　由原有 Wudinna 公告第 1 頁標題及第 3 頁文字確認 Mixed Rare Earth Oxides 為試驗中間產品。Sandy Mitchell 第 9 頁的 15 種氧化物與合計 50.16 wt%（含釔）屬獨居石精礦，僅在詳情呈現。兩者均未當作全礦石品位、商業產量或 MCDA 輸入。
- **跨文件**　1,797 份 PDF 共 64,790 頁，其中 484 頁沒有原生文字。檢查 1,195 列原生表格、1,272 段文字與 24 列版面資料。847 個不同的原報列出現 224 組跨版重刊，沒有一組具足可跨版採用的相同條件。1,158 列能確定表註檢查範圍，37 列無法定位。40 列同時綁定日期與邊界品位。這套表註檢查在限定範圍內未辨識到明示的材料和品位分母，不能據此認定發行人沒有披露。
- **表格判讀**　將已有證據版本和新讀值依完整表頭、分類列、單位與附註去重。28 組中 9 組有既有回覆，新增的 19 組合併成一次 GPT-5.4 nano 請求，輸入 5,427、輸出 1,700 tokens。修正合計物種的本地判斷後，有 11／19 組的四項標籤一致。這是同批資料的事後比對，不能當留出準確率。重跑 28 組讀取封存回覆，整份診斷輸出 SHA 相同。模型無權寫入展示值或正式值。
- **未解項目**　依第一個阻礙互斥統計如下。資料缺口 1,744 格，存取受阻 260 格，規則限制 4 格。尚未達成僅剩資料或存取問題的停止條件。

|逐格阻礙|格數|
|---|---:|
|資源聲明範圍不明|819|
|衍生所需輸入不齊|378|
|頁面有線索但數值未綁定|354|
|來源存取受阻|260|
|未發現對應欄位線索|185|
|計算驗證未過|7|
|描述用途受規則限制|4|
|聲明或數值衝突|1|

48 案的資源估算範圍仍無法確認。依該欄判定，23 案有未完成綁定的線索、16 案未找到對應線索、9 案取件受阻。1,037 個氧化物空格中，720 格來自這 48 案，另 317 格已有範圍，其中 217 格有未綁定的線索、100 格缺少對應線索。上述子集合均包含在 2,008 格內。六種衍生欄位在 93 案逐項重算，558 格中有 184 格保有輸出。6 次獨立含量區間核算有 5 次相符、1 次衝突，未用衝突數值補格。

**固定對照與接續**　對應[資料理解階段目標](evidence_roadmap.md)的估算、取件與讀表查核。科學對照為 `7f3fa8d`，開發期間併入 `9c4dd72` 的文件更新。與原清冊按 Project ID 及阻礙逐一比對，23＋16＋9 案均未解鎖，沒有撤回。新增回歸保護 Nolans 2017 年重述對 2015 年原報的明確引用，以及 Brockman 的 Inferred-only 聲明排除 M&I。此二例是既有證據的重播，無法估計全母體誤合併或漏連率。

> 以 `census_routing_r360.json.gz` 的 `cells[].scope_search.cases` 和 `historical_gaps` 為輸入，在同一批原件比對發行人原始聲明和同版表註，分開記錄材料、品位分母及重述關係。使用已凍結的 48 案與兩項對照檢查誤合併、漏連、未判定及可新增的同範圍估算。沒有獨立正解的指標列未量測。

## R359C 依 Census 空格判讀完整表格

[逐筆收據](../research/round_summary_r359c.json) · [離線重播](../../research/census_recovery/README.md#依空格聯合判讀表格)

以 R359B 同版登錄結果為輸入，沿用 R359 研究候選及 2026-12-14 截日。逐一比對 2,345 筆線索，1,209 筆敘述、539 筆缺少局部專案登錄。597 筆登錄表格線索中，180 筆屬相關欄位均已處理的專案，197 筆命中已處理的欄位，13 筆無相符欄義。其餘 207 筆來自 12 份原件、16 頁、25 個表格區段，合併為 9 組不同的技術語境，較逐區段送審少 64%。4 個區段與選定估算同頁，3 個同版不同頁，18 個不同版。每個區段保留個別證據。

- 204 筆指向 Mangaroon 的 Yin 礦床，原報為 Nd₂O₃＋Pr₆O₁₁ 合計。另 3 筆指向 Mt Clere 的 Tower 礦床，原報為扣除 CeO₂ 的 TREO。3 格都仍缺單項證據。展示 2,015／4,185、正式科學格 91、可比較鍵 9、R1＋S1 完整 2 案，增量均為 0。
- 舊欄名 C08、C10 僅標示品位與質量。新版納入表題、完整多層表頭、逐欄單位、分類列及附註。9 組均有單位層，1 組有附註。首次 1 組同時符合本地四項檢查，釐清截斷品位、類別和單位提示後僅重判 8 組，最終 9 組一致。此為同批資料的規則一致性，獨立準確率未量測。
- GPT-5.4 nano 共兩次請求，輸入 6,113、輸出 2,003 tokens。上輪單欄共 3,940 tokens，母體及任務不同。新流程重跑使用兩張收據，9 組皆重用，無須再呼叫 API。
- 兩次本地冷重播各 14.53、13.42 秒，快取重播 4.00 秒，輸出 SHA 相同。峰值約 222 MiB。重用上輪已核驗讀值。未執行新正式研究版本的 F0–F4，F5 仍受阻，O2 仍失敗。未更新網站或正式研究。

## R359B 同一公告的多案證據關聯

[逐筆收據](../research/round_summary_r359b.json) · [重播方式](../../research/census_recovery/README.md#同版公告的多案關聯與歧義欄名)

沿用 R359 候選與 2026-12-14 截日。新增 34 組原件與專案關聯，涉及 33 份原件、12 案。7 份公告各自有可分別定位的 Brockman 及 Yangibana 聲明。全文登錄案別不變。

- 回讀 1,675 份 PDF、61,370 頁。2,345 筆線索有 676 筆能定位。原缺目標案登錄 218 筆，135 筆取得關聯，83 筆分別缺唯一表題或章節 58、礦床關係 20、發行人核對 4、表內案名衝突 1。另 222 筆範圍問題中有 204 筆通過範圍核對，72 筆通過原生讀值，108 筆缺 JORC 分類、24 筆缺欄義。
- GPT‑5.4 nano 共處理 48 種歧義欄名，其中 28 種、172／224 個位置的建議與本地檢查相符。尚無獨立正解可計算準確率。已定位的 16 筆版面列仍欠含量核對。
- 231 筆可綁定的原生列對應到 152 個案別欄位，其中 151 個已有值。Brockman 的 M&I 品位屬另一估算版次，保留現行 Inferred-only 狀態。展示 2,015／4,185、正式 91、比較鍵 9、完整 R1＋S1 有 2 案，均無增減。
- 兩份本機冷讀重建同一原始讀值，第二階段補齊取得收據及附屬物件後，兩份關聯和快取重跑逐位元相同。未執行新的正式發布驗收。O2 仍為 FAIL，F5 仍為 BLOCKED。

## R359A 資源聲明與欄義診斷

[重播方式](../../research/census_recovery/README.md#資源表分段與敘述查核) · [統計](../research/round_summary_r359a.json) · [逐筆查核與模型收據](../research/statement_review_r359a.json.gz)

沿用 R359，截日 2026-12-14。展示 2,015／4,185 格，正式科學值 91、可比較鍵 9、完整 R1＋S1 兩案，均無增量。未執行新發布或 F0–F4，F5 仍受阻。O2 維持 FAIL。

- 420 頁原有結果逐頁一致。原先 110 個目標頁沒有可配對的列，現在 1 頁有 6 列，另有 4 頁增加 18 列。24 列均無可獨立驗算的直報含量。16 列缺目標案同版登錄，8 列欠唯一案名。例如第 13 頁六列是 Splinter Rock 不同截斷品位方案，來源登錄為 Grass Patch，不能替任一案直接選值。
- 全庫 1,675 份 PDF 共 61,370 頁，471 頁缺原生文字。1,112 筆原生表格位置、1,209 個敘述視窗及 24 列分段結果可重疊。1,107 筆有唯一專案候選。敘述中的 706 組相鄰量值有 117 組符合局部語境，98 組另有目標版次及時間資格，11 組通過原件聲明定位。當中 10 組版次與既有範圍證據不同，6 組數字相同、2 組不同、2 組缺同類別或共同聲明。唯一同版的 Redlings 11 Mt 和 1,130 ppm 已在原表。正式選值入口沒有新的合格缺格。
- 固定 72 種允許傳輸的技術欄名，三次請求合計 7,706 輸入、2,189 輸出 tokens。GPT‑4.1 mini 命中 38，GPT‑5.4 mini 與 nano 各命中 72。本地規則修正前後為 69、72。額外辨識的 12 種欄名未加入比較。結果僅適用此批欄名。
- 另一項本地實驗用 14 份來源、212 個能定位的欄位，四折留出組分別有 172、28、10、2 筆。詞彙特徵命中 150，加字元與化學式後 171，再加單位與物種交互特徵後 183。原先正確的 150 個都保留。仍有 25 格品位判成其他，3 格其他及 1 格截斷品位誤判成品位。這是同組探索性比較，禁止用來自動晉升。後續優先補獨立發行人與截斷品位的標註。
- 兩次無快取讀取分別 309.812、306.993 秒，峰值 918,316、918,504 KiB，輸出 SHA 及兩次評分一致。31 項相關測試通過。完整本機測試 1,477 項，134 項跳過，無失敗。收據的 CI 欄是推送前快照，實際結果見合併提交的 Actions。

## 單頁圖文定位串接（沿用 R359 候選）

[操作與回放](../../research/census_recovery/README.md#單頁圖文定位與離線回放)。在 18 案、86 份原件的 110 個直接目標頁重建圖文輸入。兩次離線清單 SHA-256 均為 `5399785c4c3653d6ef3997d00a4907a3e7a5f648486d688cf4747a1df72bd778`，耗時 18.93 與 17.86 秒，最高 RSS 約 636 MiB。全部都有原生字詞可定位，仍有 66 頁無可用數字表格。本地規則在這批目標頁確認 0 組同列噸數與品位。含對照的 420 頁逐筆重播與原收據相同，712 組中維持 630 組對齊。

合成圖的兩個欄位位置均正確。從時間合格、原件雜湊吻合的公開公告選一頁做壓力測試。優先挑有資源、分類、TREO、噸數、品位、JORC、估算或截斷品位七項線索的頁面。這是同頁迭代，無法估計母體準確率。

- PDF `afede23f04b098472a514341ba3128fbd30bdc0c1e143ab1baf9d5f541005483` 第 13 頁。清單中 41 頁命中其他登錄案名，此頁線索屬 Grass Patch，表 2 標題卻是 Splinter Rock。多案提示需逐一核對，不能批次歸案。
- 三版請求都成功回應，共 28,601 輸入與 357 輸出 tokens。依次出現把印刷值當索引、區間越界或反向、虛構候選列並錯置數值角色。三份私有回應均遭隔離，離線重播一致。Census、正式值及 MCDA 增量各 0。
- 程式現已限制可選列數並以既有欄義檢查阻止用字詞位置繞過欄位驗證。最終限制以三份已保存回應及合成案例離線驗證，未再發送付費請求。新格式的線上成功率尚未量測。先解決表題與同頁多案歸屬，再評估擴大推論。

## R359 表格欄義試驗與三筆展示補值

候選 `b45c84d2181365e10886468c0c246ee0528b741af6b05e89c9c170a11e1be8cf`，截日 2026-12-14（Asia/Taipei）。沿用前版 1,675 份 PDF 共 61,370 頁，沒有新增外部來源。1,360 份正文命中登錄名稱，1,058 份有同頁研究或資源線索。共重查 2,012 格，保留所有原有值與不適用格。有值 2,012 → 2,015／4,185（48.15%），扣除 161 格不適用後為 2,015／4,024（50.07%），2,009 格未決。正式 91 筆、9 個比較鍵及 2 案完整 R1＋S1 均未變動。

| 原件 | 頁 | 新增展示內容 | 適用範圍 |
| --- | ---: | --- | --- |
| Mangaroon，Yin | 6 | 獨居石精礦 | 冶金試驗評估的製程目的 |
| Rocky Gully | 1 | 稀土精礦 | 試驗結果提出的潛在製程 |
| Ravensthorpe | 13 | Munglinup Gneiss | 區域基盤描述，不能據此指定礦床類型 |

三筆均由現有段落讀取器自動擷取，用原頁區塊與 Docling Parse 各自核對。產品未列入實產、年產或排名。48 案仍缺選定的資源估算，其中 9 案受存取限制、16 案無線索、23 案線索不足。後者有 18 案在 86 份文件可定位 110 個目標頁，擴至相鄰頁共 301 頁。鄰頁無法授權跨案移植。

含對照共 420 頁。TableFormer 取得 420 張候選表。對前版 712 組頁列配對，Docling 文字分行重現 685 組，TableFormer 重現 630 組，新增 1、流失 56，聯集 686 組。這項比較只檢查原數字是否依序同行。兩種讀法都不能從同行推斷估算歸屬。數字與單位由程式按詞元重讀，按原報精度驗算。全組 539 組分類與數字候選，288 組可與原報含量區間相交。目標頁 0 組，新增資源科學格 0。此試驗不能用來估計未見文件的準確率。

110 個直接目標頁中有 66 頁未辨識到數字格線或對齊欄，30 頁沒有可用的分類詞，14 頁有分類詞但無法在同列完整確認噸數與 TREO 品位。兩份 Duke 線索的相鄰頁上有同一組 159 Mt 與 870 ppm，頁面命中 Cowalinya，不作跨案移植。全組有 20 組含量區間不相交、231 組無含量對照，其中數字讀法仍可能有誤，不能據此判定發行人原文錯誤。維持原先的文字讀取器，TableFormer 只作補充。下一步應優先找有獨立礦床名、JORC 分類和估算條件的原始資源表。

OpenAI Platform 拒絕建立金鑰，雲端步驟受阻，沒有傳送文件或呼叫推論。僅完成本地 TableFormer、結構化索引提案與決定性檢查。原件、頁圖及包含全文的壓縮封包留在私有工作區。兩份冷索引及候選對帳後，修正頁尾斷句，再按指紋各重讀 384 個段落任務、重判 3 格，兩邊結果一致。未執行正式 F0–F4，F5 仍受阻，O2 維持原失敗紀錄。沒有變更 SQLite 正式選值、MCDA 或發布指標。

[逐格與逐頁紀錄](../research/census_routing_r359.json.gz) · [展示差異](../research/census_evidence_r359.json.gz) · [收據](../research/round_summary_r359.json) · [重播方法](../../research/census_recovery/README.md)

## R358 從段落關係重讀四案，分開計算搜尋命中與實際補值

截日 2026-12-14（Asia/Taipei）。候選 `47b9d33142bb9427c64a822a4b70b4756958b70412dfc3b89d4843622c100bc3`。沿用同一批 1,675 份 PDF、61,370 頁及全部 93 案，新增外部來源 0。逐格對帳保留 2,008 個原有值及 161 格不適用。補入 4 案共 4 格，2,012／4,185（48.08%），排除不適用後 2,012／4,024（50.00%）。尚有 2,012 格未決。

| 專案 | 原件頁 | 新增的展示內容 | 限制 |
| --- | ---: | --- | --- |
| Dubbo | 390 | Toongi 礦床為未風化火成岩（粗面岩） | 岩性描述 |
| Diemals | 8 | 專案區下伏深度風化花崗岩 | 岩性描述 |
| Perenjori | 12 | 古河道中的離子吸附型稀土潛力 | 探勘模型 |
| Durack | 4 | 假設重選流程可能產出富獨居石的重礦物精礦 | 未證實投產或年產量 |

四格由原文、主詞與相鄰版面位置共同驗證。Docling Parse 另讀全部引文，兩筆只需忽略空白，兩筆另須統一引號和破折號。未改原始引文。研究數值和 MCDA 無增量，正式值 91、可比較鍵 9、完整 R1＋S1 兩案。正式 F0–F4 未重跑，F5 受阻，O2 歷史結果保留 FAIL。

| 固定搜尋對照 | 已知頁排首位 | 前三位 |
| --- | ---: | ---: |
| 全頁 BM25 | 225 | 315 |
| MiniLM 頁首／分段 | 196／216 | 295／310 |
| SciBERT 頁首 | 131 | 278 |
| 分欄選擇 | 245 | 319 |

- 88 案、154 份 PDF、237 個不同正例頁、344 個欄位測項。最多六頁同文件對照，按專案與 SHA 連通的 84 組留出。分欄讀法取回 37 筆、失去 17 筆。另做相同兩頁比較，LayoutLMv3 命中 250 次，BM25 命中 301 次。未微調模型，未以新發行人驗收。
- 段落讀法在地質及開發階段分別從 37、38 提高到 49、47（各 80 筆）。另用新增四案共 730 頁全文件排序，Dubbo 從第 9 名升至第 1，Diemals 從第 3 降至第 12。排序不作裁切或採納依據。模型直接寫入 0 格。
- 712 筆待定範圍的案與列關聯，去重後 665 列。Docling 重現 685 筆同行數字（638 列）。24 頁共 127 個對照中 Docling 重現 118 筆，PP-OCRv4 重現 108 筆。471 個無文字層頁中 431 頁有辨識框，403 頁檢出數字，0 頁同時符合登錄案名及資源與稀土詞。去除 OCR 錯誤空格後另有一頁命中兩組詞，但頁首為未來里程碑，未命中登錄案名。未採納 OCR 數值，不能推定原件沒有資料。
- 首道阻礙依序為估算範圍 819 格、前提未齊 381、只有頁面線索 355、存取受阻 260、沒有欄位線索 185、計算驗證 7、用途政策 4、聲明或值衝突 1。48 案未選定估算，23 案先查專案別原始資源表，16 案欠欄位線索，9 案受阻。未達只餘缺件的停止條件。
- 兩份冷索引各讀 1,675 份，索引與投影耗時 819.8 至 966.6 秒，最高 RSS 1183.0 MiB。暖啟動 66.6 秒，2,016 個判定重用。與 OCR 及模型同時執行，非獨占效能測試。公開差異重播、六組含量區間、兩版桌面及手機核對通過。

[逐案、逐格及閱讀器結果](../research/census_routing_r358.json.gz) · [差異](../research/census_evidence_r358.json.gz) · [研究收據](../research/round_summary_r358.json) · [重播](../../research/census_recovery/README.md)

## R357 先重讀目標案，再選定估算並回算下游欄位

沿用 R356 截日 2026-12-14（Asia/Taipei），固定 1,675 份 PDF、61,370 頁，未對外取件。候選 `15fa7dce6b3a4053e29687bb46f1d0e853bad8cb91b831bfcc5175f765e5628d`。93 案的展示有值格從 2,005 增至 2,008／4,185（47.98%），不適用 161，待補 2,016。正式值 91 筆逐筆相同。沿用 9 個正式比較鍵及 2 案 R1＋S1。正式發布與 MCDA 輸入未變。

- 49 案待選估算中，9 案存取受阻，16 案未找到欄位線索，24 案有頁面線索。後者有 19 案在同頁找到案名和聲明，1 案可選定。157 次表題指向他案的紀錄中，50 次在目標案有同版登錄並讀回對應列，其餘 107 次缺該綁定。禁止在兩案間轉填。沒有表列同時具有完整估算鍵及跨文件同表佐證。
- Splinter 的範圍、資源日期和狀態各新增一格。[西澳政府原表第 2 頁](https://www.wa.gov.au/media/159141/download?inline=#page=2)列示 2015-01-09、22.90 Mt、0.11% TREO、25 kt。三個數字僅在估算詳情展示。按原報精度重算的含量區間相交。彙編列出的業主 Splinter REE Resources 與登錄的 Salazar Gold Pty Ltd 不同，不推定控制關係，也不把 Resource date 當作公告日。另案 Splinter Rock 不受影響。
- 21 格解除「資源範圍」限制，其中 1 格選定，15 格欠元素資料，5 格有頁面線索但無可採數值。另 2 個新增格原先受頁面線索所阻。重讀先前的 61 次氧化物線索後，23 次為樣品或製程、20 次為門檻、3 次為產品、2 次為價格。剩下 13 次線索只對應 2 個目標格，Mt Weld 的 Y₂O₃ 12 次、Mangaroon 的 Nd₂O₃ 1 次。尚無法證明各次數字屬於目標案與所選估算。
- 全部 2,019 個未決鍵已重審。剩餘第一道阻礙為資源範圍 819 格、前提不足 382、只有頁面線索 357、存取受阻 260、無欄位線索 185、計算驗證 7、政策 5、衝突 1。分級為資料缺口 1,751、存取受阻 260、研究政策 5。尚未達成僅剩缺件的停止條件。下次取件優先尋找上述兩案對應版本的組成表，以及 23 案有線索但缺可選聲明的原件。

[逐格與逐案結果](../research/census_routing_r357.json.gz) · [投影差異](../research/census_evidence_r357.json.gz) · [研究收據](../research/round_summary_r357.json) · [重播方法](../../research/census_recovery/README.md)

## R356 原件讀值、關聯與採納分開核對

沿用 R355 截日 2026-12-14（Asia/Taipei）及 1,675 份 PDF。展示候選 `608428a8caea879d6618ce4197562600af54dbd7317ed8d557eacbbebb5e45da`。2,004 → 2,005／4,185（47.91%），不適用 161，未決 2,019。唯一新增是 Splinter Rock 第 4 頁的規劃產品 Mixed Rare Earth Carbonate/Hydroxide。未新增產量、正式值或比較鍵。正式 91 筆逐筆相同，9 鍵、2 案完整 R1＋S1 沿用前版。F5 仍受阻。

- 同一預算下未新增網路請求。61,370 頁中有 471 頁無文字層。1,360 份命中登記名稱，1,058 份在同頁另有研究或資源聲明線索。原始定位記錄在 CAS，臨時 SQLite 索引用於查核，選值仍由原有流程處理。
- 843 次專案與表列配對中，712 次專案範圍未綁定、29 次分類不足、22 次欄義不足、12 次左右表衝突、11 次聲明不足，57 次通過列檢查。157 次表題指向他案，其中 50 次有目標案同版登錄，可對回 45 個不同的目標讀值列。重讀補出 22 列，其中 14 列通過列檢查。跨案搬值 0。79 次已解析限定條件的列檢查均缺明確有效日及材料基準，本批未建立完整跨版估算鍵。
- 263 次氧化物旁有數字與單位。202 次缺選定估算、41 次為其他版本、20 次在其他頁。先對後兩組尋找同估算日期、礦床、分類、邊界品位及材料的明示連結。次數不可視為可填格數。
- 558 項衍生檢查中，6 組有原報值與不同的重算點值。5 組捨入區間相交。Browns Range M&I 原報 55.4 kt、重算 56.500 kt，兩區間分離，保留原值並列待查。
- 依第一道阻礙計，資源範圍 840 格（40 案）、前提缺失 382、只有頁面線索 354、存取受阻 260、無欄位線索 170、計算驗證 7、政策 5、聲明或數值衝突 1。尚未達到只餘缺件的停止條件。

[逐格處置](../research/census_routing_r356.json.gz) · [重播差異](../research/census_evidence_r356.json.gz) · [執行收據](../research/round_summary_r356.json) · [重播方法](../../research/census_recovery/README.md)

## R355 文件回讀與證據綁定

研究截日 2026-12-14，Asia/Taipei。展示候選 `3cf950b38b91698c1a0d238a14102d3ddd555b623ac2b92f643ec9ca0596f6ed`。93 案有值 2,002 → 2,004／4,185（47.89%），不適用 161，待補 2,020。兩格新增都是描述。Gilberton 第 10 頁記錄賦礦圍岩，Fingerboards 第 77 頁的 DFS 仍在進行。原有值無撤回，91 筆正式值逐筆未變，9 個可比較鍵、2 案 R1＋S1。未新增正式數值或排名。本輪僅驗證展示，正式 F0–F4 未重跑，F5 仍受阻。

- 沿用 67 案的需求清單。88 個預排網址均有回應，連同延伸連結與一次大檔重試共 92 次請求、91 個網址。14 份 PDF 中 12 個新 SHA 共 336 頁，4 份正文命中 3 個登記專案。僅 Mangaroon 有同頁技術線索，`ff66758f` 第 6 頁提供 Nd₂O₃＋Pr₆O₁₁ 合計及 Indicated＋Inferred 合併估算，無法由此推出同聲明的個別氧化物。目標欄新增 0 格。其他欄的 2 格分別來自新、舊原件各 1 格。
- 1,675 份 PDF 共 61,370 頁。701 份有可用公告日，973 份只確定最遲公開界限，1 份日期衝突。獨立讀取確認 550 份封面日期，其中 3 份未能完整重現發稿標題。未將擷取日當成公告日。原先未送讀的 21 格均已查閱，20 格缺欄位線索，1 格未能綁值。另 82 格缺特定物種線索，移出泛用命中統計。
- 原生候選列與 R354 比較，新增 37 個位置，移出 36 個舊位置（34 個表題歸屬不清、2 個儲量），共 1,163 列。移出清單見收據的 `prior_candidate_rows_excluded`。兩張相鄰表曾使儲量合計 20.92、20.93 被當作資源候選，均未投影。重新辨識各自的資源列 29.93。試讀恢復 51 個列位置，其中 14 列因表題方向或歸屬無法確定移出，2 列左右表格交錯隔離。另 35 列可由第二種讀法復核列文，仍要驗明範圍、類別及化學基準。跨頁單位本輪沒有合格實例。558 項衍生核對中 71 項一致，8 項聲明或基準不同，5 項差異保留原報，其餘未建立可核對數對。
- 49 案未選定估算，其中 40 案各 21 格直接缺資源範圍，共 840 格。其餘 9 案有 258 格先遇到存取限制，不重複算入 840 格。另按首要原因分列，383 格缺計算輸入，354 格有線索但未綁定，260 格存取受阻（含上述 258 格），170 格無對應欄位線索，7 格計算驗證受阻，5 格受研究規則限制，1 格衝突。優先補同版、分列分類及分項物種、含截止品位與範圍的資源估算表。

[研究收據](../research/round_summary_r355.json) · [逐案、原件及逐格查核](../research/census_routing_r355.json.gz) · [展示差異](../research/census_evidence_r355.json.gz) · [離線重播](../../research/census_recovery/README.md#r355-文件回讀)

## R354 定向取件及查閱窗校正

截日 2026-12-14，Asia/Taipei。展示候選 `348b0790270c50d347d192bdbee3d3e383185e1546184f15c4254893cd5409d0`。

93 案、4,185 格，新增 8 格地質背景或探勘模型，7 格前版「未見 MRE」因現行查閱窗出現資源字樣而移至審查。淨增 1 格至 2,002 格（47.84%）。1,207 格只更新查閱狀態或已查 SHA。不可將這些變動算作新增測量。161 格不適用，尚缺 2,022 格，其中資料缺口 1,756、存取受阻 260、研究規則限制 6。

- 334 筆公開路由紀錄中取得 40 份 PDF，30 個新 SHA、1,018 新頁。州級目錄查詢僅作發現，北領地 GEMIS 依礦權號取回 12 份原始報告。合計 1,663 份 PDF、61,034 頁。另有一份超過下載上限。
- 7 案的 105 個氧化物欄與 17 個彙總欄沒有同聲明合格增量。另 18 個輸入和相依 19 格中，16 個分類品位仍缺全礦 TREO，2 個 Tb₄O₇ 仍缺相符分項。產品比例、重礦物、儲量、價格及合併品位均未代入。93 案共 558 個衍生核對項。
- 49 案未選定估算。27 案有資源字樣，10 案查閱時窗不完整，6 案有具名可讀頁且未見 MRE，6 案僅清冊查閱未見且缺具名頁。後者不排除分母。核心欄兩種分母為 1,551／2,471 及 1,551／2,536。
- 47 案共 141 筆原文摘錄，按原件角色列在資源狀態、產品及備註的詳情。摘錄可能提到比較礦床。Narraburra 產品表可讀取 15 組雙分母數字。這些詳情不計入主表與正式統計。
- 原有 91 筆正式值、9 個可比較鍵與兩案 R1＋S1 面板保持原狀。本輪未重跑正式 F0–F4，F5 仍受阻。尚未達到 50% 或只剩缺件的條件。

[決策與工程收據](../research/round_summary_r354.json) · [取件與逐格證據](../research/census_targeted_r354.json.gz) · [展示差異](../research/census_evidence_r354.json.gz) · [重播](../../research/census_recovery/README.md)

### R354 取件效率複核

母體取自上列取件清冊的 67 案。對照 R353 的 1,633 個 PDF SHA，40 份取件中有 10 份重複。76 筆取得成功的公告索引只有 38 個相異 SHA，380 筆公告依文件鍵去重後為 190 筆。

| 上游需求 | 案數 | 取得 PDF | 有新 SHA | 新檔正文具名 | 同頁技術線索 | 目標欄增值案 |
|---|---:|---:|---:|---:|---:|---:|
| 同聲明氧化物 | 7 | 2 | 2 | 1 | 1 | 0 |
| 衍生缺項 | 11 | 2 | 2 | 2 | 1 | 0 |
| 未選定 MRE | 49 | 12 | 9 | 7 | 2 | 0 |
| 合計 | 67 | 16 | 13 | 10 | 4 | 0 |

同頁線索按文件索引內的登記別名與資源量或氧化物頁碼求交集。例見 Mangaroon 的 `cfca642c` 第 2 頁，列出的資源量屬於 Yangibana。Rankin Dome 的 `6d53b990` 第 7 頁列的是鑽探條件。30 份新檔僅 1 份定位到 2 列原生表格，現有解析器未組出可用的新聲明。按新增格的首筆證據算，1 格來自新檔，7 格來自既有原件。另有 7 格舊查閱結論因舊原件中的資源字樣重開，淨增 1 格。

改用上游需求與文件主題排序，取消把整串相依格當作可得格數的加權。以原 29 筆發行人請求為限離線試排，前 10 筆的新檔具名命中由 3 份增至 7 份，但新檔支持的描述由 1 格降為 0。整批保留 26 筆，仍涵蓋原 15 份具名新檔及唯一新增描述。這是同批回溯，不能推論新資料的產量。以封存清冊試排後續 88 條路由，涉及上輪沒有新檔的 26 案。未發送請求，沒有新增科學值。後續須對照同預算的目標欄實得格數，連同未命中及撤回逐案說明。

## R353 全量證據重建

截日維持 2026-12-14，Asia/Taipei。展示候選 `0482a0089f6d0f494c40493e3654872e89a26ce36aadebf5204508dfd6dc1db7` 有值 2,001／4,185。新增 5 格地質及探勘原文，另 2 格補列分版計數。91 筆正式值與研究發布指標保持不變。

[逐格與原件索引](../research/census_reconstruction_r353.json.gz) · [重播與判定限制](../../research/census_recovery/README.md#r353-全量證據重建) · [驗證收據](../research/round_summary_r353.json)

## R352 展示候選

研究截日更新至 **2026-12-14（Asia/Taipei）**，候選 `8fe77f968bd7168c1f37d7c440ca5e0a7d1e8c27db4fd60cafd020c8b8e338ef`。R351 留存批次的 151 份 PDF 全數接入，淨增 150 個 SHA 和 3,424 頁。現有 1,633 份不同 PDF，60,016 頁。6 筆新讀值都對應已有內容的欄位，僅供複核。全表維持 1,996／4,185 格有值、161 格不適用、2,028 格未解。91 筆正式值未變，SQLite、MCDA、網站及正式發布指標未更新。F5 仍受阻。

[來源及逐格判定](../research/census_intake_r352.json.gz) · [時間與重播](../../research/census_recovery/README.md#r352-更新研究截日與接入已取得的-pdf) · [增量](../research/census_evidence_r352.json.gz) · [收據](../research/round_summary_r352.json)

## R351 展示候選

研究截日為 **2026-12-13（Asia/Taipei）**。候選 `375281f5d9e63ee1d76ad1f1acd60d508f0a74c74bcd1347336d3b7ea662aec3` 的 4,185 格中有值 1,996 格。26 案各補一格。新增地質原文 7 格、探勘模型 9 格與歷史礦權代表點 10 格。尚缺 2,028 格。正式科學值、SQLite 和發布指標維持原狀。F5 仍受阻。

[逐格審計](../research/census_context_audit_r351.json.gz) · [重播及判讀限制](../../research/census_recovery/README.md#r351-批次補值與查閱範圍) · [研究收據](../research/round_summary_r351.json)

## 歷史研究入口

R99 開發候選為 `f079b0ffd99a38cf1eed3fcb63144c1e0441153a35128e1dcf8a939bfca9f522`，研究截日為 **2026-12-01（Asia/Taipei）**。Census 1,452 格有值。候選與正式研究發布依 F5 管理。[逐格增量與重播](../research/census_original_attribute_coverage_r99.md)

R100 在 R99 封存科學結果上提供獨立 Census 展示預覽。51 欄網站有值由 1,452 增至 1,496 格，包含 44 格可點回原件的直報數字。候選展示另用 [原件欄位定位 v12](../../config/research_profiles/resource_table_geometry_review_v12.json)。[實測、限制與重播](../research/census_resource_display_r100.md)

R101 完成 R100 尚待處理的 9 案與其餘 45 案資源缺口的逐案核對。封存候選為 `b0166976ba9ea789561d3c681dcc51ed1af9e4e2c62337e887f8a8c58d1af12a`。網站 51 欄有值增至 1,509 格，封存 Census 有值增至 1,464 格。建置採用[研究設定 v16](../../config/research_profiles/au_ree_census_evidence_fill_v16.json)、[里程碑綁定 v16](../../config/research_profiles/development_milestone_bindings_v16.json)與[原件欄位定位 v13](../../config/research_profiles/resource_table_geometry_review_v13.json)。[逐案診斷與驗證](../research/census_blocker_recovery_r101.md)

R102 的候選投影以 [預測綁定 v12](../../config/research_profiles/production_forecast_bindings_v12.json) 與固定 Oracle 對 R101 核驗 P1。16 格中 14 格通過，網站投影及候選 CSV 的有值格增至 1,523。Jupiter 兩格待同 SHA 原件。[逐格結果](../research/census_priority_forecasts_r102.md)

R103 完成 P2 的 9 案 11 格查核並補入 Mt Weld 的兩軸，候選主表增至 1,525 格。估算日期規則覆核全部 93 案，明列原報日期、同版首次公開日上界與不足證據。點位可用[官方點位核驗範圍 v1](../../config/research_profiles/government_point_scope_v1.json)重播。[查核與驗證](../research/census_resource_dates_r103.md)

R104 對 R101 固定的 641 個資料缺口提供離線查核入口。以 R103 候選 CSV、R101 固定來源清冊及本機 CAS 執行下方命令。逐格處置及候選投影經兩次離線核對，新增正式格與展示格皆為零。完整研究建置尚缺 CAS 原件與版次收據。[結果與缺件](../research/data_gap_binding_r104.md)

```bash
PYTHONPATH=src python -B tools/replay_census_data_gaps.py \
  --sources <R101來源清冊> --assets <CAS路徑> \
  --baseline-csv <R103候選CSV> --out <重播輸出目錄>
```

R105 提供 [Census 展示標準 v1](../research/census_display_standard_v1.md) 的獨立候選預覽。新版主表採 30 個核心欄加 15 個展開欄。91 筆正式值已逐一對應，核心欄 19 格、展開欄 47 格，其餘 25 筆保留在 MRE 詳情或審查。最新正式研究重播仍缺固定原件。[交付與重播收據](../research/census_display_standard_v1_delivery.md)

```bash
PYTHONPATH=src python -B -m au_ree_v3 census build-display-standard \
  --website <R104網站CSV> --sources <R101來源清冊> \
  --previous-display <R102展開展示JSON> --geography <R103點位收據> \
  --assets <CAS目錄> --out <新的候選輸出目錄>
PYTHONPATH=src python -B -m au_ree_v3 census export-legacy51 \
  --migration <候選輸出目錄>/migration.csv.gz --out <舊版匯出CSV>
```

若正式原件尚缺，第一個命令仍可產出候選資料及逐筆收據 `formal_verification.csv`，並以狀態碼 2 回報正式重播受阻。91 個舊正式鍵的任何值或 lineage 不符都會拒絕候選建置。預覽時把輸出目錄放在 `web/data/census-standard/<candidate_id>/`，以靜態伺服器載入 `census-standard.html?candidate=<candidate_id>&sha256=<manifest.json SHA-256>`。歷史版本仍由網站首頁切換。

R106 回補 [Census 展示候選的來源證據](../research/census_display_evidence_r106.md)，重播指令沿用 R105。新版候選全表有值 840 格，舊 51 欄的 1,525 筆都可讀。仍有 21 筆待查證，51 欄取代驗收維持受阻。

R107 以 ASX 公開公告原件補回 12 個開發階段舊欄值。新展示候選保留全部 1,525 個舊網站值的查閱位置，剩餘 9 個缺同版原件的值依核准例外標示。[來源與雙 CAS 重播](../research/census_asx_recovery_r107.md)

R109 批次回讀同一 93 案的發行人網址、礦權、里程碑、JORC 資源及氧化物、生產計畫。展示候選由 844 增至 913 格。[實測與逐格收據](../research/census_display_readback_r109.md)

R110 使用兩份公開取件收據重播 61 份已凍結的 ASX 同版原件。展示候選有值由 913 增至 980 格。重播可重複傳入 `--recovery-intake-sha256`，以 CAS 讀回數個已固定的取件批次。[結果、重播輸入與限制](../research/census_display_exact_recapture_r110.md)

R111 逐格核對 R110 的 3,205 個空格。官方索引、可重播公告和原表續欄將有值增至 1,012 格。使用 `--disclosure-bundle-sha256` 讀回版本化的公開補充來源。[增量與剩餘阻礙](../research/census_public_source_recovery_r111.md)

R112 使用原表拆列單位、同頁資源聲明及合計成員核對，將 45 欄展示候選增至 1,050 格。[剩餘缺口、逐格處置與重播](../research/census_remaining_evidence_r112.md)

R113 以既有原件及座標表格讀取器恢復 Cowalinya 與 Barkly 的 Inferred 組成，展示候選累計 1,072 格。[原件核對與逐格處置](../research/census_coordinate_oxide_recovery_r113.md)

R114 使用同日具名範圍、分組註腳、印刷欄義與獨立含量表補值，展示候選累計 1,088 格。[原件、缺件與逐格處置](../research/census_grouped_evidence_r114.md)

R115 從直排氧化物表及具名 Inferred 子範圍回讀，展示候選累計 1,107 格。剩餘 2,344 格仍需區分證據綁定、欄義與真正缺件。[逐格處置與重播](../research/census_resource_attribute_rows_r115.md)

R116 將 West Balranald 原件的重礦物資源聲明投影至 MRE 狀態、範圍和 HM cutoff，展示候選累計 1,110 格。[來源取件與重播](../research/census_heavy_mineral_context_r116.md)

R117 分開投影 Sandy Mitchell 原報估算日與 Burracoppin 同版公告日上界，展示候選累計 1,114 格。[日期角色與逐格處置](../research/census_estimate_dates_r117.md)

R118 從 Nowie Inferred 專表回讀 15 種氧化物及公布計數，展示候選累計 1,130 格。[欄義回讀、來源與重播](../research/census_inferred_oxide_panels_r118.md)

R119 接續回讀 Cannie 專表的 15 種氧化物與揭露計數，展示候選累計 1,146 格。[原件欄位與缺口清冊](../research/census_centered_project_oxides_r119.md)

R120 從已核驗原報資源表補入五格範圍與兩格截值，展示候選累計 1,153 格。[原件、欄格與重播](../research/census_source_bound_statement_context_r120.md)

R121 重播既有原表版面綁定，補入 21 格資源範圍、狀態、截值與估算月份，展示候選累計 1,174 格。[原件、逐格清冊與重播](../research/census_reviewed_statement_context_r121.md)

R122 在原件內頁補回十格有據可查的發行人網址，展示候選累計 1,184 格。[原件、逐格核對與重播](../research/census_issuer_backmatter_r122.md)

R123 回讀七案的十個原報礦權號，展示候選累計 1,191 格。[原件、逐格清冊與重播](../research/census_native_title_clauses_r123.md)

R124 回讀兩格截值與兩格估算日期，展示候選累計 1,195 格。[原件、逐格核對與重播](../research/census_printed_cutoff_dates_r124.md)

R125 以公開來源查核 64 個 ASX 代碼，納入四份可驗證的公告位置，更新三案最新公告日，展示候選維持 1,195 格。[取得、逐格核對與重播](../research/census_public_disclosure_r125.md)

R126 以原件欄位及報告註解核驗重礦物分母的氧化物組成，補入 33 格，展示候選累計 1,228 格。[原件、逐格比較與重播](../research/census_heavy_mineral_oxides_r126.md)

R127 將原報明示類別及全礦基準的九個資源數值投影至 Inferred 欄，展示候選累計 1,237 格。[原件、逐格差異與重播](../research/census_reviewed_classified_quantities_r127.md)

R128 以發行人與 ASX 雙索引及同版原件證據補入 Kennedy 首次公開日上界，展示候選累計 1,238 格。[來源與逐格重播](../research/census_issuer_archive_bound_r128.md)

R129 回讀 Kennedy 原件年報所載同一截值的 15 種氧化物及公布計數，展示候選累計 1,254 格。[原件、逐格核對與重播](../research/census_reaffirmed_oxides_r129.md)

R130 從 Kennedy 同版原件對齊截值、欄頭及註腳，補入磁性稀土氧化物原報品位，展示候選累計 1,255 格。[原件、缺口與重播](../research/census_magnet_display_r130.md)

R131 讀取 Burracoppin 的直排欄頭，補入 −45 µm 粒級的八種氧化物與揭露數量，展示候選累計 1,264 格。[原件、分母證據與重播](../research/census_screened_oxide_display_r131.md)

R132 回讀 Salazar 位於表尾標題之前的資源總列，並恢復 Nutgrove 公告的同版公開日，展示候選累計 1,270 格。[原件、取件與重播](../research/census_footer_scope_r132.md)

R133 將會計詞彙、準則引文及公司名稱與實際資源聲明分開，兩案補入原件查閱結果，展示候選累計 1,272 格。[查閱範圍、未讀頁與重播](../research/census_resource_window_review_r133.md)

R134 回讀礦權涵蓋子區和季度礦權表，並核對 Arunta West 發行人網站及公告，展示候選累計 1,276 格。[來源版次、逐格核對與重播](../research/census_native_tenement_records_r134.md)

R135 從公開發行人年報和簡報回讀 Viper 與 Graceland 的歷史礦權及公告日期，展示候選累計 1,280 格。[同案證據、例外與重播](../research/census_filed_historical_tenements_r135.md)

R85 封存研究截日為 **2026-11-30（Asia/Taipei）**。R85 候選為 `3dad316061de61ed05c1a6de00e9ff4fa0340c72116532324f6ad946f8564ec2`，封存程式提交為 `f7a93aa617e150bd36c9378f9a47df3f4ea061a4`。候選核心網站清冊 SHA-256 為 `3e11e0166ec443d1934a2d379d35d63c7d959a25aff77ee57959c1847c494271`。F0–F4 通過，F5 維持 BLOCKED，現行結果供候選研究與本機預覽。

| 執行角色 | 固定版本 |
|---|---|
| 研究設定與來源 | [研究設定 v13](../../config/research_profiles/au_ree_census_evidence_fill_v13.json) · [取得清冊](../../config/research_profiles/acquisition_freeze_capture_edition_v1.json) |
| 資源與公式 | [原件綁定 v14](../../config/research_profiles/resource_bindings_v14.json) · [組成公式 v2](../../config/research_profiles/census_composition_formulas_v2.json) · [圖片 OCR](../../config/research_profiles/region_ocr_v1.json) |
| 逐格結果 | [重分類](../research/v2_replay_r85_reclassified_v1.csv.gz) · [聯合試算](../research/v2_replay_joint_r85_v1.json.gz) · [科學差異](../research/census_ocr_formulas_delta_v1.csv.gz) · [阻礙預報](../research/blocker_forecast_r85.json) |
| 候選與重播 | [輪次報告](../research/census_ocr_formulas_r85.md) · [輪次摘要](../research/round_summary_r85.json) · [候選清冊](../research/census_ocr_formulas_release_manifest_v1.json) · [補充 CAS 物件](../research/census_ocr_formulas_replay_v1.tar.gz) |
| 治理 | [規範 v3.4](au_ree_development_governance_v3.4.txt) · [方法決定索引](research_method_policies_v2.md) · [雙語原因碼](reason_codes_v2.md) |

Census 有值 1,416 格，正式科學值 67 格。現行 MCDA 有 9 個可比較鍵及 2 案完整 R1＋S1。15 格增益全為同一發行人原件的合格衍生值。R77–R84 沿用各自原有的版本及收據，R83 的候選網站照原清冊保留。[R83 報告](../research/census_mre_diagnosis_r83_20261130.md)

R86 的擷取層實驗沿用封存候選。OCR 微調受離線模型缺件阻礙，列欄分類仍供研究診斷。 [實測報告](../research/extraction_ml_r86.md) · [輪次收據](../research/round_summary_r86.json)

R89 的候選研究使用 [原件綁定 v15](../../config/research_profiles/resource_bindings_v15.json)，依既有主題 D 公式增加 Redlings 組成資料。歷史 R85 候選保留，R89 的研究候選、逐格 Oracle 及雙冷重播另列於 [R89 收據](../research/round_summary_r89.json)。

R90 候選使用[原件綁定 v16](../../config/research_profiles/resource_bindings_v16.json)，從 Splinter Rock 原件第 2 頁增加六格 Census 衍生科學值。公開目錄尋回結果與封存科學清冊分開核對。[R90 報告](../research/census_source_coverage_r90.md) · [輪次收據](../research/round_summary_r90.json)

離線重播使用既有來源 CAS、補充 CAS 物件及依候選清冊重建的 Git 程式封存物件。補充包以 SHA 作為檔名。以固定 Git 提交執行 `git archive --format=tar <commit>`，先核對候選清冊的 `code_archive_sha256` 再匯入。候選網站的現行與嚴格面板由 `research export-web --compact-mcda` 產生。

R91 開發候選使用[研究設定 v14](../../config/research_profiles/au_ree_census_evidence_fill_v14.json)與[原件綁定 v17](../../config/research_profiles/resource_bindings_v17.json)。以本輪末次來源請求換算臺北日期為 2026-12-01；候選重播固定該輪證據，下一輪仍可更新開發截日。R90 及更早版本各自保留。[R91 報告](../research/issuer_copies_r91.md) · [規則稽核](../research/issuer_copies_rule_audit_r91.md)

R99 的 Census 候選建置使用[研究設定 v15](../../config/research_profiles/au_ree_census_evidence_fill_v15.json)、[里程碑綁定 v15](../../config/research_profiles/development_milestone_bindings_v15.json)與[礦床描述 v11](../../config/research_profiles/deposit_classification_v11.json)，沿用 R91 的來源清冊及截日。新增綁定逐筆回讀發行人原件，依 E-5、E-20 與 F-19 產生具日期、範圍及原文定位的 Census 屬性。

## 公開來源尋回

[來源入口設定 v1](../../config/research_profiles/public_source_intake_v1.json) 固定西澳 MINEDEX 的目錄、CKAN API 與 Geoscience Australia 的公開圖層目錄。API 使用匿名 HTTPS。需要執行頁面 JavaScript 的入口使用 Playwright，主頁及明列的同站資源均經同一 HTTPS 取得器讀取。回應原始 bytes 及瀏覽器 DOM 各有獨立 SHA。可用以下命令執行和離線核對。

```bash
python -m pip install '.[public-browser]'
python -m playwright install chromium
au-ree-v3 sources intake-public --plan config/research_profiles/public_source_intake_v1.json \
  --store work/public-intake/cas --out work/public-intake/online
au-ree-v3 sources intake-public --plan config/research_profiles/public_source_intake_v1.json \
  --store work/public-intake/cas --out work/public-intake/offline --replay-sha256 <receipt_sha256>
```

HTTP 401、403、407、429、451、驗證頁及使用條款確認頁會停止該主機的批次請求。暫時性傳輸失敗重試一次。官網另行列出的公開 API 或鏡像可按其來源獨立登錄。使用授權匯入的原件前核對原始位元組 SHA、出版者版次、Project 與用途。收據只提供來源定位，研究資格與封存檢查沿用現有 Source Manifest 和 Temporal Gate。

### Scrapling 公開 PDF 線索

[發行人來源設定 v1](../../config/research_profiles/issuer_link_discovery_v1.json) 為 DevEx、Orbit 與 Arafura 設定 Project、CSS selector、出口主機及路徑。先以現行 intake 取得原始 HTML，再由 Scrapling Selector 離線解析。每筆線索保留 Project、頁面 URL、文字、selector 和 HTML SHA，供審查後交回既有 PDF 取得與證據驗證流程。

```bash
python -m pip install '.[source-discovery]'
plan=config/research_profiles/issuer_link_discovery_v1.json
au-ree-v3 sources intake-public --plan "$plan" --store work/issuer-links/cas --out work/issuer-links/intake
receipt_sha256=$(sha256sum work/issuer-links/intake/public_source_intake.json | cut -d ' ' -f 1)
au-ree-v3 sources discover-links --plan "$plan" --store work/issuer-links/cas \
  --out work/issuer-links/discovery --intake-sha256 "$receipt_sha256"
```

`discover-links` 重讀 CAS 中已核對的原始 HTML 或隔離渲染結果。使用相同的 plan、取得收據及套件版本可重新產生相同 SHA 的線索收據。 [實測收據](../research/scrapling_source_discovery_receipt.json)附三個公開入口、18 筆連結及四份可核對原件。

### 共用公開目錄與取件

[共用公開來源設定 v1](../../config/research_profiles/public_catalogue_intake_v1.json) 包含發行人公告、WA MINEDEX 與 Geoscience Australia。所有入口先保存原始回應，接著由適用的解析器離線產生候選定位。Scrapling Selector 處理 HTML 與隔離渲染的 DOM。CKAN 資源、ArcGIS 圖層及已錄得的發行人 JSON 索引使用原生欄位與文件鍵。

| 外部資料入口 | 共用方式 |
| --- | --- |
| 公開發行人索引、政府目錄 | `intake-public` 保存 HTML／DOM，`discover-catalogue` 離線查找指定範圍內的標籤及連結 |
| 原始 PDF、CSV、地理資料檔及服務 | 以候選清單的確切 URL 產生審查後的取得計畫，使用原件擷取、robots 查核及 CAS 讀回 |
| 專案來源取得、發行人公告批次、官方 GIS | 可用 `--capture-sha256` 重用既有來源或 GIS 取得收據，或用 `--issuer-pack` 重用既有公告批次的 CAS 回應 |
| 研究備份 | 依既有 S3 物件版本與獨立故障域契約驗證 |

```bash
python -m pip install '.[source-discovery,public-browser]'
python -m playwright install chromium
plan=config/research_profiles/public_catalogue_intake_v1.json
store=work/public-catalogue/cas
au-ree-v3 sources intake-public --plan "$plan" --store "$store" --out work/public-catalogue/intake
receipt=$(sha256sum work/public-catalogue/intake/public_source_intake.json | cut -d ' ' -f 1)
au-ree-v3 sources discover-catalogue --plan "$plan" --store "$store" \
  --out work/public-catalogue/discovery --intake-sha256 "$receipt"
```

挑選候選後，以相同指令加上 `--select <確切 URL>`（可重複）產生 `reviewed_public_intake_plan.json`，再交給 `sources intake-public`。每個續取項目都連回原目錄、解析物件 SHA、資料類型與已宣告的 Project。取得前驗證這些見證，遵守 robots 並保存失敗原因。 [試跑收據](../research/public_catalogue_integration_receipt.json)記錄四個即時入口、後續取件和封存輸入的讀回。Census 與 MCDA 的時間資格和科學准入仍由各自契約判定。

### Scrapling 取件、目錄續跑與選取器回讀

`source-discovery` 提供 Scrapling 0.5.2 的 HTML、CSS 與 XPath 解析。`scrapling-http` 提供個別選用的匿名 HTTP GET。它保留原始 bytes，限制回應大小，並保存 HTTP 狀態及可供診斷的標頭。原始文件與已擴展的 DOM 各自寫入 CAS。已宣告的公開頁面可借助本地 Chromium 擷取 JavaScript 產生的索引。若原始 HTML 已包含 `ready_selector`，`render_if_missing` 會直接使用 HTTP 回應。`load_more` 可指定同頁的 `button[type="button"]`，最多點擊三次。

```bash
python -m pip install '.[scrapling-http,public-browser]'
plan=config/research_profiles/public_catalogue_intake_v1.json
store=work/public-catalogue/cas
au-ree-v3 sources intake-public --plan "$plan" --store "$store" --out work/public-catalogue/batch \
  --http-backend scrapling --workers 4 --min-interval 1 --retry-attempts 3 --checkpoint
```

中斷時，以相同的設定加上 `--resume-sha256`，指向 `public_source_intake_checkpoint.json` 記載的 SHA。完整離線重播使用 `--replay-sha256`。批次依已宣告優先序處理，同一主機每次只處理一個請求，並保存限流、失效及其它失敗狀態。

`sources crawl-public` 以明列的種子計畫遍歷範圍內的同主機目錄，可設定頁數及深度；PDF 及外部主機網址作為候選保留。使用同一輸出目錄和 `--resume` 恢復各批次；完整收據可用 `--replay-sha256` 離線重播。目錄可使用 `html`、`xml-feed` 或 `csv-feed`，另有既有的 ASX JSON、CKAN 與 ArcGIS 原生解析。開啟 `adaptive_witness` 須提供同一頁面的舊取件收據 SHA 及標題規則。Scrapling 重新定位唯一錨點後，仍驗證目的地主機、路徑與標題；匹配過程與新舊頁面 SHA 一併保存。

[本輪能力清冊、實測與已知限制](../research/round_summary_r96.json)。

### JORC 候選取件與 Table 1

執行即時採集需安裝 `.[scrapling-http,asx-download]` 與 Poppler 的 pdftotext。ASX 代碼預設從 [13 家清單](../../config/ree_tickers.txt)讀取。ASX 公告索引由 Scrapling AsyncFetcher 匿名讀取近期公開 JSON，PDF 由 httpx AsyncClient 讀取。索引保留公告標題、公開日期與原頁 SHA。PDF 入口回傳 HTML 時記錄原因並跳過。索引實際回傳的筆數由 ASX 決定。Scrapling 解析 [明列的發行人官網](../../config/research_profiles/jorc_publisher_catalogues_v1.json)以找出公告 PDF，現有取件流程核查 robots、內容與 SHA。

```bash
python -m pip install -r requirements.txt
au-ree-v3 sources jorc --profile config/research_profiles/au_ree_census_evidence_fill_v14.json \
  --publisher-plan config/research_profiles/jorc_publisher_catalogues_v1.json \
  --tickers ARU,ILU --limit 2 --store work/jorc/cas --out work/jorc/candidates
```

以 `--source-manifest <已有清冊>` 和同一 CAS 離線擷取，並用 `--as-of YYYY-MM-DD` 固定查詢日。輸出包含 `ree_jorc_manifest.json`、`ree_jorc_tables.csv` 和 `ree_table1_metallurgy.csv`，保留物理頁碼、表格或原文行定位、原印單位和來源 SHA。Table 1 優先擷取發行人 Commentary 欄。重礦物表保存原報資源列、單位位置、表頭及可定位的分母與 cutoff 註腳。欄位或日期未能確認時留空，資源量與儲量依原件標題分類。已取得的 ASX 索引線索會保留原頁與收據 SHA。出版者發生存取限制時清單改列定位用途。Census 和 MCDA 的選值須經現有科學准入。

[排程工作](../../.github/workflows/asx_ree_jorc.yml)設定平日 UTC 09:00 排程，2026-12-02 依研究者指示重新啟用。工作流程接受選項 `publisher_http_backend=scrapling`，套用至已宣告的發行人目錄。輸出與請求收據作為候選研究產物保存，原始 PDF 留在工作 CAS。索引含已解析原件 SHA 清單。需要完整重播時須另保存對應的原始物件。[23 份原件的離線驗證與收據](../research/round_summary_r95.json)。

R136 以 A‑18 封存交易所原件與獨立發行人公告核對 Wudinna 的公告日、投資人網站及兩個礦床的礦權號。45 欄候選有值 1,283 格，仍有 2,219 格的欄義或證據綁定待處理。[逐格驗證與重播](../research/census_archived_rns_display_r136.md)

R137 從 Wudinna 封存 RNS 的原生文字補回 Indicated 礦石量與 TREO 品位。45 欄候選有值 1,285 格，新增值保留原報類別及兩種採礦方法的 cutoff 角色。[原文與重播](../research/census_archived_rns_indicated_r137.md)

R138 從凍結清冊與唯讀 V2 封存回讀 10 個原件 SHA、169 份取件收據與 4 份既有封存證明。45 欄候選增至 1,295 格。`sources restore-cas` 產出可重播的缺件清單。[逐格差異、來源回讀與驗證](../research/census_exact_cas_readback_r138.md)

R139 從 Cascade 正式交易所年報補回兩個歷史礦權及公告日。45 欄候選有值 1,297 格。[原件與雙 CAS 驗證](../research/census_cascade_acquired_titles_r139.md)

R140 由既有 ASX 原件及截日前的核驗收據補入三個公告日期並更新五個已填日期，45 欄候選有值 1,300 格。[逐格日期及離線驗證](../research/census_verified_asx_dates_r140.md)

R141 核對北領地 GEMIS 5 份歷史報告的固定 SHA，補回 Charley Creek 三個具名範圍的歷史礦權。45 欄候選增至 1,303 格。[原件證據與重播](../research/census_gemis_title_covers_r141.md)

R142 從 Cummins Range 原報組成表補回 13 格氧化物占 TREO 的比例。候選有值 1,316 格。[原件分母、位置與雙 CAS](../research/census_treo_composition_r142.md)

R143 從 Splinter Rock 同範圍原報總列回讀磁性氧化物品位 307 ppm，展示候選有值 1,317 格。[來源欄位、逐格差異與重播](../research/census_combined_magnet_grade_r143.md)

R144 從公司名錄、發行人網站明示及聯絡欄補回 17 個網站格，展示候選有值 1,334 格。[原件、逐格差異與重播](../research/census_issuer_contact_formats_r144.md)

R145 從 Deep Leads 原報獨立回讀磁性氧化物 ppm 與 Dy＋Tb 占 TREO 比例，展示候選有值 1,336 格。[原件欄位與冷重播](../research/census_reported_oxide_group_roles_r145.md)

R146 從 Grass Patch 的官方年報回讀四筆已核發礦權，展示候選有值 1,337 格。[原件取得、逐格核對與重播](../research/census_issuer_grant_schedule_r146.md)

R147 用同一聲明的正式氧化物含量計算三筆僅供展示的 Dy＋Tb，展示候選累計 1,340 格。[公式血緣、逐格差異與重播](../research/census_display_dytb_r147.md)

R148 從 Harts Range 原報的具名段落回讀礦權，展示候選有值 1,341 格。[公告索引、原件段落與重播](../research/census_issuer_section_tenure_r148.md)

R149 由回讀的 ASX 年度目錄補 Burracoppin 的公告日期並更新十案，展示候選有值 1,342 格。[證據用途、逐格差異及重播](../research/census_official_archive_dates_r149.md)

R150 由 Donald MIN5532 的 2025 JORC 資源合計表補六格原報總重礦物品位和一格揭露數，展示有值 1,349 格。[證據、逐格差異及重播](../research/census_mixed_hm_oxide_panels_r150.md)

R151 找回兩份確切的西澳礦權資料版次，依 G-15 補入 Coondina 的代表點，展示有值 1,350 格。[來源、逐格差異及重播](../research/census_archived_wa_tenements_r151.md)

R152 依 F-19 將三份原報的具名黏土寄主描述投影至 Census，展示有值 1,353 格。[原句、逐格差異及重播](../research/census_scoped_clay_r152.md)

R153 回讀 West Balranald 原報的獨居石與磷釔礦氧化物分布，加入 15 格組成比例及 1 格揭露計數，展示有值 1,369 格。[原件、逐格差異及重播](../research/census_mineral_assemblage_r153.md)

R154 從已核驗的資源總列分別回讀 Nolans 的 NdPr 占 TREO 比例，以及 Circle Valley、Yangibana 的 NdPr 氧化物品位。展示有值 1,372 格。[原件分母、逐格差異及重播](../research/census_reported_ndpr_r154.md)

R155 保留 Avonbank 與 Fingerboards 原版資源表的縮寫估算年月，並將 NdPr 回讀接到已核驗範圍的投影入口。展示有值 1,374 格。[原件、逐格差異及重播](../research/census_reported_estimate_months_r155.md)

R156 從 Koppamurra 與 WIM100 的同版 ASX 原件補入原報估算年份。展示有值 1,376 格。[原件、逐格差異及重播](../research/census_estimate_years_r156.md)

R157 重播同 SHA 原件的表格與收據血緣，補入 Yin 和 Luni 的資源估算背景。展示有值 1,381 格。[原件、逐格差異及重播](../research/census_layout_receipts_r157.md)

R158 分開讀取 Goschen Central 原表的原地氧化物品位和旁欄 TREO 比例。展示有值 1,383 格。[原件、欄義清冊及重播](../research/census_paired_oxide_grades_r158.md)

R159 重播 Nutgrove 的同 SHA 公告，從原報 JORC 勘探結果表補入礦權 EPM28000。展示有值 1,384 格。[原件、來源追溯及重播](../research/census_jorc_tenements_r159.md)

R160 找回十份封存 PDF 的同 SHA 原件，候選顯示維持 1,384 格。[來源、查核及重播](../research/census_frozen_source_recovery_r160.md)

R161 從 Nolans 原報跨頁連結讀回 15 種氧化物占 TREO 的 Total 比例與揭露計數。展示有值 1,400 格。[原件、逐格差異及重播](../research/census_linked_treo_proportions_r161.md)

R162 以 Goschen Central 同版發行人公告補入一格 Scoping Study，展示候選累計 1,401 格。[來源、逐格差異及重播](../research/census_issuer_study_readback_r162.md)

R163 核驗同一發行人的歷史改名公告及 2012 年 Scoping Study，補入 Brockman 的已發布研究。展示候選累計 1,402 格。[原件、逐格差異及重播](../research/census_historical_study_scope_r163.md)

R164 依 F-19 驗證 Pt Kidman 的原報黏土賦存解釋，展示候選為 1,403 格。[原件、逐格差異及重播](../research/census_interpreted_deposits_r164.md)

R165 依 F-19 驗證 Cowalinya 的黏土賦存原報，展示候選為 1,404 格。[原件、逐格差異及重播](../research/census_interpreted_deposits_r165.md)

R166 綁定 Brockman 原報 Inferred 表頭，展示候選為 1,406 格。[原件、逐格差異及重播](../research/census_jorc_header_r166.md)

R167 綁定 Yangibana 原報的 100% 全專案基準和 Inferred 資源列，展示候選為 1,409 格。[原件、逐格差異及重播](../research/census_project_resource_r167.md)

R168 核驗三案原報的 Indicated 噸數分組，候選展示有值 1,414 格。[原件、逐格差異及重播](../research/census_indicated_partition_r168.md)

R169 綁定 Brockman 原報全礦石氧化物品位，展示候選為 1,416 格。[原件、逐格差異及重播](../research/census_reviewed_oxide_r169.md)

R170 從同版已核驗估算日與原報跨列標籤補入 Sandy Mitchell Inferred 資源量及 TREO 品位，展示候選為 1,418 格。[原件、逐格差異及重播](../research/census_stacked_inferred_r170.md)

R171 由三案同列的原報 MREO 和成分定義補入四筆展示讀值，展示候選為 1,421 格。[原件、逐格差異及重播](../research/census_native_magnet_r171.md)

R172 核驗 Barkly、Yin 與 Yttria 的原報 NdPr 及 Dy＋Tb 欄，展示候選有值達 1,425 格。[原件、逐格差異及重播](../research/census_reported_group_r172.md)

R173 回讀 Narraburra Indicated 及 Yin Inferred 分類小計，候選有值達 1,430 格。[原件定位、逐格差異及重播](../research/census_classified_subtotals_r173.md)

R174 核驗 Yangibana 全案原報 Measured＋Indicated 小計，展示候選達 1,433 格。[原件、逐格差異及重播](../research/census_project_subtotals_r174.md)

R175 核驗四案原報僅公布 Inferred，12 格 M&I 標示原件未報並附來源。[原件、逐格結果與重播](../research/census_class_disclosure_r175.md)

R176 從發行人原報讀回三案礦權清冊，保留季報持有、歷史持有及已交還角色，新版候選有值為 1,436 格。[原件、逐格差異及重播](../research/census_title_register_r176.md)

R177 核對四案既有資源表，為 60 個未公布個別氧化物的格位補上原件欄頭。[原件、逐格結果與重播](../research/census_oxide_disclosure_r177.md)

R178 核對 Lyons — 12&13 與 Yangibana 原報合併品位的欄頭及範圍，為 30 個個別氧化物缺值補上可讀回的原件證據。[逐格結果與重播](../research/census_grouped_oxide_disclosure_r178.md)

R179 以六案資源估算原表核驗個別氧化物揭露欄數，新增六格展示計數，累計 1,442 格有值。[逐格結果與重播](../research/census_scoped_oxide_counts_r179.md)

R180 從 Luni 的原表註腳讀回資源估算有效日，展示候選累計 1,443 格。[原件、逐格差異與重播](../research/census_estimate_footnote_r180.md)

R181 核對 Yangibana 後續報告的表號引文及 2022-10-11 原始公告，補入一格原始公開日上界。展示候選累計 1,444 格。[原件、逐格差異與重播](../research/census_referenced_estimate_dates_r181.md)

R182 核對 Narraburra 資源表的原報估算年月 2023-04，展示候選累計 1,445 格。[原件、逐格差異與重播](../research/census_footer_table_month_r182.md)

## 每輪固定流程

1. 開工時固定研究截日、封存候選、工作格主鍵及輸入 SHA。根據上一輪阻礙預報集中處理研究方法授權。按現行決定自動採納可核驗證據，逐格保存最終狀態、阻礙關卡和實際原因。
2. 收尾時依每個 `blocking_reason` 統計仍有阻礙的格，保存 `docs/research/blocker_forecast_rNN.json`。需要研究者決定的類別列出受影響格數、兩至三個可回讀的 SHA／頁碼／引文、維持與調整方案，以及各方案的條件式格數估算。缺件與取得路徑另記，預報估算與實際增量分開。
3. 開發中執行受影響的單元及原件測試。重用已驗證的中間產物時記錄其輸入與輸出指紋。準備合併時集中執行一次 F0–F4、雙 CAS 冷重播、完整測試、獨立 Oracle 和 Chromium 版本回歸。記錄執行次數、經過時間、驗證結果及提交；後續變更按影響範圍補驗。
4. 保存 `docs/research/round_summary_rNN.json`。平行工作單元以小寫字母標識，例如 `round_summary_r84a.json`。CI 檢查固定欄位及狀態；已執行的 CI 結論附受驗提交和實際 Actions 連結。主線合併後的 CI 以 GitHub 紀錄核對實際合併提交。
5. 依 v3.4 檢查完整阻礙清冊。剩餘阻礙全部屬於資料缺口（`DATA_GAP`）或主機阻擋（`ACCESS_BLOCK`）時才結束本輪的持續解鎖流程。用途相符且已有可採納證據的項目繼續處理，規則限制與工程阻礙繼續列入待處理清單。

R183 依選定資源表的印刷表號、相關段落和表尾註釋補入 Koppamurra、Yangibana 與 Aileron 的原報截值，候選有值 1,448 格。[截值、逐格差異與重播](../research/census_explicit_cutoff_references_r183.md)

R184 依 Cummins Range 的資源表題、Mons 與 WIM150 的相鄰原文補入三格截值。候選有值 1,451 格，Mons 的氧化鎵門檻只供原報情境展示。[原件、逐格差異與重播](../research/census_reported_cutoff_table_context_r184.md)

R185 以六張選定資源表的完整欄頭補入六個個別氧化物揭露計數，另為 90 個濃度空格保存原表未列分項的證據。候選有值 1,457 格。[原表、逐格核對與重播](../research/census_complete_oxide_headers_r185.md)

R186 核對 Gilberton 與 Aramac 的發行人報告，把專業人員編製歸屬文字與真正資源估算分開。候選有值 1,459 格。[原件查閱範圍、逐格比較與重播](../research/census_mre_window_attribution_r186.md)

R187 回讀 Rankin Dome 資源估算原報聲明的實體欄位與日期，候選有值 1,460 格。所核驗的歷史陳述及原查閱窗口各自保留。[原件位置、逐格比較及重播](../research/census_dated_original_resource_absence_r187.md)

R188 從同版 Browns Range DFS 公告的公布結果、Wolverine 範圍及計畫文字，新增 Wolverine 的 DFS 日期與計畫首產年。候選有值 1,462 格。[範圍證據、逐格比較及重播](../research/census_linked_study_scope_r188.md)

R189 從 Cowalinya 同版資源表回讀帶編號的 MREO 品位欄與原報氧化物註腳，展示候選有值 1,463 格。[原件、逐格比較及雙離線重播](../research/census_numbered_magnet_notes_r189.md)

R190 以同版已核驗品位與完整表頭，為 Circle Valley、Mt Clere — Tower 與 Narraburra 的 42 格個別氧化物核對原件未報。展示候選維持 1,463 格有值。[逐格證據及雙離線重播](../research/census_measurement_backed_oxide_disclosure_r190.md)

R191 以現有公開取件流程找回五份同 SHA 的凍結原件，並從 GoldArc 年報補入 Mt Stirling — Yttria 發行人網站。展示候選有值 1,464 格。[逐網址收據、逐格差異及重播](../research/census_frozen_source_readback_r191.md)

R192 以 GA8 的 ASX 年度原始索引及具名 Yttria 公告補回最新公告日，展示候選有值 1,465 格。[原始索引、逐格差異及雙離線重播](../research/census_scoped_asx_announcement_r192.md)

R193 從 North Stanmore 和 Mt Weld 正式資源總量表增加兩格逐項氧化物揭露計數，另有 30 格附原件未報證據，展示候選有值 1,467 格。[原件範圍、逐格差異及雙離線重播](../research/census_formal_total_oxide_disclosure_r193.md)

R194 將 Sandy Mitchell 的個別氧化物查核限定在 2026 年 9 月 22 日資源表，增加一個揭露計數及 15 個附證據的原件未報格，展示候選有值 1,468 格。[日期範圍、逐格結果及雙離線重播](../research/census_dated_panel_oxide_disclosure_r194.md)

R195 的 `sources intake-public --timeout 180` 成功取得兩份大型 Lake Campion 議事原件。展示候選維持 1,468 格有值。[取件、證據用途及雙離線驗證](../research/census_large_public_documents_r195.md)

R196 以 IGO 原報同一欄的正文與具名圖說，補入 Lake Campion 2024 年 6 月已完成的探勘活動。展示候選有值 1,469 格。[原件、逐格差異及雙離線重播](../research/census_positioned_exploration_r196.md)

R197 從 Jupiter 原報 1,000 ppm TREO 截值的同一估算回讀 Indicated 與 Inferred 磁鐵稀土氧化物品位。展示候選有值 1,470 格。[原件、差異及雙離線重播](../research/census_classified_magnet_r197.md)

R198 核對 Dubbo 同版資源摘要與具日期的 Toongi 資源表，新增兩筆分類磁鐵氧化物品位、同一展示格。Census 有值 1,471 格。 [原件、逐格差異與線索查核](../research/census_wrapped_magnet_r198.md)

R199 從 Nowie 原始估算公告及年報索引核對 ≤ 2024-01-24 為估算有效日上界，展示候選有值 1,472 格。 [同版原件、逐格差異及離線重播](../research/census_cited_original_estimate_r199.md)

R200 核對 Cannie 與 Cummins Range 首次公開日上界，展示候選有值 1,474 格。 [原件、逐格差異及離線重播](../research/census_resource_publication_dates_r200.md)

R201 從五案部分揭露的原始資源表證明 56 格未列該個別氧化物，展示有值維持 1,474 格。 [原表、逐格差異及雙離線重播](../research/census_partial_oxide_disclosure_r201.md)

R202 依原件切分他案估算及計畫文字，三案新增已查原件未見 MRE，另 84 格取得缺值依據。展示有值 1,477 格。 [原件、逐格差異及雙離線重播](../research/census_resource_scope_attribution_r202.md)

R203 以 Norwest 同版研究報告及資產清單區分 Arunta West 與 Bulgera，新增一格查閱狀態並細化 28 格缺值原因。展示有值 1,478 格。 [原件、逐格差異及雙離線重播](../research/census_named_study_scope_r203.md)

R204 核對 Durack 的 JORC 表單、期權門檻及季報計畫，新增一格查閱狀態及 28 格來源缺值依據，另找回 Arunta West 同版 PDF。展示有值 1,479 格。 [原件、逐格差異及雙離線重播](../research/census_jorc_explanation_scope_r204.md)

R205 找回 16 案的 18 份同版 PDF，四格更新展示證據，134 格解除原取件阻礙。 [SHA、逐格差異及雙離線重播](../research/census_exact_pdf_restoration_r205.md)

R206 區分 Rocky Gully 的原報探勘目標、其他資產估算及審計文字，展示有值增至 1,480 格。 [逐格差異、來源定位及雙離線重播](../research/census_portfolio_resource_scope_r206.md)

R207 從 Wudinna 同版合併資源表讀回三格 Inferred 原報量，展示有值增至 1,483 格。 [逐格差異、出版社附圖與離線重播](../research/census_raster_resource_readback_r207.md)

R208 以同版文字摘要驗證 Wudinna 一格 Indicated 原報含量，展示有值增至 1,484 格。 [逐格差異、證交所附圖及離線重播](../research/census_indicated_resource_witness_r208.md)

R209 以同版文字總列與附圖共同驗證 Wudinna 的原報 NdPr 品位，展示有值增至 1,485 格。 [逐格差異、證交所附圖及離線重播](../research/census_wudinna_ndpr_total_r209.md)

R210 核驗 Mount Ridley 的原報 NdPr 與 Koppamurra 的原報 MREO 占比，展示有值增至 1,487 格。 [逐格差異、原件核對及離線重播](../research/census_reported_resource_groups_r210.md)

R211 核驗 Mount Ridley Blocks 1＋2 原始估算公告的有效日上界，展示有值增至 1,488 格。 [逐格差異、原件核對及離線重播](../research/census_original_estimate_publication_r211.md)

R212 透過雙索引與凍結原件核驗 Goschen Central 估算上界，展示有值增至 1,489 格。 [逐格差異、原件核對及離線重播](../research/census_issuer_feed_estimate_bound_r212.md)

R213 透過原始公告與同範圍重述核驗 Lyons 12&13 估算上界，展示有值增至 1,490 格。 [逐格差異、原件核對及離線重播](../research/census_scoped_lyons_restatement_r213.md)

R214 核驗 Tower 和 Yin 原始公告與分類表，估算日期展示有值增至 1,492 格。 [逐格差異、原件核對及離線重播](../research/census_classified_asx_estimates_r214.md)

R215 核驗三項估算原報日期與 Salazar 截品位，展示有值增至 1,496 格。 [逐格差異、原件核對及離線重播](../research/census_scoped_estimate_editions_r215.md)

R216 核驗 ABx 同範圍估算原報日期並回查 188 格氧化物欄義，展示有值增至 1,497 格。 [逐格收據與離線重播](../research/census_classified_restatement_r216.md)

R217 核驗 Sandy Mitchell 同範圍 MzEq 截品位，展示有值增至 1,498 格。 [逐格收據與離線重播](../research/census_sandy_cutoff_r217.md)

R218 核驗 WIM150 資源估算上界與 BFS 原報結果發布日，展示有值增至 1,500 格。 [逐格收據與離線重播](../research/census_wim150_historical_release_r218.md)

R219 核驗 Sandy Mitchell 與 Yangibana Stage 1 研究及精礦預測，展示有值增至 1,504 格。 [逐格收據與離線重播](../research/census_scoped_study_forecast_r219.md)

R220 以逐列核對採用 Sandy Mitchell 的原報分類噸數小計，展示有值增至 1,505 格。 [逐格收據與離線重播](../research/census_reported_class_subtotal_r220.md)

R221 核驗三份原件的個別氧化物揭露數，展示有值增至 1,508 格。 [逐格收據與影像篩查](../research/census_individual_oxide_disclosure_r221.md)

R222 核驗 Jupiter 的礦權、地質、代表點及發行人網址，展示有值增至 1,513 格。 [逐格收據與影像試讀](../research/census_nested_deposit_attributes_r222.md)

R223 核驗 Jupiter 同一估算的分類噸數與品位，候選展示增至 1,517 格。 [逐格收據與原件交叉核驗](../research/census_class_section_resources_r223.md)

R224 重開 188 個氧化物線索並在新版 Census 附原件用途。 [逐格核驗與剩餘阻礙](../research/census_oxide_label_roles_r224.md)

R225 增加 Bencubbin 和 Arunta West 的官方礦權代表點，展示有值增至 1,519 格。 [逐格核驗與固定重播輸入](../research/census_wa_title_representative_points_r225.md)

R226 核驗三份北領地報告的 36 個月查閱窗口，候選展示增至 1,522 格。 [逐格核驗](../research/census_filed_report_windows_r226.md)

R227 核驗兩案原報已完成的歷史探勘活動，候選展示增至 1,524 格。 [逐格核驗](../research/census_filed_fieldwork_r227.md)

R228 核驗三案原報砂礦型態，候選展示增至 1,527 格。 [逐格核驗](../research/census_reported_mineral_sands_r228.md)

R229 核驗 Donald MIN5532 的原報 Inferred 噸數與 C-23 展示換算，候選展示增至 1,529 格。 [逐格核驗](../research/census_classified_hm_tonnage_r229.md)

R230 核驗四案原報分類噸數及表區，候選展示增至 1,533 格。 [逐格核驗](../research/census_resource_tonnage_panels_r230.md)

R231 核驗 Copi 分類小計與 Mons 副產品原報，候選展示增至 1,536 格。 [逐格核驗](../research/census_inferred_subtotal_byproduct_r231.md)

R232 篩查全案氧化物缺格並核驗 Donald MIN5532 的 NdPr 比例，候選展示增至 1,537 格。 [逐格核驗](../research/census_oxide_family_readback_r232.md)

R233 批次核查 75 格 Dy＋Tb 缺值並補入 Koppamurra 原報比例，候選展示增至 1,538 格。 [逐格核驗](../research/census_reported_dytb_readback_r233.md)

R234 批次核查 69 格磁性氧化物缺值並補入 Sandy Mitchell 和 Goschen Central 原報量值，展示增至 1,540 格。 [逐格核驗](../research/census_reported_magnet_readback_r234.md)

R235 批次核查 68 格 NdPr 缺值並補入 Cummins Range 2023 年原報比例，展示增至 1,541 格。 [逐格核驗](../research/census_reported_ndpr_readback_r235.md)

R236 核驗 69 格最近完成研究，新增 3 格並將 9 格改判為證據待綁，候選展示增至 1,544 格。[逐格核驗](../research/census_published_study_results_r236.md)

R237 批次核驗 49 格工程展示欄，新增 Brockman 產品與年產及 Wimmera WIM100 產品共 3 格，展示增至 1,547 格。[逐格核驗](../research/census_study_engineering_recovery_r237.md)

R238 核驗 61 格礦床類型，新增 5 格、候選展示增至 1,552 格。[逐格核驗](../research/census_reported_host_readback_r238.md)

R239 核驗 296 格 M&I／Inferred 缺值，原報新增 1 格，候選展示增至 1,553 格。[逐格核驗](../research/census_classified_resource_readback_r239.md)

R240 核驗 114 格分類資源表定位，新增 Charley Creek 4 格，候選展示增至 1,557 格。[逐格核驗](../research/census_scoped_resource_table_r240.md)

R241 核驗 163 格資源定位，新增 Mons Block 3 East 原報 TREO 含量 1 格，候選展示增至 1,558 格。[逐格核驗](../research/census_positioned_resource_ocr_r241.md)

R242 核驗 74 格 Dy₂O₃＋Tb₄O₇ 缺值，重播確認候選展示維持 1,558 格。[逐格核驗](../research/census_dytb_evidence_readback_r242.md)

R243 核驗 67 格磁性氧化物，從既有 D-7 四氧化物衍生血緣補入 Redlings，展示候選達 1,559 格。[原件核對與雙離線重播](../research/census_magnet_mass_readback_r243.md)

R244 核驗 67 格 NdPr，從已核驗的 Jupiter 分類估算補列合計含量，展示候選達 1,560 格。[原件核對與雙離線重播](../research/census_classified_ndpr_readback_r244.md)

R245 核驗 66 格最近完成研究，從 Lynas 原始公告補列 Mt Weld 可行性研究，展示候選達 1,561 格。[原件核對與雙離線重播](../research/census_archived_study_readback_r245.md)

R246 核對全部 61 格預定投產缺值，支援原文的半年日期，展示有值維持 1,561 格。[逐格時程回讀](../research/census_planned_production_readback_r246.md)

R247 以截日前封存的發行人手冊補列 Fingerboards 重礦物精礦年產上限，候選展示有值達 1,562 格。[逐格年產回讀](../research/census_reported_annual_hmc_readback_r247.md)

R248 以截日前封存的發行人手冊補列 Fingerboards 出貨產品重礦物精礦，候選展示有值達 1,563 格。[逐格產品回讀](../research/census_reported_product_shipment_readback_r248.md)

R249 以精確發行人原件補列 WIM100、Euston 和 Coburn 礦床類型，候選展示有值達 1,566 格。[逐格礦床回讀](../research/census_named_sedimentary_host_readback_r249.md)

R250 以環評原件及公開索引補列 Nolans 礦址座標，候選展示有值達 1,567 格。[逐格座標回讀](../research/census_published_mine_site_readback_r250.md)

R251 以同版 JORC 分類小計補入 Yin 的 M&I TREO 含量 284.7 kt，候選展示有值達 1,568 格。[逐格原件與雙 CAS 重播](../research/census_classified_contained_treo_r251.md)

R252 核對政府原報與兩份發行人表格，補入 Brockman 的 Inferred TREO 含量 83 kt，候選展示有值達 1,569 格。[逐格證據與雙 CAS 重播](../research/census_inferred_contained_treo_r252.md)

R253 核對 Cummins Range 同版品位口徑，補入 Indicated TREO 品位 5,010 ppm，候選展示有值達 1,570 格。[逐格證據與雙 CAS 重播](../research/census_indicated_treo_basis_r253.md)

R254 回讀 16 案的發行人礦權號碼，候選展示有值達 1,586 格。[逐格證據與雙 CAS 重播](../research/census_issuer_tenement_replay_r254.md)

R255 依 ABx 同版估算的互斥分類核對 Deep Leads M&I 礦石量 47.2 Mt，候選展示有值達 1,587 格。[逐格證據與雙 CAS 重播](../research/census_measured_indicated_ore_mass_r255.md)

R256 補入 Cummins Range 452.7 Mt 同版參照的 Inferred TREO 品位 2,900 ppm，展示有值達 1,588 格。[逐格證據與雙 CAS 重播](../research/census_inferred_treo_grade_r256.md)

R257 從原報回讀 Avonbank 40 Mt 及 West Balranald 4.5 Mt Inferred 礦石量，展示有值達 1,590 格。[逐格證據與雙 CAS 重播](../research/census_inferred_ore_mass_r257.md)

R258 核驗 Brockman、Coburn 與 Copi 的原報估算期間，展示有值達 1,593 格。[逐格證據與雙 CAS 重播](../research/census_reported_estimate_periods_r258.md)

R259 以發行人原件分級回讀 Dubbo／Toongi 的 Er₂O₃，展示有值達 1,594 格。[逐格漏斗、原件與雙 CAS 重播](../research/census_classified_erbium_r259.md)

R260 核對 Ho₂O₃／Lu₂O₃ 的 80 個缺格，候選展示有值 1,594 格。[原件診斷與雙 CAS 重播](../research/census_oxide_model_roles_r260.md)

R261 從原報註腳補列 Coburn 的 0.8% THM 資源估算截值，候選展示有值 1,595 格。[逐格回讀與雙 CAS 重播](../research/census_matched_estimate_cutoff_r261.md)

R262 從 Circle Valley 原報同列 TREO 差額回算 22.54 kt CeO₂，候選展示有值 1,596 格。[逐格回讀與雙 CAS 重播](../research/census_paired_cerium_mass_r262.md)

R263 核驗 Wudinna 原報同估算的 Dy＋Tb 10.5 ppm，候選展示有值 1,597 格。[逐格回讀與雙 CAS 重播](../research/census_paired_dytb_grade_r263.md)

R264 補列 Mount Ridley 同估算的原報 Dy＋Tb 約 5,000 噸，候選展示有值 1,598 格。[逐格回讀與雙 CAS 重播](../research/census_reported_dytb_endowment_r264.md)

R267 從選定資源原表補列 North Stanmore M&I 乾礦石量約 154.758 Mt，候選展示有值 1,599 格。[逐格原件與雙 CAS 重播](../research/census_native_mi_subtotal_r267.md)

R268 回讀 65 格最近完成研究，定位原件語句及研究範圍，候選維持 1,599 格。[逐格定位與雙 CAS 重播](../research/census_study_result_locator_r268.md)

R269 從 Koppamurra 同版 PFS 補列原報投產目標 by 2029，候選展示有值 1,600 格。[逐格定位與雙 CAS 重播](../research/census_planned_start_bound_r269.md)

R270 從 Coburn 同版 DFS 補列四個原報平均年產及產品，候選展示有值 1,602 格。[逐格定位與雙 CAS 重播](../research/census_native_annual_products_r270.md)

R271 從同版工程研究補列 Avonbank、Copi、Cummins Range 三案的產品，候選展示有值達 1,605 格。[逐格原件與雙 CAS 重播](../research/census_native_product_descriptions_r271.md)

R272 依截日前的官方礦權原件補列 Splinter Rock 與 Cummins Range 的代表點，候選展示增至 1,607 格。[逐格座標與雙 CAS 驗證](../research/census_archived_coordinate_scopes_r272.md)

R273 依發行人原件補列四個礦床寄主描述，候選展示增至 1,611 格。[逐格證據與雙 CAS 驗證](../research/census_frozen_geological_hosts_r273.md)

R274 核驗 85 格 Dy＋Tb 缺值，候選維持 1,611 格。[雙 CAS 原件與逐格阻礙](../research/census_native_dytb_same_scope_r274.md)

R275 從 Mount Ridley 同一資源估算重播原報 233 ppm MREO，候選展示有值增至 1,612 格。[成分、逐格差異及雙 CAS 驗證](../research/census_magnet_group_reconciliation_r275.md)

R276 核驗 79 格 NdPr 缺值，展示候選維持 1,612 格。[雙 CAS 來源與逐格阻礙](../research/census_ndpr_exact_source_audit_r276.md)

R277 從 Mt Weld 同版資源表驗證 M&I 含量 2,095 kt TREO，候選展示有值增至 1,613 格。[原始分類、逐格差異與雙 CAS 驗證](../research/census_classified_contained_treo_r277.md)

R278 從 Nolans 同一估算的原報與重述核驗 M&I 含量 974 kt TREO，候選展示增至 1,614 格。[原報、重述、逐格與雙 CAS 驗證](../research/census_reaffirmed_contained_treo_r278.md)

R279 從 Dubbo 同版估值與分類資源表核驗 Inferred 含量 239.760 kt TREO，候選展示增至 1,615 格。[證據、逐格分流與雙 CAS 驗證](../research/census_stated_inferred_treo_r279.md)

R280 從 Luni 同版 PFS 核驗穩態年產 20,000 t FeNb／年及產品，候選展示增至 1,617 格。[證據、逐格分流與雙 CAS 驗證](../research/census_steady_state_forecast_r280.md)

R281 從已公布研究核驗 Mt Weld、Kalkaroo 與 WIM150 的原報產品，候選展示增至 1,620 格。[證據、逐格分流與雙 CAS 驗證](../research/census_archived_study_products_r281.md)

R282 從已公布研究核驗 Mt Weld、Kalkaroo 與 WIM150 的原報年產預測，候選展示增至 1,623 格。[證據、逐格分流與雙 CAS 驗證](../research/census_archived_annual_rates_r282.md)

R283 從兩份 CAS 回讀 Dy＋Tb 同表欄位與空白原生頁，候選維持 1,623 格。[逐格原件與雙 CAS 驗證](../research/census_paired_oxide_panels_r283.md)

R284 核驗 Mons Block 3 East 原報 104 ppm NdPr 副產品品位，候選展示增至 1,624 格。[逐格原件與雙 CAS 驗證](../research/census_declared_ndpr_grade_r284.md)

R285 核對 65 格最新完成研究的發行人與範圍，候選展示維持 1,624 格。[逐格原件與雙 CAS 驗證](../research/census_publisher_study_scope_r285.md)

R286 核對 78 格磁性稀土氧化物原件和材料分母，候選展示維持 1,624 格。[逐格原件與雙 CAS 驗證](../research/census_magnet_panels_r286.md)

R287 核對 61 格預定投產資料並保留時程區間原文，候選 `e74b33ada6a7e292ac6ec292c5d7652d7f79cd60615afe92e498e53f1912b0f1` 展示仍為 1,624 格。[逐格證據與雙 CAS 重播](../research/census_production_schedule_evidence_r287.md)

R288 從 Cummins Range 同版 Scoping Study 原表補入四筆分階段乾基年產預測。候選 `9bbead6ae90bbce7b859d03ff495066c5aff38a542b745f1718c4cde5768da0c` 展示增至 1,625 格。[逐格證據與雙 CAS 重播](../research/census_staged_production_evidence_r288.md)

R289 回讀所有 69 個產品缺格的 152 份固定原件，逐格保存工程情境、專案範圍及證據定位。現行候選維持 1,625 格。[逐格證據與雙 CAS 核對](../research/census_study_product_evidence_r289.md)

R290 以同版 JORC 分類及估值表補入 Dubbo 的 Measured TREO 含量 316.720 kt，候選展示增至 1,626 格。[逐格證據與雙 CAS 重播](../research/census_reconciled_mi_contained_treo_r290.md)

R291 補入 Goschen Central 的 Inferred 全礦原位 TREO 品位 532 ppm，候選展示增至 1,627 格。[逐格原件與雙 CAS 重播](../research/census_inferred_treo_evidence_r291.md)

R292 從三份分類原報補入 Dubbo、Goschen Central 與 Wolverine 的 M&I 品位，候選展示增至 1,630 格。[逐格原件與雙 CAS 重播](../research/census_classified_treo_grade_evidence_r292.md)

R293 補入 Dubbo、Goschen Central、Splinter Rock 與 Wolverine 的分類礦石量，候選展示增至 1,634 格。[逐格原件與雙 CAS 重播](../research/census_classified_ore_tonnage_evidence_r293.md)

R294 補入 Splinter Rock 與 Luni 的 Inferred 礦石量，候選展示增至 1,636 格。[逐格原件與雙 CAS 重播](../research/census_inferred_ore_tonnage_evidence_r294.md)

R295 補入 Mt Weld 原報 29,800 噸 Dy＋Tb，候選展示增至 1,637 格。[逐格核對與重播](../research/census_dytb_issuer_evidence_r295.md)

R296 回讀最新完成研究欄，新增有值 0 格。Barkly 原件支持資料清冊改判 1 格，候選展示維持 1,637 格。[逐格查核](../research/census_completed_study_evidence_r296.md)

R297 核對同版原始估算後補入 Salazar 的 274 ppm 磁性氧化物，候選展示增至 1,638 格。[原件、漏斗與重播](../research/census_peer_magnet_readback_r297.md)

R298 從 GoldArc 固定版年報回讀 Mt Stirling — Yttria 的 79 ppm NdPr 及三格 MRE 脈絡，候選展示增至 1,642 格。[原件、漏斗與重播](../research/census_annual_ndpr_panel_r298.md)

R299 從 GoldArc 固定版年報回讀 Mt Stirling — Yttria 的 27.7 ppm Dy＋Tb，候選展示增至 1,643 格。[原件、漏斗與重播](../research/census_annual_dytb_panel_r299.md)

R300 複核最近完成研究的版次及範圍，新增有值與原因改判各 0 格，候選維持 1,643 格。[逐格查核與重播](../research/census_study_edition_followup_r300.md)

R301 從 GoldArc 固定版年報回讀 Mt Stirling — Yttria 的 Indicated、Inferred 資源量與品位，新增 4 格，候選展示增至 1,647 格。[逐格與重播](../research/census_annual_classified_resources_r301.md)

R302 回讀 Mt Stirling — Yttria 年報的分類別 MREO，新增 1 格，候選展示增至 1,648 格。[證據及重播](../research/census_annual_classified_magnet_r302.md)

R303 從 Mt Stirling — Yttria 年報回讀四個分類別氧化物欄及 4/15 揭露計數，增 5 格，候選增至 1,653 格。[收據與重播](../research/census_annual_oxide_columns_r303.md)

R304 對 70 個座標缺格回讀固定原件，並從 Geoscience Australia 封存表取回 6 案的點位候選。證據核驗未通過的格維持待查，展示有值 1,653 格。[逐格收據與重播](../research/census_coordinate_native_tables_r304.md)

R305 從同一版公開 ASX 附表核驗 Nolans 99 ppm 與 Wolverine 960 ppm 的 Dy＋Tb 品位，候選展示增至 1,655 格。[逐格收據與重播](../research/census_compiled_dytb_grades_r305.md)

R306 核對 North Stanmore 2025-08 原報的五個全資源氧化物品位，候選展示 1,660 格。各格保留歷史日期。[原件、逐格與重播](../research/census_archived_oxide_readback_r306.md)

R307 從 ASX 公開的 Wudinna 附件回讀四個 2023 歷史氧化物品位，保留兩層表頭與時間血緣，候選展示 1,664 格。[逐格與重播](../research/census_archived_ree_subtables_r307.md)

R308 由維州與新州官方 WFS 核對 9 個原始點位，四個缺格有新增座標線索。版次、範圍或點位角色尚待核驗，候選仍為 1,664 格。[逐格與重播](../research/census_state_wfs_points_r308.md)

R309 核對 Avonbank 的同版封存環評，以及 Asra 的 Yttria 鑽探公告，新增兩格原報礦床類型，候選展示增至 1,666 格。[逐格與重播](../research/census_corroborated_deposit_hosts_r309.md)

R310 使用 2025 年 1 月原始資源公告與 9 月原報比較表核驗 North Stanmore 歷史 88 ppm NdPr，候選展示增至 1,667 格。[原件、逐格漏斗與重播](../research/census_reported_ndpr_archive_r310.md)

R311 批次核對 81 個 Dy＋Tb 缺格。North Stanmore 的 2024 年原報含量移列同版公開日待綁定，展示候選維持 1,667 格。[原件、漏斗與重播](../research/census_reported_pair_followup_r311.md)

R312 核對 76 個磁性稀土缺格。新增一處分層表頭定位並更新四個查核關卡，展示候選維持 1,667 格。[逐格證據與重播](../research/census_stacked_magnet_panels_r312.md)

R313 回讀最近完成研究欄的 71 個缺格。兩份 CAS 的 178 份 PDF 掃描逐位元相同，Fingerboards 確認 PFS 已完成，仍待合格日期證據。Goschen DFS 的整體範圍與 Area 1 分開保留。展示仍為 1,667 格。[逐格核對與重播](../research/census_study_completion_r313.md)

R314 回讀 76 個 NdPr 缺格及原報表頭。新增分類列定位與獨立原件核對，候選展示仍為 1,667 格。[逐格核對、阻礙及雙 CAS 重播](../research/census_ndpr_resource_panels_r314.md)

R315 由 Jupiter 概略研究原報的同版年產情境核驗「預定投產」2032 年，Census 候選增至 1,668 格。首次 MREC 產出與銷售保留工程假設角色。[逐格查核及冷重播](../research/census_planned_start_base_case_r315.md)

R316 完成預估年產欄 72 個空格的逐格查核，保留 1,668 格有值及原候選。[第一關、原件紀錄與雙 CAS 重播](../research/census_annual_product_scope_r316.md)

R317 完成產品欄 69 個空格的原件和用途核對。候選維持 1,668 格有值。[逐格查核與雙 CAS 重播](../research/census_product_role_review_r317.md)

R318 啟用五條研究者展示規則。以兩份 CAS 重播 R317 逐格清冊，候選增至 1,669 格。[實測、逐格收據與限制](../research/census_researcher_rebinding_r318.md)

R319 以同一候選集檢驗五條規則，完整處理 R318 的 1,836 格。展示候選有 1,669 格。[對照實驗與雙 CAS 重播](../research/census_full_evidence_rule_trial_r319.md)

### R320 Census 原件綁定

沿用截日 2026-12-01，對固定 R319 餘額逐格保留原件讀取和關卡結果。研究後續輪次以 `census bind-evidence-loop --checkpoint` 自前一不可變候選繼續，並以同版 CAS 與規則指紋識別重複的零進展工作。[輪次摘要](../research/round_summary_r320.json) · [重播指令及原件對照](../research/census_field_binding_loop_r320.md)

R321 續跑前一候選，增加 677 個首次處理格位。原件缺口以 SHA、網址和受影響格位存證。[輪次摘要](../research/round_summary_r321.json) · [研究回報與重播](../research/census_field_binding_loop_r321.md)

R322 加入逐份原件、逐頁的兩種讀法檢查，只有搜尋範圍完整且沒有相符線索時才能將格位歸為原件未見。[輪次摘要](../research/round_summary_r322.json) · [驗證與重播](../research/census_field_binding_loop_r322.md)

R323 用同版、同範圍的原報總品位和磁性氧化物合計核對 Cowalinya 的兩組氧化物品位，新增 2 個展示數值。另保存三案的 Inferred 分級原文及 13 個原址 SHA 核查結果。[輪次摘要](../research/round_summary_r323.json) · [驗證與重播](../research/census_field_binding_loop_r323.md)

R324 以同一列的原報 MREO 與 NdPr 品位，加上發行人的比例陳述交叉核對 Barkly 的 Dy＋Tb 展示品位。另回讀 218 頁可用 OCR。[輪次摘要](../research/round_summary_r324.json) · [核對與重播](../research/census_field_binding_loop_r324.md)

R325 新增同版已選估算與 Inferred 原件表題的核驗，Aileron、Kennedy、Mons 共 9 格 M&I 判不適用。四項停止條件均成立時才產生最終收據。[輪次摘要](../research/round_summary_r325.json) · [原件與重播](../research/census_field_binding_loop_r325.md)

R326 完成前一候選排定的 1,148 頁 OCR，新增 1,146 頁可讀結果，留下 2 頁讀取失敗的收據。歷史原件按 SHA 從本機封存查核。[輪次摘要](../research/round_summary_r326.json) · [原件與重播](../research/census_field_binding_loop_r326.md)

R327 在 Census 候選新增 Koppamurra、Deep Leads 的 NdPr 和 Mount Ridley 的 CeO₂ 等效品位。以原件、獨立算法及雙 CAS 驗證，並加強替代方法稽核及結案旗標驗收。[輪次摘要](../research/round_summary_r327.json) · [獨立原件 Oracle](../research/census_oxide_oracle_r327.json)

R328 採完整未決母體盤點缺件。13 個 SHA 關聯 634 格，包含前輪已記錄且本輪跳過重跑的格位。兩頁剩餘 OCR 經替代讀法核對後均無可用文字。[輪次摘要](../research/round_summary_r328.json) · [完整缺件清冊](../research/census_binding_missing_sources_r328.json)

R329 重判 R328 全部 2,474 個未落定格，候選網站由 1,678 增至 1,684 格。30 個固定來源版本補到同版公告日證據。候選 `49878325214c42e49590a6861ca9bd6b1818c5a01986ca43fd7e2d35835cff18`，尚未切換正式發布。[逐格與重播](../research/census_field_binding_loop_r329.md) · [輪次摘要](../research/round_summary_r329.json)

R330 重判 R329 全部 2,468 個未落定格，候選網站有值 1,688 格，新增數值 2 格。研究候選 `297501057a57cfb95ea8ba206d5643de660d0fd56dae095d1ad8315183bca6a5`。[逐格與重播](../research/census_field_binding_loop_r330.md) · [輪次摘要](../research/round_summary_r330.json)

R331 重取五份官方圖層並重判 2,464 個 R330 缺格。候選有值 1,694 格，其中新增數值 5 格。候選 `e177d5e56350bf10b85e9acbabc8881d40584114f969477c8a248a040704866d`。[證據與重播](../research/census_missing_r331.md) · [輪次摘要](../research/round_summary_r331.json)

R332 限定 1,289 格，候選 `650024eb68c0fae1241e418921d9177cf0836c5cecb420942bf03209202603a9`。展示增至 1,710 格。正式研究、發布指標及歷史收據不變。[實測與重播](../research/census_missing_r332.md) · [逐欄終態](../research/final_report.md) · [輪次收據](../research/round_summary_r332.json)

R333 [回讀 2,341 格與分母核對](../research/census_missing_r333.md)。候選 `cfd9f985c60507811edea07457b8ec6b116caf586036100d24736ef0c88b5881` 展示 1,719 格，新增 4 案共 9 個原報數值。保留 R332 既有結果及決策佇列，後續以 [R333 逐格收據](../research/round_summary_r333.json) 為準。正式科學與 MCDA 未變。

R334 [重礦物百分比分母核驗與重播](../research/census_missing_r334.md)。候選 `84a605a87524c9794af508e9d1207649e1b04d66e59d55368574ba6162e4618f` 有值 1,726 格。四案新增七格候選展示加總，正式值及 MCDA 保持不變。[收據](../research/round_summary_r334.json)

R335 [同範圍資源估算複核](../research/census_missing_r335.md)。候選 `7db8e891e99c2fcfd8e6f6dbeeef85b285319e34a628381f123a7eea78a28766`。原 139 格選定請求已逐格核對，撤回 20 格未綁定試算。展示 1,726 格、正式 91 筆不變。47 案已查未見同範圍估算，2 案缺原件。

R336 [來源版次與展示重算](../research/census_missing_r336.md)。候選 `9b27da2b5d8ffd4cb2fdff4a9a720c113231157c34c85dc892bdbcca344b081b`，截日 2026-12-01。展示 1746 格，正式 91 筆未變。來源更新與固定收據重播分開執行。後續工作沿用新候選及其 refresh_sha256，不得沿用舊版時間證據。

## R337 全來源回讀與展示重算

[結果與限制](../research/census_missing_r337.md) · [固定收據](../research/round_summary_r337.json)。新候選 `0720f6268db320641e70e1b0fbdc6885b8b28ba712e61cff3ba729225bc806c4`，展示截日 2026-12-12，正式研究與 R336 保持凍結。重播前先驗證 R336 候選 `9b27da2b5d8ffd4cb2fdff4a9a720c113231157c34c85dc892bdbcca344b081b` 與 R319 基準的 manifest。使用兩份含相同原件、取得收據、政府圖層與 OCR 包的 CAS 各自執行，輸出至空目錄。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --sources "$R102_SOURCES" --assets "$CAS" --out "$OUT" \
  --checkpoint "$R336" --reopen-from "$R336" --settle-open \
  --refresh-sha256 221a5178e91ed3c04d9591d7394583bbdee45dbb0563dc098356ca9a02cda369 \
  --positioned-ocr-sha256 bbe69ff1465c736819e79839f2132d0b470a34864892b87fdf9cddc435436643 \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 56aa1c2a67830243e4ac9dc5b769866ddecde9c6d7a60e79267d89dda6115390
PYTHONPATH=src python -B tests/test_census_linked_inputs.py "$CAS" "$R336" "$OUT"
```

退出碼 2 表示正式重播仍受阻。只在另建候選時執行 `census refresh-sources --review-all`，不得用新回應取代重播指紋。影子評估呼叫 `evidence_learning.shadow_experiment(database, board, store)`，參數依序為收據 SHA 對應的 SQLite Path、R336 census.json 物件和 ContentStore。輸出模型權重及留出預測僅寫入 CAS。

## R338 全案 Census 展示候選

[補值結果與未完成條件](../research/census_missing_r338.md) · [數字與指紋](../research/round_summary_r338.json) · [逐格處置](../research/census_missing_cells_r338.json.gz) · [覆核證據](../research/census_review_evidence_r338.json.gz)

下列命令對 R337 的所有缺格重新判定。既有值和已證明不適用的格子受保護。三個採集指紋必須一起提供，或一起省略以啟動新一輪公開擷取。離線重播須使用相同的 R319 輸入、R337 封存、研究 SQLite 與含證據及模型物件的 CAS。輸出目錄須為新路徑。

```bash
PYTHONPATH=src OMP_THREAD_LIMIT=1 python -B -m au_ree_v3 census complete \
  --all-projects --all-fields --discover-sources --refresh-existing --replay-originals \
  --rebuild-evidence --recalculate-all --train-extraction --until-exhausted \
  --baseline "$R319" --checkpoint "$R337" --sources "$SOURCES" --assets "$CAS" \
  --database "$DATABASE" --out "$OUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 d104030b23b9002d41221d2a809a5097471e764c37a4005f6e2a43b54dcf880d \
  --refresh-sha256 a91028f2ff41dfb98b7191972a9687d25ca7ba94ccfc5ba2bda3696d50c79ed1 \
  --discovery-sha256 6708618b676d09ce191dc97b5e0c93ea86918d53b935a4bc5256f911eb48f8e9 \
  --claims-sha256 401a9b8e6ca305ea5683264f48d95f96dc9e0ee21ce4e8bf61a84bc4602baa43
PYTHONPATH=src python -B tests/test_census_linked_inputs.py "$CAS" "$R337" "$OUT"
```

固定點只涵蓋已取得的輸入與現行可執行規則。額外探索由既有登錄、發行人及交易所公開索引出發，發行人站內連結以兩層為限。個別網域拒絕存取後停止該網域的後續請求。不同日期、範圍、品位分母或未能驗證的引文保留待核。歷史標記只用於同文件分組的影子訓練。正式科學重播受阻時命令會傳回 2，候選檢查仍須逐項核對。

## R339 全案展示值與原件證據核對

[補值與未完成條件](../research/census_missing_r339.md) · [數字與指紋](../research/round_summary_r339.json) · [逐格處置](../research/census_missing_cells_r339.json.gz) · [核驗與差異](../research/census_review_evidence_r339.json.gz) · [既有決定佇列](../research/decision_queue_r339.json)

以 R338 為來源與學習基準，`--reopen-from` 指向 R337，重新判定 R338 的 2,262 個缺格和 8 個增量。1,915 格固定不動。R319、R337、R338 須為已核驗的候選目錄，`SOURCES` 是凍結清冊，`DATABASE` 是原研究 SQLite。每次指定獨立的 CAS 根目錄、解析快取和全新的輸出目錄。固定重播帶齊下列五個 SHA，禁止重新擷取。兩份 CAS 須含歷史及新增物件、原報及 OCR 輸入，指紋見收據的 `replay_inputs` 與 `initial_reused_receipts`。

```bash
PYTHONPATH=src OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_THREAD_LIMIT=1 python -B -m au_ree_v3 census complete \
  --all-projects --all-fields --discover-sources --refresh-existing --replay-originals \
  --rebuild-evidence --recalculate-all --train-extraction --until-exhausted \
  --baseline "$R319" --checkpoint "$R338" --reopen-from "$R337" \
  --sources "$SOURCES" --assets "$CAS" --ocr-cache "$CACHE" --database "$DATABASE" --out "$OUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 d104030b23b9002d41221d2a809a5097471e764c37a4005f6e2a43b54dcf880d \
  --refresh-sha256 a91028f2ff41dfb98b7191972a9687d25ca7ba94ccfc5ba2bda3696d50c79ed1 \
  --discovery-sha256 bb201b2bbeab3e2652c184ddc786c958305701b63edfa29764b68f87b6235526 \
  --claims-sha256 401a9b8e6ca305ea5683264f48d95f96dc9e0ee21ce4e8bf61a84bc4602baa43
```

正式重播缺檔時回傳 2。核對 manifest 中 `exact_latest_science` 受阻及其餘驗收欄，另執行以下檢查。兩次執行後逐檔比對產物。候選重播、2,500 格挑戰、治理 §8.3 和正式發布各自判定。

```bash
PYTHONPATH=src python -B tests/test_census_linked_inputs.py "$CAS" "$R337" "$OUT"
node web/tests/census-standard.mjs "$OUT"
```

## R340 原表欄義、跨頁聲明與估算範圍

[綁定方案與結果](../research/census_binding_r340.md) · [摘要](../research/round_summary_r340.json) · [逐格判定](../research/census_missing_cells_r340.json.gz) · [證據](../research/census_review_evidence_r340.json.gz) · [政策佇列](../research/decision_queue_r340.json)

展示候選 `c03501e8b4736c180b0b427fca30b89bffc46684a7d602e7cf5f9d984997dafa`。以 R339 為比較基準，沿用上節 R339 的完整命令與五個釘選 SHA。保持 R338 checkpoint 和 R337 reopen-from，於本輪程式版本執行，使用兩個不同的 CAS 根和空白輸出目錄。另對每份輸出執行 `PYTHONPATH=src python -B tests/test_census_linked_inputs.py "$CAS" "$R337" "$OUT"`，核對欄距、分級與原報精度。兩份輸出逐檔比對後，再與 R339 的 4,185 格逐格核對。展示重播與正式門檻分開記錄，禁止改動正式指標。

## R341 原件補值

[可重用提示詞](census_yield_prompt_r341.md) · [實際增量](../research/census_yield_r341.md) · [摘要與公開取件](../research/round_summary_r341.json) · [逐格清冊](../research/census_missing_cells_r341.json.gz) · [原件、讀值與差異](../research/census_review_evidence_r341.json.gz) · [規則佇列](../research/decision_queue_r341.json)

展示截日 2026-12-13（Asia/Taipei），候選 `c273b560d600b9ffa1a427104710e170ac50d549175312bf941c1d079735d215`，1,812 格有值。以 R340 比對，沿用 R338 checkpoint 與 R337 reopen-from。兩份 CAS 各用獨立輸出與快取目錄，必須包含新 discovery 收據及其中釘選的原件。依下列命令各執行一次，勿從網路重抓來代替固定輸入。完整命令內建影子評估，不得透過模型填值。正式發布指標維持不變。

```bash
PYTHONPATH=src OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_THREAD_LIMIT=1 python -B -m au_ree_v3 census complete \
  --all-projects --all-fields --discover-sources --refresh-existing --replay-originals \
  --rebuild-evidence --recalculate-all --train-extraction --until-exhausted \
  --baseline "$R319" --checkpoint "$R338" --reopen-from "$R337" \
  --sources "$SOURCES" --assets "$CAS" --ocr-cache "$CACHE" --database "$DATABASE" --out "$OUT" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d \
  --government-requery-sha256 d104030b23b9002d41221d2a809a5097471e764c37a4005f6e2a43b54dcf880d \
  --refresh-sha256 a91028f2ff41dfb98b7191972a9687d25ca7ba94ccfc5ba2bda3696d50c79ed1 \
  --discovery-sha256 f7a84091c7562d73d05bbf92a279895097689e2f72fee9f709f6f085808a520d \
  --claims-sha256 401a9b8e6ca305ea5683264f48d95f96dc9e0ee21ce4e8bf61a84bc4602baa43
```

正式重播缺檔時回傳 2。核對 manifest 中 `exact_latest_science` 受阻及其餘驗收欄，另執行以下檢查。兩次執行後逐檔比對產物。候選重播、2,500 格挑戰、治理 §8.3 和正式發布各自判定。

```bash
PYTHONPATH=src python -B tests/test_census_linked_inputs.py "$CAS" "$R337" "$OUT"
node web/tests/census-standard.mjs "$OUT"
```
