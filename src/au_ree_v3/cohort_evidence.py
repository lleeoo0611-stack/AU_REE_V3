"""Attach replayed evidence and compare the fixed historical admission cohort."""

from collections import Counter
from hashlib import sha256
import json

from .registry import SHA256

_CHECK_STATES = {"PASS", "BLOCKED", "FAIL", "NOT_RUN", "NOT_APPLICABLE"}
_ROUTE_GATES = {
    "text": ("candidate_text_evidence", {"ORIGINAL", "CUTOFF", "COLUMN_ROLE", "SCOPE", "CONFLICT"}),
    "geography": ("candidate_government_point", {"CUTOFF", "COLUMN_ROLE", "SCOPE", "PRECISION", "CONFLICT"}),
}
_PURPOSES = ("display", "formal", "mcda")


def _read(path):
    raw = path.read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def _valid_check(check):
    return (isinstance(check, dict) and check.get("status") in _CHECK_STATES
            and isinstance(check.get("reason"), str) and bool(check["reason"].strip()))


def _route_key(lane, row):
    column = row["column"]
    return lane, (row["project_id"], column), row["source_sha256"]


def _attach_forecast_ids(lane, row, checks):
    ids = row.get("forecast_fact_ids")
    if ids is None:
        return checks
    role = checks.get("COLUMN_ROLE", {})
    if (lane != "text" or not isinstance(ids, list) or not ids
            or any(not isinstance(item, str) or not SHA256.fullmatch(item) for item in ids)
            or len(set(ids)) != len(ids) or role.get("reason") != "NATIVE_FORECAST_PRODUCT_CONTEXT_REPLAYED"
            or role.get("status") != "PASS"):
        raise ValueError("Forecast evidence must identify verified scenario facts")
    return {**checks, "COLUMN_ROLE": {**role, "forecast_fact_ids": ids}}


def route_evidence(paths, *, cells, recovery_sha, build_sha):
    """Resolve the text and GIS gate reports to the exact recovered route."""
    updates, inputs = {}, []
    for path in paths:
        report, pin = _read(path)
        if (report.get("status") != "PASS" or report.get("recovery_sha256") != recovery_sha
                or report.get("build_receipt_sha256", build_sha) != build_sha):
            raise ValueError("Route evidence differs from the current recovery or build")
        inputs.append({"schema": report["schema"], "sha256": pin})
        if not any(lane in report for lane in _ROUTE_GATES):
            raise ValueError("No text or geography route evidence in replay receipt")
        for lane, (field, allowed) in _ROUTE_GATES.items():
            seen = set()
            for row in report.get(lane, ()):
                index = _route_key(lane, row)
                _, key, source = index
                match = cells.get(key, {}).get(field)
                checks = row["checks"]
                if (index in seen or match is None or match["source_sha256"] != source
                        or not checks or checks.keys() - allowed or not all(map(_valid_check, checks.values()))):
                    raise ValueError("Route evidence targets an unknown source, repeated cell, or unsupported gate")
                checks = _attach_forecast_ids(lane, row, checks)
                previous = updates.setdefault(index, {})
                if any(previous.get(gate, check) != check for gate, check in checks.items()):
                    raise ValueError("Two replays disagree about the same exact route and gate")
                previous.update(checks)
                seen.add(index)
    return updates, sorted(inputs, key=lambda item: (item["schema"], item["sha256"]))


def numeric_evidence(path, *, cells, recovery_sha, database_sha, build_sha):
    """Join formula and direct-target diagnostics without selecting a value."""
    if path is None:
        return {}, None
    report, pin = _read(path)
    if (report.get("status") != "PASS" or report.get("build_receipt_sha256") != build_sha
            or report.get("recovery_sha256", recovery_sha) != recovery_sha
            or report.get("database_sha256") != database_sha):
        raise ValueError("Numeric evidence differs from the recovered SQLite or current build")
    indexed = {(row["project_id"], row["column"]): row for row in report["cells"]}
    if len(indexed) != len(report["cells"]) or any(key not in cells for key in indexed):
        raise ValueError("Numeric evidence repeats a target or leaves the Census axes")
    return indexed, {"schema": report["schema"], "sha256": pin}


def _keyed_audit(report):
    rows = {(row["project_id"], row["column_id"]): row for row in report["cells"]}
    if len(rows) != len(report["cells"]):
        raise ValueError("Admission inspection repeats a Project × column")
    return rows


def _gate_reason(row, purpose):
    state = row[purpose]
    return state["first_open_gate"] or state["status"], state["reason"]


def _count_changes(old, new, purpose):
    before = Counter(_gate_reason(row, purpose) for row in old)
    after = Counter(_gate_reason(row, purpose) for row in new)
    transitions = Counter((_gate_reason(a, purpose), _gate_reason(b, purpose))
                          for a, b in zip(old, new, strict=True))
    return {
        "gate_reasons": [
            {"gate": gate, "reason": reason, "before": before[gate, reason], "after": after[gate, reason]}
            for gate, reason in sorted(before.keys() | after.keys())
        ],
        "changed": [
            {"before": list(a), "after": list(b), "count": count}
            for (a, b), count in sorted(transitions.items()) if a != b
        ],
    }


def compare_funnels(path, current):
    """Compare identical historical and supplemental cells before and after replay."""
    baseline, pin = _read(path)
    old, new = _keyed_audit(baseline), _keyed_audit(current)
    if (baseline.get("schema") != current["schema"] or baseline.get("status") != "PASS"
            or (baseline["cutoff"], baseline["timezone"]) != (current["cutoff"], current["timezone"])
            or old.keys() != new.keys() or any(
                old[key]["historical_candidate_cell"] != new[key]["historical_candidate_cell"] for key in old
            )):
        raise ValueError("Funnel comparison requires the same historical and supplemental cohort")
    results = {"baseline_audit_sha256": pin}
    for name, historical in (("historical", True), ("supplemental", False)):
        keys = sorted(key for key, row in old.items() if row["historical_candidate_cell"] is historical)
        left, right = [old[key] for key in keys], [new[key] for key in keys]
        results[name] = {"cells": len(keys), **{purpose: _count_changes(left, right, purpose) for purpose in _PURPOSES}}
    return results
