# R107 ASX 原件與 Census 展示取代驗收

研究截日 2026-12-01（Asia/Taipei）。以 R106 的 1,525 個舊網站有值欄格作為固定比較對象。研究者核准的展示例外以專案、欄位、原值、缺件原因和原件 SHA 一併固定。只有原件仍缺而且舊值仍能讀取時才套用。

| 專案 | ASX 原件 | 擷取核對 |
| --- | --- | --- |
| Mt Craig | [2022-10-13 PDF](https://announcements.asx.com.au/asxpdf/20221013/pdf/45g78nglkzk924.pdf) | 同版，3 個開發階段舊欄值 |
| North Dam | [2023-08-22 PDF](https://announcements.asx.com.au/asxpdf/20230822/pdf/05sw383pbsxv1k.pdf) | 同版，3 個開發階段舊欄值 |
| iTech Eyre | [2023-08-30 PDF](https://announcements.asx.com.au/asxpdf/20230830/pdf/05t8tqxpqh6zr8.pdf) | 同版，3 個開發階段舊欄值 |
| New Goldfield Cape | [2024-03-21 PDF](https://announcements.asx.com.au/asxpdf/20240321/pdf/061qm87971z2zx.pdf) | 同版，3 個開發階段舊欄值 |
| Yttria REE | MarkitDigital、Aspect Huntley、網路封存 | 各回應 SHA 均與固定版次不同，2 格仍缺同版 |
| Mangaroon — Yin | InvestorHub、ASX | 原網址未取得，ASX 回應是另一 SHA，2 格仍缺同版 |
| Brockman、Yangibana | 共用 InvestorHub 摘要、Hastings 年報 | 原網址未取得，年報是另一 SHA，5 格仍缺同版 |

使用現有 `sources intake-public` 取得公開位元組，再由 Census 現有原件擷取重讀。離線建置沿用 R106 指令，加入 `--recovery-intake-sha256 024bbc0cc4778a6172d13b1ea8da7078d621abe0f7caaf8e4f0aa6e5fb5bb81e`；兩個 CAS 各保存四份同版原件與該收據。兩次建置的六個檔案逐位元一致。Chromium 實際候選頁通過。輪次收據保存各次請求、比較結果與重播指紋。[輪次收據](round_summary_r107.json)

展示取代的舊值查閱驗收通過。1,525 個舊值均可查閱，9 格例外保留原值、待查證狀態和所缺 SHA，未核准例外為零。新版有值 844／4,185，核心有值 704／2,684。與 R106 相比，增加 4 個核心開發階段格，91 筆正式值的核對 CSV 逐位元相同。正式發布仍依 F5；目前候選路徑為 `census-standard.html`。

三份替代 PDF 另用現有 `sources jorc --source-manifest` 離線擷取。Hastings 年報抽出 40 列資源表候選，Yttria 與 Mangaroon 各辨識 6 個 Table 1 段落、0 列資源表。這些結果保留各自的 SHA，等同範圍、欄義與科學准入核驗後才可用於新版研究。
