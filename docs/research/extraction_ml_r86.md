# R86 擷取層模型實驗

**未採用模型，正式科學值維持 67 格。** 固定研究截日為 2026-11-30（Asia/Taipei）。延用 R85 候選 `3dad3160…`。[輪次收據](round_summary_r86.json)

| OCR 留出集，全字元 CER／數字 token CER | Stock fast | Stock best | 微調 |
|---|---:|---|---|
| 分組 542 行 | 2.431%／1.446% | BLOCKED | BLOCKED |
| 其中經原件表題確認的資源表 15 行 | 8.519%／0.955% | BLOCKED | BLOCKED |
| R85 固定 32 行 | 1.459%／0.299% | BLOCKED | BLOCKED |

| 列欄角色，精確率／召回率／F1 | 既有規則 | 邏輯迴歸 |
|---|---:|---:|
| 資源列 | 1.000／0.700／0.824 | 無分母／0.000／0.000 |
| 品位欄 | 1.000／0.652／0.789 | 0.920／1.000／0.958 |
| 噸數欄 | 1.000／0.615／0.762 | 1.000／0.769／0.870 |

| R83–R86 | Census 有值格 | 正式科學格 | 可比較鍵 | 完整 R1＋S1 |
|---|---:|---:|---:|---:|
| R83／R84 | 1,401 | 52 | 9 | 2 |
| R85／R86 | 1,416 | 67 | 9 | 2 |

- **OCR 分段。** 474 行的刪除／插入／替換從 3,181／767／897 變為 3,177／763／904，減少一次編輯。切格白名單與共識沒有再改善。後校正為 NOT_RUN。188 列沒有完成算術，基準有 162 列缺噸量乘品位的欄位角色，另 26 列缺原件證據。所有逐列原因及各段收據已封存。 [OCR 分段收據](ocr_stage_audit_r86_v1.tar.gz)
- **離線 OCR。** 篩查 244 份 PDF 的 11,269 頁，以固定抽樣建立 2,528 行訓練、542 行分組留出及 32 行固定留出。訓練集和兩組留出沒有交叉原件、報告家族或發行人。兩次輪替 CAS 的同批評估逐位元一致，28.0／34.5 秒，約 45 MiB。離線無 stock best 與官方 tesstrain，整數版 stock fast 實測無法續訓。 [OCR 評估封存](ocr_model_benchmark_r86_v1.tar.gz)
- **列欄分類。** 130 筆訓練、156 筆 Stage 3／5／6 原件留出，原件、家族、發行人及 Project 零交集。自動標註偏向現有解析器已可辨識的版面。47 格原生表格與 46 格 OCR 共取得 29／20 次基準／模型原生欄位命中。具直接欄位的提案缺同版專案資源範圍證據，完整採納比較為 BLOCKED，寫入 0。 [逐角色與逐格收據](table_role_experiment_r86_v1.tar.gz)
- **驗證與工程。** F0–F4 PASS，兩套 CAS 冷重播的八項科學輸出相同。Chromium 離線切換 R83／R85 預覽並查核 15 格來源。固定 1,180 格 NOT_RUN 為 0。F5 BLOCKED。模組 126→135，內部相依 696→739，循環與跨模組私有引用均為 0，最大 AST 分支 49，tools 淨增 83 行。 [驗收與檔案清冊](round_summary_r86.json) · [阻礙預報](blocker_forecast_r86.json)

- **測試成本。** 本機固定夾具 848 項通過，含一項設定固定模型後補跑的 OCR 測試，合計 294.9 秒。提交 `35ea61f` 的六類 CI 均通過，累計 415 runner 秒。 [CI 1](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46497812733) · [CI 2](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46497812713) · [CI 3](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46498098163) · [CI 4](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46498098463) · [CI 5](https://github.com/lleeoo0611-stack/AU_REE_V3/actions/runs/46498102925)
