"""Rebind reviewed resource-table quantities to their original printed columns."""

from collections import defaultdict
from itertools import chain
import re

from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_basis import HEAVY_MINERAL_MASS_FRACTION, heavy_mineral_conversion, original_basis_witness
from .resource_statement_text import flatten_report_text, original_resource_quote, registered_resource_scope
from .resource_table_binding import (
    candidate_header_role, candidate_header_unit, column_spans_overlap, layout_line_spans, original_line_span,
    reviewed_table_rows,
)

SCHEMA = "resource-display-layout-v1"
_CORE_MASS = frozenset({"ore_mt", "contained_treo_kt"})
_RESOURCE = re.compile(r"\b(?:mineral resources?|JORC(?:-compliant)? resources?|resource estimates?|MRE)\b", re.I)
_EXCLUDED = re.compile(r"\b(?:ore reserves?|exploration target)\b", re.I)
_RESOURCE_WORDS = re.compile(r"[^a-z0-9]+")
_PAIR = re.compile(rf"(?P<ore>{NUMBER})\s*(?P<ore_unit>Mt|million tonnes)\s*(?:@|at)\s*"
                   rf"(?P<grade>{NUMBER})\s*(?P<unit>ppm|%)\s*(?:TREO\b|Total Rare Earth Oxides?\s*\(TREO\))"
                   r"(?!\s*(?:[+−-]|excluding|including))", re.I)
_ALLOWED_UNITS = frozenset({"t", "kt", "Mt", "%", "ppm", "kg"})
_TABLE_NOTE = re.compile(r"\b(Tonnes|Tonnage|Mt|kt|ppm)(?:[1-9]|\([1-9]\))(?=\s|$)", re.I)
_MATERIAL_HEADER = re.compile(r"^(?:in[ -]?situ\s+)?(?:resource|material)(?:\s+tonnes?)?\s*(?:\(?(?:Mt|kt|t)\)?)$", re.I)
_LAYOUT_LINE = re.compile(r"PDF page \d+, line (\d+)(?:, columns \d+-\d+)?$")
_TABLE_HEADING = re.compile(r"^\s*(?:Table|Figure)\s+[\d.]+\b", re.I)
_RESOURCE_CLASSES = {"measured", "indicated", "inferred", "measured and indicated", "measured + indicated"}
_SUBTOTAL = re.compile(r"sub[- ]?total", re.I)
_HM_TOTAL_MATERIAL = re.compile(
    r"^(?:Total )?(?:HM|THM|heavy minerals?)\b[^.]{0,120}\b(?:is|are) reported "
    r"as a percentage of (?:the )?total (?:material|ore)\.$", re.I,
)


def _fold(text):
    spaced = re.sub(r"(?<=[a-z])(?=[0-9])", " ", text.casefold())
    return f" {_RESOURCE_WORDS.sub(' ', spaced).strip()} "


def _anchor(span):
    return {
        "physical_page": span.physical_page,
        "locator": f"PDF page {span.physical_page}, line {span.line}, columns {span.start_column}-{span.end_column}",
        "text": span.text,
    }


def _quote(pdf, page, text):
    quote = original_resource_quote(pdf, page, text)
    if quote is None:
        raise ValueError("Reviewed display quote must replay uniquely in the frozen PDF")
    return {"physical_page": page, "locator": quote.locator, "text": quote.text}


def reviewed_resource_scope(pdf, case, project):
    """Rebind native resource captions and their named scope to the registered Project."""
    anchors = tuple(_quote(pdf, case["page"], quote) for quote in case["scope_quotes"])
    label = " ".join(anchor["text"] for anchor in anchors)
    if _EXCLUDED.search(label) or not _RESOURCE.search(label):
        raise ValueError("Reviewed display scope must identify a Mineral Resource statement")
    named = registered_resource_scope({"caption_anchors": anchors}, project)
    title, _, suffix = project.name.partition(" — ")
    scope_title = suffix if suffix.endswith("resource scope") else project.name
    alias = _fold(case["scope_name"])
    numbered = re.fullmatch(r"([a-z]+)s (\d+) and (\d+) resource scope", suffix.casefold())
    members = tuple(f" {numbered[1]} {index} " for index in numbered.groups()[1:]) if numbered else ()
    exact_alias = alias in _fold(scope_title) and alias in _fold(label) and len(alias.strip()) >= 3
    numbered_scope = members and alias in _fold(title) and alias in _fold(label) and all(
        any(_fold(anchor["text"]).startswith(member) for anchor in anchors) for member in members
    )
    if named is None and not (exact_alias or numbered_scope):
        raise ValueError("Reviewed display scope must match the registered Project")
    return anchors


def _inside(span, rail):
    start, end = rail
    return start <= span.start_column and span.end_column <= end


def _one(spans, message):
    if len(spans) != 1:
        raise ValueError(message)
    return spans[0]


def _witness(lines, page, line, text, rail):
    if type(line) is not int or not 1 <= line <= len(lines):
        raise ValueError("Reviewed display header lies outside the frozen PDF page")
    return _one([part for part in layout_line_spans(lines[line - 1], page, line, disjoint=True)
                 if _inside(part, rail) and part.text == text],
                "Reviewed display header or unit does not match its original column")


def _declared_role(header, unit, column):
    role = candidate_header_role(header, unit)
    if role is None and unit in {"Mt", "kt", "t"} and _MATERIAL_HEADER.fullmatch(header):
        role = "ore_mt", None
    if column["use"] == "ANNEX":
        return "other_reported_quantity", None
    if column["use"] != "CORE" or role is None or role[0] not in _CORE_MASS | {"grade"}:
        raise ValueError("Reviewed value does not have the same quantity and basis as the Census column")
    return role


def _column_record(case, column, source, lines, row_spans, scope):
    page = case["page"]
    rail = column["rail"]
    if len(rail) != 2 or not all(type(value) is int for value in rail) or not 0 < rail[0] < rail[1]:
        raise ValueError("Reviewed display requires a valid physical column range")
    headers = tuple(_witness(lines, page, line, text, rail) for line, text in column["headers"])
    if not headers or any(abs(item.line - case["row_line"]) > 55 or item.line == case["row_line"] for item in headers):
        raise ValueError("Reviewed display header is outside its local table")
    value = _one([part for part in row_spans if _inside(part, rail) and re.fullmatch(NUMBER, part.text)],
                 "Reviewed resource row has no unique original numeric token in the specified column")
    header = " ".join(item.text for item in headers)
    normal_header = _TABLE_NOTE.sub(r"\1", header)
    unit_proof = _quote_from_line(page, headers[-1].line, headers[-1].text)
    declared = candidate_header_unit(normal_header) or candidate_header_unit(_TABLE_NOTE.sub(r"\1", headers[-1].text))
    if declared == "t" and re.search(r"\bmillion\b", normal_header, re.I):
        declared = "Mt"
    if "unit_quote" in column:
        unit_proof = _quote_from_lines(lines, page, column["unit_quote"]) if type(column["unit_quote"]) is int else _quote_from_line(page, *_checked_unit_line(lines, column["unit_quote"]))
        declared = candidate_header_unit(unit_proof["text"])
    unit = column.get("unit", declared)
    if unit not in _ALLOWED_UNITS or unit != declared:
        raise ValueError("Reviewed display requires an explicit supported original unit")
    if column["use"] == "CORE" and "unit_quote" in column:
        raise ValueError("Core display units must be printed in their original column")
    role, chemistry = _declared_role(normal_header, unit, column)
    if column["use"] == "CORE" and (case["material"] != "WHOLE_ORE" or "material" in column):
        raise ValueError("A core resource quantity requires the matching whole-ore material basis")
    basis = column.get("material", case["material"])
    row_text = flatten_report_text(lines[case["row_line"] - 1])
    context = {
        "reported_row": row_text, "reported_material_basis": basis, "material_basis": basis,
        "reported_header_locator": " | ".join(_anchor(item)["locator"] for item in headers),
        "reported_scope_locator": " | ".join(item["locator"] for item in scope),
    }
    return _record(case, source, role, chemistry, unit, _anchor(value),
                   _quote_from_line(page, case["row_line"], row_text),
                   {**_anchor(headers[0]), "text": header}, unit_proof, scope, context)


def _record(case, source, role, chemistry, unit, value, row, header, unit_proof, scope, context):
    return {
        "project_id": case["project_id"], "source_sha256": source["sha256"], "source_url": source["url"],
        "source_capture_sha256": source["receipt_sha256"], "source_edition_id": source["edition_id"],
        "temporal_decision_id": source["temporal_decision"]["decision_id"],
        "physical_page": value["physical_page"], "variable": role, "chemical_basis": chemistry, "native_unit": unit,
        "candidate_id": digest([SCHEMA, case["project_id"], source["sha256"], value, role, unit]),
        "value_anchor": value, "row_anchor": row,
        "header_anchor": header, "unit_anchor": unit_proof,
        "caption_anchors": scope, "scope_status": "NAMED_REPORTED_TABLE",
        "display_scope": " ".join(item["text"] for item in scope), "display_context": context,
    }


def _checked_unit_line(lines, witness):
    line, quote = witness
    if type(line) is not int or not 1 <= line <= len(lines) or quote not in flatten_report_text(lines[line - 1]):
        raise ValueError("Reviewed grouped unit differs from the frozen PDF")
    return line, quote


def _quote_from_lines(lines, page, line):
    if type(line) is not int or not 1 <= line <= len(lines) or not lines[line - 1].strip():
        raise ValueError("Reviewed display unit witness lies outside the frozen PDF page")
    return _quote_from_line(page, line, flatten_report_text(lines[line - 1]))


def _quote_from_line(page, line, text):
    return {"physical_page": page, "locator": f"PDF page {page}, line {line}", "text": text}


def _stacked_partitions(lines, page, unit_line, total_line, category_column, width):
    band = [layout_line_spans(raw, page, number, disjoint=True)
            for number, raw in enumerate(lines[unit_line:total_line - 1], unit_line + 1)
            if raw.strip() and raw.strip().casefold() != "for personal use only"]
    if len(band) != 9:
        return None
    for offset, category in enumerate(("measured", "indicated", "inferred")):
        label, values, kind = band[3 * offset:3 * offset + 3]
        if (len(label) != 1 or label[0].text.casefold() != category
                or len(kind) != 1 or kind[0].text.casefold() != "resource"
                or label[0].start_column != category_column or kind[0].start_column != category_column
                or len(values) != width or not all(re.fullmatch(NUMBER, part.text) for part in values)):
            return None
    return band[-3][0], band[-2], band[-1][0]


def reviewed_stacked_inferred_record(document, record):
    """Rebind an original split Inferred Resource row within the reviewed Total table."""
    if (record["variable"] not in {"ore_mt", "grade"} or record["display_context"]["material_basis"] != "WHOLE_ORE"
            or document.source_sha256 != record["source_sha256"]):
        return None
    anchors = [record[name] for name in ("header_anchor", "unit_anchor", "row_anchor")]
    page = record["physical_page"]
    matches = [_LAYOUT_LINE.fullmatch(anchor["locator"]) for anchor in anchors]
    if not all(matches) or any(anchor["physical_page"] != page for anchor in anchors):
        return None
    head, units, end = (int(match[1]) for match in matches)
    lines = document.locate(page).text.splitlines()
    if not 1 <= head <= units < end <= len(lines):
        return None
    spans = layout_line_spans(lines[end - 1], page, end, disjoint=True)
    if len(spans) < 2 or spans[0].text.casefold() != "total":
        return None
    label, *total = spans
    if not all(re.fullmatch(NUMBER, part.text) for part in total):
        return None
    positions = [index for index, part in enumerate(total) if _anchor(part) == record["value_anchor"]]
    if len(positions) != 1 or not (band := _stacked_partitions(lines, page, units, end, label.start_column, len(total))):
        return None
    upper, values, lower = band
    if not all(column_spans_overlap(a, b) for a, b in zip(values, total, strict=True)):
        return None
    quote = original_resource_quote(document, page, " ".join(lines[upper.line - 1:lower.line]))
    if quote is None:
        return None
    value = _anchor(values[positions[0]])
    scope = {"upper": _anchor(upper), "lower": _anchor(lower), "reviewed_total_row": record["row_anchor"]}
    return {**record, "value_anchor": value, "row_anchor": {"physical_page": page, "locator": quote.locator, "text": quote.text},
            "inferred_band": scope}


def _subtotal_mass(rows):
    masses = [tuple(cell for cell in row.cells if cell.variable == "ore_mt" and cell.header and cell.unit_label)
              for row in rows]
    if any(len(cells) != 1 for cells in masses):
        return False
    oxide, fresh, subtotal, total = (cells[0] for cells in masses)
    if any((part.header, part.unit_label, part.unit) != (total.header, total.unit_label, total.unit)
           for part in (oxide, fresh, subtotal)):
        return False
    _, oxide_lo, oxide_hi = reported_interval(oxide.value.text)
    _, fresh_lo, fresh_hi = reported_interval(fresh.value.text)
    _, lo, hi = reported_interval(subtotal.value.text)
    return max(lo, oxide_lo + fresh_lo) <= min(hi, oxide_hi + fresh_hi)


def reviewed_inferred_subtotal_records(document, record, rows):
    """Rebind an explicit Inferred subtotal to the reviewed whole-ore table and cutoff."""
    page, parent = record["physical_page"], record["row_anchor"]
    context = record["display_context"]
    if (record["variable"] != "ore_mt" or document.source_sha256 != record["source_sha256"]
            or context["material_basis"] != "WHOLE_ORE" or not (cutoff := context.get("reported_cutoff"))
            or not (position := _LAYOUT_LINE.fullmatch(parent["locator"]))
            or not (title := _LAYOUT_LINE.fullmatch(context["reported_cutoff_locator"]))):
        return
    start, end = int(title[1]), int(position[1])
    lines = document.locate(page).text.splitlines()
    if not 1 <= start < end <= len(lines) or any(_TABLE_HEADING.match(line) for line in lines[start:end - 1]):
        return
    panel = [row for row in rows if row.physical_page == page and start < row.row_line <= end and any(
        anchor.text == cutoff and anchor.line == start and anchor.physical_page == page
        for anchor in row.cells[0].caption
    )]
    by_line = {row.row_line: row for row in panel}
    if end not in by_line or not any(cell.variable == "ore_mt" and _anchor(cell.value) == record["value_anchor"]
                                    for cell in by_line[end].cells):
        return
    categories = {"oxide", "fresh", "subtotal"}
    witnesses = {}
    for row in panel:
        spans = layout_line_spans(lines[row.row_line - 1], page, row.row_line, disjoint=True)
        if len(spans) < 3 or spans[0].text.casefold() != "inferred":
            continue
        part = spans[1].text.casefold()
        if part not in categories or part in witnesses:
            return
        witnesses[part] = row
    if witnesses.keys() != categories:
        return
    subtotal = witnesses["subtotal"]
    if ({witnesses[k].row_line for k in ("oxide", "fresh")} != {subtotal.row_line - 2, subtotal.row_line - 1}
            or not _subtotal_mass((witnesses["oxide"], witnesses["fresh"], subtotal, by_line[end]))):
        return
    scope = {"reviewed_total_row": parent, "parts": [
        _quote_from_line(page, witnesses[key].row_line, flatten_report_text(lines[witnesses[key].row_line - 1]))
        for key in ("oxide", "fresh", "subtotal")
    ]}
    for cell in subtotal.cells:
        if cell.variable not in _CORE_MASS | {"grade"} or not cell.header or not cell.unit_label:
            continue
        parents = [item for item in by_line[end].cells if (item.variable, item.unit, item.chemical_basis, item.header,
                   item.unit_label) == (cell.variable, cell.unit, cell.chemical_basis, cell.header, cell.unit_label)]
        if len(parents) != 1:
            continue
        yield {**record, "variable": cell.variable, "chemical_basis": cell.chemical_basis, "native_unit": cell.unit,
               "value_anchor": _anchor(cell.value), "header_anchor": _anchor(cell.header),
               "unit_anchor": _anchor(cell.unit_label), "row_anchor": scope["parts"][-1], "subtotal_scope": scope}


def _narrative_records(pdf, case, source, scope, qualifiers):
    statement = _quote(pdf, case["page"], case["pair_quote"])
    pair = _one(list(_PAIR.finditer(statement["text"])),
                "Reviewed narrative must contain exactly one original mineral resource quantity pair")
    material = case["material"]
    if case["pair_use"] not in {"CORE", "ANNEX"} or (case["pair_use"] == "CORE" and material != "WHOLE_ORE"):
        raise ValueError("Only matching whole-ore narrative pairs can fill the core columns")
    context = {
        "reported_row": statement["text"], "material_basis": material, "reported_material_basis": material,
        "reported_scope_locator": " | ".join(item["locator"] for item in scope), **qualifiers,
    }
    for role, token, unit, chemistry, label in (
        ("ore_mt", pair["ore"], pair["ore_unit"], None, "Ore tonnage"),
        ("grade", pair["grade"], pair["unit"], "TREO", "TREO grade"),
    ):
        if case["pair_use"] == "ANNEX":
            role = "other_reported_quantity"
        yield _record(case, source, role, chemistry, unit, {**statement, "text": token}, statement,
                      {**statement, "text": label}, statement, scope, context)


def _reviewed_heavy_mineral_grade(pdf, case, scope):
    pin = case["heavy_mineral_treo"]
    page, row = case["page"], case["row_line"]
    note = pin["material_witness"]
    if not _HM_TOTAL_MATERIAL.fullmatch(note) or not (witness := original_basis_witness(pdf, page, note)):
        return None
    spec = {"page": page, "extended_methods": True, "table": pin["table"]}
    for _, index, caption, mapped, *_ in reviewed_table_rows(pdf, spec):
        caption_text = " ".join(span.text for span in caption)
        if index != row or caption_text != scope:
            continue
        inputs = {triple[0].variable: triple for triple in mapped}
        if "grade" in inputs and HEAVY_MINERAL_MASS_FRACTION in inputs:
            return heavy_mineral_conversion(pdf, scope, inputs["grade"], inputs[HEAVY_MINERAL_MASS_FRACTION], witness)
    return None


def _reviewed_panel(lines, page, row, panel):
    start = original_line_span(lines, panel["start"][0], page)
    end = original_line_span(lines, panel["end"][0], page)
    if (start.text != panel["start"][1] or end.text != panel["end"][1] or not start.line < row < end.line
            or any(_TABLE_HEADING.match(line) for line in lines[start.line:row - 1])):
        raise ValueError("Reviewed resource row is outside the original selected panel")
    return {"start": start.to_dict(), "end": end.to_dict()}


def _subtotal_overlaps(subtotal, values):
    _, lower, upper = reported_interval(subtotal.text)
    intervals = [reported_interval(value.text) for value in values]
    return max(lower, sum(lo for _, lo, _ in intervals)) <= min(upper, sum(hi for _, _, hi in intervals))


def _grouped_inferred_mass(lines, case, column, panel, spec):
    page, row = case["page"], case["row_line"]
    heading, previous, total = (spec[key] for key in ("header_line", "previous_subtotal_line", "total_line"))
    if not panel or not panel["start"]["line"] < heading < previous < row < total < panel["end"]["line"]:
        raise ValueError("Grouped resource category must be inside the reviewed table panel")
    spans = {number: layout_line_spans(lines[number - 1], page, number, disjoint=True)
             for number in range(heading, total + 1)}
    header = _one([part for part in spans[heading] if part.text.casefold() == "classification"],
                  "Grouped resource rows require an original classification heading")
    lane = (header.start_column, header.end_column)
    labels = [part for number in range(previous + 1, row) for part in spans[number]
              if _inside(part, lane) and part.text.casefold() in _RESOURCE_CLASSES]
    label = _one(labels, "Grouped resource subtotal requires exactly one original classification")
    if (label.text.casefold() != "inferred" or any(not spans[number] for number in (previous, row, total))
            or not _SUBTOTAL.fullmatch(spans[previous][0].text)
            or not _SUBTOTAL.fullmatch(spans[row][0].text) or spans[total][0].text.casefold() != "total mineral resource"):
        raise ValueError("Grouped resource subtotal disagrees with its original classification or boundaries")

    def mass(number):
        return _one([part for part in spans[number] if _inside(part, column["rail"]) and re.fullmatch(NUMBER, part.text)],
                    "Grouped resource row requires an original tonnage in the same column")

    components = [mass(number) for number in range(previous + 1, row) if spans[number] and spans[number] != (label,)]
    subtotal, predecessor, aggregate = (mass(number) for number in (row, previous, total))
    if (len(components) < 2 or not _subtotal_overlaps(subtotal, components)
            or not _subtotal_overlaps(aggregate, (predecessor, subtotal))):
        raise ValueError("Printed grouped subtotal disagrees with the original rounding intervals")
    return {"classification": label.to_dict(), "subtotal": subtotal.to_dict(), "prior_subtotal": predecessor.to_dict(),
            "total": aggregate.to_dict(), "components": [part.to_dict() for part in components]}


def _case_records(pdf, case, source, project):
    page = case["page"]
    scope = reviewed_resource_scope(pdf, case, project)
    qualifiers = {}
    for key, text in case.get("qualifiers", {}).items():
        if key not in {"reported_cutoff", "reported_resource_category", "reported_denominator", "reported_context"}:
            raise ValueError("Unknown original resource qualifier role")
        witness = _quote(pdf, page, text)
        qualifiers.update({key: witness["text"], f"{key}_locator": witness["locator"]})
    if case.get("pair_quote"):
        yield from _narrative_records(pdf, case, source, scope, qualifiers)
        return
    lines = pdf.locate(page).text.splitlines()
    line = case["row_line"]
    if type(line) is not int or not 1 <= line <= len(lines):
        raise ValueError("Reviewed resource row lies outside the frozen PDF page")
    if flatten_report_text(lines[line - 1]) != case["row_quote"]:
        raise ValueError("Reviewed resource row differs from the frozen PDF")
    if panel := case.get("table_panel"):
        qualifiers["table_panel"] = _reviewed_panel(lines, page, line, panel)
    if case.get("quantity_only") is True:
        qualifiers["quantity_only"] = True
    row_spans = layout_line_spans(lines[line - 1], page, line, disjoint=True)
    for column in case["columns"]:
        record = _column_record(case, column, source, lines, row_spans, scope)
        record["display_context"].update(qualifiers)
        if record["variable"] == "ore_mt" and (group := case.get("grouped_inferred_mass")):
            record["display_context"]["classification_group"] = _grouped_inferred_mass(
                lines, case, column, qualifiers.get("table_panel"), group)
        if record["variable"] == "ore_mt" and "heavy_mineral_treo" in case:
            try:
                proof = _reviewed_heavy_mineral_grade(pdf, case, record["display_scope"])
            except ValueError:
                proof = None
            if proof:
                record["heavy_mineral_conversion"] = proof
        yield record


def reviewed_layout_records(cases, *, editions, projects, content, cache):
    """Project original quantities independently of the SQLite scientific selections."""
    groups = defaultdict(list)
    for case in cases:
        source = editions.get(case["capture_sha256"])
        project = projects.get(case["project_id"])
        if (not source or not project or source["kind"] != "pdf" or project.project_id not in source["project_ids"]
                or source["temporal_decision"]["status"] != "ELIGIBLE"
                or type(case["page"]) is not int or case["page"] < 1
                or bool(case.get("columns")) == bool(case.get("pair_quote"))):
            raise ValueError("Reviewed display requires an exact, eligible Project PDF edition")
        groups[source["sha256"]].append((case, source, project))

    records = []
    for source, entries in sorted(groups.items()):
        pdf = cache.pdf(content.read(source), source, max(case["page"] for case, _, _ in entries))
        records.extend(chain.from_iterable(_case_records(pdf, case, edition, project)
                                           for case, edition, project in entries))
    if len({record["candidate_id"] for record in records}) != len(records):
        raise ValueError("Reviewed display repeats an original value position")
    core = [(record["project_id"], record["variable"]) for record in records if record["variable"] != "other_reported_quantity"]
    if len(set(core)) != len(core):
        raise ValueError("Ambiguous resource alternatives must stay in the Census evidence panel")
    return tuple(records)
