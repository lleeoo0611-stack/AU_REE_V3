"""Command-line entry point for research and migration verification."""

from argparse import ArgumentParser
import json
import os
from pathlib import Path
import sys

from . import web_release_cli

EXIT_CODES = {"PASS": 0, "FAIL": 1, "BLOCKED": 2, "NOT_RUN": 3, "UNMEASURED": 4}


def main(argv: list[str] | None = None) -> int:
    cache_root = os.environ.get("AU_REE_V3_PDF_CACHE")
    if not cache_root:
        return _run(argv)

    from .pdf_parse_cache import using_pdf_parse_cache

    with using_pdf_parse_cache(Path(cache_root)) as cache:
        result = _run(argv)
        if report := os.environ.get("AU_REE_V3_PDF_CACHE_REPORT"):
            payload = {"statistics": cache.statistics(), "inventory": cache.inventory()}
            Path(report).write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        return result


def _run(argv: list[str] | None = None) -> int:
    parser = ArgumentParser(prog="au-ree-v3")
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay-resource", help="Replay a reviewed exact-source resource binding")
    replay.add_argument("--bindings", type=Path, required=True)
    replay.add_argument("--assets", type=Path, required=True)
    replay.add_argument("--database", type=Path, required=True)
    replay.add_argument("--out", type=Path, required=True)
    replay.add_argument("--code-commit", required=True, help="Full commit SHA of the code used")
    registry = commands.add_parser("registry", help="Verify the fixed research cohort")
    registry_commands = registry.add_subparsers(dest="operation", required=True)
    verify_registry = registry_commands.add_parser("import-projects", help="Verify the pinned project registry")
    verify_registry.add_argument("--v2-root", type=Path, required=True)
    verify_registry.add_argument("--profile", type=Path, required=True)
    verify_registry.add_argument("--out", type=Path, required=True)

    sources = commands.add_parser("sources", help="Discover and capture public source editions")
    source_commands = sources.add_subparsers(dest="operation", required=True)
    for operation, timeout in (("discover", 12), ("acquire", 20)):
        command = source_commands.add_parser(operation)
        command.add_argument("--profile", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
        command.add_argument("--workers", type=int, default=4)
        command.add_argument("--timeout", type=int, default=timeout)
        command.add_argument("--per-project-limit", type=int, default=2)
        if operation == "acquire":
            command.add_argument("--store", type=Path, required=True, help="Content-addressed source store")
            command.add_argument("--replica", type=Path, help="Optional independent replica location")

    combine = source_commands.add_parser("combine", help="Combine immutable public capture runs")
    combine.add_argument("--profile", type=Path, required=True)
    combine.add_argument("--manifest", type=Path, action="append", required=True)
    combine.add_argument("--out", type=Path, required=True)
    combine.add_argument("--store", type=Path, required=True)
    combine.add_argument("--replica", type=Path)
    combine.add_argument("--prior-cutoff", help="Revalidate an earlier fixed source manifest under a sealed study")
    readback = source_commands.add_parser("restore-cas", help="Restore exact CAS objects from a frozen source manifest and V2 archive")
    for argument in ("manifest", "store", "out", "v2-root"):
        readback.add_argument(f"--{argument}", type=Path, required=True)
    readback.add_argument("--manifest-sha256", required=True)
    issuer_pack = source_commands.add_parser("acquire-issuer-pack", help="Capture and replay the issuer-originals cohort")
    for argument in ("profile", "manifest", "out", "store"):
        issuer_pack.add_argument(f"--{argument}", type=Path, required=True)
    issuer_pack.add_argument("--located", type=Path, help="Exact official PDF URLs independently discovered in public indexes")
    issuer_pack.add_argument("--replay-pack", type=Path, help="Replay a previously recorded source pack without network")
    issuer_pack.add_argument("--workers", type=int, default=4)
    issuer_pack.add_argument("--timeout", type=int, default=20)
    intake = source_commands.add_parser("intake-public", help="Capture public catalogues and render declared pages")
    for argument in ("plan", "store", "out"):
        intake.add_argument(f"--{argument}", type=Path, required=True)
    intake.add_argument("--chromium", help="Path to an installed Chromium executable")
    intake.add_argument("--replay-sha256", help="Read only the pinned intake receipt and objects from CAS")
    intake.add_argument("--capture-sha256", action="append", default=[], help="Reuse an exact source or GIS capture receipt in CAS")
    intake.add_argument("--issuer-pack", type=Path, help="Reuse exact recorded publisher responses from CAS")
    intake.add_argument("--http-backend", choices=("standard", "scrapling"), default="standard")
    intake.add_argument("--timeout", type=int, help="Per-request timeout in seconds, up to 180 (default: 15)")
    intake.add_argument("--workers", type=int, default=1, help="Concurrent public host lanes")
    intake.add_argument("--min-interval", type=float, default=0, help="Seconds between requests to any one host")
    intake.add_argument("--retry-attempts", type=int, default=2, help="Total attempts for transient errors")
    intake.add_argument("--checkpoint", action="store_true", help="Save completed rows and a pinned checkpoint in CAS")
    intake.add_argument("--resume-sha256", help="Continue a matching checkpoint without refetching completed rows")
    links = source_commands.add_parser("discover-links", help="Parse source leads from pinned public intake HTML")
    for argument in ("plan", "store", "out"):
        links.add_argument(f"--{argument}", type=Path, required=True)
    links.add_argument("--intake-sha256", required=True)
    catalogue = source_commands.add_parser("discover-catalogue", help="Discover and review public HTML and API locators offline")
    for argument in ("plan", "store", "out"):
        catalogue.add_argument(f"--{argument}", type=Path, required=True)
    catalogue.add_argument("--intake-sha256", required=True)
    catalogue.add_argument("--select", action="append", default=[], help="Exact discovered URL to include in a reviewed download plan")
    crawl = source_commands.add_parser("crawl-public", help="Follow declared public catalogue links in bounded batches")
    for argument in ("plan", "store", "out"):
        crawl.add_argument(f"--{argument}", type=Path, required=True)
    crawl.add_argument("--max-depth", type=int, default=1)
    crawl.add_argument("--max-pages", type=int, default=30)
    crawl.add_argument("--workers", type=int, default=4)
    crawl.add_argument("--min-interval", type=float, default=1)
    crawl.add_argument("--http-backend", choices=("standard", "scrapling"), default="standard")
    crawl.add_argument("--replay-sha256", help="Replay all sealed waves without network")
    crawl.add_argument("--resume", action="store_true", help="Resume checkpoints in the same output directory")
    jorc = source_commands.add_parser("jorc", help="Collect public JORC PDFs and export exact-source research candidates")
    for argument in ("profile", "store"):
        jorc.add_argument(f"--{argument}", type=Path, required=True)
    jorc.add_argument("--out", "--output-dir", type=Path, required=True)
    jorc.add_argument("--tickers", help="Comma-separated registered ASX codes")
    jorc.add_argument("--ticker-file", type=Path, default=Path("config/ree_tickers.txt"))
    jorc.add_argument("--limit", type=int, default=5, help="Maximum PDFs per ticker")
    jorc.add_argument("--as-of", help="Catalogue query day in Asia/Taipei (YYYY-MM-DD)")
    jorc.add_argument("--publisher-http-backend", choices=("standard", "scrapling"), default="standard",
                      help="Optional HTTP transport for the declared issuer catalogues")
    mode = jorc.add_mutually_exclusive_group()
    mode.add_argument("--source-manifest", "--skip-scrape", type=Path, help="Parse an existing V3 manifest and CAS offline")
    mode.add_argument("--publisher-plan", type=Path, help="Additional declared issuer-site catalogues")
    inventory = source_commands.add_parser("inventory", help="Inspect verified captured source content")
    for argument in ("manifest", "store", "out"):
        inventory.add_argument(f"--{argument}", type=Path, required=True)
    inventory.add_argument("--profile", type=Path)
    inventory.add_argument("--baseline-criteria", type=Path)
    inventory.add_argument("--alternate-manifest", type=Path, action="append", default=[])
    inventory.add_argument("--workers", type=int, default=2)
    inventory.add_argument("--ocr-model", type=Path)
    index = source_commands.add_parser("index-evidence", help="Index exact-edition document text for candidate review")
    for argument in ("manifest", "store", "out"):
        index.add_argument(f"--{argument}", type=Path, required=True)
    search = source_commands.add_parser("search-evidence", help="Retrieve located candidates from the source index")
    search.add_argument("--index", type=Path, required=True)
    search.add_argument("--purpose", required=True)
    search.add_argument("--out", type=Path, required=True)
    search.add_argument("--query")
    search.add_argument("--project-id")
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--strategy", choices=("bm25", "oxide-table"), default="bm25")

    geography = commands.add_parser("geography", help="Verify official spatial evidence")
    geo_commands = geography.add_subparsers(dest="operation", required=True)
    tenements = geo_commands.add_parser("tenements", help="Locate exact-edition WA legal boundaries")
    for argument in ("bindings", "sources", "store", "out"):
        tenements.add_argument(f"--{argument}", type=Path, required=True)
    infrastructure = geo_commands.add_parser("infrastructure", help="Evaluate the site and layer evidence for I1–I4")
    for argument in ("tenements", "sources", "out"):
        infrastructure.add_argument(f"--{argument}", type=Path, required=True)
    native_points = geo_commands.add_parser("review-native", help="Review exact state government location candidates")
    for argument in ("bindings", "baseline-manifest", "baseline-assets", "probe-manifest", "probe-assets", "out"):
        native_points.add_argument(f"--{argument}", type=Path, required=True)
    historical_points = geo_commands.add_parser("replay-historical-points", help="Recover archived native government point lookups")
    historical_points.add_argument("--v2-root", type=Path, required=True)
    historical_points.add_argument("--store", type=Path, required=True, help="Content-addressed capture store")
    historical_points.add_argument("--prior", type=Path, help="Replay a prior receipt offline with the same raw captures")
    historical_points.add_argument("--out", type=Path)

    research = commands.add_parser("research", help="Build and verify the fresh research profile")
    research_commands = research.add_subparsers(dest="operation", required=True)
    web_release_cli.add_commands(research_commands)
    extract = research_commands.add_parser("extract", help="Extract and govern fresh resource observations")
    extract.add_argument("--bindings", type=Path, required=True)
    extract.add_argument("--sources", type=Path, required=True)
    extract.add_argument("--assets", type=Path, required=True)
    extract.add_argument("--database", type=Path, required=True)
    extract.add_argument("--out", type=Path, required=True)
    extract.add_argument("--code-commit", required=True)
    route = research_commands.add_parser("route-source-work", help="Reread pinned discovery leads in exact V3 originals")
    for argument in ("profile", "queue", "recovery-receipt", "sources", "assets", "bindings", "out"):
        route.add_argument(f"--{argument}", type=Path, required=True)
    native = research_commands.add_parser("bind-native-tables", help="Bind exact native PDF table quantities as candidates")
    for argument in ("profile", "inventory", "inventory-receipt", "sources", "assets", "out"):
        native.add_argument(f"--{argument}", type=Path, required=True)
    native.add_argument("--prior-binding", type=Path, help="Pinned previous binding directory to close each unresolved case")
    native.add_argument("--located-only", action="store_true", help="Keep structure work outside the comparable located-cell run")
    historical_lanes = research_commands.add_parser("replay-historical-tables", help="Reread old table locators against exact V3 originals")
    for argument in ("v2-root", "sources", "assets"):
        historical_lanes.add_argument(f"--{argument}", type=Path, required=True)
    historical_lanes.add_argument("--out", type=Path)
    cohort_recovery = research_commands.add_parser("recover-historical-cohort", help="Recover original evidence throughout the fixed Census")
    for argument in ("v2-root", "profile", "sources", "assets", "historical-assets", "database", "out"):
        cohort_recovery.add_argument(f"--{argument}", type=Path, required=True)
    cohort_recovery.add_argument("--geography", type=Path, nargs=2, metavar=("RECEIPT", "STORE"))
    cohort_audit = research_commands.add_parser("audit-cohort-admission", help="Audit evidence gates for recovered Census cells")
    for argument in ("recovery", "database", "baseline-recovery", "baseline-build", "current-build", "out"):
        cohort_audit.add_argument(f"--{argument}", type=Path, required=True)
    for argument in ("baseline-display", "current-display", "statement-review", "numeric-review", "baseline-audit",
                     "fixed-cohort", "fixed-historical-assets"):
        cohort_audit.add_argument(f"--{argument}", type=Path)
    cohort_audit.add_argument("--route-evidence", type=Path, action="append", default=[],
                              help="Attach a pinned text or geography gate replay (repeatable)")
    cohort_audit.add_argument("--audit-originals", type=Path, nargs=2, metavar=("MANIFEST", "STORE"),
                              help="Rebind archived quote markers to exact original PDF pages")
    cohort_audit.add_argument("--reread-profile", type=Path,
                              help="Scan exact original documents independently of archived quote markers")
    cohort_audit.add_argument("--reread-ocr-model", type=Path,
                              help="Optionally inspect blank PDF pages using an exact local Tesseract model")
    build = research_commands.add_parser("build", help="Build the fresh Census and decision inputs")
    build.add_argument("--profile", type=Path, required=True)
    build.add_argument("--bindings", type=Path, required=True)
    build.add_argument("--sources", type=Path, required=True)
    build.add_argument("--assets", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--code-commit", required=True)
    display = research_commands.add_parser("build-display", help="Compile exact display-only evidence for a research candidate")
    for argument in ("profile", "columns", "research-build", "release-root", "sources", "assets", "bindings", "out"):
        display.add_argument(f"--{argument}", type=Path, required=True)
    display.add_argument("--release-id", required=True)
    display.add_argument("--forecast", type=Path, nargs=2, metavar=("BINDINGS", "ORACLE"))
    display.add_argument("--reported-resources", action="store_true", help="Include source-bound unselected resource values for display")
    display.add_argument("--historical-tables", type=Path, metavar="V2_ROOT", help="Include original historical table candidates")
    display.add_argument("--historical-cohort", type=Path, nargs=2, metavar=("RECEIPT", "SQLITE"),
                         help="Include exact native resource values reread across the historical Census")
    display.add_argument("--table-geometry-review", type=Path,
                         help="Replay reviewed exact PDF geometry as candidate quantities")
    display.add_argument("--resource-statement-review", type=Path,
                         help="Bind statement qualifiers to the exact historical cohort row")
    display.add_argument("--geography", type=Path, nargs=3, metavar=("BINDINGS", "MANIFEST", "STORE"))
    display.add_argument("--geography-base", type=Path, help="Exact parent source manifest for an expanded candidate")
    display.add_argument("--web-out", type=Path, help="Write an immutable candidate web release with the same verified display")
    display.add_argument("--diagnostics", type=Path, help="Attach the exact candidate Census diagnostics to the web export")
    display.add_argument("--compact-mcda", action="store_true", help="Export current and strict comparisons with a numeric annex")
    export_web = research_commands.add_parser("export-web", help="Export immutable candidate web data")
    for argument in ("profile", "research-build", "out"):
        export_web.add_argument(f"--{argument}", type=Path, required=True)
    export_web.add_argument("--release-id", required=True)
    export_web.add_argument("--release-root", type=Path, help="Exact archive index for a frozen candidate ID")
    export_web.add_argument("--mode", choices=("candidate",), default="candidate")
    export_web.add_argument("--diagnostics", type=Path, help="Attach the exact candidate Census diagnostics to the web export")
    export_web.add_argument("--compact-mcda", action="store_true", help="Export current and strict comparisons with a numeric annex")
    verify_web = research_commands.add_parser("verify-web", help="Check a web release's files, hashes and lineage")
    verify_web.add_argument("--data", type=Path, required=True)
    verify_web.add_argument("--release-id")
    verify_web.add_argument("--manifest-sha256")
    verify_web.add_argument("--out", type=Path)
    compare = research_commands.add_parser("compare", help="Audit the Census and decision delta between two V3 builds")
    for argument in ("baseline", "current", "out"):
        compare.add_argument(f"--{argument}", type=Path, required=True)
    compare.add_argument("--baseline-release-id")
    compare.add_argument("--current-release-id")
    compare.add_argument("--release-root", type=Path)
    compare.add_argument("--store", type=Path, help="Content-addressed archive storage")
    compare.add_argument("--replay-run", type=Path, action="append", default=[])
    compare.add_argument("--decision-policy-transition", nargs=2, metavar=("BASELINE_SHA256", "CURRENT_SHA256"))
    compare.add_argument("--cutoff-transition", nargs=2, metavar=("OLD_DAY", "NEW_DAY"))
    compare.add_argument("--net-change-only", action="store_true",
                         help="Report measured comparative gain without the historical ten-key target")
    milestones = research_commands.add_parser("review-development", help="Verify exact-edition development events")
    for argument in ("profile", "manifest", "assets", "bindings", "out"):
        milestones.add_argument(f"--{argument}", type=Path, required=True)
    semantic = research_commands.add_parser("semantic-audit", help="Measure resource evidence and semantic ablations")
    for argument in ("profile", "baseline", "sources", "assets", "out"):
        semantic.add_argument(f"--{argument}", type=Path, required=True)
    semantic.add_argument("--reread-bindings", type=Path)
    technical = research_commands.add_parser("technical-pilot", help="Compare source-bound shadow process measurements")
    for argument in ("profile", "sources", "assets", "bindings", "out"):
        technical.add_argument(f"--{argument}", type=Path, required=True)
    technical.add_argument("--oracle", type=Path)
    archive = research_commands.add_parser("archive", help="Archive a fresh research candidate by exact bytes")
    for argument in ("profile", "bindings", "sources", "build", "store", "out"):
        archive.add_argument(f"--{argument}", type=Path, required=True)
    archive.add_argument("--repository", type=Path, default=Path.cwd())
    _replica_options(archive)

    for operation in ("replay", "verify", "rehearse-rollback", "replicate", "restore"):
        command = research_commands.add_parser(operation)
        command.add_argument("--release-root", type=Path, required=True)
        command.add_argument("--release-id", required=True)
        command.add_argument("--store", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
        if operation == "replay":
            command.add_argument("--offline", action="store_true", required=True)
        if operation == "rehearse-rollback":
            command.add_argument("--previous-release-id", required=True)
        if operation == "replicate":
            _replica_options(command)
        if operation == "restore":
            command.add_argument("--replica-s3-config", type=Path, required=True)

    _census_options(commands)

    migration = commands.add_parser("migration", help="Audit and verify fixed V2 references")
    operations = migration.add_subparsers(dest="operation", required=True)
    for name in ("audit", "build-golden", "verify-crosswalk", "verify-baseline", "verify-mcda", "verify-sensitivity"):
        operation = operations.add_parser(name)
        operation.add_argument("--v2-root", type=Path, required=True)
        operation.add_argument("--out", type=Path, required=True)
        if name in {"build-golden", "verify-baseline"}:
            operation.add_argument("--assets", type=Path)
        if name == "verify-baseline":
            operation.add_argument("--profile", required=True, choices=(
                "archived-census-2026-11-13", "phase22-2026-11-05",
            ))

    temporal = operations.add_parser("audit-temporal", help="Audit Golden time evidence without changing expectations")
    temporal.add_argument("--v2-root", type=Path, required=True)
    temporal.add_argument("--expected", type=Path, required=True)
    temporal.add_argument("--oracle-manifest", type=Path, required=True)
    temporal.add_argument("--out", type=Path, required=True)
    oracle = operations.add_parser("compare-oracle")
    oracle.add_argument("--expected", type=Path, required=True)
    oracle.add_argument("--actual", type=Path, required=True)
    oracle.add_argument("--out", type=Path, required=True)
    oracle.add_argument("--case-id", action="append", help="Limit the comparison to this case (repeatable)")
    args = parser.parse_args(argv)
    operation = getattr(args, "operation", args.command)
    try:
        if args.command == "replay-resource":
            from .application import replay as replay_resource
            result = replay_resource(args.bindings, args.assets, args.database, args.out, code_commit=args.code_commit)
        elif args.command == "registry":
            from .migration.project_registry import verify_reference
            result = verify_reference(args.v2_root, args.profile, args.out)
        elif args.command == "sources":
            result = _run_sources(args)
        elif args.command == "geography":
            result = _run_geography(args)
        elif args.command == "research":
            result = _run_research(args)
        elif args.command == "census":
            return _run_census(args)
        else:
            result = _run_migration(args)
    except (OSError, ValueError) as error:
        print(f"{operation}: {error}", file=sys.stderr)
        return 1
    if args.out is None:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return EXIT_CODES[result["status"]]
    response = {"operation": operation, "status": result["status"], "receipt_directory": str(args.out)}
    for key in ("reason", "release_id", "gates", "F4", "F5", "receipt_sha256", "captured_entries", "total_entries", "parsed_pages", "pdf_leads", "catalogue_leads"):
        if key in result:
            response[key] = result[key]
    print(json.dumps(response, ensure_ascii=False))
    return EXIT_CODES[result["status"]]


def _census_options(commands):
    census = commands.add_parser("census", help="Build or export the versioned Census display")
    census_commands = census.add_subparsers(dest="operation", required=True)
    display_standard = census_commands.add_parser("build-display-standard")
    for name in ("website", "sources", "previous-display", "assets", "out"):
        display_standard.add_argument(f"--{name}", type=Path, required=True)
    display_standard.add_argument("--geography", type=Path, help="Pinned R103 candidate coordinate proof")
    display_standard.add_argument("--recovery-intake-sha256", action="append", help="Exact public intake receipt for restored PDFs (repeatable)")
    display_standard.add_argument("--disclosure-bundle-sha256", help="CAS-pinned supplemental public disclosure manifest")
    trial = census_commands.add_parser("evaluate-rule-trial", help="Replay the fixed Census evidence rule experiment")
    for name in ("baseline", "sources", "assets", "out"):
        trial.add_argument(f"--{name}", type=Path, required=True)
    refresh = census_commands.add_parser("refresh-sources", help="Reacquire missing registered editions into CAS")
    refresh.add_argument("--review-all", action="store_true", help="Recheck every URL at the acquisition cutoff")
    for name in ("sources", "assets", "out"):
        refresh.add_argument(f"--{name}", type=Path, required=True)
    binding = ArgumentParser(add_help=False)
    for name in ("baseline", "sources", "assets", "out"):
        binding.add_argument(f"--{name}", type=Path, required=True)
    binding.add_argument("--ocr-budget", type=int, help="Optional cap for a diagnostic replay; by default read all candidate pages")
    binding.add_argument("--ocr-cache", type=Path, help="Versioned page OCR readback cache")
    binding.add_argument("--government-requery-sha256", help="Pinned Census government-layer requery transcript")
    binding.add_argument("--reopen-from", type=Path, help="Recheck every gap using the parent location archive")
    binding.add_argument("--settle-open", action="store_true", help="Reconcile only open checkpoint keys to a fixed point")
    binding.add_argument("--positioned-ocr-sha256", help="CAS digest of the pinned positioned OCR word inventory")
    binding.add_argument("--refresh-sha256", help="Replay a CAS-pinned source refresh")
    binding.add_argument("--checkpoint", type=Path, help="Resume from the previous immutable binding candidate")
    binding.add_argument("--publication-intake-sha256", action="append", default=[],
                         help="Exact public announcement index intake receipt in CAS (repeatable)")
    census_commands.add_parser("bind-evidence-loop", parents=[binding], help="Run the governed Census binding iteration")
    complete = census_commands.add_parser("complete", parents=[binding], help="Resolve all open Census fields from a checkpoint")
    complete.add_argument("--database", type=Path, required=True, help="Read-only research SQLite for shadow training")
    complete.add_argument("--discovery-sha256", help="Frozen link and edition catalogue (offline)")
    complete.add_argument("--claims-sha256", help="Optional CAS digest of the archived V2 claims (weak labels only)")
    for flag in ("all-projects", "all-fields", "discover-sources", "refresh-existing", "replay-originals",
                 "rebuild-evidence", "recalculate-all", "train-extraction", "until-exhausted"):
        complete.add_argument("--"+flag, action="store_true", required=True)
    requery = census_commands.add_parser("requery-government-layers", help="Capture identical registered public layer queries")
    requery.add_argument("--baseline", type=Path, required=True, help="Immutable Census binding candidate directory")
    requery.add_argument("--assets", type=Path, required=True, help="Content-addressed output store")
    requery.add_argument("--out", type=Path, required=True, help="Output transcript JSON")
    legacy = census_commands.add_parser("export-legacy51")
    legacy.add_argument("--migration", type=Path, required=True)
    legacy.add_argument("--out", type=Path, required=True)
    census.add_argument("--repository", type=Path, default=Path.cwd())


def _run_census(args):
    if args.operation == "refresh-sources":
        from .source_refresh import refresh_sources
        print(json.dumps(refresh_sources(args.sources, args.assets, args.out, review_all=args.review_all)))
        return 0
    from .census_display_standard import compile_standard, legacy_export

    if args.operation == "requery-government-layers":
        from .census_government_requery import requery_from_candidate
        result = requery_from_candidate(args.baseline, args.assets, args.out)
        print(json.dumps(result))
        return EXIT_CODES[result["status"]]
    if args.operation == "export-legacy51":
        legacy_export(args.migration, args.repository / "config/research_profiles", args.out)
        return 0
    if args.operation == "complete":
        from .census_completion import complete
        receipt = complete(args)
    elif args.operation == "bind-evidence-loop":
        from .census_binding_run import run_census_binding_loop
        receipt = run_census_binding_loop(args.repository, args.baseline, args.sources, args.assets, args.out,
                                          args.ocr_budget, args.checkpoint, args.publication_intake_sha256, args.ocr_cache,
                                          args.government_requery_sha256, args.settle_open, args.positioned_ocr_sha256, args.reopen_from, args.refresh_sha256)
    elif args.operation == "evaluate-rule-trial":
        from .census_rule_trial_run import run_census_rule_trial
        receipt = run_census_rule_trial(args.repository, args.baseline, args.sources, args.assets, args.out)
    else:
        receipt = compile_standard(args.repository, args.website, args.sources, args.previous_display,
                                   args.assets, args.out, args.geography, args.recovery_intake_sha256,
                                   args.disclosure_bundle_sha256)
    print(json.dumps({"candidate_id": receipt["candidate_id"], "acceptance": receipt["acceptance"]}))
    return max(EXIT_CODES[status] for status in receipt["acceptance"].values())


def _replica_options(parser) -> None:
    storage = parser.add_mutually_exclusive_group()
    storage.add_argument("--replica", type=Path, help="Local copy for readback or rehearsal")
    storage.add_argument("--replica-s3-config", type=Path, help="Authenticated remote replica configuration")
    parser.add_argument("--replica-failure-domain", help="Optional receipt label for the replica")


def _run_sources(args) -> dict:
    from .sources import acquire_sources, combine_acquisition, discover_sources

    if args.operation == "restore-cas":
        from .source_readback import restore_source_readback

        return restore_source_readback(args.manifest, args.manifest_sha256, args.store, args.out, args.v2_root)
    if args.operation == "intake-public":
        from .public_source_intake import DEFAULT_TIMEOUT_SECONDS, intake_public_sources

        return intake_public_sources(args.plan, args.store, args.out, replay=args.replay_sha256,
                                     chromium=args.chromium, capture_shas=args.capture_sha256, issuer_pack=args.issuer_pack,
                                     http_backend=args.http_backend, workers=args.workers, min_interval=args.min_interval,
                                     timeout=args.timeout if args.timeout is not None else DEFAULT_TIMEOUT_SECONDS,
                                     retry_attempts=args.retry_attempts, checkpoint=args.checkpoint, resume=args.resume_sha256)
    if args.operation == "discover-links":
        from .source_link_discovery import discover_pdf_links

        return discover_pdf_links(args.plan, args.store, args.out, intake_sha256=args.intake_sha256)
    if args.operation == "discover-catalogue":
        from .source_link_discovery import discover_public_catalogues

        return discover_public_catalogues(args.plan, args.store, args.out, intake_sha256=args.intake_sha256,
                                          selected=args.select)
    if args.operation == "crawl-public":
        from .public_catalogue_walk import walk_public_catalogues

        return walk_public_catalogues(args.plan, args.store, args.out, max_depth=args.max_depth,
                                      max_pages=args.max_pages, workers=args.workers, min_interval=args.min_interval,
                                      http_backend=args.http_backend, replay=args.replay_sha256, resume=args.resume)
    if args.operation == "jorc":
        from .asx_jorc import load_tickers, run_jorc_pipeline

        return run_jorc_pipeline(args.profile, args.store, args.out, codes=load_tickers(args.tickers, args.ticker_file),
                                 limit=args.limit, as_of=args.as_of, source_manifest=args.source_manifest,
                                 publisher_plan=args.publisher_plan, publisher_http_backend=args.publisher_http_backend)
    if args.operation == "acquire-issuer-pack":
        from .issuer_originals import acquire_issuer_pack

        return acquire_issuer_pack(args.profile, args.manifest, args.out, store=args.store,
                                   located_path=args.located, replay_pack=args.replay_pack, workers=args.workers,
                                   timeout=args.timeout)
    if args.operation in {"index-evidence", "search-evidence"}:
        from .candidate_search import build_candidate_index, search_candidates

        if args.operation == "index-evidence":
            return build_candidate_index(args.manifest, args.store, args.out)
        return search_candidates(args.index, args.purpose, args.out, query=args.query,
                                 project_id=args.project_id, limit=args.limit, strategy=args.strategy)
    if args.operation == "inventory":
        from .source_inventory import inventory_sources

        return inventory_sources(args.manifest, args.store, args.out, profile_path=args.profile,
                                 baseline_criteria=args.baseline_criteria,
                                 alternate_manifests=tuple(args.alternate_manifest), workers=args.workers,
                                 ocr_model=args.ocr_model)
    if args.operation == "combine":
        return combine_acquisition(args.profile, args.manifest, args.out, store=args.store, replica=args.replica,
                                   prior_cutoff=args.prior_cutoff)
    limits = {"workers": args.workers, "timeout": args.timeout, "per_project_limit": args.per_project_limit}
    if args.operation == "discover":
        return discover_sources(args.profile, args.out, **limits)
    return acquire_sources(args.profile, args.out, store=args.store, replica=args.replica, **limits)


def _run_geography(args) -> dict:
    from .geography import evaluate_infrastructure_candidates, inventory_tenements

    if args.operation == "infrastructure":
        return evaluate_infrastructure_candidates(args.tenements, args.sources, args.out)
    if args.operation == "review-native":
        from .native_geography import review_native_locations

        return review_native_locations(args.bindings, args.baseline_manifest, args.baseline_assets,
                                       args.probe_manifest, args.probe_assets, args.out)
    if args.operation == "replay-historical-points":
        from .official_geography import replay_historical_points

        _reference_receipt_path(args)
        prior = json.loads(args.prior.read_bytes()) if args.prior else None
        return _write_reference_receipt(args, replay_historical_points(args.v2_root, args.store, prior=prior))
    return inventory_tenements(args.bindings, args.sources, args.store, args.out)


def _reference_receipt_path(args):
    if args.out is not None and args.out.resolve().is_relative_to(args.v2_root.resolve()):
        raise ValueError("Write review receipts outside the V2 reference checkout")


def _write_reference_receipt(args, result):
    if args.out is not None:
        from .contracts import canonical_json

        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as destination:
            destination.write(canonical_json(result) + "\n")
    return result


def _run_research(args) -> dict:
    if args.operation in web_release_cli.OPERATIONS:
        return web_release_cli.run(args)
    if args.operation == "replay-historical-tables":
        from .native_table_work import replay_legacy_source_lanes

        _reference_receipt_path(args)
        return _write_reference_receipt(args, replay_legacy_source_lanes(
            v2_root=args.v2_root, sources=args.sources, assets=args.assets,
        ))
    if args.operation == "recover-historical-cohort":
        from .native_table_work import recover_historical_cohort

        _reference_receipt_path(args)
        if args.out.exists() or args.out.resolve() == args.database.resolve():
            raise ValueError("Cohort recovery requires a distinct new receipt")
        return _write_reference_receipt(args, recover_historical_cohort(
            v2_root=args.v2_root, profile=args.profile, sources=args.sources, assets=args.assets,
            historical_assets=args.historical_assets, database=args.database, geography=args.geography,
        ))
    if args.operation == "audit-cohort-admission":
        from .cohort_admission import audit_cohort_admission

        result = audit_cohort_admission(
            recovery=args.recovery, database=args.database, baseline_recovery=args.baseline_recovery,
            baseline_build=args.baseline_build, current_build=args.current_build, baseline_display=args.baseline_display,
            current_display=args.current_display, statement_review=args.statement_review,
            route_reviews=args.route_evidence, numeric_review=args.numeric_review, baseline_audit=args.baseline_audit,
            fixed_cohort=args.fixed_cohort,
            fixed_historical_assets=args.fixed_historical_assets,
            audit_originals=args.audit_originals, reread_profile=args.reread_profile, reread_ocr_model=args.reread_ocr_model,
        )
        return _write_reference_receipt(args, result)
    if args.operation == "review-development":
        from .development import review_milestones

        return review_milestones(args.profile, args.manifest, args.assets, args.bindings, args.out)
    if args.operation == "semantic-audit":
        from .semantic_research import run_resource_ablation

        return run_resource_ablation(args.profile, args.baseline, args.sources, args.assets, args.out,
                                     reread_bindings=args.reread_bindings)
    if args.operation == "technical-pilot":
        from .technical_processing import run_technical_pilot

        return run_technical_pilot(args.profile, args.sources, args.assets, args.bindings, args.out, oracle=args.oracle)
    if args.operation == "build-display":
        from .display_package import compile_display_package, write_display_package

        if args.diagnostics is not None and args.web_out is None:
            raise ValueError("--diagnostics requires --web-out for display packaging")
        bundle = compile_display_package(
            profile=args.profile, columns_path=args.columns, build_directory=args.research_build,
            release_root=args.release_root, release_id=args.release_id, sources=args.sources,
            assets=args.assets, bindings=args.bindings, forecast=args.forecast, geography=args.geography,
            geography_base=args.geography_base, include_reported_resources=args.reported_resources,
            historical_tables=args.historical_tables, historical_cohort=args.historical_cohort,
            table_geometry_review=args.table_geometry_review,
            resource_statement_review=args.resource_statement_review,
        )
        receipt = write_display_package(bundle, args.out)
        if args.web_out is not None:
            from .web_publication import export_web

            export_web(profile=args.profile, research_build=args.research_build, release_id=args.release_id,
                       out=args.web_out, release_root=args.release_root, display=bundle, diagnostics=args.diagnostics,
                       compact_mcda=args.compact_mcda)
        return receipt
    if args.operation in {"export-web", "verify-web"}:
        return _run_web_data(args)
    if args.operation == "compare":
        from .research_delta import compare_research_builds
        from .sources import ContentStore

        return compare_research_builds(
            args.baseline, args.current, args.out, baseline_release_id=args.baseline_release_id,
            current_release_id=args.current_release_id, release_root=args.release_root,
            storage=ContentStore(args.store) if args.store else None, replay_runs=tuple(args.replay_run),
            decision_policy_transition=tuple(args.decision_policy_transition) if args.decision_policy_transition else None,
            net_change_only=args.net_change_only,
            cutoff_transition=tuple(args.cutoff_transition) if args.cutoff_transition else None,
        )
    if args.operation == "route-source-work":
        from .source_routing import route_source_work

        return route_source_work(profile=args.profile, queue=args.queue, recovery_receipt=args.recovery_receipt,
                                 sources=args.sources, assets=args.assets, bindings=args.bindings, out=args.out)
    if args.operation == "bind-native-tables":
        from .native_table_work import bind_source_inventory

        return bind_source_inventory(profile=args.profile, inventory=args.inventory,
                                     inventory_receipt=args.inventory_receipt, sources=args.sources,
                                     assets=args.assets, out=args.out, prior_binding=args.prior_binding,
                                     located_only=args.located_only)
    if args.operation == "extract":
        from .fresh_observations import extract_sources

        return extract_sources(args.bindings, args.sources, args.assets, args.database, args.out, code_commit=args.code_commit)

    if args.operation != "build":
        return _run_publication(args)

    from .fresh_research import build_research

    result = build_research(
        profile=args.profile, bindings=args.bindings, sources=args.sources, assets=args.assets,
        out=args.out, code_commit=args.code_commit,
    )
    statuses = set(result["gates"].values())
    status = "FAIL" if "FAIL" in statuses else "PASS" if statuses == {"PASS"} else "BLOCKED"
    return {"status": status, **result}



def _run_web_data(args) -> dict:
    from hashlib import sha256

    from .contracts import canonical_json
    from .registry import SHA256
    from .web_publication import WebPublicationError, export_web, verify_web_release

    if args.operation == "export-web":
        manifest = export_web(profile=args.profile, research_build=args.research_build,
                              release_id=args.release_id, out=args.out, release_root=args.release_root, diagnostics=args.diagnostics,
                              compact_mcda=args.compact_mcda)
        directory = args.out / "releases" / manifest["release_id"]
    else:
        if args.release_id is not None and not SHA256.fullmatch(args.release_id):
            raise WebPublicationError("Web release ID must be a full lowercase SHA-256")
        directory = args.data
        if (directory / "releases").is_dir():
            if args.release_id:
                directory = directory / "releases" / args.release_id
            else:
                releases = list((directory / "releases").iterdir())
                if len(releases) != 1:
                    raise WebPublicationError("Select one web release from the data directory")
                directory, = releases
        manifest = verify_web_release(directory, expected_release_id=args.release_id,
                                      expected_manifest_sha256=args.manifest_sha256)
    result = {
        "status": "PASS", "release_id": manifest["release_id"], "release_status": manifest["release_status"],
        "manifest_sha256": sha256((directory / "manifest.json").read_bytes()).hexdigest(),
        "checked_artifacts": len(manifest["artifacts"]),
    }
    if args.operation == "verify-web" and args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "web_verification.json").write_text(canonical_json(result) + "\n", encoding="utf-8")
    return result

def _run_publication(args) -> dict:
    from .publication import archive_release, rehearse_rollback, replay_release, restore_release_replica, sync_release_replica
    from .replica import S3Replica
    from .sources import ContentStore

    storage = ContentStore(args.store)
    if args.operation in {"archive", "replicate"}:
        replica = ContentStore(args.replica) if args.replica else (
            S3Replica.from_file(args.replica_s3_config) if args.replica_s3_config else None
        )
        if args.operation == "replicate":
            return sync_release_replica(
                release_root=args.release_root, release_id=args.release_id, primary=storage, replica=replica,
                out=args.out, replica_failure_domain=args.replica_failure_domain,
            )
        return archive_release(
            repository=args.repository, release_root=args.out, profile=args.profile, bindings=args.bindings,
            sources=args.sources, build=args.build, primary=storage, replica=replica,
            replica_failure_domain=args.replica_failure_domain,
        )
    if args.operation == "restore":
        return restore_release_replica(
            release_root=args.release_root, release_id=args.release_id,
            replica=S3Replica.from_file(args.replica_s3_config), destination=storage, out=args.out,
        )
    if args.operation == "rehearse-rollback":
        return rehearse_rollback(
            release_root=args.release_root, previous_release_id=args.previous_release_id,
            release_id=args.release_id, storage=storage, out=args.out,
        )
    return replay_release(release_root=args.release_root, release_id=args.release_id, storage=storage, out=args.out)


def _run_migration(args) -> dict:
    match args.operation:
        case "audit":
            from .migration.audit import audit
            return audit(args.v2_root, args.out)
        case "build-golden":
            from .migration.golden import build_golden
            return build_golden(args.v2_root, args.out, args.assets)
        case "verify-crosswalk":
            from .migration.crosswalk import verify_crosswalk
            return verify_crosswalk(args.v2_root, args.out)
        case "verify-baseline":
            from .migration.baseline import verify_baseline
            return verify_baseline(args.v2_root, args.profile, args.out, args.assets)
        case "verify-mcda":
            from .migration.verify_decision import verify_point_mcda
            return verify_point_mcda(args.v2_root, args.out)
        case "verify-sensitivity":
            from .migration.verify_decision import verify_leave_one_out
            return verify_leave_one_out(args.v2_root, args.out)
        case "audit-temporal":
            from .migration.temporal_audit import audit_temporal
            return audit_temporal(args.v2_root, args.expected, args.oracle_manifest, args.out)
        case "compare-oracle":
            from .migration.reference_oracle import compare_files
            return compare_files(args.expected, args.actual, args.out, case_ids=args.case_id)
    raise ValueError(f"Unrecognized migration operation: {args.operation}")
