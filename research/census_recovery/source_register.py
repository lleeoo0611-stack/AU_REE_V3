"""Track physical PDF coverage once per unique SHA, separately from Project / purpose passes."""

import time, resource
from collections import defaultdict
from hashlib import sha256
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache, parser_source_fingerprint
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.researcher_resource_rules import publication_bound
import inputs as z
from prepare import reference


def register():
    target = z.W / "output/source_register.json"
    start = time.monotonic()
    before = z.read(target) if target.is_file() else {"documents": {}, "runs": []}
    fp = parser_source_fingerprint("documents.py", "census_input_diagnosis.py", "pdf_parse_cache.py")
    sources = defaultdict(list)
    for e in z.editions:
        sources[e["sha256"]].append(e)
    seen = {}
    reuse = 0
    with using_pdf_parse_cache(z.W / "views") as cache:
        for h, editions in sorted(sources.items()):
            if h in before["documents"] and before["documents"][h]["parser"] == fp:
                d = before["documents"][h]
                reuse += 1
            else:
                raw = z.store.read(h)
                if sha256(raw).hexdigest() != h:
                    raise ValueError(h)
                pages = z.survey.pages(h)
                d = dict(
                    parser=fp,
                    pages=len(pages),
                    bytes=len(raw),
                    blank=[n for n, t in enumerate(pages, 1) if not t.strip()],
                )
            d["projects"] = sorted({i for e in editions for i in e["project_ids"]})
            d["sources"] = []
            for e in editions:
                temporal = TemporalDecision(**e["temporal_decision"])
                if temporal.source_sha256 != h or not publication_bound(temporal, z.board["cutoff"]):
                    raise ValueError(h)
                d["sources"].append(
                    dict(
                        temporal=temporal.decision_id,
                        receipt=e["receipt_sha256"],
                        url=e["url"],
                        projects=e["project_ids"],
                    )
                )
            seen[h] = d
            if len(seen) % 50 == 0:
                print("registered", len(seen), flush=True)
        metrics = cache.statistics()
    result = dict(
        documents=seen,
        unique=len(seen),
        pages=sum(v["pages"] for v in seen.values()),
        runs=before["runs"]
        + [
            dict(
                metrics,
                seconds=time.monotonic() - start,
                maxrss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                reuse=reuse,
            )
        ],
    )
    z.save(target, result)
    print(result["unique"], result["pages"], result["runs"][-1])


if __name__ == "__main__":
    for p in z.W.glob("*/cas"):
        reference(p, z.W / "cas")
    z.editions = z.load_editions()
    z.survey = z.CensusSourceSurvey(z.editions, z.store.root)
    register()
