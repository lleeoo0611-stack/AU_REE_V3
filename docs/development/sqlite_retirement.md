# R365 SQLite 研究入口與 Census 相依清冊

本次盤點以 R364 合併提交 `3282df87bcf291d6b4ac96a13b421137f903355d` 為準，Git tree 是
`883537c4a81511ce9404b9a5a1ad38fb66d6401e`。重現當時結果時，請使用當時的程式與啟動參數。不要用新版的選值或公式修改歷史結果。

[逐檔相依與處置清冊](sqlite_retirement_inventory.csv.gz) 包含基準的 **2,433 個追蹤路徑**，每個路徑一列。已再次從 Git 物件庫逐檔比對路徑、blob ID、原始位元組 SHA-256，並沿每條間接路徑驗證到最終命中檔案。2,433 列均一致。新增程式與修改內容另以本輪 Git 差異為準。

## 如何解讀數字

| 基準區域 | 路徑或內容直接命中 | 間接參照 | 未找到靜態路徑 | 合計 |
|---|---:|---:|---:|---:|
| src | 160 | 57 | 23 | 240 |
| research | 121 | 0 | 0 | 121 |
| config | 145 | 1 | 90 | 236 |
| tools | 54 | 19 | 1 | 74 |
| tests | 156 | 67 | 43 | 266 |
| web | 17 | 0 | 2 | 19 |
| docs | 1,405 | 4 | 48 | 1,457 |
| archive | 4 | 2 | 2 | 8 |
| .github | 3 | 3 | 0 | 6 |
| 根目錄檔案 | 3 | 1 | 2 | 6 |
| **全部** | **2,068** | **154** | **211** | **2,433** |

程式修改前的純文字盤點命中 1,602 個檔案。完整掃描另外找到 457 個 Gzip、5 個 JSONL、3 個 XLSX 及一個 Git 屬性檔，共增加 466 個命中。全部直接命中的檔案中，有 155 個僅路徑含有 Census。歷史收據、註解、測試、政策識別碼及版本字串都可能命中。這些數字不能拿來計算實際執行的模組數，也不能證明研究功能已經等價。

### 盤點方式

1. 以 `git ls-tree -rz` 列出基準，再用 `git cat-file --batch` 串流讀取各 blob。`blob` 是 Git 物件 ID。`sha256` 使用原始位元組，包括壓縮格式本身。
2. `name_hit` 檢查完整路徑。`content_hits` 計算不分大小寫的 ASCII 子字串 `census`。Gzip 使用解壓後的串流，ZIP 與 XLSX 對成員名稱與內容分別計數。任一命中即為 `direct`。`initial` 標示原先 1,602 個純文字命中。
3. 解析全部 641 個 Python 檔案的 AST，解析本地套件的絕對與相對匯入，包括函式內匯入。另從程式、網站、Markdown、JSON、TOML 及工作流程識別明確檔名、相對路徑、套件命令及網站測試入口。對直接命中的集合反向做廣度優先搜尋。
4. `indirect` 列以 `next_path` 指向一條最短路徑的下一個檔案。`basis` 記錄匯入行號或參照方式。106 列經一跳、42 列經兩跳、6 列經三跳。第一跳包含 137 個 AST 匯入、16 個檔名或相對路徑及 1 個 CLI 引用。例如 `asx_http.py` 第 9 行匯入 `sources.py`，其第 355 行在函式內匯入 `issuer_publication.py`。這只表示存在路徑，不能推出每次下載都會執行該函式。
5. `unresolved` 代表此方法沒有找到參照。動態路徑、外部排程、反射及放在儲存庫外的檔案不在此靜態保證內。這類結果不能當作刪除依據。CAS 的原件、封存清冊與取得收據由遷移驗證另行核對。

### 處置原則

`area` 依目錄、檔名及已核對的主要責任分組。一個檔案可能服務多種用途，`owner` 指定該責任的查核入口。`scope` 及 `rationale` 說明保留用途或切換邊界。處置屬於責任分配，不能取代執行驗收。

| disposition | 路徑數 | 處置 |
|---|---:|---|
| retain | 2,205 | 保留原始證據、核准規則、相容程式、測試與仍需共用的能力。 |
| retire | 211 | 從新研究建置及新網站排除舊投影、補格排程與固定欄位前端。歷史重播仍可取用。 |
| migrate | 8 | 遷移四個具名證據關聯模組的研究關係及四個基準輸入的內容或來源識別。 |
| replace | 8 | 切換 CLI、網站入口、操作文件及網站工作流程。 |
| consolidate | 1 | 將成分驗算實作集中在 `composition_formulas.py`，舊匯入名稱只供相容。 |

兩個 211 代表完全不同的集合。退出新流程的 211 個路徑全部有直接命中，未找到靜態路徑的 211 個檔案則全數保留。

`src` 的 240 個舊路徑中，156 保留、82 退出新流程、1 合併、1 替換。以新的 `research_cli` 載入 `Store(':memory:')` 並執行一次空資料的 `research_runtime.rebuild`，可在 `sys.modules` 對到其中 41 個舊路徑，均標成 `shared`。其中 19 個直接命中，13 個間接參照，9 個未找到靜態路徑。該次未載入 `au_ree_v3.census*`。此檢查只描述匯入和空資料路徑。帶資料的隔離執行、重播、瀏覽器測試與科學核對須另看本輪驗收收據。

## 新舊責任邊界

| 研究責任 | 舊入口或依賴 | 新資料路徑與限制 |
|---|---|---|
| 建置、CLI、版本重播 | `application`、`fresh_research`、舊 `cli` | `research_cli` 呼叫 `research_runtime`。重現舊參數使用 `legacy` 分派至 `archive_cli`。一次性的 `research migrate` 與日常 `research build` 分開。 |
| 專案、資料契約、資料庫 | profile 的 45 或 51 欄定義、`registry`、既有 Store | 同一個 Store 遷移至 schema 4。以 `graph_node`、`node_alias`、`fact`、觀測契約及來源 SHA 識別實體與資料。舊欄位僅供遷移、量別別名和逆向核對。 |
| 來源、文件擷取、OCR、資料回補 | `research/census_recovery`、欄位線索、補格及回填佇列 | CAS 保存原件。`document_intake` 登記文件、錨點及觀測。`indicators` 依必要物理量與可用證據產生 `research_task` 和 `task_attempt`。舊搜尋工具仍可重播，未將所有工具宣稱為新流程自動執行的讀取器。 |
| 估算版本、證據關聯 | `estimate_links`、`evidence_links`、`announcement_registry`、`binding_review` | `migration.research_links` 驗證舊收據。`knowledge` 查詢 `graph_edge`、關係證據及資格。引用、重述、衝突與同估算判定保持分離。 |
| 正式選值、時間與科學驗證 | `fresh_observations`、`resource_audit`、歷史選值及血緣清冊 | 歷史匯入使用 `migration.decision_archive` 比對原件及選值指紋。日常使用 `research_inputs`、Store 的時間決策與核准選值。歷史重現不核發新的正式資格。 |
| 衍生計算、科學指標 | `census_derivations`、`census_composition_formulas`、固定投影欄位 | `derivations`、`oxide_derivations` 與 `composition_formulas` 保留核准公式及既有驗證識別碼。`material_flow` 處理量別與實驗轉換。`indicator_result` 連回觀測。 |
| GIS、ML、MCDA | 舊欄位座標、補格案例及檔案型決策產物 | `spatial_observation` 從觀測讀取位置角色與 CRS。`research_features` 建立訓練與留出資料。`research_decision` 從 SQLite 選值建立比較矩陣、排除原因、權重、排名及敏感度。 |
| 網站與發布 | 舊首頁、`census-standard.html`、舊網站發布工具 | `explorer` 從 SQLite 輸出私有審查快照。新站僅複製明列的前端資產。舊入口留在 `archive.html` 與歷史版本驗證。新快照不送往 Pages，不寫正式版本指標。 |
| 工作流程、設定、測試與治理 | `.github`、`config`、舊合約及凍結驗證 | 保留政策鎖、歷史測試及發布授權。`research-web.yml` 分開測試私有快照與歷史網站。後續驗收以證據、科學用途、可重建性及功能差異為準。 |

## 重查清冊

壓縮檔 SHA-256 為 `f4d5f6d6cf3539049823ba33501fab95159fb2e271e5f2f31a82621fc361342b`。以下指令自基準 Git 物件重查原始位元組，不需建立第二個工作樹。

```sh
python - <<'PY'
import csv, gzip, hashlib, io, subprocess

base = '3282df87bcf291d6b4ac96a13b421137f903355d'
raw = gzip.open('docs/development/sqlite_retirement_inventory.csv.gz', 'rb').read()
assert hashlib.sha256(raw).hexdigest() == 'a10568a9044dd028ce3f4c45f9521e3ecadc4b514af0769c007fde7e1f7d57c9'
rows = list(csv.DictReader(io.StringIO(raw.decode())))
files = {r['path']: r for r in rows}
tree = subprocess.check_output(['git', 'ls-tree', '-rz', base]).decode().strip('\0')
blobs = {line.split('\t')[1]: line.split('\t')[0].split()[2] for line in tree.split('\0')}
assert len(files) == len(rows) == len(blobs)
with subprocess.Popen(['git', 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as git:
    for path, row in files.items():
        assert blobs[path] == row['blob']
        git.stdin.write((row['blob'] + '\n').encode())
        git.stdin.flush()
        size = int(git.stdout.readline().split()[-1])
        assert hashlib.sha256(git.stdout.read(size)).hexdigest() == row['sha256']
        assert git.stdout.read(1) == b'\n'
        if row['dependency'] == 'unresolved':
            assert not row['hops'] and not row['next_path']
            continue
        for hop in range(int(row['hops']), 0, -1):
            assert row['dependency'] == 'indirect' and row['basis'] and int(row['hops']) == hop
            row = files[row['next_path']]
        assert row['dependency'] == 'direct' and int(row['name_hit']) + int(row['content_hits']) > 0
    git.stdin.close()
    assert git.wait() == 0
print(len(rows), 'paths checked')
PY
```
