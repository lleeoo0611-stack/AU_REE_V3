"""Bind paired oxide grade and TREO-share columns in a scoped original estimate."""

from decimal import Decimal
from itertools import pairwise
import json
import re

from .census_composition_formulas import BY_GROUP, REGISTRY_V2_SHA256, Quantity, evaluate_formula, registered_formula
from .census_display_evidence import display_temporal, source_anchor
from .census_public_disclosures import replay_public_disclosure
from .census_resource_quantity_lanes import bound_line_anchor, read_panel_cells, read_quantity_lane, unique_match, verify_printed_group
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS, TOTAL_REO_15
from .development import publication_calendar_date
from .derivation_math import converted_reported_interval
from .documents import DocumentError
from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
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
_ENDOWMENT = re.compile(rf"^~(?P<amount>{NUMBER})t DyTb \(Dysprosium &$", re.I)
_RESTATE = re.compile(rf"^(?P<ore>{NUMBER})Mt @ (?P<grade>{NUMBER})ppm TREO, (?P<contained>{NUMBER})t$")
_NAMED_MASSES = re.compile(rf"^({NUMBER}) tonnes of dysprosium \(Dy2O3\) and ({NUMBER}) tonnes of terbium \(Tb4O7\)$")
_NAMED_MAGNET_GROUP = re.compile(r"MREO: the sum of ((?:[A-Za-z0-9]+, ){3}[A-Za-z0-9]+)\.")
_PUBLISHED_RESOURCE_MASS = re.compile(
    rf"The (?P<subject>.+?) mineral resource (?:now )?contains (?P<amount>{NUMBER}) combined tonnes of "
    r"(?:terbium and dysprosium|dysprosium and terbium) oxides\.", re.I,
)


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


def reconcile_reported_dytb_mass(token, component_tokens, *, significant_figures):
    """Validate a published approximation against both printed oxide masses in tonnes."""
    _, lower, upper = reported_interval(token, significant_figures=significant_figures)
    dysprosium, terbium = (reported_interval(part) for part in component_tokens)
    if (min(dysprosium[1], terbium[1], lower) <= 0
            or max(lower, dysprosium[1] + terbium[1]) > min(upper, dysprosium[2] + terbium[2])):
        raise ValueError("Reported DyTb endowment conflicts with the two original masses")
    return lower, upper


def read_issuer_resource_dytb(document, pin, resource_context):
    """Recover the issuer's explicitly named deposit-level mass, keeping its printed scope."""
    notice = bound_line_anchor(document, pin["notice_date"])
    stated = bound_line_anchor(document, pin["quantity"])
    related = bound_line_anchor(document, pin["related_resource"])
    match = _PUBLISHED_RESOURCE_MASS.fullmatch(stated["quote"]) if stated else None
    context = resource_context["evidence"]
    if (not notice or publication_calendar_date(notice["quote"]) != pin["report_date"]
            or not match or match["subject"].casefold() != pin["subject"].casefold()
            or not related or (related["page"], related["quote"]) != (context["page"], context["quote"])
            or context["sha256"] != document.source_sha256 or not resource_context["statement_id"]):
        raise ValueError("The report does not corroborate the named deposit resource and printed aggregate")
    token = match["amount"]
    if reported_interval(token)[0] <= 0:
        raise ValueError("The printed absolute resource mass must be positive")
    return token, match["subject"] + " mineral resource", stated, notice, related


def issuer_resource_dytb_facts(entries, project, scoped, survey, qualified, profile, cutoff):
    """Use the existing temporal decision and expose only the directly reported quantity."""
    pin = profile.get("issuer_resource_mass", {}).get(project.project_id)
    if not pin or not cutoff or entries.get("hree_dytb"):
        return
    source = pin["source_sha256"]
    edition = scoped.get(source)
    temporal = display_temporal(qualified, edition) if edition else None
    related = unique_match(item for item in entries.get("mre_scope", ()) if item["evidence"]["sha256"] == source
                           and item["scope"] == pin["related_scope"])
    if not related or not temporal or temporal.status != "ELIGIBLE" or pin["report_date"] > cutoff:
        return
    document = survey.document(source)
    if document is None:
        return
    try:
        token, scope, anchor, notice, reference = read_issuer_resource_dytb(document, pin, related)
    except (DocumentError, IndexError, KeyError, ValueError):
        return
    proof = source_anchor(edition, **anchor, published_at=temporal.publication_date or "",
                          temporal_decision_id=temporal.decision_id, rule=profile["schema"],
                          publisher_notice_date=notice, related_resource_context=reference,
                          display_only=True, resource_partition_disclosed=False)
    yield "hree_dytb", token, proof, {
        "raw_value": token, "raw_unit": "t", "unit": "t", "basis": "Dy2O3+Tb4O7",
        "category": "TOTAL_UNSPECIFIED", "scope": scope, "statement_id": digest([source, anchor["locator"], scope]),
        "material": "ORIGINAL_RESOURCE_CONTAINED_OXIDES",
    }


def _printed_endowment(document, case):
    anchors = {key: bound_line_anchor(document, spec) for key, spec in case["slide"].items()}
    if not all(anchors.values()) or len({anchor["page"] for anchor in anchors.values()}) != 1:
        raise ValueError("The original slide lacks a bounded resource aggregate")
    endowment = _ENDOWMENT.fullmatch(anchors["dy"]["quote"])
    resource = _RESTATE.fullmatch(anchors["estimate"]["quote"])
    if (not endowment or not resource or anchors["tb"]["quote"] != "Terbium) endowment"
            or anchors["contained"]["quote"] != "contained TREO"):
        raise ValueError("The restated DyTb and original ore-basis TREO roles must be explicit")
    return endowment["amount"], resource.groupdict(), anchors


def _same_original_estimate(entries, source, case, tokens):
    selected = {}
    units = {"inf_ore_mt": "Mt", "inf_treo_grade": "ppm", "inf_treo_kt": "t"}
    for field, role in (("inf_ore_mt", "ore"), ("inf_treo_grade", "grade"), ("inf_treo_kt", "contained")):
        pin = case["original_positions"][field]
        item, = [item for item in entries[field] if item["category"] == "INFERRED_ONLY"
                 and item["evidence"]["sha256"] == source and item["evidence"]["locator"] == pin]
        unit = units[field]
        point, _, _ = converted_reported_interval(item["raw_value"], item["raw_unit"], unit, None)
        _, low, high = reported_interval(tokens[role])
        if not low <= point <= high:
            raise ValueError("The original estimate and slide fingerprints differ")
        selected[field] = item
    ore, grade = selected["inf_ore_mt"], selected["inf_treo_grade"]
    cutoff = ore["evidence"]["metadata"]["cutoff"]
    if (not ore["statement_id"] or ore["statement_id"] != grade["statement_id"]
            or cutoff != grade["evidence"]["metadata"]["cutoff"] or cutoff != case["reporting_cutoff"]):
        raise ValueError("The compared grade and tonnage do not share a reported statement and cutoff")
    return ore, {key: item["evidence"] for key, item in selected.items()}


def _declared_magnet_members(quote):
    match = _NAMED_MAGNET_GROUP.fullmatch(quote)
    if not match:
        raise ValueError("The issuer did not explicitly define the magnet oxide members")
    members = tuple(match[1].split(", "))
    if len(set(members)) != len(members) or not set(members) <= set(TOTAL_REO_15):
        raise ValueError("The named magnet group contains duplicate or unknown oxides")
    return members


def verify_magnet_group_definition(literal, operands, reaffirmed, disputed, *, ceiling):
    """Use a printed aggregate only when it distinguishes the two named compositions."""
    reread = [operands[member]["literal"] for member in reaffirmed]
    conflicting = [operands[member]["literal"] for member in disputed]
    if any(reported_interval(token)[1] < 0 for token in conflicting):
        raise ValueError("A disputed oxide component must have a physical printed interval")
    bounds = verify_printed_group(literal, reread, ceiling=ceiling)
    try:
        verify_printed_group(literal, conflicting, ceiling=ceiling)
    except ValueError:
        return bounds
    raise ValueError("Both named magnet groups agree with the printed precision")


def _magnet_group_source(document, reaffirmation, case, pin, treo_grade):
    stated = bound_line_anchor(reaffirmation, pin["reaffirmed_definition"])
    citation = bound_line_anchor(reaffirmation, pin["reaffirmed_citation"])
    exact = [bound_line_anchor(document, reference) for reference in pin["conflicting_definitions"]]
    if not stated or not citation or not all(exact) or case["publication_witness"]["quote"].split(" / ")[-1] not in citation["quote"]:
        raise ValueError("The later issuer definition must cite the exact original estimate report")
    confirmed = _declared_magnet_members(stated["quote"])
    alternatives = {_declared_magnet_members(proof["quote"]) for proof in exact}
    if len(alternatives) != 1 or set(confirmed) != set(MAGNET_OXIDE_SPECIES):
        raise ValueError("The compared reports do not identify one canonical and one disputed composition")
    disputed, = alternatives
    panels = [pin["component_grades"]["panel"], pin["group_mass"]["panel"], case["panel"]]
    captions = [rule["anchor"] for rule in panels] + [pin["grade"]["anchor"]]
    cutoff = case["reporting_cutoff"]
    if any(not bound_line_anchor(document, part) or tuple(reported_cutoff_values(part["quote"])) != (cutoff,) for part in captions):
        raise ValueError("Magnet and component panels must use the same primary resource cutoff")

    page, row = pin["grade"]["row"]["page"], pin["grade"]["data_line"]
    if not bound_line_anchor(document, pin["grade"]["row"]) or not pin["grade"]["row"]["quote"].startswith("Total Inferred "):
        raise ValueError("The magnet grade must belong to the combined Inferred Total row")
    heading = pin["grade"]["header_line"]
    treo = read_quantity_lane(document, page, {"heading": (heading, "(TREO ppm)"), "unit": "ppm", "row": row})
    magnet = read_quantity_lane(document, page, {"heading": (heading, "(MREO ppm)"), "unit": "ppm", "row": row})
    if not treo or not magnet or treo[3].locator != treo_grade["locator"]:
        raise ValueError("The magnetic grade column is not aligned to the accepted TREO row")
    members = sorted(set(confirmed) | set(disputed))
    grades = read_panel_cells(document, panels[0], "Total", pin["component_grades"]["row"],
                             tuple((species, "ppm") for species in members))
    printed_mass = read_panel_cells(document, panels[1], "Total", pin["group_mass"]["row"], (("MREO", "t"),))["MREO"]
    masses = read_panel_cells(document, panels[2], "Total", case["total_row"], tuple((species, "t") for species in members))
    precision = verify_magnet_group_definition(magnet[0], grades, confirmed, disputed, ceiling=1_000_000)
    mass_precision = verify_magnet_group_definition(printed_mass["literal"], masses, confirmed, disputed, ceiling=None)
    return magnet, precision, {
        "reaffirmed_group_definition": stated, "reaffirmed_original_citation": citation, "conflicting_original_definitions": exact,
        "reconciled_group_members": confirmed, "disputed_group_members": disputed,
        "original_component_grades": grades, "original_component_masses": masses, "original_group_mass": printed_mass,
        "original_group_mass_precision": mass_precision, "reconciled_panels": captions,
    }


def reported_dytb_endowments(entries, project, scoped, survey, eligibility, profile, cutoff):
    """Display an issuer's rounded aggregate only when the original estimate reconciles."""
    case = profile["projects"].get(project.project_id)
    if entries.get("hree_dytb") or not case:
        return
    source = case["original_sha256"]
    edition = scoped.get(source)
    if not edition or not (original_time := display_temporal(eligibility, edition)) or original_time.status != "ELIGIBLE":
        return
    try:
        publication, time = replay_public_disclosure(case["disclosure"], survey, cutoff)
        document = survey.cache.pdf(survey.cas.read(publication["sha256"]), publication["sha256"])
        original = survey.document(source)
        if original is None or not (date := bound_line_anchor(original, case["publication_witness"])):
            return
        token, quantities, slide = _printed_endowment(document, case)
        parent, estimate = _same_original_estimate(entries, source, case, quantities)
        cuts = {key: bound_line_anchor(original, pin) for key, pin in case["component_context"].items()}
        if not all(cuts.values()):
            return
        components = read_panel_cells(original, case["panel"], "Total", case["total_row"], (("Dy2O3", "t"), ("Tb4O7", "t")))
        literals = tuple(row["literal"] for row in components.values())
        named = _NAMED_MASSES.fullmatch(cuts["species_definition"]["quote"])
        if not named or named.groups() != literals:
            return
        bounds = reconcile_reported_dytb_mass(token, literals, significant_figures=case["approximation_significant_figures"])
    except (DocumentError, OSError, KeyError, ValueError):
        return
    source_ref = {"sha256": source, "published": date, "temporal_decision_id": original_time.decision_id,
                  "url": edition["final_url"], "estimate": estimate, "chemical_components": components, **cuts}
    proof = source_anchor(publication, **slide["dy"], published_at=time.publication_date,
                          temporal_decision_id=time.decision_id, rule=profile["schema"], restatement=slide,
                          original_estimate=source_ref, cutoff=case["reporting_cutoff"],
                          rounded_comparison_interval_t=[format(x, "f") for x in bounds],
                          approximation_significant_figures=case["approximation_significant_figures"])
    yield "hree_dytb", "≈" + token, proof, {
        "raw_value": "~" + token, "raw_unit": "t", "unit": "t", "basis": "Dy2O3+Tb4O7",
        "category": parent["category"], "scope": parent["scope"], "statement_id": parent["statement_id"],
        "statement_date": parent["statement_date"], "material": "ORIGINAL_RESOURCE_CONTAINED_OXIDES",
    }
    if "magnet_group" not in case or entries.get("magnet_reo"):
        return
    try:
        reading, interval, witnesses = _magnet_group_source(original, document, case, case["magnet_group"], estimate["inf_treo_grade"])
    except (DocumentError, OSError, KeyError, ValueError):
        return
    number, header, unit, position = reading
    proof = source_anchor(edition, **case["magnet_group"]["grade"]["row"],
                          published_at=original_time.publication_date or "", temporal_decision_id=original_time.decision_id,
                          rule="census-reaffirmed-magnet-group-v1", cutoff=case["reporting_cutoff"], parent_scope=estimate,
                          position=position.to_dict(), header=header.to_dict(), unit_anchor=unit.to_dict(),
                          reaffirmation={"sha256": publication["sha256"], "url": publication["final_url"],
                                         "decision": time.to_dict(), "capture_sha256": publication["receipt_sha256"],
                                         "same_estimate": slide}, **witnesses)
    yield "magnet_reo", number, {**proof, "locator": position.locator}, {
        **{key: parent[key] for key in ("scope", "category", "statement_id", "statement_date")},
        "basis": MREO_BASIS, "raw_value": number, "unit": "ppm", "raw_unit": "ppm",
        "native_precision": interval, "material": "WHOLE_ORE",
    }


def paired_oxide_resource_facts(entries, project, scoped, survey, eligibility, inputs, cutoff):
    yield from paired_original_oxide_grades(entries, project, scoped, survey, eligibility)
    yield from issuer_resource_dytb_facts(entries, project, scoped, survey, eligibility,
                                        inputs["census_reported_dytb_endowments_v1"], cutoff)
    yield from reported_dytb_endowments(
        entries, project, scoped, survey, eligibility, inputs["census_reported_dytb_endowments_v1"], cutoff,
    )
