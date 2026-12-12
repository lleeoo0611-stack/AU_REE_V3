"""Evidence predicates for the researcher-approved Census display rules."""

from calendar import monthrange
from datetime import date
import re

from .observations import NUMBER
from .resource_statement_text import CUTOFF_TERM

LABEL, RESTATEMENT, SCOPE, DATES, CUTOFF = (
    "R-EVID-LABEL-IMAGE", "R-SRC-RESTATEMENT", "R-SCOPE-PROJECT-TOTAL",
    "R-DATE-UPPER-BOUND", "R-CUTOFF-AS-REPORTED",
)
SCREENS = {
    LABEL: ("NO_EXPLICIT_LABEL_IN_REVIEWED_PDF_TEXT",),
    RESTATEMENT: ("SOURCE_RESTATES_ESTIMATE",),
    SCOPE: ("PROJECT_SCOPE_UNBOUND",),
    DATES: ("ESTIMATE_DATE_UNBOUND", "PUBLICATION_DATE_UNBOUND"),
    CUTOFF: ("UNSUPPORTED_CUTOFF_BASIS",),
}
DESCRIPTIVE = "R-BIND-DESCRIPTIVE"
COORDINATES = "R-BIND-COORD-PAIR"
TENEMENT = "R-BIND-TENEMENT"
INFERRED_ONLY = "R-MI-NA-INFERRED-ONLY"
OCR_LABELLED = "R-OCR-UNCHECKED-LABELLED"
GOV_REQUERY = "R-GOV-LAYER-REQUERY"
BINDING_SCREENS = {
    DESCRIPTIVE: ("FIELD_BINDING_UNBOUND",),
    COORDINATES: ("LOCATION_UNBOUND",),
    TENEMENT: ("FIELD_BINDING_UNBOUND",),
    INFERRED_ONLY: ("JORC_CLASSIFICATION_UNBOUND",),
}
OCR_SCREENS = SCREENS | BINDING_SCREENS | {OCR_LABELLED: ("COLUMN_ROLE",)}
GOV_SCREENS = OCR_SCREENS | {GOV_REQUERY: ("SOURCE_NOT_ACQUIRED",)}
LATEST_TITLES = "R-TENEMENT-LIST-LATEST"
DECISION_SCREENS = GOV_SCREENS | {LATEST_TITLES: ("VALUE_CONFLICT",)}

_PROJECT_TOTAL = re.compile(
    r"\b(?:project\s+(?:grand\s+)?total|(?:global|project[- ]wide)\s+[^.():]{0,62}?"
    r"(?:Mineral Resources?(?: Estimate)?|MRE)|Mineral Resource(?: Estimate)?\s*[-–—:]\s*Global|"
    r"(?:100%|entire)\s+.{1,70}?\s+Project basis)\b", re.I,
)
_SINGLE_DEPOSIT = re.compile(r"\b(?:sole|only|single)\s+(?:mineral\s+)?deposit\b", re.I)
_PARTIAL_SCOPE = re.compile(r"\b(?:exclud(?:ed|es|ing)|subset|partial|combined study areas?)\b", re.I)
_EFFECTIVE_ROLE = re.compile(r"\b(?:effective\s+date|estimate\s+date|estimated\s+as\s+of)\b", re.I)
_DATE = re.compile(r"\d{4}(?:-\d{2}(?:-\d{2})?)?")
_UNIT = r"(?:ppm|%|g/t|kg/t|mg/kg|\$/(?:dmt|t))"
_CUTOFF_QUANTITY = (
    rf"(?P<operator>[≥>≤<]=?)?\s*(?P<currency>US\$|A\$|AU\$|\$)?\s*(?P<value>{NUMBER})\s*"
    rf"(?P<unit>{_UNIT}|/(?:dmt|t))(?![\w/])"
    r"(?:\s*(?P<basis>TREO(?:\s*[-−–]\s*Ce(?:O2)?)?|net smelter return|NSR|"
    r"total heavy minerals?|THM|gold|niobium|phosphate|[A-Z][a-z]?\d*(?:O\d*)?)\b)?"
)
_CUTOFF_VALUE = (
    re.compile(rf"\b{CUTOFF_TERM}\s*(?:value|threshold|basis)?\s*(?:of|is|at|:|=)?\s*{_CUTOFF_QUANTITY}", re.I),
    re.compile(rf"(?<![\w.,]){_CUTOFF_QUANTITY}\s*(?:\([^()]*\)\s*)?{CUTOFF_TERM}", re.I),
)
_CUTOFF_BASIS = re.compile(r"\b(?P<basis>NSR|net smelter return|TREO\s*[-−–]\s*CeO2)\b", re.I)
_CUTOFF_SUBJECT = re.compile(r"\b(?:reserves?|exploration targets?|sensitivity|scenarios?|optimal)\b", re.I)
_RESTATEMENT = re.compile(
    r"\b(?:restate[ds]?|unchanged|first reported|originally (?:released|announced|reported)|"
    r"previously (?:announced|reported|released)|as (?:announced|reported|released))\b", re.I,
)
_REPORT = re.compile(r"\b(?:annual report|quarterly report|quarterly activities report|"
                     r"investor presentation|corporate presentation)\b", re.I)


def validate_decisions(policy, cutoff, timezone):
    if (policy["schema"] != "census-researcher-rule-decisions-v1"
            or policy["purpose"] != "CENSUS_DISPLAY_ONLY"
            or (policy["cutoff"], policy["timezone"]) != (cutoff, timezone)):
        raise ValueError("Researcher decisions do not match the Census cutoff and purpose")
    decisions = policy["decisions"]
    registered = {row["rule_id"]: tuple(row["screens"]) for row in decisions}
    if registered not in (SCREENS, SCREENS | BINDING_SCREENS, OCR_SCREENS, GOV_SCREENS, DECISION_SCREENS) or len(decisions) != len(registered):
        raise ValueError("Unknown, missing, or repeated Census researcher decision")
    if any(row["scope"] != "all_cases" or not row["decided_by"] or not _exact_date(row["decided_at"])
           for row in decisions):
        raise ValueError("Census researcher decisions require approver, date, and scope")


def _exact_date(token):
    try:
        return date.fromisoformat(token).isoformat() == token
    except (TypeError, ValueError):
        return False


def _date_end(token):
    if not _DATE.fullmatch(token):
        return None
    try:
        if len(token) == 4:
            return date(int(token), 12, 31).isoformat()
        if len(token) == 7:
            year, month = map(int, token.split("-"))
            return date(year, month, monthrange(year, month)[1]).isoformat()
        return token if _exact_date(token) else None
    except ValueError:
        return None


def publication_bound(decision, cutoff):
    """Use an eligible edition's exact date or its independently proven public upper bound."""
    if decision is None or decision.status != "ELIGIBLE":
        return {}
    exact = decision.publication_date or None
    day = exact or decision.earliest_proven_public_date
    if not _exact_date(day) or day > cutoff:
        return {}
    return {
        "published_at": exact, "published_at_upper_bound": None if exact else day,
        "publication_sort_day": day, "temporal_decision_id": decision.decision_id,
        "temporal_check": decision.to_dict(),
    }


def date_receipt(proof, roles, witnesses, cutoff):
    """Bind an exact date, or a genuine date absence under an eligible publication."""
    exact = proof.get("published_at") or None
    bound = proof.get("published_at_upper_bound")
    day = exact or bound
    if not _exact_date(day) or day > cutoff or not proof.get("metadata", {}).get("temporal_decision_id"):
        return None, "PUBLICATION_DATE_UNBOUND"
    dates = roles.get("ESTIMATE_EFFECTIVE_DATE", {})
    token = (dates.get("value") or {}).get("date", "")
    if dates.get("status") == "CONFLICT" or (token and (not _date_end(token) or _date_end(token) > day)):
        return None, "DATE_CONFLICT"
    if not token and any(_EFFECTIVE_ROLE.search(w["quote"]) for w in witnesses):
        return None, "ESTIMATE_DATE_UNBOUND"
    return {
        "value": token or "NOT_DISCLOSED", "publication_date": exact, "published_at_upper_bound": bound,
        "date_basis": "DISCLOSED" if token else "UPPER_BOUND_BY_PUBLICATION",
        "estimate_date_witnesses": dates.get("witnesses", []),
    }, ""


def scope_receipt(witnesses):
    """Require positive evidence of whole-project coverage."""
    for regex, basis in ((_PROJECT_TOTAL, "PROJECT_TOTAL"), (_SINGLE_DEPOSIT, "SINGLE_DEPOSIT")):
        for witness in witnesses:
            if regex.search(witness["quote"]) and not _PARTIAL_SCOPE.search(witness["quote"]):
                return {"scope_basis": basis, "scope_witness": witness}
    return None


def cutoff_receipt(witnesses):
    """Use literals from a scoped table, and require one unambiguous threshold."""
    thresholds = {}
    for witness in witnesses:
        quote = witness["quote"]
        if _CUTOFF_SUBJECT.search(quote):
            continue
        for match in (match for pattern in _CUTOFF_VALUE for match in pattern.finditer(quote)):
            unit = match["unit"]
            if unit.startswith("/") and not match["currency"]:
                continue
            label = _CUTOFF_BASIS.search(quote)
            raw = "".join(filter(None, (match["operator"], match["currency"], match["value"])))
            raw += ("" if unit.startswith("/") or unit == "%" else " ") + unit
            basis = label["basis"] if label else (match["basis"] or "NOT_STATED")
            basis = (basis + " " + (match["currency"] or "") + unit) if basis != "NOT_STATED" else basis
            thresholds[raw, basis] = {
                "value": raw, "raw_unit": (match["currency"] or "") + unit if unit.startswith("/") else unit,
                "cutoff_basis": basis, "cutoff_witness": witness,
            }
    return next(iter(thresholds.values())) if len(thresholds) == 1 else None


def restatement_receipt(cover, witnesses, proof, estimate_date):
    """Recognize an issuer report with a table-linked restatement statement."""
    if not _REPORT.search(" ".join(cover.split())):
        return None
    witness = next((w for w in witnesses if _RESTATEMENT.search(w["quote"])), None)
    if witness is None:
        return None
    return {
        "source_role": "RESTATEMENT", "restated_estimate_date": estimate_date or "NOT_DISCLOSED",
        "restating_document_sha": proof["sha256"], "restatement_witness": witness,
    }


def label_receipt(row_label, header, *, inherited=(), bbox=None, ocr_check=None):
    """Describe exactly where the terms which qualify a positioned value were read."""
    if not row_label.strip() or not header.strip() or (not inherited and not bbox and not ocr_check):
        return None
    if ocr_check and (ocr_check.get("status") != "PASS"
                      or ocr_check.get("method") not in {"SAME_PAGE_TEXT_LAYER", "SAME_TABLE_ARITHMETIC"}):
        return None
    result = {
        "read_method": ["ocr" if ocr_check else "text_layer", "table_structure"],
        "label_text_as_read": {"column": [*inherited, header], "row": row_label},
    }
    if inherited:
        result["read_method"].append("header_inheritance")
    if bbox:
        result["cell_bbox"] = bbox
    if ocr_check:
        result["value_check"] = ocr_check
    return result
