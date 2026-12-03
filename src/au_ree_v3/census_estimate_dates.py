"""Project explicit scope dates and verified first disclosures to the display-only grid."""

import re
from types import SimpleNamespace

from .census_display_evidence import source_anchor
from .development import publication_calendar_date
from .resource_statement_text import original_resource_quote, registered_resource_scope

_DATED_SCOPE = re.compile(r"^(As at .+?) resource scope$", re.I)
_LOCAL_DATE = re.compile(r"^As at\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})(?:\s+\d{1,2})?$", re.I)
_DATE_ROLE = "ESTIMATE_EFFECTIVE_DATE"
_PUBLICATION_ROLE = "PUBLICATION_UPPER_BOUND"


def _relative_statement_date(document, page, locator, project):
    anchor, _, suffix = project.name.partition(" — ")
    target = _DATED_SCOPE.fullmatch(suffix)
    row = re.match(r"PDF page \d+, line (\d+)\b", locator)
    if not target or not row:
        return None
    lines = document.locate(page).text.splitlines()
    limit = int(row[1]) - 1
    prefixes = []
    parent = SimpleNamespace(name=anchor)
    for number, raw in enumerate(lines[:limit], 1):
        quote = " ".join(raw.split())
        head = {"text": quote, "physical_page": page, "locator": f"PDF page {page}, line {number}"}
        if registered_resource_scope({"caption_anchors": [head]}, parent):
            prefixes.append((number, quote))
    if len(prefixes) != 1:
        return None
    floor, scope = prefixes[0]
    labels = [(number, match) for number, raw in enumerate(lines[floor:limit], floor + 1)
              if (match := _LOCAL_DATE.fullmatch(" ".join(raw.split())))]
    if not labels:
        return None
    line, match = labels[-1]
    if f"As at {match[1]}".casefold() != target[1].casefold():
        return None
    return scope, floor, line, match[1]


def _dated_scope_facts(details, project, edition_by_sha, survey, qualified):
    for row in details:
        evidence = row["evidence"]
        sha = evidence.get("sha256")
        source = edition_by_sha.get(sha)
        if not source or not evidence.get("page"):
            continue
        key = source.get("display_temporal_key", source["receipt_sha256"])
        temporal = qualified.get(key)
        if not temporal or temporal.status != "ELIGIBLE":
            continue
        document = survey.document(sha)
        if not document:
            continue
        page = evidence["page"]
        original = evidence.get("quote")
        quote = original_resource_quote(document, page, original)
        if quote is None or evidence["locator"].split(", columns", 1)[0] != quote.locator:
            continue
        facts = _relative_statement_date(document, page, quote.locator, project)
        if facts:
            yield document, source, temporal, page, facts


def display_estimate_dates(project, registered, edition_by_sha, survey, qualified):
    """Return the original role before the policy-backed public-day upper bound."""
    entries = project["entries"]
    if entries["mre_date"]:
        return
    records = {}
    for document, source, temporal, page, (scope, scope_line, line, text) in _dated_scope_facts(
        project["mre_details"], registered, edition_by_sha, survey, qualified,
    ):
        if not (day := publication_calendar_date(text)) or day > temporal.cutoff:
            continue
        quote = document.locate(page, line=line).text.strip()
        proof = source_anchor(source, page=page, quote=quote, locator=f"PDF page {page}, line {line}",
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              rule="census-dated-resource-panel-v1", scope_witness=scope,
                              scope_locator=f"PDF page {page}, line {scope_line}")
        item = {"scope": scope, "statement_date": day, "date_basis": _DATE_ROLE}
        records[day, scope] = day, proof, item
    if records:
        if len(records) == 1:
            yield next(iter(records.values()))
        return
    issued = {}
    for item in entries["mre_status"]:
        proof, day = item["evidence"], item["statement_date"]
        if (item["origin"] == "PUBLISHED_MILESTONE" and item["date_basis"] == _PUBLICATION_ROLE
                and day and day == proof.get("published_at") and item["scope"]):
            expires = {"scope": item["scope"], "statement_date": day, "date_basis": _PUBLICATION_ROLE,
                       "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}
            issued[day, item["scope"]] = day, proof, expires
    if len(issued) == 1:
        yield next(iter(issued.values()))
