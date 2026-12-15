"""Verify date bounds for scoped first editions and publisher restatements."""

from datetime import date
from hashlib import sha256
import re
import unicodedata

from .census_display_evidence import display_temporal, source_anchor
from .census_display_oxide_geometry import read_footer_estimate_panel
from .census_resource_quantity_lanes import read_ore_mass_partition, unique_match
from .census_scoped_restatements import SCHEMA, bound_asx_estimate, bound_scope_statement_id, verified_asx_reaffirmation
from .contracts import canonical_json
from .development import publication_calendar_date
from .derivation_math import converted_reported_interval
from .documents import DocumentError
from .normalization import exact_unit_exponent, reported_interval
from .observations import NUMBER
from .resource_statement_qualifiers import bind_statement_qualifiers, reported_cutoff_values, reviewed_resource_effective_date
from .resource_statement_text import original_resource_quote
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span
from .table_geometry import open_table_geometry, same_word_lane


_LINE = re.compile(r"PDF page \d+, lines? (\d+)(?:-(\d+))?(?:, columns \d+-\d+)?")
_INITIAL_RELEASE = re.compile(r"\bAn Initial Mineral Resource estimate was released by .+? on (\d{1,2} [A-Za-z]+ \d{4}), and this has not varied\b", re.I)
_NOT_ESTIMATE_DATE = {"For personal use only"}
_UNITS = {"tonnes": "t", "ppm": "ppm", "kg": "kg"}
_FORMULA_SPACING = re.compile(r"\b([A-Z][a-z]?)\s*(\d+)\s*O\s*(\d+)\b")
_CLASSIFICATION = re.compile(r"^(Measured|Indicated|Inferred|Totals?)\s+\d", re.I)
_FIRST_INCLUSION = re.compile(r"\binclud(?:es|ed) the (.+?) deposit for the first time\b", re.I)
_EFFECTIVE_DATE_LABEL = re.compile(r"\b(?:effective date|date of (?:the )?(?:mineral )?resource estimate)\b", re.I)
_PANEL_VALUE = re.compile(rf"(?:{NUMBER}|[-–]+)")
_THM_CUTOFF = re.compile(rf"cut[ -]?off grade of ({NUMBER})% total heavy mineral recoverable in the range "
                         r"(\d+)[-–](\d+) microns", re.I)
_THM_PARTITION = re.compile(r"Particle classification % within -(\d+)\+(\d+) µm (?:THM|total heavy minerals)\b", re.I)
_REPORTED_ESTIMATE = re.compile(r"\bMineral Resource announced to ASX on (\d{1,2} [A-Za-z]+ \d{4})\. "
                                r"There was no change to the Project[’']s resource estimate during the quarter\.", re.I)
_APPLIED_OUTLINE_CUTOFF = re.compile(
    r'\bcut-off\s+[“"](?P<model>[^”"]+)[”"]\s+of (?P<literal>.+?/\s*tonnes?) '
    r'was used as a boundary between mineralised and non-\s*mineralised .+?alluvium\.', re.I,
)
ORE_PARTITION_SUM = {
    "id": "census-display-measured-indicated-ore-mass-v1",
    "expression": "Measured (Mt) + Indicated (Mt)",
    "unit": "Mt",
    "precision": "sum the bounds of the two printed masses and verify all classes against the printed total",
}


def _witness(document, spec):
    return original_resource_quote(document, spec["page"], spec["quote"])


def _proof(witness):
    return {"page": witness.page, "quote": witness.text, "locator": witness.locator}


def _adjacent_declaration(document, caption, declaration, max_gap):
    heading = _LINE.fullmatch(caption.locator)
    claim = _LINE.fullmatch(declaration.locator) if declaration else None
    if not claim or not heading or declaration.page != caption.page:
        return False
    begin, end = int(claim[2] or claim[1]), int(heading[1])
    lines = document.locate(caption.page).text.splitlines()
    return 0 < end - begin <= max_gap and not any(is_numbered_table_caption(line) for line in lines[begin:end - 1])


def _first_edition(document, caption, declaration, table):
    row = original_resource_quote(document, caption.page, table["total_row"])
    if not row or not _adjacent_declaration(document, caption, declaration, max_gap=4):
        return None
    lines = tuple(document.locate(caption.page).text.splitlines())
    heading = int(_LINE.fullmatch(caption.locator)[1])
    ordinal = int(_LINE.fullmatch(row.locator)[1])
    if heading >= ordinal or any(is_numbered_table_caption(line) for line in lines[heading:ordinal - 1]):
        return None
    roles = bind_statement_qualifiers(document, (original_line_span(lines, heading, caption.page),), physical_page=caption.page,
                                     row_line=ordinal, row_text=lines[ordinal - 1])["roles"]
    return _proof(row) if roles["ESTIMATE_EFFECTIVE_DATE"]["status"] == "UNBOUND" else None


def _footer_body(document, caption, spec):
    end = int(_LINE.fullmatch(caption.locator)[1])
    start = spec["first_line"]
    lines = tuple(document.locate(caption.page).text.splitlines())
    if not 0 < start < end:
        return ()
    body = [" ".join(line.split()) for line in lines[start - 1:end - 1] if line.strip() and line.strip() not in _NOT_ESTIMATE_DATE]
    if not body or any(is_numbered_table_caption(line) or reviewed_resource_effective_date(line) for line in body):
        return ()
    return tuple(body)


def _matching_footer_estimate(survey, edition, document, caption, table, later, later_caption, other_table):
    body = _footer_body(document, caption, table)
    if not body or caption.text != later_caption.text or body != _footer_body(later, later_caption, other_table):
        return None
    with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as reader:
        line = int(_LINE.fullmatch(caption.locator)[1])
        heading = original_line_span(tuple(document.locate(caption.page).text.splitlines()), line, caption.page)
        panel = read_footer_estimate_panel(reader, heading)
    if not panel:
        return None
    _, row, (cutoff, words), _ = panel
    return {"printed_window": body, "total_row": " ".join(word.text for word in row), "cutoff": cutoff,
            "printed_cutoff": [{"text": word.text, "bbox": word.bbox} for word in words]}


def _lines_matching(lines, words):
    return [i for i, line in enumerate(lines) if " ".join(word.text for word in line).casefold() == words.casefold()]


def read_scoped_indicated_total(reader, document, caption, spec):
    """Bind the total Indicated row within its original unit and material rails."""
    page = caption.page
    lines = reader.word_lines(page)
    units = _lines_matching(lines, spec["unit_labels"])
    rows = _lines_matching(lines, "TOTAL INDICATED")
    if len(units) != 1 or len(rows) != 1 or units[0] < 4 or not 0 < rows[0] - units[0] <= 12 or rows[0] + 1 >= len(lines):
        return None
    unit_words, (category, *values) = lines[units[0]], lines[rows[0] + 1]
    if category.text.casefold() != "resources" or len(values) != len(unit_words) or len(values) != 6:
        return None
    header_words = [word for line in lines[units[0] - 4:units[0]] for word in line]
    for column, unit, value in zip(("mass", "treo", "treo", "xenotime", "monazite", "zircon"), unit_words, values):
        if ([rail for rail in unit_words if same_word_lane(value, rail)] != [unit]
                or not any(word.text.casefold().rstrip("*") == column and same_word_lane(word, unit) for word in header_words)):
            return None
    raw = tuple(word.text for word in values)
    native = original_resource_quote(document, page, "TOTAL INDICATED RESOURCES " + " ".join(raw))
    if not native:
        return None
    # Only the printed units change between the original and the scoped restatement.
    units = tuple(_UNITS[word.text.casefold()] for word in unit_words)
    canonical = tuple(
        reported_interval(value)[0].scaleb(exact_unit_exponent(unit, expected))
        for value, unit, expected in zip(raw, units, ("t", "ppm", "kg", "kg", "kg", "kg"))
    )
    return canonical, {**_proof(native), "native_units": units, "native_values": raw,
                       "normalized_values": [format(value, "f") for value in canonical]}


def _matched_indicated(survey, edition, document, caption, original_table, later, later_edition, later_caption, later_table, scope):
    results = []
    for source, pdf, title, table in ((edition, document, caption, original_table), (later_edition, later, later_caption, later_table)):
        with open_table_geometry(survey.cas.read(source["sha256"]), "pymupdf") as reader:
            result = read_scoped_indicated_total(reader, pdf, title, table)
        if not result:
            return None
        results.append(result)
    before, after = results
    if before[0] != after[0] or not any((a["text"], a["locator"]) == (after[1]["quote"], after[1]["locator"])
                                        for a in scope["evidence"]["metadata"].get("scope_anchors", ())):
        return None
    return before[1], after[1]


def _indicated_reaffirmation(survey, pin, origin, document, caption, primary, current, later, later_caption, scope):
    witness = _witness(later, pin["citation"])
    linkage = _witness(later, pin["linkage"])
    earlier_day = _INITIAL_RELEASE.search(witness.text) if witness else None
    if (not earlier_day or publication_calendar_date(earlier_day[1]) != primary.publication_date
            or not _adjacent_declaration(later, later_caption, linkage, max_gap=4)):
        return None
    if not (matched := _matched_indicated(survey, origin, document, caption, pin["original"]["table"], later, current,
                                          later_caption, pin["report_table"], scope)):
        return None
    decision = verified_asx_reaffirmation(survey, current, primary, primary.cutoff)
    return (witness, decision, matched) if decision.status == "ELIGIBLE" else None


def read_outline_cutoff(document, spec):
    """Read a reported monetary outline threshold with an explicit application witness."""
    witness = _witness(document, spec)
    if not witness or witness.locator != spec["locator"]:
        return None
    flattened = unicodedata.normalize("NFKC", witness.text)
    if match := _APPLIED_OUTLINE_CUTOFF.search(flattened):
        thresholds = reported_cutoff_values(f"cut-off of {match['literal']}")
        if len(thresholds) == 1 and thresholds[0]["kind"] == "ECONOMIC":
            return thresholds[0], {**_proof(witness), "economic_model_label": match["model"],
                                   "raw_threshold": match["literal"], "application": "MINERALISED_ALLUVIUM_OUTLINE"}
    return None


def _indicated_display_facts(scope, current, document, pin, proof, statement_date):
    metadata = proof["metadata"]
    original = metadata["original_resource_release"]
    if scope["evidence"]["metadata"].get("material") != "WHOLE_ORE" or not scope["statement_id"]:
        return
    if (bound := read_outline_cutoff(document, pin)) is None:
        return
    cutoff, witness = bound
    row = metadata["scoped_total"]
    proof = source_anchor(current, **{k: row[k] for k in ("page", "quote", "locator")}, rule=SCHEMA,
                          temporal_decision_id=metadata["temporal_decision_id"], published_at=proof["published_at"],
                          display_only=True, cutoff=cutoff, original_cutoff={**witness, "sha256": original["sha256"]},
                          table_caption=metadata["table_caption"], table_reference=metadata["table_reference"],
                          scoped_total=row, original_resource_release=original, parent_scope=scope["evidence"])
    context = {"category": "INDICATED_ONLY", "material": "WHOLE_ORE", "scope": scope["scope"],
               "statement_id": scope["statement_id"], "statement_date": statement_date, "date_basis": "PUBLICATION_UPPER_BOUND"}
    cutoff_proof = {**original, **{k: witness[k] for k in ("page", "quote", "locator")},
                    "metadata": {**proof["metadata"], "economic_model_label": witness["economic_model_label"],
                                 "table_reference": {**metadata["table_reference"], "url": proof["url"]},
                                 "temporal_decision_id": original["metadata"]["temporal_decision_id"]}}
    yield "mre_cutoff", f"{cutoff['amount']} {cutoff['unit']}", cutoff_proof, context
    measures = (("mi_ore_mt", "Mt", "ORE"), ("mi_treo_grade", "ppm", "TREO"), ("mi_treo_kt", "kt", "TREO"))
    for (field, unit, basis), literal, printed_unit in zip(measures, row["native_values"][:3], row["native_units"][:3], strict=True):
        value, low, high = converted_reported_interval(literal, printed_unit, unit, None)
        yield field, format(value, "f"), proof, {**context, "basis": basis, "raw_value": literal,
            "unit": unit, "raw_unit": printed_unit, "native_precision": (format(low, "f"), format(high, "f"))}


def read_classified_restatement(document, caption, spec):
    """Read a contiguous resource table and notes without changing the printed numerical tokens."""
    page = caption.page
    first = int(_LINE.fullmatch(caption.locator)[1])
    last = spec["last_row_line"]
    end = spec["last_note_line"]
    lines = tuple(document.locate(page).text.splitlines())
    if not is_numbered_table_caption(caption.text) or not first < last < end <= len(lines):
        return None
    text = tuple(" ".join(line.split()) for line in lines[first:end])
    if any(is_numbered_table_caption(line) or reviewed_resource_effective_date(line) or _EFFECTIVE_DATE_LABEL.search(line)
           for line in text):
        return None
    rows = tuple({"locator": f"PDF page {page}, line {i}", "quote": line}
                 for i, line in enumerate(text, first + 1) if _CLASSIFICATION.match(line) and i <= last)
    roles = bind_statement_qualifiers(document, (original_line_span(lines, first, page),), physical_page=page,
                                     row_line=last, row_text=lines[last - 1])["roles"]
    if not rows or roles["ESTIMATE_EFFECTIVE_DATE"]["status"] != "UNBOUND":
        return None
    return (caption.text, *(_FORMULA_SPACING.sub(r"\1\2O\3", line) for line in text if line)), rows


def _report_restatement(survey, pin, document, caption, primary, current, later, later_caption):
    original_table, report_table = pin["original"]["table"], pin["report_table"]
    before = read_classified_restatement(document, caption, original_table)
    after = read_classified_restatement(later, later_caption, report_table)
    earlier_model = _witness(document, pin["original"]["model"])
    later_model = _witness(later, pin["restatement_model"])
    if not before or not after or before[0] != after[0] or not earlier_model or not later_model:
        return None
    mentions = [_FIRST_INCLUSION.search(item.text) for item in (earlier_model, later_model)]
    if (not all(mentions) or mentions[0][1].casefold() != mentions[1][1].casefold()
            or not _adjacent_declaration(later, later_caption, later_model, max_gap=6)):
        return None
    table_number = re.match(r"Table (\d+)\b", later_caption.text, re.I)
    if not table_number or not re.search(rf"\bsee Table {table_number[1]}\b", later_model.text, re.I):
        return None
    decision = verified_asx_reaffirmation(survey, current, primary, primary.cutoff)
    if decision.status != "ELIGIBLE" or decision.publication_date <= primary.publication_date:
        return None
    return earlier_model, later_model, decision, before[1], after[1]


def read_reordered_panel(document, table):
    """Match classified rows by the printed column rails, preserving report precision."""
    page = table["page"]
    lines = tuple(document.locate(page).text.splitlines())
    basis = _THM_PARTITION.search(" ".join(lines[table["basis_line"] - 1].split()))
    if not basis:
        return None
    rails = {}
    for name, (line, label) in table["columns"].items():
        matches = [span for span in layout_line_spans(lines[line - 1], page, line, disjoint=True) if span.text == label]
        if len(matches) != 1:
            return None
        rails[name], = matches
    first, last = table["row_lines"][0], table["row_lines"][-1]
    if not max(rail.line for rail in rails.values()) < first < last <= len(lines):
        return None
    panel = lines[first - 1:last]
    if any(is_numbered_table_caption(line) or reviewed_resource_effective_date(line) or _EFFECTIVE_DATE_LABEL.search(line)
           for line in panel):
        return None
    signature, evidence = [], []
    previous = max(rail.line for rail in rails.values())
    for index, (group, line) in enumerate(table["group_lines"], 1):
        last_in_group = table["row_lines"][4 * index - 1]
        if not previous < line < last_in_group or not any(
                span.text == group for span in layout_line_spans(lines[line - 1], page, line, disjoint=True)):
            return None
        previous = last_in_group
    for line, label in zip(table["row_lines"], table["row_labels"], strict=True):
        cells = layout_line_spans(lines[line - 1], page, line, disjoint=True)
        prefix, values = cells[:-len(rails)], cells[-len(rails):]
        if tuple(span.text for span in prefix) != tuple(label) or len(values) != len(rails):
            return None
        readings = []
        for name, rail in sorted(rails.items()):
            matches = [span for span in values if column_spans_overlap(rail, span)]
            if len(matches) != 1 or not _PANEL_VALUE.fullmatch(matches[0].text):
                return None
            value, = matches
            readings.append((name, None if value.text[0] in "-–" else value.text, value.start_column))
        if len({column for _, _, column in readings}) != len(values):
            return None
        signature.append(tuple((name, value) for name, value, _ in readings))
        evidence.append({"quote": " ".join(lines[line - 1].split()), "locator": f"PDF page {page}, line {line}"})
    return (basis.groups(), tuple(group for group, _ in table["group_lines"]), tuple(signature)), evidence


def _column_passage(document, spec):
    page, (start, end), column = (spec[key] for key in ("page", "lines", "column"))
    raw = document.locate(page).text.splitlines()
    fragments = [[span for span in layout_line_spans(raw[line - 1], page, line, disjoint=True) if span.start_column == column]
                 for line in range(start, end + 1)]
    if any(len(parts) != 1 for parts in fragments):
        return None
    quote = " ".join(parts[0].text for parts in fragments)
    return {"page": page, "quote": quote, "locator": f"PDF page {page}, lines {start}-{end}, column {column}"}


def _reordered_reaffirmation(survey, pin, origin, document, primary, current, later, later_caption):
    before = read_reordered_panel(document, pin["original"]["table"])
    after = read_reordered_panel(later, pin["report_table"])
    earlier_cutoff = _witness(document, pin["original"]["cutoff_quote"])
    later_cutoff = _column_passage(later, pin["report_cutoff"])
    citation = _column_passage(later, pin["panel_citation"])
    if not before or not after or before[0] != after[0] or not earlier_cutoff or not later_cutoff or not citation:
        return None
    old_cut = _THM_CUTOFF.search(earlier_cutoff.text)
    new_cut = _THM_CUTOFF.search(later_cutoff["quote"])
    cited_day = _REPORTED_ESTIMATE.search(citation["quote"])
    if (not old_cut or not new_cut or old_cut.groups() != new_cut.groups() or not cited_day
            or publication_calendar_date(cited_day[1]) != primary.publication_date
            or not re.search(rf"\b{re.escape(pin['subject'])}\b", citation["quote"], re.I)
            or citation["page"] >= later_caption.page):
        return None
    decision = verified_asx_reaffirmation(survey, current, primary, primary.cutoff)
    if decision.status != "ELIGIBLE" or decision.publication_date <= primary.publication_date:
        return None
    origin["metadata"].update(classified_panel=before[1], cutoff_reference=_proof(earlier_cutoff))
    return source_anchor(current, **citation, published_at=decision.publication_date, rule=SCHEMA,
                         table_caption=later_caption.text, table_reference=_proof(later_caption), classified_panel=after[1],
                         cutoff_reference=later_cutoff, temporal_decision_id=decision.decision_id,
                         temporal_decision=decision.to_dict(), original_temporal_decision=primary.to_dict(),
                         original_resource_release=origin)


def _edition_facts(survey, pin, project, scope, current, validity, entries):
    if not (bound := bound_asx_estimate(survey, pin["original"], project, validity, subject=pin["subject"])):
        return
    origin, document, declaration, primary = bound
    later = survey.document(current["sha256"])
    if not later:
        return
    caption = _witness(document, pin["original"]["table"])
    later_caption = _witness(later, pin["report_table"])
    evidence = scope["evidence"]
    if (not caption or not later_caption or later_caption.text != evidence["quote"]
            or later_caption.locator != evidence["locator"].split(", columns", 1)[0]):
        return
    if any(reviewed_resource_effective_date(title.text) for title in (caption, later_caption)):
        return
    day = primary.publication_date
    statement_id = scope.get("statement_id")
    proof = source_anchor(origin, **_proof(caption), published_at=day, intake_sha256=origin["receipt_sha256"],
                          rule=SCHEMA, declaration=_proof(declaration), temporal_decision_id=primary.decision_id,
                          temporal_decision=primary.to_dict())
    if origin["sha256"] == current["sha256"]:
        detail = _first_edition(document, caption, declaration, pin["original"]["table"])
        if not detail:
            return
        proof["metadata"]["total_row"] = detail
    elif "panel_citation" in pin:
        proof = _reordered_reaffirmation(survey, pin, proof, document, primary, current, later, later_caption)
        if not proof:
            return
    elif "restatement_model" in pin:
        result = _report_restatement(survey, pin, document, caption, primary, current, later, later_caption)
        if not result:
            return
        original_model, later_model, decision, before, after = result
        statement_id = bound_scope_statement_id(entries, scope, after, evidence, validity)
        proof["metadata"].update(classified_panel=list(before), resource_model=_proof(original_model))
        proof = source_anchor(current, **_proof(later_model), published_at=decision.publication_date, rule=SCHEMA,
                              table_caption=later_caption.text, table_reference=_proof(later_caption), classified_panel=list(after),
                              temporal_decision_id=decision.decision_id, temporal_decision=decision.to_dict(),
                              original_temporal_decision=primary.to_dict(), original_resource_release=proof)
    elif "citation" in pin:
        result = _indicated_reaffirmation(survey, pin, origin, document, caption, primary, current, later, later_caption, scope)
        if not result:
            return
        citation, decision, (before, after) = result
        proof["metadata"]["scoped_total"] = before
        proof = source_anchor(current, **_proof(citation), published_at=decision.publication_date, rule=SCHEMA,
                              table_caption=later_caption.text, table_reference=_proof(later_caption), scoped_total=after,
                              temporal_decision_id=decision.decision_id, temporal_decision=decision.to_dict(),
                              original_temporal_decision=primary.to_dict(), original_resource_release=proof)
        if outline := pin.get("applied_outline_cutoff"):
            yield from _indicated_display_facts(scope, current, document, outline, proof, day)
    else:
        detail = _matching_footer_estimate(survey, origin, document, caption, pin["original"]["table"],
                                           later, later_caption, pin["report_table"])
        if not detail or not _witness(later, {"page": declaration.page, "quote": declaration.text}):
            return
        proof["metadata"].update(detail, matching_rendition=source_anchor(current, **_proof(later_caption),
                                                                        temporal_decision_id=validity.decision_id))
        cutoff = detail["cutoff"]
        yield "mre_cutoff", f"{cutoff['amount']} {cutoff['unit']} {cutoff['analyte']}", proof, {
            "scope": scope["scope"], "statement_id": scope["statement_id"],
        }
    if not statement_id:
        return
    yield "mre_date", f"≤ {day}", proof, {
        "scope": scope["scope"], "statement_id": statement_id, "statement_date": day,
        "date_basis": "PUBLICATION_UPPER_BOUND", "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"},
    }


def reviewed_estimate_edition_facts(inputs, project, entries, scoped, survey, qualified):
    """Add publication context only to a case with an already bound Census estimate."""
    profile = inputs.get("census_referenced_estimate_publications_v1", {})
    scopes = entries.get("mre_scope", ())
    if entries.get("mre_date") or len(scopes) != 1 or profile.get("schema") != SCHEMA:
        return
    scope, = scopes
    source = scope["evidence"]
    pins = [pin for pin in profile.get("scoped_editions", ()) if (pin["project_id"], pin["report_sha256"])
            == (project.project_id, source.get("sha256"))]
    if (len(pins) != 1 or (not scope.get("statement_id") and "restatement_model" not in pins[0])
            or not (current := scoped.get(source["sha256"]))):
        return
    validity = display_temporal(qualified, current)
    if not validity or validity.status != "ELIGIBLE" or validity.decision_id != source["metadata"].get("temporal_decision_id"):
        return
    try:
        yield from (item for item in _edition_facts(survey, pins[0], project, scope, current, validity, entries) if not entries.get(item[0]))
    except (OSError, ValueError):
        return


def _partition_edition(survey, source, caption, panel, cutoff):
    decision = source["metadata"]["temporal_decision"]
    if (decision["source_sha256"], decision["cutoff"], decision["status"], decision["decision_id"]) != (
            source["sha256"], cutoff, "ELIGIBLE", source["metadata"]["temporal_decision_id"]):
        raise ValueError("Expected a temporally eligible exact edition")
    pdf = survey.document(source["sha256"])
    if not pdf or not (anchor := _witness(pdf, caption)) or _proof(anchor) != caption:
        raise ValueError("Missing the exact resource table caption")
    rows, headers = read_ore_mass_partition(pdf, caption, panel)
    line = panel["cutoff_line"]
    raw = pdf.locate(anchor.page, line=line).text
    cutoffs = reported_cutoff_values(raw)
    if len(cutoffs) != 1 or cutoffs[0]["kind"] != "ECONOMIC":
        raise ValueError("The mass partition requires its own applied economic cutoff")
    return {"rows": rows, "headers": headers, "cutoff": cutoffs[0],
            "cutoff_reference": {"page": anchor.page, "quote": " ".join(raw.split()),
                                 "locator": f"PDF page {anchor.page}, line {line}"}}


def _replayed_partition(date, pin, survey, cutoff):
    source = date["evidence"]
    meta = source["metadata"]
    origin = meta["original_resource_release"]
    if (origin["sha256"] != pin["original"]["source_sha256"]
            or meta["temporal_decision"].get("historical_bound_origin_decision_id")
            != origin["metadata"]["temporal_decision_id"]):
        raise ValueError("The publisher restatement must identify the qualified first edition")
    before = _partition_edition(survey, origin, {k: origin[k] for k in ("page", "quote", "locator")},
                                pin["ore_mass_partition"]["original"], cutoff)
    after = _partition_edition(survey, source, meta["table_reference"], pin["ore_mass_partition"]["restatement"], cutoff)
    if (before["cutoff"] != after["cutoff"]
            or {k: v["text"] for k, v in before["rows"].items()} != {k: v["text"] for k, v in after["rows"].items()}):
        raise ValueError("Original and restated class masses and cutoff must agree")
    classes = ("Measured", "Indicated")
    inputs = [before["rows"][label] for label in classes]
    value, low, high = (format(sum(bounds), "f") for bounds in zip(*(reported_interval(row["text"]) for row in inputs), strict=True))
    operands = [{"chemical_basis": label, "value": row["text"], "unit": "Mt",
                 "evidence": {"sha256": origin["sha256"], "url": origin["url"], "page": origin["page"],
                              "quote": row["text"], "locator": row["locator"]}}
                for label, row in zip(classes, inputs, strict=True)]
    details = {"display_formula": ORE_PARTITION_SUM, "formula": ORE_PARTITION_SUM["expression"],
               "formula_sha256": sha256(canonical_json(ORE_PARTITION_SUM).encode()).hexdigest(),
               "operands": operands, "original_partition": before, "matching_partition": after,
               "cutoff": after["cutoff"], "rounding_interval": [low, high], "display_only": True}
    proof = {**source, "metadata": {**meta, **details}}
    fields = {"unit": "Mt", "basis": "ORE", "material": "WHOLE_ORE", "category": "MEASURED_INDICATED_TOTAL",
              "scope": date["scope"], "statement_id": date["statement_id"], "statement_date": date["statement_date"],
              "date_basis": date["date_basis"], "native_precision": (low, high), "badges": ["CALCULATED"]}
    return "mi_ore_mt", value, proof, fields


def reviewed_partition_mass(entries, inputs, project, survey, cutoff):
    """Project M&I mass from a balanced partition in an already matched issuer estimate."""
    if not cutoff or entries.get("mi_ore_mt"):
        return None
    profile = inputs.get("census_referenced_estimate_publications_v1", {})
    if profile.get("schema") != SCHEMA:
        return None
    pin = unique_match(item for item in profile.get("scoped_editions", ())
                       if item["project_id"] == project.project_id and item.get("ore_mass_partition"))
    if not pin:
        return None
    date = unique_match(item for item in entries.get("mre_date", ()) if item["date_basis"] == "PUBLICATION_UPPER_BOUND"
                        and item["statement_id"] and item["statement_date"] <= cutoff
                        and item["evidence"].get("sha256") == pin["report_sha256"])
    if not date:
        return None
    try:
        return _replayed_partition(date, pin, survey, cutoff)
    except (DocumentError, KeyError, OSError, ValueError):
        return None


def edition_dates_valid(x):
    """Upper-bound dates cannot replace or contradict an explicit effective date."""
    if not x.get("project") or not x.get("sha256") or x.get("eligible") is not True or not x.get("published"):
        return False
    for field in ("published", "effective", "approved_upper_bound"):
        value = x.get(field)
        if value is not None:
            try:
                if date.fromisoformat(value).isoformat() != value:
                    return False
            except (TypeError, ValueError):
                return False
    bound = x.get("approved_upper_bound")
    return bound is None or (not x.get("effective") and bound == x["published"])


def edition_relation(original, report, *, direct_reference=False):
    """Classify the evidence for a pair, never grant permission to transplant a value.

    effective is the date of the underlying estimate, not the issue date of an
    unchanged restatement. An upper bound is supplied only by a C-30 decision.
    """
    if not all(edition_dates_valid(x) for x in (original, report)):
        return "insufficient"
    if original["project"] != report["project"] or original["sha256"] == report["sha256"]:
        return "unrelated"
    if original["published"] >= report["published"] or not original.get("primary"):
        return "insufficient"
    if not original.get("scope") or not report.get("scope"):
        return "insufficient"
    if original["scope"] != report["scope"]:
        return "different scope"
    day = original.get("effective") or original.get("approved_upper_bound")
    if not day or day > original["published"]:
        return "insufficient"
    later = report.get("effective")
    if later and later != day:
        if day < later <= report["published"] and report.get("primary"):
            return "update"
        return "conflict" if direct_reference and original.get("effective") else "insufficient"
    keys = ("class_partition", "cutoff", "material", "chemistry", "denominator", "values")
    if any(not x.get(k) for x in (original, report) for k in keys):
        return "insufficient"
    if any(original[k] != report[k] for k in keys[:-1]):
        return "incompatible basis"
    if not direct_reference:
        return "insufficient"
    return "restatement" if original["values"] == report["values"] else "conflict"


def matches_edition_passage(survey, anchor):
    """Verify a pinned single-column citation without mixing neighbouring columns."""
    h, page = anchor["sha256"], anchor["page"]
    match = re.fullmatch(r"PDF page (\d+), lines (\d+)-(\d+), column (\d+)", anchor["locator"])
    if not match:
        return bool(survey.witness(h, page, anchor["quote"]))
    document = survey.document(h)
    number, start, end, column = map(int, match.groups())
    if (not document or number != page or not 1 <= page <= len(document.pages)
            or not 1 <= start <= end <= len(document.pages[page-1].splitlines())):
        return False
    observed = _column_passage(document, dict(page=page, lines=(start,end), column=column))
    return bool(observed and observed["quote"] == anchor["quote"])
