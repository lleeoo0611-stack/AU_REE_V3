"""Read oxide attributes printed as rows of a dated mineral-resource statement."""

from itertools import pairwise
import re

from .census_display_evidence import source_anchor
from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import bind_statement_qualifiers, resource_table_effective_date
from .resource_statement_text import explicitly_unapplied_cutoff, original_resource_quote, registered_resource_scope
from .resource_table_binding import (
    Span, column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span,
)

_KIND = "census-resource-attributes-as-rows-v1"
_ATTRIBUTE = re.compile(r"(?P<species>\w+)\s*\((?P<unit>%|ppm)\)", re.I)
_TOTAL = re.compile(r"total(?: or average)?", re.I)
_SCOPE_PREFIX = re.compile(r"^Table \d+(?:[.-]\d+)*\s*[:.]\s*(?P<scope>.+?)\s+Mineral Resources?\b", re.I)
_CLASS_HEADERS = {"measured", "indicated", "inferred"}
_OXIDES = {species.casefold(): species for species in KNOWN_OXIDE_SPECIES}

_HM_RULE = "census-resource-oxide-heavy-mineral-panel-v1"
_SECTION = re.compile(r"^\s*(?:Table|Appendix)\s+[\w.-]+\s*[:.]", re.I)
_CONTEXT = re.compile(r"\b(?:Mineral Resource(?: Estimate)?|REO content in the HM)\b", re.I)
_REGISTRY_CODE = re.compile(r"\b[A-Z]{2,}\d{2,}\b")
_PROJECT_SUFFIX = re.compile(r"\s+(?:Rare Earths?|REE|Critical Minerals?|Mineral Sands|Exploration|Project)\b.*$", re.I)
_HM_TIER = re.compile(r"(?:%\s+of\s+(?:total\s+)?HM\s*$|\bRare Earth (?:Element )?Oxides?\s+in (?:the )?HM\d*\s*\(\%\))", re.I | re.M)
_HM_NOTE = re.compile(
    r"\bRare Earth (?:Element )?Oxides?\b[^.;]{0,115}\bpercentage(?:s)? of (?:the )?(?:total )?HM"
    r" (?:content from the reported Mineral Resource|component)\b", re.I,
)
_HM_CUTOFF = re.compile(
    rf"\bMineral(?:\s+Resources?|isation)\s+(?:are\s+)?reported\s+(?P<relation>above|at)\s+(?:a\s+)?"
    rf"cut[ -]?off (?:grade )?of\s+(?P<amount>{NUMBER})\s*%\s+(?P<analyte>(?:total )?(?:heavy minerals \(HM\)|HM))(?=[\s,.;)]|$)", re.I,
)
_CHEM_HEADER = re.compile(r"\b(?:TREO\s*[-–−]\s*CeO2|TREO|[A-Z][a-z]?\d*O\d+)\b", re.I)
_CLASS = re.compile(r"^(?P<label>Measured|Indicated|Inferred|Total)(?:\(\d+\)|\d+)?$", re.I)
_OXIDE_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def _resource_scope(project, current, previous):
    estimate = resource_table_effective_date(current.text)
    if estimate is None:
        return None
    if registered_resource_scope({"caption_anchors": [current.to_dict()]}, project):
        return (current,)
    # A short deposit heading can inherit the full name from an immediately
    # preceding table only when the parent/deposit and dated edition are explicit.
    if (previous is None or previous.physical_page < current.physical_page - 1
            or resource_table_effective_date(previous.text) != estimate):
        return None
    if not registered_resource_scope({"caption_anchors": [previous.to_dict()]}, project):
        return None
    match, shared = _SCOPE_PREFIX.match(current.text), _SCOPE_PREFIX.match(previous.text)
    if match and shared and "/" in shared["scope"]:
        deposit = shared["scope"].rsplit("/", 1)[1].strip()
        if deposit.casefold() == match["scope"].casefold():
            return previous, current
    return None


def _attribute_panel(lines, page, first, stop):
    for index in range(first + 1, min(stop - 1, first + 5)):
        spans = layout_line_spans(lines[index - 1], page, index, disjoint=True)
        if not spans or spans[0].text.casefold() != "attribute":
            continue
        columns = spans[1:]
        total = tuple(column for column in columns if _TOTAL.fullmatch(column.text))
        if (len(total) == 1 and total[0] == columns[-1] and len(columns) >= 3
                and {column.text.casefold() for column in columns[:-1]} <= _CLASS_HEADERS
                and len({column.text.casefold() for column in columns}) == len(columns)):
            return index, spans[0], columns
    return None


def _printed_attributes(lines, page, end, panel):
    header, stub, columns = panel
    for index in range(header + 1, end):
        cells = tuple(cell for cell in layout_line_spans(lines[index - 1], page, index, disjoint=True)
                      if cell.end_column >= stub.start_column)
        if not cells:
            continue
        label, *values = cells
        if not column_spans_overlap(stub, label) or not values or not all(
            re.fullmatch(NUMBER, value.text) for value in values
        ):
            break
        attribute = _ATTRIBUTE.fullmatch(label.text)
        if not attribute or (species := _OXIDES.get(attribute["species"].casefold())) is None:
            continue
        total = tuple(value for value in values if column_spans_overlap(value, columns[-1]))
        # Exact right-hand lane. A missing total must not shift an Inferred
        # measurement to the left or admit it as the total.
        if len(total) == 1 and not any(column_spans_overlap(total[0], column) for column in columns[:-1]):
            yield species, attribute["unit"].casefold(), label, columns[-1], total[0]


def _page_panels(document, project):
    previous = None
    for page, text in enumerate(document.pages, 1):
        lines = tuple(text.splitlines())
        starts = [i for i, line in enumerate(lines, 1) if is_numbered_table_caption(line)]
        for first, end in pairwise((*starts, len(lines) + 1)):
            caption = original_line_span(lines, first, page)
            scope = _resource_scope(project, caption, previous)
            previous = caption
            if scope and (panel := _attribute_panel(lines, page, first, end)):
                yield lines, end, scope, panel
        if not starts:
            previous = None


def transposed_oxide_facts(project, edition, survey, temporal, document, needed):
    for lines, end, scope, panel in _page_panels(document, project):
        yield from _panel_facts(lines, end, scope, panel, edition, survey, temporal, document, needed)


def _panel_facts(lines, end, scope, panel, edition, survey, temporal, document, needed):
    caption = scope[-1]
    page, first_row = caption.physical_page, panel[0] + 1
    try:
        roles = bind_statement_qualifiers(document, (caption,), physical_page=page, row_line=first_row,
                                         row_text=lines[first_row - 1], reviewed=survey.date_candidates(edition["sha256"]))["roles"]
    except DocumentError:
        return
    if any(roles[key]["status"] == "CONFLICT" for key in ("CUTOFF", "MATERIAL_BASIS", "ESTIMATE_EFFECTIVE_DATE")):
        return
    statement = digest([edition["sha256"], page, caption.line, panel[0]])
    dates = roles["ESTIMATE_EFFECTIVE_DATE"]["value"] or resource_table_effective_date(caption.text)
    notes = [original_line_span(lines, number, page).to_dict() for number in range(first_row, end)
             if explicitly_unapplied_cutoff(lines[number - 1])]
    absence = notes[0] if len(notes) == 1 and roles["CUTOFF"]["value"] is None else None
    material = roles["MATERIAL_BASIS"]["value"]
    cutoff = roles["CUTOFF"]["value"]
    for species, unit, label, column, value in _printed_attributes(lines, page, end, panel):
        field = "el_" + species.lower()
        if field not in needed:
            continue
        _, lower, upper = reported_interval(value.text)
        proof = source_anchor(edition, page=page, quote=" ".join(lines[value.line - 1].split()), locator=value.locator,
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              rule=_KIND, header=label.to_dict(), category_header=column.to_dict(),
                              scope_anchors=[item.to_dict() for item in scope], material=material, cutoff=cutoff, roles=roles,
                              reported_no_cutoff_anchor=absence)
        yield field, value.text, proof, {
            "raw_value": value.text, "raw_unit": unit, "unit": unit, "basis": species,
            "category": "TOTAL", "scope": scope[0].text, "statement_id": statement,
            "statement_date": dates["date"], "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
            "native_precision": (format(lower, "f"), format(upper, "f")),
        }


def _scope_head(project, caption):
    parent, _, detail = project.name.partition(" — ")
    if detail.casefold().endswith(" resource scope"):
        return False
    if not _CONTEXT.search(caption):
        return False
    aliases = _REGISTRY_CODE.findall(detail) or [_PROJECT_SUFFIX.sub("", parent)]
    return any(len(name) >= 4 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", caption, re.I) for name in aliases)


def _native_heading(line, page, index):
    return tuple(Span(page, index, m.start() + 1, m.end(), line[m.start():m.end()])
                 for m in _CHEM_HEADER.finditer(line.translate(_OXIDE_SUBSCRIPTS)))


def _total_measurements(lines, page, index, end, headers):
    categories = set()
    for row in range(index + 1, min(index + 8, end)):
        values = layout_line_spans(lines[row - 1], page, row, disjoint=True)
        if not values:
            continue
        role = _CLASS.fullmatch(values[0].text)
        if not role or len(values) != len(headers) + 1 or any(not re.fullmatch(NUMBER, val.text) for val in values[1:]):
            return None
        label = role["label"].casefold()
        if label in categories:
            return None
        categories.add(label)
        if label != "total":
            continue
        data = values[1:]
        if len(categories) < 3:
            return None
        checks = [tuple(i for i, header in enumerate(headers) if column_spans_overlap(header, value)) for value in data]
        return data if checks == [(i,) for i in range(len(headers))] else None
    return None


def _denominator_witness(lines, page, start, end, document):
    witnesses = {}
    for row in range(start, end):
        sample = " ".join(" ".join(line.split()) for line in lines[row - 1:min(row + 1, end - 1)])
        if match := _HM_NOTE.search(sample):
            if original := original_resource_quote(document, page, match[0]):
                witnesses[original.locator] = original
    return next(iter(witnesses.values())) if len(witnesses) == 1 else None


def _cutoff_witness(lines, page, start, end):
    hits = [(row, found) for row in range(start, end) if (found := _HM_CUTOFF.search(lines[row - 1]))]
    if len(hits) != 1:
        return None, None
    (row, literal), = hits
    cutoff = {"kind": "GRADE", "amount": literal["amount"], "unit": "%", "analyte": literal["analyte"],
              "operator": ">" if literal["relation"].casefold() == "above" else ""}
    return cutoff, original_line_span(lines, row, page).to_dict()


def _heavy_mineral_panels(document, project):
    for page, text in enumerate(document.pages, 1):
        if not _HM_TIER.search(text):
            continue
        lines = tuple(text.splitlines())
        starts = [i for i, line in enumerate(lines, 1) if _SECTION.search(line)]
        for section, end in pairwise((*starts, len(lines) + 1)):
            scope = original_line_span(lines, section, page)
            if not _scope_head(project, scope.text):
                continue
            for index in range(section + 1, end):
                headers = _native_heading(lines[index - 1], page, index)
                if len(headers) < 4 or len({h.text.translate(_OXIDE_SUBSCRIPTS).casefold() for h in headers}) != len(headers):
                    continue
                tiers = [n for n in range(max(section + 1, index - 5), index)
                         if _HM_TIER.search(lines[n - 1])]
                if len(tiers) == 1 and (values := _total_measurements(lines, page, index, end, headers)):
                    note = _denominator_witness(lines, page, values[0].line + 1, end, document)
                    if note:
                        yield lines, scope, original_line_span(lines, tiers[0], page), note, headers, values, end


def heavy_mineral_oxide_facts(project, edition, temporal, document, needed):
    if not needed:
        return
    for lines, scope, tier, note, headers, values, end in _heavy_mineral_panels(document, project):
        page, row = scope.physical_page, values[0].line
        cutoff, cutoff_anchor = _cutoff_witness(lines, page, row + 1, end)
        material = {"basis": "HEAVY_MINERAL", "denominator": "REPORTED_HEAVY_MINERAL_COMPONENT"}
        material_anchor = {"physical_page": page, "locator": note.locator, "text": note.text}
        heading = scope.to_dict()
        if scope.text.count("(") > scope.text.count(")") and ")" in lines[scope.line]:
            if full := original_resource_quote(document, page, f"{scope.text} {lines[scope.line]}"):
                heading = {"physical_page": page, "text": full.text, "locator": full.locator}
        statement = digest([edition["sha256"], page, scope.line, headers[0].line, row])
        for header, value in zip(headers, values, strict=True):
            species = _OXIDES.get(header.text.translate(_OXIDE_SUBSCRIPTS).casefold())
            field = f"el_{species.lower()}" if species else ""
            if field not in needed:
                continue
            _, lower, upper = reported_interval(value.text)
            proof = source_anchor(edition, page=page, quote=" ".join(lines[row - 1].split()), locator=value.locator,
                                  published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                                  rule=_HM_RULE, scope_anchor=heading, header=header.to_dict(),
                                  unit_anchor=tier.to_dict(), material_anchor=material_anchor, material=material,
                                  cutoff=cutoff, cutoff_anchor=cutoff_anchor)
            yield field, value.text, proof, {
                "raw_value": value.text, "raw_unit": "%", "unit": "%", "basis": species, "category": "TOTAL",
                "scope": heading["text"], "statement_id": statement, "material": "HEAVY_MINERAL",
                "native_precision": (format(lower, "f"), format(upper, "f")),
            }
