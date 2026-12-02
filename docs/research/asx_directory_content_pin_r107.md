# F2／F4 歷史 ASX 上市公司清冊釘選

研究者核准在新研究設定 v17 使用 ASX 2026-11-30 清冊內容 SHA `6ccc704a4923a69e3791c6c55ce34ca023d383ce309bd01ff77248fd942e9be1`，並記錄已遺失的取得收據 `03a60bc45d96ebc2aff8d4eb103ec1ac4082b1d6ef65d1740838909d5aa17384`。既有固定清冊及封存研究維持其原有指紋。新的證據模式驗證固定取得清冊中的原網址、成功回應、取得日及長度，再核對 CAS 原件雜湊與 ASX 清冊格式。舊收據 SHA 保留於稽核資料，執行時不建立替代收據。

以既有公開取件流程實際下載 ASX 當期清冊。HTTP 200，106,218 bytes，SHA 為 `45a3cd9d443d10853f44263d9608f8bcb7c78bcf35c67e6778ff612ed9d9f187`。固定版次的記錄為 106,080 bytes。當期回應獨立保存。兩個重播 CAS 目前皆缺固定的 11 月 30 日 CSV。[ASX 原網址](https://www.asx.com.au/asx/research/ASXListedCompanies.csv)

新設定的釘選與缺件判定通過單元測試。實際完整研究驗證在 12.340 秒的建置階段停止，缺件改為固定內容 SHA。F2 與 F4 維持 BLOCKED。舊版 v16 的精確重播仍需原取得收據。F5 維持 BLOCKED。
