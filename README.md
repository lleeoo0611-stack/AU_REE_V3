# AU_REE_V3

The active research entry is SQLite Store schema 5. CAS keeps immutable documents and acquisition evidence. SQLite holds the study, validation history, graph, calculations, work queue and downstream decisions. The [operating guide](docs/development/sqlite_study.md) covers import, intake, replay and private snapshots. Review the [current evidence](docs/development/CURRENT.md), [compatibility inventory](docs/development/sqlite_retirement.md) and [scientific contract](docs/migration/scientific_contract.md) before changing research inputs.

```bash
export PYTHONPATH=.:src
python -m au_ree_v3 research init --database /tmp/study.sqlite
python -m au_ree_v3 research build --database /tmp/study.sqlite
python -m au_ree_v3 research check --database /tmp/study.sqlite
python -m au_ree_v3 research coverage --database /tmp/study.sqlite --model R1 S1
```

This creates an empty study. Use the pinned migration for the historical cohort. The explorer is a private review surface. No formal release is authorized by a successful build.

## Development governance

All human and automated contributions must follow the [AU_REE Development Governance v3.4](docs/development/au_ree_development_governance_v3.4.txt). The [repository instructions for Codex](AGENTS.md) apply across the repository. Use the [pull request template](.github/pull_request_template.md) to record the change's risk and actual verification results. Section 6 defines verification by risk. Section 8.2 defines cohort coverage, evidence outcomes, and yield reporting for production tasks. Section 10 defines the required `Maintenance:` entry and the CI checks for architecture, research profiles, receipts, and reason codes. Section 11 caps the net Python growth under `tools/` at 300 lines per PR. CI validates machine-readable research round summaries in `docs/research/`.

## Historical compatibility

The following commands and counts describe previous releases. The V2 [implementation report](docs/migration/implementation_report.md) is retained for replay. Use the explicit `legacy` dispatcher for historical workflows. The current workflow never consumes exported display files.

## Run migration checks

Use Python 3.11 or later and Git. From the repository root:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
python -m unittest discover -s tests -v
```

Use a separate V2 Git repository containing the three full SHAs in the [baseline manifest](src/au_ree_v3/migration/baselines_v1.json). Commands read pinned Git objects, so the V2 worktree needs no changes. Set `V2_ROOT` to the V2 repository and, when available, `ASSET_LIBRARY` to an exact-byte archive with files named by SHA-256.

```sh
au-ree-v3 migration audit --v2-root "$V2_ROOT" --out work/migration/audit
au-ree-v3 migration verify-crosswalk --v2-root "$V2_ROOT" --out work/migration/crosswalk
au-ree-v3 migration build-golden --v2-root "$V2_ROOT" --out work/migration/golden-review
au-ree-v3 migration verify-baseline --v2-root "$V2_ROOT" \
  --profile archived-census-2026-11-13 --out work/migration/archived-census
au-ree-v3 migration verify-baseline --v2-root "$V2_ROOT" \
  --profile phase22-2026-11-05 --assets "$ASSET_LIBRARY" --out work/migration/phase22
au-ree-v3 migration compare-oracle --expected tests/golden/golden_expected.jsonl \
  --actual work/migration/v3-observations.jsonl --out work/migration/oracle
```

`verify-baseline` and `build-golden` accept optional `--assets`. Archive integrity and source availability have separate receipts. Comparison can be limited with a repeatable `--case-id`. Exit codes 0–4 correspond to `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN`, and `UNMEASURED`. See the [acceptance checks](docs/migration/acceptance.md) for each gate’s evidence requirements.

## Recompute the verified Mt Weld slice

The current resource binding covers the 2024 Mt Weld statement and three resource fields at the 2026-11-13 cutoff. It requires Poppler `pdftotext` and the issuer PDF with the SHA-256 listed in the binding. The replay writes an experimental research release and evidence, a three-column Census projection, and Oracle-ready observations and cells.

```sh
au-ree-v3 replay-resource --bindings config/migration/mt_weld_resource_binding_v1.json \
  --assets "$ASSET_LIBRARY" --database work/migration/mt-weld/store.sqlite \
  --out work/migration/mt-weld --code-commit "$(git rev-parse HEAD)"

AU_REE_REPLAY_ASSETS="$ASSET_LIBRARY" \
  python -m unittest discover -s tests -p 'test_pipeline.py' -v
```

The integration suite uses named Golden cases for independent comparisons and includes two clean replays and source-error isolation. The [temporal evidence audit](docs/migration/temporal/README.md) documents exact-edition cutoff decisions and how to reproduce the frozen row-by-row comparison.

## Compare frozen V2 decision outputs

These checks reuse the fixed 2026-11-05 criteria, matrices and weights. They verify point rankings and deterministic criterion and domain removal. The complete historical source replay has separate acceptance checks.

```sh
au-ree-v3 migration verify-mcda --v2-root "$V2_ROOT" --out work/migration/point-mcda
au-ree-v3 migration verify-sensitivity --v2-root "$V2_ROOT" --out work/migration/leave-out
python tools/recover_archive_configuration.py --v2-root "$V2_ROOT" --out "$ASSET_LIBRARY"
```

## Start the independent 2026-11-28 research baseline

The profile uses Asia/Taipei for the research day. Its project IDs and column headings are pinned to the historical identity contract. Public captures produce new source editions and temporal evidence for V3. Use a separate output directory for each acquisition run and keep the content store at a stable location.

```sh
PROFILE=config/research_profiles/au_ree_2026-11-28.json
au-ree-v3 registry import-projects --v2-root "$V2_ROOT" --profile "$PROFILE" --out work/fresh/registry
au-ree-v3 sources discover --profile "$PROFILE" --out work/fresh/discovery
au-ree-v3 sources acquire --profile "$PROFILE" --store work/fresh/source-store --out work/fresh/acquisition
```

The [fresh baseline report](docs/research/fresh_baseline.md) records the F0–F5 gates and versioned outputs. Historical G0–G5 remain in the migration reports.

The [data yield and comparability report](docs/research/data_yield_comparability.md) records the next immutable candidate, exact-source deltas, the first complete composition panel, and replay commands.

The [ontology, normalization and technical processing report](docs/research/ontology_normalization.md) records the evidence-bound shadow study, same-input ablations, and offline replay from the sealed study archive.

The [Census and website publication report](docs/research/census_web_publication.md) documents the projected 93×51 study, the controlled bilingual website, and the formally authorized release channel.

The `sources combine` command verifies and merges recorded capture runs without another network request. Pass `--manifest` once per capture manifest, the same `--store`, and a new `--out` directory. It preserves original attempts and verifies the linked objects and temporal evidence.

The exact-resource admission command uses the combined source inventory and the reviewed structure bindings. It rechecks capture proofs and serves only the eligible statements within those bindings.

```sh
au-ree-v3 research extract --bindings config/research_profiles/resource_bindings_v1.json \
  --sources work/fresh/acquisition-final/source_manifest.json --assets work/fresh/source-store \
  --database work/fresh/observations/research.sqlite --out work/fresh/observations \
  --code-commit "$(git rev-parse HEAD)"
```

Build the 93×51 Census and the contemporaneous MCDA input assessment in a clean directory:

```sh
au-ree-v3 research build --profile "$PROFILE" \
  --bindings config/research_profiles/resource_bindings_v1.json \
  --sources work/fresh/acquisition-final/source_manifest.json --assets work/fresh/source-store \
  --out work/fresh/build --code-commit "$(git rev-parse HEAD)"
```

Census records the reason for each missing field. Decision panels report insufficient cohorts when governed inputs do not satisfy the locked criteria.

Archive the build candidate and verify it offline. Supply a configured independent replica when performing eventual publication validation.

```sh
au-ree-v3 research archive --profile "$PROFILE" \
  --bindings config/research_profiles/resource_bindings_v1.json \
  --sources work/fresh/acquisition-final/source_manifest.json --build work/fresh/build \
  --store work/fresh/source-store --out work/fresh/releases

au-ree-v3 research replay --offline --release-id "$RELEASE_ID" \
  --release-root work/fresh/releases --store work/fresh/source-store --out work/fresh/replay

au-ree-v3 research rehearse-rollback --release-id "$RELEASE_ID" \
  --previous-release-id "$PREVIOUS_RELEASE_ID" --release-root work/fresh/releases \
  --store work/fresh/source-store --out work/fresh/rollback
```

`research verify` performs the same network-disabled rebuild as `research replay --offline`. Archive candidates and readback results are described in the [D report](docs/research/replay_publication.md).
