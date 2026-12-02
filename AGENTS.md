# AU_REE_V3 開發指令

[《AU_REE 開發治理規範 v3.4》](docs/development/au_ree_development_governance_v3.4.txt) 適用於整個儲存庫及後續所有開發，包含程式、設定、文件、資料、研究實驗及自動化。開始變更前須閱讀完整規範並執行適用條款。子目錄指令可補充其工作細節，仍須遵守全庫規範。

- 確認基準版本、可量測目標、所有承諾的工作單元與各自的驗收條件。產量型任務按第 8.2 節固定母體，逐項記錄證據、結果與未通過原因，分開衡量處理完整性及正式增量。
- 依第 6 節先驗證工作單元受影響範圍，再對準備整合的版本執行適用的完整驗證。保存實際結果、版本指紋與限制。
- 保留來源、科學證據及凍結結果的血緣。按既有核准規則自動採納合格資料，將證據不足或衝突資料留在候選或影子層，繼續其他獨立工作。正式研究與網站發布遵循既有研究 Gate 及發布授權。
- 需要方法判斷時，先查閱[研究方法決定索引](docs/development/research_method_policies_v2.md)及其指向的核准規則。
- 依功能使用既有契約及模組。交付時按規範第 8 節說明研究與工程變化，記錄檔案處置及理由。
- 依第 10 節與 `main` 的 merge base 比對可維護性。維護有效研究設定的程式、測試與 manifest 引用，退役時保留可重播的版本。登記程式與研究收據產出的關卡及原因代碼。
- 依第 11 節以 merge base 衡量 `tools/` 的 Python 淨增。每個 PR 上限 300 行。研究輪次的驗收資料請保存為 `docs/research/round_summary_rNN.json`，平行輪次可加小寫字尾，由 CI 驗證欄位。
- 以短期 PR 整合 `main`。使用 [PR 範本](.github/pull_request_template.md)，在內容中各以一行填寫 `Risk:`（`low`、`medium`、`high` 或 `highest`）、`Verification:`（實際結果）及 `Maintenance:`（可維護性變化）。適用的命令及證據收據可附於後文。

- 研究者已授權 Codex 收尾與合併本專案由其開發的 PR。適用驗收、CI 與儲存庫保護條件通過後，自行合併至 `main` 並確認合併後的 CI。僅在權限、儲存庫保護或仍需研究者決定的事項阻礙整合時回報。研究發布、科學採納與 F5 依原授權及 Gate 執行。

## 執行入口

- `src/au_ree_v3/` 放研究與資料契約，`config/research_profiles/` 放版本化輸入，`web/` 放候選網站。[現行研究入口](docs/development/CURRENT.md) 記錄有效設定與研究版本。
- `docs/research/` 保存不可變候選清冊、逐格稽核及輪次摘要。CAS 管理原件及重播資料。`tools/` 提供驗證入口，`tests/` 保存測試及固定夾具。
- 受影響範圍使用 `python -B tools/research_check.py quick --test 'test_<受影響範圍>.py' --out <收據路徑>`，可重複指定 `--test`。
- 準備合併時使用 `python -B tools/research_check.py full --plan <固定輸入清冊> --out <收據路徑>`。[驗證輸入與執行方式](docs/development/research_validation.md)
