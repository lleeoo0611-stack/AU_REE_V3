# R316 預估年產的研究情境查核

截日 2026-12-01（Asia/Taipei）。**新增有值 0 格、網站原因改判 0 格、研究清冊改判 7 格。** Census 維持 1,668／4,185 格有值。72 個年產空格均完成首道阻礙查核，含排序優先的 58 格。既有兩份 CAS 各核驗 180 份 PDF、6,660 頁，定位 184 處可能線索。6 頁缺原生文字，OCR 還有 1 頁無文字，逐格收據保留原件 SHA 和頁碼。

| 第一關 | 格數 | 說明 |
|---|---:|---|
| 原件定位 | 57 | 固定原件未找到可對應的年產條款，或仍有指名版本缺件。 |
| 專案範圍 | 6 | 數值屬同一公司另一礦場、其他礦種或下游工廠。 |
| 研究情境與證據 | 4 | 已找到年產描述，仍需核對研究版次、完成狀態或材料口徑。 |
| 原件公開日期 | 5 | 固定版次的公開日仍待證明。 |

- **WIM100** 的發行人簡報列設計產率。2026 年 10 月原公告確認 DFS 仍在進行，11 月政府展望也將產品量標為暫定，並說明先前研究結果不再具代表性。保留各版次及引文，待同一預測用途的研究證據。 [Iluka 公告](https://announcements.asx.com.au/asxpdf/20261028/pdf/075w2449r8cpl5.pdf#page=4)
- **Avonbank** 的 2026 年 11 月政府展望列重礦物精礦年產範圍，與早期版的單一數值分開保存。政府環評評估文件確認產品運輸方案。發行人公開的 EES 第二章連結對本次取件規則不開放，尚未綁定可採納的同版產品年產。 [政府展望](https://international.austrade.gov.au/content/dam/austrade-assets/international/documents/reports/critical-minerals/australian-critical-minerals-prospectus-november-2026.pdf#page=67)
- **Copi** 的政府展望報礦場重礦物精礦年均。發行人融資公告用的是礦場與下游分離廠的前十年成品量。兩者分開保存，礦石吞吐與申請產能上限也各自保留原角色。 [昆士蘭政府展望](https://www.nrmmrrd.qld.gov.au/__data/assets/pdf_file/0005/1895090/Critical-Minerals-Prospectus-2026-27.pdf#page=42)
- **Euston** 的政府收件原報是 PFS 尚在進行時提交的概念方案。既有發行人原件則記錄後續暫停，正式研究情境仍待核對。 [Euston 原件](https://majorprojects.planningportal.nsw.gov.au/prweb/PRRestService/mp/01/getContent?AttachRef=PDA-49591461%2120230119T024434.317+GMT#page=29)

回開的 7 格為 5 格公開版次待確認、1 格工程情境待核對、1 格 OCR 頁面未讀完。全表仍有 2,517 空格，1,536 格尚未證實只剩資料缺口或主機阻擋。距 50 格增量目標差 50。下一批優先查 58 個產品欄空格，先核對礦場產品與下游產品的原報歸屬，初估 0–3 格，已確認可採納 0 格。

全表雙 CAS 冷重播的六件產物與固定候選逐位元相同，耗時 107.70／107.42 秒，峰值 RSS 477.6／477.3 MiB。另以 PyMuPDF 獨立核對 5 個原件頁。沿用相同應用程式與資料指紋下的四項 Chromium 驗證。正式科學 91 筆、MCDA 鍵 9 個、完整 R1＋S1 兩案。無程式、模組相依或 `tools/` 改動。F2／F4／F5 BLOCKED，F0／F1／F3 NOT_RUN。

[逐格證據](census_annual_product_scope_r316.json.gz) · [輪次摘要](round_summary_r316.json) · [剩餘格清冊](census_remaining_cells_r316.json.gz)
