"""Reconstruct the display from the public parent and its digest-bound delta, without the private CAS."""

from copy import deepcopy
from pathlib import Path
import gzip
import json
import sys

from au_ree_v3.census_display_standard import cell
from au_ree_v3.census_display import standard_coverage
from au_ree_v3.census_display_exports import digest, as_json


def direct_oxides(entries):
    return {field: [v for v in items if v["origin"] in {"AS_REPORTED_RESOURCE", "AS_REPORTED_MINERAL_COMPOSITION"}
                    and "CALCULATED" not in v["badges"] and v.get("material") != "INDICATIVE_MIX"
                    and v["evidence"].get("metadata", {}).get("disclosure_count_eligible", True)]
            for field, items in entries.items() if field.startswith("el_")}


def extend_counts(doc):
    """Keep existing statement counts. Add only newly demonstrated statements with direct disclosures."""
    from au_ree_v3.census_display_standard import entry
    from au_ree_v3.census_display_statement_context import oxide_disclosure_counts
    from au_ree_v3.observations import digest as fingerprint

    changes = []
    for pr in doc["projects"]:
        cells = pr["cells"]
        old = cells["elements_reported"]["entries"]
        if not old or any("VERIFIED" in v["badges"] for v in old):
            continue
        items = direct_oxides({k: c["entries"] for k, c in cells.items()})
        more = []
        for value, proof, extra in oxide_disclosure_counts(items):
            sid = extra["statement_id"]
            if any(v["statement_id"] == sid for v in old):
                continue
            sources = [v for vs in items.values() for v in vs if v["statement_id"] == sid]
            proof["metadata"].update(rule="oxide_disclosure_counts", input_ids=sorted(map(fingerprint, sources)),
                                     formula="distinct published oxide fields / 15", precision="INTEGER_COUNT")
            more.append(entry(value, "REVIEWED_ORIGINALS", proof, **extra))
            changes.append(dict(project_id=pr["project_id"], statement_id=sid, count=value,
                                input_ids=proof["metadata"]["input_ids"]))
        if more:
            cells["elements_reported"] = cell([*old, *more])
    return changes


def inventory_details(doc, additions):
    """Display publisher totals once without manufacturing a JORC split."""
    if __package__:
        from .resource_feedback import total_details
    else:  # Direct resume.py and materialize.py entry points
        from resource_feedback import total_details

    projects = {p["project_id"]: p for p in doc["projects"]}
    for gain in additions:
        item = gain["entry"]
        if gain["column_id"] != "mre_scope" or item["evidence"].get("metadata", {}).get("role") != "R-SCOPE-PROJECT-TOTAL":
            continue
        project = projects[gain["project_id"]]
        if project["cells"]["mre_scope"]["entries"] != [item]:
            raise ValueError("unbound inventory total")
        values = list(total_details(item))
        if not any("TOTAL_ONLY" in v["badges"] for v in project["mre_details"]):
            doc["total_only_projects"] += 1
        project["mre_details"].extend(values)


def bind_study(doc, delta, inputs, reviewed):
    inventory_details(doc, delta["additions"])
    if inputs.get("reconstruction"):
        delta["count_extensions"] = extend_counts(doc)
    windows = {i: review["window"] for (i, _), r in reviewed.items()
               if (review := r["evidence"].get("resource_review"))}
    if windows:
        delta["mre_windows"] = windows
    if "cutoff_transition" in inputs:
        delta["cutoff_transition"] = inputs["cutoff_transition"]
    doc["cutoff"] = delta["cutoff"] = inputs["cutoff"]


def study_day(parent, proof):
    """Public replay checks the transition envelope. Private replay revalidates each receipt."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import re
    from au_ree_v3.study_freeze import SCHEMA

    if "cutoff_transition" not in proof:
        if parent["cutoff"] != proof["cutoff"]:
            raise ValueError("unsealed cutoff change")
        return parent["cutoff"]
    clock = proof["cutoff_transition"]
    last, seal = (datetime.fromisoformat(clock[k]) for k in ("last_request_completed_at", "sealed_at"))
    if (clock["schema"] != SCHEMA or clock["timezone"] != "Asia/Taipei"
            or clock["parent_candidate"] != parent["candidate_id"] or clock["parent_cutoff"] != parent["cutoff"]
            or not last.tzinfo or not seal.tzinfo or last > seal
            or not 0 < clock["admitted"] <= clock["request_count"]
            or not parent["cutoff"] < proof["cutoff"] == clock["cutoff"]
            or last.astimezone(ZoneInfo(clock["timezone"])).date().isoformat() != clock["cutoff"]):
        raise ValueError("invalid acquisition clock")
    for field in ("intake_sha256", "freeze_sha256", "assessment_sha256", "requests_sha256"):
        if not re.fullmatch("[0-9a-f]{64}", clock[field]):
            raise ValueError("missing acquisition fingerprint")
    return clock["cutoff"]


def attach_comparisons(doc, comparisons):
    """Validate private recomputation links against the actual display, without replacing cells."""
    for p in doc["projects"]:
        cells = p["cells"]
        p.pop("calculation_review", None)
        reports = comparisons.get(p["project_id"], {})
        for field, report in reports.items():
            if not report["display_only"] or not any(
                v["statement_id"] == report["statement_id"] and v["value"] == report["reported"]
                and v["evidence"]["sha256"] == report["source_sha256"] for v in cells[field]["entries"]
            ):
                raise ValueError("unbound reported quantity")
            if any(digest(as_json(cells[k]["entries"])) != h for k, h in report["inputs"].items()):
                raise ValueError("unbound arithmetic inputs")
        if reports:
            p["calculation_review"] = reports


def project_delta(parent, proof):
    """Only display materialisation, independent from private CAS verification."""
    if parent["candidate_id"] != proof["parent_candidate_id"]:
        raise ValueError("wrong predecessor")
    doc = deepcopy(parent)
    doc["cutoff"] = study_day(parent, proof)
    by_id = {p["project_id"]: p for p in doc["projects"]}
    for pid, window in proof.get("mre_windows", {}).items():
        if window["cutoff"] != doc["cutoff"] or by_id[pid]["cells"]["mre_scope"]["entries"]:
            raise ValueError("misplaced resource review", pid)
        by_id[pid]["mre_window_review"] = window
    if "review_changes" in proof:
        if refresh_reviews(doc, proof.get("mre_windows", {})) != proof["review_changes"]:
            raise ValueError("window transition mismatch")
        for i, rows in proof["disclosure_details"].items():
            by_id[i]["disclosure_details"] = rows
    for row in proof["additions"]:
        i, f = row["project_id"], row["column_id"]
        if by_id[i]["cells"][f]["status"] in {"PRESENT", "NOT_APPLICABLE"}:
            raise ValueError("not an empty predecessor", i, f)
        by_id[i]["cells"][f] = cell([row["entry"], *row.get("extra_entries", [])])
    inventory_details(doc, proof["additions"])
    if "count_extensions" in proof and extend_counts(doc) != proof["count_extensions"]:
        raise ValueError("unreproducible direct disclosure count")
    if "calculation_review" in proof:
        attach_comparisons(doc, proof["calculation_review"])
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    doc["parent_candidate_id"] = doc.pop("candidate_id")
    return doc


def rebuild(parent, proof):
    doc = project_delta(parent, proof)
    bound = proof.copy()
    expected = bound.pop("candidate_id")
    if digest(as_json(dict(display=doc, proof=bound))) != expected:
        raise ValueError("projected fingerprint differs")
    return dict(doc, candidate_id=expected)


def load(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def archived_review(project, window):
    """Only a former search result may expire. Never retire a measured or verified value."""
    old = project["cells"]["mre_status"]["entries"]
    return (not window["no_mre_in_reviewed_sources"] and len(old) == 1
            and old[0]["origin"] == "REVIEWED_ORIGINALS" and old[0]["value"] == "已查原件未見 MRE"
            and "VERIFIED" not in old[0]["badges"])


def refresh_reviews(doc, windows):
    """Reconcile display-only absence with the dated window before applying new readings."""
    changes = []
    for project in doc["projects"]:
        i, cells = project["project_id"], project["cells"]
        if i not in windows:
            continue
        window = windows[i]
        negative = window["no_mre_in_reviewed_sources"]
        sources = sorted(row["source_sha256"] for row in window["reviewed"])
        if negative and (not sources or window["resource_mentions"]):
            raise ValueError("invalid negative review")
        if archived_review(project, window):
            old = cells["mre_status"]["entries"][0]
            project["review"].append(dict(old, basis="前版原件查閱結果，現行查閱窗已改變"))
            cells["mre_status"] = cell()
            changes.append(dict(project_id=i, column_id="mre_status", action="ARCHIVE_REVIEW"))
        for field, cur in cells.items():
            if cur["status"] != "NO_MRE_IN_REVIEWED_SOURCES":
                continue
            if negative and cur["reviewed_sha256"] == sources:
                continue
            if cur["entries"]:
                raise ValueError("nonempty absence")
            if negative:
                cur["reviewed_sha256"] = sources
            else:
                cur.update(status="NEEDS_VERIFICATION", status_reason="EVIDENCE_UNBOUND", reviewed_sha256=[])
            changes.append(dict(project_id=i, column_id=field, action="SYNC_WINDOW"))
    return changes


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: materialize.py parent.json.gz evidence.json.gz output.json.gz")
    parent, evidence, output = map(Path, sys.argv[1:])
    reconstructed = rebuild(load(parent), load(evidence))
    raw = json.dumps(reconstructed, ensure_ascii=False, sort_keys=True) + "\n"
    with output.open("xb") as stream:
        stream.write(gzip.compress(raw.encode(), mtime=0))
    print(reconstructed["candidate_id"], digest(output.read_bytes()))
