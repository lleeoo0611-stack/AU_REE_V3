"""Read report quantities within their printed column and table boundaries."""

from itertools import product
import re

from .comparability import MAGNET_OXIDE_SPECIES, NDPR_SPECIES
from .normalization import reported_interval
from .observations import NUMBER
from .resource_statement_text import original_resource_quote
from .resource_table_binding import Span, column_spans_overlap, is_numbered_table_caption, layout_line_spans

_NUMBER_UNIT = re.compile(rf"(?P<number>{NUMBER})\s*(?P<unit>ppm|kg/t)?", re.I)
RESOURCE_MASS_CLASSES = ("Measured", "Indicated", "Inferred", "Total")
CLASSIFIED_TREO_SUM = {
    "id": "census-display-classified-treo-tonnes-v1",
    "expression": "(Measured contained TREO tonnes + Indicated contained TREO tonnes) / 1000",
    "unit": "kt", "precision": "integer trailing zeros treated as unreported precision",
}
REPORTED_MI_MASS = re.compile(
    rf"Measured and Indicated (?:Mineral )?Resources total (?P<approximate>approximately )?"
    rf"(?P<mass>{NUMBER})\s*Mt(?=\s+@|[.,]|$)", re.I,
)


def unique_match(matches):
    items = tuple(matches)
    return items[0] if len(items) == 1 else None


def grade_weight_envelope(ores, grades):
    """Bound a two-class weighted grade by the printed inputs' precision."""
    ore_bounds = [reported_interval(token)[1:] for token in ores]
    grade_bounds = [reported_interval(token)[1:] for token in grades]
    if any(lo <= 0 for lo, _ in (*ore_bounds, *grade_bounds)):
        raise ValueError("Class grade verification requires positive ore and grade intervals")
    weighted = [(a * x + b * y) / (a + b)
                for a, b, x, y in product(*ore_bounds, *grade_bounds)]
    return min(weighted), max(weighted)


def bound_line_anchor(document, spec):
    match = original_resource_quote(document, spec["page"], spec["quote"])
    if match and match.locator == spec["locator"]:
        return {"page": match.page, "quote": match.text, "locator": match.locator}
    return None


def read_line_spans(document, page, number):
    line = document.locate(page, line=number).text
    return layout_line_spans(line, page, number, disjoint=True)


def _oxide_conversion_species(document, page, first, last):
    """Read the reported oxide names and positive factors within a bounded table."""
    lines = document.locate(page).text.splitlines()
    rows = [line for line in lines[first - 1:last] if line.strip()]
    pattern = re.compile(rf"\s*([A-Z][a-z]?\d*O\d+)\s+({NUMBER})\s+([A-Z][a-z]?\d*O\d+)\s+({NUMBER})\s*")
    pairs = [pattern.fullmatch(row) for row in rows]
    preceding = next((line for line in reversed(lines[:first - 1]) if line.strip()), "")
    following = next((line for line in lines[last:] if line.strip()), "")
    if any(pattern.fullmatch(line) for line in (preceding, following)):
        return ()
    if not pairs or any(not match or min(reported_interval(match[i])[0] for i in (2, 4)) <= 0 for match in pairs):
        return ()
    return tuple(match[i] for match in pairs for i in (1, 3))


def _nearest_heading(span, headings):
    center = span.start_column + span.end_column
    distances = {heading: abs(heading.start_column + heading.end_column - center) for heading in headings}
    return unique_match(heading for heading in headings if distances[heading] == min(distances.values()))


def _nearest_panel_lane(document, page, header, units, row, field, unit, locator=None):
    headings = read_line_spans(document, page, header)
    heading = unique_match(part for part in headings if part.text == field and (not locator or part.locator == locator))
    if heading is None:
        return None
    witness = unique_match(part for part in read_line_spans(document, page, units)
                           if _nearest_heading(part, headings) == heading)
    value = unique_match(part for part in read_line_spans(document, page, row)
                         if _nearest_heading(part, headings) == heading)
    if witness and value and witness.text.strip("()") == unit and re.fullmatch(NUMBER, value.text):
        return value.text, heading, witness, value
    return None


def read_quantity_lane(document, page, lane):
    heading_line, label = lane["heading"]
    unit = lane["unit"]
    unit_line = lane.get("unit_line")
    label_with_unit = lane.get("unit_label")
    compound_unit = None
    if label_with_unit is not None:
        compound_unit = unique_match(span for span in read_line_spans(document, page, unit_line)
                             if span.text == label_with_unit and span.text.endswith(f" ({unit})"))
        if compound_unit is None:
            return None
    inline_unit = label.endswith(f" ({unit})") or (label.startswith("(") and label.endswith(f" {unit})"))
    if inline_unit:
        line = document.locate(page, line=heading_line).text
        found = unique_match(re.finditer(rf"(?<!\S){re.escape(label)}(?!\S)", line))
        heading = Span(page, heading_line, found.start() + 1, found.end(), label) if found else None
    else:
        heading = unique_match(span for span in read_line_spans(document, page, heading_line)
                       if span.text == label and (compound_unit is None or column_spans_overlap(span, compound_unit)))
    if heading is None:
        return None
    values = read_line_spans(document, page, lane["row"])
    value = unique_match(span for span in values if column_spans_overlap(span, heading))
    if not value or not (reading := _NUMBER_UNIT.fullmatch(value.text)):
        return None
    if compound_unit is not None:
        if reading["unit"] or not column_spans_overlap(compound_unit, value):
            return None
        anchor = compound_unit
    elif unit_line:
        portions = read_line_spans(document, page, unit_line)
        anchor = unique_match(span for span in portions if column_spans_overlap(span, value)
                      and column_spans_overlap(span, heading) and span.text.strip("()").casefold() == unit.casefold())
        if not anchor or reading["unit"]:
            return None
    elif reading["unit"] == unit:
        anchor = value
    elif not reading["unit"] and inline_unit:
        anchor = heading
    else:
        return None
    return reading["number"], heading, anchor, value


def read_inline_quantity_lane(document, page, lane):
    """Read a label and unit-bearing magnitude printed in one layout span."""
    line, label = lane["heading"]
    if line != lane["row"]:
        return None
    prefix = re.compile(rf"{re.escape(label)}\s+")
    candidates = []
    for span in read_line_spans(document, page, line):
        if (head := prefix.match(span.text)) and (reading := _NUMBER_UNIT.fullmatch(span.text[head.end():])):
            candidates.append((span, head, reading))
    if not (candidate := unique_match(candidates)):
        return None
    span, head, reading = candidate
    if reading["unit"] != lane["unit"]:
        return None
    heading = Span(page, line, span.start_column, span.start_column + len(label) - 1, label)
    unit_start = span.start_column + head.end() + reading.start("unit")
    unit = Span(page, line, unit_start, span.end_column, reading["unit"])
    return reading["number"], heading, unit, span


def declared_ndpr_byproduct(document, binding, parent, caption, value, entries):
    """Bind an issuer-declared oxide by-product to the already selected resource row."""
    proof = parent["evidence"]
    if (binding["field"], parent["category"], parent["material"], parent["basis"], parent["raw_unit"]) != (
            "ndpr", "INFERRED_ONLY", "WHOLE_ORE", "TREO", "ppm") or not parent["statement_id"]:
        return None
    page = value.physical_page
    caption_line = binding["caption"]["line"]
    heading_line, heading_label = binding["lane"]["heading"]
    lines = document.locate(page).text.splitlines()
    raw = " ".join(lines[value.line - 1].split())
    treo = read_quantity_lane(document, page, {**binding["lane"], "heading": (heading_line, "TREO (ppm)")})
    if (page != proof["page"] or page != caption["page"] or raw != proof["quote"]
            or not caption_line < heading_line < value.line or any(is_numbered_table_caption(line) for line in lines[caption_line:value.line])
            or not treo or (treo[0], treo[3].locator) != (parent["raw_value"], proof["locator"])
            or heading_label != "NdPr (ppm)"):
        return None
    date = unique_match(item for item in entries.get("mre_date", ()) if item["statement_id"] == parent["statement_id"]
                        and item["evidence"]["sha256"] == proof["sha256"] and item["evidence"]["locator"] == caption["locator"])
    threshold = unique_match(item["evidence"] for item in entries.get("mre_cutoff", ())
                             if item["statement_id"] == parent["statement_id"] and item["scope"] == parent["scope"]
                             and item["evidence"]["sha256"] == proof["sha256"]
                             and item["evidence"]["metadata"].get("table_reference") == caption
                             and item["evidence"]["metadata"].get("temporal_decision_id") == proof["metadata"].get("temporal_decision_id"))
    anchors = {key: bound_line_anchor(document, pin) for key, pin in binding["declaration"].items()}
    if not date or not date["statement_date"] or not threshold or not all(anchors.values()):
        return None
    model, cutoff, material, role, factors = (anchors[key] for key in ("model", "cutoff", "material", "role", "factors"))
    title = re.fullmatch(r"Table (\d+): (.+?) Inferred Mineral Resource estimates.*", caption["quote"])
    raw_cutoff = re.fullmatch(rf"These estimates have been derived by applying a ({NUMBER})\s*(ppm|g/t) (\w+) grade threshold to individual model cells\.", cutoff["quote"])
    selected_cutoff = threshold["metadata"]["cutoff"]
    stated_role = (f"The TREO grades for material included in the {selected_cutoff['analyte']} Mineral Resource "
                   "are also reported for consideration as a by-product. The combined NdPr oxide grades are also reported.")
    if (not title or model["quote"] != f"The Mineral Resource estimates derived from the {title[2]} resource model are presented in Table {title[1]}."
            or not raw_cutoff or raw_cutoff.groups() != tuple(selected_cutoff[key] for key in ("amount", "unit", "analyte"))
            or not model["page"] == cutoff["page"] == material["page"] == role["page"]
            or "limited to material located within model cells flagged as oxide or transition zone" not in material["quote"]
            or role["quote"] != stated_role):
        return None
    rows = [anchors[member] for member in NDPR_SPECIES]
    if not (re.fullmatch(r"Table \d+: .+ oxide conversion factors", factors["quote"], flags=re.I)
            and all(row["page"] == factors["page"] and row["quote"].startswith(member + " ")
                    for member, row in zip(NDPR_SPECIES, rows, strict=True))):
        return None
    first, last = binding["factor_rows"]
    if not binding["declaration"]["factors"]["line"] < first <= last or any(
            not first <= binding["declaration"][member]["line"] <= last for member in NDPR_SPECIES):
        return None
    if binding["caption"]["locator"] != f"PDF page {page}, line {caption_line}":
        return None
    species = _oxide_conversion_species(document, factors["page"], first, last)
    if sorted(member for member in species if member.startswith(("Nd", "Pr"))) != sorted(NDPR_SPECIES):
        return None
    return parent["category"], parent["statement_id"], parent["material"], {
        "byproduct_declaration": anchors, "cutoff_witness": threshold, "bound_estimate_date": date["statement_date"],
        "estimate_date_witness": date["evidence"], "reported_context_witness": role, "reported_cutoff_witness": cutoff,
    }


def read_panel_cells(document, panel, label, row, required):
    """Read distinct quantity lanes after an exact boundary and before the next table."""
    anchor = bound_line_anchor(document, panel["anchor"])
    page = panel["anchor"]["page"]
    header, units = panel["tiers"]
    lines = document.locate(page).text.splitlines()
    if not anchor or not panel["anchor_end"] < header < units < row <= len(lines):
        raise ValueError("Invalid resource group panel boundary")
    if any(is_numbered_table_caption(line) for line in lines[panel["anchor_end"]:row]):
        raise ValueError("Resource group panel crosses the next numbered table")
    if read_line_spans(document, page, row)[0].text.casefold() != label.casefold():
        raise ValueError("The component or aggregate row label differs")
    if panel.get("alignment") == "NEAREST_HEADER":
        cells = [_nearest_panel_lane(document, page, header, units, row, field, unit,
                                     panel.get("heading_locators", {}).get(field)) for field, unit in required]
    else:
        cells = [read_quantity_lane(document, page, {"heading": (header, field), "unit_line": units, "unit": unit, "row": row,
                                       "unit_label": panel.get("unit_labels", {}).get(field)})
                 for field, unit in required]
    if any(cell is None for cell in cells) or len({cell[3] for cell in cells}) != len(cells):
        raise ValueError("Missing or overlapping resource group lanes")
    return {field: {"literal": cell[0], "header": cell[1].to_dict(), "unit": cell[2].to_dict(), "value": cell[3].to_dict()}
            for (field, _), cell in zip(required, cells, strict=True)}


def verify_printed_group(number, components, denominator=None, *, ceiling=1_000_000):
    """Cross-check the as-reported aggregate at native printed precision."""
    point, low, high = reported_interval(number)
    bounds = [reported_interval(token) for token in components]
    if not bounds or any(component[1] < 0 for component in bounds):
        raise ValueError("The component quantity is outside the physical domain")
    amin, amax = (sum(component[i] for component in bounds) for i in (1, 2))
    if denominator is not None:
        _, dmin, dmax = reported_interval(denominator)
        if not 0 < dmin <= dmax <= 1_000_000 or amin > dmax:
            raise ValueError("The TREO denominator is outside the physical domain")
        amin, amax = 100 * amin / dmax, 100 * amax / dmin
        ceiling = 100
    if point <= 0 or (ceiling is not None and point > ceiling) or max(amin, low) > min(amax, high):
        raise ValueError("The printed aggregate is inconsistent with its component quantities")
    return format(low, "f"), format(high, "f")


def classified_treo_subtotal(bounds):
    """Validate an exclusive four-class mass partition in tonnes before summing M&I."""
    measured, indicated, inferred, total = bounds
    parts = measured, indicated, inferred
    if max(total[1], sum(item[1] for item in parts)) > min(total[2], sum(item[2] for item in parts)):
        raise ValueError("Contained mass classification rows do not reconcile to Total")
    return tuple(format((a + b).scaleb(-3).normalize(), "f")
                 for a, b in zip(measured, indicated, strict=True))


def read_classification_mass_lanes(document, caption, header, rows, summary):
    """Read mutually exclusive resource class masses within the captioned table."""
    page = caption["page"]
    first = int(re.search(r"\blines? (\d+)", caption["locator"])[1])
    last = int(re.search(r"\blines? (\d+)", summary["locator"])[1])
    lines = document.locate(page).text.splitlines()
    if (page != summary["page"] or tuple(rows) != tuple(sorted(set(rows))) or len(rows) != len(RESOURCE_MASS_CLASSES)
            or not first < header < rows[0] < rows[-1] < last <= len(lines)
            or any(is_numbered_table_caption(line) for line in lines[first:last])):
        raise ValueError("The classification rows and subtotal must belong to the same estimate table")
    readings = {}
    for name, row in zip(RESOURCE_MASS_CLASSES, rows, strict=True):
        spans = read_line_spans(document, page, row)
        lane = read_quantity_lane(document, page, {"heading": (header, "Tonnes (Mt)"), "unit": "Mt", "row": row})
        if not spans or spans[0].text != name or not lane:
            raise ValueError("The report must identify each classification and mass column")
        token, heading, unit, value = lane
        readings[name] = {"number": token, "header": heading.to_dict(), "unit": unit.to_dict(),
                          "value": value.to_dict(), "row": spans[0].to_dict()}
    return readings


_ORE_UNITS = (("Tonnes", "(Mt)"), ("Million", "Tonnes"))
_ORE_CLASSES = {"measured": "Measured", "indicated": "Indicated", "inferred": "Inferred",
                "total": "Total", "totals": "Total"}


def _ore_heading(document, page, line, label):
    """Find the right-hand unit word even when layout joins it to the row heading."""
    spans = read_line_spans(document, page, line)
    match = unique_match(span for span in spans if span.text.split()[-1].casefold() == label.casefold())
    if match:
        return Span(page, line, match.end_column - len(label) + 1, match.end_column, label)
    return None


def read_ore_mass_partition(document, caption, panel):
    """Read all four ore rows in a single printed resource mass column."""
    page = caption["page"]
    lines = document.locate(page).text.splitlines()
    header, unit = panel["header"]
    start, end = panel["rows"]
    cutoff_line = panel["cutoff_line"]
    title = re.fullmatch(r"PDF page \d+, line (\d+)", caption["locator"])
    if (not title or end - start != 3 or not int(title[1]) < header < unit < start < end < cutoff_line <= len(lines)
            or any(is_numbered_table_caption(line) for line in lines[int(title[1]):cutoff_line])):
        raise ValueError("The ore partition must belong to one resource table")
    rails = unique_match((heading, units) for a, b in _ORE_UNITS
                         if (heading := _ore_heading(document, page, header, a))
                         and (units := _ore_heading(document, page, unit, b))
                         and column_spans_overlap(heading, units))
    if not rails:
        raise ValueError("The resource mass header does not prove million tonnes")
    left = min(rail.start_column for rail in rails)
    right_edge = max(rail.end_column for rail in rails)
    adjacent = [span for line in range(header, min(unit + 2, start)) for span in read_line_spans(document, page, line)
                if span.start_column > right_edge]
    if not adjacent:
        raise ValueError("The ore column needs a distinct neighboring header")
    right = min(adjacent, key=lambda span: (span.start_column, span.line))
    rows = {}
    for line in range(start, end + 1):
        labels = read_line_spans(document, page, line)
        category = _ORE_CLASSES.get(labels[0].text.casefold()) if labels else None
        value = unique_match(span for span in labels[1:] if re.fullmatch(NUMBER, span.text)
                             and left <= span.start_column <= span.end_column < right.start_column)
        if not category or category in rows or not value or reported_interval(value.text)[1] <= 0:
            raise ValueError("The ore partition must have a unique positive tonnage for each class")
        rows[category] = value
    if next(reversed(rows)) != "Total" or set(rows) != set(_ORE_CLASSES.values()):
        raise ValueError("The ore partition requires Measured, Indicated, Inferred, and a closing Total")
    verify_printed_group(rows["Total"].text, [item.text for label, item in rows.items() if label != "Total"], ceiling=None)
    return {k: v.to_dict() for k, v in rows.items()}, [rail.to_dict() for rail in (*rails, right)]


def read_magnet_assay_lanes(document, panel, table, *, row=None, category="Total"):
    page = table["page"]
    start = int(table["locator"].rsplit(" ", 1)[-1])
    heading, unit, total = (panel[key] for key in ("header_row", "unit_row", "total_row"))
    row = total if row is None else row
    if not start < heading < unit < row <= total or any(is_numbered_table_caption(line) for line in
                                                document.locate(page).text.splitlines()[start:total]):
        raise ValueError("The in-situ grade lanes must stay within the original table")
    headers, units, values = (read_line_spans(document, page, line) for line in (heading, unit, row))
    # Native table gives each oxide a ppm lane followed by its share of TREO.
    roles = tuple(span.text for span in headers)
    labels = ("Category", "Mt", "%", "% of HM", *(("ppm", "% TREO") * 4), "ppm")
    if (roles[:4] != ("JORC", "Tonnes", "HM Grade", "TREO") or roles[8:] != ("TREO",)
            or set(roles[4:8]) != set(MAGNET_OXIDE_SPECIES) or tuple(span.text for span in units) != labels
            or len(values) != len(units) or values[0].text != category):
        raise ValueError("The in-situ table must identify all native magnet and TREO lanes")
    if any(not column_spans_overlap(unit, value) for unit, value in zip(units, values, strict=True)):
        raise ValueError("A printed value lies outside its in-situ unit lane")
    return roles[4:8], values


def read_selected_in_situ_grade(document, entries, binding, details, temporal, category):
    """Check a printed class ppm lane against the scoped and selected resource."""
    selected = unique_match(entries.get("inf_ore_mt", ()))
    if not selected or (selected["category"], selected["material"], selected["raw_unit"]) != ("INFERRED_ONLY", "WHOLE_ORE", "Mt"):
        return None
    evidence = selected["evidence"]
    appendix, threshold = details["appendix_anchor"], details["reported_cutoff_witness"]
    if ((evidence["sha256"], evidence["page"], evidence["metadata"]["temporal_decision_id"]) !=
            (document.source_sha256, appendix["page"], temporal.decision_id)
            or evidence["metadata"].get("reported_cutoff_witness", {}).get("locator") != threshold["locator"]
            or selected["scope"] != appendix["quote"] or not selected["statement_id"]):
        return None
    pin, table = binding[category.casefold()], details["table_reference"]
    heading = bound_line_anchor(document, pin["in_situ_heading"])
    if not heading or (heading["page"], heading["quote"]) != (table["page"], "In-Situ Grades – Magnetic Rare Earth Oxides"):
        return None
    panels = binding["paired_panel"], binding["parent_panel"]
    _, lanes = read_magnet_assay_lanes(document, panels[0], table, row=pin["paired_row"], category=category)
    class_row = read_panel_cells(document, panels[1], category, pin["parent_row"],
                                 (("Tonnes", "mt"), ("Total HM", "%")))
    if ([lanes[1].text, lanes[2].text] != [class_row[key]["literal"] for key in ("Tonnes", "Total HM")]
            or not re.fullmatch(NUMBER, lanes[-1].text)):
        return None
    if category == "Inferred" and lanes[1].text != selected["raw_value"]:
        return None
    if category == "Indicated":
        class_panels = ((panels[0], panels[0]["header_row"], panels[0]["unit_row"], panels[0]["total_row"]),
                        (panels[1], *panels[1]["tiers"], binding["parent_total_row"]))
        for panel, header, first, last in class_panels:
            page = panel["anchor"]["page"]
            class_header, *_ = read_line_spans(document, page, header)
            labels = [spans[0].text for index in range(first + 1, last + 1)
                      if (spans := read_line_spans(document, page, index)) and column_spans_overlap(class_header, spans[0])]
            if labels != ["Indicated", "Inferred", "Total"]:
                return None
        verify_printed_group(details["same_resource_total"]["Tonnes"]["literal"],
                             [lanes[1].text, selected["raw_value"]], ceiling=None)
    return lanes[-1], selected, class_row, heading
