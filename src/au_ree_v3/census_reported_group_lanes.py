"""Bind reported two-oxide grades to an already witnessed Census resource statement."""

import re

from .census_display_evidence import source_anchor
from .census_native_magnet_groups import resource_group_temporal
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS
from .documents import DocumentError
from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_statement_text import original_resource_quote
from .resource_table_binding import Span, column_spans_overlap, is_numbered_table_caption, layout_line_spans

RULE = "census-reported-group-lanes-v1"
_PAIRS = {"ndpr": ("Nd2O3", "Pr6O11"), "hree_dytb": ("Dy2O3", "Tb4O7")}
_NDPR_FORMULA = re.compile(r"NdPr\s*=\s*(?:Nd2O3\s*\+\s*Pr6O11|Pr6O11\s*\+\s*Nd2O3)", re.I)
_ELEMENT_DEFINITION = re.compile(r"•\s*Magnet Rare Earth Oxides \(MREO\) defined as Pr, Nd, Tb, Dy", re.I)
_NUMBER_UNIT = re.compile(rf"(?P<number>{NUMBER})\s*(?P<unit>ppm|kg/t)?", re.I)
_PAIRED_DISCLOSURE = re.compile(
    rf"(?P<value>{NUMBER}) ppm combined neodymium \(Nd2O3\) and praseodymium \(Pr6O11\)", re.I,
)
_MAGNET_MEMBERS = re.compile(
    r"The deposit contains valuable magnet REEs; neodymium \(Nd\), praseodymium \(Pr\), "
    r"dysprosium \(Dy\) and terbium \(Tb\),", re.I,
)


def _one(matches):
    items = tuple(matches)
    return items[0] if len(items) == 1 else None


def _line_anchor(document, spec):
    match = original_resource_quote(document, spec["page"], spec["quote"])
    if match and match.locator == spec["locator"]:
        return {"page": match.page, "quote": match.text, "locator": match.locator}
    return None


def _line_values(document, page, number):
    line = document.locate(page, line=number).text
    return layout_line_spans(line, page, number, disjoint=True)


def _lane(document, page, lane):
    heading_line, label = lane["heading"]
    unit = lane["unit"]
    inline_unit = label.endswith(f" ({unit})")
    if inline_unit:
        line = document.locate(page, line=heading_line).text
        found = _one(re.finditer(rf"(?<!\S){re.escape(label)}(?!\S)", line))
        heading = Span(page, heading_line, found.start() + 1, found.end(), label) if found else None
    else:
        heading = _one(span for span in _line_values(document, page, heading_line) if span.text == label)
    if heading is None:
        return None
    values = _line_values(document, page, lane["row"])
    value = _one(span for span in values if column_spans_overlap(span, heading))
    if not value or not (reading := _NUMBER_UNIT.fullmatch(value.text)):
        return None
    if unit_line := lane.get("unit_line"):
        portions = _line_values(document, page, unit_line)
        anchor = _one(span for span in portions if column_spans_overlap(span, value)
                      and column_spans_overlap(span, heading) and span.text.strip("()").casefold() == unit)
        if not anchor or reading["unit"]:
            return None
    elif reading["unit"] == unit:
        anchor = value
    elif not reading["unit"] and inline_unit:
        anchor = heading
    else:
        return None
    return reading["number"], heading, anchor, value


def _matched_parent(entries, binding):
    items = entries.get(binding["parent_field"], ())
    witness = binding["parent"]
    return _one(item for item in items if (item["evidence"].get("sha256"), item["evidence"].get("page"),
                item["evidence"].get("locator")) == (binding["source_sha256"], witness["page"],
                                                    witness.get("entry_locator", witness["locator"]))
                and item["scope"] == binding["scope"])


def _direct_classified(document, binding, parent, value):
    proof = parent["evidence"]
    raw = document.locate(value.physical_page, line=value.line).text
    if (binding["field"] != "ndpr" or binding["lane"]["heading"][1] != "NdPr (ppm)"
            or parent["category"] != "INFERRED_ONLY" or parent["basis"] != "TREO" or parent["raw_unit"] != "ppm"
            or " ".join(raw.split()) != proof["quote"]):
        return None
    definition = _line_anchor(document, binding["definition"])
    if definition and _NDPR_FORMULA.fullmatch(definition["quote"]):
        cutoff = proof.get("metadata", {}).get("reported_cutoff_evidence")
        return parent["category"], parent["statement_id"], parent["material"], {"group_definition": definition, "cutoff": cutoff}
    return None


def _equivalent_total(document, binding, parent, value):
    """Require the secondary table to repeat the original named cutoff and printed total."""
    reference = binding["parent"]
    original = _line_anchor(document, binding["parent_total"])
    if not original or not parent["statement_id"]:
        return None
    if reference["quote"].partition(": ")[2] != binding["caption"]["quote"].partition(": ")[2]:
        return None
    values = _line_values(document, value.physical_page, value.line)
    if " ".join(span.text for span in values if span != value) != original["quote"]:
        return None
    heading = binding["lane"]["heading"][1]
    cutoffs = reported_cutoff_values(reference["quote"])
    if (binding["field"] != "ndpr" or heading != "Nd2O3+Pr6O11" or values[0].text.casefold() != "total"
            or len(cutoffs) != 1):
        return None
    return "TOTAL", parent["statement_id"], "原報資源表品位", {"matching_parent_total": original, "cutoff": cutoffs[0]}


def _total_summary(document, binding, parent, value, number):
    total = _line_anchor(document, binding["parent_total"])
    definition = _line_anchor(document, binding["definition"])
    page = value.physical_page
    label = {"ndpr": "Pr-Nd", "hree_dytb": "Dy-Tb"}[binding["field"]]
    if (not total or not definition or not _ELEMENT_DEFINITION.fullmatch(definition["quote"])
            or binding["lane"]["heading"][1] != label):
        return None
    row = binding["total_row"]
    if (value.line != row + 2 or binding["lane"]["heading"][0] != row + 1
            or total["locator"] != f"PDF page {page}, line {row}" or parent["category"] != "TOTAL"):
        return None
    if not total["quote"].casefold().startswith("total "):
        return None
    # Confirm both same-unit component grades from the immediately preceding Total.
    components = [_lane(document, page, {"heading": (binding["grade_header"], species), "row": row,
                  "unit": "ppm", "unit_line": binding["grade_units"]}) for species in _PAIRS[binding["field"]]]
    if any(item is None for item in components):
        return None
    bounds = [reported_interval(item[0]) for item in components]
    _, low, high = reported_interval(number)
    if max(low, sum(item[1] for item in bounds)) > min(high, sum(item[2] for item in bounds)):
        return None
    links = [{"header": h.to_dict(), "unit": u.to_dict(), "value": v.to_dict()} for _, h, u, v in components]
    statement_id = digest([binding["source_sha256"], page, parent["scope"], total["locator"]])
    return "TOTAL", statement_id, "原報資源表品位", {"matching_parent_total": total, "component_grade_witnesses": links,
                                                   "group_definition": definition}


def _read_group(document, entries, binding):
    parent = _matched_parent(entries, binding)
    if not parent or not _line_anchor(document, binding["parent"]) or not (caption := _line_anchor(document, binding["caption"])):
        return None
    if not (reading := _lane(document, caption["page"], binding["lane"])):
        return None
    number, _, _, value = reading
    kind = binding["relationship"]
    if kind == "CLASSIFIED_ROW":
        relationship = _direct_classified(document, binding, parent, value)
    elif kind == "EQUIVALENT_TOTAL":
        relationship = _equivalent_total(document, binding, parent, value)
    elif kind == "TOTAL_SUMMARY":
        relationship = _total_summary(document, binding, parent, value, number)
    else:
        raise ValueError("Unsupported resource group relationship")
    if relationship:
        return parent, caption, reading, relationship
    return None


def _print_cells(document, panel, label, row, required):
    """Read distinct quantity lanes after an exact boundary and before the next table."""
    anchor = _line_anchor(document, panel["anchor"])
    page = panel["anchor"]["page"]
    header, units = panel["tiers"]
    lines = document.locate(page).text.splitlines()
    if not anchor or not panel["anchor_end"] < header < units < row <= len(lines):
        raise ValueError("Invalid resource group panel boundary")
    if any(is_numbered_table_caption(line) for line in lines[panel["anchor_end"]:row]):
        raise ValueError("Resource group panel crosses the next numbered table")
    if _line_values(document, page, row)[0].text.casefold() != label.casefold():
        raise ValueError("The component or aggregate row label differs")
    cells = [_lane(document, page, {"heading": (header, field), "unit_line": units, "unit": unit, "row": row})
             for field, unit in required]
    if any(cell is None for cell in cells) or len({cell[3] for cell in cells}) != len(cells):
        raise ValueError("Missing or overlapping resource group lanes")
    return {field: {"literal": cell[0], "header": cell[1].to_dict(), "unit": cell[2].to_dict(), "value": cell[3].to_dict()}
            for (field, _), cell in zip(required, cells, strict=True)}


def verify_printed_group(number, components, denominator=None):
    """Cross-check the as-reported aggregate at native printed precision."""
    point, low, high = reported_interval(number)
    bounds = [reported_interval(token) for token in components]
    if not bounds or any(component[1] < 0 for component in bounds):
        raise ValueError("The component grade is outside the physical domain")
    amin, amax = (sum(component[i] for component in bounds) for i in (1, 2))
    ceiling = 1_000_000
    if denominator is not None:
        _, dmin, dmax = reported_interval(denominator)
        if not 0 < dmin <= dmax <= 1_000_000 or amin > dmax:
            raise ValueError("The TREO denominator is outside the physical domain")
        amin, amax = 100 * amin / dmax, 100 * amax / dmin
        ceiling = 100
    if not 0 < point <= ceiling or max(amin, low) > min(amax, high):
        raise ValueError("The printed aggregate is inconsistent with its component grades")
    return format(low, "f"), format(high, "f")


def _declared_grade(document, binding, definition):
    match = _one(_PAIRED_DISCLOSURE.finditer(definition["quote"]))
    panel = binding["panels"][0]
    cutoff = reported_cutoff_values(panel["anchor"]["quote"])
    controls = [_line_anchor(document, anchor) for anchor in binding["control_anchors"]]
    if not match or len(cutoff) != 1 or any(proof is None for proof in controls):
        raise ValueError("Missing direct combined grade or matching estimate scope")
    primary, cover = controls
    cover_cutoff = reported_cutoff_values(cover["quote"])
    if (reported_cutoff_values(primary["quote"]) != cutoff or len(cover_cutoff) != 1
            or any(cover_cutoff[0][field] != cutoff[0][field] for field in ("kind", "amount", "unit", "analyte"))):
        raise ValueError("The reported grade and component tables use different cutoffs")
    row, label = binding["rows"][0]
    components = _print_cells(document, panel, label, row, [(member, "ppm") for member in _PAIRS["ndpr"]])
    literal = match["value"]
    interval = verify_printed_group(literal, [item["literal"] for item in components.values()])
    return literal, definition, interval, {"components": components, "cutoff": cutoff[0], "resource_controls": controls,
                                           "component_caption": panel["anchor"]}


def _declared_share(document, binding, definition):
    if not _MAGNET_MEMBERS.fullmatch(definition["quote"]):
        raise ValueError("The document does not identify the canonical magnet oxides")
    first, next_band = binding["panels"]
    cutoff = _line_anchor(document, binding["cutoff"])
    if not cutoff or len(reported_cutoff_values(cutoff["quote"])) != 1:
        raise ValueError("The resource table lacks an explicit cutoff witness")
    readings = {}
    for row, continuation, label in binding["rows"]:
        main = _print_cells(document, first, label, row,
                            (("MREO", "%treo"), ("TREO", "ppm"), ("Pr6O11", "ppm"), ("Nd2O3", "ppm")))
        extra = _print_cells(document, next_band, label, continuation, (("Dy2O3", "ppm"), ("Tb4O7", "ppm")))
        cells = {**main, **extra}
        literal = cells["MREO"]["literal"]
        interval = verify_printed_group(literal, [cells[member]["literal"] for member in MAGNET_OXIDE_SPECIES],
                                        cells["TREO"]["literal"])
        readings[label] = (literal, interval, cells)
    number, interval, cells = readings["Grand Total"]
    value = cells["MREO"]["value"]
    return number, {**value, "page": value["physical_page"], "quote": " ".join(document.locate(value["physical_page"], line=value["line"]).text.split())}, interval, {
        "cutoff": cutoff, "continuation_caption": next_band["anchor"],
        "row_reconciliation": {label: result[2] for label, result in readings.items()},
    }


def _crossfoot_facts(document, entries, binding):
    parent = _matched_parent(entries, binding)
    definition = _line_anchor(document, binding["definition"])
    if not parent or not parent["statement_id"] or not definition or not _line_anchor(document, binding["parent"]):
        return None
    if parent["category"] != binding["category"] or document.source_sha256 != binding["source_sha256"]:
        return None
    reading = _declared_grade if binding["field"] == "ndpr" else _declared_share
    return parent, definition, reading(document, binding, definition)


def _crossfoot_group_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    for binding in bindings:
        field = binding["field"]
        if binding["project_id"] != project.project_id or entries.get(field) or (edition := scoped.get(binding["source_sha256"])) is None:
            continue
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        document = survey.document(edition["sha256"]) if temporal and temporal.status == "ELIGIBLE" else None
        if document is None:
            continue
        try:
            result = _crossfoot_facts(document, entries, binding)
        except (DocumentError, IndexError, ValueError):
            continue
        if not result:
            continue
        parent, definition, (value, native, precision, details) = result
        proof = source_anchor(edition, page=native["page"], quote=native["quote"], locator=native["locator"],
                              rule=RULE, published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              parent_scope=parent["evidence"], group_definition=definition, display_only=True, **details, **timing)
        basis, unit, raw_unit, material = ("+".join(_PAIRS["ndpr"]), "ppm", "ppm", "WHOLE_ORE") if field == "ndpr" else (
            MREO_BASIS, "% of TREO", "%TREO", "REPORTED_TREO")
        yield field, value, proof, {"raw_value": value, "raw_unit": raw_unit, "unit": unit, "basis": basis, "material": material,
            "category": parent["category"], "scope": parent["scope"], "statement_date": parent["statement_date"],
            "statement_id": parent["statement_id"], "native_precision": precision}


def reported_group_lane_facts(entries, inputs, registered, scoped, survey, qualified, cutoff):
    spec = inputs.get("census_reported_group_lanes_v1")
    if spec is None:
        return
    if spec["schema"] != RULE:
        raise ValueError("Unsupported resource group lane schema")
    yield from _crossfoot_group_facts(entries, spec.get("crossfoot_bindings", ()), registered, scoped, survey, qualified, cutoff)
    for binding in spec["bindings"]:
        field, sha = binding["field"], binding["source_sha256"]
        if (binding["project_id"] != registered.project_id or entries.get(field)
                or (edition := scoped.get(sha)) is None):
            continue
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        document = survey.document(sha) if temporal and temporal.status == "ELIGIBLE" else None
        if document is None:
            continue
        try:
            result = _read_group(document, entries, binding)
        except (DocumentError, ValueError):
            continue
        if result is None:
            continue
        parent, caption, (number, heading, unit, value), (category, statement, material, relation) = result
        point, low, high = reported_interval(number)
        unit_label = binding["lane"]["unit"]
        if not 0 <= point <= {"kg/t": 1_000, "ppm": 1_000_000}[unit_label]:
            continue
        raw = document.locate(value.physical_page, line=value.line).text
        proof = source_anchor(edition, page=value.physical_page, quote=" ".join(raw.split()), locator=value.locator,
                              rule=RULE, temporal_decision_id=temporal.decision_id, published_at=temporal.publication_date or "",
                              caption=caption, parent_scope=parent["evidence"], header=heading.to_dict(),
                              unit_anchor=unit.to_dict(), **relation, **timing)
        yield field, number, proof, {"raw_value": number, "raw_unit": unit_label, "unit": unit_label, "basis": "+".join(_PAIRS[field]),
                                    "category": category, "scope": parent["scope"], "statement_date": parent["statement_date"],
                                    "statement_id": statement, "material": material,
                                    "native_precision": (format(low, "f"), format(high, "f"))}
