"""Reopen statements that explicitly limit a selected estimate to Inferred."""

import re

from .census_oxide_disclosure import scoped_oxide_disclosure
from .census_oxide_label_roles import oxide_label_reviews
from .issuer_status import index_scope_aliases
from .resource_statement_text import flatten_report_text, original_resource_quote

_INFERRED_ONLY = re.compile(
    r"(?:^|(?<=[.!?])\s+)"
    r"(?P<quote>The (?:(?P<subject>[A-Za-z][\w-]*) )?Mineral Resource is entirely Inferred\."
    r"|The Mineral Resource is reported entirely in the Inferred classification to reflect [^.]+\."
    r"|The estimates are classified as Inferred, primarily reflecting [^.]+\.)",
    re.I,
)
_ALL_RESOURCES = re.compile(
    r"\b(?P<quote>Resource JORC classification: The Consultant considered that all of these \d{4} "
    r"[A-Za-z][\w -]{2,56} Mineral Resources should be classified as Inferred according to "
    r"JORC \(2012 Edition\) principles\.)", re.I,
)


def _classification_quotes(document, names, selected_page):
    for page, body in enumerate(document.pages, 1):
        text = flatten_report_text(body)
        if not names.search(text):
            continue
        for match in (*_INFERRED_ONLY.finditer(text), *_ALL_RESOURCES.finditer(text)):
            quote = match["quote"]
            if (subject := match.groupdict().get("subject")) and not names.fullmatch(subject):
                continue
            if (page != selected_page and not names.search(quote)
                    and not quote.casefold().startswith("the estimates are classified")):
                continue
            if witness := original_resource_quote(document, page, quote):
                yield witness


def inferred_only_evidence(entries, project, survey):
    """Return original proof only for the single current, verified resource statement."""
    statuses = entries.get("mre_status", ())
    if (len(statuses) != 1 or statuses[0]["category"] != "INFERRED_ONLY"
            or any(entries.get(key) for key in ("mi_ore_mt", "mi_treo_grade", "mi_treo_kt"))):
        return None
    status = statuses[0]
    sha, statement = status["evidence"].get("sha256"), status["statement_id"]
    if not sha or not statement or {pid for e in survey.editions.get(sha, ()) for pid in e["project_ids"]} != {project.project_id}:
        return None
    masses = [item for item in entries.get("inf_ore_mt", ()) if "VERIFIED" in item["badges"]
              and item["evidence"].get("sha256") == sha and item["statement_id"] == statement]
    if len(masses) != 1 or not (decision := masses[0].get("temporal_decision_id")):
        return None
    aliases = [re.escape(name) for name in index_scope_aliases(project) if len(name) >= 4]
    if not aliases or not (document := survey.document(sha)):
        return None
    names = re.compile(r"(?<!\w)(?:" + "|".join(aliases) + r")(?!\w)", re.I)
    witness = next(_classification_quotes(document, names, status["evidence"]["page"]), None)
    if witness:
        return {"sha256": sha, "page": witness.page, "quote": witness.text, "locator": witness.locator,
                "url": status["evidence"]["url"], "scope": status["scope"], "statement_id": statement,
                "temporal_decision_id": decision, "class": "INFERRED_ONLY"}
    return None


def resource_disclosure_reviews(display, project, survey, inputs):
    """Carry original-scope disclosures that explain missing display values."""
    entries = display["entries"]
    checks = (("inferred_class_review", inferred_only_evidence(entries, project, survey)),
              ("oxide_table_review", scoped_oxide_disclosure(entries, survey, project, inputs,
                                                           mre_details=display["mre_details"])),
              ("oxide_label_reviews", oxide_label_reviews(inputs.get("census_oxide_label_roles_v1"), project, survey, entries)))
    return {key: proof for key, proof in checks if proof}


def unpopulated_display_status(column, entries, reviewed, has_sources, total_only, has_legacy, class_review, oxide_review=None):
    """Preserve status precedence and distinguish missing classifications in a known estimate."""
    key = column["id"]
    if has_legacy:
        return "NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", ()
    if key.startswith("mi_") and class_review:
        return "NOT_REPORTED", "SOURCE_NOT_DISCLOSED", ()
    if key.startswith("el_") and oxide_review and key not in oxide_review.get("pending_oxide_fields", ()):
        return "NOT_REPORTED", "SOURCE_NOT_DISCLOSED", ()
    if key.startswith(("mi_", "inf_")) and total_only:
        return "NOT_REPORTED", "JORC_CLASSIFICATION_UNBOUND", ()
    if column["applicability"] == "RESOURCE_ESTIMATE" and reviewed:
        return "NO_MRE_IN_REVIEWED_SOURCES", "NO_SELECTED_MRE", reviewed
    if not has_sources:
        return "NO_SOURCE", "SOURCE_NOT_ACQUIRED", ()
    if column["applicability"] == "COMPLETED_SCOPING_OR_ABOVE" and not entries.get("latest_study"):
        return "NEEDS_VERIFICATION", "APPLICABILITY_UNPROVEN", ()
    return "NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", ()
