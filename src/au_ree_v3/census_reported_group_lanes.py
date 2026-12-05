"""Bind reported aggregates to an already witnessed Census resource statement."""

import re
import unicodedata
from datetime import datetime
from decimal import Decimal

from .census_class_section_resources import (
    class_section_resource_facts, native_class_subtotal_facts, reaffirmed_contained_subtotal_facts,
    reported_contained_partition_facts,
)
from .census_combined_resource_grid import read_matching_combined_estimate, read_published_class_grade
from .census_display_evidence import source_anchor
from .census_native_magnet_groups import resource_group_temporal
from .census_public_disclosures import replay_public_disclosure
from .census_raster_resources import verify_resource_raster_precision
from .census_resource_compilation import resource_compilation_facts, stated_contained_summary_facts
from .census_resource_quantity_lanes import (
    CLASSIFIED_TREO_SUM, REPORTED_MI_MASS, RESOURCE_MASS_CLASSES, bound_line_anchor, classified_treo_subtotal,
    declared_ndpr_byproduct, read_classification_mass_lanes, read_line_spans, read_panel_cells, read_quantity_lane,
    unique_match, verify_printed_group,
)
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS
from .development import publication_calendar_date
from .documents import DocumentError
from .normalization import exact_unit_exponent, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_statement_text import original_resource_quote
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, layout_line_spans

RULE = "census-reported-group-lanes-v1"
_PAIRS = {"ndpr": ("Nd2O3", "Pr6O11"), "hree_dytb": ("Dy2O3", "Tb4O7")}
_NDPR_FORMULA = re.compile(r"NdPr\s*=\s*(?:Nd2O3\s*\+\s*Pr6O11|Pr6O11\s*\+\s*Nd2O3)", re.I)
_ELEMENT_DEFINITION = re.compile(r"•\s*Magnet Rare Earth Oxides \(MREO\) defined as Pr, Nd, Tb, Dy", re.I)
_PAIRED_DISCLOSURE = re.compile(
    rf"(?P<value>{NUMBER}) ppm combined neodymium \(Nd2O3\) and praseodymium \(Pr6O11\)", re.I,
)
_HM_NDPR_SHARE = re.compile(
    rf"The heavy mineral \(HM\) grade of the updated (?P<scope>[^.]+?) Mineral Resource is "
    rf"{NUMBER}% and includes (?P<treo>{NUMBER})% total rare earth oxides \(TREO\), comprising "
    rf"(?P<share>{NUMBER})% neodymium/praseodymium \(NdPr\) oxide\b", re.I,
)
_PUBLISHED_NDPR_SHARE = re.compile(
    rf"\bNdPr content represents an excellent (?P<share>{NUMBER})% of total contained TREO\b", re.I,
)
_MAGNET_NATIVE_GRADE = re.compile(
    rf"Magnet rare earth oxides \(Nd, Pr, Dy, Tb\) average (?P<grade>{NUMBER}) ppm\b", re.I,
)
_MAGNET_NATIVE_FLOOR = re.compile(
    rf"Magnetic Rare Earth Oxides \(MREO\) neodymium, praseodymium, dysprosium and terbium, as reported in "
    rf"Table (?P<table>\d+), which together contribute over (?P<floor>{NUMBER})% by weight of the total "
    r"rare earth oxide assemblage\.", re.I,
)
_REPORTED_DYTB_APPROXIMATION = re.compile(
    rf"\bdysprosium and terbium \(approximately (?P<share>{NUMBER})% of TREO combined\)", re.I,
)
_RESOURCE_TOTAL_SUMMARY = re.compile(
    rf"\btotal Mineral Resource estimate of (?P<mass>{NUMBER}) Mt at (?P<treo>{NUMBER}) ppm TREO\b"
    r".{1,360}?The Mineral Resource estimate was updated in (?P<year>\d{4}) and is summarised in Table (?P<table>\d+)\.",
    re.I,
)
_MAGNET_MEMBERS = re.compile(
    r"The deposit contains valuable magnet REEs; neodymium \(Nd\), praseodymium \(Pr\), "
    r"dysprosium \(Dy\) and terbium \(Tb\),", re.I,
)
_ESTIMATE_CITATION = re.compile(r"\d+ Refer ASX Announcement dated (\d{1,2} [A-Za-z]+ \d{4})\.", re.I)
_SUBTOTAL_CAPTION = re.compile(r"Table \d+: Updated (?P<subject>.+?) Mineral Resource Estimate by classification (?P<cutoff>.+)", re.I)
_CITED_CLASS_MASS = re.compile(
    rf"\bResource for (?P<subject>.+?) of (?P<total>{NUMBER})\s*Mt\s*@\s*(?P<grade>{NUMBER})% TREO"
    rf".{{0,160}}?[–—-]\s*including a Measured and Indicated Resource of (?P<mass>{NUMBER})\s*Mt"
    rf"\s*@\s*{NUMBER}% TREO \(ASX (?P<day>\d{{1,2}} [A-Za-z]+ \d{{4}})\)\.", re.I,
)
_CONTAINED_BYPRODUCT = re.compile(
    rf"Maiden JORC [\w -]+ Inferred Resource of (?P<ore>{NUMBER})\s*Mt at .+? using "
    rf"(?P<cutoff>{NUMBER})\s*(?P<unit>g/t|ppm) (?P<species>\w+) cut-off \([^)]+\) and "
    rf"(?P<grade>{NUMBER})\s*ppm Total Rare Earth Oxides \(TREOs?\) \((?P<contained>{NUMBER})\s*t of contained TREOs?\)\.", re.I,
)


def _matched_parent(entries, binding):
    items = entries.get(binding["parent_field"], ())
    witness = binding["parent"]
    return unique_match(item for item in items if (item["evidence"].get("sha256"), item["evidence"].get("page"),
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
    definition = bound_line_anchor(document, binding["definition"])
    if definition and _NDPR_FORMULA.fullmatch(definition["quote"]):
        cutoff = proof.get("metadata", {}).get("reported_cutoff_evidence")
        return parent["category"], parent["statement_id"], parent["material"], {"group_definition": definition, "cutoff": cutoff}
    return None


def _equivalent_total(document, binding, parent, value):
    """Require the secondary table to repeat the original named cutoff and printed total."""
    reference = binding["parent"]
    original = bound_line_anchor(document, binding["parent_total"])
    if not original or not parent["statement_id"]:
        return None
    if reference["quote"].partition(": ")[2] != binding["caption"]["quote"].partition(": ")[2]:
        return None
    values = read_line_spans(document, value.physical_page, value.line)
    if " ".join(span.text for span in values if span != value) != original["quote"]:
        return None
    heading = binding["lane"]["heading"][1]
    cutoffs = reported_cutoff_values(reference["quote"])
    if (binding["field"] != "ndpr" or heading != "Nd2O3+Pr6O11" or values[0].text.casefold() != "total"
            or len(cutoffs) != 1):
        return None
    return "TOTAL", parent["statement_id"], "原報資源表品位", {"matching_parent_total": original, "cutoff": cutoffs[0]}


def _total_summary(document, binding, parent, value, number):
    total = bound_line_anchor(document, binding["parent_total"])
    definition = bound_line_anchor(document, binding["definition"])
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
    components = [read_quantity_lane(document, page, {"heading": (binding["grade_header"], species), "row": row,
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
    if not parent or not bound_line_anchor(document, binding["parent"]) or not (caption := bound_line_anchor(document, binding["caption"])):
        return None
    if not (reading := read_quantity_lane(document, caption["page"], binding["lane"])):
        return None
    number, _, _, value = reading
    kind = binding["relationship"]
    if kind == "CLASSIFIED_ROW":
        relationship = _direct_classified(document, binding, parent, value)
    elif kind == "DECLARED_BYPRODUCT":
        relationship = declared_ndpr_byproduct(document, binding, parent, caption, value, entries)
    elif kind == "EQUIVALENT_TOTAL":
        relationship = _equivalent_total(document, binding, parent, value)
    elif kind == "TOTAL_SUMMARY":
        relationship = _total_summary(document, binding, parent, value, number)
    else:
        raise ValueError("Unsupported resource group relationship")
    if relationship:
        return parent, caption, reading, relationship
    return None


def _declared_grade(document, binding, definition):
    match = unique_match(_PAIRED_DISCLOSURE.finditer(definition["quote"]))
    panel = binding["panels"][0]
    cutoff = reported_cutoff_values(panel["anchor"]["quote"])
    controls = [bound_line_anchor(document, anchor) for anchor in binding["control_anchors"]]
    if not match or len(cutoff) != 1 or any(proof is None for proof in controls):
        raise ValueError("Missing direct combined grade or matching estimate scope")
    primary, cover = controls
    cover_cutoff = reported_cutoff_values(cover["quote"])
    if (reported_cutoff_values(primary["quote"]) != cutoff or len(cover_cutoff) != 1
            or any(cover_cutoff[0][field] != cutoff[0][field] for field in ("kind", "amount", "unit", "analyte"))):
        raise ValueError("The reported grade and component tables use different cutoffs")
    row, label = binding["rows"][0]
    components = read_panel_cells(document, panel, label, row, [(member, "ppm") for member in _PAIRS["ndpr"]])
    literal = match["value"]
    interval = verify_printed_group(literal, [item["literal"] for item in components.values()])
    return literal, definition, interval, {"components": components, "cutoff": cutoff[0], "resource_controls": controls,
                                           "component_caption": panel["anchor"]}


def _declared_share(document, binding, definition):
    if not _MAGNET_MEMBERS.fullmatch(definition["quote"]):
        raise ValueError("The document does not identify the canonical magnet oxides")
    first, next_band = binding["panels"]
    cutoff = bound_line_anchor(document, binding["cutoff"])
    if not cutoff or len(reported_cutoff_values(cutoff["quote"])) != 1:
        raise ValueError("The resource table lacks an explicit cutoff witness")
    readings = {}
    for row, continuation, label in binding["rows"]:
        main = read_panel_cells(document, first, label, row,
                            (("MREO", "%treo"), ("TREO", "ppm"), ("Pr6O11", "ppm"), ("Nd2O3", "ppm")))
        extra = read_panel_cells(document, next_band, label, continuation, (("Dy2O3", "ppm"), ("Tb4O7", "ppm")))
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


def _hm_ndpr_share(document, binding, definition, entries, parent):
    match = unique_match(_HM_NDPR_SHARE.finditer(definition["quote"]))
    caption, unit, cutoff = (bound_line_anchor(document, binding[k]) for k in ("parent", "shared_unit", "cutoff"))
    accepted_cutoff = unique_match(item for item in entries.get("mre_cutoff", ()) if
        (item["evidence"].get("sha256"), item["evidence"].get("locator"), item["statement_id"]) ==
        (binding["source_sha256"], binding["cutoff"]["locator"], parent["statement_id"]))
    accepted_date = unique_match(item for item in entries.get("mre_date", ()) if
        (item["evidence"].get("sha256"), item["statement_id"]) ==
        (binding["source_sha256"], parent["statement_id"]) and item["statement_date"])
    if not match or not caption or not unit or not cutoff or not accepted_cutoff or not accepted_date:
        raise ValueError("Missing a direct NdPr share, scope, units or cutoff")
    if not re.search(rf"\b{re.escape(match['scope'])}\b", caption["quote"], re.I) or "% of Total HM" not in unit["quote"]:
        raise ValueError("The printed NdPr share and the component table must name the same resource and basis")
    page = caption["page"]
    heading_line, row = binding["heading_line"], binding["total_row"]
    caption_line, unit_line, cutoff_line = (int(anchor["locator"].rsplit(" ", 1)[-1]) for anchor in (caption, unit, cutoff))
    lines = document.locate(page).text.splitlines()
    if (page != unit["page"] or page != cutoff["page"] or not caption_line < unit_line < heading_line < row < cutoff_line <= len(lines)
            or any(is_numbered_table_caption(line) for line in lines[caption_line:cutoff_line])):
        raise ValueError("The units, components and cutoff must share one resource table")
    headings, values, units = (read_line_spans(document, page, line) for line in (heading_line, row, unit_line))
    band = unique_match(span for span in units if span.text == "% of Total HM")
    if not band or not values or values[0].text != "Total":
        raise ValueError("Missing the linked total row and shared heavy-mineral basis")
    components = {}
    for label in (*_PAIRS["ndpr"], "TREO"):
        heading = unique_match(span for span in headings if span.text == label and span.start_column > band.start_column)
        reading = unique_match(span for span in values if heading and column_spans_overlap(span, heading))
        if not reading or not re.fullmatch(NUMBER, reading.text):
            raise ValueError("Missing or ambiguous original oxide cell")
        components[label] = {"literal": reading.text, "header": heading.to_dict(), "value": reading.to_dict()}
    if len({cell["value"]["locator"] for cell in components.values()}) != len(components) or components["TREO"]["literal"] != match["treo"]:
        raise ValueError("The published profile does not reconcile with the original total row")
    interval = verify_printed_group(match["share"], [components[part]["literal"] for part in _PAIRS["ndpr"]], match["treo"])
    return match["share"], definition, interval, {
        "components": components, "cutoff": cutoff, "shared_unit": unit,
        "estimate_date_witness": accepted_date["evidence"], "bound_estimate_date": accepted_date["statement_date"],
    }


def _crossfoot_facts(document, entries, binding):
    parent = _matched_parent(entries, binding)
    definition = bound_line_anchor(document, binding["definition"])
    if not parent or not parent["statement_id"] or not definition or not bound_line_anchor(document, binding["parent"]):
        return None
    if parent["category"] != binding["category"] or document.source_sha256 != binding["source_sha256"]:
        return None
    if binding.get("quantity") == "HM_NDPR_SHARE_OF_TREO":
        return parent, definition, _hm_ndpr_share(document, binding, definition, entries, parent)
    else:
        reading = _declared_grade if binding["field"] == "ndpr" else _declared_share
    return parent, definition, reading(document, binding, definition)


def _material_mass(document, panel, row):
    page = panel["anchor"]["page"]
    header, unit_line = panel["tiers"]
    label = unique_match(span for span in read_line_spans(document, page, header) if span.text == "Material")
    unit = unique_match(span for span in read_line_spans(document, page, unit_line)
                if label and span.text == "Mt" and column_spans_overlap(span, label))
    value = unique_match(span for span in read_line_spans(document, page, row)
                 if label and column_spans_overlap(span, label) and re.fullmatch(NUMBER, span.text))
    if not unit or not value:
        raise ValueError("Missing original resource tonnage in the material column")
    return {"literal": value.text, "header": label.to_dict(), "unit": unit.to_dict(), "value": value.to_dict()}


def _matching_continued_total(document, panels, rows, labels):
    grids = []
    for panel, row, label in zip(panels, rows, labels, strict=True):
        anchor = bound_line_anchor(document, panel["anchor"])
        header, unit = panel["tiers"]
        if not anchor or not panel["anchor_end"] < header < unit < row:
            raise ValueError("Missing the original continuation panel")
        lines = document.locate(anchor["page"]).text.splitlines()
        if row > len(lines) or any(is_numbered_table_caption(line) for line in lines[panel["anchor_end"]:row]):
            raise ValueError("Continuation crosses the original table boundary")
        tier, units, values = [tuple(span.text for span in read_line_spans(document, anchor["page"], n))
                               for n in (header, unit, row)]
        if not values or values[0] != label or not len(tier) == len(units) == len(values):
            raise ValueError("Missing the original continuation total row")
        grids.append((tier[1:], units[1:], values[1:]))
    return grids[0] == grids[1]


def _same_resource_summary(document, pin, binding, rows):
    summary = bound_line_anchor(document, pin["estimate_summary"])
    named = unique_match(_RESOURCE_TOTAL_SUMMARY.finditer(summary["quote"])) if summary else None
    first, second = pin["panels"]
    if not named or not re.match(rf"Table {re.escape(named['table'])}\b", first["anchor"]["quote"], re.I):
        raise ValueError("Missing a scoped estimate summary and its numbered resource table")
    if not re.search(rf"\b{re.escape(named['year'])}\b", binding["parent"]["quote"]):
        raise ValueError("The resource tables must report the same estimate year")
    first_row, second_row, label = pin["total_rows"]
    original = read_panel_cells(document, first, label, first_row,
                            (("TREO", "ppm"), ("Nd2O3", "ppm"), ("Pr6O11", "ppm")))
    original["Material"] = _material_mass(document, first, first_row)
    full_row, continued_row, total_label = binding["rows"][-1]
    comparable = {**rows[total_label], "Material": _material_mass(document, binding["panels"][0], full_row)}
    if (original["Material"]["literal"], original["TREO"]["literal"]) != (named["mass"], named["treo"]) or any(
        original[species]["literal"] != comparable[species]["literal"] for species in original
    ) or not _matching_continued_total(document, (second, binding["panels"][1]),
                                       (second_row, continued_row), (label, total_label)):
        raise ValueError("The printed resource totals and component grades differ")
    original.update({species: comparable[species] for species in _PAIRS["hree_dytb"]})
    return summary, original, named["year"]


def _reported_dytb_approximation(document, binding, details):
    pin = binding["dytb_approximation"]
    original = bound_line_anchor(document, pin["approximation"])
    match = unique_match(_REPORTED_DYTB_APPROXIMATION.finditer(original["quote"])) if original else None
    summary, components, year = _same_resource_summary(document, pin, binding, details["row_reconciliation"])
    if not match or original["page"] != summary["page"]:
        raise ValueError("The original approximation must be in the same resource summary")
    token = match["share"]
    checked_interval = verify_printed_group(token, [components[species]["literal"] for species in _PAIRS["hree_dytb"]],
                                           components["TREO"]["literal"])
    return token, original, {
        "paired_oxide_grade_witnesses": components, "reported_context_witness": summary, "cutoff": details["cutoff"],
        "table_reference": pin["panels"][0]["anchor"], "matching_estimate_table": binding["parent"],
        "approximation_cross_check_interval": checked_interval, "reported_estimate_year": year,
    }


def _dytb_approximation_fact(document, binding, details, edition, temporal, parent, timing):
    try:
        token, original, witnesses = _reported_dytb_approximation(document, binding, details)
    except (DocumentError, IndexError, ValueError):
        return None
    trace = source_anchor(edition, **original, rule=RULE, published_at=temporal.publication_date or "",
                          temporal_decision_id=temporal.decision_id, parent_scope=parent["evidence"],
                          display_only=True, **witnesses, **timing)
    return "hree_dytb", f"≈{token}", trace, {
        "raw_value": f"approximately {token}", "raw_unit": "%", "unit": "% of TREO",
        "basis": "+".join(_PAIRS["hree_dytb"]), "material": "REPORTED_TREO",
        "category": parent["category"], "scope": parent["scope"], "statement_id": parent["statement_id"],
        "statement_date": witnesses["reported_estimate_year"], "date_basis": "REPORTED_ESTIMATE_YEAR",
    }


def _magnet_in_situ_grade(document, binding, primary, definition, accepted_cutoff):
    published = unique_match(_MAGNET_NATIVE_GRADE.finditer(definition["quote"]))
    report_table = bound_line_anchor(document, binding["report_table"])
    table_total = bound_line_anchor(document, binding["report_total"])
    reported_row = bound_line_anchor(document, binding["reported_row"])
    material = bound_line_anchor(document, binding["material"])
    if not all((published, report_table, table_total, reported_row, material)):
        raise ValueError("Missing a native magnet grade or its associated resource anchors")
    threshold = accepted_cutoff["metadata"]["cutoff"]
    threshold_text = " ".join(re.escape(threshold[k]) for k in ("amount", "unit", "analyte"))
    if (not re.search(rf"\bat a {threshold_text} lower cut-off grade\.$", report_table["quote"], re.I)
            or "reported in situ" not in material["quote"]):
        raise ValueError("The original grade must retain the accepted resource cutoff and in-situ basis")
    if not report_table["page"] == table_total["page"] == reported_row["page"] == material["page"] == definition["page"]:
        raise ValueError("The grade and summary must refer to the same resource table")
    original = unique_match(re.finditer(rf"^Magnet REO \(MagREO\) (?P<grade>{NUMBER}) ppm {NUMBER}$", reported_row["quote"]))
    mass = unique_match(re.finditer(rf"^Total Mineral Resource: (?P<mass>{NUMBER}) Mt Grade Contained tonnes$", table_total["quote"]))
    total = binding["primary_total_row"]
    panel = binding["primary_panel"]
    cells = read_panel_cells(document, panel, "Total", total, (("Magreo", "ppm"), ("Tonnes", "000")))
    _, low, high = reported_interval(mass["mass"]) if mass else (None, None, None)
    if (not original or not mass or original["grade"] != published["grade"] or original["grade"] != cells["Magreo"]["literal"]
            or not low <= reported_interval(cells["Tonnes"]["literal"])[0] / 1000 <= high
            or accepted_cutoff["metadata"].get("table_reference") != primary):
        raise ValueError("The signed resource statement and its original grade summary differ")
    token = published["grade"]
    _, low, high = reported_interval(token)
    return token, token, "ppm", "ppm", "WHOLE_ORE", {
        "table_reference": report_table, "reported_context_witness": reported_row, "reported_cutoff_witness": accepted_cutoff,
        "same_statement_total": table_total, "in_situ_basis": material, "signed_total_cells": cells,
    }, (format(low, "f"), format(high, "f"))


def _magnet_assay_lanes(document, panel, table, *, row=None, category="Total"):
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


def _magnet_in_situ_floor(document, binding, primary, definition, accepted_cutoff):
    reported = unique_match(_MAGNET_NATIVE_FLOOR.finditer(definition["quote"]))
    panel = binding["paired_panel"]
    table = bound_line_anchor(document, panel["anchor"])
    title = re.compile(r"^Table (?P<id>\d+): (?P<scope>.+?) (?:Mineral Resource|Magnet Rare Earth assemblage) "
                       r"at (?P<cutoff>\d+(?:\.\d+)?)% cut-off[,;] for full results refer to Appendix (?P<appendix>\d+)\.$", re.I)
    related = title.fullmatch(table["quote"]) if table else None
    official = title.fullmatch(primary["quote"])
    if not all((reported, related, official)) or reported["table"] != related["id"]:
        raise ValueError("The original resource summary must refer to its in-situ grade table")
    keys = ("scope", "cutoff", "appendix")
    if any(related[k].casefold() != official[k].casefold() for k in keys) or definition["page"] != table["page"]:
        raise ValueError("The two original tables have different resource scopes or cutoffs")
    cutoff = accepted_cutoff["metadata"]["cutoff"]
    appendix = bound_line_anchor(document, binding["appendix"])
    appendix_heading = f"Appendix {related['appendix']}: {related['scope']} "
    if (not appendix or not appendix["quote"].casefold().startswith(appendix_heading.casefold())
            or appendix["page"] != accepted_cutoff["page"]
            or Decimal(related["cutoff"]) != Decimal(cutoff["amount"]) or cutoff["unit"] != "%"
            or cutoff["analyte"] != "total heavy minerals (HM)"):
        raise ValueError("The original cutoff must agree with the resource appendix")
    species, values = _magnet_assay_lanes(document, panel, table)
    mass, hm = binding["parent_total_row"], binding["parent_panel"]
    parent_cells = read_panel_cells(document, hm, "Total", mass, (("Tonnes", "mt"), ("Total HM", "%")))
    if [values[n].text for n in (1, 2)] != [parent_cells[key]["literal"] for key in ("Tonnes", "Total HM")]:
        raise ValueError("The original total tonnage or heavy mineral grade differs")
    point = Decimal(reported["floor"])
    _, treo_low, treo_high = reported_interval(values[-1].text)
    ppm = [reported_interval(values[n].text) for n in (4, 6, 8, 10)]
    shares = [reported_interval(values[n].text.removesuffix("%")) for n in (5, 7, 9, 11)]
    share_low = sum(s[1] for s in shares)
    if not 0 < point < share_low <= 100 or not 0 < treo_low or 100 * sum(x[1] for x in ppm) <= point * treo_high:
        raise ValueError("The original ppm and percentage lanes do not both support the reported lower bound")
    if any(100 * p[1] > share[2] * treo_high or 100 * p[2] < share[1] * treo_low
           for p, share in zip(ppm, shares, strict=True)):
        raise ValueError("A printed component disagrees with its share of TREO")
    return f">{reported['floor']}", f"over {reported['floor']}", "% of TREO", "%", "REPORTED_TREO", {
        "table_reference": table, "reported_cutoff_witness": accepted_cutoff, "original_in_situ_row": [v.to_dict() for v in values],
        "same_resource_total": parent_cells, "appendix_anchor": appendix,
        "magnet_components": {name: {"ppm": values[n].to_dict(), "share": values[n+1].to_dict()}
                              for name, n in zip(species, (4, 6, 8, 10), strict=True)},
    }, None


def _published_magnet_inputs(document, entries, binding):
    parent = _matched_parent(entries, binding)
    primary = bound_line_anchor(document, binding["parent"])
    definition = bound_line_anchor(document, binding["definition"])
    cutoff = bound_line_anchor(document, binding["cutoff"])
    if not all((parent, primary, definition, cutoff)):
        return None
    accepted = unique_match(item for item in entries.get("mre_cutoff", ()) if
                    (item["evidence"].get("sha256"), item["evidence"].get("locator"), item["scope"]) ==
                    (binding["source_sha256"], cutoff["locator"], binding["cutoff_scope"]))
    if not accepted:
        return None
    read = {"IN_SITU_PPM": _magnet_in_situ_grade, "IN_SITU_TREO_FLOOR": _magnet_in_situ_floor}[binding["quantity"]]
    return parent, definition, read(document, binding, primary, definition, accepted["evidence"])


def _inferred_in_situ_grade(document, entries, binding, details, temporal):
    """Read the native ppm lane only when it matches the selected Inferred tonnage."""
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
    pin, table = binding["inferred"], details["table_reference"]
    heading = bound_line_anchor(document, pin["in_situ_heading"])
    if not heading or (heading["page"], heading["quote"]) != (table["page"], "In-Situ Grades – Magnetic Rare Earth Oxides"):
        return None
    _, lanes = _magnet_assay_lanes(document, binding["paired_panel"], table, row=pin["paired_row"], category="Inferred")
    class_row = read_panel_cells(document, binding["parent_panel"], "Inferred", pin["parent_row"],
                                 (("Tonnes", "mt"), ("Total HM", "%")))
    if ([lanes[1].text, lanes[2].text] != [class_row[key]["literal"] for key in ("Tonnes", "Total HM")]
            or lanes[1].text != selected["raw_value"] or not re.fullmatch(NUMBER, lanes[-1].text)):
        return None
    return lanes[-1], selected, class_row, heading


def _published_magnet_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    for binding in bindings:
        needs_grade = binding.get("inferred") and not entries.get("inf_treo_grade")
        if ((entries.get("magnet_reo") and not needs_grade) or binding["project_id"] != project.project_id
                or (edition := scoped.get(binding["source_sha256"])) is None):
            continue
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        document = survey.document(edition["sha256"]) if temporal and temporal.status == "ELIGIBLE" else None
        if document is None:
            continue
        try:
            result = _published_magnet_inputs(document, entries, binding)
        except (DocumentError, IndexError, ValueError):
            continue
        if not result:
            continue
        parent, native, (value, raw_value, unit, raw_unit, material, details, precision) = result
        try:
            classified = _inferred_in_situ_grade(document, entries, binding, details, temporal) if needs_grade else None
        except (DocumentError, IndexError, ValueError):
            classified = None
        if classified:
            span, selected, class_row, heading = classified
            grade = span.text
            _, low, high = reported_interval(grade)
            proof = source_anchor(edition, page=span.physical_page, locator=span.locator, quote=grade, rule=RULE,
                                  published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                                  class_row=class_row, native_value=span.to_dict(), in_situ_heading=heading,
                                  ore_witness=selected["evidence"], display_only=True, **details, **timing)
            context = {key: selected[key] for key in ("category", "scope", "statement_id", "statement_date", "material")}
            yield "inf_treo_grade", grade, proof, {**context, "basis": "TREO", "unit": "ppm", "raw_unit": "ppm",
                                                   "raw_value": grade, "native_precision": (format(low, "f"), format(high, "f"))}
        if entries.get("magnet_reo"):
            continue
        proof = source_anchor(edition, **native, rule=RULE, published_at=temporal.publication_date or "",
                              temporal_decision_id=temporal.decision_id, parent_scope=parent["evidence"],
                              display_only=True, **details, **timing)
        fields = {"raw_value": raw_value, "raw_unit": raw_unit, "unit": unit, "basis": MREO_BASIS, "material": material,
                  "category": "TOTAL", "scope": parent["scope"], "statement_date": parent["statement_date"],
                  "statement_id": parent["statement_id"] or digest([edition["sha256"], parent["evidence"]["locator"], "TOTAL"])}
        date = unique_match(item for item in entries.get("mre_date", ()) if item["evidence"].get("sha256") == edition["sha256"]
                    and (item["statement_id"], item["scope"]) == (parent["statement_id"], parent["scope"]))
        if date and date.get("date_basis"):
            fields.update(statement_date=date["statement_date"], date_basis=date["date_basis"])
        if precision:
            fields["native_precision"] = precision
        yield "magnet_reo", value, proof, fields


def _read_ndpr_share(original, selected, binding, date):
    claim, oxide, denominator = (bound_line_anchor(original, binding[key]) for key in ("claim", "oxide_context", "treo_basis"))
    if not all((claim, oxide, denominator)) or oxide["page"] != claim["page"]:
        raise ValueError("Missing publisher evidence for the original share and its material basis")
    quoted = unique_match(_PUBLISHED_NDPR_SHARE.finditer(claim["quote"]))
    if not quoted or "contained NdPr oxide" not in oxide["quote"] or not denominator["quote"].startswith("2. TREO (ppm) includes:"):
        raise ValueError("The original number must be an NdPr oxide share of TREO")
    if not all(species in denominator["quote"] for species in (*_PAIRS["ndpr"], "+ Y2O3")):
        raise ValueError("The TREO denominator must retain the original yttrium and oxide convention")
    headings, rows, original_date, citation = read_matching_combined_estimate(original, selected, binding, date)
    total = rows["Total"]
    if denominator["page"] != headings[0]["page"]:
        raise ValueError("The definition must follow the original resource grid")
    token = quoted["share"]
    precision = verify_printed_group(token, [total[name]["text"] for name in _PAIRS["ndpr"]], total["TREO + Y2O3"]["text"])
    return token, claim, precision, {
        "original_day": original_date, "restatement_date": citation, "table_reference": headings[0],
        "selected_estimate_table": headings[1], "oxide_context": oxide, "treo_definition": denominator,
        "original_total": total,
    }


def _published_combined_contexts(entries, bindings, project, scoped, survey, qualified, cutoff):
    for binding in bindings:
        if binding["project_id"] != project.project_id or not (parent := _matched_parent(entries, binding)):
            continue
        original = scoped.get(binding["original_sha256"])
        selected = scoped.get(binding["source_sha256"])
        date = unique_match(item for item in entries.get("mre_date", ()) if item["scope"] == parent["scope"]
                    and item["statement_id"] == parent["statement_id"] and item["evidence"].get("sha256") == binding["source_sha256"])
        if not all((original, selected, date)) or date.get("date_basis") != "PUBLICATION_UPPER_BOUND":
            continue
        published, original_timing = resource_group_temporal(original, survey, qualified, cutoff)
        restated, selected_timing = resource_group_temporal(selected, survey, qualified, cutoff)
        if not published or published.status != "ELIGIBLE" or not restated or restated.status != "ELIGIBLE":
            continue
        current, earlier = (survey.document(edition["sha256"]) for edition in (selected, original))
        if not current or not earlier:
            continue
        yield binding, parent, original, selected, date, published, restated, earlier, current, original_timing, selected_timing


def _published_ndpr_shares(entries, contexts):
    if entries.get("ndpr"):
        return
    for binding, parent, original, selected, date, published, restated, earlier, current, original_timing, selected_timing in contexts:
        try:
            share, native, precision, proof_fields = _read_ndpr_share(earlier, current, binding, date["statement_date"])
        except (DocumentError, IndexError, ValueError):
            continue
        proof = source_anchor(original, **native, rule=RULE, published_at=published.publication_date or "",
                              temporal_decision_id=published.decision_id, parent_scope=parent["evidence"], display_only=True,
                              restated_source={"sha256": selected["sha256"], "temporal_decision_id": restated.decision_id,
                                               **selected_timing}, **proof_fields, **original_timing)
        yield "ndpr", share, proof, {"raw_value": share, "raw_unit": "%", "unit": "% of TREO (incl. Y₂O₃)",
            "basis": "+".join(_PAIRS["ndpr"]), "material": "REPORTED_TREO", "category": "INDICATED_INFERRED_TOTAL",
            "scope": parent["scope"], "statement_id": parent["statement_id"], "statement_date": date["statement_date"],
            "date_basis": date["date_basis"], "native_precision": precision}

def _published_classified_treo_grade(entries, contexts, prefix, classification, row_offset):
    field = f"{prefix}_treo_grade"
    if entries.get(field):
        return
    named_class = classification.casefold()
    ore = unique_match(entries.get(f"{prefix}_ore_mt", ()))
    if not ore or ore["category"] != f"{classification.upper()}_ONLY" or ore["raw_unit"] != "Mt" or not ore["statement_id"]:
        return
    for binding, parent, original, selected, date, published, restated, earlier, current, original_timing, selected_timing in contexts:
        if not binding.get(f"display_{named_class}_treo_grade") or ore["scope"] != parent["scope"]:
            continue
        evidence = ore["evidence"]
        if (evidence.get("sha256"), evidence["metadata"].get("temporal_decision_id")) != (selected["sha256"], restated.decision_id):
            continue
        panel = binding["selected_panel"]
        page, line = panel["anchor"]["page"], panel["rows"][0] + row_offset
        if evidence["page"] != page or not evidence["locator"].startswith(f"PDF page {page}, line {line}, columns "):
            continue
        try:
            amount, mass, witnesses = read_published_class_grade(earlier, current, binding, date["statement_date"], classification)
            if Decimal(ore["raw_value"]) != Decimal(mass["text"]):
                continue
            _, low, high = reported_interval(amount["text"])
        except (DocumentError, IndexError, KeyError, ValueError):
            continue
        row = earlier.locate(amount["physical_page"], line=amount["line"]).text
        proof = source_anchor(original, page=amount["physical_page"], locator=amount["locator"], quote=" ".join(row.split()),
                              rule=RULE, published_at=date["statement_date"], temporal_decision_id=published.decision_id,
                              restated_source={"sha256": selected["sha256"], "temporal_decision_id": restated.decision_id, **selected_timing},
                              display_only=True, **witnesses, **original_timing)
        context = {key: ore[key] for key in ("category", "material", "scope", "statement_id")}
        yield field, amount["text"], proof, {
            **context, "unit": "ppm", "raw_unit": "ppm", "raw_value": amount["text"], "basis": "TREO",
            "statement_date": date["statement_date"], "date_basis": date["date_basis"],
            "native_precision": [format(low, "f"), format(high, "f")],
        }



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
        if binding.get("quantity") == "HM_NDPR_SHARE_OF_TREO":
            basis, unit, raw_unit, material = "+".join(_PAIRS["ndpr"]), "% of TREO", "%", "REPORTED_TREO"
            details_category = "TOTAL"
        else:
            details_category = parent["category"]
        yield field, value, proof, {"raw_value": value, "raw_unit": raw_unit, "unit": unit, "basis": basis, "material": material,
            "category": details_category, "scope": parent["scope"],
            "statement_date": details.get("bound_estimate_date", parent["statement_date"]),
            "statement_id": parent["statement_id"], "native_precision": precision}
        if binding.get("dytb_approximation") and not entries.get("hree_dytb"):
            if pair_fact := _dytb_approximation_fact(document, binding, details, edition, temporal, parent, timing):
                yield pair_fact


def _subtotal_parent(entries, scoped, survey, qualified, binding):
    bound = binding["parent"]
    parent = _matched_parent(entries, {**binding, "source_sha256": bound["sha256"]})
    edition = scoped.get(bound["sha256"])
    proof = parent["evidence"] if parent else {}
    temporal, _ = resource_group_temporal(edition, survey, qualified, None) if edition else (None, {})
    if (not parent or not temporal or temporal.status != "ELIGIBLE"
            or temporal.decision_id != proof["metadata"].get("temporal_decision_id")
            or (parent["category"], parent["material"], parent["unit"]) != ("INFERRED_ONLY", "WHOLE_ORE", "Mt")
            or not parent["statement_id"] or not (date := proof["metadata"].get("estimate_date_anchor"))):
        return None
    table = {key: date[key] for key in ("page", "quote", "locator")}
    cutoff = unique_match(item["evidence"] for item in entries.get("mre_cutoff", ()) if
                  item["evidence"].get("sha256") == bound["sha256"] and
                  item["evidence"]["metadata"].get("temporal_decision_id") == temporal.decision_id and
                  item["evidence"]["metadata"].get("table_reference") == table)
    return (parent, cutoff) if cutoff else None


def _reported_class_subtotal(document, binding, parent, cutoff):
    summary, caption, citation = (bound_line_anchor(document, binding[key]) for key in ("summary", "caption", "citation"))
    match = REPORTED_MI_MASS.match(summary["quote"]) if summary else None
    date = _ESTIMATE_CITATION.fullmatch(citation["quote"]) if citation else None
    table = _SUBTOTAL_CAPTION.fullmatch(caption["quote"]) if caption else None
    threshold = cutoff["metadata"]["cutoff"]
    material_cutoff = (rf"at a {re.escape(threshold['amount'])}\s*{re.escape(threshold['unit'])}\s+"
                       rf"{re.escape(threshold['analyte'])} lower cut-off grade\.")
    if (not match or match["approximate"] or not date or not table or publication_calendar_date(date[1]) != parent["statement_date"]
            or not re.fullmatch(material_cutoff, table["cutoff"], re.I)):
        return None
    subject = re.escape(table["subject"])
    original_total = re.search(rf"\bEstimate for {subject} of (?P<mass>{NUMBER}) Mt at\b", cutoff["quote"], re.I)
    if not original_total or not re.search(rf"(?<!\w){subject}(?!\w)", parent["scope"], re.I):
        return None
    masses = read_classification_mass_lanes(document, caption, binding["header_line"], binding["rows"], summary)
    _, lower, upper = reported_interval(masses["Inferred"]["number"])
    if (not lower <= reported_interval(parent["value"])[0] <= upper
            or reported_interval(masses["Total"]["number"])[0] != reported_interval(original_total["mass"])[0]):
        return None
    number = match["mass"]
    components = [masses[name]["number"] for name in RESOURCE_MASS_CLASSES[:3]]
    precision = verify_printed_group(number, components[:2], ceiling=None)
    verify_printed_group(masses["Total"]["number"], components, ceiling=None)
    return number, summary, precision, {"table_caption": caption, "classification_masses": masses,
                                        "estimate_citation": citation, "cutoff_witness": cutoff}


def _reported_class_subtotal_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    if entries.get("mi_ore_mt") or not cutoff:
        return
    for binding in bindings:
        pin = binding["report"]
        if binding["project_id"] != project.project_id or pin["ticker"] != project.listing_code:
            continue
        try:
            context = _subtotal_parent(entries, scoped, survey, qualified, binding)
            if not context:
                continue
            parent, threshold = context
            edition, temporal = replay_public_disclosure(pin, survey, cutoff)
            document = survey.cache.pdf(survey.cas.read(edition["sha256"]), edition["sha256"])
            result = _reported_class_subtotal(document, binding, parent, threshold)
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        if not result:
            continue
        value, native, precision, details = result
        proof = source_anchor(edition, **native, rule=RULE, published_at=temporal.publication_date,
                              temporal_decision_id=temporal.decision_id, parent_scope=parent["evidence"],
                              display_only=True, **details)
        yield "mi_ore_mt", value, proof, {"raw_value": value, "raw_unit": "Mt", "unit": "Mt", "basis": "ORE",
            "material": "WHOLE_ORE", "category": "MEASURED_INDICATED_TOTAL", "scope": parent["scope"],
            "statement_date": parent["statement_date"], "statement_id": parent["statement_id"], "native_precision": precision}


def read_cited_class_mass(document, binding, first_publication):
    """Corroborate an explicit aggregate against distinct class subtotals in the same edition."""
    citation = bound_line_anchor(document, binding["citation"])
    disclosure = _CITED_CLASS_MASS.search(citation["quote"]) if citation else None
    if not disclosure or disclosure["subject"] != binding["citation_subject"]:
        raise ValueError("The citation does not identify the original estimate release")
    day = disclosure["day"]
    published = datetime.strptime(day, "%d %b %Y").date().isoformat() if len(day.split()[1]) == 3 else publication_calendar_date(day)
    if published != first_publication:
        raise ValueError("The cited release date differs from the bound statement")
    panel = binding["panel"]
    page = panel["anchor"]["page"]
    measured, indicated, inferred, total = binding["rows"]
    if not measured < indicated < inferred < total:
        raise ValueError("Class subtotals must be distinct and precede the total")
    components = {}
    for label, row in zip(RESOURCE_MASS_CLASSES[:3], (measured, indicated, inferred), strict=True):
        spans = read_line_spans(document, page, row)
        if len(spans) < 2 or spans[1].text.casefold() != "subtotal":
            raise ValueError("A geology subrow cannot corroborate a class subtotal")
        components[label] = read_panel_cells(document, panel, label, row, [("Tonnes", "Mt")])["Tonnes"]
    all_classes = read_panel_cells(document, panel, "Total", total, [("Tonnes", "Mt"), ("TREO", "%")])
    if (Decimal(disclosure["total"].replace(",", "")), Decimal(disclosure["grade"])) != tuple(
            Decimal(all_classes[field]["literal"].replace(",", "")) for field in ("Tonnes", "TREO")):
        raise ValueError("The citation does not reproduce the selected cutoff's total and grade")
    masses = [item["literal"] for item in components.values()]
    verify_printed_group(all_classes["Tonnes"]["literal"], masses, ceiling=None)
    precision = verify_printed_group(disclosure["mass"], masses[:2], ceiling=None)
    return disclosure["mass"], precision, {**citation, "component_masses": components, "estimate_total": all_classes}


def read_classified_contained_treo(document, panel, rows):
    """Read a balanced mineral-resource partition with unambiguous printed TREO tonnes."""
    if tuple(rows) != tuple(sorted(set(rows))) or len(rows) != len(RESOURCE_MASS_CLASSES):
        raise ValueError("An ordered, distinct set of classification rows is required")
    readings = {}
    for label, row in zip(RESOURCE_MASS_CLASSES, rows, strict=True):
        cells = read_panel_cells(document, panel, label, row, [("Tonnes", "Mt"), ("TREO", "%"), ("Contained", "t")])
        labels = read_line_spans(document, panel["anchor"]["page"], row)
        if label != "Total" and (len(labels) < 2 or labels[1].text.casefold() != "subtotal"):
            raise ValueError("Contained mass requires a full JORC category subtotal")
        token = cells["Contained"]["literal"].replace(",", "")
        if not token.isdecimal() or int(token) <= 0:
            raise ValueError("This profile requires positive integer tonnes")
        point, low, high = reported_interval(token, significant_figures=len(token.rstrip("0")))
        _, ore_low, ore_high = reported_interval(cells["Tonnes"]["literal"])
        _, grade_low, grade_high = reported_interval(cells["TREO"]["literal"])
        if max(low, ore_low * grade_low * 10_000) > min(high, ore_high * grade_high * 10_000):
            raise ValueError("Contained mass does not reconcile with that row's tonnes and TREO grade")
        readings[label] = (cells, (point, low, high))
    return readings


def _classified_contained_fact(document, binding, date_proof, survey, cutoff):
    section = binding["contained_treo"]
    source = date_proof["sha256"]
    metadata = date_proof["metadata"]
    decision = metadata["temporal_decision"]
    panel = {**binding["panel"], "unit_labels": {"Contained": "TREO (t)"}}
    cutoffs = reported_cutoff_values(panel["anchor"]["quote"])
    if ((decision["source_sha256"], decision["status"], decision["cutoff"], decision["decision_id"]) !=
            (source, "ELIGIBLE", cutoff, metadata["temporal_decision_id"])
            or panel["anchor"]["quote"] != date_proof["quote"] or len(cutoffs) != 1 or metadata["cutoff"] != cutoffs[0]):
        return None
    # The original was qualified by the publication witness and may be outside the project manifest.
    origin = survey.cache.pdf(survey.cas.read(source), source)
    previous = read_classified_contained_treo(origin, panel, section["original_rows"])
    current = read_classified_contained_treo(document, panel, binding["rows"])
    if any(before[0][name]["literal"] != current[label][0][name]["literal"]
           for label, before in previous.items() for name in before[0]):
        return None
    point, low, high = classified_treo_subtotal([current[label][1] for label in RESOURCE_MASS_CLASSES])
    details = {"display_formula": CLASSIFIED_TREO_SUM, "formula_sha256": digest(CLASSIFIED_TREO_SUM),
               "original_source_sha256": source, "original": {k: v[0] for k, v in previous.items()},
               "matching_rendition": {k: v[0] for k, v in current.items()}, "rounding_interval": [low, high]}
    return point, (low, high), details


def _cited_class_mass_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    if not cutoff or (entries.get("mi_ore_mt") and entries.get("mi_treo_kt")):
        return
    for binding in bindings:
        sha = binding["source_sha256"]
        if binding["project_id"] != project.project_id or not (edition := scoped.get(sha)):
            continue
        parent = _matched_parent(entries, binding)
        if not parent or not parent["statement_id"] or edition["project_ids"] != [project.project_id]:
            continue
        caption = binding["panel"]["anchor"]
        threshold = unique_match(item["evidence"] for item in entries.get("mre_cutoff", ())
                         if item["statement_id"] == parent["statement_id"] and item["evidence"].get("sha256") == sha
                         and item["evidence"].get("locator") == caption["locator"])
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        if not threshold or not temporal or temporal.status != "ELIGIBLE":
            continue
        try:
            document = survey.document(sha)
            date = unique_match(item for item in entries.get("mre_date", ()) if item["statement_id"] == parent["statement_id"]
                        and item["date_basis"] == "PUBLICATION_UPPER_BOUND")
            if (not document or not date or not date["statement_date"] <= cutoff
                    or not bound_line_anchor(document, binding["parent"])):
                continue
            date_proof = date["evidence"]
            matching = date_proof["metadata"].get("matching_rendition", date_proof)
            if (matching.get("sha256"), matching.get("locator"), matching.get("quote")) != (
                    sha, caption["locator"], caption["quote"]):
                continue
            literal, precision, witnesses = read_cited_class_mass(document, binding, date["statement_date"])
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        proof = source_anchor(edition, rule=RULE, published_at=date["statement_date"], temporal_decision_id=temporal.decision_id,
                              parent_scope=parent["evidence"], cutoff_witness=threshold, display_only=True,
                              publication_witness=date["evidence"], **witnesses, **timing)
        context = {"material": "WHOLE_ORE", "category": "MEASURED_INDICATED_TOTAL", "scope": parent["scope"],
                   "statement_date": parent["statement_date"], "statement_id": parent["statement_id"]}
        if not entries.get("mi_ore_mt"):
            yield "mi_ore_mt", literal, proof, {"raw_value": literal, "raw_unit": "Mt", "unit": "Mt", "basis": "ORE",
                                              "native_precision": precision, **context}
        if entries.get("mi_treo_kt") or not binding.get("contained_treo"):
            continue
        try:
            contained = _classified_contained_fact(document, binding, date_proof, survey, cutoff)
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        if contained:
            value, bounds, details = contained
            page = caption["page"]
            first, second = binding["rows"][:2]
            # The evidence viewer opens the classified table, while the cited summary is retained separately.
            quote = " / ".join(" ".join(document.locate(page, line=line).text.split()) for line in (first, second))
            location = {"page": page, "quote": quote, "locator": f"PDF page {page}, lines {first} and {second}"}
            yield "mi_treo_kt", value, {**proof, **location, "metadata": {**proof["metadata"], **details, "citation": witnesses["quote"]}}, {
                "unit": "kt", "basis": "TREO", "native_precision": bounds, "badges": ["CALCULATED"], **context}


def read_contained_byproduct(document, binding, ore, grade, threshold):
    """Confirm the directly reported contained mass against the bound grade, ore and cutoff."""
    quoted = bound_line_anchor(document, binding["quantity"])
    scope = bound_line_anchor(document, binding["summary_scope"])
    if not quoted or not scope or scope["page"] != quoted["page"]:
        return None
    if not (data := _CONTAINED_BYPRODUCT.fullmatch(unicodedata.normalize("NFKC", quoted["quote"]))):
        return None
    printed_cutoff = data["cutoff"], data["unit"], data["species"]
    if printed_cutoff != tuple(threshold[key] for key in ("amount", "unit", "analyte")):
        return None
    if (data["ore"], data["grade"]) != (ore["raw_value"], grade["raw_value"]):
        return None
    _, _, interval = verify_resource_raster_precision(data["ore"], data["grade"], data["contained"])
    return data["contained"], tuple(format(n.scaleb(exact_unit_exponent("t", "kt")), "f") for n in interval), quoted, scope


def _contained_byproduct_facts(entries, bindings, registered, scoped, survey, qualified, cutoff):
    if entries.get("inf_treo_kt"):
        return
    for binding in bindings:
        sha = binding["source_sha256"]
        if binding["project_id"] != registered.project_id or not (edition := scoped.get(sha)):
            continue
        parent = _matched_parent(entries, binding)
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        if (not parent or not parent["statement_id"] or not temporal or temporal.status != "ELIGIBLE"
                or not (document := survey.document(sha))):
            continue
        statement = parent["statement_id"]
        ore, grade, threshold = (unique_match(i for i in entries.get(field, ()) if i["statement_id"] == statement
                                      and i["evidence"].get("sha256") == sha) for field in ("inf_ore_mt", "inf_treo_grade", "mre_cutoff"))
        if not all((ore, grade, threshold)) or grade["basis"] != "TREO" or (ore["raw_unit"], grade["raw_unit"]) != ("Mt", "ppm"):
            continue
        if any((item["category"], item["material"]) != ("INFERRED_ONLY", "WHOLE_ORE") for item in (ore, grade)):
            continue
        try:
            result = read_contained_byproduct(document, binding, ore, grade, threshold["evidence"]["metadata"]["cutoff"])
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        if result:
            raw, (value, low, high), witness, scope = result
            proof = source_anchor(edition, **witness, rule=RULE, temporal_decision_id=temporal.decision_id,
                published_at=temporal.publication_date or "", display_only=True, scope_witness=scope,
                parent_scope=parent["evidence"], cutoff_witness=threshold["evidence"], **timing)
            yield "inf_treo_kt", value, proof, {"raw_value": raw, "raw_unit": "t", "unit": "kt", "basis": "TREO",
                "category": "INFERRED_ONLY", "material": "WHOLE_ORE", "scope": parent["scope"],
                "statement_id": statement, "statement_date": parent["statement_date"], "native_precision": (low, high)}


def reported_group_lane_facts(entries, inputs, registered, scoped, survey, qualified, cutoff):
    spec = inputs.get("census_reported_group_lanes_v1")
    if spec is None:
        return
    if spec["schema"] != RULE:
        raise ValueError("Unsupported resource group lane schema")
    yield from resource_compilation_facts(entries, spec.get("resource_compilations", ()), registered, scoped, survey, qualified, cutoff)
    yield from stated_contained_summary_facts(entries, spec.get("stated_contained_summaries", ()), registered, scoped, survey, qualified, cutoff)
    yield from _contained_byproduct_facts(entries, spec.get("contained_byproducts", ()), registered, scoped, survey, qualified, cutoff)
    yield from _cited_class_mass_facts(entries, spec.get("cited_class_masses", ()), registered, scoped, survey, qualified, cutoff)
    yield from _reported_class_subtotal_facts(entries, spec.get("class_subtotals", ()), registered, scoped, survey, qualified, cutoff)
    yield from native_class_subtotal_facts(entries, spec.get("native_class_subtotals", ()),
                                          registered.project_id, scoped, survey, qualified, cutoff)
    yield from reported_contained_partition_facts(entries, spec.get("reported_contained_partitions", ()),
                                                 registered.project_id, scoped, survey, qualified, cutoff)
    yield from reaffirmed_contained_subtotal_facts(entries, spec.get("reaffirmed_contained_subtotals", ()),
                                                 registered.project_id, scoped, survey, cutoff)
    yield from class_section_resource_facts(entries, spec.get("class_section_restatements", ()),
                                            registered.project_id, scoped, survey, qualified, cutoff)
    yield from _crossfoot_group_facts(entries, spec.get("crossfoot_bindings", ()), registered, scoped, survey, qualified, cutoff)
    yield from _published_magnet_facts(entries, spec.get("published_magnet_disclosures", ()), registered,
                                      scoped, survey, qualified, cutoff)
    contexts = tuple(_published_combined_contexts(entries, spec.get("published_ndpr_shares", ()), registered,
                                                  scoped, survey, qualified, cutoff))
    yield from _published_ndpr_shares(entries, contexts)
    yield from _published_classified_treo_grade(entries, contexts, "mi", "Indicated", 0)
    yield from _published_classified_treo_grade(entries, contexts, "inf", "Inferred", 1)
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
                                    "category": category, "scope": parent["scope"],
                                    "statement_date": relation.get("bound_estimate_date", parent["statement_date"]),
                                    "statement_id": statement, "material": material,
                                    "native_precision": (format(low, "f"), format(high, "f"))}
