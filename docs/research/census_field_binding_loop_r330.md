# R330 Census 缺格與資源估算回讀

基準 `d09b36c`，研究截日 2026-12-01（Asia/Taipei）。候選 `297501057a57cfb95ea8ba206d5643de660d0fd56dae095d1ad8315183bca6a5`。重判 2,468 格，候選展示由 **1,684 增至 1,688（+4）**，其中 **2 格是數值**。正式科學 91 筆、MCDA 9 鍵及 2 案完整 R1＋S1 維持封存對照。

| R329 首要阻礙 | 重判格數 | 新增有值 | 仍未落定 |
| --- | ---: | ---: | ---: |
| 證據未綁定 | 1515 | 3 | 1512 |
| 未選定同範圍資源估算 | 364 | 0 | 364 |

| 專案 | 新增數值 | 原報基準 | 原件實體頁 |
| --- | --- | --- | ---: |
| Euston Mineral Sands Project | approximately 5 tpa | REO | 18 |
| Copi Mineral Sands Project | 350,000 tpa | HMC | 22 |

公告日判定保留精確日期和公開時間上界各自角色。本輪可判定範圍內曾誤擋的 3,186 筆／141 格重新執行，合格來源仍遭公告日缺失誤擋為 0 筆。OCR 候選 2,519 頁，成功 2,517 頁、無可用文字 2 頁、未讀 0 頁。兩份 CAS 各自生成 839 頁的新 OCR 衍生資料，時間 750／753 秒。

未落定 2,464 格。逐格首要阻礙分布為 `EVIDENCE_UNBOUND` 1,049 · `NO_SELECTED_MRE` 298 · `RESOURCE_STATEMENT_UNBOUND` 288 · `SOURCE_NOT_DISCLOSED` 210 · `COLUMN_ROLE` 166 · `APPLICABILITY_UNPROVEN` 146 · `FIELD_BINDING_UNBOUND` 105 · `PROJECT_SCOPE_UNBOUND` 73 · `JORC_CLASSIFICATION_UNBOUND` 49 · `LOCATION_UNBOUND` 43 · `PUBLICATION_DATE_UNBOUND` 30 · `VALUE_CONFLICT` 7。13 個原件 SHA 缺失，涉及 633 個不同格位，這些格位可能同時有其他證據阻礙。13 案資源估算的 364 格仍缺同範圍的合格估算或其聲明證據。尚未證明可將未落定格判成原件未揭露、科學上不適用或需要新研究決策，因此各格保留逐項原因。抽查 20／20 格，漏判 0。終態與最終稽核狀態見收據，整體未達停止條件。

雙 CAS 候選重播共 10 件逐位元一致，經獨立 OCR 回讀後的階段耗時 355／354 秒，峰值 770／769 MiB。F2、F4、F5 依既有缺件與備份限制維持 `BLOCKED`，F0、F1、F3 本輪 `NOT_RUN`。候選版本未切換正式網站指標。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R329" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_CANDIDATE" --ocr-cache "$CENSUS_OCR_CACHE" \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d
```

[輪次摘要](round_summary_r330.json) · [逐格與逐頁清冊](census_field_binding_loop_r330.json.gz) · [獨立核對、13 案與缺件清冊](census_priority_oracle_r330.json)
