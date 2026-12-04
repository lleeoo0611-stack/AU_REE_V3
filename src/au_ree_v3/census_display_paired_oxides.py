"""Bind paired oxide grade and TREO-share columns in a scoped original estimate."""

from decimal import Decimal
from itertools import pairwise
import json
import re

from .census_composition_formulas import BY_GROUP, REGISTRY_V2_SHA256, Quantity, evaluate_formula, registered_formula
from .census_display_evidence import display_temporal, source_anchor
from .census_resource_quantity_lanes import bound_line_anchor, read_panel_cells
from .comparability import TOTAL_REO_15
from .derivation_math import converted_reported_interval
from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_statement_text import flatten_report_text, original_resource_quote, registered_resource_scope, reported_treo_species
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span

_LINK = r" at (?P<cutoff>\d+(?:\.\d+)?)% cut[- ]off[;,] for full results refer to Appendix (?P<appendix>\d+)\.?$"
_PRIMARY = re.compile(r"^Table \d+: (?P<scope>.+?) Mineral Resource" + _LINK, re.I)
_PAIRED = re.compile(r"^Table \d+: (?P<scope>.+?) Magnet(?:ic)? Rare Earth assemblage" + _LINK, re.I)
_IN_SITU = re.compile(r"^In[- ]Situ Grades\s*[-–—:]\s*Magnetic Rare Earth Oxides$", re.I)
_OXIDES = {item.lower(): item for item in TOTAL_REO_15}
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_RULE = "census-paired-in-situ-oxide-grades-v1"
_CERIUM = BY_GROUP["CERIUM_MASS_FROM_PAIRED_TREO_GRADES"]
_PAIRED_SCOPE = ("project_id", "release_id", "source_sha256", "source_table", "source_row", "physical_page",
                 "scope_id", "scope", "statement_id", "category", "effective_date", "temporal_decision_id")


def _linked_cutoff(entries, primary, edition, document):
    scope = re.compile(rf"^Appendix {primary['appendix']}: {re.escape(primary['scope'])} (?:Maiden )?Mineral Resource Estimate$", re.I)
    matches = []
    for item in entries.get("mre_cutoff", ()):
        proof = item["evidence"]
        cutoff = proof.get("metadata", {}).get("cutoff", {})
        amount = cutoff.get("amount", "")
        if (proof["sha256"] == edition["sha256"] and proof["page"] and scope.fullmatch(item["scope"])
                and cutoff.get("unit") == "%" and cutoff.get("analyte", "").casefold() == "total heavy minerals (hm)"
                and re.fullmatch(r"\d+(?:\.\d+)?", amount) and Decimal(amount) == Decimal(primary["cutoff"])
                and original_resource_quote(document, proof["page"], proof["quote"])):
            matches.append(proof)
    return matches[0] if len(matches) == 1 else None


def _center(span):
    return (span.start_column + span.end_column) / 2


def _grade_columns(headings, units, row):
    oxides = [part for part in headings if part.text.translate(_SUBSCRIPTS).casefold() in _OXIDES]
    pairs = [(grade, share) for grade, share in pairwise(units)
             if (grade.text.casefold(), share.text.casefold()) == ("ppm", "% treo")]
    if len(pairs) < 3 or len(pairs) != len(oxides):
        return ()
    records = []
    for grade, share in pairs:
        labels = [part for part in oxides if _center(grade) < _center(part) < _center(share)]
        values = [part for part in row if column_spans_overlap(part, grade) and re.fullmatch(NUMBER, part.text)]
        shares = [part for part in row if column_spans_overlap(part, share) and re.fullmatch(rf"{NUMBER}%", part.text)]
        if len(labels) != 1 or len(values) != 1 or len(shares) != 1:
            return ()
        records.append((labels[0], grade, share, values[0], shares[0]))
    if len({part[0].text.translate(_SUBSCRIPTS).casefold() for part in records}) != len(pairs):
        return ()
    return records


def _table_panel(lines, physical_page, caption):
    stop = next((idx for idx in range(caption.line, len(lines)) if is_numbered_table_caption(lines[idx])), len(lines))
    panel = [original_line_span(lines, idx, physical_page) for idx in range(caption.line + 1, stop + 1) if lines[idx - 1].strip()]
    totals = [part for part in panel if re.match(r"^Total\s+\d", part.text, re.I)]
    units = [part for part in panel if "% TREO" in part.text and "ppm" in part.text]
    grades = [part for part in panel if _IN_SITU.fullmatch(part.text)]
    if len(totals) != 1 or len(units) != 1 or len(grades) != 1:
        return None
    total, unit, basis = totals[0], units[0], grades[0]
    if not basis.line + 1 == unit.line - 1 < total.line:
        return None
    preceding = layout_line_spans(lines[unit.line - 2], physical_page, unit.line - 1, disjoint=True)
    unit_columns = layout_line_spans(lines[unit.line - 1], physical_page, unit.line, disjoint=True)
    row = layout_line_spans(lines[total.line - 1], physical_page, total.line, disjoint=True)
    return basis, total, _grade_columns(preceding, unit_columns, row)


def _candidate_panels(document, primary):
    # Avoid inspecting product or assay panels based on element labels alone.
    candidate = primary["scope"].casefold()
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        for idx, raw in enumerate(lines, 1):
            match = _PAIRED.fullmatch(" ".join(raw.split()))
            if (match and match["scope"].casefold() == candidate and match["appendix"] == primary["appendix"]
                    and Decimal(match["cutoff"]) == Decimal(primary["cutoff"])):
                caption = original_line_span(lines, idx, page)
                if panel := _table_panel(lines, page, caption):
                    yield caption, panel


def _parent_matches_registry(parent, witness, project):
    anchor = {"text": witness["quote"], "physical_page": witness["page"], "locator": witness["locator"]}
    evidence = witness.get("metadata", {})
    return bool(registered_resource_scope({"caption_anchors": [anchor]}, project) or (
        parent["origin"] == "ESTIMATE_CONTEXT" and evidence.get("rule") == "reviewed-resource-statement-context-v1"
        and tuple(evidence.get("scope_anchors", ())) == (anchor,)
    ))


def paired_original_oxide_grades(entries, project, scoped, survey, eligibility):
    """Expose original ppm lanes only, with the adjoining TREO share kept as evidence."""
    scopes = entries.get("mre_scope", ())
    if len(scopes) != 1:
        return
    parent, = scopes
    witness = parent["evidence"]
    primary = _PRIMARY.fullmatch(witness.get("quote", ""))
    edition = scoped.get(witness.get("sha256"))
    temporal = display_temporal(eligibility, edition) if edition else None
    if not (primary and witness.get("page") and temporal and temporal.status == "ELIGIBLE"
            and temporal.source_sha256 == edition["sha256"] and project.project_id in edition["project_ids"]):
        return
    document = survey.document(edition["sha256"])
    if not document or not original_resource_quote(document, witness["page"], witness["quote"]):
        return
    if not _parent_matches_registry(parent, witness, project):
        return
    cutoff = _linked_cutoff(entries, primary, edition, document)
    panels = tuple(_candidate_panels(document, primary)) if cutoff else ()
    if len(panels) != 1:
        return
    (caption, (basis, total, columns)), = panels
    statement = digest([edition["sha256"], caption.to_dict(), total.to_dict(), _RULE])
    for label, unit, ratio, reading, share in columns:
        species = _OXIDES[label.text.translate(_SUBSCRIPTS).casefold()]
        field = f"el_{species.lower()}"
        if entries.get(field):
            continue
        point, low, high = reported_interval(reading.text)
        if not 0 <= point <= 1_000_000:
            continue
        proof = source_anchor(edition, page=caption.physical_page, quote=total.text, locator=reading.locator,
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              rule=_RULE, caption=caption.to_dict(), header=label.to_dict(), unit_anchor=unit.to_dict(),
                              material={"basis": "IN_SITU_ORE", "denominator": "REPORTED_IN_SITU_ORE"},
                              material_anchor=basis.to_dict(), adjacent_treo_share=share.to_dict(),
                              adjacent_treo_share_header=ratio.to_dict(), parent_scope=witness,
                              cutoff=cutoff["metadata"]["cutoff"], cutoff_anchor=cutoff)
        yield field, reading.text, proof, {"raw_value": reading.text, "raw_unit": "ppm", "unit": "ppm", "basis": species,
                                          "category": "TOTAL", "scope": caption.text, "statement_id": statement,
                                          "material": "原報原地礦石品位", "native_precision": (format(low, "f"), format(high, "f"))}


def _selected_quantity(selected, native, unit, heading):
    precision = json.loads(selected["precision"])
    bounds = reported_interval(native["literal"])
    if ((selected["value_origin"], selected["temporal_status"], selected["material_basis"], selected["chemical_basis"])
            != ("FORMAL_SELECTION", "ELIGIBLE", "WHOLE_ORE", "TREO")
            or (selected["raw_value"], selected["raw_unit"], selected["source_column"]) != (native["literal"], unit, heading)
            or selected["locator"].partition(";")[0] != native["value"]["locator"]
            or (precision["token"], precision["unit"]) != (native["literal"], unit)
            or tuple(map(Decimal, precision["rounding_interval"])) != bounds[1:]
            or not selected["observation_id"]
            or converted_reported_interval(selected["value"], selected["unit"], unit, None)[0] != bounds[0]):
        raise ValueError("Selected quantity differs from the reviewed printed column")
    return Quantity(*bounds)


def _printed_cerium_context(document, case):
    anchors = {key: bound_line_anchor(document, case[key]) for key in ("chemistry", "exclusion", "dry_ore")}
    if not all(anchors.values()):
        raise ValueError("Paired grades require original chemical definitions and dry ore evidence")
    if (set(reported_treo_species([anchors["chemistry"]["quote"]])) != set(TOTAL_REO_15)
            or anchors["exclusion"]["quote"] != "TREO-CeO2 = TREO grade minus CeO2"
            or anchors["dry_ore"]["quote"] != "Tonnages are estimated on a dry basis."):
        raise ValueError("The original basis does not establish CeO2 as the only difference")
    page, row = case["panel"]["anchor"]["page"], case["total_row"]
    notes = [anchors[key] for key in ("chemistry", "exclusion")]
    ranges = [tuple(map(int, note["locator"].rsplit(" ", 1)[1].split("-"))) for note in notes]
    lines = document.pages[page - 1].splitlines()
    if (any(note["page"] != page for note in notes) or not row < ranges[0][0] <= ranges[0][-1] < ranges[1][0]
            or any(is_numbered_table_caption(line) for line in lines[row:ranges[-1][-1]])):
        raise ValueError("Chemical definitions are outside the selected table")
    for note, span in zip(notes, ranges, strict=True):
        if flatten_report_text(" ".join(lines[span[0] - 1:span[-1]])) != note["quote"]:
            raise ValueError("The complete original chemical definition differs")
    return anchors


def _cerium_assessment(document, case, ore, grade):
    if (any(ore[key] != grade[key] for key in _PAIRED_SCOPE)
            or not all(ore[key] for key in ("scope_id", "statement_id", "temporal_decision_id", "category"))
            or ore["source_row"] != "Total" or grade["denominator_basis"] != "WHOLE_ORE"):
        raise ValueError("Paired grades require one selected whole-ore resource statement")
    anchors = _printed_cerium_context(document, case)
    lanes = read_panel_cells(document, case["panel"], "Total", case["total_row"],
                             (("Tonnes", "Mt"), ("TREO", "ppm"), ("TREO-CeO2", "ppm")))
    inputs = [_selected_quantity(ore, lanes["Tonnes"], "Mt", "Tonnes"),
              _selected_quantity(grade, lanes["TREO"], "ppm", "TREO"),
              Quantity(*reported_interval(lanes["TREO-CeO2"]["literal"]))]
    bounds = evaluate_formula(_CERIUM.group, inputs, context={
        "included_members": ["CeO2"], "sole_source_definition_difference_is_ceo2": True,
    })
    if bounds.lower < 0:
        raise ValueError("CeO2 grade is not supported within printed precision")
    return bounds, lanes, anchors


def paired_cerium_mass(project, statuses, scoped, survey, eligibility, profile):
    """Project a reviewed same-row chemical difference without counting direct disclosure."""
    if project["cells"]["el_ceo2"]["entries"]:
        return
    review = project.get("oxide_table_review", {})
    source = review.get("sha256")
    case = profile["sources"].get(source)
    edition = scoped.get(source)
    if not case or not edition or "el_ceo2" not in review.get("combined_only_fields", ()):
        return
    pid = project["project_id"]
    ore, grade = (statuses[pid, column] for column in ("ore_mt", "treo_grade_pct"))
    anchor = case["panel"]["anchor"]
    temporal = display_temporal(eligibility, edition)
    if (not temporal or (temporal.status, temporal.source_sha256) != ("ELIGIBLE", source)
            or pid not in edition["project_ids"]
            or (ore["source_sha256"], ore["source_table"], ore["physical_page"], ore["statement_id"], ore["temporal_decision_id"])
            != (source, anchor["quote"], str(anchor["page"]), review["statement_id"], review["temporal_decision_id"])
            or review["selected_row_locator"] != f"PDF page {anchor['page']}, line {case['total_row']}"):
        return
    document = survey.document(source)
    if document is None:
        return
    try:
        bounds, lanes, anchors = _cerium_assessment(document, case, ore, grade)
    except (ValueError, KeyError, ArithmeticError):
        return
    rule = registered_formula("CeO2_氧化鈰_kt", _CERIUM.id, registry=REGISTRY_V2_SHA256)
    value = format(bounds.point.normalize(), "f")
    ids = [ore["observation_id"], grade["observation_id"]]
    context = json.loads(ore["metadata_evidence"])
    operands = [
        {"chemical_basis": heading, "value": lane["literal"], "unit": lane["unit"]["text"].strip("()"),
         "evidence": {"page": anchor["page"], "locator": lane["value"]["locator"], "quote": lane["value"]["text"],
                      "url": edition["final_url"]}}
        for heading, lane in lanes.items()
    ]
    proof = source_anchor(
        edition, page=anchor["page"], quote=" ".join(document.locate(anchor["page"], line=case["total_row"]).text.split()),
        locator=review["selected_row_locator"], published_at=temporal.publication_date or "",
        rule=profile["schema"], formula=rule["expression"], rounding_interval=[format(x, "f") for x in bounds.as_tuple()[1:]],
        operands=operands, original_lanes=lanes, scope_id=ore["scope_id"], material_basis="DRY_WHOLE_ORE", **anchors,
        cutoff={k: context[k] for k in ("cutoff_grade", "cutoff_unit", "cutoff_analyte")},
        source_temporal_decision_id=temporal.decision_id,
        effective_date_upper_bound=context.get("effective_date_upper_bound"), statement_review=review,
    )
    return value, proof, {"badges": ["CALCULATED"], "basis": "CeO2", "unit": "kt", "raw_unit": "kt",
                         "material": "WHOLE_ORE", "category": ore["category"], "statement_id": ore["statement_id"],
                         "scope": ore["scope"], "statement_date": ore["effective_date"], "formula_id": rule["id"],
                         "formula_sha256": rule["sha256"], "input_observation_ids": ids,
                         "temporal_decision_id": ore["temporal_decision_id"]}
