"""Rebuild the display from versioned evidence records and a separately mounted source CAS."""

import gzip, json, sys, os, subprocess
from pathlib import Path
from prepare import reference, freeze
from au_ree_v3.sources import ContentStore


def expand(pack, work):
    if work.exists() and any(work.iterdir()):
        raise ValueError("use an empty workspace")
    freeze(work)
    for nm, data in pack["files"].items():
        path = work / nm
        if not path.resolve().is_relative_to(work.resolve()):
            raise ValueError(nm)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = (json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n").encode()
        path.write_bytes(gzip.compress(raw, mtime=0) if nm.endswith(".gz") else raw)
    reference(Path(os.environ["CENSUS_CAS"]), work / "cas")
    src = ContentStore(work / "cas")
    for lane, objects in pack["cas_objects"].items():
        if not lane.isalpha():
            raise ValueError(lane)
        store = ContentStore(work / lane / "cas")
        for h in objects:
            if len(h) != 64 or not all(c in "0123456789abcdef" for c in h) or not src.path(h).is_file():
                raise ValueError("Required CAS object: " + h)
            os.link(src.path(h), store.path(h))


def main():
    root = Path(__file__).resolve().parent
    work = Path(os.environ["W"])
    path = root / "inputs.json.gz"
    pack = json.load(gzip.open(path))
    expand(pack, work)
    os.environ["HISTORICAL_BINDING"] = pack["historical_binding"]
    os.environ["R"] = str(work / "legacy")
    os.environ["D"] = str(work / "historical")
    raw = work / "historical/final-a/census_field_binding_loop.json.gz"
    if "--extract" in sys.argv:
        raw.parent.mkdir(parents=True, exist_ok=True)
        for module in ("mass", "forecast", "oxide", "disclosure"):
            (work / module / "views").mkdir(parents=True, exist_ok=True)
        raw.write_bytes(ContentStore(work / "cas").read(pack["historical_binding"]))
        subprocess.run([sys.executable, str(root / "disclosure_review.py"), "--new"], check=True)
        for job in (
            "disclosure_results",
            "descriptive_witnesses",
            "descriptive_run",
            "mass_yield",
            "forecast_run",
            "contrast_read",
            "restore_read",
            "restore_bind",
            "statement_revision",
            "oxide_recovery",
            "oxide_locations",
            "oxide_raster",
            "oxide_settlement",
            "oxide_report",
            "oxide_unlabelled",
            "geo_refresh",
        ):
            subprocess.run([sys.executable, str(root / (job + ".py"))], check=True)
    subprocess.run([sys.executable, str(root / "deliver.py")], check=True)


from collections import Counter, defaultdict
from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.sources import IntegrityError


def fingerprint(value):
    return digest(as_json(value))


class Checkpoints:
    """Publish a receipt only after the result is durable. Cache refusals exactly like successful reads."""

    def __init__(self, root):
        self.root = root
        self.store = ContentStore(root / "cas")
        self.stats = defaultdict(Counter)
        self.used = defaultdict(dict)

    def run(self, kind, parameters, fn):
        import inputs as z

        key = fingerprint([kind, parameters])
        path = self.root / "resume" / kind / (key + ".json")
        if path.is_file():
            link = z.read(path)
            item = json.loads(self.store.read(link["object"]))
            if item["key"] != key or item["kind"] != kind:
                raise ValueError("stale or displaced checkpoint", path)
            self.stats[kind]["reused"] += 1
            result = item["result"]
        else:
            result = fn()
            payload = as_json(dict(key=key, kind=kind, inputs=parameters, result=result))
            link = {"object": self.store.put(payload)}
            z.save(path, link)
            result = json.loads(payload)["result"]
            self.stats[kind]["executed"] += 1
        self.used[kind][key] = link["object"]
        return result, link["object"]


def pinned_inputs(workspace, cas, paths):
    """The historical mounts are input stores, never pointers to a moving latest."""
    import inputs as z

    summary = z.read(workspace / "output/balance.json")
    filename = next(k for k in summary["files"] if k.startswith("census_candidate_"))
    tag = filename.removeprefix("census_candidate_").split(".")[0]
    report = z.read(Path("docs/research") / f"round_summary_{tag}.json")
    if summary != report["engineering"]["delivery"]:
        raise ValueError("unsealed source inventory", workspace)
    pins = json.loads(cas.read(summary["inputs"]))
    for name in paths:
        if digest((workspace / name).read_bytes()) != pins[name]:
            raise ValueError("source inventory changed", name)


def inventory(root, parent, projects, feed, update):
    import inputs as z
    from public_intake import update_catalogue
    from archive_inventory import U, verified_documents, verify_intake

    previous = Path(os.environ["V"])
    if root in {previous.resolve(), U.resolve(), z.W.resolve()}:
        raise ValueError("choose a separate working directory")
    cas = ContentStore(root / "cas")
    pinned_inputs(U, cas, ["editions.json", "other/editions.json", "other/supplement.json"])
    pinned_inputs(
        previous,
        cas,
        [
            "sources/fresh_index.json",
            "sources/editions.json",
            "resources/editions.json",
            "traits/editions.json",
        ],
    )
    if update is not None:
        files = [v["sha"] for v in z.read(previous / "sources/fresh_index.json").values()]
        update_catalogue(
            root, parent, projects, files + update, [z.D, z.R, z.W, Path(os.environ["T"]), U, previous]
        )
    records = [*z.editions, *verified_documents().values()]
    files = [previous / k / "editions.json" for k in ("resources", "sources", "traits")]
    if (root / "intake/editions.json").exists():
        files.append(root / "intake/editions.json")
    # A successful import remains a source even if the caller no longer has the manifest path.
    inbox = root / "imports"
    for path in feed:
        payload = path.read_bytes()
        if not isinstance(json.loads(payload), list):
            raise ValueError("expected a list of capture editions")
        sha = cas.put(payload)
        z.save(inbox / (sha + ".json"), dict(sha256=sha))
    for pin in sorted(inbox.glob("*.json")):
        if z.read(pin)["sha256"] != pin.stem:
            raise ValueError("import pointer mismatch")
        cas.read(pin.stem)
        files.append(cas.path(pin.stem))
    rejected = []
    for path in files:
        for row in z.read(path):
            if not isinstance(row, dict) or row.get("kind") != "pdf":
                continue
            try:
                records.append(verify_intake(cas, row, parent["cutoff"]))
            except (ValueError, OSError, KeyError, TypeError) as error:
                rejected.append([row.get("sha256"), row.get("receipt_sha256"), str(error)])
    verified, checked = {}, set()
    for ed in records:
        h, ref, td = ed["sha256"], ed["receipt_sha256"], ed["temporal_decision"]
        if td["status"] != "ELIGIBLE" or td["source_sha256"] != h or td["cutoff"] > parent["cutoff"]:
            rejected.append([h, ref, td["status"]])
            continue
        try:
            for key in (h, ref):
                if key not in checked:
                    cas.read(key)
                    checked.add(key)
        except (OSError, IntegrityError) as error:
            rejected.append([h, ref, str(error)])
            continue
        verified[fingerprint(ed)] = ed
    return [verified[q] for q in sorted(verified)], rejected


def document_index(h, view):
    """Compact routing hints. Neither a company match nor a chemical token is evidence of a value."""
    from descriptive_evidence import names, clean
    from disclosure_catalogues import pat
    from disclosure_positions import REE, RES
    from archive_scope import TONNES
    from archive_oxides import record_page, page_role
    import inputs as z
    import re

    pages = view.pages(h)
    aliases = defaultdict(list)
    roles = defaultdict(list)
    patterns = {i: names(i) for i in z.registry}
    for page, raw in enumerate(pages, 1):
        if not raw.strip():
            roles["empty"].append(page)
            continue
        text = clean(raw)
        low = text.lower()
        # The complete registry alias expressions are applied only to pages with a possible name.
        for i in possible_projects(low):
            if patterns[i].search(text) or (i in pat and pat[i].search(text)):
                aliases[i].append(page)
        if RES.search(text) and REE.search(text) and TONNES.search(text):
            roles["statement"].append(page)
        if record := record_page(raw, page):
            roles["oxide"].append([page, record["species"], page_role(raw, record)])
        if re.search(r"(?i)\b(?:study|PFS|DFS|BFS|production|commissioning)\b", text):
            roles["study"].append(page)
        if re.search(r"(?i)\b(?:easting|northing|latitude|longitude|GDA94|GDA2020|MGA\s*\d+|UTM)\b", text):
            roles["position"].append(page)
    return dict(sha256=h, pages=len(pages), aliases=aliases, roles=roles)


def possible_projects(text):
    import re

    if not hasattr(possible_projects, "tokens"):
        from disclosure_catalogues import bindings
        from descriptive_evidence import short_name, index_scope_aliases
        import inputs as z

        tokens = defaultdict(set)
        for i, reg in z.registry.items():
            known = bindings.get(i, {})
            for item in [
                *index_scope_aliases(reg),
                short_name(reg),
                *known.get("names", []),
                *known.get("tenements", []),
            ]:
                if first := re.search("[a-z0-9]+", item.lower()):
                    tokens[first[0]].add(i)
        possible_projects.tokens = tokens
    words = set(re.findall("[a-z0-9]+", text))
    index = possible_projects.tokens
    return sorted(set().union(*(index[w] for w in words & index.keys())))


def policies(overrides):
    """Content fingerprints apply to the smallest independently scheduled rule family."""
    from descriptive_run import HINTS
    from archive_projection import (
        read_species,
        read_table,
        read_descriptors,
        read_point,
        read_plan,
        calculated,
        direct,
        decide,
    )
    import ast, inspect

    root = Path(__file__).resolve().parent
    code = root.parents[1] / "src/au_ree_v3"
    policy = root.parents[1] / "config/research_policies"
    shared = [
        policy / "time_evidence_v1.json",
        code / "contracts/temporal.py",
        root.parents[1] / "config/research_profiles/project_registry_2026-11-28.json",
    ]

    def stamp(k, topic, *files):
        paths = shared + [policy / (topic + ".json"), *files]
        for path in tuple(paths):
            if path.parent == policy:
                for record in json.loads(path.read_bytes()).get("effective_inputs", []):
                    profile = root.parents[1] / record["path"]
                    if digest(profile.read_bytes()) != record["sha256"]:
                        raise ValueError("unversioned policy input", profile)
        reader = {
            "species": read_species,
            "table": read_table,
            "plans": read_plan,
            "coordinates": read_point,
            "derive": calculated,
            "historical": None,
        }.get(k, read_descriptors)

        def logic(fn):
            return ast.dump(ast.parse(inspect.getsource(fn)))

        return fingerprint(
            [overrides.get(k), logic(reader) if reader else None, [digest(p.read_bytes()) for p in paths]]
        )

    result = {
        k: stamp(
            k,
            topic,
            root / "descriptive_run.py",
            root / "descriptive_evidence.py",
            root / "archive_attributes.py",
            root / "study_reuse.py",
            code / "census_field_binding.py",
        )
        for k, topic in (
            (
                f,
                {
                    "latest_study": "development_stage_v1",
                    "development_stage": "development_stage_v1",
                    "deposit_type": "deposit_type_v1",
                }.get(f, "issuer_holders_v1"),
            )
            for f in HINTS
        )
    }
    result.update(
        historical=stamp("historical", "resource_selection_v1", root / "oxide_distribution.py"),
        plans=stamp(
            "plans",
            "applicability_forecast_v1",
            root / "archive_plans.py",
            root / "forecast_run.py",
            root / "production_reuse.py",
        ),
        coordinates=stamp("coordinates", "location_v1", code / "census_field_binding.py"),
        table=stamp(
            "table",
            "resource_selection_v1",
            code / "census_resource_review.py",
            code / "census_display_recovery.py",
        ),
        species=stamp(
            "species",
            "resource_selection_v1",
            root / "archive_oxides.py",
            code / "census_display_oxide_geometry.py",
        ),
        derive=stamp(
            "derive",
            "derived_quantities_v2",
            code / "census_recalculation.py",
            root / "oxide_reuse.py",
            root / "oxide_exclusions.py",
        ),
    )
    if set(overrides) - result.keys():
        raise ValueError("unknown rule family", set(overrides) - result.keys())
    result["selection"] = fingerprint([ast.dump(ast.parse(inspect.getsource(f))) for f in (direct, decide)])
    return result


def fill(args):
    from copy import deepcopy
    import inputs as z
    from archive_projection import frozen, project, process_board
    from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
    from deliver import finalize
    import time, resource

    started = time.monotonic()
    root = args.workspace.resolve()
    history = Path(os.environ["V"]).resolve()
    if root in {Path(os.environ[k]).resolve() for k in ("D", "R", "W", "T", "U", "V")}:
        raise ValueError("immutable workspace")
    marker = root / "baseline.json"
    if not marker.exists():
        reference(history / "cas", root / "cas")
        z.save(marker, dict(parent_round=args.round - 1))
    if z.read(marker)["parent_round"] != args.round - 1:
        raise ValueError("use a new workspace for a different frozen baseline")
    jobs = Checkpoints(root)
    parent, work, proof = frozen(f"r{args.round - 1}", jobs.store)
    if parent["cutoff"] != z.board["cutoff"]:
        raise ValueError("incompatible time profile")
    projects = project(deepcopy(parent))
    updates = args.catalogue if args.update or args.catalogue else None
    editions, rejected = inventory(root, parent, projects, args.editions, updates)
    rules = policies(z.read(args.rules) if args.rules else {})
    state = z.survey, z.pr, z.store, z.editions
    with using_pdf_parse_cache(root / "views") as cache:
        view = z.CensusSourceSurvey(editions, root / "cas")
        try:
            z.survey, z.pr, z.store, z.editions = view, projects, jobs.store, editions
            index = {
                h: jobs.run("index", [h, "aliases-1"], lambda: document_index(h, view))[0]
                for h in sorted(view.editions)
            }
            gains, reviewed = process_board(parent, work, editions, index, rules, jobs, view, cache)
            captures = {
                p.name: jobs.store.put(p.read_bytes()) for p in sorted((root / "intake").glob("*.json"))
            }
            inputs = dict(
                parent=parent["candidate_id"],
                cutoff=parent["cutoff"],
                rules=rules,
                editions=jobs.store.put(as_json(editions)),
                rejected=rejected,
                captures=captures,
            )
            delivery = finalize(
                root, args.round, parent, work, proof, gains, reviewed, jobs, inputs, started
            )
        finally:
            z.survey, z.pr, z.store, z.editions = state
        metrics = dict(
            seconds=time.monotonic() - started,
            max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            candidate=delivery["candidate"],
            checkpoints=jobs.stats,
            views=cache.statistics(),
            rejected=len(rejected),
            documents=len(index),
            pages=sum(r["pages"] for r in index.values()),
            empty_layers=sum(len(r["roles"].get("empty", [])) for r in index.values()),
            unparsed=sorted(h for h, r in index.items() if not r["pages"]),
        )
        z.save(root / "runs" / f"{time.time_ns()}.json", metrics)
        print(json.dumps(metrics, ensure_ascii=False))


def supervise(args):
    """Keep the workspace lock for one bounded restart after an external worker interruption."""
    import signal

    def cancel(signum, frame):
        raise SystemExit(128 + signum)

    for attempt in range(2):
        pid = os.fork()
        if not pid:
            return fill(args)
        prior = signal.signal(signal.SIGTERM, cancel)
        try:
            _, status = os.waitpid(pid, 0)
        except (SystemExit, KeyboardInterrupt):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            raise
        finally:
            signal.signal(signal.SIGTERM, prior)
        code = os.waitstatus_to_exitcode(status)
        if code == 0:
            return
        if attempt or code not in (-signal.SIGTERM, -signal.SIGKILL):
            raise SystemExit(code if code > 0 else 128 - code)
        print(f"Worker interrupted ({code}). Resuming from verified checkpoints.", file=sys.stderr, flush=True)


def cli():
    import argparse, fcntl

    parser = argparse.ArgumentParser()
    parser.add_argument("--fill", action="store_true", required=True)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--round", type=int, required=True)
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--editions", type=Path, action="append", default=[])
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--catalogue", action="append", default=[])
    args = parser.parse_args()
    args.workspace.mkdir(exist_ok=True, parents=True)
    with (args.workspace / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        supervise(args)


if __name__ == "__main__":
    cli() if "--fill" in sys.argv else main()
