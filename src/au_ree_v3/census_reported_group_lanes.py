"""Bind reported two-oxide grades to an already witnessed Census resource statement."""

import re

from .census_display_evidence import source_anchor
from .census_native_magnet_groups import resource_group_temporal
from .documents import DocumentError
from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_statement_text import original_resource_quote
from .resource_table_binding import Span, column_spans_overlap, layout_line_spans

RULE = "census-reported-group-lanes-v1"
_PAIRS = {"ndpr": ("Nd2O3", "Pr6O11"), "hree_dytb": ("Dy2O3", "Tb4O7")}
_NDPR_FORMULA = re.compile(r"NdPr\s*=\s*(?:Nd2O3\s*\+\s*Pr6O11|Pr6O11\s*\+\s*Nd2O3)", re.I)
_ELEMENT_DEFINITION = re.compile(r"•\s*Magnet Rare Earth Oxides \(MREO\) defined as Pr, Nd, Tb, Dy", re.I)
_NUMBER_UNIT = re.compile(rf"(?P<number>{NUMBER})\s*(?P<unit>ppm|kg/t)?", re.I)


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


def reported_group_lane_facts(entries, inputs, registered, scoped, survey, qualified, cutoff):
    spec = inputs.get("census_reported_group_lanes_v1")
    if spec is None:
        return
    if spec["schema"] != RULE:
        raise ValueError("Unsupported resource group lane schema")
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
