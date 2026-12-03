"""Project already-bound Census resource statement metadata from exact sources."""

from calendar import monthrange
from collections import defaultdict

from .census_display_evidence import reviewed_resource_layouts, source_anchor
from .census_display_recovery import display_temporal
from .documents import DocumentError
from .observations import digest
from .resource_statement_qualifiers import reported_cutoff_values, resource_table_effective_date
from .resource_statement_text import original_resource_quote

_FIELDS = ("mre_scope", "mre_cutoff")
_REVIEWED_FIELDS = ("mre_scope", "mre_status", "mre_cutoff", "mre_date")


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


def _date_by_cutoff(value, cutoff):
    day = value["date"]
    if value["precision"] == "MONTH":
        year, month = map(int, day.split("-"))
        day = f"{day}-{monthrange(year, month)[1]}"
    return day <= cutoff


def _reviewed_values(record, cutoff, missing):
    scope = record["display_scope"]
    anchors = record["caption_anchors"]
    head = anchors[0]
    if "mre_scope" in missing:
        yield "mre_scope", scope, head, {}
    if "mre_status" in missing:
        yield "mre_status", "有 MRE（展示證據）", head, {}
    context = record["display_context"]
    if "mre_cutoff" in missing and (quote := context.get("reported_cutoff")):
        cutoffs = reported_cutoff_values(quote)
        if len(cutoffs) == 1:
            value = cutoffs[0]
            label = " ".join(str(value[key]) for key in ("operator", "amount", "unit", "analyte") if value.get(key))
            yield "mre_cutoff", label, {"physical_page": record["physical_page"], "text": quote,
                                        "locator": context["reported_cutoff_locator"]}, {"cutoff": value}
    if "mre_date" in missing:
        for anchor in anchors:
            if (value := resource_table_effective_date(anchor["text"])) and _date_by_cutoff(value, cutoff):
                yield "mre_date", value["date"], anchor, {"date": value}


def reviewed_statement_context(entries, inputs, project, scoped, survey, qualified):
    """Display verified context from reviewed layout, including annex-only measurements."""
    missing = {field for field in _REVIEWED_FIELDS if not entries[field]}
    if not missing:
        return
    records = defaultdict(dict)
    for edition, record in reviewed_resource_layouts(inputs, project, scoped, survey):
        temporal = display_temporal(qualified, edition)
        if not temporal or temporal.status != "ELIGIBLE":
            continue
        anchors = record["caption_anchors"]
        scope = record["display_scope"]
        statement = digest([project.project_id, edition["sha256"], anchors])
        for field, value, witness, metadata in _reviewed_values(record, temporal.cutoff, missing):
            fields = {"scope": scope, "statement_id": statement}
            if field == "mre_date":
                fields.update(date_basis="ESTIMATE_EFFECTIVE_DATE", statement_date=value)
            proof = source_anchor(edition, page=witness["physical_page"], quote=witness["text"],
                                  locator=witness["locator"], published_at=temporal.publication_date or "",
                                  temporal_decision_id=temporal.decision_id, scope_anchors=anchors,
                                  measurement_locator=record["value_anchor"]["locator"],
                                  material=record["display_context"]["material_basis"],
                                  rule="reviewed-resource-statement-context-v1", **metadata)
            records[field].setdefault((statement, value, witness["locator"]), (value, proof, fields))
    for field in _REVIEWED_FIELDS:
        candidates = records[field].values()
        if field in {"mre_cutoff", "mre_date"} and len({item[0].casefold() for item in candidates}) != 1:
            continue
        for value, proof, fields in candidates:
            yield field, value, proof, fields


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
