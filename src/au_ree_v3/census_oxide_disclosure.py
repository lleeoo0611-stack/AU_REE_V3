"""Reopen the column headings of reviewed, scoped original resource tables."""

import re

from .normalization import KNOWN_OXIDE_SPECIES
from .resource_statement_text import is_mineral_resource_statement, original_resource_quote
from .resource_table_binding import candidate_numeric_spans, is_numbered_table_caption, layout_line_spans, normalize_table_label

_TOTAL = re.compile(r"Total(?: Mineral Resources?)?", re.I)
_STUB = re.compile(r"\b(?:Classification|Resource(?: Category)?)\b", re.I)
_SANDS_COLUMN = re.compile(r"\b(?:THM|Total (?:HM|Heavy Mineral)|TREO\s*\+\s*Y\s*2\s*O\s*3)\b", re.I)
_COMBINED_GRADE = re.compile(r"\bTREO\s*\+\s*Y\s*2\s*O\s*3\b", re.I)
_INDIVIDUAL_OXIDE = re.compile(
    r"(?<!\w)(?:" + "|".join(r"\s*".join(map(re.escape, oxide)) for oxide in sorted(KNOWN_OXIDE_SPECIES)) + r")(?!\w)",
    re.I,
)
_DETACHED = re.compile(r"^\s*(?:Ore Reserves?|Exploration Target)\b", re.I)


def _resource_caption(document, anchors, page, total):
    found = []
    for anchor in anchors:
        if anchor["physical_page"] != page or not is_mineral_resource_statement(anchor["text"]):
            continue
        quote = original_resource_quote(document, page, anchor["text"])
        if not quote or quote.locator != anchor["locator"]:
            return None
        number = re.fullmatch(rf"PDF page {page}, line (\d+)", quote.locator)
        if number and 1 <= total - int(number[1]) <= 30:
            found.append((int(number[1]), quote))
    return found[0] if len(found) == 1 else None


def _mineral_headers(lines, page, start, end):
    spans = layout_line_spans(lines[end - 1], page, end, disjoint=True)
    if not spans or not _TOTAL.fullmatch(spans[0].text) or len(candidate_numeric_spans(lines[end - 1], page, end)) < 4:
        return ()
    between = lines[start:end - 1]
    if any(is_numbered_table_caption(line) or _DETACHED.match(line) for line in between):
        return ()
    body = next((n for n, raw in enumerate(between, start + 1) if len(candidate_numeric_spans(raw, page, n)) >= 3), None)
    if body is None:
        return ()
    header = [(n, raw) for n, raw in enumerate(lines[start:body - 1], start + 1)
              if raw.strip() and raw.strip().casefold() != "for personal use only"]
    if not header or header[-1][0] >= start + 12:
        return ()
    title = normalize_table_label(" ".join(line for _, line in header))
    if (not _STUB.search(title) or not re.search(r"\bZircon\b", title, re.I) or not _SANDS_COLUMN.search(title)
            or _INDIVIDUAL_OXIDE.search(_COMBINED_GRADE.sub("", title))):
        return ()
    return header


def scoped_oxide_disclosure(entries, survey):
    """Distinguish an assemblage or combined grade from individually disclosed oxides."""
    scopes = entries.get("mre_scope", ())
    if len(scopes) != 1 or any(items for key, items in entries.items() if key.startswith("el_")):
        return None
    scope, = scopes
    evidence = scope["evidence"]
    meta = evidence.get("metadata", {})
    if meta.get("rule") != "reviewed-resource-statement-context-v1" or not meta.get("temporal_decision_id"):
        return None
    sha, page = evidence.get("sha256"), evidence.get("page")
    position = re.fullmatch(rf"PDF page {page}, line (\d+), columns (\d+)-(\d+)", meta.get("measurement_locator", ""))
    if not position or not sha or not (document := survey.document(sha)):
        return None
    end, first_column, last_column = map(int, position.groups())
    lines = document.locate(page).text.splitlines()
    if not 1 <= end <= len(lines) or not any(
        span.start_column == first_column and span.end_column == last_column
        for span in candidate_numeric_spans(lines[end - 1], page, end)
    ):
        return None
    if not (caption := _resource_caption(document, meta.get("scope_anchors", ()), page, end)):
        return None
    start, scope_quote = caption
    if not (headers := _mineral_headers(lines, page, start, end)):
        return None
    quote = " ".join(normalize_table_label(line) for _, line in headers)
    return {"sha256": sha, "page": page, "url": evidence["url"], "scope": scope["scope"],
            "statement_id": scope["statement_id"], "temporal_decision_id": meta["temporal_decision_id"],
            "locator": f"PDF page {page}, lines {headers[0][0]}-{headers[-1][0]}", "quote": quote,
            "table_caption": scope_quote.text, "total_row_locator": f"PDF page {page}, line {end}"}
