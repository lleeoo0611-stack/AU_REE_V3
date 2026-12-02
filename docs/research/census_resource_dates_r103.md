# R103 Census 第二優先級與估算日期

以 `7ccf772d89a41d66ac4e0e3947307bbe7f6825a0` 為基準，截日 2026-12-01（Asia/Taipei）。P2 固定 9 案 11 格。Mt Weld 兩個座標格通過，候選主表有值由 1,523 增至 1,525。其餘 9 格保留空白。既有科學候選、SQLite 選值及 MCDA 沿用 R102。[逐格與日期收據](round_summary_r103.json)

Mt Weld 使用 MINEDEX 礦場點 S0001709。既有查核驗證政府版次、發行人 CLD 對應、礦種、擷取 SHA 與 WGS84 軸序，位置用途為候選 Census。Aileron 的官方點仍缺資料集版次證明及代表整個已登錄多礦床專案的證據。

Euston 的發行人附件有獨立可定位的原報列，原件在封存來源清冊外。Avonbank、Fingerboards 已重讀的政府摘要保留於原報證據區，缺同範圍的合格初報。Narraburra、Kennedy、Sandy Mitchell 欠可重播的同聲明原報含量或完整的衍生輸入。Yin 的原件在同一截距有不重疊的含量讀值，新取得的 ASX 副本有不同 SHA，版本分開管理。

估算日期規則已對全 93 案執行。保留可核驗的原報日期。C-30 依原始聲明、同一 SHA、出版者首次公開證據及研究截日保存 `EFFECTIVE_DATE_BY_PUBLICATION` 上界。Circle Valley、Redlings、Splinter Rock 已重播其上界。發行人年報的後續重述、當輪取得時間和別版公告日期分開保存。所有數值、證據比對及科學判定均由既有模組執行。

以 [官方點位核驗範圍 v1](../../config/research_profiles/government_point_scope_v1.json) 執行 `review_government_dataset_points`、`government_point_cells` 與 `validate_government_point_cell`。估算日期可用 `PYTHONPATH=src python -B tools/review_resource_estimate_dates.py --profile config/research_profiles/au_ree_census_evidence_fill_v16.json --sources <固定清冊> --bindings config/research_profiles/resource_bindings_v17.json --geometry config/research_profiles/resource_table_geometry_review_v13.json --assets <CAS> --out <收據> --preserve docs/research/census_original_attribute_coverage_v1.tar.gz f079b0ffd99a38cf1eed3fcb63144c1e0441153a35128e1dcf8a939bfca9f522` 重跑。工具保留各估算範圍的個別結果。

本輪執行雙 CAS 離線的候選主表、點位與日期重播。完整網站匯出及全庫科學重播為 NOT_RUN，正式發布的 F5 為 BLOCKED。
