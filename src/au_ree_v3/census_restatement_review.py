"""Compare explicitly cited original and restated quantities in fixed publisher editions."""

from decimal import Decimal
import re

from .development import reported_calendar_date
from .documents import DocumentError
from .observations import NUMBER
from .resource_statement_text import original_resource_quote

# A quantity alone, including a numeric cell in the Indicated-only row, cannot match.
_M_AND_I_MASS = re.compile(
    rf"\bMeasured (?:and|&) Indicated Resources? (?:total|rose to|were|are)\s+{NUMBER}\s*Mt\s*(?:at|@)\s*"
    rf"{NUMBER}\s*%\s*TREO\s*(?:\(\s*|for\s+)(?P<value>{NUMBER})\s*(?P<unit>tonnes|t)\b", re.I,
)
_ISSUER_CITATION = re.compile(r"\bASX Announcement\s+(?P<day>\d{1,2}\s+\w+\s+20\d{2})", re.I)


def _compact(text):
    return re.sub(r"(?<=\d)\s+%", "%", " ".join(text.split()).casefold())


def _native_side(survey, pin, comparison, role):
    sha = pin["sha256"]
    document = survey.document(sha)
    if document is None:
        return None
    try:
        panel = document.locate(pin["page"]).text
        quantity = " ".join(document.locate(pin["quantity_page"]).text.split())
        cover = document.locate(1).text
    except DocumentError:
        return None
    expected = [comparison["scope"], comparison["estimate_date_literal"], comparison["cutoff_literal"]]
    if not all(_compact(literal) in _compact(panel) for literal in expected):
        return None
    date_literal = pin["publication_date_literal"]
    if role == "ORIGINAL":
        linked = date_literal in cover and "ASX Announcement" in cover
    else:
        linked = any(match["day"] == date_literal for match in _ISSUER_CITATION.finditer(panel))
    matches = list(_M_AND_I_MASS.finditer(quantity))
    if not linked or len(matches) != 1:
        return None
    match = matches[0]
    anchor = original_resource_quote(document, pin["quantity_page"], match[0])
    if anchor is None:
        return None
    return {"sha256": sha, "page": pin["quantity_page"], "scope_page": pin["page"], "quote": anchor.text,
            "locator": anchor.locator, "value": match["value"], "unit": match["unit"], "source_role": role}


def compare_restatements(profile, survey, project_id):
    """Compare two same-scope publisher quotes using their explicit original issue date."""
    if profile["schema"] != "census-restatement-comparisons-v1":
        raise ValueError("Unexpected restatement comparison profile")
    for pair in profile["pairs"]:
        if pair["project_id"] != project_id:
            continue
        original = _native_side(survey, pair["original"], pair, "ORIGINAL")
        restated = _native_side(survey, pair["restatement"], pair, "RESTATEMENT")
        if original and restated:
            agrees = Decimal(original["value"].replace(",", "")) == Decimal(restated["value"].replace(",", ""))
            yield pair["column_id"], {
                "restatement": restated, "originals": [original], "comparison": "MATCH" if agrees else "CONFLICT",
                "scope": pair["scope"], "cutoff_literal": pair["cutoff_literal"],
                "restated_estimate_date": reported_calendar_date(pair["estimate_date_literal"]),
                "source_role": "RESTATEMENT", "restating_document_sha": restated["sha256"],
            }
