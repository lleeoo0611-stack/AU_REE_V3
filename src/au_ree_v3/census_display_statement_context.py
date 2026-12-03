"""Project already-bound Census resource statement metadata from exact sources."""

from collections import defaultdict

from .documents import DocumentError
from .resource_statement_text import original_resource_quote

_FIELDS = ("mre_scope", "mre_cutoff")


def _measurements(entries):
    for column, items in entries.items():
        if not column.startswith(("el_", "inf_", "mi_")):
            continue
        for item in items:
            evidence = item["evidence"]
            if (item["origin"] == "AS_REPORTED_RESOURCE" and item["statement_id"]
                    and evidence.get("sha256") and evidence.get("metadata", {}).get("temporal_decision_id")):
                yield item


def _native_quote(document, page, text, locator=""):
    if not page or not text:
        return None
    try:
        original = original_resource_quote(document, page, text)
    except (DocumentError, ValueError):
        return None
    if not original or locator and locator.split(", columns", 1)[0] != original.locator:
        return None
    return original


def _scope_witness(document, item, evidence, metadata):
    scope = item["scope"]
    if candidate := metadata.get("scope_anchor") or metadata.get("scope_witness"):
        text = candidate.get("text") or candidate.get("quote")
        if not text or " ".join(text.split()) != " ".join(scope.split()):
            return None
        return _native_quote(document, candidate.get("physical_page") or candidate.get("page"),
                             text, candidate.get("locator", ""))
    if metadata.get("table_scope") == scope:
        return _native_quote(document, evidence.get("page"), scope)
    return None


def _cutoff_witness(document, metadata):
    cutoff = metadata.get("cutoff")
    if not cutoff:
        return None
    role = metadata.get("roles", {}).get("CUTOFF", {})
    if role.get("status") == "CONFLICT":
        return None
    witness = metadata.get("cutoff_anchor")
    if not witness:
        if role.get("status") != "BOUND" or role.get("value") != cutoff:
            return None
        witness = next(iter(role.get("witnesses", ())), None)
    if not witness:
        return None
    original = _native_quote(document, witness.get("physical_page"), witness.get("text") or witness.get("quote"),
                             witness.get("locator", ""))
    if original:
        value = " ".join(str(cutoff[key]) for key in ("operator", "amount", "unit", "analyte") if cutoff.get(key))
        return value, original


def _record(value, original, item, evidence, field):
    trace = {**evidence, "page": original.page, "quote": original.text, "locator": original.locator}
    trace["metadata"] = {
        **{key: evidence["metadata"][key] for key in ("intake_sha256", "index_intake_sha256",
              "recovered_source_intake_sha256", "historical_capture_sha256") if key in evidence["metadata"]},
        "projection": "bound-resource-statement-context-v1",
        "measurement_locator": evidence["locator"],
        "measurement_rule": evidence["metadata"].get("rule"),
        "temporal_decision_id": evidence["metadata"]["temporal_decision_id"],
    }
    if field == "mre_cutoff":
        trace["metadata"]["cutoff"] = evidence["metadata"]["cutoff"]
    properties = {k: item[k] for k in ("category", "scope", "statement_date", "statement_id")}
    return value, trace, properties


def source_bound_statement_context(entries, survey):
    """Expose verified scope and cutoff fields without changing a selected measurement."""
    missing = {field for field in _FIELDS if not entries.get(field)}
    if not missing:
        return
    candidates = defaultdict(dict)
    for item in _measurements(entries):
        evidence = item["evidence"]
        document = survey.document(evidence["sha256"])
        if document is None:
            continue
        metadata = evidence["metadata"]
        scope = _scope_witness(document, item, evidence, metadata)
        if scope is None:
            continue
        identity = (evidence["sha256"], scope.page, scope.locator)
        if "mre_scope" in missing:
            candidates["mre_scope"].setdefault(identity, _record(scope.text, scope, item, evidence, "mre_scope"))
        if "mre_cutoff" in missing and (cutoff := _cutoff_witness(document, metadata)):
            value, original = cutoff
            candidates["mre_cutoff"].setdefault((identity, value), _record(value, original, item, evidence, "mre_cutoff"))
    for field in _FIELDS:
        records = candidates[field]
        if field == "mre_cutoff" and len({record[0] for record in records.values()}) > 1:
            continue
        for value, proof, properties in records.values():
            yield field, value, proof, properties


def oxide_disclosure_counts(entries):
    """Retain the count and source lineage of displayed oxide columns per statement."""
    groups = defaultdict(dict)
    for column, items in entries.items():
        if column.startswith("el_"):
            for item in items:
                if item["statement_id"]:
                    groups[item["statement_id"]][column] = item
    for statement, items in groups.items():
        sample = next(iter(items.values()))
        proof = {**sample["evidence"], "metadata": {
            "element_fields": sorted(items), "source_lineage_ids": sorted(
                item["lineage_id"] for item in items.values() if item.get("lineage_id")
            ),
        }}
        yield f"{len(items)}/15", proof, {
            "statement_id": statement, "scope": sample["scope"],
            "statement_date": sample["statement_date"], "badges": ["CALCULATED"],
        }
