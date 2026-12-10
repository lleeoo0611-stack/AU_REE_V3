# R329 Census 公告日證據與綁定重判

R328 主線 `afa210a`，研究截日 2026-12-01（Asia/Taipei）。新候選 `49878325214c42e49590a6861ca9bd6b1818c5a01986ca43fd7e2d35835cff18`。固定 2,474 格全部重判，網站 `PRESENT` **1,678 → 1,684**，新增 **6** 格，數值增量 **0**。正式 91 筆及 MCDA 9 鍵、完整 R1＋S1 兩案逐筆保留。仍有 2,468 格未落定。新候選未切換正式發布。

| 欄位 | 新增格數 |
| --- | ---: |
| `deposit_type` | 1 |
| `development_stage` | 1 |
| `tenements` | 4 |

固定來源版本 259 個，含 30 個有新合格同版公告日證據，涉及前輪日期受阻的 55 格。公共索引擷取 14／15 成功，另 1 次 HTTP 400。原有判定代用筆數 2,832 → 0。既有合法公開來源、採用值及被擋證據查閱逐 SHA／逐格收據。

診斷抽查 20／20 完成，未找到可正式寫入的漏判。終態新增樣本數 0，終態和最終稽核均 `NOT_RUN`。兩種稽核的結果分開。定位 OCR 實際讀取 17 頁，`OCR_UNCHECKED` 合格展示候選 0。合成瀏覽器案例另驗證帶來源框與座標框的候選展示。真實座標 Oracle 重算 Nolans Bore Mine Site 同報經緯與 MGA 兩軸值，沿用原先合格的點位。

雙 CAS 冷重播 10 件逐位元一致，225.0／224.5 秒，峰值 525.9／529.7 MiB。Chromium 4 組各驗證 23 個原件抽屜。正式全套重播 F2、F4 `BLOCKED`，F5 仍缺獨立故障域。F0、F1、F3 本輪未執行。最大 AST 分支 49、循環 0、私有引用 0。整體停止條件未成立。

以已封存的 R319、R328 候選、固定來源清冊、雙 CAS 及索引取件收據重播。該索引收據在 CAS 中的 SHA-256 是 `3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d`。兩個重播根目錄應分別有已核驗的原始輸入及相同索引收據。

```bash
PYTHONPATH=src python -B -m au_ree_v3 census bind-evidence-loop \
  --baseline "$R319" --checkpoint "$R328" --sources "$SOURCE_MANIFEST" \
  --assets "$SOURCE_CAS" --out "$NEW_CANDIDATE" --ocr-budget 28 \
  --publication-intake-sha256 3cf391b94e75474366339ace1046323ccf63352ad2e661ee13e56bd91926984d
```

[輪次摘要](round_summary_r329.json) · [逐格與出版證據清冊](census_field_binding_loop_r329.json.gz) · [獨立原件核對](census_binding_oracle_r329.json) · [決策佇列](decision_queue_r329.json)
