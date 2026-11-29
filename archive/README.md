# 存檔的歷史工具與取得設定

第 74 輪將兩支固定 CW0 分析工具及兩份一次性來源取得設定移到此處。原始位元及路徑可從 `8ffd7097dd6d88d9dd208f9fc58cfc60ce31520a` 取回。完整的原路徑、SHA 和處置依據記在 [檔案生命週期](../docs/development/file_lifecycle_r74.csv)。

CW0 baseline 驗證可從儲存庫根目錄執行。使用既存的歷史建置和冷重播結果，寫至新檔。

```bash
PYTHONPATH=src:tools python -B archive/tools/census_web_baseline.py \
  --repository . --current "$CW0_BUILD" --replay "$CW0_REPLAY" \
  --out "$NEW_BASELINE_RECEIPT"
```

投影效能工具依原始路徑載入相鄰的 `engineering_benchmark.py`。將兩支工具從固定 Git ref 還原到同一個暫存目錄，再執行。

```bash
historical_ref=8ffd7097dd6d88d9dd208f9fc58cfc60ce31520a
historical_tools=$(mktemp -d)
git archive "$historical_ref" tools/census_projection_benchmark.py \
  tools/engineering_benchmark.py | tar -xf - -C "$historical_tools"
PYTHONPATH=src:tools python -B "$historical_tools/tools/census_projection_benchmark.py" \
  --repo . --build "$CW0_BUILD" --out "$NEW_BENCHMARK_DIR"
```

核對舊 Yangibana 和 Yttria 的來源取得紀錄時，將 `archive/config/research_profiles/` 下的相應設定傳給 `tools/recover_source_editions.py --bindings`。使用設定所指定的原始清冊與既存 CAS 執行離線 `--verify`。
