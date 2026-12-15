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

    def run(self, kind, parameters, fn, *, valid=None):
        import inputs as z

        key = fingerprint([kind, parameters])
        path = self.root / "resume" / kind / (key + ".json")
        if path.is_file():
            link = z.read(path)
            item = json.loads(self.store.read(link["object"]))
            if item["key"] != key or item["kind"] != kind:
                raise ValueError("stale or displaced checkpoint", path)
            result = item["result"]
            if valid is None or valid(result):
                self.stats[kind]["reused"] += 1
                self.used[kind][key] = link["object"]
                return result, link["object"]
        result = fn()
        if valid is not None and not valid(result):
            raise ValueError("cannot checkpoint an incomplete read", kind, key)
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
    from public_intake import update_catalogue, refresh_publishers, publication_links, verify_snapshot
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
    history = [z.D, z.R, z.W, Path(os.environ["T"]), U, previous]
    publishers = root / "publishers" / parent["cutoff"]
    if update is not None:
        refresh_publishers(root, parent, projects,
                           history=[t.parent for path in history for t in sorted(path.glob("*/routes.json"))])
        files = [v["sha"] for v in z.read(previous / "sources/fresh_index.json").values()]
        update_catalogue(
            root, parent, projects, files + update, history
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
    listing = {}
    if (publishers / "complete.json").exists():
        verify_snapshot(publishers, z.read(publishers / "complete.json"))
        listing = publication_links(publishers, cas, projects, parent["cutoff"])
        if (publishers / "editions.json").exists():
            files.append(publishers / "editions.json")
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
        # Only the receipt, URLs and project on the checked issuer record can bind a listing.
        details = {i: listing[h, ref, ed["url"], i] for i in ed["project_ids"]
                   if (h, ref, ed["url"], i) in listing}
        ed = {k: v for k, v in ed.items() if k != "issuer_listing"}
        if details:
            ed["issuer_listing"] = details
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


def physical_index(jobs, view, h, revision):
    """An unavailable native parse cannot become a persistent zero-page success."""
    def read():
        if view.document(h) is None:
            # Retry once with the original bytes. Surface the exception on failure.
            view.cache.pdf(view.cas.read(h), h)
            view.document.cache_clear()
        return document_index(h, view)

    def valid(item):
        return item["sha256"] == h and item["pages"] > 0

    return jobs.run("index", [h, revision], read, valid=valid)[0]


def index_version():
    """A change to name expressions or routing code invalidates hints, never PDF bytes."""
    import inspect
    import inputs as z
    from descriptive_evidence import names, clean
    from disclosure_catalogues import bindings, pat
    from disclosure_positions import REE, RES
    from archive_scope import TONNES
    from archive_oxides import page_role, record_page

    expressions = [(pid, names(pid).pattern, pat[pid].pattern if pid in pat else None)
                   for pid in sorted(z.registry)]
    patterns = [(r.pattern, r.flags) for r in (REE, RES, TONNES)]
    readers = [inspect.getsource(f) for f in (document_index, possible_projects, clean, record_page, page_role)]
    return fingerprint([bindings, expressions, patterns, readers])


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
        if k in {"table", "plans", "latest_study", "development_stage", "context"}:
            paths.append(root / "evidence_links.py")
        if k in {"table", "derive", "species"}:
            paths.append(root / "binding_review.py")
        if k == "table":
            paths.append(code / "resource_statement_qualifiers.py")
        if k == "context":
            paths.extend([root / "study_reuse.py", root / "passage_relations.py",
                          root / "resource_feedback.py", root / "statement_review.py"])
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

        inputs = [overrides.get(k), logic(reader) if reader else None, [digest(p.read_bytes()) for p in paths]]
        if k == "context":
            from importlib.metadata import version
            inputs.append(version("pymupdf"))
        return fingerprint(inputs)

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
    profile = policy.parent / "research_profiles/census_reported_context_v1.json"
    result.update(
        window=stamp("window", "resource_selection_v1", root / "archive_scope.py",
                     profile.with_name("census_resource_scope_sections_v1.json"),
                     code / "census_resource_window.py", code / "census_display_standard.py"),
        context=stamp("context", "deposit_type_v1", profile, root / "reported_context.py"),
        historic_location=stamp("historic_location", "location_v1", profile, root / "reported_context.py",
                                root / "archive_titles.py", root / "archive_wa.py",
                                root / "geo_project.py", code / "geography.py"),
        historical=stamp("historical", "resource_selection_v1", root / "oxide_distribution.py", root / "oxide_historical.py"),
        plans=stamp(
            "plans",
            "applicability_forecast_v1",
            root / "archive_plans.py",
            root / "forecast_run.py",
            root / "production_reuse.py",
        ),
        coordinates=stamp("coordinates", "location_v1", code / "census_field_binding.py"),
        feedback=stamp("feedback", "resource_selection_v1", root / "resource_feedback.py",
                       root / "binding_review.py", root / "announcement_registry.py",
                       root / "archive_inventory.py", root.parents[1] / "config/researcher_rule_decisions.json"),
        table=stamp(
            "table",
            "resource_selection_v1",
            code / "native_table_discovery.py", code / "resource_statement_text.py",
            code / "census_display_statement_context.py",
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
            root / "derivation_review.py",
            code / "census_class_section_resources.py",
            root.parents[1] / "config/research_profiles/census_reported_group_lanes_v1.json",
            code / "census_balance.py", code / "census_class_lanes.py",
            code / "census_binding_resources.py", code / "census_display_statement_context.py",
            root / "materialize.py",
            root / "oxide_exclusions.py",
        ),
    )
    if set(overrides) - result.keys():
        raise ValueError("unknown rule family", set(overrides) - result.keys())
    result["selection"] = fingerprint([digest((root / "binding_review.py").read_bytes()),
                                       *[ast.dump(ast.parse(inspect.getsource(f))) for f in (direct, decide)]])
    return result


def review_updates(number, parent, editions, index, rules, jobs, view, cache):
    """Existing cells stay immutable. Check new project/document pairs for competing readings."""
    from archive_projection import PARENT, project, route_editions, HINTS, FIELDS, read_project, direct, prerequisite

    summary = json.loads((PARENT / f"round_summary_r{number - 1}.json").read_bytes())
    prior = summary["engineering"]["delivery"].get("inputs")
    if not prior:
        return dict(available=False)
    pin = json.loads(jobs.store.read(prior))["editions"]
    previous = json.loads(jobs.store.read(pin))
    registered = {(i, row["sha256"]) for row in previous for i in row["project_ids"]}
    projects = project(parent)
    scoped, _ = route_editions(editions, index, view, projects, jobs)
    current = {(i, row["sha256"]) for row in editions for i in row["project_ids"]} - registered
    tasks, changes = [], []
    for pid, rows in sorted(scoped.items()):
        fresh = {h: ed for h, ed in rows.items() if (pid, h) in current}
        if not fresh:
            continue
        cells = projects[pid]["cells"]
        fields = {f for f, c in cells.items() if c["status"] == "PRESENT"
                  and (f in HINTS or f in FIELDS or f == "coordinates" or f.startswith(("mi_", "inf_", "el_", "mre_")))}
        options, _, refs = read_project(pid, fields, fresh, index, rules, jobs, view, cache)
        tasks.append(dict(project_id=pid, editions=sorted(fresh), readings=dict(refs)))
        for field in sorted(fields):
            if not options[field]:
                continue
            old = cells[field]["entries"]
            checked = direct(pid, field, options[field], cells, view)
            if not checked or {x["value"] for x in checked} == {x["value"] for x in old}:
                continue
            affected = sorted(f for f in cells if field in prerequisite(f, cells))
            changes.append(dict(project_id=pid, column_id=field, affected=affected, proposed=checked,
                                previous_sha256=fingerprint(old), purpose="REVIEW_ONLY"))
    return dict(available=True, baseline=pin, tasks=tasks, changes=changes)


def study_inventory(args, root, parent, projects, store):
    """Resume the sealed batch, or inherit the exact input set of a rolled study."""
    import inputs as z
    from archive_projection import PARENT
    from archive_inventory import advance_capture, verify_intake

    marker = root / "time-pin.json"
    batch = args.advance
    if marker.exists():
        saved = z.read(marker)
        if saved["parent"] != parent["candidate_id"] or (batch and batch != saved["batch"]):
            raise ValueError("use a new workspace for a different capture")
        batch = saved["batch"]
    if not batch and parent["cutoff"] == z.board["cutoff"]:
        update = args.catalogue if args.update or args.catalogue else None
        return (*inventory(root, parent, projects, args.editions, update), {}, parent)
    if args.update or args.catalogue or (batch and (args.editions or (root / "supplements").exists())):
        raise ValueError("Acquisition and sealed replay require separate runs")
    summary = z.read(PARENT / f"round_summary_r{args.round - 1}.json")
    pin = summary["engineering"]["delivery"]["inputs"]
    base = json.loads(store.read(pin))
    if summary["candidate_id"] != parent["candidate_id"] or base["cutoff"] != parent["cutoff"]:
        raise ValueError("unbound parent inventory")
    rows = json.loads(store.read(base["editions"]))
    verified, seen = {}, set()
    for row in rows:
        td = row["temporal_decision"]
        if td["status"] != "ELIGIBLE" or td["source_sha256"] != row["sha256"] or td["cutoff"] > parent["cutoff"]:
            raise ValueError("unexpected predecessor decision")
        for key in (row["sha256"], row["receipt_sha256"]):
            if key not in seen:
                store.read(key)
                seen.add(key)
        verified[fingerprint(row)] = row
    binding = dict(previous_inputs_sha256=pin)
    target = parent
    if batch:
        receipt, additions, rejected = advance_capture(store, parent, batch)
        binding["cutoff_transition"] = receipt
        binding["freeze_engine"] = {
            name: digest((Path(__file__).parent / name).read_bytes())
            for name in ("archive_inventory.py", "../../src/au_ree_v3/study_freeze.py",
                         "../../src/au_ree_v3/issuer_publication.py", "../../src/au_ree_v3/sources.py")
        }
        target = dict(parent, cutoff=receipt["cutoff"])
        if not marker.exists():
            z.save(marker, dict(parent=parent["candidate_id"], batch=batch))
    else:
        additions, rejected = [], []
        inbox = root / "supplements"
        for path in args.editions:
            payload = path.read_bytes()
            if not isinstance(json.loads(payload), list):
                raise ValueError("expected a list of capture editions")
            key = store.put(payload)
            z.save(inbox / (key + ".json"), dict(sha256=key))
        for path in sorted(inbox.glob("*.json")):
            if z.read(path)["sha256"] != path.stem:
                raise ValueError("import pointer mismatch")
            for row in json.loads(store.read(path.stem)):
                try:
                    additions.append(verify_intake(store, row, parent["cutoff"]))
                except (ValueError, IntegrityError, OSError, KeyError, TypeError) as error:
                    rejected.append([row.get("sha256"), row.get("receipt_sha256"), str(error)])
    verified.update((fingerprint(row), row) for row in additions)
    return [verified[k] for k in sorted(verified)], rejected, binding, target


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
    projects = project(deepcopy(parent))
    if getattr(args, "follow_citations", False):
        from disclosure_targets import follow_citations
        from archive_projection import PARENT
        if args.targeted or args.advance or args.editions or args.update or args.catalogue:
            raise ValueError("citation batches require their own workspace")
        args.reconstruct = True
        summary = z.read(PARENT / f"round_summary_r{args.round-1}.json")
        base = json.loads(jobs.store.read(summary["engineering"]["delivery"]["inputs"]))
        if summary["candidate_id"] != parent["candidate_id"] or base["cutoff"] != parent["cutoff"]:
            raise ValueError("unexpected citation baseline")
        args.advance = follow_citations(root, parent, work, jobs, base)
    if getattr(args, "targeted", False):
        from disclosure_targets import seal
        seal(args, root, parent, projects, jobs.store, work)
    editions, rejected, binding, target = study_inventory(args, root, parent, projects, jobs.store)
    rules = policies(z.read(args.rules) if args.rules else {})
    state = z.survey, z.pr, z.store, z.editions, z.board
    with using_pdf_parse_cache(root / "views") as cache:
        view = z.CensusSourceSurvey(editions, root / "cas")
        try:
            z.survey, z.pr, z.store, z.editions = view, projects, jobs.store, editions
            z.board = dict(z.board, cutoff=target["cutoff"])
            revision = index_version()
            index = {
                h: physical_index(jobs, view, h, revision)
                for h in sorted(view.editions)
            }
            reconstruction = None
            if args.reconstruct or (root / "reconstruction.json").exists():
                from evidence_links import reconstruct
                reconstruction = reconstruct(view, index, target["cutoff"], jobs, revision)
                z.save(root / "reconstruction.json", dict(schema=reconstruction["schema"]))
            revisions = review_updates(args.round, parent, editions, index, rules, jobs, view, cache)
            target_pin = root / "intake/targeted.json"
            if target_pin.exists():
                from disclosure_targets import activate
                activate(target_pin, parent, view, jobs.store, rules)
            elif reconstruction and "disclosure_details" in proof:
                from disclosure_targets import enable_sections
                enable_sections(view, rules)
            gains, reviewed = process_board(target, work, editions, index, rules, jobs, view, cache)
            captures = {
                p.name: jobs.store.put(p.read_bytes()) for p in sorted((root / "intake").glob("*.json"))
            }
            for filename in sorted((root / "publishers" / parent["cutoff"]).glob("*.json")):
                captures["publishers/" + filename.name] = jobs.store.put(filename.read_bytes())
            if (root / "history.json").is_file():
                captures["history.json"] = jobs.store.put((root / "history.json").read_bytes())
            inputs = dict(
                index_version=revision,
                revision_review=jobs.store.put(as_json(revisions)),
                parent=parent["candidate_id"],
                cutoff=target["cutoff"],
                **binding,
                rules=rules,
                editions=jobs.store.put(as_json(editions)),
                rejected=rejected,
                captures=captures,
            )
            if reconstruction:
                inputs["reconstruction"] = dict(reconstruction, derivations=view.derivations, preselection=view.preselection)
            if hasattr(view, "details"):
                inputs["disclosure_details"] = jobs.store.put(as_json(view.details))
            delivery = finalize(
                root, args.round, parent, work, proof, gains, reviewed, jobs, inputs, started
            )
        finally:
            z.survey, z.pr, z.store, z.editions, z.board = state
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
        if target_pin.exists() and "previous_inputs_sha256" in inputs:
            from disclosure_targets import intake_metrics
            metrics["targeting"] = intake_metrics(z.read(target_pin), inputs, jobs.store, index, gains)
        z.save(root / "runs" / f"{time.time_ns()}.json", metrics)
        if "targeting" in metrics:
            metrics["targeting"].pop("projects")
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
    parser.add_argument("--reconstruct", action="store_true", help="Rebind full document evidence in this workspace")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--advance", help="SHA-256 of a closed PDF capture list in this workspace CAS")
    parser.add_argument("--editions", type=Path, action="append", default=[])
    parser.add_argument("--targeted", action="store_true", help="Collect and seal targeted public editions once")
    parser.add_argument("--follow-citations", action="store_true", help="Resolve public references then freeze")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--catalogue", action="append", default=[])
    args = parser.parse_args()
    args.workspace.mkdir(exist_ok=True, parents=True)
    with (args.workspace / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        supervise(args)


if __name__ == "__main__":
    cli() if "--fill" in sys.argv else main()
