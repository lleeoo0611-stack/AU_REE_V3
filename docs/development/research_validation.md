# 研究驗證指令

開發中執行 `python -B tools/research_check.py quick --test 'test_documents.py' --out /tmp/au-ree-quick.json`。指定與變更直接相關的測試檔，並保留實際測試輸出與收據。核對其他基準時使用 `--base <commit>`。

準備合併時執行 `python -B tools/research_check.py full --plan <本機固定輸入清冊> --out <收據>`。清冊使用 `research-verification-plan-v1`，包含 `reference_release_id`、`reference_manifest`、`fixtures` 與 `steps`。`reference_manifest` 的 SHA-256 必須等於候選 ID。`fixtures` 用 `r79` 和 `r82` 分別提供 `manifest` 與 `store`，對應既有方法、地理、用途夾具及估算公告上界夾具。使用先前下載並核驗的原始檔與已設定的測試環境。工具依固定角色核對 SHA 後才把夾具路徑提供給套件測試。

`steps` 以六個名稱登記 `build`、`replay_a`、`replay_b`、`oracle`、`tests`、`chromium`，每步的 `argv` 為命令參數陣列。除完整測試命令外，各步須指定 `receipt`。建置收據須有 F0–F3 及 `scientific_artifacts`。兩份重播須分別從核驗的 CAS 讀取，並隨收據保留 F4 及 `actual` 產物 SHA。Oracle 與 Chromium 必須產生各自的實測結果。輸入、夾具及收據相對路徑均以清冊所在目錄解析。瀏覽器對照採目前與前一候選，較早網站產物以封存 SHA 驗證。保存當輪階段牆鐘秒數，與前輪比較時另外說明平行執行的測試耗時。

設置 `AU_REE_V3_PDF_CACHE` 可讓新一輪 CLI 在原件核驗後重用 CAS 中的衍生解析結果。`AU_REE_V3_PDF_CACHE_REPORT` 指向獨立的快取統計和指紋收據，正式科學產物使用原契約。核對兩個本機快取的解析器指紋與物件 SHA。F5 依獨立故障域另行驗證。
