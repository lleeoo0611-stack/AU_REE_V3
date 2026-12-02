# R91 原始公告准入稽核

以 `fad68c7ccdeed06843809265081a7a685232369c` 的程式及已核准研究方法為基準。

| 情境 | 檢查與觸發條件 | 現行處置 |
|---|---|---|
| A．截日後取得的歷史公告 | [study_freeze.py L53–73](../../src/au_ree_v3/study_freeze.py#L53) 在已關閉該輪取得時拒絕晚於最後請求的事件。[recover_source_editions.py L86–107](../../tools/recover_source_editions.py#L86) 的歷史尋回試算對沒有合格同版時間決定的截日後擷取，記錄 `SOURCE_AFTER_CUTOFF`。[Temporal Gate L194–273](../../src/au_ree_v3/contracts/temporal.py#L194) 使用同 SHA 的可證公開日判資格，另保留取得時刻。 | 同版可證公開日不晚於截日可取得 `EXACT_EDITION_PUBLIC_BY_CUTOFF`。歷史日期單獨出現在公告頁或檔內，未必證明該 SHA 的同版公開時間。封存清冊仍驗證同一輪取得結束時刻。 |
| B．發行人官網副本 | [sources.py L618–667](../../src/au_ree_v3/sources.py#L618) 以完整回應位元組計算 SHA，依同版證據建立版本。[resource_sources.py L55–77](../../src/au_ree_v3/resource_sources.py#L55) 檢查允許 URL、原件 SHA 及指定的擷取收據。 | 官網 PDF 為獨立的版本證據，可按自身原始發布和量測證據核驗。不同 SHA 仍是不同版本，須各自證明日期與聲明。 |
| C．IR 代管副本 | 同樣遵守 B。另查發行人網站有無指向該確切公告或授權代管。下載站主機名本身無法證明由該發行人發布。 | 保留來源權威、版次、CAS SHA、Project 和用途。內容一致試算不繼承 ASX 版的擷取或時間資格。 |
| D．第三方彙整副本 | 同樣遵守 B。取得方式、條款與各資料權利用其自身發布者判定。代管身分須有發行人獨立證據。 | 本輪只記人工定位與條款。彼此轉載同一資料流的頁面不能互相證明為獨立副本。 |
| 原估算的重述 | [resource_adjudication.py L156–182](../../src/au_ree_v3/resource_adjudication.py#L156) 的 C-24 已支援重述，但須有獨立合格原聲明，以及有效日或 C-30 時間上界、等同 Scope 和一致數量。 | 缺原聲明時的執行結果為 `REQUIRES_ORIGINAL_ESTIMATE_EFFECTIVE_DATE`。`SOURCE_RESTATES_ESTIMATE` 是逐格工作表的診斷；兩份相符的重述在現行規則下仍無法補上原件。 |

A-29 適用於具登記用途證據的官方即時回應。目錄頁、CKAN 資源清單或圖層目錄只能定位資料集。C-30 適用於有原始估算發布證據的報告，且保留正式區分的原報有效日。[現行研究方法索引](../development/research_method_policies_v2.md)
