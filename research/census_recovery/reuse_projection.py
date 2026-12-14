"""Compare source reuse and apply only witnessed display gains against a frozen predecessor."""

import csv
from collections import Counter, defaultdict
from copy import deepcopy
import os
from pathlib import Path
import resource
import time
import openpyxl

from export_grid import writer, changes, board_rows, name, labels
from projection import (
    append_oxide_details,
    as_json,
    cell,
    digest,
    entries,
    indexed,
    key,
    project,
    standard_coverage,
)
import inputs as z

T = Path(os.environ["T"])
OUT = T / "output"
STORE = z.ContentStore(T / "cas")
PARENT = Path("docs/research")
LANES = ("identity", "geo", "deposit", "production", "study", "resource", "oxide")
PINS = (
    "identity/intakes.json",
    "identity/archive_pages.json",
    "geo/register.json",
    "oxide/pins.json",
    "oxide/editions.json",
)


def frozen():
    report = z.read(PARENT / "round_summary_r343.json")
    for f, h in report["artifacts"].items():
        if digest((PARENT / f).read_bytes()) != h:
            raise ValueError("changed parent artifact", f)
    board = z.read(PARENT / "census_candidate_r343.json.gz")
    proof = z.read(PARENT / "census_evidence_r343.json.gz")
    if not report["candidate_id"] == board["candidate_id"] == proof["candidate_id"]:
        raise ValueError("candidate mismatch")
    missing = {
        (i, f)
        for i, p in project(board).items()
        for f, c in p["cells"].items()
        if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}
    }
    work = indexed([r for r in proof["dispositions"] if r["outcome"] == "BLOCKED"])
    if missing != work.keys() or len(missing) != report["remaining"]:
        raise ValueError("parent coverage mismatch")
    return board, work, proof


def attribution(rows):
    existing = {(d["sha256"], i) for d in z.read(z.base / "eligible.json.gz") for i in d["project_ids"]}
    by = defaultdict(list)
    for r in rows:
        by[r["entry"]["evidence"]["sha256"]].append(r)
    records = []
    for h, batch in sorted(by.items(), key=lambda x: (-len(x[1]), x[0])):
        projects = sorted(set(r["project_id"] for r in batch))
        records.append(
            [
                h,
                batch[0]["entry"]["evidence"]["url"],
                "、".join(map(name, projects)),
                len(batch),
                sum((h, r["project_id"]) in existing for r in batch),
                "、".join(sorted({labels[r["column_id"]] for r in batch})),
            ]
        )
    return dict(
        primary_sha=len(records),
        multi_cell_sha=sum(x[3] > 1 for x in records),
        multi_cell_contribution=sum(x[3] for x in records if x[3] > 1),
        prior_eligible_same_project=sum(x[4] for x in records),
        rows=records,
    )


def witness(v, store=None):
    a = v["evidence"]
    meta = a["metadata"]
    h = a["sha256"]
    if store is None:
        store = STORE if STORE.path(h).exists() else z.store
    if not (a["url"] and a["locator"] and a["quote"] and str(v["value"]).strip() and store.read(h)):
        raise ValueError("incomplete evidence", h)
    td = a.get("temporal_check") or meta.get("temporal_check") or meta.get("temporal_decision") or {}
    clock = (
        a.get("temporal_decision_id")
        or meta.get("temporal_decision_id")
        or td.get("decision_id")
        or meta.get("time_and_scope")
    )
    if not clock or (td and (td["status"] != "ELIGIBLE" or td["source_sha256"] != h)):
        raise ValueError("unresolved temporal evidence", h, td.get("status"))
    if v.get("geometry_role") and not meta.get("display_only"):
        raise ValueError("representative location use")
    if "VERIFIED" in v["badges"]:
        raise ValueError("review only")


def updates(work):
    gains = {}
    evidence = {}
    totals = {}
    for lane in LANES:
        rows = indexed(z.read(T / lane / "findings.json"))
        batch = indexed(z.read(T / lane / "gains.json"))
        if not batch.keys() <= rows.keys() <= work.keys() or rows.keys() & evidence.keys():
            raise ValueError("inconsistent or duplicate review", lane)
        totals[lane] = dict(keys=len(rows), new=len(batch))
        for k, r in rows.items():
            if not r["reason"] or not r["evidence"]:
                raise ValueError("missing disposition", lane, k)
            evidence[k] = dict(r, lane=lane)
        gains.update(batch)
    return gains, evidence, totals


def apply(doc, work, gains, review, *, store=None, predecessor="R343"):
    projects = project(doc)
    for (i, f), d in work.items():
        k = (i, f)
        d["prior_action"] = d["method"]
        d["prior_state"] = d["display_status"]
        if k in review:
            if window := review[k]["evidence"].get("resource_review"):
                projects[i]["mre_window_review"] = window["window"]
            d["recheck"] = review[k]
            d["reason"] = review[k]["reason"]
            d["display_status"] = projects[i]["cells"][f]["status"]
        else:
            d["reason"] = f"沿用 {predecessor} · " + d["reason"]
        if k not in gains:
            continue
        t = gains[k]
        new = entries(t)
        for v in new:
            witness(v, store)
        projects[i]["cells"][f] = cell(new)
        d.update(
            added=True,
            category=None,
            outcome="PRESENT",
            reason=t["note"],
            display_status="PRESENT",
            method=t["method"],
            next="",
            previous_blocker=d.get("evidence"),
            evidence=review[k]["evidence"],
        )
    return projects


def historical(projects, gains):
    panel = z.read(T / "oxide/panel.json")
    items = [
        (i, r["entry"]["statement_id"])
        for (i, f), r in gains.items()
        if f in panel and r["entry"] == panel[f]
    ]
    if len(set(items)) != 1 or len(panel) != 15:
        raise ValueError("ambiguous historical panel")
    i, statement = items[0]
    extra = []
    for f, v in panel.items():
        if v["statement_id"] != statement or not v["context"]["historical_estimate_month"]:
            raise ValueError("mixed statements")
        if (i, f) not in gains:
            extra.append(
                dict(
                    project_id=i,
                    column_id=f,
                    kind="HISTORICAL_STATEMENT",
                    lane="oxide",
                    entry=v,
                    note="歷史估算原報，保留原有聲明與現行數據。",
                )
            )
    append_oxide_details(projects, extra, witness)
    counts = [
        v["value"]
        for v in projects[i]["cells"]["elements_reported"]["entries"]
        if v["statement_id"] == statement
    ]
    if counts != ["15/15"]:
        raise ValueError("historical fields", counts)
    return extra


def formal_keys(obj):
    """Include review and detail entries, excluding badges without a scientific key."""
    if isinstance(obj, dict):
        if obj.get("formal_key") and "VERIFIED" in obj.get("badges", ()):
            yield tuple(obj["formal_key"]), digest(as_json(obj))
        for child in obj.values():
            yield from formal_keys(child)
    elif isinstance(obj, list):
        for child in obj:
            yield from formal_keys(child)


def reconcile(board, previous, work, gains, extras):
    old = project(previous)
    new = project(board)
    allowed = set(gains) | {key(x) for x in extras}
    diff = list(changes(board, gains, {}, old))
    if {tuple(x[-2:]) for x in diff} != allowed:
        raise ValueError("unexpected change set")
    expired = {key(x) for x in extras if x.get("action") == "ARCHIVE_REVIEW"}
    for i, p in old.items():
        for f, c in p["cells"].items():
            current = new[i]["cells"][f]
            if (i, f) not in expired and c["entries"] != current["entries"][: len(c["entries"])]:
                raise ValueError("old evidence lost", i, f)
            if (i, f) not in allowed and c["status"] != current["status"]:
                raise ValueError("status changed", i, f)
    formal = Counter(formal_keys(previous))
    if (
        board["verified_formal_entries"] != previous["verified_formal_entries"]
        or len({k for k, _ in formal}) != previous["verified_formal_entries"]
        or formal != Counter(formal_keys(board))
    ):
        raise ValueError("formal entries changed or missing")
    return diff


def check_files(doc, out=OUT, tag="r344"):
    with (out / f"census_fill_{tag}.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    book = openpyxl.load_workbook(out / f"census_fill_{tag}.xlsx", read_only=True, data_only=True)
    sheet = [["" if x is None else str(x) for x in row] for row in book["Census"].values]
    book.close()
    if rows[0] != ["Project ID", *labels] or sheet[0] != ["Project ID", *labels.values()]:
        raise ValueError("column contract mismatch")
    if len(rows) != 94 or sheet[1:] != rows[1:] or rows != board_rows(doc):
        raise ValueError("file mismatch")


def main():
    start = time.monotonic()
    OUT.mkdir(exist_ok=True)
    previous, work, proof = frozen()
    doc = deepcopy(previous)
    gains, review, stats = updates(work)
    projects = apply(doc, work, gains, review)
    extra = historical(projects, gains)
    diff = reconcile(doc, previous, work, gains, extra)
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    doc["parent_candidate_id"] = doc.pop("candidate_id")
    added = [gains[k] for k in sorted(gains)]
    attribution_data = attribution(proof["additions"])
    pins = {x: z.read(T / x) for x in PINS}
    delta = dict(
        parent_candidate_id=previous["candidate_id"],
        cutoff=doc["cutoff"],
        previous_sources=attribution_data,
        new_sources=attribution(added),
        additions=added,
        supplements=extra,
        changes=diff,
        evidence_inputs=pins,
        arithmetic_only=z.read(T / "oxide/arithmetic.json"),
        scope=stats,
        rechecked=[review[k] for k in sorted(review)],
        remaining=Counter(d["category"] for d in work.values() if not d["added"]),
    )
    candidate = digest(as_json(dict(display=doc, proof=delta)))
    delta["candidate_id"] = doc["candidate_id"] = candidate
    z.save(OUT / "census_candidate_r344.json.gz", doc)
    z.save(OUT / "census_evidence_r344.json.gz", delta)
    # Keep the entire prior disposition context in private CAS. The public delta only duplicates affected keys.
    ledger = STORE.put(as_json([work[k] for k in sorted(work)]))
    writer(
        OUT,
        doc,
        work,
        gains,
        {},
        extra,
        {},
        tag="r344",
        previous=previous,
        analysis=attribution_data["rows"],
    )
    check_files(z.read(OUT / "census_candidate_r344.json.gz"))
    for p in OUT.glob("census_*r344.*"):
        STORE.read(STORE.put(p.read_bytes()))
    metrics = dict(
        ledger=ledger,
        keys=len(work),
        rechecked=len(review),
        gains=len(added),
        remaining=delta["remaining"],
        candidate=candidate,
        stats=stats,
        seconds=time.monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(OUT / "balance.json", metrics)
    print(metrics)


def prepare_recheck():
    """Materialize frozen intake pointers in a new work area without updating any upstream files."""
    if any(p for p in T.iterdir() if p.name != "cas"):
        raise ValueError("Provide an empty destination with only the private cas/ mount")
    report = z.read(PARENT / "round_summary_r344.json")
    path = PARENT / "census_evidence_r344.json.gz"
    if digest(path.read_bytes()) != report["artifacts"][path.name]:
        raise ValueError("input manifest drift")
    data = z.read(path)
    for part in LANES:
        (T / part).mkdir(exist_ok=True)
    for path in ("geo/register.json", "identity/intakes.json", "oxide/pins.json"):
        z.save(T / path, data["evidence_inputs"][path])
    for h in report["inputs"]["additional_cas"]:
        STORE.read(h)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--prepare"]:
        prepare_recheck()
    else:
        main()
