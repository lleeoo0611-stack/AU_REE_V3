"""Recover explicitly classified original composition when layout text has no bound row."""

from collections import defaultdict
from importlib.metadata import PackageNotFoundError, version
from itertools import pairwise
import re

from .census_display_evidence import source_anchor
from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_attribute_geometry import transposed_oxide_facts
from .resource_statement_qualifiers import bind_statement_qualifiers
from .resource_statement_text import original_resource_quote, registered_resource_scope, reported_date_matches
from .resource_table_binding import (
    candidate_header_role, candidate_header_unit, is_numbered_table_caption, layout_line_spans,
    linked_panel_denominator, original_line_span,
)
from .table_geometry import open_table_geometry

_AGGREGATE = re.compile(r"(?:all\s+inferred|totals?(?:\s+inferred)?)", re.I)
_ROW = re.compile(r"^\s*" + _AGGREGATE.pattern + r"\s{2,}\d", re.I | re.M)
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SPECIES = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(KNOWN_OXIDE_SPECIES))) + r")(?!\w)", re.I)
_CUTOFF_HEADER = re.compile(r"\bcut[ -]?off\d*\b", re.I)
_CUTOFF_BASIS = re.compile(r"\bTREO\d*\s*[-−–]\s*CeO2\b", re.I)
RULE = "census-oxide-aggregate-coordinate-v1"
_AREA_SCOPE = re.compile(r"(?P<area>area [\dA-Z]+) resource scope", re.I)
_OXIDE_PANEL = re.compile(r"Rare Earth Oxides?\s*\(\d{1,2}\)", re.I)
_THM_NOTE = re.compile(r"\breported as a percentage of in[- ]situ (?:THM|total heavy minerals?)\b", re.I)
_JOINED_RESOURCE = re.compile(r"(?<=\d)(?=mineral resources?\b)", re.I)
_PANEL_ROW = re.compile(r"(?:Measured|Indicated|Inferred|Totals?)(?:\s*\(\d{1,2}\))?", re.I)
_CLASSES = {"measured", "indicated", "inferred"}


def oxide_geometry_runtime():
    try:
        return version("PyMuPDF")
    except PackageNotFoundError:
        return None


def _candidate_pages(document):
    for page, text in enumerate(document.pages, 1):
        if _ROW.search(text) and len(set(_SPECIES.findall(text.translate(_SUBSCRIPTS)))) >= 4:
            yield page


def _row_group(rows):
    """Keep one aggregate per original caption and printed classification."""
    matches = defaultdict(list)
    for row in rows:
        if (row.table_kind == "MINERAL_RESOURCE" and row.caption and row.caption_bbox
                and row.row_label and _AGGREGATE.fullmatch(row.row_label)):
            matches[row.caption_bbox, row.category].append(row)
    for group in matches.values():
        # Two grids may report complementary species under one caption.
        # Repeated species under that caption could be unlabelled subgroups.
        species = [{cell.chemical_basis for cell in row.cells if cell.chemical_basis
                    and cell.unit == "ppm" and cell.role} & KNOWN_OXIDE_SPECIES for row in group]
        if len(group) == 1 or all(species) and len(set.union(*species)) == sum(map(len, species)):
            yield from group


def _table_context(document, project, row, survey):
    page = row.physical_page
    original = original_resource_quote(document, page, row.text)
    printed_caption = original_resource_quote(document, page, row.caption)
    if not original or not printed_caption or re.search(r"\blines\b", printed_caption.locator + original.locator):
        return None
    lines = document.locate(page).text.splitlines()
    caption_line = int(printed_caption.locator.split(", line")[1].split()[-1])
    row_line = int(original.locator.split(", line")[1].split()[-1])
    if caption_line >= row_line:
        return None
    caption = (original_line_span(lines, caption_line, page),)
    scope = registered_resource_scope({"caption_anchors": [caption[0].to_dict()]}, project)
    if not scope:
        return None
    roles = bind_statement_qualifiers(document, caption, physical_page=page, row_line=row_line,
                                     row_text=lines[row_line - 1], reviewed=survey.date_candidates(document.source_sha256))["roles"]
    if any(roles[key]["status"] == "CONFLICT" for key in ("CUTOFF", "MATERIAL_BASIS", "ESTIMATE_EFFECTIVE_DATE")):
        return None
    return original, scope, roles, caption_line, row_line


def _measurements(row, needed):
    for cell in row.cells:
        species = cell.chemical_basis or ""
        field = "el_" + species.lower()
        if (field in needed and cell.role == species.lower() + "_ppm" and cell.unit == "ppm"
                and cell.unit_bbox and cell.unit_text and cell.header_bbox and re.fullmatch(NUMBER, cell.text)):
            yield field, cell, species


def _printed_cutoff(row):
    """Preserve a unique cutoff whose analyte and value occupy the same printed lane."""
    candidates = []
    for cell in row.cells:
        header = cell.header or ""
        if (cell.unit == "ppm" and cell.unit_bbox and cell.header_bbox and re.fullmatch(NUMBER, cell.text)
                and _CUTOFF_HEADER.search(header) and _CUTOFF_BASIS.search(header)):
            candidates.append({
                "kind": "GRADE", "amount": cell.text, "unit": cell.unit, "analyte": "TREO-CeO2", "operator": "",
                "header": header, "header_bbox": cell.header_bbox, "unit_bbox": cell.unit_bbox, "locator": cell.locator,
            })
    return candidates[0] if len(candidates) == 1 else None


def _reading(project, edition, survey, temporal, document, row, needed):
    if not (context := _table_context(document, project, row, survey)):
        return
    original, scope, roles, caption_line, row_line = context
    estimate = roles["ESTIMATE_EFFECTIVE_DATE"].get("value") or {}
    material = roles["MATERIAL_BASIS"].get("value")
    cutoff = roles["CUTOFF"].get("value") or _printed_cutoff(row)
    statement = digest([edition["sha256"], row.physical_page, caption_line, row_line])
    for field, cell, species in _measurements(row, needed):
        _, low, high = reported_interval(cell.text)
        proof = source_anchor(edition, page=row.physical_page, quote=original.text, locator=cell.locator,
                              published_at=temporal.publication_date or "", material=material, cutoff=cutoff,
                              roles=roles, rule=RULE, temporal_decision_id=temporal.decision_id,
                              scope_locator=scope.locator, row_locator=original.locator,
                              header=cell.header, header_bbox=cell.header_bbox,
                              unit_label=cell.unit_text, unit_bbox=cell.unit_bbox)
        yield field, cell.text, proof, {
            "raw_value": cell.text, "raw_unit": cell.unit, "unit": cell.unit, "basis": species,
            "category": "INFERRED_ONLY" if row.row_label.lower().endswith("inferred") else "TOTAL",
            "scope": scope.text, "statement_date": estimate.get("date", ""),
            "statement_id": statement, "native_precision": (format(low, "f"), format(high, "f")),
            "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
        }


def coordinate_oxide_facts(project, edition, survey, temporal, needed):
    """Match both native engines and preserve the printed aggregate class and positions."""
    document = survey.document(edition["sha256"])
    if not document or not needed:
        return
    yield from transposed_oxide_facts(project, edition, survey, temporal, document, needed)
    yield from _grouped_oxide_facts(project, edition, survey, temporal, document, needed)
    if not oxide_geometry_runtime():
        return
    if not (pages := tuple(_candidate_pages(document))):
        return
    try:
        with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as geometry:
            for page in pages:
                for row in _row_group(geometry.page(page)):
                    yield from _reading(project, edition, survey, temporal, document, row, needed)
    except DocumentError:
        return


def _scope_relation(document, parent, area):
    # The same publisher edition must print the owner project and the area
    # together in a table row. A generic "Area 1" heading alone is ambiguous.
    parent = re.escape(parent)
    area = re.escape(area)
    pattern = re.compile(rf"^\s*(?:{area}\s{{2,}}{parent}|{parent}\s{{2,}}{area})(?=\s{{2,}}|$)", re.I)
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        heading = None
        for line, raw in enumerate(lines, 1):
            if is_numbered_table_caption(raw):
                heading = line
            if heading and line - heading < 25 and pattern.search(raw):
                yield (original_line_span(lines, heading, page), original_line_span(lines, line, page))


def _panel_lanes(lines, page, panel, stop):
    for line in range(panel + 1, min(panel + 7, stop)):
        spans = layout_line_spans(lines[line - 1], page, line, disjoint=True)
        lanes = tuple((index, span, species[0]) for index, span in enumerate(spans)
                      if _SPECIES.fullmatch(span.text) and (species := candidate_header_role(span.text, "%")))
        if len(lanes) < 4:
            continue
        tier = spans[lanes[0][0]:]
        for unit_row in range(line + 1, min(line + 5, stop)):
            units = layout_line_spans(lines[unit_row - 1], page, unit_row, disjoint=True)
            if len(units) == len(tier) and all(candidate_header_unit(unit.text) == "%" for unit in units):
                return unit_row, tier, units, lanes, lanes[0][0]
    return None


def _panel_total(lines, page, start, stop, area, count):
    names, found, total = set(), False, None
    for line in range(start + 1, min(start + 10, stop)):
        spans = list(layout_line_spans(lines[line - 1], page, line, disjoint=True))
        if not spans:
            continue
        if spans[0].text.casefold() == area.casefold():
            found = True
            spans.pop(0)
        if not spans or not _PANEL_ROW.fullmatch(spans[0].text) or len(spans) != count + 1:
            break
        label = spans[0].text.split("(")[0].strip().casefold()
        if label in _CLASSES and label not in names:
            names.add(label)
        elif label in {"total", "totals"}:
            total = line, spans[1:]
            break
        else:
            return None
    return total if found and names else None


def _panel_cells(page, lines, panel, stop, area):
    layout = _panel_lanes(lines, page, panel, stop)
    if layout is None:
        return None
    start, rails, units, lanes, offset = layout
    reading = _panel_total(lines, page, start, stop, area, len(rails))
    if reading is None:
        return None
    row, values = reading
    note = linked_panel_denominator(lines[:stop - 1], page, panel, start, row)
    if not note or note[0].line != panel or not _THM_NOTE.search(note[1].text):
        return None
    for position, (header, unit, value) in enumerate(zip(rails, units, values, strict=True)):
        close = [i for i, rail in enumerate(rails)
                 if max(rail.start_column, value.start_column) - min(rail.end_column, value.end_column) <= 3]
        if close != [position] or abs(unit.end_column - value.end_column) > 4 or not re.fullmatch(NUMBER, value.text):
            return None
    return row, note, [(role, header, units[index - offset], values[index - offset])
                       for index, header, role in lanes]


def _grouped_oxide_facts(project, edition, survey, temporal, document, needed):
    parent, _, suffix = project.name.partition(" — ")
    target = _AREA_SCOPE.fullmatch(suffix)
    if target is None or not (relations := tuple(_scope_relation(document, parent, target["area"]))):
        return
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        tables = [i for i, line in enumerate(lines, 1) if is_numbered_table_caption(line)]
        for first, stop in pairwise((*tables, len(lines) + 1)):
            raw = original_line_span(lines, first, page)
            caption = {**raw.to_dict(), "text": _JOINED_RESOURCE.sub(" ", raw.text)}
            if not registered_resource_scope({"caption_anchors": [caption]}, project):
                continue
            panels = [i for i in range(first + 1, stop) if _OXIDE_PANEL.fullmatch(lines[i - 1].strip())]
            if len(panels) != 1:
                continue
            case = _panel_cells(page, lines, panels[0], stop, target["area"])
            if case:
                yield from _grouped_values(edition, temporal, document, raw, relations, case, needed, survey)


def _grouped_values(edition, temporal, document, caption, relations, case, needed, survey):
    row, note, cells = case
    page = caption.physical_page
    raw = document.locate(page, line=row).text.strip()
    try:
        roles = bind_statement_qualifiers(document, (caption,), physical_page=page, row_line=row,
                                         row_text=raw, reviewed=survey.date_candidates(edition["sha256"]))["roles"]
    except DocumentError:
        return
    if any(roles[key]["status"] == "CONFLICT" for key in ("CUTOFF", "MATERIAL_BASIS", "ESTIMATE_EFFECTIVE_DATE")):
        return
    if (stated := roles["MATERIAL_BASIS"]["value"]) and stated["basis"] != "HEAVY_MINERAL":
        return
    cutoff = roles["CUTOFF"]["value"]
    estimate = roles["ESTIMATE_EFFECTIVE_DATE"]["value"] or {}
    relation = next((pair for pair in relations if estimate.get("date")
                     and reported_date_matches(pair[0].text, estimate["date"], effective=True)), None)
    if not relation:
        return
    statement = digest([edition["sha256"], page, caption.line, row])
    for role, header, unit, value in cells:
        field = "el_" + role.removesuffix("_ppm")
        if field not in needed:
            continue
        _, lower, upper = reported_interval(value.text)
        material = {"basis": "HEAVY_MINERAL", "denominator": "IN_SITU_THM"}
        proof = source_anchor(
            edition, page=page, quote=" ".join(raw.split()), locator=value.locator,
            published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
            rule="census-grouped-oxide-denominator-v1", material=material, cutoff=cutoff, roles=roles,
            header=header.to_dict(), unit_anchor=unit.to_dict(), panel=[part.to_dict() for part in note],
            scope_anchor=caption.to_dict(), project_area_relation=[part.to_dict() for part in relation],
        )
        yield field, value.text, proof, {
            "raw_value": value.text, "raw_unit": "%", "unit": "%", "basis": header.text,
            "category": "TOTAL", "scope": caption.text, "statement_id": statement,
            "statement_date": estimate.get("date", ""),
            "material": "HEAVY_MINERAL · in situ THM", "native_precision": (format(lower, "f"), format(upper, "f")),
        }
