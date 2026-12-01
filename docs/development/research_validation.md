# 研究驗證指令

開發中執行 `python -B tools/research_check.py quick --test 'test_documents.py' --out /tmp/au-ree-quick.json`。指定與變更直接相關的測試檔，並保留實際測試輸出與收據。核對其他基準時使用 `--base <commit>`。

準備合併時執行 `python -B tools/research_check.py full --plan <本機固定輸入清冊> --out <收據>`。清冊使用 `research-verification-plan-v1`，包含 `reference_release_id`、`reference_manifest`、`fixtures` 與 `steps`。`reference_manifest` 的 SHA-256 必須等於候選 ID。`fixtures` 用 `r79` 和 `r82` 分別提供 `manifest` 與 `store`，對應既有方法、地理、用途夾具及估算公告上界夾具。使用先前下載並核驗的原始檔與已設定的測試環境。工具依固定角色核對 SHA 後才把夾具路徑提供給套件測試。

`steps` 以六個名稱登記 `build`、`replay_a`、`replay_b`、`oracle`、`tests`、`chromium`，每步的 `argv` 為命令參數陣列。除完整測試命令外，各步須指定 `receipt`。建置收據須有 F0–F3 及 `scientific_artifacts`。兩份重播須分別從核驗的 CAS 讀取，並隨收據保留 F4 及 `actual` 產物 SHA。Oracle 與 Chromium 必須產生各自的實測結果。輸入、夾具及收據相對路徑均以清冊所在目錄解析。瀏覽器對照採目前與前一候選，較早網站產物以封存 SHA 驗證。保存當輪階段牆鐘秒數，與前輪比較時另外說明平行執行的測試耗時。

設置 `AU_REE_V3_PDF_CACHE` 可讓新一輪 CLI 在原件核驗後重用 CAS 中的衍生解析結果。`AU_REE_V3_PDF_CACHE_REPORT` 指向獨立的快取統計和指紋收據，正式科學產物使用原契約。核對兩個本機快取的解析器指紋與物件 SHA。F5 依獨立故障域另行驗證。

## 擷取層模型與留出驗證

先確認固定來源清冊和原件 CAS。R86 的 OCR 分段比較從 R85 收據還原同一批原件文字、行定位與字元標準化。使用 `tools/audit_ocr_stages.py` 的 `--round-summary`、`--prior-artifacts`、`--cas`、`--policy`、`--model`、`--out`。同批輸出逐行、逐列的證據、算術缺口和每段編輯次數。 [原件區塊 OCR 設定](../../config/research_profiles/region_ocr_v1.json)

以 `tools/build_ocr_corpus.py` 核對來源清冊 SHA 並產生原件可見文字和行圖的組合。將 R85 固定留出的清冊與 CAS 資料傳入 `--fixed-manifest` 及 `--fixed-cas`。同一原件、發行人或報告家族相連時，使用同一分區。切分及行圖 SHA 可在語料清冊核對。`python -m au_ree_v3.ocr_resource_strata --manifest <語料> --source-cas <原件CAS> --out-manifest <新清冊> --out-cas <清冊CAS.zip>` 用同頁的原始表題確認資源表子集，同時保留原有的影像、文字和切分 SHA。

以 `python -m au_ree_v3.ocr_model_benchmark` 在同一留出集比較已核驗模型。每份語料清冊用 `--corpus` 登記，每個可讀的 CAS 用 `--input-cas` 登記。用 `--stock-fast`、`--stock-best`、`--tuned` 傳入相對應的英文模型。模型缺件時保留其個別驗收狀態。執行 `python -m au_ree_v3.ocr_model_training` 前，在實驗設定固定 stock best 模型、官方 tesstrain 版本及行框工具的 SHA。訓練另需固定的 Tesseract 執行檔與 `lstm.train` 設定。 [OCR 模型實驗設定](../../config/research_profiles/ocr_extraction_experiment_v1.json)

以 `python -m au_ree_v3.table_role_corpus` 從封存的 Census、R85 固定工作格、原件與 Stage 3／5／6 標註重建資料。在離線環境用 `tools/evaluate_table_role_model.py` 執行列欄分類試驗。將有原件定位的標註、逐格試驗母體、同版來源清冊、原件 CAS 與固定 R85 建置指定給 `--labeled`、`--targets`、`--sources`、`--cas`、`--build`。用 `--bindings` 傳入該封存的正式資源原件綁定，並用 `--ocr-audit` 傳入同版的 OCR 分段收據。分類模型、留出預測與逐格關卡收據保存於實驗 CAS。研究採納仍依模型比較門檻及原件確定性關卡執行。
