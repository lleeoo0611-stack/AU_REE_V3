# AU REE V3 · SQLite research explorer

Run from the repository root after importing or building the study. Use a new private output directory for each build.

```sh
au-ree-v3 research site --database work/study.sqlite --out work/private-review
python -m http.server 8000 --bind 127.0.0.1 --directory work/private-review
```

Open <http://127.0.0.1:8000/>. Avoid serving the repository or database directory. Keep this snapshot private. The bundle contains research data. It grants no publication rights. No credentials, document URLs, attachments, source passages or CAS paths are required. The SHA checks detect corruption. They cannot authenticate an untrusted replacement of the whole bundle.

The browser verifies the versioned JSON and Excel digests against `data/snapshot.json`. It queries a read-only projection of the Store. Project details include previous statements and direct evidence links. The filter selects observations within a status, while the details retain the project's full history. Resource and mineral views list each observation separately. Changing the display unit preserves the original precision in the evidence panel. Material calculations identify missing inputs and experimental outputs. Graph navigation does not grant comparison eligibility. The GIS table retains point role and CRS, and the outline displays Australian WGS84 positions only. MCDA details show weights, input lineage and sensitivity results. CSV uses visible fields and the full filtered result. Excel includes all exported observations as text for precision and formula safety.

Data Quality includes the SQLite coverage report, a physical indicator view and a drilldown for every project. Select both a dimension and a group on the indicator view to recalculate the denominator. Projects may belong to more than one group. Each contributes once per indicator. The matched counts include candidates and experimental readings. Check semantic completeness, the observation badges and model eligibility separately. The historical baseline uses the same unit and purpose filters. The task distribution uses the original pinned task population. Model suggestions retain a model and feature-set identifier and never supply a research value.

The Excel workbook includes summary metrics, member keys, formula paths, per-group coverage, per-project inputs, task distribution, decision eligibility and shadow labels. Read the per-project rows or open the corresponding evidence view to investigate an exclusion. A dash indicates missing evidence or a quantity that does not apply. A zero denominator is reported as unavailable.

Run the desktop and mobile checks with local Playwright and Chromium. Each browser test intercepts its requests locally. The real test expects a migrated study with material checks, coordinates, comparison results and indicators.

```sh
node web/tests/explorer.mjs
node web/tests/explorer.mjs work/private-review
```

## Historical website replay

The two earlier views are retained in `archive.html` and `census-standard.html` for historical regression and authorized replay. They are excluded from SQLite snapshots. The historical adapter rebuilds the old index from `archive.html`.

The static app uses the existing 93×51 Census contract and files under `data/releases/<id>/`. It checks the digest and release identity of each file before displaying a version. The default mode reads `data/latest.json`. The controlled preview mode reads `data/preview.json` after the user opens `?preview=1`. Both modes support `release`, `tab`, and `project` URL parameters. The app checks for a new version every 10 minutes while visible. Set `refresh=0` to disable polling or use a value between 5 and 60 minutes.

Work on the copy produced by the V3 site build, where the static files and the verified data appear together. For local use serve this assembled directory over HTTP.

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory work/census-web/preview
```

Open `http://127.0.0.1:8000/?preview=1` for a candidate and the same path without the query for formal data. On a GitHub Pages project site, paths are relative to the site subdirectory. Web Crypto uses HTTPS on remote origins.

The supplied `rare-earth-projects_v8_2026-07-20.zip` informed the map filter sidebar, grouped element comparison and language controls. Its inline data, identifiers and external basemap dependencies are outside this application. The reference ZIP SHA-256 is `f289607b17bb5839eaa8db224495e45ca47ca63c156262f1d835b2721460b8b0`.

The Australia outline is Natural Earth public domain [1:110m, release 5.1.2](https://github.com/nvkelso/natural-earth-vector/blob/v5.1.2/geojson/ne_110m_admin_0_countries.geojson). Its file records the upstream SHA. Qualified site and deposit points come from the separate research GIS package.

Browser CI uses versioned synthetic data. To exercise two real candidate exports locally, use the candidate data directory that has both releases. The browser test serves the package through Playwright interception without exposing the candidate preview on a port. The test verifies the downloaded CSV digest against the input file.

```sh
cd web
npm ci
npx --no-install playwright install chromium
npm test
node tests/browser.mjs ../work/census-web/preview/data
```
