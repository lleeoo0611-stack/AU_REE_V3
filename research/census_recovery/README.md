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
