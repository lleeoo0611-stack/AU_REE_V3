"""Re-execute resource qualifiers for the independently anchored cohort review."""

from decimal import Decimal
import re

from .development import calendar_precedes
from .native_table_discovery import discover_page_rows
from .resource_extraction import reported_resource_category
from .resource_policy import CERIUM_EXCLUDED_ANALYTE, INFERRED_ONLY
from .resource_selection import primary_treo_cutoff_issue, resource_category_issue

RULE_VERSION = "historical-resource-cohort-qualifiers-v1"
_CLASS_LABELS = {
    "meas": "Measured", "measured": "Measured", "ind": "Indicated", "indicated": "Indicated",
    "inf": "Inferred", "inferred": "Inferred",
}
_CLASS_ROW = re.compile(rf"^\s*(?P<label>{'|'.join(_CLASS_LABELS)})\b(?P<cells>\s{{2,}}[0-9].*)$", re.I)
_TOTAL_ROW = re.compile(r"^(?:Grand |Global |Combined )?Total$", re.I)
_WATERMARK = "for personal use only"


def _proof(page, line, quote, source):
    return {"physical_page": page, "locator": f"PDF page {page}, line {line}", "quote": quote,
            "source_sha256": source}


def _check(status, reason, proof, **details):
    return {"status": status, "reason": reason, "proof": proof, **details}


def replay_total_category(document, row, caption, *, r1_v2=False):
    """Bind the immediate class rows of a printed total within its original table."""
    page, target = row.physical_page, row.row_line
    if caption[-1].physical_page != page:
        return _check("BLOCKED", "TOTAL_RESOURCE_CLASS_ROWS_NOT_BOUND_TO_TABLE", [])
    lines = document.locate(page).text.splitlines()
    label = re.split(r"\s{2,}", lines[target - 1].strip(), maxsplit=1)[0]
    if not _TOTAL_ROW.fullmatch(label):
        return _check("BLOCKED", "PRINTED_RESOURCE_TOTAL_NOT_FOUND", [])
    preceding, proof = [], []
    source = document.source_sha256
    for line in range(target - 1, caption[-1].line, -1):
        text = lines[line - 1]
        if not text.strip() or text.strip().casefold() == _WATERMARK:
            continue
        entry = _CLASS_ROW.fullmatch(text)
        if entry is None:
            break
        preceding.append(_CLASS_LABELS[entry["label"].casefold()] + entry["cells"])
        proof.append(_proof(page, line, text, source))
    if not preceding or len(set(value.split()[0] for value in preceding)) != len(preceding):
        return _check("BLOCKED", "UNIQUE_TOTAL_RESOURCE_CLASS_ROWS_REQUIRED", [])
    category = reported_resource_category(label, reversed(preceding), ())
    witnesses = [*reversed(proof), _proof(page, target, lines[target - 1], source)]
    if category is None:
        return _check("BLOCKED", "TOTAL_RESOURCE_CATEGORY_UNRESOLVED", witnesses)
    if issue := resource_category_issue(category, r1_v2=r1_v2):
        reason = "INFERRED_ONLY_NOT_APPROVED_FOR_FORMAL_RESOURCE" if category == "INFERRED_ONLY" else issue[1]
        return _check("FAIL", reason, witnesses, category=category)
    return _check("PASS", "PRINTED_ADMISSIBLE_RESOURCE_TOTAL_CATEGORY", witnesses, category=category)


def _effective_date(roles, eligible_date, incumbent):
    result = roles.get("ESTIMATE_EFFECTIVE_DATE", {})
    proof = result.get("witnesses", [])
    if result.get("status") == "CONFLICT":
        return _check("FAIL", "CONFLICTING_SCOPED_ESTIMATE_DATES", proof)
    if result.get("status") != "BOUND":
        return incumbent or _check("BLOCKED", "NO_LINKED_ESTIMATE_EFFECTIVE_DATE", proof)
    observed = result["value"]["date"]
    if not eligible_date or not (eligible_date.startswith(observed) or calendar_precedes(observed, eligible_date)):
        return _check("FAIL", "ESTIMATE_DATE_INCONSISTENT_WITH_EDITION_PUBLIC_DATE", proof, estimate_date=observed)
    return _check("PASS", "ORIGINAL_RESOURCE_ESTIMATE_DATE_IN_SCOPE", proof,
                  estimate_date=observed, precision=result["value"]["precision"])


def _resource_cutoff(roles, incumbent, *, r1_v2=False):
    result = roles.get("CUTOFF", {})
    proof = result.get("witnesses", [])
    if result.get("status") == "CONFLICT":
        return _check("FAIL", "CONFLICTING_REPORTED_RESOURCE_CUTOFF", proof, conflicting_cutoffs=result.get("alternatives", []))
    if result.get("status") != "BOUND":
        return incumbent or _check("BLOCKED", "NO_LINKED_RESOURCE_CUTOFF", proof)
    cutoff = result["value"]
    amount = Decimal(cutoff["amount"].replace(",", ""))
    analyte = cutoff["analyte"].strip().upper() if cutoff["analyte"] is not None else None
    if r1_v2 and analyte == CERIUM_EXCLUDED_ANALYTE.upper():
        analyte = CERIUM_EXCLUDED_ANALYTE
    issue = primary_treo_cutoff_issue(analyte, cutoff["unit"], amount, r1_v2=r1_v2)
    reason = issue[1] if issue else ("REPORTED_CERIUM_EXCLUDED_RESOURCE_CUTOFF"
                                    if analyte == CERIUM_EXCLUDED_ANALYTE else "REPORTED_PRIMARY_TREO_CUTOFF")
    return _check("FAIL" if issue else "PASS", reason, proof, cutoff=cutoff)


def governed_conflict_check(observation, value_anchor):
    """Report the exact ledger outcome without borrowing an alternative source or statement."""
    matches = observation["governed_matches"]
    rejected = [entry for entry in matches if entry["outcome"] == "SCIENTIFIC_CONFLICT"]
    if rejected:
        return _check("FAIL", "EXACT_CELL_HAS_GOVERNED_SCIENTIFIC_CONFLICT", [value_anchor],
                      governed_observation_ids=sorted(item["observation_id"] for item in rejected),
                      governed_reasons=sorted({item["reason"] for item in rejected}))
    if len(matches) == 1 and matches[0]["selected_for_census"] and matches[0]["outcome"] == "VALIDATED":
        return _check("PASS", "EXACT_GOVERNED_OBSERVATION_VALIDATED_AND_SELECTED", [value_anchor],
                      governed_observation_ids=[matches[0]["observation_id"]])
    reason = "SAME_NATIVE_VALUE_HAS_MULTIPLE_GOVERNED_MATCHES" if len(matches) > 1 else (
        "NO_EXACT_GOVERNED_VALUE_ASSESSMENT" if not matches else "EXACT_GOVERNED_VALUE_NOT_SELECTED"
    )
    return _check("BLOCKED", reason, [value_anchor])


def assessed_resource_checks(document, cell, edition, scope, checks, relationship_review, *, r1_v2=False):
    """Confirm the row and its original qualifiers, keeping unresolved and conflicting gates visible."""
    rows = [row for row in discover_page_rows(document, page=cell["physical_page"])
            if row.row_locator == cell["row_anchor"]["locator"] and row.cells]
    if len(rows) != 1:
        raise ValueError("Resource qualifier review requires one exact original row")
    row, = rows
    caption = row.cells[0].caption
    relationship_review.bind(cell, edition, scope, document, row, caption, {})
    relation_id = relationship_review.positions[cell["candidate_id"]]["statement_id"]
    roles = relationship_review.rows[relation_id]["qualifiers"]["roles"]
    eligible_date = edition["publication_date"] or edition["temporal_decision"]["earliest_proven_public_date"]
    category = checks.get("JORC_CATEGORY") or replay_total_category(document, row, caption, r1_v2=r1_v2)
    if r1_v2 and category["reason"] == "INFERRED_ONLY_NOT_APPROVED_FOR_FORMAL_RESOURCE":
        category = _check("PASS", "INFERRED_ONLY_ADMITTED_BY_R1_POLICY_V2", category["proof"], category=INFERRED_ONLY)
    return {
        **checks, "JORC_CATEGORY": category,
        "ESTIMATE_DATE": _effective_date(roles, eligible_date, checks.get("ESTIMATE_DATE")),
        "CUTOFF": _resource_cutoff(roles, checks.get("CUTOFF"), r1_v2=r1_v2),
    }, relation_id
