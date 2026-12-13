"""Reopen scoped PDF editions by SHA and apply the existing source, resource and table readers."""

from disclosure_catalogues import *
import inputs as z
import resource, time, pymupdf
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_binding_resources import BlankPageOCR
from au_ree_v3.census_resource_review import assess_mre
from au_ree_v3.census_table_selection import select_table, resource_tables, table_options
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.issuer_status import discover_named_project_witnesses
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.census_discovery import eligible_discoveries
from au_ree_v3.sources import IntegrityError
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from dataclasses import replace

model = Path(os.getenv("OCR_MODEL", "/usr/share/tesseract-ocr/5/tessdata/eng.traineddata"))
old = ev["sources"]["other/scope"]


def register():
    document = {
        "schema": "census-discovery-v1",
        "parent": parent,
        "depth": 4,
        "demands": {i: ["estimate"] for i in P},
        "routes": list(routes.values()),
        "editions": editions,
    }
    check = {
        "parent": parent,
        "discovery_sha256": C.put(json.dumps(document, sort_keys=True).encode()),
        "previous_discovery_sha256": None,
    }
    list(
        eligible_discoveries(check, reg, C, set(x["sha256"] for x in z.read(z.base / "eligible.json.gz")), cutoff)
    )
    # A publisher may write "North Dam Project" without the metal list in the registry.
    # Re-open the native original with a unique short form. These extra witnesses
    # only extend the list for review; selection always receives the unchanged registry.
    survey = CensusSourceSurvey(editions, C.root, research_timezone=ZONE)
    tally = Counter(
        re.split(
            r" (?:RE[E]|Scandium|Rare|Li[–-]|Mineral|Uranium|Kaolin|Critical|Niobium|Copper|Heavy|Project|—)",
            v.name,
            maxsplit=1,
        )[0].casefold()
        for v in reg.values()
    )
    for q, e in zip(check["catalogue_checks"], editions, strict=True):
        if q["status"] != "unbound":
            continue
        r = routes[e["url"]]
        for i in q["requested"]:
            name = rootname(i)
            if r["code"] not in bindings[i]["tickers"] or tally[name.casefold()] != 1:
                continue
            if len(name) < 5 or re.search(
                r"(?i)area [0-9]|scope|block [0-9]|tenements?|combined|^[^-]* — [^.]*\b(?:zone|cover|property|portion)\b",
                reg[i].name,
            ):
                continue
            ref = replace(reg[i], name=name + " Project")
            native = next(
                discover_named_project_witnesses(survey.document(e["sha256"]), e["source_key"], ref), None
            )
            if native:
                q.setdefault("routing_only", {})[i] = native
    save("registration", check)
    return {q["receipt"]: q for q in check["catalogue_checks"]}


def combine_early():
    for url, r in read(S / "early/routes.json", {}).items():
        if r["channel"] == "linked_public_pdfs":
            routes[url] = r
    for e in read(S / "early/editions.json", []):
        if e not in editions:
            editions.append(e)


def candidates(include_updates):
    proofs = defaultdict(dict)
    missing = defaultdict(list)
    extras = defaultdict(list)
    index = (
        (
            {q["receipt"]: q for q in read(S / "registration.json")["catalogue_checks"]}
            if "--worker" in sys.argv
            else register()
        )
        if include_updates
        else {}
    )
    for ed in z.editions + editions:
        h = ed["sha256"]
        te = ed["temporal_decision"]
        if te["status"] != "ELIGIBLE" or te["source_sha256"] != h:
            continue
        row = index.get(ed["receipt_sha256"])
        ids = (
            ed["project_ids"] if row is None else set(row.get("witnesses", {})) | set(row.get("routing_only", {}))
        )
        for i in set(P) & set(ids):
            if h not in old[i]["eligible_sha256"] and row is None:
                continue
            if h not in proofs[i] or te.get("publication_date"):
                proofs[i][h] = ed
    for i in P:
        for h in old[i]["eligible_sha256"]:
            if h in proofs[i]:
                continue
            body = z.store.read(h)
            if body.startswith(b"%PDF"):
                missing[i].append(h)
            else:
                extras[i].append(h)
    return proofs, missing, extras


def run(include_updates, cache):
    start = time.monotonic()
    scoped, missing, supplemental = candidates(include_updates)
    inventory = z.read(D / "final-a/census_field_binding_loop.json.gz")
    raster = inventory["ocr_pages"]
    previous = inventory["table_inventory"]
    del inventory
    digest = Counter()
    priors = {(x["sha256"], x["page"]) for x in raster}
    cases = defaultdict(list)
    for pid, scope in scoped.items():
        for h in scope:
            cases[h].append(pid)
    relevant = {
        r["sha256"]
        for r in routes.values()
        if r["channel"] == "linked_public_pdfs" and r["status"] == "PUBLIC_CAPTURED"
    }
    sub = sys.argv[sys.argv.index("--worker") + 1] if "--worker" in sys.argv else ""
    shift, step = map(int, sub.split("/")) if sub else (0, 1)
    streams = sorted(cases.items(), key=lambda kv: kv[0] not in previous)
    if sub:
        streams = streams[::-1][shift::step]
    for h, ids in streams:
        if "--early" in sys.argv and h not in relevant:
            continue
        done = S / "verified" / f"{h}.json.gz"
        if done.exists() and sorted(ids) == z.read(done)["scope"]:
            continue
        batch = [scoped[i][h] for i in ids]
        store = z.store if z.store.path(h).exists() else C
        store.read(h)
        clocks = {
            e.get("display_temporal_key", e["receipt_sha256"]): TemporalDecision(**e["temporal_decision"])
            for e in batch
        }
        survey = CensusSourceSurvey(batch, store.root, research_timezone=ZONE)
        ocr = BlankPageOCR(survey, model, None, prior=[t for t in raster if t["sha256"] == h], cache=cache)
        pages = survey.pages(h)
        checks = {}
        for i, e in zip(ids, batch):
            rev = assess_mre(reg[i], {h: e}, survey, ocr, reg, clocks, cutoff, set())
            rev["native_rows"] = [
                dict(
                    page=o["physical_page"],
                    quote=o["quote"],
                    roles=o["roles"],
                    variables=o["variables"],
                    scope=o["scope"],
                )
                for o in survey.resource_rows(h, reg[i])
            ]
            rev["aliases"] = [n for n, t in enumerate(pages, 1) if pat[i].search(t)]
            rev["witness"] = (
                next(discover_named_project_witnesses(survey.document(h), e.get("source_key") or h, reg[i]), None)
                if pages
                else None
            )
            rev["receipt_sha256"] = e["receipt_sha256"]
            rev["url"] = e["url"]
            rev["temporal_decision_id"] = e["temporal_decision"]["decision_id"]
            rev["ree_mentions"] = [
                n
                for n, t in enumerate(pages, 1)
                if re.search(r"(?i)\b(?:H?REEs?|TREO|REO|rare.earths?|NdPr|monazite|xenotime)\b", t)
            ]
            checks[i] = rev
        with pymupdf.open(stream=store.read(h), filetype="pdf") as pdf:
            native = list(
                resource_tables(h, ((n + 1, [w[:5] for w in pg.get_text("words")]) for n, pg in enumerate(pdf)))
            )
        legacy_ocr = [t for t in previous.get(h, []) if t["method"] == "ocr"]
        z.save(
            done,
            dict(
                sha256=h,
                scope=sorted(ids),
                pages=len(pages),
                native=native,
                prior_ocr_tables=legacy_ocr,
                projects=checks,
                ocr_records=len(ocr.records),
                ocr_reused=sum(k in priors for k in ocr.records),
            ),
        )
        digest["files"] += 1
        digest["pages"] += len(pages)
        print(
            digest["files"],
            h[:9],
            len(pages),
            "tables",
            len(native),
            {k: sum(len(rr[k]) for rr in checks.values()) for k in ["native_rows", "candidates", "ambiguous"]},
            flush=True,
        )
        survey.document.cache_clear()
        survey.native_rows.cache_clear()
        survey.resource_rows.cache_clear()
        survey.date_candidates.cache_clear()
        ocr.image_pages.cache_clear()
        ocr.read.cache_clear()
    if "--early" in sys.argv:
        save(
            "early_scan" + sub.replace("/", "_"),
            dict(
                digest,
                seconds=time.monotonic() - start,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            ),
        )
        return
    save("scoped", scoped)
    save("supplemental", supplemental)
    save("missing", missing)
    save(
        "updated_scan" if include_updates else "initial_scan",
        dict(
            digest,
            seconds=time.monotonic() - start,
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            ocr_model_sha256=sha256(model.read_bytes()).hexdigest(),
        ),
    )


if __name__ == "__main__":
    if "--early" in sys.argv:
        combine_early()
    with using_pdf_parse_cache(W / "views") as cache:
        run("--new" in sys.argv, cache)
