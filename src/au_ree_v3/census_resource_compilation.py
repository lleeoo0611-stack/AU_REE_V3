"""Bind published resource quantities to independently verified estimates."""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import re

from .census_display_evidence import source_anchor
from .census_display_recovery import display_temporal
from .census_public_disclosures import exact_dated_asx_pdf, replay_public_disclosure
from .census_resource_quantity_lanes import (
    bound_line_anchor, grade_weight_envelope, read_inline_quantity_lane, read_line_spans, read_panel_cells, read_quantity_lane,
    unique_match, verify_printed_group,
)
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS, NDPR_SPECIES, TOTAL_REO_15
from .contracts.temporal import evaluate_temporal
from .documents import DocumentError
from .exchange_listing import same_registered_issuer
from .normalization import reported_interval
from .observations import digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_statement_text import explicitly_unapplied_cutoff, registered_resource_scope, reported_date_matches
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, normalize_table_label
from .sources import validate_edition_proofs

RULE = "census-resource-compilation-v1"
_NUMBERS = re.compile(r"\d+(?:\.\d+)?\Z")
_COMPILATION_FIELDS = (("Resources", "(Mt)"), ("Av. grade", "(% TREO)"),
                       ("Contained", "TREO (kt)"), ("Resource", "date"))
_SUMMARY_CLASSES = ("Measured", "Inferred", "Total")
_TREO_EXCLUSIONS = re.compile(r"TREO is the sum of+ all rare earth oxides excluding (.+?)\.?$", re.I)
_ANNUAL_GROUPS = {"ndpr": ("Pr-Nd", NDPR_SPECIES), "hree_dytb": ("Dy-Tb", ("Dy2O3", "Tb4O7"))}
_ANNUAL_CLASS_MEASURES = (("ore_mt", "Tonnes", "Mt", "ORE"), ("treo_grade", "TREO", "ppm", "TREO"))


def read_compilation_row(document, spec):
    """Read the independently published grade, tonnage, and contained-mass rails."""
    if not all(bound_line_anchor(document, pin) for pin in spec["anchors"]):
        raise ValueError("Compilation or rounding note could not be verified")
    page, header_line, unit_line, row_line = (spec[key] for key in ("page", "header", "unit", "row"))
    header, units, row = (read_line_spans(document, page, number) for number in (header_line, unit_line, row_line))
    if (tuple(span.text for span in row[:3:2]) != (spec["project_label"], spec["owner"])
            or len(row) != 3 + len(_COMPILATION_FIELDS)):
        raise ValueError("Compilation row does not identify the registered project and publisher")
    pairs = tuple(zip(header, units, row[3:], strict=True))
    if (tuple((heading.text, unit.text) for heading, unit, _ in pairs) != _COMPILATION_FIELDS
            or any(not column_spans_overlap(heading, unit) or not column_spans_overlap(heading, value)
                   for heading, unit, value in pairs)):
        raise ValueError("Compilation columns are not bound to their printed units")
    if not all(_NUMBERS.fullmatch(span.text) for span in row[3:6]):
        raise ValueError("Compilation requires original decimal tokens in its three numeric columns")
    return tuple(span.text for span in row[3:]), [
        {"heading": heading.to_dict(), "unit": unit.to_dict(), "value": value.to_dict()}
        for heading, unit, value in pairs
    ]


def read_original_inferred_row(document, spec):
    """Bind a single Total limited to an Inferred table with a nearby JORC caption."""
    page, header_line, row_line, caption_line = (spec[key] for key in ("page", "header", "row", "caption_line"))
    if not 0 < header_line < row_line < caption_line <= row_line + 3:
        raise ValueError("Original table does not enclose the Inferred subtotal")
    header, row, caption = (read_line_spans(document, page, line) for line in (header_line, row_line, caption_line))
    if (tuple(span.text for span in header[:3]) != ("Inferred", "M tonnes", "TREO %")
            or row[0].text.casefold() != "total" or caption[0].text != spec["caption"]
            or not is_numbered_table_caption(caption[0].text)):
        raise ValueError("Original publication does not identify the claimed resource class and quantities")
    lanes = tuple(zip(header[1:3], row[1:3], strict=True))
    if not all(_NUMBERS.fullmatch(raw.text) and column_spans_overlap(label, raw) for label, raw in lanes):
        raise ValueError("Original ore or grade token could not be bound to its column")
    cutoffs = reported_cutoff_values(caption[0].text)
    if len(cutoffs) != 1 or "JORC 2012" not in caption[0].text:
        raise ValueError("Original cutoff or reporting standard is unbound")
    return [raw.text for _, raw in lanes], cutoffs[0], {
        "caption": caption[0].to_dict(), "classification": header[0].to_dict(),
        "row_label": row[0].to_dict(), "lanes": [{"heading": label.to_dict(), "value": raw.to_dict()} for label, raw in lanes],
    }


def _bound_display_statement(entries, source_sha, temporal):
    ore = unique_match(entries.get("inf_ore_mt", ()))
    grade = unique_match(entries.get("inf_treo_grade", ()))
    if not ore or not grade or not ore["statement_id"]:
        return None
    key = ore["statement_id"], ore["scope"], ore["material"]
    for item in (ore, grade):
        proof = item["evidence"]
        if ((item["statement_id"], item["scope"], item["material"]) != key or item["category"] != "INFERRED_ONLY"
                or proof["sha256"] != source_sha or proof["metadata"]["temporal_decision_id"] != temporal.decision_id):
            return None
    if (ore["raw_unit"], grade["raw_unit"], grade["basis"]) != ("Mt", "%", "TREO"):
        return None
    return ore, grade


def _compilation_evidence(survey, spec, cutoff):
    edition = unique_match(item for item in survey.editions.get(spec["sha256"], ())
                           if (item["receipt_sha256"], item["final_url"], item["kind"]) ==
                              (spec["capture_sha256"], spec["url"], "pdf"))
    if not edition:
        return None
    temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                                 acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
                                 evidence=validate_edition_proofs(survey.cas, edition, survey.research_timezone))
    pdf = survey.document(edition["sha256"])
    return (edition, temporal, pdf) if pdf and temporal.status == "ELIGIBLE" else None


def _project_fact(survey, binding, scoped, qualified, cutoff, entries):
    picked = scoped.get(binding["issuer_restatement_sha256"])
    validity = display_temporal(qualified, picked) if picked else None
    if not validity or validity.status != "ELIGIBLE":
        return None
    displayed = _bound_display_statement(entries, picked["sha256"], validity)
    official = _compilation_evidence(survey, binding["compilation"], cutoff)
    if not displayed or not official:
        return None
    ore, grade = displayed
    edition, temporal, document = official
    (raw_ore, raw_grade, contained, date_token), lanes = read_compilation_row(document, binding["compilation"])
    original_pin = binding["original"]
    original, publisher = exact_dated_asx_pdf(survey.cas, original_pin, survey.research_timezone)
    original_temporal = evaluate_temporal(source_sha256=original["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                                          publication_date=publisher.public_on, acquired_at=original["acquired_at"],
                                          evidence=(publisher,))
    if (original_temporal.status != "ELIGIBLE"
            or datetime.strptime(date_token, "%d/%m/%Y").date().isoformat() != publisher.public_on):
        return None
    old_pdf = survey.cache.pdf(survey.cas.read(original["sha256"]), original["sha256"])
    old_literals, same_cutoff, original_rows = read_original_inferred_row(old_pdf, original_pin["table"])
    if [Decimal(s) for s in old_literals] != [Decimal(s) for s in (raw_ore, raw_grade)]:
        return None
    for literal, entry in zip(old_literals, displayed, strict=True):
        if (Decimal(literal) != Decimal(entry["raw_value"]) or entry["evidence"]["metadata"]["cutoff"] != same_cutoff):
            return None
    _, low, high = reported_interval(contained)
    _, ore_min, ore_max = reported_interval(old_literals[0])
    _, grade_min, grade_max = reported_interval(old_literals[1])
    if max(low, 10 * ore_min * grade_min) > min(high, 10 * ore_max * grade_max):
        return None
    page, row = binding["compilation"]["page"], binding["compilation"]["row"]
    proof = source_anchor(edition, page=page, locator=lanes[2]["value"]["locator"],
                          quote=" ".join(document.locate(page, line=row).text.split()), rule=RULE,
                          temporal_decision=temporal.to_dict(), temporal_decision_id=temporal.decision_id,
                          cutoff=same_cutoff, compilation_lanes=lanes, compilation_anchors=binding["compilation"]["anchors"],
                          publication_reference={"sha256": original["sha256"], "url": original["url"], "table": original_rows,
                                                 "temporal_decision": original_temporal.to_dict(), "intake_sha256": original["receipt_sha256"]},
                          issuer_scope_witnesses=[ore["evidence"], grade["evidence"]], display_only=True)
    context = {field: ore[field] for field in ("statement_id", "scope", "statement_date", "category", "material")}
    return "inf_treo_kt", contained, proof, {
        **context, "basis": "TREO", "unit": "kt", "raw_value": contained, "raw_unit": "kt",
        "native_precision": [format(low, "f"), format(high, "f")],
    }


def resource_compilation_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    """Publish the rounded inventory value only after binding the underlying issuer estimate."""
    if not cutoff or entries.get("inf_treo_kt"):
        return
    binding = unique_match(item for item in bindings if item["project_id"] == project.project_id)
    if not binding:
        return
    try:
        fact = _project_fact(survey, binding, scoped, qualified, cutoff, entries)
    except (DocumentError, IndexError, KeyError, OSError, ValueError):
        return
    if fact:
        yield fact


def _magnet_compilation_anchors(original, comparison, pin):
    origin = pin["original"]
    page, row = origin["caption"]["page"], origin["row"]
    witnesses = {key: bound_line_anchor(original, origin[key]) for key in ("caption", "cutoff")}
    classes = tuple(read_line_spans(original, page, number)[0] for number in (row - 1, row + 1))
    if (not all(witnesses.values()) or tuple(term.text for term in classes) != ("Indicated +", "Inferred")
            or not is_numbered_table_caption(witnesses["caption"]["quote"])
            or not origin["cutoff"]["line"] < row < origin["caption"]["line"] <= row + 6
            or any(is_numbered_table_caption(original.locate(page, line=line).text)
                   for line in range(origin["cutoff"]["line"] + 1, origin["caption"]["line"]))):
        raise ValueError("The original source lacks the selected estimate's class or cutoff witnesses")
    witnesses["classification"] = [term.to_dict() for term in classes]
    peer = pin["comparison"]
    page, row = peer["panel"]["anchor"]["page"], peer["row"]
    specs = {key: peer[key] for key in ("identity", "basis", "cutoff_header")}
    description = {key: bound_line_anchor(comparison, spec) if spec["page"] == page else None
                   for key, spec in specs.items()}
    if not all(description.values()):
        raise ValueError("The comparison does not identify the original source, estimate, and chemistry")
    upper, identity, lower = (read_line_spans(comparison, page, number) for number in (row - 3, row - 2, row - 1))
    boundary = datetime.fromisoformat(pin["publication_upper_bound"])
    day = f"{boundary.day} {boundary:%b %Y}"
    basis = description["basis"]["quote"].partition(";")[0]
    declared = basis.removeprefix("MREO = ").split(" + ")
    cutoff_heading = unique_match(term for term in read_line_spans(comparison, page, peer["cutoff_header"]["line"])
                                  if term.text == "Cut-off")
    if (not basis.startswith("MREO = ") or sorted(declared) != sorted(MAGNET_OXIDE_SPECIES)
            or len(upper) < 3 or len(lower) < 3 or len(identity) < 5 or not cutoff_heading
            or upper[-1].text + lower[-1].text != origin["url"]
            or description["identity"]["locator"] != f"PDF page {page}, line {row - 2}"
            or identity[3].text != "JORC 2012" or identity[4].text != f"{day} Inferred"
            or description["basis"]["locator"] != f"PDF page {page}, line {row + 1}"
            or not all(column_spans_overlap(cutoff_heading, term) for term in (upper[-2], lower[-2]))):
        raise ValueError("The comparison points at a different source or oxide group")
    description["cited_url"] = [upper[-1].to_dict(), lower[-1].to_dict()]
    description["cutoff_values"] = [upper[-2].to_dict(), lower[-2].to_dict()]
    threshold = unique_match(reported_cutoff_values(f"cut-off grade {upper[-2].text} {lower[-2].text}"))
    return witnesses, description, threshold


def read_peer_magnet_total(original, comparison, pin, cutoff):
    """Read an independently printed magnet grade and reconcile every original oxide."""
    witnesses, description, comparison_cutoff = _magnet_compilation_anchors(original, comparison, pin)
    source, peer = pin["original"], pin["comparison"]
    origin_panel, peer_panel = source["panel"], peer["panel"]
    native = read_panel_cells(original, origin_panel, "Total", source["row"],
                              (("Tonnes", "Mt"), ("TREO*", "ppm"), *((member, "ppm") for member in MAGNET_OXIDE_SPECIES)))
    printed = read_panel_cells(comparison, peer_panel, "Total", peer["row"],
                               (("Tonnage", "Mt"), ("TREO", "ppm"), ("MREO", "ppm")))
    if not comparison_cutoff or comparison_cutoff != cutoff or cutoff["amount"] != witnesses["cutoff"]["quote"]:
        raise ValueError("The tables do not use the same stated cutoff")
    pairs = [(native[original_key]["literal"], printed[peer_key]["literal"])
             for original_key, peer_key in (("Tonnes", "Tonnage"), ("TREO*", "TREO"))]
    if any(Decimal(primary.replace(",", "")) != Decimal(compiled.replace(",", "")) for primary, compiled in pairs):
        raise ValueError("The peer tonnage or TREO grade differs from the selected estimate")
    grade = printed["MREO"]["literal"]
    precision = verify_printed_group(grade, [native[member]["literal"] for member in MAGNET_OXIDE_SPECIES],
                                     ceiling=_numeric_token(printed["TREO"]))
    return grade, precision, printed, native, witnesses, description


def _compiled_magnet_context(entries, pin, edition, temporal):
    scope = unique_match(item for item in entries.get("mre_scope", ()) if item["statement_id"]
                         and item["scope"] == pin["scope"] and item["evidence"]["sha256"] == edition["sha256"]
                         and item["evidence"]["metadata"]["temporal_decision_id"] == temporal.decision_id
                         and item["evidence"]["locator"] == pin["original"]["caption"]["locator"])
    if not scope:
        raise ValueError("The original table is not the selected resource statement")
    threshold, effective = (unique_match(item for item in entries.get(field, ())
                                        if item["statement_id"] == scope["statement_id"])
                            for field in ("mre_cutoff", "mre_date"))
    if (not threshold or not effective or not threshold["evidence"]["metadata"].get("cutoff")
            or effective["evidence"]["metadata"].get("matching_rendition", {}).get("sha256") != edition["sha256"]
            or effective["context"].get("effective_date_upper_bound") != pin["publication_upper_bound"]
            or threshold["evidence"]["metadata"].get("cutoff") != effective["evidence"]["metadata"].get("cutoff")):
        raise ValueError("The peer comparison lacks the selected publication bound and cutoff")
    return scope, threshold["evidence"]["metadata"]["cutoff"]


def peer_magnet_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    if not cutoff or entries.get("magnet_reo"):
        return
    pin = unique_match(item for item in bindings if item["project_id"] == project.project_id)
    if not pin or not (original := scoped.get(pin["original"]["sha256"])):
        return
    temporal = display_temporal(qualified, original)
    if not temporal or temporal.status != "ELIGIBLE" or not (document := survey.document(original["sha256"])):
        return
    try:
        scope, threshold = _compiled_magnet_context(entries, pin, original, temporal)
        comparison = _compilation_evidence(survey, pin["comparison"]["edition"], cutoff)
        if not comparison:
            return
        edition, publication, peer = comparison
        value, precision, printed, native, witnesses, description = read_peer_magnet_total(document, peer, pin, threshold)
    except (DocumentError, IndexError, KeyError, OSError, ValueError):
        return
    row = pin["comparison"]["row"]
    position = printed["MREO"]["value"]
    evidence = source_anchor(edition, page=position["physical_page"], locator=position["locator"],
                             quote=" ".join(peer.locate(position["physical_page"], line=row).text.split()),
                             rule=RULE, published_at=publication.publication_date or "", temporal_decision_id=publication.decision_id,
                             estimate_publication_upper_bound=pin["publication_upper_bound"], cutoff=threshold,
                             comparison_lanes=printed, comparison_anchors=description, display_only=True,
                             original_estimate=scope["evidence"], original_components=native, original_anchors=witnesses,
                             temporal_decision=publication.to_dict(),
                             capture_sha256=edition["receipt_sha256"],
                             exact_edition_public_by=publication.earliest_proven_public_date)
    yield "magnet_reo", value, evidence, {"raw_value": value, "raw_unit": "ppm", "unit": "ppm", "basis": MREO_BASIS,
        "scope": scope["scope"], "statement_id": scope["statement_id"], "statement_date": scope["statement_date"],
        "category": "INDICATED_INFERRED_TOTAL", "material": "WHOLE_ORE", "native_precision": precision}


_DYTB_SPECIES = ("Dy2O3", "Tb4O7")


def _bound_total_proportions(document, spec):
    page = spec["caption"]["page"]
    caption = bound_line_anchor(document, spec["caption"])
    column = unique_match(term for term in read_line_spans(document, page, spec["header"]) if term.text == "Total")
    if not caption or not caption["quote"].startswith("Percentage Proportion of TREO") or not column:
        raise ValueError("The percentage denominator and Total column must be printed together")
    result = {}
    for species, row in zip(_DYTB_SPECIES, spec["rows"], strict=True):
        label, *values = read_line_spans(document, page, row)
        value = unique_match(term for term in values if column_spans_overlap(column, term))
        if label.text != species or value is None or not _NUMBERS.fullmatch(value.text):
            raise ValueError("The percentage must be bound to the independent Total and oxide labels")
        result[species] = {"literal": value.text, "header": column.to_dict(), "value": value.to_dict(), "caption": caption}
    return result


def reconcile_peer_dytb_grade(token, treo_percent, components, unit):
    """Check a printed whole-ore grade against same-basis oxide inputs and their original precision."""
    if len(components) != len(_DYTB_SPECIES):
        raise ValueError("Both oxide components are required")
    treo, t_min, t_max = reported_interval(treo_percent)
    if not 0 < t_min <= t_max <= 100:
        raise ValueError("The original TREO grade must be in the physical domain")
    if unit == "ppm":
        return verify_printed_group(token, components, ceiling=treo * 10_000)
    if unit != "% of TREO":
        raise ValueError("Unsupported original composition denominator")
    bounds = [reported_interval(component) for component in components]
    amin, amax = (sum(component[i] for component in bounds) for i in (1, 2))
    point, low, high = reported_interval(token)
    if not 0 < amin <= amax <= 100 or any(component[1] < 0 for component in bounds):
        raise ValueError("The source proportions must be in the physical domain")
    if not 0 < point <= 10_000 * t_max or max(low, 100 * t_min * amin) > min(high, 100 * t_max * amax):
        raise ValueError("The printed grade differs from the compatible original TREO proportions")
    return format(low, "f"), format(high, "f")


def read_peer_dytb_grade(source, comparison, spec):
    """Resolve the peer row, its documented calculation, and both original oxide cells."""
    peer = spec["comparison"]
    grade = spec["grade"]
    reference, method = (bound_line_anchor(comparison, peer[key]) for key in ("citation", "method"))
    context = bound_line_anchor(source, grade["panel"]["anchor"])
    page, row = peer["panel"]["anchor"]["page"], peer["row"]
    if (not reference or not method or not context or reference["page"] != method["page"]
            or reference["locator"] != f"PDF page {page}, lines {row - 1}-{row + 1}"
            or spec["subject"].casefold() not in reference["quote"].casefold()
            or spec["subject"].casefold() not in context["quote"].casefold()
            or spec["subject"].casefold() not in method["quote"].casefold()
            or not re.search(r"\bDyTb\b", method["quote"])):
        raise ValueError("The reported aggregate needs a named peer citation and source estimate")
    threshold = unique_match(reported_cutoff_values(context["quote"]))
    if not threshold or [threshold[field] for field in ("amount", "unit", "analyte")] != spec["cutoff"]:
        raise ValueError("The primary grade table needs the cutoff of the bound resource statement")
    components_spec = spec["components"]
    if components_spec["unit"] == "% of TREO":
        components = _bound_total_proportions(source, components_spec)
    else:
        components = read_panel_cells(source, components_spec["panel"], "Total", components_spec["row"],
                                     tuple((label, "ppm") for label in components_spec["labels"]))
    published = read_panel_cells(comparison, peer["panel"], "Developer", peer["row"], (("TREO", "%"), ("DyTb", "ppm")))
    original = read_panel_cells(source, grade["panel"], "Total", grade["row"], (("TREO", "%"),))
    number = published["DyTb"]["literal"]
    if _numeric_token(published["TREO"]) != _numeric_token(original["TREO"]):
        raise ValueError("The comparison grade refers to a different resource statement")
    bounds = reconcile_peer_dytb_grade(number, original["TREO"]["literal"],
                                       [cell["literal"] for cell in components.values()], components_spec["unit"])
    return number, bounds, published, components, original, {"reference": reference, "method": method, "source_table": context}


def _scoped_dytb_context(entries, survey, scoped, qualified, pin):
    scope = unique_match(item for item in entries.get("mre_scope", ()) if item["statement_id"]
                         and item["category"] == "MEASURED_INDICATED_INFERRED_TOTAL"
                         and item["scope"] == pin["scope"] and item["evidence"]["sha256"] == pin["scope_sha256"])
    if not scope:
        return None
    date, cutoff = (unique_match(item for item in entries.get(field, ()) if item["statement_id"] == scope["statement_id"])
                    for field in ("mre_date", "mre_cutoff"))
    edition = scoped.get(pin["source_sha256"])
    temporal = display_temporal(qualified, edition) if edition else None
    if (not date or date["value"] != pin["date"] or not cutoff
            or (cutoff["value"], cutoff["unit"], cutoff["basis"]) != tuple(pin["cutoff"])
            or not temporal or temporal.status != "ELIGIBLE"):
        return None
    if document := survey.document(edition["sha256"]):
        return scope, cutoff, date, temporal, document


def peer_dytb_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    if entries.get("hree_dytb") or not cutoff:
        return
    pin = unique_match(item for item in bindings if item["project_id"] == project.project_id)
    if not pin or not (context := _scoped_dytb_context(entries, survey, scoped, qualified, pin)):
        return
    scope, threshold, date, temporal, source = context
    try:
        edition, publication = replay_public_disclosure(pin["comparison"]["disclosure"], survey, cutoff)
        comparison = survey.cache.pdf(survey.cas.read(edition["sha256"]), edition["sha256"])
        number, bounds, compiled, components, grade, anchors = read_peer_dytb_grade(source, comparison, pin)
        details = [bound_line_anchor(source, anchor) for anchor in pin["original_witnesses"]]
        if not all(details):
            return
    except (DocumentError, IndexError, KeyError, OSError, ValueError):
        return
    position = compiled["DyTb"]["value"]
    evidence = source_anchor(edition, page=position["physical_page"], locator=position["locator"],
                             quote=" ".join(comparison.locate(position["physical_page"], line=position["line"]).text.split()),
                             rule=RULE, published_at=publication.publication_date or "", temporal_decision_id=publication.decision_id,
                             comparison_lanes=compiled, comparison_anchors=anchors, original_source_sha256=source.source_sha256,
                             original_edition_temporal_decision=temporal.to_dict(), original_components=components, original_grade=grade,
                             original_witnesses=details, original_estimate=scope["evidence"], cutoff_witness=threshold["evidence"],
                             estimate_date_witness=date["evidence"], display_only=True,
                             publication_role="PEER_COMPILATION_RECONCILED_TO_RESOURCE")
    yield "hree_dytb", number, evidence, {"raw_value": number, "raw_unit": "ppm", "unit": "ppm", "basis": "+".join(_DYTB_SPECIES),
        "scope": scope["scope"], "statement_id": scope["statement_id"], "statement_date": scope["statement_date"],
        "category": "MEASURED_INDICATED_INFERRED_TOTAL", "material": "WHOLE_ORE", "native_precision": bounds}


def _summary_witnesses(document, spec):
    witnesses = {name: bound_line_anchor(document, pin) for name, pin in spec["witnesses"].items()}
    if not all(witnesses.values()) or not explicitly_unapplied_cutoff(witnesses["cutoff"]["quote"]):
        raise ValueError("The two tables require dated scope, source attribution and an explicit unapplied cutoff")
    definitions = [_TREO_EXCLUSIONS.fullmatch(witnesses[key]["quote"]) for key in ("source_definition", "summary_definition")]
    if not all(definitions) or definitions[0][1] != definitions[1][1] or "Y2O3" not in definitions[0][1]:
        raise ValueError("The two TREO definitions must disclose identical exclusions")
    return witnesses


def _numeric_token(lane):
    return Decimal(lane["literal"].replace(",", ""))


def _annual_resource_anchors(document, pin, project):
    parent_name, _, detail = project.name.partition(" — ")
    specs = [pin[key] for key in ("issuer", "parent", "caption", "cutoff")]
    issuer, parent, caption, cutoff = (bound_line_anchor(document, spec)
                                       if spec["locator"] == f"PDF page {spec['page']}, line {spec['line']}" else None
                                       for spec in specs)
    if not all((issuer, parent, caption, cutoff)) or not detail:
        raise ValueError("The annual resource block needs exact issuer, deposit and cutoff witnesses")
    company, _, code = issuer["quote"].partition(" (ASX:")
    registered = registered_resource_scope({"caption_anchors": [{"physical_page": caption["page"],
                "text": caption["quote"], "locator": caption["locator"]}]}, project)
    if (issuer["page"] != 1 or code.strip() != f"{project.listing_code})"
            or not same_registered_issuer(company, project.developer) or not registered
            or not re.search(rf"(?<!\w){re.escape(parent_name)}(?!\w)", parent["quote"], re.I)
            or len({parent["page"], caption["page"], cutoff["page"]}) != 1):
        raise ValueError("The publisher and nested project identity do not match the registered scope")
    return issuer, parent, caption, cutoff


def _read_annual_partition(document, pin, project, required):
    issuer, parent, caption, cutoff = _annual_resource_anchors(document, pin, project)
    page = caption["page"]
    panel = {"anchor": pin["caption"], "anchor_end": pin["caption"]["line"], "tiers": pin["tiers"],
             "alignment": "NEAREST_HEADER"}
    indicated, inferred, total = pin["rows"]
    serial = (pin["parent"]["line"], pin["caption"]["line"], *pin["tiers"], indicated, inferred,
              total, pin["cutoff"]["line"])
    if (tuple(sorted(set(serial))) != serial or "JORC (2012)" not in caption["quote"]
            or any(is_numbered_table_caption(document.locate(page, line=n).text)
                   for n in range(total + 1, pin["cutoff"]["line"]))):
        raise ValueError("The resource partition needs ordered rows and a bound JORC caption")
    cutoff_value = unique_match(reported_cutoff_values(cutoff["quote"]))
    rows = {role: read_panel_cells(document, panel, role, n, required)
            for role, n in zip(("Indicated", "Inferred", "Total"), pin["rows"], strict=True)}
    ores = [reported_interval(row["Tonnes"]["literal"]) for row in rows.values()]
    if not cutoff_value or max(ores[2][1], ores[0][1] + ores[1][1]) > min(ores[2][2], ores[0][2] + ores[1][2]):
        raise ValueError("The resource table requires the applied cutoff and reconciled tonnages")
    return {"issuer": issuer, "parent": parent, "caption": caption, "cutoff_witness": cutoff,
            "cutoff": cutoff_value, "class_rows": rows}


def read_annual_resource_group(document, pin, project, field):
    """Read a direct issuer aggregate alongside the uniquely identified JORC partition."""
    lane = pin["aggregates"][field]
    label, species = _ANNUAL_GROUPS[field]
    heading_line, heading_text = lane["heading"]
    total = pin["rows"][-1]
    if (not total < heading_line <= lane["row"] <= total + 3 or lane["row"] >= pin["cutoff"]["line"]
            or heading_text != label or lane["unit"] != "ppm"):
        raise ValueError("The grade summary must immediately follow its classified resource table")
    required = (("Tonnes", "Mt"), ("TREO", "ppm"), *((member, "ppm") for member in species))
    details = _read_annual_partition(document, pin, project, required)
    rows, page = details["class_rows"], details["caption"]["page"]
    inline = heading_line == lane["row"]
    if not inline and heading_line != total + 1:
        raise ValueError("The group header must identify the accompanying row")
    read_lane = read_inline_quantity_lane if inline else read_quantity_lane
    if not (reading := read_lane(document, page, lane)):
        raise ValueError("The grade summary requires an exact ppm reading")
    value, heading, unit, span = reading
    headers = [rows["Total"][member]["header"] for member in species]
    if inline and not (min(item["start_column"] for item in headers) <= span.start_column
                       <= span.end_column <= max(item["end_column"] for item in headers)):
        raise ValueError("The inline summary falls outside its component columns")
    precision = verify_printed_group(value, [rows["Total"][member]["literal"] for member in species],
                                     ceiling=_numeric_token(rows["Total"]["TREO"]))
    return value, precision, span, {**details, "group_header": heading.to_dict(), "group_unit": unit.to_dict()}


def read_annual_classified_resources(document, pin, project, *, oxides=()):
    """Read a complete Indicated/Inferred partition and cross-check the total grade."""
    if set(oxides) - set(TOTAL_REO_15) or len(oxides) != len(set(oxides)):
        raise ValueError("Expected distinct oxide species within the Census composition columns")
    required = (("Tonnes", "Mt"), ("TREO", "ppm"), *((oxide, "ppm") for oxide in oxides))
    details = _read_annual_partition(document, pin, project, required)
    block = document.pages[details["caption"]["page"] - 1].splitlines()
    observed = [n for n in range(pin["tiers"][-1] + 1, pin["rows"][-1] + 1) if block[n - 1].strip()]
    if observed != list(pin["rows"]):
        raise ValueError("The classified rows must cover the whole printed partition")
    rows = details["class_rows"]
    ore, grade = ([rows[role][key]["literal"] for role in ("Indicated", "Inferred")] for key in ("Tonnes", "TREO"))
    low, high = grade_weight_envelope(ore, grade)
    _, total_low, total_high = reported_interval(rows["Total"]["TREO"]["literal"])
    if max(low, total_low) > min(high, total_high):
        raise ValueError("The classified grades do not reconcile to the printed Total")
    return {**details, "weighted_grade_interval": [format(low, "f"), format(high, "f")]}


def _annual_timing(edition, temporal):
    return {"rule": RULE, "temporal_decision_id": temporal.decision_id,
            "published_at": temporal.publication_date or "", "capture_sha256": edition["receipt_sha256"],
            "exact_edition_public_by": temporal.earliest_proven_public_date,
            "temporal_decision": temporal.to_dict(), "display_only": True}


def _annual_statement(edition, project, caption):
    return {"scope": caption["quote"], "statement_id": digest([project.project_id, edition["sha256"], caption["locator"]])}


def _annual_group_facts(entries, field, result, edition, temporal, project):
    value, precision, span, details = result
    caption = details["caption"]
    if entries.get("mre_scope") and any(item["scope"] != caption["quote"] for item in entries["mre_scope"]):
        return
    context = {**_annual_statement(edition, project, caption), "category": "INDICATED_INFERRED_TOTAL"}
    timing = _annual_timing(edition, temporal)
    proof = source_anchor(edition, page=span.physical_page, quote=span.text, locator=span.locator, **timing, **details)
    yield field, value, proof, {**context, "basis": "+".join(_ANNUAL_GROUPS[field][1]), "material": "原報資源表品位",
                                "unit": "ppm", "raw_unit": "ppm", "raw_value": value, "native_precision": precision}
    for field, text, witness in (
        ("mre_status", "有 MRE（展示證據）", caption), ("mre_scope", caption["quote"], caption),
        ("mre_cutoff", " ".join(details["cutoff"][key] for key in ("operator", "amount", "unit", "analyte")
                                if details["cutoff"][key]), details["cutoff_witness"]),
    ):
        if not entries.get(field):
            proof = source_anchor(edition, **witness, **timing, cutoff=details["cutoff"], panel_caption=caption)
            yield field, text, proof, context


def _annual_classified_facts(entries, details, edition, temporal, project):
    caption = details["caption"]
    context = _annual_statement(edition, project, caption)
    if any(item["statement_id"] != context["statement_id"] for item in entries.get("mre_scope", ())):
        return
    timing = _annual_timing(edition, temporal)
    for role, prefix in (("Indicated", "mi"), ("Inferred", "inf")):
        for suffix, lane, unit, basis in _ANNUAL_CLASS_MEASURES:
            field = f"{prefix}_{suffix}"
            if entries.get(field):
                continue
            cell = details["class_rows"][role][lane]
            value, anchor = cell["literal"], cell["value"]
            _, low, high = reported_interval(value)
            proof = source_anchor(edition, page=anchor["physical_page"], quote=value, locator=anchor["locator"],
                                  **timing, **details, column=cell)
            yield field, value, proof, {**context, "category": f"{role.upper()}_ONLY", "material": "WHOLE_ORE",
                "unit": unit, "raw_unit": unit, "raw_value": value, "basis": basis,
                "native_precision": [format(low, "f"), format(high, "f")]}


def _annual_oxide_facts(entries, details, edition, temporal, project, oxides):
    context = _annual_statement(edition, project, details["caption"])
    scopes = entries.get("mre_scope", ())
    if not scopes or any(item["statement_id"] != context["statement_id"] for item in scopes):
        return
    timing = _annual_timing(edition, temporal)
    classes = {"Indicated": "INDICATED_ONLY", "Inferred": "INFERRED_ONLY", "Total": "TOTAL"}
    for oxide in oxides:
        field = f"el_{oxide.lower()}"
        if entries.get(field):
            continue
        for role, row in details["class_rows"].items():
            lane = row[oxide]
            value, anchor = lane["literal"], lane["value"]
            point, low, high = reported_interval(value)
            if point < 0 or low > reported_interval(row["TREO"]["literal"])[2]:
                continue
            proof = source_anchor(edition, page=anchor["physical_page"], quote=value, locator=anchor["locator"],
                                  **timing, **details, column=lane, classification=classes[role])
            yield field, value, proof, {**context, "category": classes[role], "material": "WHOLE_ORE",
                "unit": "ppm", "raw_unit": "ppm", "raw_value": value, "basis": oxide,
                "native_precision": [format(low, "f"), format(high, "f")]}


def annual_resource_group_facts(entries, bindings, project, scoped, survey, cutoff):
    """Expose the supported direct annual-report grades and their exact scope."""
    pin = unique_match(p for p in bindings if p["project_id"] == project.project_id)
    if not cutoff or not pin:
        return
    pending = [field for field in pin["aggregates"] if not entries.get(field)]
    classified = pin.get("classified_quantities") is True
    oxides = [oxide for oxide in pin.get("oxide_columns", ()) if not entries.get(f"el_{oxide.lower()}")]
    if not pending and not classified and not oxides:
        return
    try:
        captured = _compilation_evidence(survey, pin["source"], cutoff)
    except (DocumentError, IndexError, OSError, ValueError):
        return
    if not captured:
        return
    edition, temporal, document = captured
    if edition["sha256"] not in scoped or edition["project_ids"] != [project.project_id]:
        return
    if classified:
        try:
            partition = read_annual_classified_resources(document, pin, project)
            yield from _annual_classified_facts(entries, partition, edition, temporal, project)
        except (DocumentError, IndexError, OSError, ValueError):
            pass
    for field in pending:
        try:
            result = read_annual_resource_group(document, pin, project, field)
        except (DocumentError, IndexError, OSError, ValueError):
            continue
        yield from _annual_group_facts(entries, field, result, edition, temporal, project)
    if oxides:
        try:
            partition = read_annual_classified_resources(document, pin, project, oxides=oxides)
        except (DocumentError, IndexError, OSError, ValueError):
            return
        yield from _annual_oxide_facts(entries, partition, edition, temporal, project, oxides)


def _read_reconciled_class(document, category, original, summary, original_row, summary_row):
    dated = read_panel_cells(document, original, category, original_row, (("Tonnes", "Mt"), ("TREO", "%")))
    analysed = read_panel_cells(document, summary, category, summary_row,
                               (("Tonnage", "Mt"), ("TREO1", "ppm"), ("Contained", "t")))
    source_ore, source_grade = map(_numeric_token, dated.values())
    ore, grade, contained = map(_numeric_token, analysed.values())
    if (ore <= 0 or grade <= 0 or source_ore.quantize(ore, rounding=ROUND_HALF_UP) != ore
            or source_grade * 10_000 != grade or ore * grade != contained):
        raise ValueError("Analyst row does not reconcile to its dated resource class at displayed precision")
    return dated, analysed


def read_stated_contained_summary(document, spec):
    """Read an analyst's printed mass after cross-checking every class against the dated estimate."""
    if document.source_sha256 != spec["source_sha256"]:
        raise ValueError("Analyst summary source differs from the selected edition")
    witnesses = _summary_witnesses(document, spec)
    original, summary = spec["original"], spec["summary"]
    primary_page, summary_page = original["anchor"]["page"], summary["anchor"]["page"]
    primary_indicated, analyst_indicated = spec["indicated_lines"]
    if not reported_date_matches(original["anchor"]["quote"], spec["statement_date"], effective=True):
        raise ValueError("The original caption does not establish the selected estimate date")
    if (not all(witnesses[key]["page"] == summary_page for key in ("asset", "summary_definition", "reporter", "rounding"))
            or witnesses["cutoff"]["page"] != primary_page
            or not original["rows"][0] < primary_indicated < original["rows"][1]
            or not summary["rows"][0] < analyst_indicated < summary["rows"][1]
            or tuple(span.text for span in read_line_spans(document, primary_page, primary_indicated)) != ("Indicated", "0")
            or tuple(span.text for span in read_line_spans(document, summary_page, analyst_indicated)) != ("Indicated",)):
        raise ValueError("The report cannot be reconciled as a Measured and Inferred partition")
    rows = {category: _read_reconciled_class(document, category, original, summary, a, b)
            for category, a, b in zip(_SUMMARY_CLASSES, original["rows"], summary["rows"], strict=True)}
    amounts = [_numeric_token(rows[category][1]["Contained"]) for category in _SUMMARY_CLASSES]
    if amounts[0] + amounts[1] != amounts[2]:
        raise ValueError("The reported class amounts do not partition the printed total")
    return rows, witnesses


def _selected_summary_pair(entries, spec, row, decision):
    coaligned = []
    for field, header, unit in (("inf_ore_mt", "Tonnes", "Mt"), ("inf_treo_grade", "TREO", "%")):
        lane = row[header]
        item = unique_match(entries.get(field, ()))
        if not item:
            return None
        proof = item["evidence"]
        if ((proof["sha256"], proof["locator"], proof["metadata"]["temporal_decision_id"]) !=
                (spec["source_sha256"], lane["value"]["locator"], decision.decision_id)
                or item["category"] != "INFERRED_ONLY" or item["statement_date"] != spec["statement_date"]
                or item["raw_unit"] != unit or item["raw_value"] != lane["literal"]
                or normalize_table_label(item["scope"]) != spec["original"]["anchor"]["quote"]):
            return None
        coaligned.append(item)
    ore, grade = coaligned
    keys = ("statement_id", "scope", "statement_date", "category", "material")
    if not ore["statement_id"] or not ore["material"] or grade["basis"] != "TREO" or any(ore[key] != grade[key] for key in keys):
        return None
    return {key: ore[key] for key in keys}


def _stated_class_mass(column, category, rows, witnesses, spec, edition, temporal, parent):
    dated, summary = rows[category]
    lane = summary["Contained"]["value"]
    value, low, high = reported_interval(lane["text"])
    _, ore_low, ore_high = reported_interval(dated["Tonnes"]["literal"])
    _, grade_low, grade_high = reported_interval(dated["TREO"]["literal"])
    report_meta = {"caption": spec["summary"]["anchor"], "attribution": witnesses["reporter"],
                   "resource_rounding_interval_kt": [format(10 * ore_low * grade_low, "f"), format(10 * ore_high * grade_high, "f")],
                   "reported_classes": rows, "source_witnesses": witnesses}
    proof = source_anchor(edition, page=lane["physical_page"], locator=lane["locator"], quote=lane["text"],
                          published_at=temporal.publication_date, temporal_decision_id=temporal.decision_id,
                          rule="census-stated-resource-summary-v1", reported_resource_summary=report_meta,
                          group_definition=witnesses["summary_definition"], display_only=True)
    as_kt = tuple(format(bound.scaleb(-3), "f") for bound in (value, low, high))
    return column, as_kt[0], proof, {**parent, "basis": "TREO", "unit": "kt", "raw_unit": "t",
                                     "raw_value": lane["text"], "native_precision": as_kt[1:]}


def _stated_summary_facts(entries, spec, edition, survey, temporal):
    if not (document := survey.document(edition["sha256"])):
        return
    rows, witnesses = read_stated_contained_summary(document, spec)
    if not (parent := _selected_summary_pair(entries, spec, rows["Inferred"][0], temporal)):
        return
    if not entries.get("inf_treo_kt"):
        yield _stated_class_mass("inf_treo_kt", "Inferred", rows, witnesses, spec, edition, temporal, parent)
    if any(not entries.get(key) for key in ("mi_treo_kt", "mi_treo_grade", "mi_ore_mt")):
        # The original explicitly lists Indicated as zero and the analyst leaves it empty.
        measured_parent = {**parent, "category": "MEASURED_ONLY"}
        fact = _stated_class_mass("mi_treo_kt", "Measured", rows, witnesses, spec, edition, temporal, measured_parent)
        _, _, proof, fields = fact
        summary_proof = proof["metadata"]["reported_resource_summary"]
        lower, upper = map(Decimal, summary_proof["resource_rounding_interval_kt"])
        displayed_lower, displayed_upper = map(Decimal, fields["native_precision"])
        if max(lower, displayed_lower) <= min(upper, displayed_upper):
            summary_proof["indicated_rows"] = [
                {"page": page, "locator": f"PDF page {page}, line {line}",
                 "quote": " ".join(document.locate(page, line=line).text.split())}
                for page, line in zip((spec["original"]["anchor"]["page"], spec["summary"]["anchor"]["page"]),
                                      spec["indicated_lines"], strict=True)
            ]
            if not entries.get("mi_treo_kt"):
                yield fact
            if not entries.get("mi_treo_grade"):
                grade = rows["Measured"][0]["TREO"]["value"]
                token = grade["text"]
                _, grade_low, grade_high = reported_interval(token)
                grade_proof = {**proof, "page": grade["physical_page"], "locator": grade["locator"], "quote": token}
                yield "mi_treo_grade", token, grade_proof, {
                    **measured_parent, "basis": "TREO", "unit": "%", "raw_unit": "%", "raw_value": token,
                    "native_precision": (format(grade_low, "f"), format(grade_high, "f")),
                }
            if not entries.get("mi_ore_mt"):
                ore = rows["Measured"][0]["Tonnes"]["value"]
                token = ore["text"]
                _, low, high = reported_interval(token)
                ore_proof = {**proof, "page": ore["physical_page"], "locator": ore["locator"], "quote": token}
                yield "mi_ore_mt", token, ore_proof, {
                    **measured_parent, "basis": "ORE", "unit": "Mt", "raw_unit": "Mt", "raw_value": token,
                    "native_precision": (format(low, "f"), format(high, "f")),
                }


def stated_contained_summary_facts(entries, bindings, project, scoped, survey, qualified, cutoff):
    """Publish only a fixed analyst-reported quantity alongside its same-edition resource evidence."""
    if not cutoff or all(entries.get(key) for key in ("inf_treo_kt", "mi_treo_kt", "mi_treo_grade", "mi_ore_mt")):
        return
    spec = unique_match(item for item in bindings if item["project_id"] == project.project_id)
    if not spec or not (edition := scoped.get(spec["source_sha256"])) or edition["receipt_sha256"] != spec["capture_sha256"]:
        return
    temporal = display_temporal(qualified, edition)
    if not temporal or temporal.status != "ELIGIBLE":
        return
    try:
        yield from _stated_summary_facts(entries, spec, edition, survey, temporal)
    except (DocumentError, IndexError, KeyError, OSError, ValueError):
        return
