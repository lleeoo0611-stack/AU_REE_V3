"""Read report quantities within their printed column and table boundaries."""

import re

from .normalization import reported_interval
from .observations import NUMBER
from .resource_statement_text import original_resource_quote
from .resource_table_binding import Span, column_spans_overlap, is_numbered_table_caption, layout_line_spans

_NUMBER_UNIT = re.compile(rf"(?P<number>{NUMBER})\s*(?P<unit>ppm|kg/t)?", re.I)


def unique_match(matches):
    items = tuple(matches)
    return items[0] if len(items) == 1 else None


def bound_line_anchor(document, spec):
    match = original_resource_quote(document, spec["page"], spec["quote"])
    if match and match.locator == spec["locator"]:
        return {"page": match.page, "quote": match.text, "locator": match.locator}
    return None


def read_line_spans(document, page, number):
    line = document.locate(page, line=number).text
    return layout_line_spans(line, page, number, disjoint=True)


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
    inline_unit = label.endswith(f" ({unit})")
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


