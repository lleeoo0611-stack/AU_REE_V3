"""Single display projection from the sealed source records. Never writes the formal research store."""

from pathlib import Path
import json, os, resource, time, csv, io
from collections import Counter
import openpyxl
from projection import snapshot, cut, base, LANES, get, group, entries, project, labels
from export_grid import writer, board_rows, code, changes
from ledger_bundle import report_policy
from au_ree_v3.census_display_exports import digest, as_json
import inputs as z


def sources():
    leads = get("disclosure", "leads.json")
    attempts = get("restore", "lost_audit.json")
    if len(leads) != 49 or {r["ref"] for r in leads} != {r["ref"] for r in z.read(z.base / "B.json")}:
        raise ValueError("leads")
    if len(attempts) != 8 or set(h for r in z.read(z.base / "C.json") for h in r["missing_sha256"]) != {
        r["sha256"] for r in attempts
    }:
        raise ValueError("lost")
    for r in leads:
        if r["sha256"]:
            z.store.read(r["sha256"])
    if get("disclosure", "metrics.json")["pending"]:
        raise ValueError("pending")
    return dict(
        leads=leads,
        restoration=attempts,
        revision=get("restore", "revision.json"),
        reviewed=get("disclosure", "reviewed.json"),
        coverage=get("output", "source_register.json"),
        case_review=get("disclosure", "case_review.json.gz"),
        supplementary_ocr=get("forecast", "contrast.json"),
        reextraction=get("restore", "readings.json"),
        exclusions=get("restore", "mre.json"),
    )


def reconcile(out, b):
    data = list(csv.reader(io.StringIO((out / "census_fill_r343.csv").read_text(encoding="utf-8-sig"))))
    book = openpyxl.load_workbook(out / "census_fill_r343.xlsx", read_only=True, data_only=True)
    sheet = list(book["Census"].values)
    if data != board_rows(b) or len(sheet) != 94 or len(data) != 94:
        raise ValueError("grid dimensions")
    for n, r in enumerate(sheet[1:], 1):
        if [str(v) if v is not None else "" for v in r] != data[n]:
            raise ValueError(n, "CSV/Excel")
    if len(list(book["逐格結果"].values)) != 2213 or len(list(book["優先查核"].values)) != 33:
        raise ValueError("worklists")
    book.close()


def deliver():
    start = time.monotonic()
    out = z.W / "output"
    out.mkdir(exist_ok=True)
    b, work, adds, na, sup, calc = snapshot()
    aux = sources() | dict(options=report_policy(work, sup))
    proof = dict(
        cutoff=cut,
        parent_candidate_id=b["parent_candidate_id"],
        base_commit=base["base_commit"],
        dispositions=[work[k] for k in sorted(work)],
        additions=[adds[k] for k in sorted(adds)],
        applicability=[na[k] for k in sorted(na)],
        supplements=sup,
        recalculation=calc,
        anchors=z.anchors,
        sources=aux,
        changes=list(changes(b, adds, na)),
    )
    identity = dict(
        parent_candidate_id=b["parent_candidate_id"],
        parent_sha256=base["artifacts"]["census_candidate_r342.json.gz"],
        baseline=base["base_commit"],
        cutoff=cut,
        timezone="Asia/Taipei",
        purpose=b["purpose"],
        sources=sorted(aux["coverage"]["documents"]),
        decisions_sha256=digest(as_json([proof[k] for k in ("additions", "applicability", "supplements")])),
    )
    b["candidate_id"] = digest(as_json({"inputs": identity, "display": b}))
    proof.update(candidate_id=b["candidate_id"], inputs=identity)
    z.save(out / "census_candidate_r343.json.gz", b)
    z.save(out / "census_evidence_r343.json.gz", proof)
    writer(out, b, work, adds, na, sup, aux)
    reconcile(out, z.read(out / "census_candidate_r343.json.gz"))
    for f in out.glob("census_*r343.*"):
        h = z.store.put(f.read_bytes())
        z.store.read(h)
    result = dict(
        seconds=time.monotonic() - start,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        candidate_id=b["candidate_id"],
        added=len(adds),
        projects=len({i for i, f in adds}),
        scope=Counter(code(t) for t in adds.values()),
        na=len(na),
        remaining=Counter(v["category"] for v in work.values() if v["category"]),
    )
    z.save(out / "balance.json", result)
    print(result)


if __name__ == "__main__":
    deliver()
