"""Reopen the column headings of reviewed, scoped original resource tables."""

import re

from .normalization import KNOWN_OXIDE_SPECIES
from .resource_statement_text import is_mineral_resource_statement, original_resource_quote
from .resource_table_binding import candidate_numeric_spans, is_numbered_table_caption, layout_line_spans, normalize_table_label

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
        if temporal and item["statement_id"] and item["origin"] in origins and (
                item["scope"], evidence["sha256"], evidence["page"], locator
        ) == (scope["scope"], pin["sha"], pin["page"], entry_locator or pin["measurement"]) and (
                item["statement_id"] == scope["statement_id"] or (not detail and not scope["statement_id"])):
            matched.append((item, temporal))
    return matched[0] if len(matched) == 1 else (None, None)


def _reviewed_header_panel(pin, lines, page, selected):
    caption = pin["caption"]
    headers = pin["headers"]
    if not headers or not all(1 <= item["line"] <= len(lines) and lines[item["line"] - 1].strip() == item["text"]
                              for item in (caption, *headers)):
        return None
    first, last = headers[0]["line"], headers[-1]["line"]
    if not first <= last < selected or first <= caption["line"] <= selected:
        return None
    if pin.get("measurement_field") == "mre_details" and (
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
    if _INDIVIDUAL_OXIDE.search(inspected):
        return None
    if len(candidate_numeric_spans(lines[selected - 1], page, selected)) != pin["expected_numeric_columns"]:
        return None
    if any(is_numbered_table_caption(line) or _DETACHED.match(line) for line in lines[first:selected - 1]):
        return None
    return caption["text"], raw, first, last, ("el_ceo2",) if paired_cerium else ()


def scoped_oxide_disclosure(entries, survey, project=None, inputs=None, *, mre_details=()):
    """Distinguish an assemblage or combined grade from individually disclosed oxides."""
    scopes = entries.get("mre_scope", ())
    if len(scopes) != 1 or any(items for key, items in entries.items() if key.startswith("el_")):
        return None
    scope, = scopes
    evidence = scope["evidence"]
    meta = evidence.get("metadata", {})
    native = (meta.get("projection"), meta.get("measurement_rule")) == (
        "bound-resource-statement-context-v1", "census-display-original-facts-v1",
    )
    records = _header_review_records(project, inputs, scope) if project and inputs else ()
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
    if measurement and normalize_table_label(lines[end - 1]) != normalize_table_label(measurement["evidence"]["quote"]):
        return None
    if measurement and reviewed.get("measurement_entry_locator"):
        match = original_resource_quote(document, page, measurement["evidence"]["quote"])
        if not match or match.locator != f"PDF page {page}, line {end}":
            return None
    if reviewed:
        if not (panel := _reviewed_header_panel(reviewed, lines, page, end)):
            return None
        caption, quote, first_header, last_header, pending = panel
        proof = _disclosure_proof(scope, evidence, meta, caption, quote, first_header, last_header, end, reviewed=True)
        if pending:
            proof["pending_oxide_fields"] = pending
        return proof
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
    if len(fields) != 15 or any(
        item["status"] != "NOT_REPORTED" or item["status_reason"] != "SOURCE_NOT_DISCLOSED"
        for item in fields.values()
    ):
        return None
    return f"0/{len(fields)}", {**review, "metadata": {"role": "REVIEWED_INDIVIDUAL_OXIDE_COUNT",
                                                    "reviewed_fields": sorted(fields)}}, {
        "scope": review["scope"], "statement_id": review["statement_id"],
        "temporal_decision_id": review["temporal_decision_id"],
    }
