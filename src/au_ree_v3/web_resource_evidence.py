"""Estimate-date evidence shared by public Census resource views."""

from .resource_policy import EFFECTIVE_DATE_BY_PUBLICATION, ESTIMATE_DATE_UPPER_BOUND


def needs_scoped_estimate_witness(row):
    return (row["reason"] == "VERIFIED_TREO_RESOURCE_STATEMENT"
            or ("estimate_date_evidence" in row.get("metadata", {})
                and row["evidence_state"] in {"FORMAL_DIRECT", "FORMAL_DERIVED", "DESCRIPTIVE_ONLY"}
                and row.get("temporal_status") == "ELIGIBLE" and bool(row.get("statement_id"))))


def propagate_scoped_estimate_bounds(evidence):
    """Expose existing first-publication proofs on linked composition evidence."""
    from .census import COLUMNS as RESOURCE_COLUMNS

    fields = ("project_id", "source_sha256", "scope_id", "statement_id", "category", "temporal_decision_id")
    scoped = {}
    for entry in evidence.values():
        identity = tuple(entry.get(key) for key in fields)
        metadata = entry.get("metadata", {})
        if (not all(identity) or entry.get("effective_date") or entry.get("column_id") != RESOURCE_COLUMNS["grade"]
                or entry.get("evidence_state") != "FORMAL_DIRECT" or not metadata.get("estimate_date_evidence")):
            continue
        proof = {name: metadata[name] for name in ("estimate_date_evidence", "effective_date_upper_bound")}
        proof["research_flags"] = [flag for flag in metadata.get("research_flags", [])
                                   if flag in {ESTIMATE_DATE_UPPER_BOUND, EFFECTIVE_DATE_BY_PUBLICATION}]
        if scoped.setdefault(identity, proof) != proof:
            raise ValueError("A source statement has conflicting first-publication witnesses")
    for entry in evidence.values():
        if entry.get("effective_date") or entry.get("evidence_state") not in {
            "FORMAL_DIRECT", "FORMAL_DERIVED", "DESCRIPTIVE_ONLY",
        }:
            continue
        identity = tuple(entry.get(key) for key in fields)
        if proof := scoped.get(identity):
            metadata = entry.setdefault("metadata", {})
            for key, value in proof.items():
                if key == "research_flags":
                    metadata.setdefault(key, value)
                elif metadata.setdefault(key, value) != value:
                    raise ValueError("Linked Census evidence disagrees with its first-publication witness")


def same_estimate_date(left, right):
    first, second = (entry.get("effective_date") for entry in (left, right))
    if first or second:
        return first == second
    before, after = (entry.get("metadata", {}).get("estimate_date_evidence") for entry in (left, right))
    return bool(before) and before == after
