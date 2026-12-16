# 研究資料庫操作手冊

## R370　原件錨點評分與候選排序

用 [R370 收據](../research/round_summary_r370.json) 中的 `code_commit` 執行下節的三種模式，並在獨立輸出目錄以 R369 程式與提交指紋重播基準。D1、原始問題、選值與研究規則沿用原版。比對採用 [固定協定](../../tests/fixtures/evidence_review_v1.json)，所有檔案限於私人工作區。舊版排名、原件覆核紀錄與新排名均不得作為查詢特徵。

完成下節的前後版選值後，用以下指令取代單次 blind 指令。`R369_SCORES` 是 R369 保存的 blind-final.json，`RAW_CONTROL` 是本輪私有核對包的 r369-full.json.gz，`ORACLE` 是同一包的 holdout.json.gz。原始長序列由 8620ada 的獨立程式讀取，在資源格套用最後的五筆切片前保存全部候選，D1 維持原序。使用 UTF-8、排序鍵與 JSON 預設分隔符號。工具核對原始長序列、重新截斷後的 R369 排名、舊分數和獨立原件覆核的 SHA-256。缺少原件或定位時保留母體和原因，禁止以其他列代替。

```sh
python -m tools.verify_evidence_retrieval blind --audit "$ORIGINAL_DB" "$EVENT_INDEX" "$CAS" \
  "$R368_DB" "$WORK/combined/research.sqlite" "$WORK/shadow" "$prev" "$new"
python -m tools.verify_evidence_retrieval compare "$R368_DB" "$CAS" "$R369_SCORES" \
  "$RAW_CONTROL" "$WORK/shadow/trace.json.gz" "$ORACLE" "$WORK/paired.json.gz" "$prev"
```

評分前先落盤排名。表格核對原件的完整列、欄座標、單位和表題，段落核對原文區塊及數值起點，事件核對原文區塊、完整引文、階段和日期。原序與新序在相同十頁取值，`raw_rank` 是相同角色的讀取序位，`compatible_rank` 是相容性及去重後的序位，`returned_rank` 限前五。D1 單獨統計。配對檔的 `labelled` 指 R369 有參考，`supplemental` 只作另表覆核。未送驗推薦不得取得正式採納分。

## R369　日期裁決與盲測重播

以 [R369 收據](../research/round_summary_r369.json) 的 `code_commit` 執行。R368 的同版原報優先規則、SQLite v6、截日和研究方法不變。對同一階段的不同日期，年精度可以與該年某月相容，但不能消除兩個月的衝突。兩份研究若能從發行人專項原報的完成聲明、明文承接關係和指回前次公告的有日期註腳確認為不同研究，保留兩次事件和證明。修訂用字本身無裁決力。未解的異議留在審查紀錄。

在私人目錄準備以下輸入。用下節的指令建立索引，`ORIGINAL_DB` 為 R367 唯讀研究庫，`R368_DB` 是已核對指紋的 R368 合併模式研究庫。每次輸出使用新目錄。下面的 Python 稽核掛鉤只測試 D1 定位檔隔離。

```sh
umask 077
export PYTHONPATH=.:src OMP_THREAD_LIMIT=1
for mode in fixed auto combined; do
  python - --database "$ORIGINAL_DB" --cas "$CAS" --manifest "$SOURCE_MANIFEST" \
    --code-commit "$PROGRAM_COMMIT" --index "$EVENT_INDEX" --mode "$mode" \
    --out "$WORK/$mode" --repeat <<'PY'
import runpy, sys
def deny(event, args):
    if event == 'open' and str(args[0]).endswith(('development_milestone_bindings_v16.json','milestone_locators_v1.json')):
        raise RuntimeError('D1 locator access forbidden')
if sys.argv[sys.argv.index('--mode')+1]=='auto':
    sys.addaudithook(deny)
sys.path.insert(0,'tools')
runpy.run_path('tools/verify_study_admission.py',run_name='__main__')
PY
done
```

在合併提交 `de1fe97` 的獨立工作樹以 R368 的 `code_commit` 執行同一流程，前一版結果以 `BEFORE` 指向。這個提交與 R368 科學程式碼相同。請勿在既有資料庫上重發。

```sh
for mode in fixed auto combined; do
  python tools/compare_study_events.py "$BEFORE/$mode" "$WORK/$mode" "$WORK/$mode-delta.json"
done
prev=$(python -c 'import json; print(json.load(open("docs/research/round_summary_r368.json"))["admission"]["release"])')
new=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["release"])' "$WORK/combined/admission.json")
python -m tools.verify_evidence_retrieval blind "$ORIGINAL_DB" "$EVENT_INDEX" "$CAS" \
  "$R368_DB" "$WORK/combined/research.sqlite" "$WORK/blind" "$prev" "$new"
```

盲測按 [固定問題](../../tests/fixtures/issuer_questions_v1.json) 查全庫，先寫排名，才讀兩個版本的選值。發行人、專案和報告家族按連通群組隔離，無訓練。文件、頁面和有欄義的原文候選分開排序。列須符合原文，格另核對量別、數字與單位，事件則核對階段與完成日期。完整引文須涵蓋整個參考錨點。選值命中還要求該證據在新版本獨立通過 Store，選值身分與原始證據保持一致。表格檢索限各方法前十頁，無適用候選計棄答。未標註問題不當作反例。結果只供評測，禁止將命中計為新採納。原候選池的題目與分母另行保留。

## R368　自主查找與開發階段資格

研究庫和原件維持唯讀。請在有權限的私人工作目錄建立獨立輸出。原始 R367 研究庫、取得清冊、CAS 和程式提交必須與收據對應。以專案登錄的身分發問，無須提供原件、頁碼、引文或答案。下方的 `$EVENT_INDEX` 指向可刪除重建的私人索引，請勿放入網站或版本庫。

```sh
export PYTHONPATH=src
python -m au_ree_v3 research index --database "$ORIGINAL_DB" --cas "$CAS" \
  --index "$EVENT_INDEX" --workers 3 --ocr-model "$ENG_TRAINEDDATA"
python -m au_ree_v3 research find --database "$ORIGINAL_DB" --index "$EVENT_INDEX" \
  "$PROJECT_ID" 'DFS 何時完成' --limit 10
python tools/verify_study_admission.py --database "$ORIGINAL_DB" --cas "$CAS" \
  --manifest "$SOURCE_MANIFEST" --code-commit "$PROGRAM_COMMIT" --index "$EVENT_INDEX" \
  --mode combined --out "$PRIVATE_RUN" --repeat
```

- 日常研究請明示 `--mode combined`，同時重驗已知原件及自主發現事件。單獨測試自動發現用 `--mode auto`。兩種模式使用相同的開發事件契約與原報優先政策。舊指令預設的 `fixed` 專供歷史定位重播。三者各用一個空白輸出目錄。自動模式停用兩份 D1 定位檔，資源與組成仍依已核准的研究清冊重驗。
- 第一次索引須讀取全庫。後續比對 SHA、頁數和解析器版本。對無原生文字的頁面使用已核准的 OCR 模型，重新執行時比對模型 SHA 及引擎版本。檔案或版本異動後先更新索引。若索引損壞，移開該快取後重建。索引只提供搜尋，沒有選值權限。
- 搜尋接受 `D1`、`DFS`、`estimate`、`date`、`cutoff`、`species`、`NdPr`、`DyTb`、`scope`、`version` 等問題。版面、引文、頁碼和來源雜湊可在私人輸出中檢查。頁級相關度與 OCR 文字僅作線索。D1 選值另以完整事件搜尋重讀原件，檢查取得證明、主詞、完成動詞、日期精度、發行人與專案範圍，不受查詢回傳筆數限制。
- 同一研究由專項原報與總整型年報記載時，按[研究者決定](../../config/study_event_policy_v2.json)查證年報引用的題名、發行人、公布日與範圍。保留異議原句和月份。更正公告、不同研究版本、競爭原報或範圍不明留待核對。完成日期、公告日期、資源有效日期各自保存。只有年份或月份時保留原精度。
- `event_review` 按版本追蹤所有線索與排除原因。`research diagnose` 中的 `statement_evidence` 屬同頁、同表、同分類的候選脈絡。它不改寫原始觀測，亦不給予跨版引用、推導或正式選值資格。以該次 `release_id` 核對選值，勿加總歷代紀錄。
- 既有幾何評測輸出可執行 `python tools/verify_evidence_retrieval.py "$ORIGINAL_DB" "$REPLAY_DIR" general holdout unseen development`。各組需要私有的 `<組別>-replay.json`。此評測量的是弱查詢在固定文件池的欄位排名。完整庫的事件發現、表格已知位置回歸和獨立留出應分別報告。

## 第六版的現行採納

先保留唯讀原庫及其雜湊。使用與研究版綁定的清冊、CAS、凍結基準和同一版程式碼。在私人工作目錄執行下列命令。輸入必須是已完成基準遷移的研究庫，輸出目錄必須尚未存在。

```sh
PYTHONPATH=src python tools/verify_study_admission.py \
  --database "$ORIGINAL_DB" --cas "$CAS" --manifest "$SOURCE_MANIFEST" \
  --code-commit "$PROGRAM_COMMIT" --out "$PRIVATE_RUN" --repeat --train
```

工具複製資料庫後升級。保留不同讀取器的歷史，將相同的時間證明及原件內容視為同一份排程輸入。重新讀取原件及發行人事件，執行 Store 驗證、選值、核准推導、九項準則與各模型。重複發行和撤回測試使用獨立副本。由操作者在工作目錄外固定 admission.json 的 SHA-256。下次開啟時使用已固定的值。

```sh
export PYTHONPATH=src
python -m au_ree_v3 research build --database "$PRIVATE_RUN/research.sqlite" \
  --release-id "$RELEASE_ID" --admission-receipt "$PRIVATE_RUN/admission.json" \
  --receipt-sha256 "$PINNED_RECEIPT_SHA"
python -m au_ree_v3 research diagnose --database "$PRIVATE_RUN/research.sqlite" > "$PRIVATE_RUN/review.json"
```

直接執行 `research admit --database "$DB_COPY" --cas "$CAS" --manifest "$SOURCE_MANIFEST" --code-commit "$PROGRAM_COMMIT"` 可在指定工作副本建立內部版本。收據輸出至標準輸出。撤回需帶入 `--withdraw` 及原始觀測 ID，建立不同版本。未指定 release ID 的 build 會切回歷史決策矩陣。缺少該版的外部時間證明時不得據此重發。網站須在選定研究版本後才重建。禁止公開資料庫、內部原文或預覽。

研究用途分層記錄於 diagnosis.json。ledger 按事實 ID 對帳，funnel 逐關列明適用母體，cells 是專案與準則資格，combinations 記錄各種交集、共同輸入與排名範圍。needs 以專案、物理量和估算脈絡去重。一種缺件可能涉及多個指標，也可能只足以啟動驗證。凍結正式資料、重新選用的輸入及推導結果可能描述同一物理量，不得直接相加。

## 使用邊界

由同一個 `Store` 管理一個研究檔案。CAS 保存不可變的原件與取得收據，路徑以 CAS 根目錄為基準。SQLite 6 版結構保存版本、錨點、事件、觀測、准入、血緣及研究結果。既有正式契約仍由 Store 驗證。研究者決定與固定公式規則是版本化設定。網站、特徵及報表均可重建。請在儲存庫根目錄執行下列命令。

正式發布仍需原有授權和全部發布條件。此處產生的 SQLite 與網站供私人研究，可能含授權受限資訊。請勿提交資料庫、原件、密鑰、私人快照或將其複製到 Pages。

## 一次性重建

需要本地受控的 R364 候選、CAS 與原始來源清冊。從 [R364 收據](../research/round_summary_r364.json) 取得預期指紋。環境變數 `ROOT` 指向含 `cas/objects` 的輸入工作區，`BOARD` 為候選 gzip，`MANIFEST` 為歷史正式來源清冊，`WORK` 為全新私有目錄。設定腳本與測試使用 Python 3.12、Poppler 與 SQLite JSON 函式。

```bash
export PYTHONPATH=.:src
umask 077
mkdir -p "$WORK"
OBS="$ROOT/cas/objects/7cd34c09d5758858c95db08a4ac1c897ce641b413791d8499e7009be7b849a79"
DB="$WORK/research.sqlite"
inputs=(--board "$BOARD" --manifest "$MANIFEST" --observations "$OBS"
        --sources "$ROOT" --formal docs/research/census_display_formal_lineage_v1.csv
        --links docs/research/round_summary_r363.json)
python -B -m au_ree_v3 research migrate --database "$DB" "${inputs[@]}"
python -B -m au_ree_v3 research build --database "$DB" --cas "$ROOT/cas"
python -B -m au_ree_v3 research check --database "$DB"
```

清冊 SHA-256 為 `e6549796e74b1b9955d5d89555551f391264c87b46dc67f435f61ef05c7b9d9f`。遷移會核對每份 PDF 和取得收據、重新擷取正式原件、驗證 153 條關係、還原原始候選內容後逐位比對。建立結構和批次匯入各有交易。任一資料衝突即回滾該批次，修正輸入後可原樣重跑。舊資料庫須先使用 SQLite 備份 API 保存原始版本。Store 在開啟時自動升版，拒絕異質檔案、未支援版本和同名異構資料表。

## 固定比較與 4 → 5 升級

保留關閉且完成 WAL checkpoint 的舊版資料庫，`REF` 指向這份唯讀副本。工作資料庫用 SQLite backup 複製，或完成上面的一次性匯入。兩者的歷史特徵版本數可不同。不要將原版當作工作檔。交易失敗會回滾，若須整體還原，請重新從唯讀備份建立新的工作檔。參照指紋不符、缺筆或變更原有事實會中止建置。以真實 R365 檔案執行時加入以下參數。

```bash
reference=(--reference "$REF" --reference-sha256 6062d9c0798b8ab3625fc9d5ad863a5ee3c580d2be0b4e97c999207748e07145)
python -m au_ree_v3 research build --database "$WORK/research.sqlite" --cas "$ROOT/cas" "${reference[@]}"
python -m au_ree_v3 research coverage --database "$WORK/research.sqlite" --cohort fixed --model R1 S1
python -m au_ree_v3 research coverage --database "$WORK/research.sqlite" --dimension comparability --label R1
```

`fixed`、`additional`、`all` 分別取固定、新增或全部專案。未釘選時，固定母體為空且比率為 null。歷史觀測由 ID 與全列雜湊核對。歷史指標先按當前量別重驗，`previous` 只計歷史路由與物理意義相符的成員。`numerator` 包含相容量別的候選和實驗結果，`complete` 另要求必要語境，正式資格另查決策矩陣。分子以專案及指標去重。語義與來源按事實 ID 計。推導按現有可執行的估算脈絡與公式計，缺件明細查 `flow_applicability.missing`。舊執行數只計在當前配對下已有全部結果的組合。截日以 `as_of` 保存，執行時間在收據，避免實時時鐘改寫重播指紋。

```sql
SELECT project_id, indicator, state, required, available, evidence, downstream
FROM goal_status WHERE previous_task IS NOT NULL ORDER BY priority, project_id;
SELECT kind, unit, complete, reason, count(*) FROM fact_semantic GROUP BY 1,2,3,4;
SELECT formula_id, reason, sum(eligible) FROM flow_applicability GROUP BY 1,2;
SELECT project_id, code, state, reason FROM decision_matrix WHERE state <> 'COMPARABLE';
```

指標重算只取當前輸入的有效推導。每個實驗值由 `flow_input` 反查原始事實，保留精度區間及來源版本。僅限雙方均有來源定位、估算相同且核准特定用途的重述關係才可跨文件代入。名稱或引用關聯皆不授予合併資格。

## 日常操作

```bash
python -B -m au_ree_v3 research --help
# 全新研究可由 init 開始，無須執行 migrate
python -B -m au_ree_v3 research init --database "$DB"
python -B -m au_ree_v3 research project --database "$DB" "$PROJECT_ID" "$NAME"
python -B -m au_ree_v3 research ingest --database "$DB" --cas "$ROOT/cas" \
  --project-id "$PROJECT_ID" --sha256 "$SHA" --cutoff 2026-12-15
python -B -m au_ree_v3 research build --database "$DB"
python -B -m au_ree_v3 research work --database "$DB" native-v1 study-v1
python -B -m au_ree_v3 research query --database "$DB" history "$PROJECT_ID"
python -B -m au_ree_v3 research query --database "$DB" evidence "$OBSERVATION_ID"
python -B -m au_ree_v3 research derive --database "$DB" contained_treo "$ORE_ID" "$GRADE_ID"
python -B -m au_ree_v3 research build --database "$DB"
python -B -m au_ree_v3 research site --database "$DB" --out "$WORK/private-preview"
```

僅在原件具有版本證據時提供 `--published-at` 和 `--acquired-at`。可限制物理頁 `--pages 2 3` 或加 `--ocr-model` 指向固定的 traineddata。CSV 使用 `--dataset csv`，可包含尚無研究指標的任意標頭及括號單位。政府 WFS 使用 `--dataset VIC_MINSITE` 或 `NSW_METINDEX` 並提供 `--identity`。新讀取器以 `document_intake.Reading` 表達值與定位，依 SHA 核驗後在同一交易寫入。僅路由命中時保留文件主體，不計入專案指標、空間位置或訓練。

建置會按目前內容重建查詢用的指標、分群、特徵與矩陣。指定 `--cas` 會重讀同版表頭、原報分類列、六案礦砂與成分、複查來源 SHA。日常重建可使用庫內既有證據。無 `--release-id` 時，有已遷移快照的資料庫重現凍結研究，空庫不產生排名。新研究請明確傳入 `--release-id` 及已在同一 Store 按原有科學規則核准的 ResearchRelease。候選、衝突、模型、實驗計算均沒有選值資格。凍結數字重現也不授予新版本資格。

## 查詢與維護

| research query 操作 | 輸入識別碼 | 用途 |
|---|---|---|
| history、eligibility | 專案 | 歷史估算與證據，或準則、排除原因、可參與的模型 |
| deposit | 礦床節點 | 該礦床原始觀測 |
| evidence、upstream、downstream | 觀測 | 原件及位置、遞迴上游、相依指標與準則 |
| projects | SHA-256 | 受文件影響的專案，含搜尋路由 |
| versions | 估算、聲明或 SHA | 引用、重述、更新及驗證資格 |
| conflicts | 專案、節點或 SHA | 衝突與證據 |
| missing | 專案、指標或任務 | 同一脈絡下仍缺少的物理量 |

使用 `graph_node` 查詢實體識別碼。`observation_evidence`、`relationship_proof`、`research_results`、`project_group`、`spatial_observation` 是同庫檢視或重建資料表。關係須經過用途核驗。不得僅憑引用或名稱把估算合併。按 `formula_version.requirements` 輸入有錨點、聲明、分類、範圍、材料、單位、化學基準的觀測。檢查 `flow_input` 與 `flow_result` 的精度區間。以新觀測 ID 保存修訂，再由 `downstream` 確認需重新驗算的歷史輸出。實驗計算採顯式輸入，禁止從多筆候選自選一組。

`indicators.ready(db, method, rule)` 依工程缺口、可計算性及可解鎖指標列出工作。執行器在交易內呼叫 `indicators.attempt(db, task, fingerprint, method, rule, milliseconds, outcome)`。無新證據、方法或規則就停止重試，歷史嘗試保留。研究者可透過 `research_features.fit_shadow(db, set_id)` 以現有特徵組建立可追溯的模型及隔離預測。不得將推論當成科學輸入。

## 重播與驗收

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -B tools/verify_sqlite_study.py "${inputs[@]}" "${reference[@]}" --out "$WORK/a" --train
python -B tools/verify_sqlite_study.py "${inputs[@]}" "${reference[@]}" --out "$WORK/b" --train --repeat
python -B - "$WORK" <<'PY'
from pathlib import Path
import sys, json
a,b = [json.loads((Path(sys.argv[1])/p/'native.json').read_bytes()) for p in ('a','b')]
assert all(a[k] == b[k] for k in a if k not in {'elapsed','peak_kib'})
print(a['resume'])
PY
node web/tests/explorer.mjs "$WORK/a/site"
```

`--train` 使用 scikit-learn。瀏覽器測試需依 [Web 說明](../../web/README.md) 配置 Playwright 與 Chromium。檢查 `transfer.json`、`native.json`。輸入快照不可寫入正式發布指標。相容入口 `python -m au_ree_v3 legacy --help` 僅供原設定與凍結結果重播。已簽署的舊公式收據繼續由原驗證器核驗。參閱[逐檔處置](sqlite_retirement.md)。

新輪次依治理規範保存 `round-summary-v1`，研究契約標示 `research_contract = sqlite-study-v1`。CI 以資料表指紋、兩次獨立重播、十種圖譜查詢、研究資格、指標及模型分組對帳、快照身分與七道驗收記錄核對。R365 保留的舊資料格統計僅供歷史對照。先前輪次與指定的舊補值重播繼續走原驗收契約。

## 文件語意複核

`research review` 以唯讀方式查詢 SQLite，從 CAS 按 SHA-256 驗證 PDF。使用現有的 resource-tables 選用依賴，按實體頁、文字區塊及句子列出候選，保留頁碼和座標。每批 1 至 64 段，以 offset 分頁。超過 1,500 字元的段落另列，無原生文字的頁面需要另行 OCR。範例使用本機已登錄的公開原件。

```sh
python -m au_ree_v3 research review --database "$DB" --cas "$CAS" --sha256 "$SHA" --focus events --limit 32
```

可以重複傳入 `--sha256`，也可以用 `--focus quantities` 分辨截止品位、礦量、含量等物理量。預設離線。先審查各段原文及對外處理權限。僅限已授權公開內容，使用 `--approve "$REQUEST_SHA"` 才會把該批原文和匿名序號傳至 OpenAI，可能計費。沿用 httpx 選用依賴，使用 AU_REE 或 OPENAI_API_KEY。以相同參數及 `--receipt "$RECEIPT_SHA"` 從私有 CAS 重播。不要把私有請求、回覆、原件或金鑰加入 Git。

事件及日期使用同一份里程碑契約。保留本機結果、模型建議及分歧；candidate 僅表示兩邊對事件、日期與動作一致。模型無權寫入正式值。新版採納依 issuer-dated-event-v2 重核原件、發布日和範圍，跨文件衝突仍須解決。R367 的凍結重播請使用其原始提交。

### 驗證範圍

`python -B tools/verify_semantic_review.py --cas "$CAS"` 以專用的私有測試原件及回覆收據重播。測試定位只用來核對原文，沒有提供給模型。61 個真實例句來自 35 份 PDF，33 個合成事件和 10 個合成物理量分開計分。只計階段及日期全對或正確棄答。題目由工程人員挑選和標註，無獨立雙人複核。

| 事件題組 | R367 | 本機修正 | Nano 階段及日期 | 雙方一致且動作正確 |
|---|---:|---:|---:|---:|
| 合成回歸 | 22/33 | 33/33 | 29/33 | 33/33 |
| 原文回歸 | 17/21 | 21/21 | 21/21 | 21/21 |
| 原留出，除錯後重測 | 18/20 | 20/20 | 13/20 | 17/20 |
| 額外抽查，部分文件重疊 | 16/20 | 16/20 | 18/20 | 14/20 |

Nano 合成物理量為 10/10。最初 20 題留出資料的本機及 Nano 成績為 17/20、14/20。日期編號的試驗在這組為 12/20，已排除。雙方一致條件會漏掉部分正確線索，僅用於複核。以上為句子級評測，無法推論全庫召回率、正式資格或 MCDA 增量。
