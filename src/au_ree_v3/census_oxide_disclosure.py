"""Reopen the column headings of reviewed, scoped original resource tables."""

import re

from .normalization import KNOWN_OXIDE_SPECIES
from .resource_statement_text import is_mineral_resource_statement, original_resource_quote
from .resource_table_binding import (
    candidate_number_match, candidate_numeric_spans, is_numbered_table_caption, layout_line_spans, normalize_table_label,
)

_TOTAL = re.compile(r"Total(?: Mineral Resources?)?", re.I)
_STUB = re.compile(r"\b(?:Classification|Resource(?: Category)?)\b", re.I)
_SANDS_COLUMN = re.compile(r"\b(?:THM|Total (?:HM|Heavy Mineral)|TREO\s*\+\s*Y\s*2\s*O\s*3)\b", re.I)
_NDPR_PAIR = r"(?:Nd\s*2\s*O\s*3\s*\+\s*Pr\s*6\s*O\s*11|Pr\s*6\s*O\s*11\s*\+\s*Nd\s*2\s*O\s*3)"
_COMBINED_GRADE = re.compile(rf"\b(?:TREO\s*\+\s*Y\s*2\s*O\s*3|{_NDPR_PAIR})\b", re.I)
_NDPR = re.compile(rf"\b(?:NdPr|{_NDPR_PAIR})\b", re.I)
_TREO_WITHOUT_CERIUM = re.compile(r"\bTREO\d*\s*[-–−]\s*Ce\s*[-–−]?\s*O\s*2\b", re.I)
# The 15 display columns omit Sc and Pm. Alternate oxide species can still
# supply evidence about the corresponding Census element.
_CENSUS_SPECIES = KNOWN_OXIDE_SPECIES - {"Sc2O3", "Pm2O3"}
_INDIVIDUAL_OXIDE = re.compile(
    r"(?<!\w)(?:" + "|".join(r"\s*".join(map(re.escape, oxide)) for oxide in sorted(_CENSUS_SPECIES)) + r")(?!\w)",
    re.I,
)
_DETACHED = re.compile(r"^\s*(?:Ore Reserves?|Exploration Target)\b", re.I)
_HEADER_REVIEW = "census-complete-oxide-headers-v1"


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


def _table_headers(lines, page, start, end):
    spans = layout_line_spans(lines[end - 1], page, end, disjoint=True)
    if not spans or not _TOTAL.fullmatch(spans[0].text) or len(candidate_numeric_spans(lines[end - 1], page, end)) < 4:
        return ()
    between = lines[start:end - 1]
    if any(is_numbered_table_caption(line) or _DETACHED.match(line) for line in between):
        return ()
    body = next((n for n, raw in enumerate(between, start + 1) if len(candidate_numeric_spans(raw, page, n)) >= 3), None)
    if body is None:
        return ()
    headers = [(n, raw) for n, raw in enumerate(lines[start:body - 1], start + 1)
               if raw.strip() and raw.strip().casefold() != "for personal use only"]
    if len(headers) >= 2 and "%" in headers[-2][1] and re.fullmatch(r"[A-Za-z][\w '-]*", headers[-1][1].strip()):
        headers.pop()
    return headers


def _aggregate_or_mineral_header(printed, native):
    if _INDIVIDUAL_OXIDE.search(_COMBINED_GRADE.sub("", printed)):
        return False
    if native:
        return all(re.search(rf"\b{word}\b", printed, re.I) for word in ("Tonnes", "TREO")) and bool(_NDPR.search(printed))
    return bool(_STUB.search(printed) and re.search(r"\bZircon\b", printed, re.I) and _SANDS_COLUMN.search(printed))


def _native_table(document, evidence, lines, page, measurement):
    scope = original_resource_quote(document, page, evidence["quote"])
    location = re.fullmatch(rf"PDF page {page}, lines? (\d+)(?:-(\d+))?", scope.locator) if scope else None
    if not location or scope.locator != evidence["locator"]:
        return None
    start = int(location[1])
    caption = normalize_table_label(lines[start - 1])
    if not start < measurement or not is_numbered_table_caption(caption) or not is_mineral_resource_statement(caption):
        return None
    whole_scope = evidence["metadata"].get("whole_project_basis")
    if whole_scope:
        proof = original_resource_quote(document, page, whole_scope["quote"])
        if not proof or proof.locator != whole_scope["locator"]:
            return None
    elif not location[2] or int(location[2]) <= measurement:
        return None
    for end in range(measurement, min(measurement + 20, len(lines) + 1)):
        line = lines[end - 1]
        if _DETACHED.match(line) or is_numbered_table_caption(line):
            break
        spans = layout_line_spans(line, page, end, disjoint=True)
        if spans and _TOTAL.fullmatch(spans[0].text):
            return start, end, caption
    return None


def _header_review_records(project, inputs, scope):
    profile = inputs.get(_HEADER_REVIEW.replace("-", "_"), {})
    if profile.get("schema") != _HEADER_REVIEW:
        return ()
    proof = scope["evidence"]
    return tuple(pin for pin in profile["records"] if (pin["project_id"], pin["sha"], pin["page"], pin["scope"])
                 == (project.project_id, proof.get("sha256"), proof.get("page"), scope["scope"]))


def _dated_panel_anchors(scope, measurement, pin):
    date = scope["evidence"]
    meta = date["metadata"]
    proof = measurement["evidence"]["metadata"]
    if (not pin.get("dated_resource_panel") or meta.get("rule") != "census-dated-resource-panel-v1"
            or proof.get("estimate_date_anchor") != date or not scope.get("statement_date")
            or measurement.get("statement_date") != scope["statement_date"]
            or proof.get("temporal_decision_id") != meta.get("temporal_decision_id")):
        return ()
    return tuple(anchor for anchor in proof.get("scope_anchors", ())
                 if anchor["physical_page"] == pin["page"] and anchor["text"] == measurement["scope"])


def _matching_measurement(entries, scope, pin, mre_details):
    matched = []
    field = pin["measurement_field"]
    detail = field == "mre_details"
    readings = mre_details if detail else entries.get(field, ())
    origins = {"FORMAL_SELECTION"} if detail else {"AS_REPORTED_RESOURCE", "FORMAL_SELECTION"}
    entry_locator = pin.get("measurement_entry_locator")
    for item in readings:
        evidence = item["evidence"]
        locator = evidence["locator"] if entry_locator else evidence["locator"].split(";", 1)[0]
        temporal = item.get("temporal_decision_id") or evidence["metadata"].get("temporal_decision_id")
        same_scope = item["scope"] == scope["scope"] or bool(_dated_panel_anchors(scope, item, pin))
        if temporal and same_scope and item["statement_id"] and item["origin"] in origins and (
                evidence["sha256"], evidence["page"], locator
        ) == (pin["sha"], pin["page"], entry_locator or pin["measurement"]) and (
                item["statement_id"] == scope["statement_id"] or (not detail and not scope["statement_id"])):
            matched.append((item, temporal))
    return matched[0] if len(matched) == 1 else (None, None)


def _verified_dated_panel(document, scope, measurement, pin, lines, selected):
    anchors = _dated_panel_anchors(scope, measurement, pin)
    if len(anchors) != 1 or not pin["headers"]:
        return False
    anchor, = anchors
    date = scope["evidence"]
    page = pin["page"]
    caption = original_resource_quote(document, page, anchor["text"])
    dated = original_resource_quote(document, page, date["quote"])
    parts = measurement["evidence"]["metadata"].get("classification_band", {})
    if not caption or caption.locator != anchor["locator"] or not dated or dated.locator != date["locator"]:
        return False
    start = re.fullmatch(rf"PDF page {page}, line (\d+)", dated.locator)
    if not start or not pin["caption"]["line"] < int(start[1]) < pin["headers"][0]["line"]:
        return False
    if any(re.match(r"\s*As at\b", line, re.I) for line in lines[int(start[1]):selected]):
        return False
    row = original_resource_quote(document, page, measurement["evidence"]["quote"])
    return bool(row and parts and row.locator == f"PDF page {page}, lines {selected - 1}-{selected + 1}")


def _reviewed_header_panel(pin, lines, page, selected, *, reported_fields=()):
    caption = pin["caption"]
    headers = pin["headers"]
    if not headers or not all(1 <= item["line"] <= len(lines) and lines[item["line"] - 1].strip() == item["text"]
                              for item in (caption, *headers)):
        return None
    first, last = headers[0]["line"], headers[-1]["line"]
    if not first <= last < selected or first <= caption["line"] <= selected:
        return None
    if (pin.get("measurement_field") == "mre_details" or pin.get("dated_resource_panel")) and (
            not caption["line"] < first or not is_mineral_resource_statement(caption["text"])):
        return None
    complete = [line.strip() for line in lines[first - 1:last] if line.strip()]
    if complete != [item["text"] for item in headers]:
        return None
    raw = " ".join(normalize_table_label(line) for line in complete)
    inspected = _COMBINED_GRADE.sub("", raw)
    paired_cerium = pin.get("measurement_field") and _TREO_WITHOUT_CERIUM.search(inspected)
    if paired_cerium:
        inspected = _TREO_WITHOUT_CERIUM.sub("", inspected)
    printed_fields = {"el_" + re.sub(r"\s+", "", hit[0]).casefold() for hit in _INDIVIDUAL_OXIDE.finditer(inspected)}
    if printed_fields != set(reported_fields):
        return None
    raw_row = lines[selected - 1]
    if reported_fields:
        spans = tuple(span for span in layout_line_spans(raw_row, page, selected, disjoint=True)
                      if candidate_number_match(span.text))
    else:
        spans = candidate_numeric_spans(raw_row, page, selected)
    if len(spans) != pin["expected_numeric_columns"]:
        return None
    if any(is_numbered_table_caption(line) or _DETACHED.match(line) for line in lines[first:selected - 1]):
        return None
    combined_only = ({"el_ceo2"} if paired_cerium else set()) - printed_fields
    return caption["text"], raw, first, last, printed_fields, combined_only


def _partial_row_context(items, scope, pin, native):
    statements, decisions = set(), set()
    page, row = pin["page"], pin["selected_row"]
    for item in items:
        evidence, metadata = item["evidence"], item["evidence"]["metadata"]
        if (item["scope"] != scope["scope"] or item["origin"] not in {"AS_REPORTED_RESOURCE", "FORMAL_SELECTION", "FORMAL_DERIVED"}
                or (evidence["sha256"], evidence["page"]) != (pin["sha"], page)
                or not re.match(rf"^PDF page {page}, line {row}\b", evidence["locator"])):
            return None
        if evidence["quote"] and normalize_table_label(evidence["quote"]) != native:
            return None
        if not evidence["quote"] and (item["origin"] != "FORMAL_DERIVED" or item["statement_id"] != scope["statement_id"]):
            return None
        statements.add(item["statement_id"])
        decisions.add(item.get("temporal_decision_id") or metadata.get("temporal_decision_id"))
    if len(statements) != 1 or len(decisions) != 1:
        return None
    (statement,), (decision,) = statements, decisions
    parent = scope["evidence"]["metadata"].get("temporal_decision_id")
    return (statement, decision) if statement and decision and (not parent or parent == decision) else None


def _partial_disclosure(scope, values, pins, survey):
    matching = [pin for pin in pins if pin.get("selected_row")]
    if len(matching) != 1:
        return None
    pin, = matching
    page, row = pin["page"], pin["selected_row"]
    evidence = scope["evidence"]
    if not (document := survey.document(pin["sha"])):
        return None
    lines = document.locate(page).text.splitlines()
    if not 1 <= row <= len(lines) or not is_mineral_resource_statement(pin["caption"]["text"]):
        return None
    labels = layout_line_spans(lines[row - 1], page, row, disjoint=True)
    if not labels or not _TOTAL.fullmatch(labels[0].text):
        return None
    native = normalize_table_label(lines[row - 1])
    context = _partial_row_context((item for batch in values.values() for item in batch), scope, pin, native)
    panel = _reviewed_header_panel(pin, lines, page, row, reported_fields=values)
    if not (context and panel):
        return None
    caption, quote, first, last, printed, combined_only = panel
    statement, decision = context
    proof = _disclosure_proof({**scope, "statement_id": statement}, evidence, {"temporal_decision_id": decision},
                              caption, quote, first, last, row, reviewed=True)
    return {**proof, **_oxide_column_roles(printed, combined_only), "scope_of_absence": "REVIEWED_TABLE_PANEL"}


def _oxide_column_roles(printed, combined_only):
    roles = {}
    if printed or combined_only:
        roles["pending_oxide_fields"] = tuple(sorted(printed | combined_only))
    if combined_only:
        roles["combined_only_fields"] = tuple(sorted(combined_only))
    return roles


def scoped_oxide_disclosure(entries, survey, project=None, inputs=None, *, mre_details=()):
    """Distinguish an assemblage or combined grade from individually disclosed oxides."""
    scopes = entries.get("mre_scope", ())
    if len(scopes) != 1:
        return None
    scope, = scopes
    records = _header_review_records(project, inputs, scope) if project and inputs else ()
    if values := {key: items for key, items in entries.items() if key.startswith("el_") and items}:
        return _partial_disclosure(scope, values, records, survey)
    records = tuple(pin for pin in records if not pin.get("selected_row"))
    evidence = scope["evidence"]
    meta = evidence.get("metadata", {})
    native = (meta.get("projection"), meta.get("measurement_rule")) == (
        "bound-resource-statement-context-v1", "census-display-original-facts-v1",
    )
    measurement = None
    measurement_locator = meta.get("measurement_locator", "")
    direct = tuple(pin for pin in records if not pin.get("measurement_field") and pin["measurement"] == measurement_locator)
    reviewed = direct[0] if len(direct) == 1 else None
    bound = tuple(pin for pin in records if pin.get("measurement_field"))
    if len(bound) == 1 and (witness := _matching_measurement(entries, scope, bound[0], mre_details))[0] is not None:
        measurement, temporal = witness
        reviewed = bound[0]
        measurement_locator = reviewed["measurement"]
        meta = {**meta, "temporal_decision_id": temporal}
        scope = {**scope, "statement_id": measurement["statement_id"]}
    elif not (native or meta.get("rule") == "reviewed-resource-statement-context-v1"):
        return None
    if not meta.get("temporal_decision_id"):
        return None
    sha, page = evidence.get("sha256"), evidence.get("page")
    position = re.fullmatch(rf"PDF page {page}, line (\d+), columns (\d+)-(\d+)", measurement_locator)
    if not position or not sha or not (document := survey.document(sha)):
        return None
    end, first_column, last_column = map(int, position.groups())
    lines = document.locate(page).text.splitlines()
    if not 1 <= end <= len(lines) or not any(
        span.start_column == first_column and span.end_column == last_column
        and (measurement is None or span.text == measurement["raw_value"])
        for span in candidate_numeric_spans(lines[end - 1], page, end)
    ):
        return None
    if measurement:
        if reviewed.get("dated_resource_panel"):
            if not _verified_dated_panel(document, scope, measurement, reviewed, lines, end):
                return None
            scope = {**scope, "scope": measurement["scope"]}
        elif normalize_table_label(lines[end - 1]) != normalize_table_label(measurement["evidence"]["quote"]):
            return None
    if measurement and reviewed.get("measurement_entry_locator"):
        match = original_resource_quote(document, page, measurement["evidence"]["quote"])
        if not match or match.locator != f"PDF page {page}, line {end}":
            return None
    if reviewed:
        if not (panel := _reviewed_header_panel(reviewed, lines, page, end)):
            return None
        caption, quote, first_header, last_header, printed, combined_only = panel
        proof = _disclosure_proof(scope, evidence, meta, caption, quote, first_header, last_header, end, reviewed=True)
        return {**proof, **_oxide_column_roles(printed, combined_only)}
    if native:
        if not (panel := _native_table(document, evidence, lines, page, end)):
            return None
        start, end, caption = panel
    else:
        if not (located := _resource_caption(document, meta.get("scope_anchors", ()), page, end)):
            return None
        start, scope_quote = located
        caption = scope_quote.text
    headers = _table_headers(lines, page, start, end)
    if not headers or headers[-1][0] >= start + 12:
        return None
    quote = " ".join(normalize_table_label(line) for _, line in headers)
    if not _aggregate_or_mineral_header(quote, native):
        return None
    return _disclosure_proof(scope, evidence, meta, caption, quote, headers[0][0], headers[-1][0], end)


def _disclosure_proof(scope, evidence, meta, caption, quote, first_header, last_header, end, *, reviewed=False):
    page = evidence["page"]
    locator = f"PDF page {page}, line {first_header}" if first_header == last_header else (
        f"PDF page {page}, lines {first_header}-{last_header}"
    )
    return {"sha256": evidence["sha256"], "page": page, "url": evidence["url"], "scope": scope["scope"],
            "statement_id": scope["statement_id"], "temporal_decision_id": meta["temporal_decision_id"],
            "locator": locator, "quote": quote,
            "table_caption": caption, ("selected_row_locator" if reviewed else "total_row_locator"): f"PDF page {page}, line {end}"}


def scoped_zero_oxide_count(cells, review):
    """Count individually disclosed columns in a verified table with no individual oxide grades."""
    if not review or cells["elements_reported"]["entries"]:
        return None
    fields = {key: item for key, item in cells.items() if key.startswith("el_")}
    combined = set(review.get("combined_only_fields", ()))
    absent = {key for key, item in fields.items() if (item["status"], item["status_reason"]) ==
              ("NOT_REPORTED", "SOURCE_NOT_DISCLOSED")}
    combined_unresolved = {key for key, item in fields.items() if key in combined and
                           (item["status"], item["status_reason"]) == ("NEEDS_VERIFICATION", "EVIDENCE_UNBOUND")}
    if len(fields) != 15 or absent | combined_unresolved != fields.keys():
        return None
    metadata = {"role": "REVIEWED_INDIVIDUAL_OXIDE_COUNT", "reviewed_fields": sorted(fields)}
    if combined_unresolved:
        metadata["scope_of_count"] = "REVIEWED_TABLE_PANEL"
        metadata["combined_only_fields"] = sorted(combined_unresolved)
    return f"0/{len(fields)}", {**review, "metadata": metadata}, {
        "scope": review["scope"], "statement_id": review["statement_id"],
        "temporal_decision_id": review["temporal_decision_id"],
    }
