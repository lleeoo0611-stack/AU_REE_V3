"""Record the projected result and the verified evidence barrier independently."""

from collections import Counter


_LEGACY_GATES = {
    "EXACT_DISCLOSURE_BODY": "EVIDENCE",
    "EXACT_RESOURCE_SCOPE_STATEMENT": "RESOURCE_STATEMENT",
    "FORECAST_SCENARIO_BINDING": "VALIDATION",
    "ISSUER_LISTING_PURPOSE": "VALIDATION",
    "LOCATION_PURPOSE": "PROJECT_SCOPE",
    "SCOPED_ASSERTION": "PROJECT_SCOPE",
    "TYPED_DEPOSIT_PURPOSE": "VALIDATION",
    "TYPED_FORECAST_CENSUS_PURPOSE": "VALIDATION",
    "TYPED_STAGE_PURPOSE": "VALIDATION",
}
_ACCESS_REASONS = frozenset({"SOURCE_ACCESS_BLOCKED", "SOURCE_LOGIN_REQUIRED", "SOURCE_TERMS_RESTRICTED",
                            "SOURCE_SERVICE_ERROR", "SOURCE_THROTTLED", "SOURCE_NOT_ACQUIRED"})


def add_census_reasons(ledger, diagnosis, codes, crosswalk, *, selected_resources=()):
    """Add active reasons without changing the fixed keys or their evidence."""
    by_project = {review["project_id"]: review for review in diagnosis}
    selected = frozenset(selected_resources)
    rows = [_explain(row, by_project, codes, crosswalk, selected) for row in ledger["cells"]]
    return {**ledger, "schema": "rolling-census-reason-ledger-v2", "cells": rows}


def _canonical(code, codes, crosswalk):
    if code is None or code == "":
        return None
    active = code if code in codes else crosswalk.get(code)
    if active not in codes:
        raise ValueError(f"Census ledger emitted an unmapped reason: {code}")
    return active


def _explain(row, reviews, codes, crosswalk, selected_resources):
    after = row["after"]
    final = _canonical(after["reason"], codes, crosswalk)
    if final is None:
        final = "CENSUS_VALUE_PRESENT" if after["value"] else "NO_CENSUS_PROJECTION"
    gate, reason = None, None
    evidence = {}
    if not after["value"] and after["value_state"] != "NOT_APPLICABLE":
        review = reviews.get(row["project_id"]) if final == "NO_SELECTED_MRE" else None
        if review:
            first = review.get("remaining") or review["first"]
            gate, reason = first["gate"], first["reason"]
            evidence["mre_review_project_id"] = review["project_id"]
            evidence["detail"] = first["detail"]
        else:
            original_gate = row["r80_first_open_gate"]
            gate = _LEGACY_GATES.get(original_gate, original_gate) or "CENSUS_PROJECTION"
            reason = _canonical(row["reason"], codes, crosswalk)
            if reason in _ACCESS_REASONS:
                gate = "ORIGINAL"
            if reason == "NO_SELECTED_MRE" and gate == "FORMULA_INPUTS" and row["project_id"] in selected_resources:
                reason = "MISSING_REQUIRED_INPUT"
                evidence["selected_resource_evidence"] = "verified_resource_presence_or_scoped_reported_resources"
            if reason in (None, "CENSUS_VALUE_PRESENT", "SOURCE_EVIDENCE_VERIFIED"):
                reason = final
            evidence["exact_historical_capture_refs"] = row["exact_historical_capture_refs"]
            evidence["project_capture_refs"] = row["project_capture_refs"]
    for code in (final, gate, reason):
        if code and code not in codes:
            raise ValueError(f"Census diagnostic uses an unregistered code: {code}")
    inherited = {key: value for key, value in row.items()
                 if key not in {"reason", "r80_purpose_reason", "prior_work_disposition", "r80_first_open_gate"}}
    return {**inherited, "after": {**after, "reason": final}, "final_reason": final,
            "blocking_gate": gate, "blocking_reason": reason, "blocking_evidence": evidence}


def blocker_counts(rows):
    return dict(sorted(Counter(row["blocking_reason"] for row in rows if row["blocking_reason"]).items()))
