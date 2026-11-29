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

## 第 75 輪歷史量測工具

封存的三支工具分別重現 Temporal Gate、Ontology 與 T1 影子量測。從固定 Git 版本還原原路徑及工具間相依，再按原報告的固定輸入重跑。原報告保留當時的命令和結果。

```bash
historical_ref=7a639b2c31272615ad729177e308349130d061eb
historical_checkout=$(mktemp -d)
git worktree add --detach "$historical_checkout" "$historical_ref"
```

- `benchmark_temporal_governance.py` 以固定 V3 參照、Mt Weld 原件及不同輸出目錄執行。工具依其工作樹及 `HEAD` 選定比較端，原路徑復原後可由該工作樹執行。[Temporal Gate 量測](../docs/migration/temporal/README.md)
- `ontology_responsibility.py` 從復原工作樹載入 `engineering_benchmark.py`，指定兩個固定版本的程式匯出目錄。[Ontology 工作量與程式版本](../docs/research/ontology_engineering.md)
- `technical_benchmark.py` 從同一復原工作樹載入 `engineering_benchmark.py`，指定保有原來源清冊和 CAS 的 V3 工作區及固定 `--current-ref`。實驗以歷史 T1 影子用途重建。[T1 指令與原件版本](../docs/research/ontology_engineering.md)
