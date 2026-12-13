"""Reconcile the incremental archive review against the immutable 93 × 45 parent."""

from collections import Counter
from copy import deepcopy
import json
import resource
from materialize import rebuild
import time

from archive_inventory import U, verified_documents
from export_grid import writer, code
from archive_scope import review_records
from gap_diagnosis import diagnostics, compare_sources, trace_sheets
from projection import as_json, digest, indexed, project, standard_coverage
from reuse_projection import PARENT, apply, attribution, check_files, reconcile, STORE as prior_store
import inputs as z

OUT = U / "output"
STORE = z.ContentStore(U / "cas")
LANES = ("resources", "oxides", "traits", "plans", "locations", "titles", "wa", "scope")


def frozen():
    report = z.read(PARENT / "round_summary_r344.json")
    for path, h in report["artifacts"].items():
        if digest((PARENT / path).read_bytes()) != h:
            raise ValueError("baseline fingerprint mismatch", path)
    parent = z.read(PARENT / "census_candidate_r344.json.gz")
    proof = z.read(PARENT / "census_evidence_r344.json.gz")
    if not parent["candidate_id"] == report["candidate_id"] == proof["candidate_id"]:
        raise ValueError("different parent candidate")
    prior = json.loads(prior_store.read(report["engineering"]["delivery"]["ledger"]))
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
        if "recheck" in d:
            d["prior_review"] = d.pop("recheck")
        d["reason"] = d["reason"].removeprefix("沿用 R343 · ")
    return parent, work, proof


def merge(work):
    gains, reviewed, counts = {}, {}, {}
    for lane in LANES:
        folder = U / lane
        rows = indexed(list(review_records()) if lane == "scope" else z.read(folder / "findings.json"))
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
            if lane == "scope":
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


def archive_inputs():
    paths = list(U.glob("*/*.json")) + [U / "editions.json", U / "archive_inventory.json"]
    pins = {}
    for path in sorted(paths):
        if path.parent.name == "output" or path.name in {"warm.json", "metrics.json", "missing.json"}:
            continue
        pins[str(path.relative_to(U))] = STORE.put(path.read_bytes())
    return STORE.put(as_json(pins))


def main():
    start = time.monotonic()
    OUT.mkdir(exist_ok=True)
    parent, work, prior = frozen()
    gains, reviewed, counts = merge(work)
    doc = deepcopy(parent)
    projects = apply(doc, work, gains, reviewed, store=STORE, predecessor="R344")
    diff = reconcile(doc, parent, work, gains, [])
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
            "R343": z.read(PARENT / "census_evidence_r343.json.gz")["additions"],
            "R344": prior["additions"],
            "R345": additions,
        },
        attribution,
    )
    sheets.extend([comparison, *trace_sheets(reviewed)])
    ledger = STORE.put(as_json([work[k] for k in sorted(work)]))
    inputs = archive_inputs()
    delta = dict(
        parent_candidate_id=parent["candidate_id"],
        cutoff=doc["cutoff"],
        additions=additions,
        rechecked=[reviewed[k] for k in sorted(reviewed)],
        changes=diff,
        remaining=pending,
        scope=counts,
        archived=archive_index(),
        prior_sources=sources,
        new_sources=attribution(additions),
        gap_groups=groups,
        history=history,
        ledger=ledger,
        inputs=inputs,
        terminal_pages=z.read(U / "scope/terminal_pages.json"),
    )
    doc["candidate_id"] = delta["candidate_id"] = digest(as_json(dict(display=doc, proof=delta)))
    z.save(OUT / "census_candidate_r345.json.gz", doc)
    z.save(OUT / "census_evidence_r345.json.gz", delta)
    restored = rebuild(parent, z.read(OUT / "census_evidence_r345.json.gz"))
    if restored != z.read(OUT / "census_candidate_r345.json.gz"):
        raise ValueError("lossy serialization")
    writer(
        OUT,
        doc,
        work,
        gains,
        {},
        [],
        {},
        tag="r345",
        previous=parent,
        analysis=sources["rows"],
        diagnostics=sheets,
    )
    check_files(restored, OUT, "r345")
    pins = {}
    for p in OUT.glob("census_*r345.*"):
        pins[p.name] = STORE.put(p.read_bytes())
        STORE.read(pins[p.name])
    result = dict(
        ledger=ledger,
        inputs=inputs,
        files=pins,
        candidate=doc["candidate_id"],
        keys=len(work),
        rechecked=len(reviewed),
        added=len(gains),
        remaining=pending,
        counts=counts,
        types=Counter(code(t) for t in additions),
        seconds=time.monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(OUT / "balance.json", result)
    print(result["counts"], result["types"], pending)


if __name__ == "__main__":
    main()
