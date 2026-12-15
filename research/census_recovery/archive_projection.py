"""Reconcile the incremental archive review against the immutable 93 × 45 parent."""

from collections import Counter
from copy import deepcopy
import argparse
import json
from pathlib import Path
import re
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from contrast_read import empty_layer_checks
from oxide_reuse import group_reviews
import resource
from materialize import rebuild, bind_study
import time

from archive_inventory import U, verified_documents, parent_delivery
from export_grid import writer, code
from archive_scope import review_records, current_review
from gap_diagnosis import diagnostics, compare_sources, trace_sheets
from projection import as_json, digest, indexed, project, standard_coverage
from reuse_projection import PARENT, apply, attribution, check_files, reconcile, STORE as prior_store
import inputs as z

OUT = U / "output"
STORE = z.ContentStore(U / "cas")
LANES = ("resources", "oxides", "traits", "plans", "locations", "titles", "wa", "scope")

def frozen(tag="r344", store=prior_store):
    report = z.read(PARENT / f"round_summary_{tag}.json")
    for path, h in report["artifacts"].items():
        if digest((PARENT / path).read_bytes()) != h:
            raise ValueError("baseline fingerprint mismatch", path)
    candidate = f"census_candidate_{tag}.json.gz"
    delivery = report["engineering"]["delivery"]
    if candidate in report["artifacts"]:
        parent = z.read(PARENT / candidate)
    else:
        import gzip

        parent = json.loads(gzip.decompress(store.read(delivery["files"][candidate])))
    proof_path = PARENT / f"census_evidence_{tag}.json.gz"
    if proof_path.name in report["artifacts"]:
        proof = z.read(proof_path)
    else:
        import gzip

        proof = json.loads(gzip.decompress(store.read(delivery["files"][proof_path.name])))
    if not parent["candidate_id"] == report["candidate_id"] == proof["candidate_id"]:
        raise ValueError("different parent candidate")
    prior = json.loads(store.read(delivery["ledger"]))
    work = indexed([r for r in prior if r["outcome"] == "BLOCKED"])
    keys = {
        (i, f)
        for i, p in project(parent).items()
        for f, c in p["cells"].items()
        if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}
    }
    if len(keys) != report["remaining"] or keys != work.keys():
        raise ValueError("parent disposition mismatch")
    for d in work.values():
        # Reopening is an event in the parent delta, not a permanent cell state.
        d.pop("reopened", None)
        if "recheck" in d:
            d["prior_review"] = d.pop("recheck")
        d["reason"] = re.sub(r"^(?:沿用 R[0-9]+ · )+", "", d["reason"])
    return parent, work, proof

def merge(work, root=U, lanes=LANES):
    gains, reviewed, counts = {}, {}, {}
    for lane in lanes:
        folder = root / lane
        rows = indexed(
            list(review_records(folder)) if lane == "scope" else z.read(folder / "findings.json")
        )
        additions = indexed(z.read(folder / "gains.json")) if lane != "scope" else {}
        if not additions.keys() <= rows.keys() <= work.keys() or gains.keys() & additions.keys():
            raise ValueError("unmatched claim or repeated addition", lane)
        for k, r in rows.items():
            if not r["evidence"] or not r["reason"]:
                raise ValueError("incomplete review", k)
            if k in reviewed:
                if lane != "wa" or reviewed[k]["lane"] != "locations" or k in gains:
                    raise ValueError("duplicate uncoordinated reviews", lane, k)
                r["evidence"]["site_review"] = reviewed[k]
            if lane == "scope" and root == U:
                r["reason"] += " 前版判定：" + work[k]["reason"]
            reviewed[k] = dict(r, lane=lane)
        counts[lane] = dict(reviews=len(rows), added=len(additions))
        gains.update(additions)
    return gains, reviewed, counts

def archive_index():
    documents = verified_documents()
    pins = {}
    pages = z.read(U / "scope/pages.json")
    for h, e in documents.items():
        td = e["temporal_decision"]
        if not pages[h]["pages"] or not STORE.read(h) or not STORE.read(e["receipt_sha256"]):
            raise ValueError("unresolved PDF", h)
        pins[h] = dict(
            receipt=e["receipt_sha256"],
            public_on=td["publication_date"],
            bound=td["earliest_proven_public_date"],
            decision=td["decision_id"],
            **pages[h],
        )
    for h, n in z.read(U / "traits/metrics.json")["archive_unbound"].items():
        if h in pins:
            raise ValueError("inconsistent evidence status")
        attempts = z.read(U / "other/findings.json")[h]
        pins[h] = dict(
            pages=n, receipt=None, prior_captures=[x["receipt"] for x in attempts if "receipt" in x]
        )
    if pins.keys() != z.read(U / "archive_inventory.json").keys():
        raise ValueError("missing archive member")
    return pins

def archive_inputs(root=U, store=STORE):
    paths = [p for p in root.glob("*/*.json") if p.parent.name not in {"output", "pages"}]
    if root == U:
        paths += [U / "editions.json", U / "archive_inventory.json"]
    else:
        paths.extend(root.glob("sources/*/routes.json"))
    pins = {}
    for path in sorted(paths):
        if path.name in {"warm.json", "metrics.json", "missing.json"}:
            continue
        pins[str(path.relative_to(root))] = store.put(path.read_bytes())
    return store.put(as_json(pins))

def review_pages(work, reviewed, cache):
    pages = empty_layer_checks(work, z.survey, cache)
    for k, records in pages.items():
        item = work[k]
        review = reviewed.setdefault(
            k, dict(project_id=k[0], column_id=k[1], lane="pages", evidence={}, reason=item["reason"])
        )
        review["evidence"]["empty_layer_checks"] = records
        source = item["evidence"]
        if not (
            all(r["background_only"] for r in records)
            and not source.get("blocked_refs")
            and not source.get("counts", {}).get("unreadable")
            and all(code == "OCR_UNREADABLE" for _, _, code in source.get("issues", []))
        ):
            continue
        if review["evidence"].get("candidates") or review["evidence"].get("ambiguous"):
            continue
        details = source.get("required", review["reason"])
        review["reason"] = "回讀空文字層頁，僅見重複底圖或簡單色塊。" + details
        item.update(
            category="DATA_GAP",
            prior_category=item["category"],
            next="取同案已完成研究的產品、產量與首產時程。",
        )
    return len(pages)

def settle(doc, work, reviewed, gains, store, root, counts):
    required = {k for k, row in work.items() if row["group"] == "E"}
    with using_pdf_parse_cache(root / "views") as cache:
        groups, additions = group_reviews(project(doc), required, gains, store)
        n = review_pages(work, reviewed, cache)
    if groups.keys() & reviewed.keys() or not required <= reviewed.keys() | groups.keys():
        raise ValueError("missing or repeated source review")
    for k, row in groups.items():
        if row["evidence"].get("missing"):
            work[k]["next"] = "補同版同分母原報分項：" + "、".join(row["evidence"]["missing"])
    reviewed.update(groups)
    gains.update(additions)
    counts.update(
        aggregates=dict(reviews=len(groups), added=len(additions)), pages=dict(reviews=n, added=0)
    )

def main(root=U, number=345, lanes=LANES):
    tag, prev = f"r{number}", f"r{number - 1}"
    out, store = root / "output", z.ContentStore(root / "cas")
    incremental = root != U
    start = time.monotonic()
    out.mkdir(exist_ok=True)
    parent, work, prior = frozen(prev, store if incremental else prior_store)
    if incremental and parent_delivery()[0]["candidate"] != parent["candidate_id"]:
        raise ValueError("Readers were run against a different parent")
    gains, reviewed, counts = merge(work, root, lanes)
    doc = deepcopy(parent)
    if incremental:
        settle(doc, work, reviewed, gains, store, root, counts)
    return publish(
        root,
        number,
        parent,
        work,
        prior,
        gains,
        reviewed,
        counts,
        archive_inputs(root, store),
        start,
        incremental,
    )

def publish(
    root, number, parent, work, prior, gains, reviewed, counts, inputs, start, incremental=True, *, out=None
):
    tag, prev = f"r{number}", f"r{number - 1}"
    store = z.ContentStore(root / "cas")
    compact = out is not None
    out = out or root / "output"
    doc = deepcopy(parent)
    from window_disclosures import refresh
    changes = refresh(doc, work, reviewed, json.loads(store.read(inputs)), store) if compact else {}
    projects = apply(doc, work, gains, reviewed, store=store, predecessor=prev.upper())
    diff = reconcile(doc, parent, work, gains, changes.get("review_changes", []))
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    doc["parent_candidate_id"] = doc.pop("candidate_id")
    sheets, groups = diagnostics(projects, work)
    pending = Counter(d["category"] for d in work.values() if not d["added"])
    if sum(pending.values()) + len(gains) != len(work):
        raise ValueError("incomplete gap accounting")
    additions = [gains[k] for k in sorted(gains)]
    sources = attribution(prior["additions"])
    comparison, history = compare_sources(
        {
            "R342": z.ev["additions"],
            **{f"R{r}": previous_additions(r, store) for r in range(343, number - 1)},
            prev.upper(): prior["additions"],
            tag.upper(): additions,
        },
        attribution,
    )
    sheets.append(comparison)
    sheets.extend(sheet for sheet in trace_sheets(reviewed) if sheet[2])
    ledger = store.put(as_json([work[k] for k in sorted(work)]))
    delta = dict(
        parent_candidate_id=parent["candidate_id"],
        cutoff=doc["cutoff"],
        additions=additions,
        changes=diff, **changes,
        remaining=pending,
        scope=counts,
        prior_sources=sources,
        new_sources=attribution(additions),
        gap_groups=groups,
        history=history,
        ledger=ledger,
        inputs=inputs,
    )
    if incremental:
        delta["reviewed_blockers"] = [
            dict(
                project_id=i,
                column_id=f,
                category=r["category"],
                reason=r["reason"],
                previous_category=r.get("prior_category"),
            )
            for (i, f), r in sorted(work.items())
            if "recheck" in r and not r["added"]
        ]
        delta["recheck_sha256"] = store.put(as_json([reviewed[k] for k in sorted(reviewed)]))
    else:
        delta.update(
            rechecked=[reviewed[k] for k in sorted(reviewed)],
            archived=archive_index(),
            terminal_pages=z.read(U / "scope/terminal_pages.json"),
        )
    if compact:
        settings = json.loads(store.read(inputs))
        bind_study(doc, delta, settings, reviewed)
        if batch := settings.get("reconstruction"):
            import gzip
            from materialize import attach_comparisons
            cards = {}
            for row in json.loads(gzip.decompress(store.read(batch["derivations"]))):
                if comparison := row["audit"].get("display_comparison"):
                    cards.setdefault(row["project_id"], {})[row["column_id"]] = comparison
            attach_comparisons(doc, cards)
            delta["calculation_review"] = cards
        delta["reviewed_blockers_sha256"] = store.put(as_json(delta.pop("reviewed_blockers")))
    doc["candidate_id"] = delta["candidate_id"] = digest(as_json(dict(display=doc, proof=delta)))
    z.save(out / f"census_candidate_{tag}.json.gz", doc)
    z.save(out / f"census_evidence_{tag}.json.gz", delta)
    restored = rebuild(parent, z.read(out / f"census_evidence_{tag}.json.gz"))
    if restored != z.read(out / f"census_candidate_{tag}.json.gz"):
        raise ValueError("lossy serialization")
    sealed = root / "generations" / doc["candidate_id"]
    if compact and sealed.is_dir():
        # Avoid a new timestamped workbook and a duplicate CAS object on every restart.
        for ext in ("csv", "xlsx"):
            path = sealed / f"census_fill_{tag}.{ext}"
            (out / path.name).hardlink_to(path)
    else:
        writer(
            out,
            doc,
            work,
            gains,
            {},
            [],
            {},
            tag=tag,
            previous=parent,
            analysis=sources["rows"],
            diagnostics=sheets,
        )
    check_files(restored, out, tag)
    pins = {}
    for p in out.glob(f"census_*{tag}.*"):
        pins[p.name] = store.put(p.read_bytes())
        store.read(pins[p.name])
    result = dict(
        ledger=ledger,
        inputs=inputs,
        files=pins,
        candidate=doc["candidate_id"],
        keys=len(work),
        rechecked=len(reviewed),
        added=len(gains), reopened=sum(bool(d.get("reopened")) for d in work.values()),
        remaining=pending,
        counts=counts,
        types=Counter(code(t) for t in additions),
        seconds=time.monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(out / "balance.json", result)
    print(result["counts"], result["types"], pending)
    return result

from collections import defaultdict
from itertools import product
from au_ree_v3.census_display_standard import entry, cell
from au_ree_v3.census_recalculation import TARGETS, GROUPS
from au_ree_v3.census_display_recovery import native_resource_facts, select_readback_items
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.census_field_binding import coordinate_leads
from descriptive_run import HINTS, selection, collect, as_entry
from descriptive_evidence import clean, names
from forecast_scan import FIELDS, START
from evidence_links import binding_trace, dispatch, distinct_reason, projected_rows, field_pages

def read_descriptors(pid, edition, survey, fields):
    from archive_attributes import check
    from study_reuse import sentence_records, add, section_completion

    h = edition["sha256"]
    pages = survey.pages(h)
    primary = defaultdict(list)
    reader = dict(primary=primary, supplement=defaultdict(list), coverage=defaultdict(dict))
    for field in fields:
        reader["coverage"][pid, field][h] = dict(role_pages=[], name_and_role_pages=[])
    collect(h, pid, edition, pages, reader, requested=fields)
    if "latest_study" in fields:
        for section in getattr(survey, "reconstruction", {}).get(h, {}).get("sections", ()):
            if section["project"] == pid and (candidate := section_completion(section)):
                add(primary, pid, "latest_study", edition, survey, *candidate)
    for field in sorted(fields):
        if field in ("deposit_type", "development_stage"):
            check(pid, field, edition, survey, None, primary)
        if field in ("development_stage", "latest_study"):
            for n, page in enumerate(pages, 1):
                text = clean(page)
                if HINTS[field].search(text) and names(pid).search(text):
                    for fact in sentence_records(pid, field, n, text):
                        add(primary, pid, field, edition, survey, *fact)
    return dict(
        options={f: primary[pid, f] for f in sorted(fields)},
        signals={f: reader["coverage"][pid, f][h]["role_pages"] for f in sorted(fields)},
    )

def read_table(pid, edition, survey, fields, index, cache):
    from au_ree_v3.census_resource_review import assess_mre
    from binding_review import native_panel, native_review
    from au_ree_v3.census_binding_resources import BlankPageOCR
    from disclosure_review import model
    from disclosure_positions import REE, pat

    h = edition["sha256"]
    td = TemporalDecision(**edition["temporal_decision"])
    facts = defaultdict(list)
    audit = {}
    targeted = set(index["roles"].get("statement", ())) & set(index["aliases"].get(pid, ()))
    if "mre_status" in fields and pid in pat and targeted:

        class StatementImages(BlankPageOCR):
            def image_pages(self, sha, text_pages, keywords=()):
                return tuple(n for n in super().image_pages(sha, text_pages, keywords) if n in targeted)

        clock = {edition.get("display_temporal_key", edition["receipt_sha256"]): td}
        report = assess_mre(
            z.registry[pid],
            {h: edition},
            survey,
            StatementImages(survey, model, None, cache=cache),
            z.registry,
            clock,
            z.board["cutoff"],
            set(),
        )
        audit.update(
            statement_ocr_pages=sorted(targeted),
            ambiguous=len(report["ambiguous"]),
            excluded=len(report["excluded"]),
        )
        for hit in report["candidates"]:
            if REE.search(hit["context_quote"]) and pat[pid].search(hit["context_quote"]):
                facts["mre_status"].append(hit["entry"])
    record = getattr(survey, "reconstruction", {}).get(h, {})
    rows = projected_rows(survey, h)
    checks, held = [], []
    if rows:
        rows, held = native_panel(rows, survey.pages(h))
        audit["mixed_panels"] = [(r.physical_page, r.row_line) for r, _ in held]
    audit.update(native_rows=len(rows) if rows is not None else None,
                 corroboration=getattr(survey, "corroboration", {}).get((pid, h), []))
    for f, value, a, extra in native_resource_facts(z.registry[pid], edition, survey, td, discovered_rows=rows, row_checks=checks):
        if f in fields and survey.witness(h, a["page"], a["quote"]):
            facts[f].append(entry(value, "AS_REPORTED_RESOURCE", a, **extra))
    review = []
    if rows or held:
        patterns = {i: names(i) for i in index["aliases"]}
        pairs = [*zip(rows, checks, strict=True), *held]
        review = list(native_review(pid, h, survey.document(h), pairs, patterns))
    return dict(options=facts, signals=field_pages(record, fields, index), audit=audit, review=review)

def read_species(pid, edition, survey, fields, index):
    from au_ree_v3.census_display_oxide_geometry import coordinate_oxide_facts
    from archive_oxides import basket_gains, local_oxide_roles
    from oxide_unlabelled import unlabelled

    h = edition["sha256"]
    td = TemporalDecision(**edition["temporal_decision"])
    facts, signals, review = defaultdict(list), defaultdict(list), []
    for f, value, a, extra in coordinate_oxide_facts(z.registry[pid], edition, survey, td, fields):
        if f in fields and survey.witness(h, a["page"], a["quote"]):
            facts[f].append(entry(value, "AS_REPORTED_RESOURCE", a, **extra))
    for n, species, role in index["roles"].get("oxide", []):
        raw = survey.pages(h)[n - 1]
        review.extend(local_oxide_roles(raw, n, fields, survey.pages(h)[n-2] if n > 1 else ""))
        panel = unlabelled(raw.splitlines(), n, z.registry[pid]) if "Grand Total" in raw else None
        for s in species:
            f = "el_" + s.lower()
            if f in fields:
                signals[f].append([n, "UNIT" if panel and s in panel["fields"] else role])
        if "REOxide" in raw and edition["url"].startswith("https://announcements.asx.com.au/asxpdf/"):
            for row in basket_gains(edition, survey.document(h), z.pr[pid], n, z.board["cutoff"], z.store):
                if row["column_id"] in fields:
                    facts[row["column_id"]].append(row["entry"])
    return dict(options=facts, signals=signals, review=review)

def read_plan(pid, ed, survey, fields):
    from archive_plans import schedule, norm
    from forecast_run import inspect, collect, plan_review
    from production_reuse import read_schedules

    h = ed["sha256"]
    record = inspect(survey, ed, h)
    sections = [s for s in getattr(survey, "reconstruction", {}).get(h, {}).get("sections", ())
                if s["project"] == pid]
    record["study_mentions"] = sorted(set(record["study_mentions"]) | {s["page"] for s in sections})
    choices, other = collect(pid, fields, survey, {h: ed}, {h: record})
    cells = z.pr[pid]["cells"]
    if START in fields:
        choices[START].extend(read_schedules(survey, pid, cells, {h: ed}))
        study = next(iter(cells["latest_study"]["entries"]), None)
        pages = [norm(t) for t in survey.pages(h)]
        for n in record["study_mentions"] + [r["page"] for r in record["hits"].get(START, [])]:
            asset = names(pid).search(pages[n - 1])
            if asset and (item := schedule(survey, pid, ed, pages, n, study, asset[0])):
                choices[START].append(item)
    return dict(
        options=choices, signals={k: len(v) for k, v in record["hits"].items()}, secondary=len(other), secondary_readings=other,
        review=list(plan_review(pid, survey.pages(h), record["hits"], fields)),
        section_rates=[(s["page"], s["passage"]["role"], len(s["rates"])) for s in sections]
    )

def read_point(pid, ed, survey):
    from au_ree_v3.census_display_evidence import source_anchor
    from descriptive_evidence import proof_day

    h = ed["sha256"]
    options, leads = [], []
    for n, raw in enumerate(survey.pages(h), 1):
        for line, q, context, pair, bound in coordinate_leads(raw, z.registry[pid]):
            leads.append([n, line, pair, bound])
            if not (
                bound and pair["datum"] != "NOT_STATED" and names(pid).search(q) and survey.witness(h, n, q)
            ):
                continue
            proof = source_anchor(
                ed,
                page=n,
                quote=q,
                locator=f"PDF page {n}, line {line}",
                context=context,
                display_only=True,
                mcda_eligible=False,
                pair=pair,
                receipt=ed["receipt_sha256"],
            )
            proof.update(proof_day(ed["temporal_decision"]))
            options.append(
                entry(
                    pair["value"],
                    "SOURCE_EVIDENCE",
                    proof,
                    scope=z.registry[pid].name,
                    geometry_role="PROJECT_REPRESENTATIVE",
                    basis=pair["datum"],
                )
            )
    return dict(options={"coordinates": options}, signals=leads)

def route_editions(editions, index, survey, projects, jobs):
    """Keep a search alias separate from the right to use an edition for a project."""
    from archive_attributes import company
    from descriptive_evidence import proof_day

    links = defaultdict(set)
    for pid, pr in projects.items():
        for c in pr["cells"].values():
            for v in c["entries"]:
                links[v["evidence"].get("sha256")].add(pid)
    # Evidence limited to a printed row never makes the document eligible for other readers.
    from archive_inventory import edition
    from research.census_recovery.announcement_registry import AnnouncementRegistry
    survey.announcements = AnnouncementRegistry(
        survey, z.registry, {pid:names(pid) for pid in z.registry}, z.board["cutoff"], edition)
    scopes, leads = defaultdict(dict), defaultdict(set)
    for ed in editions:
        h = ed["sha256"]
        meta = index[h]
        for pid in meta["aliases"]:
            leads[pid].add(h)
        if not meta["pages"] or not proof_day(ed["temporal_decision"]):
            continue
        members = set(ed["project_ids"])
        for pid in set(meta["aliases"]) - members:
            if meta["aliases"][pid][0] == 1:
                bound, _ = jobs.run(
                    "cover",
                    [pid, h, z.registry[pid].developer, z.registry[pid].listing_code, "issuer-1"],
                    lambda: company(pid, clean(survey.pages(h)[0])[:1300]),
                )
                if bound:
                    members.add(pid)
        for pid in sorted(members | links[h]):
            if pid not in projects:
                continue
            existing = scopes[pid].get(h)

            def preference(row):
                td = row["temporal_decision"]
                return (
                    pid not in row["project_ids"],
                    not td["publication_date"],
                    td["cutoff"] != z.board["cutoff"],
                    pid not in row.get("issuer_listing", {}),
                    td["earliest_proven_public_date"] or "",
                    row["receipt_sha256"],
                )

            scoped = ed if pid in ed["project_ids"] else dict(ed, project_ids=sorted(members | {pid}))
            if not existing or preference(scoped) < preference(existing):
                scopes[pid][h] = scoped
    return scopes, leads


def group_fields(fields):
    domain = defaultdict(set)
    for f in fields:
        if f in HINTS or f == "coordinates":
            domain[f].add(f)
        elif f in FIELDS:
            domain["plans"].add(f)
        elif f.startswith("el_"):
            domain["species"].add(f)
            domain["table"].add(f)
        elif f.startswith(("mi_", "inf_", "mre_")):
            domain["table"].add(f)
        elif f not in GROUPS and f != "elements_reported":
            raise ValueError("unrouted field", f)
    return domain


def routed(domain, idx, pid):
    roles = idx["roles"]
    if domain == "table":
        return bool(roles.get("statement") or roles.get("oxide"))
    if domain == "species":
        return bool(roles.get("oxide"))
    if domain in {"plans", "latest_study"} and not roles.get("study"):
        return False
    if domain == "deposit_type":
        reg = z.registry[pid]
        if reg.developer and reg.name.startswith(reg.developer.split()[0] + " "):
            return True
    return pid in idx["aliases"] or domain in {"issuer_website", "coordinates", "listing"}


def extract(domain, pid, ed, survey, fields, index, cache):
    if domain == "species":
        return read_species(pid, ed, survey, fields, index)
    if domain == "table":
        return read_table(pid, ed, survey, fields, index, cache)
    if domain == "coordinates":
        return read_point(pid, ed, survey)
    if domain == "plans":
        return read_plan(pid, ed, survey, fields)
    return read_descriptors(pid, ed, survey, fields)


def read_project(pid, fields, scopes, index, rules, jobs, survey, cache):
    """Only a new edition or a change to its reader runs a document check."""
    domain = group_fields(fields)
    options, signals, refs = defaultdict(list), defaultdict(list), defaultdict(list)
    for h, ed, lane, columns in dispatch(scopes, domain, index, pid, survey, routed):
        deps = [
            z.pr[pid]["cells"][f]
            for f in {"plans": ("latest_study", "product"), "species": ("mre_scope",)}.get(lane, ())
        ]
        params = [pid, ed, sorted(columns), rules[lane], digest(as_json(deps))]
        if lane in {"table", "plans", "latest_study", "development_stage"} and hasattr(survey, "evidence_refs"):
            params.append(survey.evidence_refs[h])
            if lane == "table":
                params.append(digest(as_json(survey.corroboration.get((pid, h), []))))
        if ed["temporal_decision"]["cutoff"] != z.board["cutoff"]:
            params.append(z.board["cutoff"])
        if lane in ("table", "species"):
            roles = index[h]["roles"]
            params.append([roles.get(k) for k in (("oxide",) if lane == "species" else ("statement", "oxide"))])
            if lane == "table" and "mre_status" in columns:
                params.append(index[h]["aliases"].get(pid))
        row, ref = jobs.run(
            lane, params, lambda: extract(lane, pid, ed, survey, columns, index[h], cache)
        )
        for f in sorted(columns):
            refs[f].append(ref)
            options[f].extend(row["options"].get(f, []))
            marks = row["signals"]
            marks = marks.get(f) if isinstance(marks, dict) else marks
            if marks:
                signals[f].append([h, marks])
    return options, signals, refs


def prerequisite(f, cells):
    if f == "elements_reported":
        return sorted(k for k in cells if k.startswith("el_"))
    if f in TARGETS:
        return list(TARGETS[f])
    if f in FIELDS:
        return ["latest_study"] + ([] if f == "product" else ["product"])
    if f.startswith(("el_", "mi_", "inf_", "mre_date", "mre_cutoff")):
        return ["mre_scope"]
    return []


def calculated(pid, field, cells, scope, survey, conflict):
    from au_ree_v3.census_display_statement_context import oxide_disclosure_counts
    from oxide_reuse import group_measurement
    from projection import fingerprint

    items = {f: cells[f]["entries"] for f in prerequisite(field, cells)}
    if field == "elements_reported":
        from materialize import direct_oxides
        items, counts = direct_oxides(items), []
        for value, proof, extra in oxide_disclosure_counts(items):
            components = [
                v for vs in items.values() for v in vs if v["statement_id"] == extra["statement_id"]
            ]
            proof["metadata"].update(
                input_ids=[fingerprint(v) for v in components],
                time_and_scope=components[0]["evidence"]["metadata"],
                rule="oxide_disclosure_counts",
                formula="distinct published oxide fields / 15",
                precision="INTEGER_COUNT",
            )
            counts.append(entry(value, "REVIEWED_ORIGINALS", proof, **extra))
        return counts, {"statements": len(counts)}
    audit = dict(missing=[k for k, v in items.items() if not v], rejected=[])
    if any(v.get("material") == "INDICATIVE_MIX" for rows in items.values() for v in rows):
        audit["rejected"].append("歷史礦床示意組成不能用於現行資源彙總。")
        items = {k: [v for v in vals if v.get("material") != "INDICATIVE_MIX"] for k, vals in items.items()}
        audit["missing"] = [k for k, v in items.items() if not v]
    if conflict or audit["missing"]:
        return [], dict(audit, conflict=conflict)
    choices = []
    for values in product(*items.values()):
        try:
            choices.append(group_measurement(pid, field, values, dict(cells=cells), scope, survey, audit))
        except ValueError as exc:
            audit["rejected"].append(str(exc))
    audit["eligible"] = len(choices)
    if len(choices) == 1 and cells[field]["entries"]:
        from binding_review import compare_reported
        if comparison := compare_reported(choices[0], cells[field]["entries"], items):
            audit["display_comparison"] = comparison
    return choices if len(choices) == 1 else [], audit


def direct(pid, f, options, cells, survey):
    from forecast_run import select
    from reuse_projection import witness
    from oxide_historical import verified_annual
    from binding_review import matches_statement

    records = {digest(as_json(t)): t for t in options}
    values = [records[k] for k in sorted(records)]
    if not values:
        return []
    if f in HINTS:
        accepted, conflict = selection(pid, f, values)
        if not accepted or conflict:
            return []
        item = as_entry(pid, f, accepted)
        if "scope" in accepted["metadata"]:
            item["scope"] = accepted["metadata"]["scope"]
        values = [item]
    elif f in FIELDS:
        values = select(values)
    elif f == "coordinates":
        if len({v["value"] for v in values}) != 1:
            return []
        values = values[:1]
    else:
        if "mre_scope" in prerequisite(f, cells):
            parents = cells["mre_scope"]["entries"]
            values = [
                v
                for v in values
                if v.get("material") == "INDICATIVE_MIX"
                or verified_annual(pid, f, v, parents, survey, z.registry, z.board["cutoff"])
                or any(matches_statement(v, parent, clean) for parent in parents)
            ]
        values = select_readback_items(f, values)
    for item in values:
        proof = item["evidence"]
        if not survey.witness(proof["sha256"], proof["page"], proof["quote"]):
            return []
        witness(item, survey.cas)
    return list(values)


def decide(pid, f, values, cells, scope, survey, conflict, report=None):
    detail = {"candidates": len(values)}
    chosen = [] if conflict else direct(pid, f, values, cells, survey)
    method = (
        "descriptive"
        if f in HINTS
        else "forecast"
        if f in FIELDS
        else "geo"
        if f == "coordinates"
        else "oxide"
        if f.startswith("el_")
        else "mass"
    )
    note = "同案原件已核對，保留原報版本、用途及定位。"
    if chosen and chosen[0].get("material") == "INDICATIVE_MIX":
        note = chosen[0]["scope"] + "。保留原文及示意性質，不計入現行聲明、分項計數、衍生或 MCDA。"
    if chosen and (check := chosen[0]["evidence"].get("metadata", {}).get("cross_check")) and "total_minus_classes_tonnes" in check:
        note = (chosen[0]["scope"] + "。原報總噸數減分類合計差 " + check["total_minus_classes_tonnes"]
                + " t。僅展示歷史直報品位，不用於現行計數、推算或 MCDA。")
    if not chosen and not values and (f in TARGETS or f == "elements_reported"):
        chosen, detail["calculation"] = calculated(pid, f, cells, scope, survey, conflict)
        method = "recalculation"
        note = "依同版聲明及合格分項重算，輸入與精度見證據。"
    if report and not conflict and not chosen and not values:
        detail["reported_context"] = {k: v for k, v in report.items() if k not in ("entries", "note")}
        chosen, note = report["entries"], report["note"]
        detail["candidates"] += len(chosen)
    if not chosen:
        return dict(audit=detail, addition=None)
    if chosen[0]["evidence"].get("metadata", {}).get("role") == "R-SCOPE-PROJECT-TOTAL":
        note = "政府彙編列示專案合計與資源日期。保留表列業主，不推定開發商、JORC 分類或全礦組成。"
    addition = dict(project_id=pid, column_id=f, method=method, entry=chosen[0],
                    extra_entries=chosen[1:], note=note)
    return dict(audit=detail, addition=addition)


def dependencies(fields, cells):
    pending = set(fields)
    while pending:
        ready = sorted(f for f in pending if not pending.intersection(prerequisite(f, cells)))
        if not ready:
            raise ValueError("circular prerequisites", pending)
        yield from ready
        pending.difference_update(ready)


def linked_distributions(editions, index, view, jobs, rules):
    from oxide_distribution import historical_mixes
    from oxide_historical import annual_readings
    from urllib.parse import urlsplit

    mixes = defaultdict(list)
    for ed in editions:
        h = ed["sha256"]
        marks = index[h]["roles"].get("oxide", ())
        if urlsplit(ed["final_url"]).hostname not in {"www.ga.gov.au", "ga.gov.au"}:
            pages = [pg for pg, species, _ in marks if len(species) >= 2]
            ids = sorted(index[h]["aliases"])
            if len(pages) >= 2 and ids:
                readings, ref = jobs.run(
                    "historical", [ed, pages, ids, rules["historical"], z.board["cutoff"]],
                    lambda: list(annual_readings(ed, view, z.registry, z.board["cutoff"], pages, ids)),
                )
                for i, f, record in readings:
                    mixes[i, f].append((record, ref))
            continue
        pages = [pg for pg, _, _ in marks]
        if not pages:
            continue
        readings, ref = jobs.run(
            "historical",
            [ed, pages, rules["historical"]],
            lambda: list(historical_mixes(ed, view, z.registry, z.board["cutoff"], pages)),
        )
        for i, f, record in readings:
            mixes[i, f].append((record, ref))
    return mixes


def prepare_readings(parent, work, scoped, index, rules, jobs, view, cache):
    """Resolve the entire project routing graph before committing any cell choice."""
    from reported_context import read_history, review
    from resource_feedback import statement_feedback
    from binding_review import prepare_routes

    history_pack = read_history(jobs, parent["cutoff"])
    batches = {}
    for pid in sorted({i for i, f in work}):
        cols = {f for i, f in work if i == pid}
        scope = scoped[pid]
        window = current_review(pid, scope, index, view, parent["cutoff"], jobs, rules["window"]) if "mre_scope" in cols else None
        context = review(pid, cols, scope, index, view, parent["cutoff"], rules, jobs, history_pack)
        if hasattr(view, "details"):
            from window_disclosures import read_context, open_review, dated_scope
            window = dated_scope(pid, window, index)
            open_review(pid, z.pr[pid], window, work, cols)
            view.details[pid] = read_context(z.pr[pid], index, scope, view, jobs, rules["sections"], window, cols, context)
        readings = read_project(pid, cols, scope, index, rules, jobs, view, cache)
        report = statement_feedback(z.registry[pid], scope, index, view, jobs, rules, parent["cutoff"], cols, readings)
        batches[pid] = dict(fields=cols, window=window, context=context, readings=readings, report=report)
    if hasattr(view, "reconstruction"):
        rows = prepare_routes(jobs, z.pr, batches, view, scoped, rules, index, read_table)
        if hasattr(view,"announcements"):
            from research.census_recovery.announcement_registry import supplemental_rows
            view.caption_rows.extend(supplemental_rows(rows,view.announcements,jobs,rules,batches))
    return batches


def choose_fields(pid, batch, scope, index, rules, jobs, view, cache, work, gains, reviewed,
                  supplemental, conflicts, history, leads, footprint):
    from descriptive_run import NEED
    from binding_review import review_reason
    from resource_feedback import refresh_options

    cols, context, window = batch["fields"], batch["context"], batch["window"]
    cells = z.pr[pid]["cells"]
    options, signals, refs = batch["readings"]
    for field in dependencies(cols, cells):
        key = pid, field
        row = work[key]
        changed = any((pid, k) in gains for k in prerequisite(field, cells))
        refresh_options(field, changed, batch["readings"], cells, FIELDS,
                        lambda: read_project(pid, {field}, scope, index, rules, jobs, view, cache))
        operands = {k: cells[k]["entries"] for k in prerequisite(field, cells)}
        relevant = {k: rules[k] for k in group_fields([field])}
        relevant["selection"] = rules["selection"]
        if field.startswith(("mre_", "inf_", "mi_", "el_")):
            relevant["feedback"] = rules["feedback"]
        if field in TARGETS or field == "elements_reported":
            relevant["derive"] = rules["derive"]
        if key in supplemental and not options[field] and cells["mre_scope"]["entries"]:
            relevant["historical"] = rules["historical"]
            for item, ref in supplemental[key]:
                options[field].append(item)
                refs[field].append(ref)
        sources = sorted({v["evidence"]["sha256"] for vs in operands.values() for v in vs})
        stamps = [scope[h]["temporal_decision"]["decision_id"] if h in scope else None for h in sources]
        inputs = [
            pid,
            field,
            z.board["cutoff"],
            relevant,
            digest(as_json(options[field])),
            digest(as_json(operands)),
            stamps,
            conflicts.get(key),
            digest(as_json(context[field])) if field in context else None,
        ]
        data, stamp = jobs.run(
            "decision",
            inputs,
            lambda: decide(pid, field, options[field], cells, scope, view, conflicts.get(key), context.get(field)),
        )
        ev = dict(
            input_candidates=len(options[field]), decision=stamp,
            project_sources=footprint,
            readings=refs[field],
            signals=signals[field],
            prerequisites=list(operands),
            rules=relevant,
            **data["audit"],
        )
        if field == "mre_scope" and window:
            ev["resource_review"] = window
            ev["scope_search"] = batch["report"]
        ev["candidate_count"] = ev.pop("candidates")
        reason = review_reason(row, scope, leads, history, signals[field], index, pid)
        if gain := data["addition"]:
            gains[key] = gain
            cells[field] = cell([gain["entry"], *gain["extra_entries"]])
            reason = gain["note"]
            ev["selected"] = gain["entry"]["evidence"]
        elif ev.get("calculation", {}).get("rejected"):
            reason = " ".join(dict.fromkeys(ev["calculation"]["rejected"])) + " " + reason
        elif options[field]:
            reason = "有原文候選，但未通過同版範圍、唯一選值或證據核對。" + reason
        elif missing := ev.get("calculation", {}).get("missing"):
            reason = "缺同版輸入 " + "、".join(missing) + "。" + reason
        elif field in NEED and not reason:
            reason = NEED[field]
        ev["trace"] = binding_trace(row, ev, operands, scope, history, conflicts.get(key))
        reviewed[key] = dict(
            project_id=pid, column_id=field, lane=row["group"], reason=distinct_reason(reason), evidence=ev
        )


def process_board(parent, work, editions, index, rules, jobs, view, cache):
    from oxide_exclusions import conflicting_entries
    from binding_review import missing_history

    supplemental = linked_distributions(editions, index, view, jobs, rules)
    scoped, leads = route_editions(editions, index, view, z.pr, jobs)
    conflict_sources = sorted(
        {
            (row["project_id"], pair["identity"]["source_sha256"])
            for row in z.ev["sources"]["oxide/conflicts"]
            for pair in row["conflict"]
        }
    )

    def compare():
        return [[i, f, value] for (i, f), value in conflicting_entries(scoped, view).items()]

    if all(h in scoped[i] for i, h in conflict_sources):
        comparisons, _ = jobs.run("conflicts", [conflict_sources, rules["derive"]], compare)
        conflicts = {(i, f): value for i, f, value in comparisons}
    else:
        conflicts = {
            (r["project_id"], r["column_id"]): dict(missing_original=True)
            for r in z.ev["sources"]["oxide/conflicts"]
        }
    gains, reviewed = {}, {}
    previous = z.read(z.W / "restore/lost_audit.json")
    batches = prepare_readings(parent, work, scoped, index, rules, jobs, view, cache)
    for pid, batch in batches.items():
        scope = scoped[pid]
        history = missing_history(pid, scope, jobs.store, previous)
        footprint = jobs.store.put(as_json(dict(registered=sorted(scope), historical=history,
                                              unbound=sorted(leads[pid] - scope.keys()))))
        choose_fields(pid, batch, scope, index, rules, jobs, view, cache, work, gains, reviewed,
                      supplemental, conflicts, history, leads[pid], footprint)
    if hasattr(view, "reconstruction"):
        from evidence_links import audit_derivations, pack
        from binding_review import annotate
        view.preselection = annotate(jobs, z.pr, reviewed, view, pack, scoped)
        view.derivations = audit_derivations(z.pr, scoped, view, conflicts, jobs)
    return gains, reviewed


def previous_additions(number, store):
    import gzip

    name = f"census_evidence_r{number}.json.gz"
    report = z.read(PARENT / f"round_summary_r{number}.json")
    if name in report["artifacts"]:
        raw = (PARENT / name).read_bytes()
        if digest(raw) != report["artifacts"][name]:
            raise ValueError("history SHA", name)
    else:
        raw = store.read(report["engineering"]["delivery"]["files"][name])
    return json.loads(gzip.decompress(raw))["additions"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--workspace", type=Path, default=U)
    cli.add_argument("--round", type=int, default=345)
    cli.add_argument("--readers", nargs="+", default=LANES)
    args = cli.parse_args()
    if (args.round == 345) != (args.workspace.resolve() == U.resolve()):
        cli.error("choose a separate workspace for each new projection")
    main(args.workspace, args.round, args.readers)
