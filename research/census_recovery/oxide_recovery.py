"""Read oxide headers and values on each eligible source, memoizing a shared panel once."""

import re, resource, time, collections, json, os
import inputs as z
from au_ree_v3.census_display_paired_oxides import paired_original_oxide_grades
from au_ree_v3.census_display_recovery import native_resource_facts
from au_ree_v3.census_display_oxide_geometry import coordinate_oxide_facts
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_binding_resources import eligible_oxide_edition
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.resource_attribute_geometry import (
    reviewed_reaffirmed_oxides,
    reviewed_direct_magnet_oxide,
    reviewed_total_magnet_oxide,
    reviewed_reported_oxide_groups,
)
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.issuer_status import discover_named_project_witnesses
from au_ree_v3.resource_table_binding import candidate_numeric_spans
from au_ree_v3.sources import ContentStore

out = z.W / "oxide"
cutoff = z.board["cutoff"]
fields = {"el_" + s.lower() for s in TOTAL_REO_15}
requested = collections.defaultdict(set)
for pid, f in z.keys("oxide"):
    requested[pid].add(f)
lookup = {s.casefold(): s for s in TOTAL_REO_15}
species = re.compile(r"\b(?:" + "|".join(TOTAL_REO_15) + r")\b", re.I)
digits = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
formulas = re.compile(
    r"(?i)conversion factors?|molar mass|atomic weight|(?:TREO|MREO|HREO|LREO|REOs?)\W{0,3}(?:=|is (?:the|calculated))"
)
product = re.compile(r"(?i)\bmrec\b|mixed (?:ree|rare earth) carbonate|wt% in MREC|mixed carbonate product")
test = re.compile(r"(?i)\b(?:assay|intercept|metallurgical|drillhole|testwork|composite|concentrate|recoveries)\b")
measured = re.compile(
    r"(?i)\b(?:measured|indicated|inferred|total|resource|tonnes|estimate|JORC|MRE|ppm|distribution)\b"
)


def record_page(text, page):
    text = text.translate(digits)
    distinct = sorted({lookup[m[0].casefold()] for m in species.finditer(text)})
    if not distinct:
        return {}
    marks = []
    for j, line in enumerate(text.splitlines(), 1):
        if not species.search(line):
            continue
        folded = " ".join(line.split())
        amounts = candidate_numeric_spans(line, page, j)
        marks.append(dict(line=j, label=folded[:320], tokens=[v.text for v in amounts]))
    return dict(
        page=page,
        species=distinct,
        rows=marks,
        mentions=[
            k
            for k, r in (
                ("PRODUCT", product),
                ("SAMPLE_OR_PROCESS", test),
                ("DEFINITION", formulas),
                ("RESOURCE_OR_UNIT", measured),
            )
            if r.search(text)
        ],
    )


def inputs():
    survey = z.survey
    available = list(z.editions)
    # Source scoped publication and mapping are checked before registering acquired objects.
    for e in z.read(out / "editions.json"):
        if e not in available:
            available.append(e)
    expanded = [e for e in available if e["kind"] == "pdf" and set(e["project_ids"]).intersection(requested)]
    qual = {}
    scopes = collections.defaultdict(dict)
    for e in expanded:
        if "cutoff" not in e["temporal_decision"]:
            from au_ree_v3.source_inventory import validate_edition_proofs, CheckedSourceBody
            from au_ree_v3.contracts.temporal import evaluate_temporal
            from au_ree_v3.census_discovery import ZONE

            body = CheckedSourceBody(z.store, e["sha256"], z.store.read(e["sha256"]))
            td = evaluate_temporal(
                source_sha256=body.digest,
                cutoff=cutoff,
                observation_role="DOCUMENT",
                publication_date=e["publication_date"],
                acquired_at=e["acquired_at"],
                reacquired_at=e["reacquired_at"],
                evidence=validate_edition_proofs(body, e, ZONE),
            )
            if td.decision_id != e["temporal_decision"]["decision_id"]:
                raise ValueError("Incomplete publication control")
            e = dict(e, temporal_decision=td.to_dict())
        else:
            td = TemporalDecision(**e["temporal_decision"])
        h = e["sha256"]
        if td.source_sha256 != h or td.status != "ELIGIBLE" or not publication_bound(td, cutoff):
            continue
        qual[e.get("display_temporal_key", e["receipt_sha256"])] = td
        for pid in set(e["project_ids"]) & set(requested):
            prior = scopes[pid].get(h)
            if prior and prior["temporal_decision"].get("publication_date"):
                continue
            scopes[pid][h] = dict(e, source_key=e.get("source_key", e["url"]))
    return scopes, qual, survey


def extract():
    initial = time.monotonic()
    scopes, qual, survey = inputs()
    cache = out / "extract"
    cache.mkdir(exist_ok=True)
    physical = {}
    panels = {}
    recaps = {}
    for pid in sorted(requested):
        project = z.registry[pid]
        scope = scopes[pid]
        names = z.pr[pid]["name"]
        existing = {f: x["entries"] for f, x in z.pr[pid]["cells"].items() if f not in fields}
        rows = []

        def take(it):
            for f, v, a, b in it:
                if f in fields or f in ("ndpr", "magnet_reo", "hree_dytb"):
                    rows.append([f, entry(v, "AS_REPORTED_RESOURCE", a, **b)])

        for f in [
            paired_original_oxide_grades,
            reviewed_reaffirmed_oxides,
            reviewed_direct_magnet_oxide,
            reviewed_total_magnet_oxide,
            reviewed_reported_oxide_groups,
        ]:
            take(f(existing, project, scope, survey, qual))
        for h, e in scope.items():
            td = eligible_oxide_edition(e, qual)
            if h not in physical:
                key = cache / (h + ".json")
                if not key.exists():
                    survey.cas.read(h)
                    doc = survey.document(h)
                    item = dict(sha256=h, pages=len(doc.pages) if doc else 0, empty_pages=[], occurrences=[])
                    for pg, t in enumerate(survey.pages(h), 1):
                        if not t.strip():
                            item["empty_pages"].append(pg)
                        found = record_page(t, pg)
                        if found:
                            item["occurrences"].append(found)
                    z.save(key, item)
                physical[h] = z.read(key)
            if not physical[h]["pages"]:
                continue
            key = cache / (h + "-" + pid + "-" + td.decision_id + ".json")
            if not key.exists():
                first = len(rows)
                take(native_resource_facts(project, e, survey, td))
                take(coordinate_oxide_facts(project, e, survey, td, fields))
                z.save(key, rows[first:])
            else:
                rows.extend(z.read(key))
        panels[pid] = rows
        recaps[pid] = {
            h: dict(
                url=e["url"], receipt_sha256=e["receipt_sha256"], decision=e["temporal_decision"]["decision_id"]
            )
            for h, e in scope.items()
        }
        print(names[:19], len(scope), len(rows), sorted({f for f, x in rows} & requested[pid]), flush=True)
    z.save(
        out / "reread.json.gz",
        dict(
            sources=physical,
            panels=panels,
            scope=recaps,
            seconds=time.monotonic() - initial,
            peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        extract()
