# Census 展示候選的批次重建

本目錄保存 R343 的批次讀取、跨用途證據關聯與展示投影。這份隔離的工作記錄沒有寫入 SQLite、變動選值、變更網站或啟動發布。正式治理驗證仍未執行。

## 固定輸入與執行方式

在儲存庫根目錄執行。需要可讀的 R342 提交 `bb5381669c1debd8173bea132dc2b9a1e0f5fcc2`。若本機沒有，可先執行 `git fetch origin data/census-original-evidence`。使用專案的科學運算環境，本次使用 Python 3.12、PyMuPDF 1.26.6、pdfplumber 0.11.9、Scrapling 0.5.2、Pillow 13.0.0、XlsxWriter 3.2.9、openpyxl 3.1.5、Poppler、Tesseract 英文模型與既有 GIS 相依。使用另一工作區時須連同私有 CAS 移轉，原件不隨公開 Git 分送。CAS 必須包含 `objects/<SHA>`，來源統整使用 `inputs.json.gz` 的 `cas_objects`、`files.output/source_register.json`、`files.base/eligible.json.gz` 與 `historical_binding` 指紋。整份工作區 CAS 可直接掛載。目標目錄與 CAS 使用同一檔案系統，僅做硬連結，不提供獨立備份。

```bash
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_THREAD_LIMIT=1
export CENSUS_CAS=/workspace/au-ree-r343/cas
export W="$(mktemp -d /workspace/census-display.XXXXXXXX)"
python -B research/census_recovery/resume.py
```

預設從實際取得紀錄與各用途判定重建，重新計算相依欄位、核對來源 SHA 及 4,185 格。資料在 `$W/output/`。對照候選 ID，Excel 封裝時間及效能紀錄會變動。從原件再做分類、OCR 和投影時，請以另一個空白目錄執行相同命令並加上 `--extract`，另需歷史 OCR、表格和逐格輸入 CAS 物件及系統 Tesseract 英文權重。來源取得已封存，這兩個入口都不主動更新公告。未完成跨機重播或全套驗收。

## 批次相依與原件取得

- `prepare.freeze` 讀取指定提交及收據，`inputs` 建立互斥清冊。以 `source_register.py` 核對每個不同 PDF 的頁數、適用案與來源時鐘。同一 SHA 的發行人關聯仍需各自查核。
- 公告取得依序使用 `disclosure_intake.py`、`disclosure_catalogues.py`、`disclosure_mirrors.py`、`disclosure_embedded.py --download`、`disclosure_direct.py`、`disclosure_archive.py`。全文與範圍重查使用 `disclosure_review.py --new`、`disclosure_followthrough.py`、`disclosure_results.py`。另按舊登錄及歷史網址執行 `restore_intake.py`、`restore_links.py`、`restore_archives.py`。取得日不冒充首發日。
- 資源與組成公開補件使用 `mass_intake.py` 和 `oxide_intake.py`、`oxide_catalogue.py`、`oxide_issuer.py`、`oxide_register.py`、`oxide_appendices.py`、`oxide_crosslink.py`。描述與工程依序使用 `descriptive_intake.py`、`descriptive_notices.py`、`descriptive_publishers.py`、`forecast_intake.py`。
- 地理資料使用 `geo_fetch.py`、`geo_boundaries.py`、`geo_scope.py`、`geo_expand.py`、`geo_related.py`、`geo_register.py`、`geo_project.py`。新增礦權需重新綁定，凍結重算由 `geo_refresh.py` 核對權號變化。
- 上述線上步驟需另外備妥先前工作根目錄 `D`（R341 取得鏈及原件）與 `R`（R342 公告與狀態）。另開新取得工作區與新版本，避免追加到本次封存。先前網站連結可能過期，取得結果須另核 SHA、時間與用途。
- `resume.py` 列出離線工作順序。`projection.py` 在唯一主鍵上合併直接結果與不適用證據，按聲明重算。輸入與規則指紋變動後需重新擷取。`deliver.py` 比對舊值與 Excel、CSV，保存候選及證據至工作 CAS。停機後可使用完整封存重建，或在原工作區保留既有取得檔再執行受影響的讀值模組及投影。請勿將上次的負結果視為新原件的判定。

可在 Excel 的「新增值」和「原件證據」以 Project ID 與欄位 ID 查閱同鍵多條目。歷史品位與分布不可混算。所有方法選項僅供研究者審查。輸入包保存逐欄證據、每條取得路徑的結果及重算所需的檔案映射，無密鑰、原始 PDF 或模型權重。

## 從既有原件補查其他用途

R344 的程式與證據讀取基準是 `33a0d48215f5cb45f31f17144e7f2b3d86d97343`。另設可寫的空白工作區 T，將私有增補 CAS 掛到 T/cas。W 是先前的原件及已展開登錄工作區，需含各用途先前處置和原件。R343 上述重建方法可用來備妥 W。資料檔和命令要在儲存庫根目錄使用。此處只描述實際批次入口與按清冊重建的方式，尚未做跨機驗收。

```bash
set -e
export PYTHONPATH="$PWD/src:$PWD/research/census_recovery${PYTHONPATH:+:$PYTHONPATH}"
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_THREAD_LIMIT=1
export W=/workspace/au-ree-r343
export T="$(mktemp -d /workspace/review.XXXXXXXX)"
cp -al /workspace/au-ree-r344/cas "$T/cas"
python -B research/census_recovery/reuse_projection.py --prepare
for reader in identity resource study production geo deposit oxide
do
  python -B "research/census_recovery/${reader}_reuse.py"
done
python -B research/census_recovery/reuse_projection.py
```

- 來源貢獻以每一新增格首筆條目的原件 SHA 計，同一鍵不因多個情境重複加總。R343 的「既有來源」限定主 SHA 與 Project ID 同時出現在先前合格清冊。同來源多格與原件重用可重疊，不能相加。這是觀察性歸因，沒有測量個別方法的因果效果。
- `identity` 的補件從舊工作區的公開取得收據找出不在前版 PDF 登錄且有完整位元組的 ASX 公告。`exact_dated_asx_pdf` 與 Temporal Gate 從該批次 72 筆固定輸入重建日期。年報、礦權表、鑽探附錄及分區對照僅支持文件所列範圍。舊權號不作現行權屬或定位。表頭跨頁須同欄且列號連續。
- `resource` 的截值有專屬年月。`study` 區分公布 MRE 與完成可研。`production` 先查研究資格，再讀符合資格案的時程。`geo` 僅核對 G-15 代表點，重用已封存的政府回應。`deposit` 要求原案與地質肯定句均可定位。`oxide` 原件來自 R242，逐欄驗證個別品位，完整性計數以同一歷史聲明為限，算術不一致的合計只放在證據檔。
- 新版證據僅存增量。按 Project ID 與欄位連回舊版處置，使用 `rechecked` 辨別回查鍵，其他鍵保留舊收據。原始資料、快取、模型和完整處置清冊保留在私有 CAS。重建請對照候選 ID，不以 Excel 文件建立時間判定科學等價。

## R345 原件回查、同名排除及逐案處置

在儲存庫根目錄用 R344 候選和 R345 證據差異重建完整投影。下列命令只用庫內資料及 Python 環境，輸出路徑須未被使用。程式比對父版本、截日與內容指紋，不會將展示資料回寫正式層。

```bash
PYTHONPATH="$PWD/src" python -B research/census_recovery/materialize.py \
  docs/research/census_candidate_r344.json.gz docs/research/census_evidence_r345.json.gz \
  /tmp/census_candidate_r345.json.gz
```

重新查原件另需上文的 W、T 與私有 CAS。保留 T/oxide/inventory.json 的 374 個 SHA，U/cas 包含這批原件、取得日誌、附屬物件、先前回應、舊調查表及官方登記回應。從 `round_summary_r345.json` 的 `engineering.delivery.inputs` 取 CAS 鍵，讀回工作檔名與雜湊的對照，僅接收屬於工作目錄內的相對路徑。核驗後可在空的 U 還原先前清冊與官方回應。查詢快取缺少時地理讀取器會查公開服務，重現本版須先還原當時回應。自原始工作區建立清冊使用 `archive_inventory.py` 及 `alternate_receipts.py`。重新建立時必須使用同一份唯讀來源快照。

```bash
set -e
export PYTHONPATH="$PWD/src:$PWD/research/census_recovery${PYTHONPATH:+:$PYTHONPATH}"
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_THREAD_LIMIT=1
for reader in resources oxides attributes plans locations titles wa scope projection
do
  python -B "research/census_recovery/archive_${reader}.py"
done
```

- 研究截日沿用 R344。只有同 SHA 公開取得收據時，保留「不晚於」，不補發行日期或估算日。案件別名和 ticker 僅供搜尋。完整名稱屬於另一案時不能採用字首命中。
- 同時見 Resource 及 Reserve 的頁面以欄位幾何隔開。不同版次的數值附年月或上界。不同化學式、原礦品位、含量和製程產品不得混用。單列歷史時程不代表已發生。
- 官方定位與礦權代表點各用原契約。歷史退權、同名他案與研究未完成等限制不因另一次文字搜尋而消失。處置鍵以 Project ID 及欄位去重。各用途文件數、頁數及執行時間有重疊。
- `archive_scope.py` 的決策輸出只用於審查。工作簿「本輪回查」包含文字層篩選、沿用研究資格與原件重讀，未逐一重做所有 OCR。歷史資料與正式研究的對照不可解讀成新選值。跨機雙 CAS、CI 與正式驗收仍未執行。

## 同一輪共享取件與逐格對帳（R346）

沿用既存投影及 `materialize.py`。在儲存庫根目錄依序套用兩份差異檔，輸出到未使用的檔名。

```bash
set -eu
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
out="$(mktemp -d)"
parent=docs/research/census_candidate_r344.json.gz
for tag in r345 r346
do
  python -B research/census_recovery/materialize.py "$parent" \
    "docs/research/census_evidence_$tag.json.gz" "$out/$tag.json.gz"
  parent="$out/$tag.json.gz"
done
sha256sum "$parent" docs/research/census_fill_r346.csv
```

完整候選與工作簿以 `round_summary_r346.json` 的 `engineering.delivery.files` 對照 CAS。取得 R345 基準時，以該版收據的 `engineering.delivery` 原樣還原至 U/output/balance.json。原件回讀另需 W、T、U 和新的工作區 V。V/cas 須含歷史物件、取得紀錄、影像及本輪使用的原件。讀回本版 `engineering.delivery.inputs` 指定的 CAS 物件，將清冊內各相對路徑對應的物件核對 SHA 後還原到 V 內。不要覆蓋已封存的工作區。這份清冊保留取件成果，不保證再對外搜尋會得到相同內容。

```bash
set -eu
: "${W:?}" "${T:?}" "${U:?}" "${V:?}"
export W T U V PYTHONPATH="$PWD/src:$PWD/research/census_recovery${PYTHONPATH:+:$PYTHONPATH}"
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_THREAD_LIMIT=1
for reader in resources oxides attributes plans scope
do
  python -B "research/census_recovery/archive_${reader}.py"
done
python -B research/census_recovery/archive_wa.py --registered-rights
python -B research/census_recovery/archive_projection.py --workspace "$V" --round 346 \
  --readers resources oxides traits plans locations scope
```

- V 指向新工作區。重現 R345 時取消 V 環境變數。共用讀取器以三份取件清冊和既有時間契約核對版本。相同 SHA 的多份取得紀錄保留，專案路由僅作尋找證據用。
- 各讀取器寫入同一份父版對應的 findings、gains 與 metrics。程式核對缺格鍵、重複新增、物件指紋與全部正式條目。公開差異中的 `reviewed_blockers` 僅含本輪覆核後仍未通過的格子。未重查的部分查完整 CAS 處置清冊 `ledger`。
- 估值樣本的百分比以獨立聲明列示，不納入原礦彙總、原估算已公布元素數或 MCDA。交回礦權按報號與日期分列。影像複核只處理空文字層阻礙，無法據此推定專案不適用。

## 一次啟動補值與對帳

在儲存庫根目錄使用現有研究環境。D、R、W、T、U、V 依序掛載 R341–R346 的封存工作區，V/cas 包含上一版交付與來源鏈。新工作區須與 V 在相同檔案系統，保留原件及其硬連結。本次使用下列命令。

```bash
source /workspace/au-ree-r346/env
python -B research/census_recovery/resume.py --fill --workspace /workspace/au-ree-r347 --round 347 --update
```

- 同一個工作區只用一個父版與截日。執行時持有互斥鎖。若只有工作程序受到 SIGTERM 或 SIGKILL，啟動程序會自動接手一次，從已核對的 CAS 結果接續。再次中斷、資料驗證失敗或停止啟動程序時不會重試。整機重啟後再啟動同一命令即可續跑，未寫完的暫存檔不會當成成功。此命令可由外部排程啟動，沒有安裝常駐服務。
- `--update` 使用封存的發行人清冊，並補查尚未嘗試的公開索引與技術公告。保留主機限制及失敗紀錄，不反覆要求同一網址。更新同一網址的內容時，傳入 `--catalogue <新版公告清冊的 CAS SHA>` 或 `--editions <取得清冊.json>`，可重複指定。後者需是取得程式產出的 PDF 版本陣列，含收據、原件與時間依據，對應物件先登錄至工作 CAS。新 SHA 獨立建檔。離線處理省略 `--update` 和 `--catalogue`。
- 依原件 SHA 重用頁面索引。每份原件依專案、版本、證據與規則分別判定。適用的政策及輸入指紋由程式讀取。`--rules <版本.json>` 可另附已核准的規則版本標籤，例如 `{"coordinates":"revision-2"}`，只使指定家族失效，不改變研究門檻。續跑時沿用相同版本檔。欄位家族見 `resume.policies`。更換父版時另用新工作區與對應 CAS。
- 對父版未決格依前置條件排序。只在候選證據、前置值、規則或阻礙條件改變時重新判定。研究用途與展示分開，地質文獻的歷史示意組成須有唯一礦床定位，排除於現行氧化物計數、彙總及 MCDA 之外。
- 末端核對原件、正式條目、全部格位、證據差異、CSV 和工作簿後，才更新本機 `current.json`。依其 `candidate` 查 `generations/<candidate>/balance.json`，依 `inputs` 在 CAS 查來源和各次判定。執行成本與重用次數見 `runs/`。只有候選資料會改變。公開資料重建沿用上節流程，將迴圈改成 `for tag in r345 r346 r347`，最後依 R347 收據核對候選 SHA。原件查核仍需工作 CAS。

### 發行人目錄與同版回讀（R348）

本輪沿用 R347 的 93 案、45 欄和台北時間 2026-12-13 截日。請在空工作目錄掛入前版的 CAS、imports 與 intake 快照。沿用前節環境，設定 X 為新工作目錄。使用已有封存時，從本輪摘要的 `engineering.delivery.inputs` 在 CAS 取回清冊，按 `captures` 的檔名及 SHA 還原 intake 和 publishers/2026-12-13 下的相對檔案。匯入指標須一併保留。勿將新抓的版本當成凍結快照。

```bash
python -B research/census_recovery/resume.py --fill --workspace "$X" --round 348
```

* 新一批來源取得才加 `--update`。相同公告目錄每截日最多查一次，保留先前回應。依未滿足的欄位篩選已登記的發行人站點，網址限制、失敗紀錄、檔案 SHA、收據和時間審查沿用原流程。目錄有搜尋深度與數量上限，未取件連結列在 `complete.json`。重跑前會驗證快照。
* 只有可回讀的發行人索引、同一份 PDF 的直接連結和一致的上架日才用於排列礦權表。原件表內的權利日期另存。礦點描述保留個別礦點範圍、雙重原文定位和既有分類。新舊值不同時，查 `inputs` 下的 `revision_review` 物件。這些差異僅待覆核，不更動已選值。
* `balance.json` 的 `ledger` 可查每格 `recheck.evidence.trace` 的線索份數、缺少的輸入及阻礙。程式只對新增的可採用原件與缺格使用正式的展示讀取器。已填欄的新讀法另計。正式科學層及發布指標不變。
* 公開重播承接 R344，依序套用 r345、r346、r347、r348 的差異。執行 `PYTHONPATH=.:src python -B -m unittest discover -s tests -p test_census_incremental.py` 核對逐格差異與 91 筆正式值。工作簿建立時間不列入跨工作區的科學指紋。

### 指定缺格的取件與逐格回讀（R349）

沿用 R348 截日與讀取器。先從 R348 凍結的 2,055 筆受阻紀錄取出有原文線索的 445 格、只缺一個輸入的 18 格及 49 案的估算範圍欄。24 個範圍欄也有原文線索，去重後共 488 格。新增的資料僅供查核，這批沒有合格補格。既有欄位的新讀法仍在 `revision_review`，不取代已填值。

* 公開重播依上節步驟再套用 `census_evidence_r349.json.gz`。用摘要 `artifacts` 核對 `census_targets_r349.json.gz`。其中 `cells` 保存前後判定指紋、訊號及原因。清單型訊號為頁號或頁號與角色，整數型訊號是時程候選數。取件表的網址採 SHA 表示，完整路徑可依摘要 `source_refresh.targeted` 所列分組原始紀錄回查。
* 由 R348 的私有 CAS 與本輪新增物件在**新目錄**重建。依本輪摘要 `engineering.delivery.inputs` 下的 `captures` 復原兩組快照，`publishers/` 開頭的檔存入 `publishers/2026-12-13/`，其餘存入 `intake/`。依 `source_refresh.imports` 各 SHA 恢復 `imports/<SHA>.json` 的單欄物件 `{"sha256":"<SHA>"}`，原始清冊位元組須在同名 CAS 物件。保留前節所需的工作區環境變數及原件。
* 執行 `python -B research/census_recovery/resume.py --fill --workspace "$X" --round 349`。核對候選、輸入、逐格清冊、JSON 與 CSV 的 SHA。候選查無合格增量，仍需保留本輪來源快照。同頁出現案名和噸量、搜尋命中及新版原件均不構成同一資源聲明的證明。

### 同份報告內的多案氧化物與歷史展示（R350）

固定 R349 的 116 格跨版線索與 31 格同版未綁定線索。兩組共 18 案，逐格記錄在
`docs/research/census_oxide_review_r350.json.gz`，用摘要的 `artifacts` 核對檔案。
`cells[].signals` 是逐頁搜尋線索，`signal_review` 是代表性卡點，`unitless` 只保留未確認單位的讀值。
`pages` 記錄 Poppler 和 PyMuPDF 文字指紋。物種名稱命中沒有選值效力。

沿用 R349 的 CAS、imports、intake 與 publishers 快照，使用獨立工作目錄和空的 views、resume。
使用前節的環境執行以下命令，省略 `--update` 以固定來源。

```bash
python -B research/census_recovery/resume.py --fill --workspace "$Y" --round 350
```

不持有原件時，可在 R344 起的公開重建步驟依序套用至 R350，或執行
`PYTHONPATH=src python -B -m unittest discover -s tests -p test_census_incremental.py` 核對公開增量。
完整原件回讀另需上述 CAS。前一輪新增 0 格時仍須產生回查表，前輪來源貢獻可以是空表。

- 同一發行人的年報可登錄在別案名下。以印出的 ASX 識別碼、專案標題、資源表題、截值、JORC 文字與月份核對範圍。摘要與詳表的四列必須一致。以單項的原報精度檢查合併品位和含量，禁止反向拆分。
- 唯一增量是 Yangibana 在 2017 年 7 月的歷史 Pr₆O₁₁ 870 ppm。第 8、13 頁為同一份報告的重複揭露，第 9 頁的 68,900 t 是兩項合計。原報總噸數比分類合計高 1,000 t，未校正或用於推估。該歷史值不更新 2023 年 10 月估算、元素計數、衍生輸入、SQLite 或 MCDA。
- 另一份年報第 22 頁的 2015 年 10 月聲明另有 9 個同物種數字，需取得該表的原始分項單位。其餘線索優先查同範圍總列，排除截頂值、試驗、公式及其他專案。現行估算增量為 0。

### R351 批次補值與查閱範圍

截至 2026-12-13，93 案 × 45 欄。2,054 個原缺格各有一筆判定。[逐格審計](../../docs/research/census_context_audit_r351.json.gz) 將 26 個新增展示值與其餘 2,028 格分開。[公開增量](../../docs/research/census_evidence_r351.json.gz) 包含 SHA、定位、引文、座標計算和新版查閱紀錄。完整重播仍須持有私有 CAS。[收據](../../docs/research/round_summary_r351.json) 的輸入指紋同時固定規則及來源。

|展示角色|新增格|讀法|
|---|---:|---|
|地質原文|7|原報之地質背景、圍岩或樣本描述，保留原詞|
|探勘模型|9|保留「可能」、「靶區」及所涉礦種，未升級成已證實的礦床分類|
|歷史礦權代表點|10|37 張已終止礦權的共同有效區間。只能說明歷史空間位置|
|新 MRE、品位、含量、年產與研究完成|0|不借用其他聲明、其他礦物或未完成的計畫|

**範圍與判讀**

- 52 案共 72 個地質與座標缺格。29 個座標缺格中，21 案有西澳清單。10 案通過，4 案無法證明完整清單，4 案無共同核准期間，3 案缺完整同版界線。其餘 8 案未經這條西澳歷史礦權規則補值。地質尚缺 27 格。
- 西澳官方圖層 15 的兩批回應分別留存。晚取得的幾何沒有沿用早期回應的 SHA。核對原生識別碼、官方資料版次、全屬性及截日前公開紀錄，69 個要素相符。早期登記可證明該官方資料版次，未包含當時的幾何位元組。圖形取自後一次回應。以 EPSG:3577 聯集取面積中心，再轉 WGS84。圖形不作礦址、現存權利、距離計分或 MCDA 輸入。完整登記含聯絡地址，僅存 CAS。
- 49 案重算 2023-12-14 至 2026-12-13 的查閱範圍。13 案有聲明字樣，11 案在限定已讀範圍未見，25 案未完成判定。新舊資料合併查詢時請讀取專案的 `mre_window_review`。舊格內的原件清單及否定敘述仍指當時所查 SHA。Gilberton 和 Aramac 新增同一季報的字樣，包含黃金資源聲明，不能視作 REE 資源量。另保留舊版與未授權跨案線索，無日期者不推定在窗內。
- 9 案 16 組有分類礦量、缺品位的輸入逐一回讀。12 組缺相應全礦 TREO，2 組僅見其他氧化物，另有分類總量及礦床小計品位衝突各 1 組。相依的 16 個含量欄隨之保留缺值。
- 新查詢政府資料 40 次，38 次 HTTP 200，2 次 403。PDF 取件清單 178 筆有 175 筆請求紀錄。151 筆取得 PDF，1 筆已持有，150 個新 SHA 於臺北 12 月 14 日取得，當次未取得合格的截日前同版證明。留作後續更新。未將取得成功數當作可用數。
- 另用原生 Esri JSON 解碼並重算十組座標。16 個文字值的原始引文均通過原讀取器定位，PyMuPDF 可還原其中 14 段完整字序。2 段版面有浮水印或錯欄，交叉核對僅通過當頁專案名及原詞鄰近定位。不能據此推算未填格召回率。

**離線操作**

有 R350 延伸工作區、私有輸入和 R351 CAS 時，在獨立空白工作目錄還原收據的 `source_refresh.history` 物件為 `history.json`。它包含 `earlier`、`polygons` 與 `assignments`，分別為原生登記回應紀錄、邊界回應紀錄及已登錄的發行人清單。前者由既有 `archive_wa.fetch` 保存，最後一項沿用 `geo/verified-groups.json` 中的西澳分組。新批次使用新工作目錄，不改寫既有快照。

```bash
export PYTHONPATH="$PWD/src:$PWD/research/census_recovery:${PYTHONPATH:-}"
pin=$(python -c 'import json;print(json.load(open("docs/research/round_summary_r351.json"))["source_refresh"]["history"])')
test "$(sha256sum "$J/cas/objects/$pin" | cut -d" " -f1)" = "$pin"
cp -n "$J/cas/objects/$pin" "$J/history.json"
test "$(sha256sum "$J/history.json" | cut -d" " -f1)" = "$pin"
python -B research/census_recovery/resume.py --fill --workspace "$J" --round 351
```

無私有原件時可用下列公開測試由 R344 逐版重建並比對新增欄位、49 案查閱證據、91 筆 VERIFIED 指紋與候選 ID。

```bash
PYTHONPATH=".:src" python -B -m unittest discover -s tests -p test_census_incremental.py
```

### R352 更新研究截日與接入已取得的 PDF

從 R351 的收據鎖定已取得的 151 份 PDF。最後一筆取得發生在台北時間 2026-12-14 02:05:50.048905。原始收據只有取得時點，凍結清冊以同一時點記錄開始和完成，不推算下載耗時。沿用決定 27 和共同時間閘門。舊版截日 12 月 13 日與舊判定保留。

|核對項目|本輪結果|
|---|---|
|接入|151 份，292,073,161 bytes，3,464 頁。150 個新 SHA，另有 1 個 40 頁的同版重取|
|來源存量|1,483 → 1,633 個 SHA，56,592 → 60,016 頁，2,013 筆來源版本紀錄|
|日期|6 份核對 ASX 官方公告路徑及同版回應。145 份只確定最晚已公開的日期，仍缺確切公告日|
|專案關聯|18 案，198 組登錄關聯。61 份命中登錄別名。登錄、別名或表格關鍵詞均不能單獨證明估算範圍|
|讀值|6 筆對應已有資料的欄位，分屬 4 案、5 份原件。開發階段 3 筆、MRE 狀態 2 筆、估算範圍 1 筆。保留引文與原值供查核|
|逐格對帳|2,028 個缺格全部重算，資料缺口 1,756、存取受阻 260、政策限制 12。新增展示值、正式值及可比較鍵均為 0|

49 案的 36 個月資源查閱中，13 案有資源字樣、11 案在查閱範圍內未見、25 案仍不足以判定。與新批次相交的 93 筆案與文件關聯中，87 筆缺合格日期，3 筆在期間外，3 筆各頁有未排除的圖像區或缺文字，不能作為「全文未見」的證明。後者仍可用於逐句正面取證。舊政府報告重新以同版取得收據計算時間上界，並保留原始證明。

**重播**

沿用上文的工作區與環境變數。在新目錄準備 R351 的私有 CAS、原工作區的封存清冊與歷史資料，包含下列批次 SHA 及其 PDF、取得收據。新工作區的 `views/`、`resume/` 可為空，基準設為 R351。

```bash
python -B research/census_recovery/resume.py --fill --round 352 --workspace "$NEW" \
  --advance 46c34685aece414232c01690b07f4d01983c5e32e710153a595bae7a627d7e54
```

首次核驗完成後，`time-pin.json` 鎖定母候選與批次。相同目錄可省略 `--advance` 續跑。變更批次須使用新目錄，封存階段禁止同時連網更新。若要核對公開增量，執行 `PYTHONPATH=.:src python -B -m unittest discover -s tests -p test_census_incremental.py`。此檢查由 R344 重建，驗證兩個時間收據指紋及 91 筆正式值。原件 SHA、逐頁核對與擷取重算仍須私有 CAS。

### R353 全量證據重建

以 R352 凍結的 2,013 筆合格版本登錄、1,633 份 SHA 為母體。沿用上文的環境設定，在同一檔案系統由已驗證的私有 R352 工作區準備新的重播目錄。原件和 CAS 物件全程保持不可變。需要獨立儲存時以實體副本取代硬連結。

```bash
set -eu
: "${R352:?point to the frozen R352 workspace}"
NEW="$(mktemp -d /workspace/rebuild.XXXXXXXX)"
cp -al "$R352"/{cas,history.json,intake,publishers,imports} "$NEW/"
printf '{"parent_round":352}\n' > "$NEW/baseline.json"
python -B research/census_recovery/resume.py --fill --round 353 --workspace "$NEW" --reconstruct
PYTHONPATH=.:src python -B -m unittest discover -s tests -p test_census_incremental.py
```

中斷時以同一指令及相同目錄續跑。首次完成文件重建後，同一目錄保留重建模式。每個物件依 SHA、取得與時間判定指紋、截日、讀取器版本與索引版本重用。冷重播另建新目錄，不複製 `resume/` 或 `views/`。完整 PDF 重建需要私有工作區。公開測試可從 R344 及歷代增量還原候選並逐格檢查。

**查證路徑**　每份文件的重建結果寫入 CAS。由 `current.json → inputs → checkpoints.document_evidence → result` 讀出 gzip 物件 SHA，對應公開清冊的 `record_sha256`。原表定位見 `rows[].cells` 的數字、表頭及單位，延續表的表號、頁次、欄序見 `grids`，研究與產量原文見 `studies`。`inputs.reconstruction` 另指向重刊表與衍生對帳。原件、完整文字與所有檢索句僅存私有 CAS。

| 核對項目 | 結果與使用界線 |
| --- | --- |
| 公告日 | 已登錄且無衝突 240，新增有明示公告標頭且可定位日期 446。另有 354 份日期線索、592 份缺日期、1 份日期衝突。日期僅供展示查閱。既有時間決議、截日與估算日不變。 |
| 表格 | 158 份文件、1,160 列、8,268 個數字位置，其中 4,328 個綁定表頭和單位。僅有 1 個原生讀值引用其他頁的單位，頁 3 引用頁 1，未以此傳遞單位。相鄰、明示續表且同欄序的額外單位繼承為 0。 |
| 跨文件 | 198 個候選表中，47 份文件出現 49 組重複表格。索引以相同標題、逐列文字、欄義及單位識別重刊。同頁案名不能證明同一估算。既有科學驗證器繼續控制轉用。 |
| 研究與工程 | 477 段同時提及研究與年產線索。12 段具有單一研究、數量、年率及材料詞，僅 3 段在段內唯一點名專案，落在已填的 Wimmera 和 Yangibana。未把詞彙共現當作產品關係或研究完成證據。 |
| 衍生 | 93 案 × 6 欄共 558 次核對，77 格有 84 筆重算結果。69 筆可同範圍同值核對，10 筆屬其他聲明或基準，5 筆與原報量不同。原報量全保留。North Stanmore 另列 5/15，Yangibana 另列 3/15。衍生 CeO₂ 不計入直報數。 |
| 逐格 | 4,185 格核對中 4,178 格未變，5 格新增，2 格補列其他聲明。2,023 格仍待處理。呈現類別與阻礙類別分開統計。 |

五筆原報與試算差異均為 kt。Cannie 的 Inferred 為 176.000 與 172.8，Aileron 為 433 與 432，Mons 為 3.890 與 3.88974，Charley Creek 的 Inferred 為 121.100000 與 120.929738，M&I 為 114.050000 與 114.123700。原報與計算輸入各保留自身精度，差異原因未經獨立證實，未自動歸為捨入。

候選展示新增 Harts Range、Burracoppin 的地質原文，Viper、Voyager、Coondina 的探勘模型。此輪沒有新增正式科學數值，未觸動選值、MCDA 或發布指標。F0–F4 未重跑，F5 仍受獨立故障域驗證限制。

### 定向查閱與原件詳情

沿用已掛載的 R353 凍結工作區設定、歷史清冊、前版輸入及來源 CAS。工作目錄必須另建，使用原有環境變數與受控網路。下列入口一次完成分組、取件、原件驗證、查閱、衍生檢查與匯出。

```sh
python -B research/census_recovery/resume.py --fill --workspace "$NEW" --round 354 --targeted
```

只在新取件工作區使用線上模式。公開索引與 GEMIS 經 public_intake，發行人補件使用既有 Scrapling HTTP 傳輸。請保留依賴鎖。相同 URL 依工作區路由去重，查詢種子和來源標題均不構成數值證據。發行人伺服器上傳日期不作公告日。目錄命中不表示已下載報告。僅取與登錄礦權完整相符的政府原始附件。立案時先比對稀土、資源估算及組成欄需求，再以每份文件的上游輸入數、歷史取件率與下載量排序。更大的批次請先確認磁碟餘量。阻擋、逾時、檔案過大及未派送的項目分別保留。新網路取件會產生新的收據。

重播相同取件批次時，從封存複本還原 CAS、baseline.json、history.json、intake（含 targeted.json）、imports、publishers 及 supplements。保留兩份各自空白的 views 與 resume，移除命令的 `--targeted`，改用 `--reconstruct`，全程不必連網。R354 的線上取件分階段凍結後使用同一入口匯入。報告中的 SHA 和請求狀態以封存批次為準。只做公開展示差異重建可從 R344 以 materialize.py 逐版套用 census_evidence，另見 tests/test_census_incremental.py。

地質原文及探勘模型沿用 census-reported-context-v1，勘查模型不等於證實礦床。舊版未見 MRE 的查閱紀錄會留在審查頁。當前查閱結果要求具名可讀頁。客觀的缺頁、空文字層、未取得資料不轉成不適用。詳情表保留產品的質量分率與 TREO 內占比，以及同一頁的逐字引文。百分比以各自的印刷區間檢查加總，不回填原礦欄。


### 定向取件的效率核對

新批次透過同一個 `--targeted` 入口，沿前版輸入清冊讀回同截日的既有路由、受阻主機及已查發行人頁面。相同代碼與 SHA 的清單只解析一次，合併其專案範圍。候選只依來源文字、登錄名稱及未取得的上游欄位排序。對仍無新檔的專案，在已開放的發行人媒體索引補查登記簡稱。公開導覽僅追一層，清單先存入 `targeting/navigation.json`。中斷重啟沿用這份清單。重播仍走前述離線入口。

有定向取件及前版輸入時，`runs/*.json` 的 `targeting.projects` 按案記錄取得 SHA、相對前版加入索引的新 SHA、正文命名、同頁線索、目標欄新增及引用新 SHA 的首筆證據。頁碼從 1 起算，表格與聲明仍須經原有驗證。各項指標可重疊。跨文件關聯可能在同頁未命中時產生合格值，不能把統計當成採納門檻。終端只印摘要。使用 `targeting.reach` 查看涉及案數，以 `additions` 對照展示差異的新增格，另扣除移回審查的舊格。

### R355 文件回讀

保留 R354 為父版，沿用 2026-12-14 截日。重播環境需使用此版程式、受控套件及上述環境設定。由 R355 的凍結來源複本還原 `cas`、`baseline.json`、`history.json`、`imports`、`publishers`、`intake` 及 `supplements`。包含 `intake/targeted.json` 與大檔重試的 `intake/large_public_routes.json` 及對應補充清冊。每份工作區各有自己的 `views`、`resume` 及鎖檔。離線重播不使用 `--targeted` 或 `--update`。

```bash
python -B research/census_recovery/resume.py --fill --workspace "$R355_WORKSPACE" --round 355 --reconstruct
```

比較兩份輸出的候選 ID、輸入清冊、逐格決策、展示差異與 CSV 雜湊。試算表由 openpyxl 逐工作表比較儲存格內容，避免用封裝時間判定研究差異。兩份封存先各自從空快取解碼與索引，最終版重用各自的原件索引及相同 PDF 版面快取的私有複本，清空文件綁定與判定快取。相同版本再執行應只重用已核實的檢查點。兩次重播共用不可變原始位元組，不能證明備份位於獨立故障域。

沒有原件時可只驗證公開展示。下列回歸從 R344 公開父版逐版套用差異，檢查 91 筆正式值及 R355 逐格處置。這項驗證無法代替 PDF 回讀。

```bash
PYTHONPATH=.:src python -B -m unittest discover -s tests -p test_census_incremental.py
```

[逐案與逐格收據](../../docs/research/census_routing_r355.json.gz) 的 `targets.projects` 保存 67 案取件結果、未通過關卡及相依欄位。`reviewed_signal_pages` 保留同頁線索，`restored_leading_rows` 區別可獨立復核的列和必須隔離的並排表格。單一路由執行紀錄只涵蓋主批次，合併補充清冊及去重後的數量以 [輪次摘要](../../docs/research/round_summary_r355.json) 的 `all_captures` 為準。

### R356 候選證據與重算對照

使用上述環境、固定原件與 R355 父版。將 R355 的完整 CAS 與 history.json 還原到新的私有工作區，baseline.json 指定 `{"parent_round":355}`。保留父版清冊，從空的 resume 和 views 開始。不匯入新的網址或下載批次。

```bash
python -B research/census_recovery/resume.py --fill --workspace "$R356_WORKSPACE" --round 356 --reconstruct
PYTHONPATH=.:src python -B -m unittest discover -s tests -p test_census_incremental.py
```

第一行以原件重建。第二行可單獨離線重建公開展示，核對歷代 91 筆正式條目、全部缺格及計算差異。固定重播比較清冊、逐格處置、JSON、CSV 及各試算表內容。不同執行的計時、記憶體、試算表封裝時間不參與科學比對。

`current.json` 的 inputs 指向 CAS 清冊，`reconstruction.preselection.ledger` 是 gzip 原文與定位的內容 SHA。原始候選使用專案、原件、頁、欄、行、量測基準與時間證據，保留未通過項。臨時索引可丟棄。公開逐格收據只含統計及綁定指紋，原件與完整候選不隨版本庫發布。表題指向另一專案時僅重查目標案已登錄的同版原件。跨版識別鍵缺少限定條件時保持空白。重算差異僅在詳情顯示。

### R357 目標案重讀與專案合計

由 R356 的固定 CAS、history.json 和登錄清冊建立隔離工作目錄。將 baseline.json 的 parent_round 設為 356，冷重播使用空的 views、resume 和獨立輸出目錄。從儲存庫根目錄執行以下指令。

```bash
export PYTHONPATH="$PWD:$PWD/src:$PWD/research/census_recovery${PYTHONPATH:+:$PYTHONPATH}"
python -B research/census_recovery/resume.py --fill --workspace "$R357_WORKSPACE" --round 357 --reconstruct
python -B -m unittest discover -s tests -p 'test_census_feedback.py'
python -B -m unittest discover -s tests -p 'test_census_incremental.py'
```

讀取器先按目標案重查同版登錄、原文座標及時間證據，只把該案讀取器產生的有效選項交回既有選值程序。跨版佐證必須具備完整的估算識別資訊與重複表格，不能單獨補值。先選資源範圍，再更新受影響的讀取結果及衍生欄位。相同輸入重跑時重用檢查點。

政府彙編僅接受已登錄的澳洲政府 HTTPS 原件，須有專案總表標題、JORC 聲明、三個對應單位、唯一同名列、合格時間證據及相交的含量區間。Resource date 保留原表角色。表列業主不更新開發商。現有 R-SCOPE-PROJECT-TOTAL 規則允許專案合計，未拆分類別的三個數字只顯示於估算詳情，不改正式研究輸入。

公開的 `census_routing_r357.json.gz` 包含每格前後關卡、選項數與判定指紋。篩選 `cells` 中的 `column_id == "mre_scope"` 可查 49 案的 `scope_search` 和命中頁碼。`quantities` 保留前輪 61 次線索的原件、位置、數字及重新辨識的用途。讀取器和公開投影都使用同一份合計拆解函式，公開重播不需要下載原件。

### R358 段落關聯及離線讀取器對照

研究截日與原件固定。使用 R357 的 CAS、history.json 及同一組研究設定，另起空工作目錄，baseline.json 的 parent_round 為 357。沿用歷史資料環境的 D、R、W、T、U、V 目錄，不要把這些變數改成新輸出路徑。顯示層的段落驗證需要 resource-tables 的 PyMuPDF 1.26.6。模型只供離線對照，不參與選值。

```bash
export PYTHONPATH="$PWD:$PWD/src:$PWD/research/census_recovery${PYTHONPATH:+:$PYTHONPATH}"
python -B research/census_recovery/resume.py --fill --workspace "$R358_WORKSPACE" --round 358 --reconstruct
python -B -m unittest discover -s tests -p 'test_passage_relations.py'
python -B -m unittest discover -s tests -p 'test_census_incremental.py'
```

對既有讀取器未填的描述欄，先核對登錄、時間及同頁明確主詞。限定同一段或垂直相接的兩段，且須有同版 Poppler 引文、PyMuPDF 原文座標及取得收據。僅接受原文明示的礦床連結、專案岩性、探勘模型及規劃流程產物。否定、鄰案或不同連結給出相異答案時不補。候選不產生正式值、估算分類或 MCDA 輸入。

重做模型比較請在獨立 Python 3.12 環境安裝專案及 `research/census_recovery/requirements-readers.txt`。從 Hugging Face 以 `reader_models.json` 指定的 model 及 revision 放入 `$MODELS/<模型末段>/<檔名>`。兩個 Xenova 權重來自該版的 onnx/model_quantized.onnx，其他檔案在對應版本根目錄。程式在載入前驗證每檔的位元組數及 SHA-256，並核對 RapidOCR 內附的三個 ONNX 權重。原件、權重和辨識文字留在研究工作區。使用新空輸出路徑，可分開執行三種檢查。

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
python -m research.census_recovery.layout_review --workspace "$R357_WORKSPACE" \
  --out "$READER_REVIEW" --models "$MODELS" --physical \
  --delta docs/research/census_evidence_r358.json.gz
```

- 只用前版已有的第一筆頁碼及案名、欄位查詢，從同一份原件按雜湊挑選最多五個其他頁面。頁碼命中代表找回已知引文頁，其他頁也可能有證據。BM25 讀全頁，MiniLM 和 SciBERT 各讀前 128 token。另以每段 64 字詞、重疊 16 字詞的 MiniLM 最高分與相同候選的 BM25 比較。融合使用常數 60 的倒數排名和，同分取平均名次。
- LayoutLMv3 以原頁圖、文字和框座標建立欄位原型，參考頁排除相同案號與相同 SHA，每題只配一張其他頁。與同一雙頁條件的 BM25 比。未微調，未做發行人家族留出。
- Docling Parse 按文字框檢查數字序列，另核新值整段引文。嚴格匹配只忽略空白，排版對照再統一引號與短破折號，原引文保持原樣。PP-OCRv4 用 RapidOCR 在空文字頁及固定原生頁上執行，按原件及頁碼保存辨識框、信心、摘要與雜湊。圖中文字與數字同行不證明估算範圍或欄義。

分欄對照將共用專案或 SHA 的紀錄連成同一組，評分時整組移出。每一欄只在其他組比較 BM25 與 MiniLM 分段首位命中，平手沿用 BM25。另對新增條目在同一原件的完整頁集重排，已知原件、未知頁碼，排除所有新增條目後才決定讀法。這項探索在看到原有欄別差異後設計，不能代替新發行人的獨立留出驗收。結果保留在研究對照，實際回讀仍遍歷合格頁，排序不會淘汰候選或填值。

## 由原件重播 Docling TableFormer 表格關係

R359 使用 R358 的完整工作區。先按上節設定歷史環境，將儲存庫根目錄、`src` 與 `research/census_recovery` 加入 PYTHONPATH。在獨立環境安裝 `requirements-readers.txt`，其中兩個 CPU 輪檔由 PyTorch CPU 索引提供。從 `tableformer.json` 的模型與固定 revision 取得 `model_artifacts/tableformer/accurate/` 的兩個檔案，放入空目錄 `$WEIGHTS`。程式在載入前驗證大小與 SHA。請使用私有工作目錄，勿提交原始文件、圖像、權重、全文或金鑰。

```bash
export PYTHONPATH="$PWD:$PWD/src:$PWD/research/census_recovery:$PYTHONPATH"
python -m research.census_recovery.table_alignment --workspace "$PARENT" \
  --model "$WEIGHTS" --cache "$PRIVATE/packets" --bundle "$PRIVATE/layout.gz" --out "$PRIVATE/first.gz"
SHA=$(sha256sum "$PRIVATE/layout.gz" | cut -d' ' -f1)
python -m research.census_recovery.table_alignment --workspace "$PARENT" \
  --bundle "$PRIVATE/layout.gz" --sha256 "$SHA" --out "$PRIVATE/replay.gz"
cmp "$PRIVATE/first.gz" "$PRIVATE/replay.gz"
```

標準輸出列出私有封包 SHA 及去重頁數。跨機重播時先與原收據的 SHA 核對。離線重播只需前版 CAS、封包、PyMuPDF、Pydantic 2 和專案既有環境。PNG 從原始 PDF 按相同尺度重繪，逐字核對文字層及座標。封包包含模型預測的欄列及詞元位置，重播不再推論。原始試驗使用 CPU、單執行緒推論、每張表最多 180 步，遇到大表可能只還原部分列。無可用原生詞元時保留為缺件，既有 OCR 收據另列。

`references` 產生對應頁面 PNG 的索引表。外部提案只能以 `response_model` 的結構指出原表儲存格，`check` 重建同列和欄義、單位及捨入區間。來源頁、前後頁、對照頁及其案別各自保留。表頭提及、鄰近註腳、相同數字和算術交集都無法授權採納。這個入口只寫影子研究收據，沒有網路或資料庫寫入。正常 Census 補值仍用 `resume.py --fill --reconstruct` 與既有選值契約。

## 單頁圖文定位與離線回放

`page_review` 共用 `table_alignment.verified_pages`。它從既有工作區重建目標頁集合，檢查封包、原件、PNG、每個字詞與座標。只有直接命中的頁面可進入清單。讀取器不接受整份 PDF 或任意上傳路徑。使用上節的環境與 `W`，另安裝 `httpx==0.28.1`。以下為 Bash 指令。將 `PRIVATE` 指向儲存庫外的空白私有目錄，將 `BUNDLE` 指向封存封包。

```bash
umask 077
pin=$(python -c 'import json; print(json.load(open("docs/research/round_summary_r359.json"))["reader_scores"]["private_bundle_sha256"])')
review=(python -m research.census_recovery.page_review --workspace "$R358_WORKSPACE"
        --bundle "$BUNDLE" --sha256 "$pin")
"${review[@]}" --out "$PRIVATE/inventory.json"
```

預設只在記憶體中建構請求。清單逐頁保存原件 SHA、頁碼、封包與請求雜湊、位元組數及本地候選列數，不含圖片、原文或認證資訊。先以原件清冊確認該頁可對外處理。將該筆的 `packet` 和 `request` 分別設成 `PACKET` 與 `REQUEST`。只有下一個指令會在快取未命中時使用 `OPENAI_API_KEY`，按用量計費。一次僅傳送指定頁的原圖、文字、欄列索引和雜湊，使用固定模型、`store=false`、輸出上限 1,024 tokens。沒有批次發送或自動重試。

```bash
one=("${review[@]}" --cache "$PRIVATE/replies" --packet "$PACKET")
"${one[@]}" --send "$REQUEST" --out "$PRIVATE/review.json"
```

從 `review.json` 的 `pages[0].receipt` 取得回執 SHA，獨立保存。按該 SHA 重播不讀取金鑰、不發出網路請求，缺件即報錯。輸出路徑不得重用。同一程式、環境、來源、封包與回應應產生相同結果。

```bash
"${one[@]}" --replay "$RECEIPT" --out "$PRIVATE/replayed.json"
cmp "$PRIVATE/review.json" "$PRIVATE/replayed.json"
```

私有 CAS 保留原始成功回應、請求與回應的對應關係及影子結果。表格位置須通過既有 `check`，區間運算結果分開保存。頁面以 L 標示原文行、N 標示單一數字所在詞、r 標示本地可選列。片段邊界只由本地原文產生，沒有合格列時請求的可選列上限為 0。表格內數字須再核對欄義及單位，敘述數字只作定位。清單分列目標案、頁面與資源表題命中的案名，其他案名只作警示。這只能證明位置存在，無法證明欄義、案別或聲明範圍。回應不完整、錯頁、越界、重複或額外欄位會隔離整筆並以非零狀態結束。所有結果均禁止直接投影至 Census、正式選值及 MCDA。

## 資源表分段與敘述查核

R359A 是離線診斷。沿用 R359 候選，不建立新研究版本。工作根目錄設定沿用本頁前述 R343–R346 工作區。以下以倉庫根目錄為起點。`R358` 與 `R359` 為兩版封存工作區，`PRIVATE` 為本次新開的私有輸出目錄。`RESPONSES` 是三份雲端回覆的私有 CAS。僅執行原件重讀可省略後半段評分。

```bash
export PYTHONPATH=.:src:research/census_recovery
export PYTHONDONTWRITEBYTECODE=1
pin=15108768b0fb8660b3ecdd08ba8257abb4fd73e6dfc2a48a463e6f01c8df3b58
for side in a b
do
  python -m research.census_recovery.statement_review \
    --baseline "$R358/$side" --workspace "$R359/$side" \
    --bundle "$R359/tableformer.json.gz" --sha256 "$pin" --out "$PRIVATE/$side.gz" || exit 1
done
cmp "$PRIVATE/a.gz" "$PRIVATE/b.gz" || exit 1
python -m research.census_recovery.column_review \
  --workspace "$R359/a" --readings "$PRIVATE/a.gz" --responses "$RESPONSES" \
  --receipt docs/research/statement_review_r359a.json.gz \
  --prior docs/research/census_routing_r359.json.gz
```

- 先檢查兩份 CAS 的實際路徑及檔案來源。若曾去重，先在獨立的暫存工作區複製並核 SHA。這次第二份重建使用 4,581 個物件，包括 R359 輸入、版本、重建清冊、PDF、索引、發行人及表格檢查點。這只能驗證同機重建。冷讀省略 `--cache-root`，指定時請使用另備的可寫快取。輸出已存在時程式拒絕覆寫。
- 逐頁核對 420 份版面封包與原圖、文字座標和原路由。在原表中切出連續的分類與欄名，保留原始列、格、字詞及表題位置。既有驗算器仍從原字詞取值。每個截斷品位是個別方案，缺含量欄時沒有獨立乘積驗證。全庫文字另行回讀，空文字頁不推定未揭露。此步沒有為其他頁新跑 TableFormer 或 OCR。
- 重用專案別名及發行人登錄、原件版本、時間證據、原文回讀和既有選值程式。標題命中別案只產生查核路由，不能移轉原案的證據資格。短句的數量相等檢查採正式單位換算，只比較 Inferred 且兩值均指向同一聲明的已選欄位。禁止由命中、模型標籤或算術反推聲明。輸出含逐字引文，請勿提交原始輸出。
- 離線評分以封存的允許清單欄名和回應雜湊重算。任何改版均應另立比較組。既有 `page_review.capture` 只接受明確核准的請求指紋。兩條 CLI 均不發送請求。單獨欄名與欄位出現位置採不同分母。本機訓練重用 SQLite 暫存索引和既有分類器，依 SHA、專案、登錄開發商、整組欄名分組，排除與留出組特徵完全相同的訓練樣本。四組樣本差距很大，缺少獨立外部標註。研究收據保存每折樣本、預測、權重指紋及回放套件版本。

## 同版公告的多案關聯與歧義欄名

沿用上節的環境、R359 原件清冊和 R359A 封存讀值。未加新選項的 `--bundle` 仍產生原始 R359A 格式。新原件在同一命令加 `--register` 即可讀表後登錄。既有讀值用下列命令，`$READINGS` 指向私有原始讀值，`$PRIVATE` 是本次空目錄。請勿把原件、回應或含原文的輸出提交到 Git。

```bash
export PYTHONPATH=.:src:research/census_recovery
pin=040eaeaa62485ad3d0231978b9035c0ce43b114c079a19d2bb14ada56751c2d9
review=(python -B -m research.census_recovery.statement_review --readings "$READINGS" --sha256 "$pin")
# 離線產生有歧義的技術欄名清單及精確請求指紋
"${review[@]}" --workspace "$R359/a" --out "$PRIVATE/local.gz"
# 重播同一次付費回應，兩份工作區各自掛載原件及私有回應 CAS
receipt=c55a8843c0ca31285dd0381fd8d67f36f0b9d250e48e66a58c8a7974da89c8e5
for side in a b
do
  "${review[@]}" --workspace "$R359/$side" --responses "$RESPONSES/$side" \
    --nano-receipt "$receipt" --out "$PRIVATE/linked-$side.gz" || exit 1
done
cmp "$PRIVATE/linked-a.gz" "$PRIVATE/linked-b.gz" && sha256sum "$PRIVATE/linked-a.gz"
```

- 封存盤點以原有 4,581 個物件為底，再帶入各版次的 1,917 份取得收據，以及對應 URL 的已取得回應所引用的資源與瀏覽器 DOM，去重後共 6,520 個。另需提供私有回應 CAS 內的請求對照和原始回應。缺物件時重播失敗。中途快取請指定獨立的 `--cache-root`。
- `archive_projection` 在原生表格重建時自動把可定位的列送回原有讀取器。依同頁表題、最近唯一章節、礦床與母專案的同版明示關係定位。跨案須重驗發行人、收據及時間。新關聯只涵蓋指定位置，原登錄案別不變。敘述和版面位置保留在診斷層。原始路由記在 `reason`，新結果查 `registration`、`registration_issue` 和以讀值 ID 索引的 `registrations.checks`。
- 預設不呼叫 API。新批次須先查閱本地的 `columns.labels`，再以 `--responses "$CAS" --approve-nano "$APPROVED_DIGEST"` 明確核准一次請求，輸出到新檔案。只接受本機允許的技術欄名及匿名代號，每批最多 64 種。以 `--nano-receipt` 指定已存的回應即可離線重播。每筆提示限同 SHA、頁面、表格及欄位位置。欄義提示在選值之後附加，不能據以產生觀測或變更專案歸屬。

### 依空格聯合判讀表格

沿用上一節的 `linked-a.gz` 與 `linked-b.gz`、各側 R359 來源 CAS，以及獨立目錄下的私有 Nano CAS。聯合判讀的私有物件包括兩份請求本文、兩份回應與兩張收據，指紋見 [R359C 收據](../../docs/research/round_summary_r359c.json) 的 `nano.requests`。不需要金鑰即可離線重播。

```bash
export PYTHONPATH=.:src:research/census_recovery
pin=74a58dbd8ce82e57d2d0dc7f7c9180c796c9bca015637abbdbb2ae87f99eddb6
first=52bb73cc94e97ab305c00ba33246457378b74bf5ce03a4c656f3eebc5cd27f63
second=3534ca1652060e58588964ce386832f973a0ce18c6d612ec0e6ad5e2067e612f
joint=(python -B -m research.census_recovery.statement_review --joint --sha256 "$pin")
for side in a b
do
  "${joint[@]}" --readings "$PRIVATE/linked-$side.gz" --workspace "$R359/$side" \
    --responses "$JOINT_CAS/$side" --reuse-nano "$first" --nano-receipt "$second" \
    --out "$PRIVATE/joint-$side.gz" || exit 1
done
cmp "$PRIVATE/joint-a.gz" "$PRIVATE/joint-b.gz" && sha256sum "$PRIVATE/joint-a.gz"
# 相同資料或增量更新可按完整語境重用兩批判讀。新資料須換成同一候選的輸入及其 SHA。
"${joint[@]}" --readings "$PRIVATE/linked-a.gz" --workspace "$R359/a" \
  --responses "$JOINT_CAS/a" --reuse-nano "$first" --reuse-nano "$second" \
  --out "$PRIVATE/joint-next.gz"
```

- 每次指定新的輸出路徑。預設僅產生本地計畫。新批次核對 `joint.panels` 與 `joint.batch` 後，才以 `--approve-nano "$APPROVED_DIGEST"` 核准一次付費請求。每批最多 48 組。只有 `--nano-receipt` 會要求整份請求完全一致。重複指定 `--reuse-nano` 會由原請求及回應重新建立快取。舊提示僅重用本地四項檢查都符合的回答。回應衝突會中止。完整重用時 `nano_request` 為空，判讀與整批重播相同，執行紀錄不同。
- `joint.ledger` 按讀值 ID 記錄分流。限已登錄的表格及未解決的相關欄位，依同頁、同版、異版及未選定順序處理。分欄以實際量綱區別品位與含量。表題、表頭各層、欄位組合、單位、分類列、附註和目標欄共同決定快取鍵。僅傳送技術詞彙和遮罩。相同語境的原件與案別各自保有位置，禁止移用數值。
- `joint.advice` 比對涵義、單位、類別及限定條件。Nano 無法輸入數值或改寫選值。標題、列、單位或附註無法定位的證據仍受既有資料契約限制。僅有合計或扣除值時，不得拆成個別氧化物填入 Census。

## 公開引用取件與全量離線回讀

本節沿用前述 D、R、W、T、U、V 工作區及歷史提交。工作區含來源原件、取得收據與私有模型回覆，均須留在受控儲存。Git 公開收據只提供展示重建、差異與指紋，無法還原缺失的原件。

### 來源更新

新批次以相符的上版候選及其 CAS 為起點。R360 的上版為 R359。先在**空的**新工作區準備上版的 `cas`、`history.json` 與 `baseline.json`（`{"parent_round":359}`）。沿用歷次 URL 嘗試與限制紀錄。以下命令用於線上取得，實際凍結時間依取得收據決定。已完成的輪次應使用下方離線方式。

```bash
export PYTHONPATH=".:src:research/census_recovery" OMP_THREAD_LIMIT=1
python -B research/census_recovery/resume.py --fill --workspace "${NEXT:?}" --round 360 --follow-citations
```

入口只追查既有公開文件直接引用的原件。先核對發行人網域與路徑，不擴張至任意主機。重啟時復用已完成請求，封存後驗證清單及物件，不重抓失敗網址。取件線索不會授予專案歸屬，仍須在原件內定位專案、表題與局部範圍。試驗中間產品須有同案標題及實際製成的原文。精礦化驗另列材質與計量單位，核對總和捨入區間，不混入全礦品位或年產量。未成功解碼的 PDF 不得當成已讀完的空頁。

### 凍結批次與聯合判讀

`SEALED` 指完成封存的 R360 工作區。使用空白的 `REPLAY`，並在其中掛載該版經核驗的 `cas`。不要複製 `views`、`resume` 或 `current.json`。取件批次 SHA-256 為 `61298c61bb21fc47add1e292d399c95b7f946934fe8ad135fa62c64bacaff73c`。不得用重新下載的文件覆寫它。

```bash
export PYTHONPATH=".:src:research/census_recovery" OMP_THREAD_LIMIT=1
cp -a "${SEALED:?}"/{baseline.json,history.json,time-pin.json,intake} "${REPLAY:?}/"
python -B research/census_recovery/resume.py --fill --workspace "$REPLAY" --round 360 --reconstruct
python -B -m research.census_recovery.statement_review \
  --baseline "${R358:?}/a" --bundle "${R359:?}/tableformer.json.gz" \
  --sha256 15108768b0fb8660b3ecdd08ba8257abb4fd73e6dfc2a48a463e6f01c8df3b58 \
  --workspace "$REPLAY" --joint --refresh-links --cache-root "$REPLAY/views" \
  --responses "${RESPONSES:?}" \
  --reuse-nano 3534ca1652060e58588964ce386832f973a0ce18c6d612ec0e6ad5e2067e612f \
  --reuse-nano 52bb73cc94e97ab305c00ba33246457378b74bf5ce03a4c656f3eebc5cd27f63 \
  --reuse-nano 367d0c60cebc684950900d79446ca6f26cba2b89b055706767a47d1722479c2c \
  --out "$REPLAY/panels.json.gz"
sha256sum "$REPLAY/panels.json.gz"
```

核對 `current.json` 的 candidate、inputs 與 `balance.json` 的 ledger。CSV、候選 JSON、證據 JSON 應逐位元相等。試算表比對全工作表的值，忽略 ZIP 時間戳。見 [R360 收據](../../docs/research/round_summary_r360.json) 的 `engineering.sheet_fingerprints`。冷讀 D 使用完整 CAS 副本，F 在同一故障域將獨立 SHA 依檔案大小排序後分片建立全新索引，兩次都重跑 2,009 格。快取未命中次數含同一原件的不同讀取用途，不能解讀成不同 PDF 的數量。

`--refresh-links` 重新計算本版文件和專案的局部關聯、限定語及跨版重刊。相同文字只計一次重刊群，無法證明範圍、估算版次、材料與類別相符時不移用數字。`RESPONSES` 須有指定三份回覆的完整 CAS。確認重用 28 組、待處理 0 組、未發出模型請求，診斷 SHA-256 為 `e0e80688af98cb7e7bd58bf9593b35abc165e7c48c05dcdd8b656444bb16f1d9`。此步驟不寫入研究表。

<a id="estimate-links"></a>
## 查詢估算與公告的關係

只查公開收據時，在專案根目錄即可操作。輸入整份收據的 SHA，查詢前會核對檔案及各關係的證據指紋。可將 `--project` 改為 `--source` 或 `--estimate`，同時給定時取交集。

```sh
export PYTHONPATH=.:src:research/census_recovery
receipt=docs/research/round_summary_r361.json
python -B -m research.census_recovery.estimate_links --lookup "$receipt" \
  --sha256 "$(sha256sum "$receipt" | cut -d' ' -f1)" --project AU-2a3a86a4d971e9f9838d
```

重新判讀需已核對的 R360 工作區、既有 W 基準和原始 CAS，環境與本文件前段相同。R360_WORKSPACE 指向含 current.json、generations、cas 的目錄。輸出路徑須尚未存在。下例在獨立的暫存目錄重播，不修改來源或發布指標。

```sh
work=$(mktemp -d)
for name in initial resumed
do
  python -B -m research.census_recovery.estimate_links \
    --workspace "$R360_WORKSPACE" --snapshot docs/research/round_summary_r360.json \
    --cache-root "$work/pages" --resume-root "$work/checkpoints" --out "$work/$name.gz" || exit 1
done
cmp "$work/initial.gz" "$work/resumed.gz"
sha256sum "$work/initial.gz"
```

同版環境的 gzip SHA-256 為 `71f30f2109da38b64411df584be22c77e8bb06ab1d6acaba7bd56e7d69268342`。跨壓縮器版本比較解壓後的 JSON 與收據 `evidence`。移除 `--resume-root` 可重做全部相關判讀。日期及封面按文件 SHA、讀取器和規則重用，局部案名按案別、截日、別名、原件檢查點和歷史路由重用。候選配對與原報重算每次重新核對。調整語義規則須更版 RULE。

`retrieval only` 僅供尋找原報，`archived citation` 僅證明既有引用及其原文。`restatement` 另有核准的原表重算。任何一類都不能由該索引寫入選值。`cohort` 記錄每一案的參照頁及失敗原因，`target_review` 記錄查過的配對和排除的鄰句日期。暫存 SQLite 在查詢結束時關閉。

<a id="document-check"></a>
## Stage 0 文件理解對照

題目與正解分別在 [questions](../../tests/fixtures/document_questions_v1.json) 和 [answers](../../tests/fixtures/document_answers_v1.json)。作答只讀取題目與原件工作區。正解依據可查每題的 reference，部分來自獨立原件標註，另有版面字框與三個隱去表頭的負控制。比較發行人與文件分區，曾參與除錯的文件不可作獨立留出。

只重算成績時可直接使用封存作答，不需下載原件。兩份結果分別與收據 stage0.before.grade、stage0.after.grade 相同。

```sh
export PYTHONPATH=.:src:research/census_recovery
work=$(mktemp -d)
receipt=docs/research/round_summary_r361.json
for side in before after
do
  python -B -m research.census_recovery.document_benchmark --score "$receipt" \
    --side "$side" --out "$work/$side.json" || exit 1
done
```

重新作答需原件工作區。於儲存庫根目錄執行，W 沿用上方設定。兩次使用相同作答介面與題庫，基準版讀取未修改的主線模組。受評程式須能計算所有 SHA。若缺件，當題保持空答案並計入分母。

```sh
mkdir "$work/base"
git archive 77f551943facdcb0accc2d87c8aea64f1271704b src research/census_recovery | tar -x -C "$work/base"
for tree in "$work/base" "$PWD"
do
  PYTHONPATH="$tree/src:$tree:$tree/research/census_recovery" python -B \
    research/census_recovery/document_benchmark.py --workspace "$R360_WORKSPACE" \
    --out "$work/$(basename "$tree")-answers.json" || exit 1
done
```

以 `--score <作答檔> --out <新評分檔>` 逐份評分，不加 `--side`。每題以正解欄目計分，數值全對要求原始數字字串、單位及列欄定位相同。未作答保留在分母，明確證據不足要和正解相符才得分。關係正類是引用同一原始估算，不能據此移植數值。科學用途題限定主表採納一個無衝突的分類、直接報告的正式含量及封存的 R1 直報政策標記，分開計分。未使用本輪判讀修改封存選值。

<a id="physical-replay"></a>
### 回讀固定版本與無位置提示的評測

R362 使用 R360 工作區的唯讀候選、獨立的公開原件 CAS 和[逐題收據](../../docs/research/round_summary_r362.json)。只評分時不需要 PDF，從儲存庫根目錄執行下列命令。

```sh
export PYTHONPATH="$PWD:$PWD/src:$PWD/research/census_recovery"
export result=docs/research/round_summary_r362.json
export work="$(mktemp -d)"
bench=research.census_recovery.document_benchmark
for side in before after
do
  python -B -m "$bench" --score "$result" --side "$side" --out "$work/$side.grade" || exit 1
done
python -B - <<'PY'
import hashlib, json, os, pathlib
root = pathlib.Path(os.environ["work"])
r = json.loads(pathlib.Path(os.environ["result"]).read_bytes())
for name in ("before", "after"):
    assert hashlib.sha256((root / (name+".grade")).read_bytes()).hexdigest() == r["stage0"][name]["grade_sha256"]
for part in ("development", "holdout", "boundary"):
    (root / (part+".sources")).write_text(json.dumps(r["scan"][part]["sources"]))
PY
```

重新作答需要 `W` 與前文相同、`R360_WORKSPACE` 指向含 `current.json` 的封存工作區、`REFERENCE_CAS` 指向另存的 `supplement/cas`。三份 PDF 在 `objects/<sha256>`。原始收據載於 `source_refresh.pinned`，在空白評測目錄以 `ContentStore.register_capture(item["receipt"])` 登錄，返回值須等於 `item["receipt_sha256"]`。只可使用相同 SHA 的原件重建，下載網址見 `receipt.requested_url`。取得時間只證明公開上界，不得倒填成公告日。不同 SHA、未登錄或超過截日不採用。未使用補件時移除 `--supplement` 與參數，三題仍保留在分母中。

```sh
python -B -m "$bench" --workspace "$R360_WORKSPACE" --supplement "$REFERENCE_CAS" --out "$work/answers"
python -B -m "$bench" --score "$work/answers" --out "$work/answers.grade"
cmp "$work/after.grade" "$work/answers.grade"
for part in development holdout boundary
do
  for method in before after
  do
    set --
    if [ "$method" = before ]; then set -- --native-only; fi
    out="$work/$part-$method"
    python -B -m "$bench" --workspace "$R360_WORKSPACE" --sources "$work/$part.sources" --out "$out" "$@" || exit 1
    set -- --geometry-key "tests/fixtures/geometry_${part}_v1.json"
    if [ "$part" = boundary ]; then set -- --boundary-key tests/fixtures/table_continuations_v1.json; fi
    python -B -m "$bench" --score "$out" "$@" --out "$out.grade" || exit 1
  done
done
python -B -m research.census_recovery.estimate_links --workspace "$R360_WORKSPACE" \
  --snapshot docs/research/round_summary_r360.json --cache-root "$work/views" --out "$work/links.gz"
```

比對 `scan.<part>.<method>.output_sha256`、`scan.<part>.<method>.grade`、`evidence_sha256`。固定題庫的 `stage0.with_sources_only` 是加入唯讀補件介面、尚未調整讀值器時保存的答案。分組統計由目前評分器重算，過去版本的欄義分組分母曾雙計。原版收據維持不動。

**取樣範圍**　從 64,790 頁文字層找出 539 個同頁出現資源、化學詞及分類數字的頁面。新分組以發行人隔離，排除固定題庫、48 案所屬發行人、跨版重刊及已用於關聯診斷的 SHA。用 PyMuPDF 1.26.6 取得分類詞與同列至少兩個數字的字框，列中心差至多 2 pt。上方 4 至 96 pt 內須只有一個中心相差不超過 10 pt 的單位。質量取首欄，品位須有同欄 TREO。按頁文字及字框去重，再以分類、原報字串及必要時整列數字順序匹配 Poppler 的唯一位置。開發組 94 處排除 25 處多解，留出組 72 處排除 4 處多解與 2 處無匹配。正解不供搜尋器讀取。此評測只量測能獨立對位的印刷數字和單位，未標註輸出不能當作負例。對多欄分母、材料或名下估算的研究資格仍由原有規則驗證。

跨頁控制用另一個 PDF 文字引擎核對相鄰頁的印刷表號及延續詞，記錄兩頁行號。前版只有表格欄序與單位能繼承時才輸出延續，新版額外記錄有明文依據的結構關係。40 個正例涵蓋一般技術表格，16 個反例包含別張表的註釋。此處不以判對續表來證明任何跨頁數值或日期已可採納。

<a id="unit-replay"></a>
## 重播同頁數字與單位核對

從儲存庫根目錄使用版本化的 [R363 收據](../../docs/research/round_summary_r363.json)。`R360_WORKSPACE` 指向原工作區。下列命令把 SHA 清單與正解分開，搜尋整份文件後才讀標註。需要 Poppler 與 PyMuPDF。

```sh
set -eu
export PYTHONPATH="$PWD:$PWD/src:$PWD/research/census_recovery"
export work="$(mktemp -d)" result=docs/research/round_summary_r363.json
bench=research.census_recovery.document_benchmark
python -B - <<'PY'
import json, os, pathlib
r = json.loads(pathlib.Path(os.environ['result']).read_bytes())
for part in ('development','holdout','unseen','general','boundary'):
    (pathlib.Path(os.environ['work'])/part).write_text(json.dumps(r['scan'][part]['sources']))
PY
for part in development holdout unseen general boundary
do
  python -B -m "$bench" --workspace "$R360_WORKSPACE" --sources "$work/$part" --out "$work/$part.json"
  if [ "$part" = boundary ]; then
    python -B -m "$bench" --score "$work/$part.json" --boundary-key tests/fixtures/table_continuations_v1.json --out "$work/$part.grade"
  else
    python -B -m "$bench" --score "$work/$part.json" --geometry-key "tests/fixtures/geometry_${part}_v1.json" --out "$work/$part.grade"
  fi
done
python -B -m "$bench" --workspace "$R360_WORKSPACE" --audit-readings "$work/holdout.json" --out "$work/visual.json"
python -B -m research.census_recovery.estimate_links --workspace "$R360_WORKSPACE" --cache-root "$R360_WORKSPACE/views" --snapshot docs/research/round_summary_r360.json --out "$work/search.gz"
python -B - <<'PY'
import json, os, hashlib, pathlib
r = json.loads(pathlib.Path(os.environ['result']).read_bytes())
w = pathlib.Path(os.environ['work'])
for part in ('development','holdout','unseen','general','boundary'):
    expected = r['scan'][part]['after']
    assert json.loads((w/(part+'.grade')).read_bytes()) == expected['grade']
    assert hashlib.sha256((w/(part+'.json')).read_bytes()).hexdigest() == expected['output_sha256']
assert hashlib.sha256((w/'search.gz').read_bytes()).hexdigest() == r['evidence_sha256']
assert hashlib.sha256((w/'visual.json').read_bytes()).hexdigest() == r['visual']['holdout-after']['sha256']
PY
```

首次盲測使用 `58db44f`，基準為 `b252fed`。要比較舊輸出時保留本輪的 SHA 清單與標註檔，分別簽出對應讀取器，將位置結果送回本輪的評分器與第二讀取器。120 題請沿用前節補件與評分方式，改用 R363 收據。原報逐版核對可將 `evidence.target_review.inventory` 按 SHA 去重，將各文件的 `pages` 與 `physical_units` 依 `discover` 格式轉為 `pages` 與 `values`，供 `--audit-readings` 重讀。

位置只表示看見一個印刷數字及量綱。內含倍率的表頭保留 `printed_header`，不得把百萬噸按噸採納。核對器另以 PDF 點座標、分類文字、整列數字序列與原字串的列內次序定位，遇到不同表頭、重複或對不上的位置會保留原因。相同數字與文件日期不授予專案、估算版本或科學用途。

<a id="recovery-audit"></a>
## R364　缺格原件重查

從根目錄使用同一套研究環境。公開差異檔重播只需要 R360 的候選檔。使用新目錄，避免覆寫。

```bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=".:src:research/census_recovery${PYTHONPATH:+:$PYTHONPATH}"
work=$(mktemp -d)
python -B research/census_recovery/materialize.py "$PARENT_R360" \
  docs/research/census_evidence_r364.json.gz "$work/rebuilt.json.gz"
```

完整驗證另需 R360 工作區、當輪原件、既有歷史資料掛載與兩份補件路由。沿用 R360 的 D、R、W、T、U、V。補件目錄含 public 和 publisher，分別保存原始 routes.json、限制、版本與取得 CAS。僅用以重播索引回應，不將補件加入凍結母體。需要原生 Poppler、PyMuPDF、Tesseract 英文資料、既有地理及擷取依賴。截日、清冊和判讀規則固定，不連網。

```bash
export OMP_THREAD_LIMIT=1
d=docs/research
ref="$d/round_summary_r363.json"
routing="$d/census_routing_r360.json.gz"
commit=$(python -c "import json; print(json.load(open('$d/round_summary_r364.json'))['code_commit'])")
python -B -m research.census_recovery.cue_review "$R360_WORKSPACE" "$routing" "$work/pages.gz"
python -B -m research.census_recovery.recovery_audit --workspace "$R360_WORKSPACE" \
  --reference "$ref" --routing "$routing" --pages "$work/pages.gz" \
  --formal "$d/census_display_formal_lineage_v1.csv" --supplement "$R364_SUPPLEMENT" \
  --cache "$work/cache" --out "$work/output" --code "$commit" --tag r364
cmp "$work/output/audit.json.gz" "$d/census_gap_audit_r364.json.gz"
cmp "$work/output/census_evidence_r364.json.gz" "$d/census_evidence_r364.json.gz"
```

按 project_id 和 column_id 連結 audit.cells 與 evidence.additions。checked 記實際查過的頁面，all 表示數字原本是命中數，故回查全件。best_cue 是定位線索，正式用途須核對原件、日期、聲明、分母與正式鍵。原件版本在 versions，估算調查在 history.cases，實際依賴在 dependencies.rows，遮值回測在 masked。停止條件不能用回歸對照替代。
