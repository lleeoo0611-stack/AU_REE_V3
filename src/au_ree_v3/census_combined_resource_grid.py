"""Verified class rows and chemical definitions from an issuer's matching resource tables."""

import re

from .census_resource_quantity_lanes import bound_line_anchor, read_line_spans, unique_match
from .comparability import SORTED_TOTAL_REO_SPECIES
from .development import publication_calendar_date
from .observations import NUMBER
from .resource_statement_text import reported_treo_species
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption

_COMBINED_RESOURCE_ROW_NAMES = ("Indicated", "Inferred", "Total")
_COMBINED_RESOURCE_COLUMNS = ("Tonnes", "P2O5", "TREO + Y2O3", "HREO", "Nd2O3", "Pr6O11", "Nb2O5", "Sc2O3", "ThU")
_COMBINED_TABLE_TITLE = re.compile(
    rf"^Table \d+(?:-\d+)?:?\.? (?P<scope>.+?) Mineral Resource Estimate"
    rf"(?:, | – Global \()P2O5\s*≥\s*(?P<cutoff>{NUMBER})%\)?$", re.I,
)
_PUBLICATION_DAY = re.compile(r"\b\d{1,2} [A-Za-z]+ \d{4}\b")

def _combined_resource_grid(document, panel):
    caption = bound_line_anchor(document, panel["anchor"])
    heading, unit_line = panel["tiers"]
    first, last = panel["rows"]
    if not caption or not panel["anchor_end"] < heading < unit_line < first <= last:
        raise ValueError("Missing the original combined resource grid")
    page = caption["page"]
    lines = document.locate(page).text.splitlines()
    if last > len(lines) or any(is_numbered_table_caption(line) for line in lines[panel["anchor_end"]:last]):
        raise ValueError("The combined resource grid crosses a table boundary")
    headers = tuple(s.text for s in read_line_spans(document, page, heading))
    unit_spans = read_line_spans(document, page, unit_line)
    units = tuple(s.text for s in unit_spans)
    expected_units = ("(Mt)", "(%)", *(("(ppm)",) * 7))
    if headers == ("COMBINED", *_COMBINED_RESOURCE_COLUMNS) and units == ("Classification", *expected_units):
        unit_spans = unit_spans[1:]
    elif headers == (*_COMBINED_RESOURCE_COLUMNS[:2], "TREO +", *_COMBINED_RESOURCE_COLUMNS[3:]) and units == (
        *expected_units[:2], "Y2O3 (ppm)", *expected_units[3:]
    ):
        classification = read_line_spans(document, page, unit_line - 1)
        if tuple(s.text for s in classification) != ("Classification",):
            raise ValueError("The restatement lacks the original classification tier")
    else:
        raise ValueError("Missing native Nd and Pr oxide lanes or matching TREO plus yttrium basis")
    rows = {}
    for line, label in zip(range(first, last + 1), _COMBINED_RESOURCE_ROW_NAMES, strict=True):
        name, *values = read_line_spans(document, page, line)
        if name.text != label or len(values) != len(unit_spans) or any(
            not re.fullmatch(NUMBER, value.text) or not column_spans_overlap(unit, value)
            for unit, value in zip(unit_spans, values, strict=True)
        ):
            raise ValueError("The original indicated, inferred and total lanes must each match")
        rows[label] = dict(zip(_COMBINED_RESOURCE_COLUMNS, (v.to_dict() for v in values), strict=True))
    return caption, rows


def read_matching_combined_estimate(original, restatement, binding, date):
    headings, tables = zip(*(
        _combined_resource_grid(document, binding[key])
        for document, key in ((original, "original_panel"), (restatement, "selected_panel"))
    ), strict=True)
    titles = [_COMBINED_TABLE_TITLE.fullmatch(h["quote"]) for h in headings]
    if (not all(titles) or titles[0].groupdict() != titles[1].groupdict()
            or titles[0]["scope"].casefold() not in binding["scope"].casefold()):
        raise ValueError("The original and restated resource grids must name the same project and cutoff")
    if any(tuple(cell["text"] for cell in tables[0][name].values()) != tuple(cell["text"] for cell in tables[1][name].values())
           for name in _COMBINED_RESOURCE_ROW_NAMES):
        raise ValueError("The selected and original classified resource values differ")
    announced = bound_line_anchor(original, binding["original_day"])
    cited = bound_line_anchor(restatement, binding["restatement_date"])
    dates = [unique_match(_PUBLICATION_DAY.finditer(anchor["quote"])) if anchor else None for anchor in (announced, cited)]
    if not all(dates) or any(publication_calendar_date(d[0]) != date for d in dates):
        raise ValueError("The publisher's original release must agree with the selected estimate date bound")
    return headings, tables[0], announced, cited


_TREO_15_NOTE = re.compile(
    r"\d+\. TREO \(ppm\) includes: Light Rare Earth Oxides \(LREO\): (?P<light>[^;]+); "
    r"and Heavy Rare Oxides \(HREO\): (?P<heavy>[^;]+); \+ (?P<yttrium>Y2O3)\.?",
    re.I,
)


def read_published_class_grade(original, selected, binding, day, classification):
    """Keep the printed ppm when the adjacent definition names the canonical oxide basket."""
    note = bound_line_anchor(original, binding["treo_basis"])
    definition = _TREO_15_NOTE.fullmatch(note["quote"]) if note else None
    if not definition:
        raise ValueError("Missing the explicit original TREO composition")
    members = reported_treo_species(("TREO = " + ", ".join(definition.groups()),))
    if members != SORTED_TOTAL_REO_SPECIES:
        raise ValueError("The original definition and standard TREO composition differ")
    headings, rows, original_date, citation = read_matching_combined_estimate(original, selected, binding, day)
    original_panel = binding["original_panel"]
    location = re.fullmatch(r"PDF page \d+, lines? (\d+)(?:-\d+)?", note["locator"])
    if note["page"] != headings[0]["page"] or not location:
        raise ValueError("The definition does not belong to the original estimate table")
    note_start = int(location[1])
    lines = original.locate(note["page"]).text.splitlines()
    last_row = original_panel["rows"][-1]
    if not 0 < note_start - last_row <= 6 or any(is_numbered_table_caption(line) for line in lines[last_row:note_start]):
        raise ValueError("The original definition lies across a table boundary")
    row = rows[classification]
    proof = {"table_reference": headings[0], "selected_estimate_table": headings[1],
             "original_day": original_date, "restatement_date": citation, "treo_definition": note,
             "treo_members": list(members), "native_chemical_label": "TREO + Y2O3",
             "classification_rows": list(rows), f"source_{classification.casefold()}": row}
    return row["TREO + Y2O3"], row["Tonnes"], proof
