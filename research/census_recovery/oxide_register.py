"""Verify acquisition, read scope witnesses and keep documents addressable by SHA."""

from oxide_intake import C, S, editions, routes, reg, cutoff, parent, P, save, oldstores
from au_ree_v3.census_discovery import eligible_discoveries
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
import os, json

if __name__ == "__main__":
    log = dict(
        schema="census-discovery-v1",
        parent=parent,
        depth=2,
        demands={pid: ["OXIDES"] for pid in P},
        routes=list(routes.values()),
        editions=editions,
    )
    ref = C.put(json.dumps(log, sort_keys=True).encode())
    ck = dict(parent=parent, discovery_sha256=ref, previous_discovery_sha256=None)
    held = {e["sha256"] for e in editions if any(s.path(e["sha256"]).exists() for s in oldstores)}
    with using_pdf_parse_cache(S.parent / "views"):
        ok = list(eligible_discoveries(ck, reg, C, held, cutoff))
    checked = {v["receipt"]: v for v in ck["catalogue_checks"]}
    eligible = [
        dict(e, project_ids=sorted(checked[e["receipt_sha256"]]["witnesses"]))
        for e in ok
        if checked[e["receipt_sha256"]]["temporal"]["status"] == "ELIGIBLE"
    ]
    save("catalogue", ck)
    save("editions", eligible)
    print(len(editions), len(eligible), [(e["sha256"][:8], e["project_ids"]) for e in eligible])
