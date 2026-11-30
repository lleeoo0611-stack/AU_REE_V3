# R83 資源估算診斷與治理

臺北時間截日 **2026-11-30**。候選 `3976ea48c524944df07bcce77a456ad02b926249d7a01c62a2a751779af6d1a9` 使用 R82 來源清冊；研究來源取得 0 次。

| 阻礙預報（依實際關卡） | 格 | 涉及案 | 目前缺什麼 |
|---|---:|---:|---|
| `MISSING_REQUIRED_INPUT` | 192 | 11 | 這項計算或檢查缺少一筆以上的必要觀測。 |
| `PROJECT_SCOPE_UNBOUND` | 163 | 57 | 原件內容尚無法對應到要求的專案或礦床範圍。 |
| `SOURCE_RESTATES_ESTIMATE` | 107 | 8 | 本版重述另一份原件所發布的估算。 |
| `ESTIMATE_DATE_UNBOUND` | 71 | 7 | 這份估算缺少有效日期或核准的日期上界。 |
| `NO_VERIFIED_MINE_OR_DEPOSIT_POINT` | 64 | 32 | 所需的礦場或礦床尚無已驗證座標。 |
| `DEPOSIT_CLASSIFICATION_UNSUPPORTED` | 57 | 35 | 原文描述不足以支持核准的礦床分類。 |
| `UNSUPPORTED_CUTOFF_BASIS` | 56 | 2 | 原報截止品位的基準缺少適用於指定用途的核准規則。 |
| `CHEMICAL_BASIS_UNBOUND` | 50 | 3 | 來源未能證明該數值代表的化學物種或量測成分。 |
| `SOURCE_UNAVAILABLE` | 35 | 19 | 無法從指定封存庫或服務讀取來源。 |
| `EVIDENCE_UNBOUND` | 33 | 20 | 目前的證據缺少可查核所需事實的原件定位。 |
| `SOURCE_NOT_ACQUIRED` | 32 | 2 | 已知來源位置，尚未取得原件位元組。 |
| `CHEMICAL_BASIS_MISMATCH` | 27 | 1 | 原報物種或量測成分與要求的化學定義不符。 |
| `VALUE_NOT_REPORTED` | 27 | 5 | 報告未獨立列出所需量值。 |
| `FORMAL_SCOPE_MISMATCH` | 16 | 6 | 原報範圍與正式用途要求的母體不同。 |
| `MATERIAL_BASIS_UNBOUND` | 16 | 1 | 來源未能證明量測材料或適用的分母。 |
| `RESOURCE_SCOPE_CONFLICT` | 16 | 1 | 證據涉及不同資源母體或不同聲明邊界。 |
| `RESOURCE_STATEMENT_CONFLICT` | 16 | 1 | 證據指向互相競合的資源聲明，現有規則無法據以選值。 |
| `EXPLORATION_CLAIM_UNSUPPORTED` | 15 | 5 | 原文未能證明所需探勘活動或里程碑。 |
| `NO_ISSUER_ANNOUNCEMENT` | 13 | 13 | 已查的發行人資料未找到符合條件的公告。 |
| `SOURCE_INDEX_UNBOUND` | 13 | 13 | 適用的來源索引或其涵蓋範圍尚未核驗。 |
| `EVENT_DATE_UNBOUND` | 10 | 4 | 這項事件的發生日期尚未核實。 |
| `FORECAST_PRODUCT_MISMATCH` | 10 | 6 | 預測的產品或期間超出本欄可比較範圍。 |
| `NO_APPROVED_SELECTION` | 10 | 9 | 這一欄沒有觀測符合正式選值規則。 |
| `CUTOFF_CONFLICT` | 9 | 1 | 同一資源聲明的截止品位證據彼此不相容。 |
| `SOURCE_SERVICE_ERROR` | 9 | 9 | 服務或網路錯誤使來源請求未能完成。 |
| `ROUNDING_CONFLICT` | 6 | 2 | 各原報數值在印刷精度區間內仍無法相容。 |
| `JORC_CLASSIFICATION_UNBOUND` | 4 | 1 | 這筆觀測的報告標準或資源分類尚未確認。 |
| `RULE_USE_UNSUPPORTED` | 3 | 1 | 已核驗的語境超出這項證據的核准用途。 |

逐格預報涵蓋 1080 個仍缺正式投影的工作格。政策選項與獨立條件式估算見 [阻礙預報](blocker_forecast_r83.json)。

27 案、444 格。基準首道阻礙分布為資料缺口 19 案、規則限制 5 案、工程 3 案、存取受阻 0 案。兩套 CAS 各核對 206 條原件引文，診斷 CSV 逐位元相同。

三案已修復擷取或證據綁定：Barkly 正式解鎖 3 格；Narraburra 與 Lyons 12 & 13 新讀回五個原報候選位置。Narraburra 仍缺同版首報與材料，Lyons 仍缺精確化學基準。

| 指標 | R80 | R81 | R82 | R83 |
|---|---:|---:|---:|---:|
| Census 有值格 | 1,384 | 1,389 | 1,397 | 1,401 |
| 候選網站有值格 | 1,423 | 1,428 | 1,434 | 1,435 |
| 已核驗描述與位置 | 245 | 255 | 265 | 265 |
| 正式科學格 | 46 | 46 | 49 | 52 |
| 可比較 Project×Criterion | 8 | 8 | 8 | 9 |
| 完整 R1＋S1 | 2 | 2 | 2 | 2 |

## 逐案診斷

| Project | 固定格 | 主要原件／頁 | 公告日 | 首道關卡／原因 | 下一關 |
|---|---:|---|---|---|---|
| Cannie | 28 | `7de6021ce23b`／7 | 2023-05-16 | EFFECTIVE_DATE／ESTIMATE_DATE_UNBOUND | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND |
| Deep Leads | 28 | `56ccd7821131`／6 | 2024-05-02 | RESOURCE_CUTOFF／UNSUPPORTED_CUTOFF_BASIS | MATERIAL_BASIS／MATERIAL_BASIS_UNBOUND |
| Dubbo | 28 | `734d9ea35fd9`／26 | 2025-07-11 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | RESOURCE_CUTOFF／CUTOFF_UNBOUND |
| Goschen Central | 28 | `22016f67e614`／3 | 2024-12-03 | EFFECTIVE_DATE／ESTIMATE_DATE_UNBOUND | CHEMICAL_BASIS／CHEMICAL_BASIS_MISMATCH |
| Kennedy | 28 | `d631b0e9edbc`／65 | 2025-09-16 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | RESOURCE_CUTOFF／CUTOFF_CONFLICT |
| Nowie | 28 | `77097e83c943`／17 | 2024-01-24 | RESOURCE_CUTOFF／UNSUPPORTED_CUTOFF_BASIS | MATERIAL_BASIS／EVIDENCE_UNBOUND |
| Splinter | 28 | 缺項目原始估算 | 未證實 | ORIGINAL／SOURCE_NOT_ACQUIRED | PROJECT_SCOPE／RESOURCE_STATEMENT_UNBOUND |
| Mount Ridley | 27 | `245f28210245`／6 | 2026-03-24 | CHEMICAL_BASIS／CHEMICAL_BASIS_MISMATCH | SELECTION／NO_APPROVED_SELECTION |
| Sandy Mitchell | 27 | `4ed22ad39457`／55 | 2026-09-30 | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND | ARITHMETIC／SCIENTIFIC_INCOMPATIBILITY |
| Koppamurra | 26 | `7595d024b254`／8 | 2026-06-25 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | MATERIAL_BASIS／MATERIAL_BASIS_UNBOUND |
| Barkly | 25 | `a966ac9e0071`／20 | 2026-11-27 | ARITHMETIC／ROUNDING_CONFLICT | SELECTION／NO_APPROVED_SELECTION |
| Wimmera | 23 | `54ae6be3b275`／3 | 2026-01-29 | CHEMICAL_BASIS／VALUE_NOT_REPORTED | FORMULA_INPUTS／MISSING_REQUIRED_INPUT |
| Donald | 18 | `82a4a37bf3a0`／6 | 2026-03-02 | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND | SELECTION／NO_APPROVED_SELECTION |
| Mt Stirling — Yttria resource scope | 16 | `436db5f42cee`／16 | 未證實 | PROJECT_SCOPE／RESOURCE_SCOPE_CONFLICT | MATERIAL_BASIS／MATERIAL_BASIS_UNBOUND |
| Salazar | 16 | `6fc10fc0475c`／7 | 2024-10-08 | RESOURCE_STATEMENT／RESOURCE_STATEMENT_CONFLICT | EFFECTIVE_DATE／ESTIMATE_DATE_UNBOUND |
| Yttria REE Project | 16 | `73936d124c5c`／2 | 2024-04-16 | MATERIAL_BASIS／MATERIAL_BASIS_UNBOUND | FORMULA_INPUTS／MISSING_REQUIRED_INPUT |
| Narraburra | 10 | `716da939dba8`／94 | 未證實 | COLUMN_ROLE／RESOURCE_QUANTITY_PAIR_UNBOUND | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE |
| Cummins Range | 9 | `5c0fe372d968`／2 | 2024-01-25 | RESOURCE_CUTOFF／CUTOFF_CONFLICT | EFFECTIVE_DATE／ESTIMATE_DATE_UNBOUND |
| Brockman | 6 | `a861c5b10888`／14 | 未證實 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND |
| Mt Clere Tower | 6 | `0ae98cfd93d5`／7 | 2023-08-08 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | MATERIAL_BASIS／MATERIAL_BASIS_UNBOUND |
| Lyons 12 & 13 | 5 | `3a57f527c4e2`／1 | 2023-10-25 | COLUMN_ROLE／RESOURCE_QUANTITY_PAIR_UNBOUND | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND |
| Mons | 5 | `395b2db17e46`／1 | 2025-11-12 | PROJECT_SCOPE／FORMAL_SCOPE_MISMATCH | RESOURCE_CUTOFF／UNSUPPORTED_CUTOFF_BASIS |
| Charley Creek | 4 | `40b378004d36`／7 | 2013-04-15 | JORC_CATEGORY／JORC_CLASSIFICATION_UNBOUND | PROJECT_SCOPE／RESOURCE_STATEMENT_UNBOUND |
| Fingerboards | 4 | `af0a8ff9a1b1`／36 | 2026-03 | ORIGINAL／SOURCE_NOT_ACQUIRED | RESOURCE_CUTOFF／UNSUPPORTED_CUTOFF_BASIS |
| Mangaroon — Yin | 2 | `eb484b6f7118`／11 | 2023-11-30 | ARITHMETIC／ROUNDING_CONFLICT | SELECTION／NO_APPROVED_SELECTION |
| Yangibana | 2 | `a861c5b10888`／14 | 未證實 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND |
| Aileron | 1 | `88dfed30776b`／9 | 未證實 | EFFECTIVE_DATE／SOURCE_RESTATES_ESTIMATE | CHEMICAL_BASIS／CHEMICAL_BASIS_UNBOUND |

Barkly 原件 Table 1 的低精度數字與同版 Table 5 明示的報告基準列相連。原報截距為 570 ppm MREO，保留乾礦與 Inferred 的適用範圍。205 Mt、2,058 ppm TREO、421 kt TREO 的精度區間相交。十五種氧化物有原表位置，分級、切點與未重複列噸數使現行組成解析器仍無法建立同聲明組成輸入。

Cummins Range 原件表題的 ≥2.5% P₂O₅，與附註及方法的 >2.5% P₂O₅ 均入收據。Cannie 同版公告時間及全礦算術已讀回，正式 TREO 分母和成員定義仍需原件證據。Mount Ridley 的 CeO₂ 與 Ce₂O₃ 印刷物種衝突列入方法預報。

重播包內的 `publication/additional_cas_objects.tar.gz` 保存新增的非原件物件。使用既有 R82 CAS 物件、封存提交的 `git archive --format=tar` 與新版候選清冊，依收據核對每一 SHA 後可離線還原。

## 驗收與成本

固定 1,180 格為 110 PASS、1060 BLOCKED、10 FAIL、0 NOT_RUN。固定 475 格有 4 格值變化。既有 49 格正式科學值逐格核對，原值保留。

本輪完整候選驗證執行 1 次。科學建置、雙 CAS、Oracle、逐格驗證與網站封裝共 981 秒，完整原件與單元測試執行 770 項、零跳過，耗時 335.53 秒。首跑有 5 項歷史測試夾具版次不符，按封存 SHA 更正後逐項補驗通過，原始結果及補驗都保存。顯示與稽核接線修復後使用同 SHA 建置與雙冷重播收據續跑。兩套 Chromium 回歸分別保存實際收據。R77–R82 每版各比對八項科學產物，結果與封存 SHA 相同。費用資料與重用原件指紋見研究收據。

| 工程量測 | R82 | R83 |
|---|---:|---:|
| Python 模組／依賴邊 | 109／641 | 116／647 |
| 最大 AST 分支／跨模組重複組 | 49／4 | 49／4 |
| 循環／跨模組私有引用 | 0／0 | 0／0 |
| 建置秒／峰值 MiB | 80.34／118.6 | 87.66／118.6 |
| CAS A 冷重播秒／峰值 MiB | 94.17／117.5 | 97.06／117.4 |
| CAS B 冷重播秒／峰值 MiB | 90.71／117.5 | 95.65／117.7 |

Python 淨增 src 887、tools 103、tests 487 行。工具淨增受 v3.3 的每 PR 300 行上限約束。現行網站使用 100 個逐碼撰寫的雙語通用碼。1,143 個舊碼有固定對照，另 10 個歷史內部標記僅在已核對 SHA 與位置的原生收據內使用。

F0–F4 PASS。F5 依決定 13 為 BLOCKED，缺獨立故障域與讀回驗證。本輪更新候選資料與候選預覽。

[重播及測試收據](census_mre_diagnosis_release_receipt_v1.json) · [逐案核對](mre_diagnosis_r83_v1.csv) · [逐格清冊](census_rolling_cutoff_ledger_v3.json.gz) · [輪次摘要](round_summary_r83.json) · [檔案生命週期](../development/file_lifecycle_r83.csv)
