"""Read oxide attributes printed as rows of a dated mineral-resource statement."""

from decimal import Decimal, InvalidOperation
from itertools import pairwise
import re

from .census_display_evidence import display_temporal, source_anchor
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS, SORTED_TOTAL_REO_SPECIES
from .documents import DocumentError
from .issuer_status import index_scope_aliases
from .normalization import KNOWN_OXIDE_SPECIES, exact_unit_exponent, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import (
    bind_statement_qualifiers, resource_effective_by_cutoff, resource_table_effective_date, reviewed_resource_effective_date,
)
from .resource_statement_text import (
    explicitly_unapplied_cutoff, has_jorc_2012_statement, original_resource_quote, registered_resource_scope,
    reported_date_matches,
)
from .resource_table_binding import (
    Span, column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span,
)
from .table_geometry import open_table_geometry

_KIND = "census-resource-attributes-as-rows-v1"
_ATTRIBUTE = re.compile(r"(?P<species>\w+)\s*\((?P<unit>%|ppm)\)", re.I)
_TOTAL = re.compile(r"total(?: or average)?", re.I)
_SCOPE_PREFIX = re.compile(r"^Table \d+(?:[.-]\d+)*\s*[:.]\s*(?P<scope>.+?)\s+Mineral Resources?\b", re.I)
_CLASS_HEADERS = {"measured", "indicated", "inferred"}
_OXIDES = {species.casefold(): species for species in KNOWN_OXIDE_SPECIES}

_HM_RULE = "census-resource-oxide-heavy-mineral-panel-v1"
_MIXED_HM_RULE = "census-resource-oxide-heavy-mineral-panel-v2"
_SECTION = re.compile(r"^\s*(?:Table|Appendix)\s+[\w.-]+\s*[:.]", re.I)
_CONTEXT = re.compile(r"\b(?:Mineral Resource(?: Estimate)?|REO content in the HM)\b", re.I)
_REGISTRY_CODE = re.compile(r"\b[A-Z]{2,}\d{2,}\b")
_PROJECT_SUFFIX = re.compile(r"\s+(?:Rare Earths?|REE|Critical Minerals?|Mineral Sands|Exploration|Project)\b.*$", re.I)
_HM_TIER = re.compile(r"(?:%\s+of\s+(?:total\s+)?HM\s*$|\bRare Earth (?:Element )?Oxides?\s+in (?:the )?HM\d*\s*\(\%\))", re.I | re.M)
_HM_NOTE = re.compile(
    r"\bRare Earth (?:Element )?Oxides?\b[^.;]{0,115}\bpercentage(?:s)? of (?:the )?(?:total )?HM"
    r" (?:content from the reported Mineral Resource|component)\b", re.I,
)
_MIXED_HM_TIER = re.compile(r"%\s+of\s+total\s+HM\s*$", re.I)
_MIXED_HM_NOTE = re.compile(
    r"\boxide components \(presented as percentages of the total HM component\) are contained within the minerals\b", re.I,
)
_MIXED_HM_SCOPE_VARIANT = re.compile(r"\b(?:grade control|exclusive of|first (?:\d+|\w+) mining blocks?)\b", re.I)
_HM_CUTOFF = re.compile(
    rf"\bMineral(?:\s+Resources?|isation)\s+(?:are\s+)?reported\s+(?P<relation>above|at)\s+(?:a\s+)?"
    rf"cut[ -]?off (?:grade )?of\s+(?P<amount>{NUMBER})\s*%\s+(?P<analyte>(?:total )?(?:heavy minerals \(HM\)|HM))(?=[\s,.;)]|$)", re.I,
)
_CHEM_HEADER = re.compile(r"\b(?:TREO\s*[-–−]\s*CeO2|TREO|[A-Z][a-z]?\d*O\d+)\b", re.I)
_CLASS = re.compile(r"^(?P<label>Measured|Indicated|Inferred|Total)(?:\(\d+\)|\d+)?$", re.I)
_OXIDE_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")

_CUTOFF_TABLE = re.compile(r"^\s*Table\s+[\w.-]+\s*[:.]\s*.*\bInferred Mineral Resource Estimates?\s*$", re.I)
_HEADER_NUMBER = re.compile(r"^\s*(?:Table|Figure|Appendix)\s+[\w.-]+\s*[:.]", re.I)
_UNCHANGED_RESOURCE = re.compile(r"\b(?:no new Mineral Resource estimates? have been reported)\b"
                                 r".{0,160}\bno changes to the previously reported Mineral Resource estimate\b", re.I)
_LITERAL_HEADER = re.compile(r"\b(?:TREO\s*[-–−]\s*CeO2|TREO|Tonnes|[A-Z][a-z]?\d*O\d+)\b", re.I)
_HEADER_UNIT = re.compile(r"\(\s*(?P<unit>ppm|Mt|kt|t|%)\s*\)", re.I)
_INFERRED_CAPTION = re.compile(r"\bInferred\s+(?:MRE|Mineral Resources?(?: Estimate)?)\s*$", re.I)
_AGGREGATE_HEADER = re.compile(r"MREO(?P<note>\d+)", re.I)
_AGGREGATE_DEFINITION = re.compile(r"^\s*(?:(?P<note>\d+)\s+)?MREO\s*=\s*(?P<species>[\w+ ]+)\s*$", re.I)
_PRINTED_MAGNET_DEFINITION = re.compile(
    r"^\s*(?:MREO|MagREO)(?:\s+\(Magnetic Rare Earth Oxides?\))?\s*=\s*(?P<species>[\w+ ]+)\s*$", re.I,
)
_ROUNDING_NOTE = re.compile(r"^\s*\(?(?:Rounding errors are apparent|Numbers may not sum due to rounding)\)?\s*$", re.I)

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



def transposed_oxide_locations(document, project):
    """Expose physical element-row and class-column witnesses before evidence admission."""
    for lines, end, scope, panel in _page_panels(document, project):
        page = scope[-1].physical_page
        for species, unit, label, column, value in _printed_attributes(lines, page, end, panel):
            yield ("el_" + species.lower(), {"page": page, "locator": value.locator,
                    "quote": " ".join(lines[value.line - 1].split()), "candidate_value": value.text,
                    "scope_text": scope[0].text, "classification": "TOTAL", "unit": unit,
                    "label_text_as_read": {"column": [column.text, label.text], "row": "TOTAL"}})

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


def _token_spans(line, page, index, grammar):
    return tuple(Span(page, index, m.start() + 1, m.end(), line[m.start():m.end()])
                 for m in grammar.finditer(line.translate(_OXIDE_SUBSCRIPTS)))


def _total_measurements(lines, page, index, end, headers, *, scan=8):
    categories = set()
    for row in range(index + 1, min(index + scan, end)):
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


def _denominator_witness(lines, page, start, end, document, pattern=_HM_NOTE):
    witnesses = {}
    for row in range(start, end):
        sample = " ".join(" ".join(line.split()) for line in lines[row - 1:min(row + 1, end - 1)])
        if match := pattern.search(sample):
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


def _printed_oxide(header):
    return _OXIDES.get("".join(header.translate(_OXIDE_SUBSCRIPTS).split()).casefold())


def _mixed_heavy_mineral_columns(lines, page, first, end, document):
    for index in range(first + 1, end):
        headers = layout_line_spans(lines[index - 1], page, index, disjoint=True)
        species = [name for header in headers if (name := _printed_oxide(header.text))]
        if len(species) < 4 or len(set(species)) != len(species):
            continue
        # The mixed grid prints a tonnage or percentage lane before the oxide grades.
        if not any(header.text in {"Mt", "%"} for header in headers[:3]):
            continue
        tiers = [row for row in range(max(first + 1, index - 5), index) if _MIXED_HM_TIER.search(lines[row - 1])]
        if len(tiers) != 1 or not (values := _total_measurements(lines, page, index, end, headers, scan=12)):
            continue
        floor = values[0].line + 1
        note = _denominator_witness(lines, page, floor, end, document, _MIXED_HM_NOTE)
        if note and has_jorc_2012_statement(" ".join(lines[floor - 1:end - 1])):
            yield original_line_span(lines, tiers[0], page), note, headers, values


def _heavy_mineral_panels(document, project):
    for page, text in enumerate(document.pages, 1):
        if not _HM_TIER.search(text):
            continue
        lines = tuple(text.splitlines())
        starts = [i for i, line in enumerate(lines, 1) if _SECTION.search(line)]
        for section, end in pairwise((*starts, len(lines) + 1)):
            scope = original_line_span(lines, section, page)
            if (not _MIXED_HM_SCOPE_VARIANT.search(scope.text)
                    and registered_resource_scope({"caption_anchors": [scope.to_dict()]}, project)):
                for tier, note, headers, values in _mixed_heavy_mineral_columns(lines, page, section, end, document):
                    yield lines, scope, tier, note, headers, values, end, _MIXED_HM_RULE
            if not _scope_head(project, scope.text):
                continue
            for index in range(section + 1, end):
                headers = _token_spans(lines[index - 1], page, index, _CHEM_HEADER)
                if len(headers) < 4 or len({h.text.translate(_OXIDE_SUBSCRIPTS).casefold() for h in headers}) != len(headers):
                    continue
                tiers = [n for n in range(max(section + 1, index - 5), index)
                         if _HM_TIER.search(lines[n - 1])]
                if len(tiers) == 1 and (values := _total_measurements(lines, page, index, end, headers)):
                    note = _denominator_witness(lines, page, values[0].line + 1, end, document)
                    if note:
                        yield lines, scope, original_line_span(lines, tiers[0], page), note, headers, values, end, _HM_RULE


def heavy_mineral_oxide_facts(project, edition, temporal, document, needed):
    if not needed:
        return
    for lines, scope, tier, note, headers, values, end, rule in _heavy_mineral_panels(document, project):
        page, row = scope.physical_page, values[0].line
        cutoff, cutoff_anchor = _cutoff_witness(lines, page, row + 1, end)
        material = {"basis": "HEAVY_MINERAL", "denominator": "REPORTED_HEAVY_MINERAL_COMPONENT"}
        material_anchor = {"physical_page": page, "locator": note.locator, "text": note.text}
        heading = scope.to_dict()
        if scope.text.count("(") > scope.text.count(")") and ")" in lines[scope.line]:
            if full := original_resource_quote(document, page, f"{scope.text} {lines[scope.line]}"):
                heading = {"physical_page": page, "text": full.text, "locator": full.locator}
        statement = digest([edition["sha256"], page, scope.line, headers[0].line, row])
        effective = None
        if rule == _MIXED_HM_RULE:
            effective = reviewed_resource_effective_date(heading["text"])
            if not (cutoff and effective and resource_effective_by_cutoff(effective, temporal.cutoff)):
                continue
        for header, value in zip(headers, values, strict=True):
            species = _printed_oxide(header.text)
            field = f"el_{species.lower()}" if species else ""
            if field not in needed:
                continue
            _, lower, upper = reported_interval(value.text)
            proof = source_anchor(edition, page=page, quote=" ".join(lines[row - 1].split()), locator=value.locator,
                                  published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                                  rule=rule, scope_anchor=heading, header=header.to_dict(),
                                  unit_anchor=tier.to_dict(), material_anchor=material_anchor, material=material,
                                  cutoff=cutoff, cutoff_anchor=cutoff_anchor)
            reading = {
                "raw_value": value.text, "raw_unit": "%", "unit": "%", "basis": species, "category": "TOTAL",
                "scope": heading["text"], "statement_id": statement, "material": "HEAVY_MINERAL",
                "native_precision": (format(lower, "f"), format(upper, "f")),
            }
            if effective:
                reading.update(statement_date=effective["date"], date_basis="ESTIMATE_EFFECTIVE_DATE")
                proof["metadata"]["date"] = effective
            yield field, value.text, proof, reading


_ASSEMBLAGE_CAPTION = re.compile(
    r"Table (?P<number>\d+)\s*[:.]\s*Ratio of rare earth oxide elements contained in "
    r"(?:the )?(?P<minerals>monazite and xenotime|xenotime and monazite)\.?", re.I,
)
_ASSEMBLAGE_SPECIES = re.compile(r"[A-Za-z]+\s+\((?P<oxide>[A-Za-z0-9]+)\)")


def _assemblage_witnesses(lines, page, stub, column):
    """Join same-lane text wraps without shifting an unpaired value."""
    split = []
    for index in range(stub.line + 1, len(lines) + 1):
        spans = layout_line_spans(lines[index - 1], page, index, disjoint=True)
        if not spans or all(span.end_column < stub.start_column for span in spans):
            continue
        if split or len(spans) == 1:
            if len(spans) != 1:
                return
            split.extend(spans)
            if len(split) < 3:
                continue
            label, value, suffix = split
            if suffix.line - label.line > 2:
                return
            split = []
            labels = label, suffix
        elif len(spans) == 2:
            label, value = spans
            labels = (label,)
        else:
            return
        if not (all(column_spans_overlap(span, stub) for span in labels)
                and column_spans_overlap(value, column)):
            return
        yield labels, value


def _assemblage_rows(lines, page, stub, column):
    rows = {}
    for labels, value in _assemblage_witnesses(lines, page, stub, column):
        words = " ".join(label.text for label in labels)
        if words.casefold() == "total":
            low = sum(interval[1] for _, _, interval in rows.values())
            high = sum(interval[2] for _, _, interval in rows.values())
            return (rows, value) if value.text == "100%" and low <= 100 <= high else None
        match = _ASSEMBLAGE_SPECIES.fullmatch(words)
        if not match or not re.fullmatch(NUMBER, value.text):
            return None
        species = _printed_oxide(match["oxide"])
        interval = reported_interval(value.text)
        if not species or species in rows or not 0 <= interval[0] <= 100:
            return None
        rows[species] = tuple(sorted((*labels, value), key=lambda span: (span.line, span.start_column))), value, interval
    return None


def _assemblage_named_context(document, page, match, scope):
    table_number = int(match["number"])
    heading = re.compile(
        rf"Table {table_number - 1}\s*[:.]\s*{re.escape(scope)} Mineral Resource Estimate\.?", re.I,
    )
    lines = document.locate(page - 1).text.splitlines()
    names = [original_line_span(lines, i, page - 1) for i, line in enumerate(lines, 1)
             if heading.fullmatch(" ".join(line.split()))]
    if len(names) != 1:
        return None
    resource, = names
    link_pattern = re.compile(
        rf"The ratio of rare earth elements contained in the rare earth bearing minerals "
        rf"{re.escape(match['minerals'])} is presented in Table {table_number} below\.", re.I,
    )
    stop = next((i for i, line in enumerate(lines[resource.line:], resource.line)
                 if is_numbered_table_caption(line)), len(lines))
    link = link_pattern.search(" ".join(" ".join(lines[resource.line:stop]).split()))
    if link and (anchor := original_resource_quote(document, page - 1, link[0])):
        return resource, anchor
    return None


def _assemblage_panels(document, scope):
    for page, content in enumerate(document.pages[1:], 2):
        lines = content.splitlines()
        for i, line in enumerate(lines, 1):
            match = _ASSEMBLAGE_CAPTION.fullmatch(" ".join(line.split()))
            if not match or not (link := _assemblage_named_context(document, page, match, scope)):
                continue
            adjacent = [layout_line_spans(lines[pos - 1], page, pos, disjoint=True)
                        for pos in range(i + 1, min(i + 5, len(lines) + 1))]
            headers = [spans for spans in adjacent
                       if [span.text.casefold() for span in spans] == ["rare earth oxide", "oxide %"]]
            if len(headers) == 1 and (parsed := _assemblage_rows(lines, page, *headers[0])):
                yield original_line_span(lines, i, page), headers[0], link, parsed


def reported_mineral_assemblage(entries, scoped, survey, qualified):
    """Display an explicitly linked oxide distribution in the printed mineral fraction."""
    parents = entries.get("mre_scope", ())
    if len(parents) != 1 or all(entries.get(f"el_{species.lower()}") for species in SORTED_TOTAL_REO_SPECIES):
        return
    parent, = parents
    anchor = parent["evidence"]
    edition = scoped.get(anchor.get("sha256"))
    temporal = display_temporal(qualified, edition) if edition else None
    if (parent["origin"] != "AS_REPORTED_RESOURCE" or not temporal or temporal.status != "ELIGIBLE"
            or temporal.source_sha256 != edition["sha256"]):
        return
    original = survey.document(edition["sha256"])
    scope = parent["value"]
    if not (original and original_resource_quote(original, anchor.get("page"), anchor.get("quote"))):
        return
    panels = tuple(_assemblage_panels(original, scope))
    if len(panels) != 1:
        return
    (caption, (_, unit), (resource, link), (rows, total)), = panels
    statement = digest([edition["sha256"], caption.physical_page, caption.line, "mineral_assemblage"])
    label = "獨居石與磷釔礦中的表列氧化物分布"
    material = {"basis": "MONAZITE_XENOTIME_ASSEMBLAGE", "denominator": "REPORTED_OXIDE_DISTRIBUTION"}
    dated = edition.get("display_announcement_temporal_decision", {})
    if (dated.get("status"), dated.get("source_sha256"), dated.get("cutoff")) == (
        "ELIGIBLE", edition["sha256"], getattr(temporal, "cutoff", None),
    ):
        day, time_id = dated["publication_date"], dated["decision_id"]
    else:
        day, time_id = temporal.publication_date, temporal.decision_id
    for species, (witness, value, (_, low, high)) in rows.items():
        field = f"el_{species.lower()}"
        if species not in SORTED_TOTAL_REO_SPECIES or entries.get(field):
            continue
        proof = source_anchor(
            edition, page=caption.physical_page, quote=" ".join(span.text for span in witness), locator=value.locator,
            published_at=day or "", temporal_decision_id=time_id,
            rule="census-mineral-assemblage-oxide-v1", unit_anchor=unit.to_dict(), caption=caption.to_dict(),
            resource_context=resource.to_dict(), scope_anchor=anchor, material=material, display_only=True,
            panel_reference={"page": link.page, "quote": link.text, "locator": link.locator},
            row_spans=[span.to_dict() for span in witness], printed_total=total.to_dict(),
        )
        yield field, value.text, proof, {
            "raw_value": value.text, "raw_unit": "%", "unit": "%（組成）", "basis": species, "scope": scope,
            "statement_id": statement, "material": label, "native_precision": (format(low, "f"), format(high, "f")),
        }


def _decimal(text):
    return Decimal(text.replace(",", ""))


def _same_quantity(value, unit, expected):
    try:
        converted = _decimal(value).scaleb(exact_unit_exponent(unit, expected["unit"]))
        return converted == _decimal(expected["value"])
    except (InvalidOperation, ValueError):
        return False


def _primary_context(entries):
    roles = []
    for key in ("mre_date", "mre_cutoff", "inf_ore_mt", "inf_treo_grade"):
        candidates = entries.get(key, ())
        if len(candidates) != 1:
            return None
        roles.append(candidates[0])
    day, cutoff, tonnes, grade = roles
    src = day["evidence"].get("sha256")
    pub = day.get("date_basis") == "PUBLICATION_UPPER_BOUND" and day["evidence"]["metadata"].get("first_publication")
    if not pub or not src or not all(item["evidence"].get("sha256") == src for item in (cutoff, tonnes, grade)):
        return None
    base = cutoff["evidence"]["metadata"].get("cutoff") or {}
    if (tonnes["material"] != grade["material"] or tonnes["material"] != "WHOLE_ORE"
            or grade["basis"] != "TREO" or tonnes["statement_id"] != grade["statement_id"]):
        return None
    if (base.get("kind") != "GRADE" or base.get("unit") not in {"ppm", "%"}
            or not re.fullmatch(NUMBER, base.get("amount", "")) or not base.get("analyte")):
        return None
    return day["statement_date"], src, base, tonnes, grade


def _section_scope(document, project, lines, page, first, date):
    title = original_line_span(lines, first, page)
    aliases = index_scope_aliases(project)
    if not any(re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", title.text, re.I) for alias in aliases):
        return None
    prefix = " ".join(" ".join(line.split()) for line in lines[max(0, first - 9):first - 1])
    match = _UNCHANGED_RESOURCE.search(prefix)
    if not match or not reported_date_matches(prefix, date, effective=False):
        return None
    original = original_resource_quote(document, page, prefix.strip())
    return (title, original) if original else None


def _threshold_header(lines, first, index, header, declared):
    if index - first < 3:
        return None
    parent = tuple(span for n in range(max(first + 1, index - 3), index)
                   for span in layout_line_spans(lines[n - 1], header.physical_page, n)
                   if column_spans_overlap(span, header))
    if len(parent) < 2 or not re.search(r"\bCut[ -]?off\b", parent[0].text, re.I):
        return None
    folded = lambda text: re.sub(r"\s+", "", text.casefold().replace("−", "-").replace("–", "-"))
    combined = "".join(span.text for span in (*parent[1:], header))
    return parent if folded(combined) == folded(declared) else None


def _native_cutoff_row(lines, page, header, end, headers, base):
    rows = []
    for n in range(header + 2, min(end, header + 13)):
        if not re.fullmatch(rf"\s*{NUMBER}(?:\s+{NUMBER})*\s*", lines[n - 1]):
            continue
        rail = layout_line_spans(lines[n - 1], page, n, disjoint=True)
        if len(rail) != len(headers) or _decimal(rail[0].text) != _decimal(base["amount"]):
            continue
        rows.append(rail)
    return rows[0] if len(rows) == 1 else None


def _aligned_cutoff_panel(lines, page, first, end, base, tonnes, grade):
    for n in range(first + 2, min(end - 2, first + 12)):
        headers = _token_spans(lines[n - 1], page, n, _LITERAL_HEADER)
        if len(headers) < 6 or headers[1].text.casefold() != "tonnes":
            continue
        cutoff = _threshold_header(lines, first, n, headers[0], base["analyte"])
        units = _token_spans(lines[n], page, n + 1, _HEADER_UNIT)
        if not cutoff or len(units) != len(headers):
            continue
        unit = [re.sub(r"[()\s]", "", span.text) for span in units]
        if unit[0].casefold() != base["unit"].casefold() or unit[1] not in {"Mt", "kt", "t"}:
            continue
        if not all(column_spans_overlap(a, b) for a,b in zip(headers,units,strict=True)):
            continue
        cells = _native_cutoff_row(lines, page, n, end, headers, base)
        if not cells:
            continue
        total_treo = [i for i, head in enumerate(headers) if head.text.casefold() == "treo"]
        if len(total_treo) != 1:
            continue
        grade_pos, = total_treo
        if (_same_quantity(cells[1].text, unit[1], tonnes)
                and _same_quantity(cells[grade_pos].text, unit[grade_pos], grade)):
            yield headers, units, unit, cutoff, cells


def _reaffirmed_tables(document, project, date, base, tonnes, grade):
    for page, text in enumerate(document.pages, 1):
        if not _UNCHANGED_RESOURCE.search(" ".join(text.split())):
            continue
        lines = tuple(text.splitlines())
        sections = [n for n, line in enumerate(lines, 1) if _HEADER_NUMBER.match(line)]
        for first, end in pairwise((*sections, len(lines) + 1)):
            if not _CUTOFF_TABLE.match(lines[first - 1]):
                continue
            if content := _section_scope(document, project, lines, page, first, date):
                for geometry in _aligned_cutoff_panel(lines, page, first, end, base, tonnes, grade):
                    yield lines, content, geometry


def _word_sequence(parts):
    return tuple(part.text.translate(_OXIDE_SUBSCRIPTS).casefold() for part in parts)


def _physical_panel_geometry(reader, page, headers, units, values):
    lines = reader.word_lines(page)
    targets = tuple(_word_sequence(parts) for parts in (headers, units, values))
    evidence = [lines[idx:idx + 3] for idx in range(len(lines) - 2)
                if tuple(_word_sequence(part) for part in lines[idx:idx + 3]) == targets]
    if len(evidence) != 1:
        return None
    header, unit, row = evidence[0]
    for index, (head, measure, cell) in enumerate(zip(header, unit, row, strict=True)):
        neighbors = [other for other, item in enumerate(header)
                     if max(cell.bbox[0], item.bbox[0]) <= min(cell.bbox[2], item.bbox[2])]
        if neighbors != [index] or max(head.bbox[0], measure.bbox[0]) > min(head.bbox[2], measure.bbox[2]):
            return None
    return header, unit, row


def _reaffirmed_measurements(edition, document, project, original, original_day, base, tonnes, grade, wanted, survey, when):
    for lines, (scope, witness), (headers, units, unit, cutoff, cells) in _reaffirmed_tables(
            document, project, original_day, base, tonnes, grade):
        page, row = scope.physical_page, cells[0].line
        try:
            with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as reader:
                boxes = _physical_panel_geometry(reader, page, headers, units, cells)
        except (ImportError, OSError, ValueError):
            continue
        if boxes is None:
            continue
        statement = digest([edition["sha256"], page, scope.line, row, base])
        for index, head in enumerate(headers[2:], 2):
            species = _OXIDES.get(head.text.translate(_OXIDE_SUBSCRIPTS).casefold())
            field = f"el_{species.casefold()}" if species else ""
            if field not in wanted or unit[index] not in {"ppm", "%"}:
                continue
            cell = cells[index]
            proof = source_anchor(edition, page=page, quote=" ".join(lines[row - 1].split()), locator=cell.locator,
                                  published_at=when.publication_date, temporal_decision_id=when.decision_id,
                                  material={"basis": "WHOLE_ORE"}, cutoff=base, cutoff_header=[p.to_dict() for p in cutoff],
                                  value_header=head.to_dict(), unit_anchor=units[index].to_dict(),
                                  physical_boxes={kind: parts[index].bbox for kind, parts in zip(("header", "unit", "value"), boxes)},
                                  scope_anchor=scope.to_dict(), reaffirmation_quote=witness.text,
                                  reaffirmation_locator=witness.locator, original_resource_sha256=original,
                                  original_resource_publication_day=original_day, rule="census-reaffirmed-cutoff-composition-v1")
            _, low, high = reported_interval(cell.text)
            extra = {"raw_value": cell.text, "raw_unit": unit[index], "unit": unit[index], "basis": species,
                     "scope": scope.text, "statement_id": statement, "material": "WHOLE_ORE", "category": "INFERRED_ONLY",
                     "native_precision": (format(low, "f"), format(high, "f"))}
            yield field, cell.text, proof, extra


def reviewed_reaffirmed_oxides(entries, project, scoped, survey, qualified):
    if not (basis := _primary_context(entries)):
        return
    original_day, original, base, tonnes, grade = basis
    wanted = {f"el_{name}" for name in _OXIDES if not entries.get(f"el_{name}")}
    if not wanted:
        return
    found = {}
    for edition in scoped.values():
        when = display_temporal(qualified, edition)
        if not when or not when.publication_date or when.status != "ELIGIBLE" or when.publication_date <= original_day:
            continue
        document = survey.document(edition["sha256"])
        if document is None or document.source_sha256 == original:
            continue
        for field, val, proof, extra in _reaffirmed_measurements(
                edition, document, project, original, original_day, base, tonnes, grade, wanted, survey, when):
            found.setdefault(field, {})[(val, extra["unit"], extra["scope"])] = (val, proof, extra)
    for field, choices in found.items():
        if len(choices)==1:
            yield field, *next(iter(choices.values()))


def _aggregate_column(words, index, row, unit, unit_label):
    target = words[index]

    def overlaps(left, right):
        return min(left.bbox[2], right.bbox[2]) > max(left.bbox[0], right.bbox[0])

    measures = [word for word in unit if overlaps(target, word)]
    if ([n for n, word in enumerate(words) if overlaps(row[index], word)] == [index]
            and len(measures) == 1 and measures[0].text.casefold() == unit_label.casefold()):
        return measures[0]


def _direct_aggregate_rows(reader, page, caption, base, tonnes, grade):
    lines = reader.word_lines(page)
    headings = [n for n, words in enumerate(lines) if " ".join(w.text for w in words).casefold() == caption.casefold()]
    if len(headings) != 1:
        return
    window = lines[headings[0] + 1:headings[0] + 10]
    for n, words in enumerate(window[:-3]):
        labels = tuple(word.text.casefold() for word in words)
        match = _AGGREGATE_HEADER.fullmatch(words[-1].text) if len(words) >= 4 else None
        if not match or labels.count("tonnes") != 1 or labels.count("treo") != 1:
            continue
        if n == 0 or not re.fullmatch(r"cut[ -]?off", " ".join(w.text for w in window[n - 1]), re.I):
            continue
        unit = window[n + 1]
        chemistry = (words[0].text + unit[0].text).casefold().replace("−", "-").replace("–", "-")
        if chemistry != re.sub(r"\s+", "", base["analyte"].casefold()):
            continue
        cutoff_unit = window[n + 2]
        if len(cutoff_unit) != 1 or cutoff_unit[0].text.casefold() != f"({base['unit']})".casefold():
            continue
        ore, treo, aggregate = labels.index("tonnes"), labels.index("treo"), len(words) - 1
        for row in window[n + 3:]:
            if len(row) != len(words) or any(not re.fullmatch(NUMBER, w.text) for w in row):
                break
            if (_decimal(row[0].text) != _decimal(base["amount"])
                    or not _same_quantity(row[ore].text, "Mt", tonnes) or not _same_quantity(row[treo].text, "ppm", grade)):
                continue
            measures = tuple(_aggregate_column(words, pos, row, tier, label) for pos, tier, label in (
                (0, cutoff_unit, f"({base['unit']})"), (ore, unit, "(Mt)"),
                (treo, unit, "(ppm)"), (aggregate, unit, "(ppm)")))
            if all(measures):
                yield match["note"], row, words[aggregate], measures[-1]


def _direct_aggregate_definition(lines, page, note):
    definitions = []
    for n, line in enumerate(lines, 1):
        if not (match := _AGGREGATE_DEFINITION.fullmatch(line)):
            continue
        marker = match["note"] or (lines[n - 2].strip() if n > 1 else "")
        if marker == note:
            species = tuple(sorted(part.strip().translate(_OXIDE_SUBSCRIPTS).casefold() for part in match["species"].split("+")))
            first = n if match["note"] else n - 1
            definitions.append((species, [original_line_span(lines, i, page).to_dict() for i in range(first, n + 1)]))
    if len(definitions) == 1 and definitions[0][0] == tuple(sorted(s.casefold() for s in MAGNET_OXIDE_SPECIES)):
        return definitions[0][1]


def _direct_magnet_records(reader, document, project, base, tonnes, grade):
    for page, text in enumerate(document.pages, 1):
        lines = tuple(text.splitlines())
        for n, line in enumerate(lines, 1):
            if not is_numbered_table_caption(line) or not _INFERRED_CAPTION.search(line):
                continue
            scope = original_line_span(lines, n, page)
            if not any(re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", scope.text, re.I) for alias in index_scope_aliases(project)):
                continue
            for note, row, head, unit in _direct_aggregate_rows(reader, page, scope.text, base, tonnes, grade):
                quote = " ".join(word.text for word in row)
                definition = _direct_aggregate_definition(lines, page, note)
                if definition is None or not (original := original_resource_quote(document, page, quote)):
                    continue
                rounding = next((original_line_span(lines, i, page).to_dict() for i, line in enumerate(lines, 1)
                                 if _ROUNDING_NOTE.fullmatch(line)), None)
                yield scope, original, row[-1], head, unit, definition, rounding


def reviewed_direct_magnet_oxide(entries, project, scoped, survey, qualified):
    """Expose a native MREO grade from the same scoped Inferred threshold row."""
    if entries.get("magnet_reo") or not (context := _primary_context(entries)):
        return
    public_on, key, base, tonnes, grade = context
    edition = scoped.get(key)
    temporal = display_temporal(qualified, edition) if edition else None
    document = survey.document(key) if temporal and temporal.status == "ELIGIBLE" else None
    if document is None:
        return
    try:
        with open_table_geometry(survey.cas.read(key), "pymupdf") as reader:
            matches = list(_direct_magnet_records(reader, document, project, base, tonnes, grade))
    except (DocumentError, ImportError, OSError, ValueError):
        return
    if len(matches) != 1:
        return
    scope, row, value, head, unit, definition, rounding = matches[0]
    date_evidence = entries["mre_date"][0]["evidence"]["metadata"]
    first_publication = date_evidence["first_publication"]
    if not any(mark["physical_page"] == row.page and mark["text"] == scope.text
               for mark in first_publication["caption_evidence"]):
        return
    proof = source_anchor(edition, page=row.page, quote=row.text, locator=row.locator, cutoff=base,
                          published_at=public_on, temporal_decision_id=date_evidence["temporal_decision_id"],
                          publication_archive=date_evidence["publication_archive"],
                          scope_anchor=scope.to_dict(), group_definition=definition,
                          header=head.text, unit=unit.text, rounding_note=rounding,
                          physical_boxes={"header": head.bbox, "unit": unit.bbox, "value": value.bbox},
                          rule="census-direct-magnet-oxide-grade-v1")
    yield "magnet_reo", value.text, proof, {
        "raw_value": value.text, "raw_unit": "ppm", "unit": "ppm", "basis": MREO_BASIS,
        "scope": scope.text, "statement_id": grade["statement_id"], "material": "WHOLE_ORE", "category": "INFERRED_ONLY",
    }


def _combined_category(lines, page, row, tier):
    labels = tuple(span for index in (row - 1, row, row + 1)
                   for span in layout_line_spans(lines[index - 1], page, index, disjoint=True)
                   if column_spans_overlap(span, tier))
    explicit = re.fullmatch(r"Indicated (?:&|and) Inferred", " ".join(label.text for label in labels), re.I)
    return labels if explicit else ()


def _confirmed_magnet_column(lines, page, caption, row, fields):
    for index in range(caption + 1, min(row - 1, caption + 5)):
        header = layout_line_spans(lines[index - 1], page, index, disjoint=True)
        if len(header) != len(fields) - 1:
            continue
        labels = tuple(span.text.casefold() for span in header)
        if labels[:2] != ("tonnes", "treo") or labels.count("mreo") != 1 or labels[-1] != "mreo/treo":
            continue
        tier = layout_line_spans(lines[index], page, index + 1, disjoint=True)
        if len(tier) < 2 or tier[1].text.casefold() != "category":
            continue
        units = tier[2:] or layout_line_spans(lines[index + 1], page, index + 2, disjoint=True)
        if tuple(span.text.casefold() for span in units) != ("(mt)",) + ("(ppm)",) * (len(header) - 2) + ("(%)",):
            continue
        if not all(column_spans_overlap(h, u) and column_spans_overlap(h, v)
                   for h, u, v in zip(header, units, fields[1:], strict=True)):
            continue
        category = _combined_category(lines, page, row, tier[1])
        if category and not any(column_spans_overlap(tier[1], value) for value in fields):
            pos = labels.index("mreo")
            return header[pos], units[pos], fields[pos + 1], category


def _printed_total_magnet(document, project, witness, anchors):
    page, original = witness.get("page"), witness.get("quote")
    if not isinstance(page, int) or not 1 <= page <= len(document.pages) or not original:
        return
    lines = document.pages[page - 1].splitlines()
    normalized = " ".join(original.split())
    matches = [n for n, line in enumerate(lines, 1) if " ".join(line.split()) == normalized]
    same_page = [a for a in anchors if a["physical_page"] == page and is_numbered_table_caption(a["text"])]
    if len(matches) != 1 or len(same_page) != 1:
        return
    row, = matches
    scope, = same_page
    caption = scope["line"]
    if (not 1 <= caption < row < len(lines) or lines[caption - 1].strip() != scope["text"]
            or any(is_numbered_table_caption(line) for line in lines[caption:row - 1])
            or not registered_resource_scope({"caption_anchors": [scope]}, project)):
        return
    fields = layout_line_spans(lines[row - 1], page, row, disjoint=True)
    if (len(fields) < 5 or fields[0].text.casefold() != "total" or not re.fullmatch(rf"{NUMBER}%", fields[-1].text)
            or not all(re.fullmatch(NUMBER, v.text) for v in fields[1:-1])):
        return
    if not (lanes := _confirmed_magnet_column(lines, page, caption, row, fields)):
        return
    definitions = [(n, match) for n, line in enumerate(lines[:caption - 1], 1)
                   if (match := _PRINTED_MAGNET_DEFINITION.fullmatch(line))]
    if len(definitions) != 1:
        return
    n, match = definitions[0]
    species = sorted(p.strip().translate(_OXIDE_SUBSCRIPTS).casefold() for p in match["species"].split("+"))
    if species == sorted(s.casefold() for s in MAGNET_OXIDE_SPECIES):
        return lanes, original_line_span(lines, n, page), scope, original_line_span(lines, row, page)


def reviewed_total_magnet_oxide(entries, project, scoped, survey, qualified):
    """Read the printed magnet grade from the already verified combined resource row."""
    dates = entries.get("mre_date", ())
    cutoffs = entries.get("mre_cutoff", ())
    if entries.get("magnet_reo") or len(dates) != 1 or len(cutoffs) != 1:
        return
    date, cutoff = dates[0], cutoffs[0]
    evidence = date["evidence"]
    meta = evidence.get("metadata", {})
    if (date["category"] != "INDICATED_INFERRED_TOTAL" or date["statement_id"] != cutoff["statement_id"]
            or evidence.get("sha256") != cutoff["evidence"].get("sha256")
            or meta.get("research_use") != "CENSUS_RESOURCE_OBSERVATION"):
        return
    key = evidence["sha256"]
    edition = scoped.get(key)
    temporal = display_temporal(qualified, edition) if edition else None
    document = survey.document(key) if temporal and temporal.status == "ELIGIBLE" else None
    anchors = (meta.get("estimate_date_evidence") or {}).get("caption_evidence", ())
    result = _printed_total_magnet(document, project, evidence, anchors) if document else None
    if result is None:
        return
    (header, unit, value, categories), definition, scope, row = result
    _, low, high = reported_interval(value.text)
    proof = source_anchor(edition, page=value.physical_page, quote=row.text, locator=value.locator,
                          published_at=temporal.publication_date or evidence["published_at"],
                          temporal_decision_id=temporal.decision_id, scope_anchor=scope,
                          category_anchors=[part.to_dict() for part in categories], group_definition=definition.to_dict(),
                          cutoff=meta.get("reported_base_cutoff_evidence"), header=header.to_dict(),
                          unit_anchor=unit.to_dict(), approved_statement_locator=evidence["locator"],
                          rule="census-printed-combined-magnet-grade-v1")
    yield "magnet_reo", value.text, proof, {
        "raw_value": value.text, "raw_unit": "ppm", "unit": "ppm", "basis": MREO_BASIS,
        "scope": date["scope"], "statement_id": date["statement_id"], "material": "WHOLE_ORE",
        "category": date["category"], "native_precision": (format(low, "f"), format(high, "f")),
    }


def _heading_words(line, phrase):
    terms = tuple(phrase.casefold().split())
    text = tuple(word.text.casefold() for word in line)
    hits = [line[n:n + len(terms)] for n in range(len(text) - len(terms) + 1) if text[n:n + len(terms)] == terms]
    return hits[0] if len(hits) == 1 else ()


def _lane_words(line, heading):
    left, right = heading[0].bbox[0], heading[-1].bbox[2]
    return tuple(word for word in line if min(right, word.bbox[2]) > max(left, word.bbox[0]))


def _printed_group_panel(reader, page, scope):
    lines = reader.word_lines(page)
    starts = [i for i, words in enumerate(lines) if " ".join(w.text for w in words) == scope.text]
    if len(starts) != 1:
        return
    first = starts[0] + 1
    for i in range(first + 1, min(first + 6, len(lines) - 3)):
        labels = lines[i]
        prior = lines[first:i]
        groups = tuple(group for words in prior if (group := _heading_words(words, "Permanent Magnet REOs")))
        members = tuple(_heading_words(labels, name) for name in MAGNET_OXIDE_SPECIES)
        if len(groups) != 1 or not all(members):
            continue
        unit_tier = next((words for words in lines[i + 1:i + 4] if _heading_words(words, "Category")), ())
        if not all(_heading_words(_lane_words(unit_tier, part), "ppm") for part in members):
            continue
        tail = lines[i + 4:i + 8]
        categories = [words[0].text.casefold() for words in tail if words]
        if (len(categories) == 4 and set(categories[:3]) == {"measured", "indicated", "inferred"}
                and categories[-1] in {"total", "totals"}):
            return labels, lines[i - 1], lines[i + 1], unit_tier, lines[i + 3], tail[-1], groups[0]


def _reported_group_values(panel):
    labels, top, lower, ratio_units, grade_units, row, definition = panel
    ratio = _heading_words(labels, "Tb+Dy") or _heading_words(labels, "Dy+Tb")
    if ratio and (unit := _lane_words(ratio_units, ratio)) and _heading_words(unit, "TREO %"):
        cells = _lane_words(row, ratio)
        if len(cells) == 1 and re.fullmatch(rf"{NUMBER}%", cells[0].text):
            yield "hree_dytb", cells[0].text.removesuffix("%"), "% of TREO", "%", "Dy2O3+Tb4O7", ratio, unit, cells[0], definition
    prefix, suffix = _heading_words(top, "Perm"), _heading_words(lower, "Mag")
    if prefix and suffix and _lane_words(suffix, prefix) == suffix:
        unit = _lane_words(grade_units, suffix)
        cells = _lane_words(row, suffix)
        if len(cells) == 1 and _heading_words(unit, "ppm") and re.fullmatch(NUMBER, cells[0].text):
            yield "magnet_reo", cells[0].text, "ppm", "ppm", MREO_BASIS, (*prefix, *suffix), unit, cells[0], definition


def reviewed_reported_oxide_groups(entries, project, scoped, survey, qualified):
    """Read native group measurements under their exact published, already scoped total."""
    wanted = {field for field in ("magnet_reo", "hree_dytb") if not entries.get(field)}
    parents = entries.get("mre_scope", ())
    if not wanted or len(parents) != 1:
        return
    parent, = parents
    anchor = parent.get("evidence", {})
    edition = scoped.get(anchor.get("sha256"))
    temporal = display_temporal(qualified, edition) if edition else None
    if not (temporal and temporal.status == "ELIGIBLE"):
        return
    key = edition["sha256"]
    document = survey.document(key)
    page = anchor.get("page")
    if document is None or not page or not 1 <= page <= len(document.pages):
        return
    lines = tuple(document.locate(page).text.splitlines())
    captions = tuple(original_line_span(lines, i, page) for i, line in enumerate(lines, 1)
                     if is_numbered_table_caption(line) and line.strip() == anchor["quote"])
    if len(captions) != 1 or not registered_resource_scope({"caption_anchors": [captions[0].to_dict()]}, project):
        return
    caption, = captions
    try:
        with open_table_geometry(survey.cas.read(key), "pymupdf") as reader:
            panel = _printed_group_panel(reader, page, caption)
    except (DocumentError, ImportError, OSError, ValueError):
        return
    if panel is None:
        return
    raw_row = " ".join(word.text for word in panel[-2])
    candidates = [i for i, line in enumerate(lines, 1) if " ".join(line.split()) == raw_row]
    if len(candidates) != 1:
        return
    row_line, = candidates
    try:
        roles = bind_statement_qualifiers(document, (caption,), physical_page=page, row_line=row_line,
                                         row_text=lines[row_line - 1], reviewed=survey.date_candidates(key))["roles"]
    except DocumentError:
        return
    if any(roles[name]["status"] == "CONFLICT" for name in ("CUTOFF", "MATERIAL_BASIS")) or not roles["CUTOFF"]["value"]:
        return
    scope_id = parent["statement_id"] or digest([key, page, caption.line, row_line])
    for field, value, unit, raw_unit, basis, heading, units, native, group in _reported_group_values(panel):
        if field not in wanted:
            continue
        _, low, high = reported_interval(value)
        proof = source_anchor(edition, page=page, quote=raw_row, locator=f"PDF page {page}, line {row_line}",
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              scope_anchor=caption.to_dict(), group_label=" ".join(w.text for w in group),
                              header=" ".join(w.text for w in heading), unit_anchor=" ".join(w.text for w in units),
                              physical_box=native.bbox, audited_roles=roles, rule="census-reported-oxide-group-v1")
        yield field, value, proof, {
            "raw_value": value, "raw_unit": raw_unit, "unit": unit, "basis": basis,
            "scope": parent["scope"], "statement_id": scope_id, "category": "TOTAL",
            "material": "REPORTED_TREO" if raw_unit == "%" else "資源表原報 · 材料未另註",
            "native_precision": (format(low, "f"), format(high, "f")),
        }
