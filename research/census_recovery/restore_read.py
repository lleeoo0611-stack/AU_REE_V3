"""Re-extract replacement editions without inheriting the lost edition's authority."""

import re, resource, time
from collections import defaultdict
import inputs as z
from au_ree_v3.documents import DocumentCache
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.census_binding_resources import BlankPageOCR, oxide_panels
from au_ree_v3.census_display_recovery import native_resource_facts, public_studies
from au_ree_v3.census_display_oxide_geometry import coordinate_oxide_facts
from au_ree_v3.census_resource_review import assess_mre
from au_ree_v3.census_rule_trial_run import MODEL
from au_ree_v3.census_rule_trial import native_proposals
from au_ree_v3.census_display_standard import entry
from au_ree_v3.researcher_resource_rules import publication_bound

folder = z.W / "restore"
C = z.board["cutoff"]


def examine(i, ed, clock, fields):
    h = ed["sha256"]
    p = z.registry[i]
    ed = {"source_key": ed["receipt_sha256"], **ed}
    ox = {f for f in fields if f.startswith("el_")}
    d = z.survey.document(h)
    rows = []
    raw = list(native_resource_facts(p, ed, z.survey, clock, rebinding_rows=rows))
    for row in rows:
        row["evidence"].update(publication_bound(clock, C))
    return dict(
        pages=len(d.pages),
        source=h,
        project_id=i,
        temporal=clock.decision_id,
        url=ed["url"],
        native_rows=len(z.survey.resource_rows(h, p)),
        facts=[v for v in raw if v[0] in fields],
        proposals=list(native_proposals(z.pr[i], fields, rows, C, set(), entry)),
        geometry=list(coordinate_oxide_facts(p, ed, z.survey, clock, ox)),
        panels=[dict(source=k, readings=v) for k, v in oxide_panels(p, ed, z.survey, clock, ox).items()],
        labels={
            f: sorted(
                set(x.get("physical_page", x.get("page", 0)) for x in z.survey.operand_leads(h, f[3:] + "_ppm"))
            )
            for f in ox
        },
        studies=list(public_studies(p, ed, z.survey, clock)) if "latest_study" in fields else [],
    )


def run():
    start = time.monotonic()
    records = []
    mre = {}
    ocr = BlankPageOCR(z.survey, MODEL, 0)
    for row in z.read(z.base / "C.json"):
        i = row["project_id"]
        fields = {f for pid, f in z.keys("restore") if pid == i}
        docs = {e["sha256"]: e for e in z.editions if i in e["project_ids"]}
        qualified = {}
        for h, ed in docs.items():
            clock = TemporalDecision(**ed["temporal_decision"])
            if not publication_bound(clock, C) or clock.source_sha256 != h:
                raise ValueError(h)
            qualified[ed.get("display_temporal_key", ed["receipt_sha256"])] = qualified[ed["receipt_sha256"]] = (
                clock
            )
            record = examine(i, ed, clock, fields)
            print(
                i,
                h[:6],
                record["pages"],
                record["native_rows"],
                *[len(record[k]) for k in ("facts", "proposals", "geometry", "panels", "studies")],
                flush=True,
            )
            records.append(record)
            z.save(folder / "readings.json", records)
        if "mre_scope" in fields:
            mre[i] = assess_mre(
                z.registry[i], docs, z.survey, ocr, z.registry, qualified, C, row["missing_sha256"]
            )
            z.save(folder / "mre.json", mre)
    for e in z.read(folder / "editions.json"):
        if e["kind"] == "html":
            h = e["sha256"]
            rows = DocumentCache().html(z.store.read(h), h).fragments
            z.save(
                folder / "web.json",
                dict(
                    source=h,
                    fragments=len(rows),
                    mentions=[
                        x.text[:180]
                        for x in rows
                        if re.search("resource estimate|rare earth|Nd2O3|La2O3|ppm|TREO", x.text, re.I)
                    ],
                ),
            )
    return dict(seconds=time.monotonic() - start, maxrss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views") as cache:
        z.save(folder / "metrics.json", run() | cache.statistics())
