"""Single display projection from the sealed source records. Never writes the formal research store."""

from pathlib import Path
import resource, time, csv, io
from collections import Counter
import openpyxl
from projection import snapshot, cut, base, get, entries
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


def verify_gains(gains, survey, store, cutoff):
    """Replay all supporting spans and any geographic derivation before materialisation."""
    verified_registers = {}
    for key, addition in gains.items():
        if key != (addition["project_id"], addition["column_id"]):
            raise ValueError("misplaced addition")
        for e in entries(addition):
            proof = e["evidence"]
            if proof.get("metadata", {}).get("role") in {"HISTORICAL_TENEMENT_CENTROID", "REPRESENTATIVE_POINT_TENEMENT"}:
                from reported_context import verify_point
                if key[1] != "coordinates" or not verify_point(e, survey, store, cutoff, verified_registers):
                    raise ValueError("historical geometry not reproducible", key)
            elif not survey.witness(proof["sha256"], proof["page"], proof["quote"]):
                raise ValueError("printed value not reproducible", key)
            meta = proof.get("metadata", {})
            witnesses = list(meta.get("column_fragments", []))
            relation = meta.get("relation") or {}
            if isinstance(relation, dict) and relation.get("pilot_intermediate"):
                witnesses.append(dict(page=relation["heading_page"], quote=relation["heading"]))
                if key[1] != "product" or meta["formal"] or meta["mcda_eligible"]:
                    raise ValueError("pilot study cannot support a production quantity")
            if "schedule_header" in meta:
                witnesses.append(meta["schedule_header"])
                if not store.read(meta["issuer_index"]["sha256"]):
                    raise ValueError("unavailable issuer listing")
            for rows in meta.get("originals", {}).values():
                witnesses.extend(rows)
            if any(not survey.witness(proof["sha256"], r["page"], r["quote"]) for r in witnesses):
                raise ValueError("secondary witness not reproducible", key)


def finalize(root, number, parent, work, prior, gains, reviewed, jobs, inputs, started):
    """Reconcile once at quiescence. Never point at a partial generation."""
    from archive_projection import publish
    from reuse_projection import formal_keys
    import tempfile

    if set(work) != set(reviewed) or not gains.keys() <= work.keys():
        raise ValueError("incomplete work census")
    if any(not a["reason"] or not a["evidence"].get("decision") for a in reviewed.values()):
        raise ValueError("missing decision")
    if any("trace" not in r["evidence"] for r in reviewed.values()):
        raise ValueError("unaccounted reader result")
    verify_gains(gains, z.survey, jobs.store, inputs["cutoff"])
    manifest = jobs.store.put(as_json(dict(inputs, checkpoints=jobs.used)))
    counts = {
        lane: dict(
            reviews=sum(t["lane"] == lane for t in reviewed.values()),
            added=sum(reviewed[k]["lane"] == lane for k in gains),
        )
        for lane in sorted({r["lane"] for r in reviewed.values()})
    }
    target = root / "generations"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target) as stage:
        out = Path(stage)
        result = publish(
            root, number, parent, work, prior, gains, reviewed, counts, manifest, started, out=out
        )
        tag = f"r{number}"
        candidate = z.read(out / f"census_candidate_{tag}.json.gz")
        old = Counter(c["status"] for pr in parent["projects"] for c in pr["cells"].values())
        new = Counter(c["status"] for pr in candidate["projects"] for c in pr["cells"].values())
        if (
            new["PRESENT"] - old["PRESENT"] != len(gains) - result["reopened"]
            or old["NOT_APPLICABLE"] != new["NOT_APPLICABLE"]
            or len(work) - len(gains) != sum(result["remaining"].values())
        ):
            raise ValueError("cell balance")
        book = openpyxl.load_workbook(out / f"census_fill_{tag}.xlsx", read_only=True, data_only=True)
        sizes = {s.title: s.max_row - 1 for s in book}
        book.close()
        delta = z.read(out / f"census_evidence_{tag}.json.gz")
        expected = {
            "逐格結果": len(work),
            "本輪回查": len(work),
            "剩餘受阻": len(work) - len(gains),
            "新增值": len(gains),
            "原件證據": len(gains),
            "版本異動": len(delta["changes"]) + len({r["project_id"] for r in delta.get("count_extensions", [])}),
        }
        if any(sizes[k] != n for k, n in expected.items()):
            raise ValueError("workbook ledger", sizes, expected)
        result.update(states=new, formal=len({k for k, _ in formal_keys(candidate)}), sheets=sizes)
        dest = target / result["candidate"]
        if dest.exists():
            sealed = z.read(dest / "balance.json")
            if (
                sealed["candidate"] != result["candidate"]
                or sealed["inputs"] != manifest
                or sealed["files"] != result["files"]
                or sealed["ledger"] != result["ledger"]
                or any(jobs.store.read(h) != (dest / k).read_bytes() for k, h in sealed["files"].items())
            ):
                raise ValueError("immutable output differs")
            result = sealed
        else:
            z.save(out / "balance.json", result)
            out.rename(dest)
    z.save(
        root / "current.json",
        dict(
            candidate=result["candidate"],
            inputs=manifest,
            balance=jobs.store.put((dest / "balance.json").read_bytes()),
        ),
    )
    return result


if __name__ == "__main__":
    deliver()
