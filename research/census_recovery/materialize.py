"""Reconstruct the display from the public parent and its digest-bound delta, without the private CAS."""

from copy import deepcopy
from pathlib import Path
import gzip
import json
import sys

from au_ree_v3.census_display_standard import cell
from au_ree_v3.census_display import standard_coverage
from au_ree_v3.census_display_exports import digest, as_json


def bind_study(doc, delta, inputs, reviewed):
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


def rebuild(parent, proof):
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
    for row in proof["additions"]:
        i, f = row["project_id"], row["column_id"]
        if by_id[i]["cells"][f]["status"] in {"PRESENT", "NOT_APPLICABLE"}:
            raise ValueError("not an empty predecessor", i, f)
        by_id[i]["cells"][f] = cell([row["entry"], *row.get("extra_entries", [])])
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    doc["parent_candidate_id"] = doc.pop("candidate_id")
    bound = proof.copy()
    expected = bound.pop("candidate_id")
    if digest(as_json(dict(display=doc, proof=bound))) != expected:
        raise ValueError("projected fingerprint differs")
    return dict(doc, candidate_id=expected)


def load(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: materialize.py parent.json.gz evidence.json.gz output.json.gz")
    parent, evidence, output = map(Path, sys.argv[1:])
    reconstructed = rebuild(load(parent), load(evidence))
    raw = json.dumps(reconstructed, ensure_ascii=False, sort_keys=True) + "\n"
    with output.open("xb") as stream:
        stream.write(gzip.compress(raw.encode(), mtime=0))
    print(reconstructed["candidate_id"], digest(output.read_bytes()))
