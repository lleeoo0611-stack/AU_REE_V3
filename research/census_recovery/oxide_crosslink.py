"""Reacquire archive reports for other registered projects explicitly named in the document."""

from oxide_intake import *
from au_ree_v3.census_discovery import discovery_seed
from au_ree_v3.source_inventory import verify_source_edition, CheckedSourceBody
from au_ree_v3.issuer_status import discover_named_project_witnesses
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache


def associate():
    extra = read(S / "appendices.json", [])
    base = read(S / "editions.json", [])
    associated = {(q["sha256"], p) for q in base for p in q["project_ids"]}
    captures = [*editions, *(r["edition"] for r in extra if r.get("edition"))]
    survey = CensusSourceSurvey(captures, C.root, research_timezone=ZONE)
    other = read(S / "crosslinks.json", [])
    existing = {v["receipt_sha256"] for v in base}
    for link in other:
        prior_link = link.get("edition")
        if not prior_link or prior_link["receipt_sha256"] in existing:
            continue
        h = prior_link["sha256"]
        verified = verify_source_edition(prior_link, CheckedSourceBody(C, h, C.read(h)), cutoff, ZONE)
        if verified.get("status") == "ELIGIBLE" and link.get("status") == verified:
            base.append(prior_link)
            associated.update((h, pid) for pid in prior_link["project_ids"])
    for ed in captures:
        h = ed["sha256"]
        if any(t["sha256"] == h for t in other):
            continue
        projects = set().union(*(ids for ids in issuers.values() if set(ed["project_ids"]) & ids)) | set(
            ed["project_ids"]
        )
        projects = {p for p in projects if (h, p) not in associated}
        if not projects:
            continue
        doc = survey.document(h)
        if doc is None:
            continue
        hits = {
            i: w
            for i in sorted(projects)
            if (w := next(discover_named_project_witnesses(doc, ed["source_key"], reg[i]), None))
        }
        if not hits:
            continue
        row = dict(sha256=h, source=ed["url"], discovered=hits)
        if set(ed["project_ids"]) == set(hits):
            row["edition"] = ed
        else:
            plan = dict(url=ed["url"], role="pdf", parents=[ed["receipt_sha256"]], projects=sorted(hits))
            result = next(
                iter(
                    public_responses(
                        [plan], "GET", 1, 25, 42 * 1024 * 1024, fetch_public, restricted_hosts=restricted
                    )
                )
            )
            row["request"] = dict(status=result.status, http_status=result.http_status, at=result.at)
            if result.status == "FETCHED" and sha256(result.payload).hexdigest() == h:
                prior = C.prior_captures()
                by = collections.defaultdict(list)
                for recs in prior.values():
                    for ref, receipt in recs:
                        by[receipt["sha256"]].append((ref, receipt))
                event, replay = capture_edition(
                    discovery_seed(plan),
                    result,
                    C,
                    SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(cutoff)),
                    prior,
                    by,
                )
                row["edition"] = replay
        if row.get("edition"):
            chk = verify_source_edition(row["edition"], CheckedSourceBody(C, h, C.read(h)), cutoff, ZONE)
            row["status"] = chk
            if chk["status"] == "ELIGIBLE":
                base.append(row["edition"])
                associated.update((h, p) for p in hits)
        print(h[:7], list(hits), row.get("request"), row.get("status", {}).get("status"), flush=True)
        other.append(row)
        save("crosslinks", other)
    save("editions", base)


if __name__ == "__main__":
    with using_pdf_parse_cache(W / "views"):
        associate()
