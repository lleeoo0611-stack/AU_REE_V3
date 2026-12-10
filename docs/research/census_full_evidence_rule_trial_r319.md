# R319 全清冊定位與五條規則對照

研究截日 2026-12-01（Asia/Taipei）。以 R318 合併主線 `4bf3e4e` 的凍結候選為基準。93 案 1,836 格均有來源或缺件定位收據，累計 14,984 個逐格引用、8,438 個獨立定位與處置。讀取 252 份 PDF、11,403 頁，對外取件 0；550 格至少有一個原件候選位置。定位命中仍須通過專案範圍、時間、類別、材料及同列算術等必要核驗。

| 規則 | 觸及格 | 通過格 | 被擋格 | A 減關閉該條 |
| --- | ---: | ---: | ---: | ---: |
| R-CUTOFF-AS-REPORTED | 19 | 13 | 6 | 0 |
| R-DATE-UPPER-BOUND | 33 | 0 | 33 | 0 |
| R-EVID-LABEL-IMAGE | 0 | 0 | 0 | 0 |
| R-SCOPE-PROJECT-TOTAL | 266 | 6 | 260 | 0 |
| R-SRC-RESTATEMENT | 4 | 0 | 4 | 0 |

七組使用相同候選集，實際寫入 A=0／B0=0／B1=0／B2=0／B3=0／B4=0／B5=0，A − B0 為 **0** 格。展示由 **1,669 → 1,669**，新增 0 個數值格、0 個狀態格、0 個文字或日期格。Wudinna 第 15 頁的三數量同列算術重讀通過。Wolverine 的原報與重述衝突維持受阻。每條規則的實際寫入與受阻實例、原件分布和逐欄漏斗見收據。

雙 CAS 的 8 件候選產物逐位元一致（162.1 秒、310.5 MiB／163.3 秒、310.6 MiB），Chromium 4 組通過。R318 既有有值格、91 筆正式值、9 個 MCDA 鍵與 2 案完整 R1＋S1 維持同版。F2、F4 和 F5 BLOCKED；F0、F1、F3 NOT_RUN。本候選 `6f2a3cc26035e7e382483f4436cd0c884a574727628f8b4bf817d32ec3fcea3a`。

用既有 R318 產物目錄、其固定來源清冊及同一組 CAS 依下列指令重播，收據內的輸入指紋和候選輸出可逐檔核對。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census evaluate-rule-trial \
  --baseline "$R318_CANDIDATE_DIR" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_R319_CANDIDATE_DIR"
```

[逐格收據](census_evidence_rule_trial_r319.json.gz) · [輪次摘要](round_summary_r319.json)
