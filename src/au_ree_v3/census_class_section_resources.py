"""Display class-specific resource quantities in their verified estimate scope."""

from calendar import month_name
from datetime import date
from decimal import Decimal
from itertools import product
import json
import re

from .census_display_evidence import source_anchor
from .census_native_magnet_groups import resource_group_temporal
from .census_resource_quantity_lanes import (
    CLASSIFIED_TREO_SUM, REPORTED_MI_MASS, RESOURCE_MASS_CLASSES, bound_line_anchor, classified_treo_subtotal,
    read_classification_mass_lanes, read_line_spans, read_quantity_lane, unique_match, verify_printed_group,
)
from .classified_oxide_mass import REVIEWS, classified_cutoff_rows, read_original
from .comparability import TOTAL_REO_15
from .contracts.temporal import evaluate_temporal
from .development import publication_calendar_date
from .documents import DocumentError
from .issuer_publication import PUBLICATION_SCHEMA, verify_publisher_edition
from .normalization import exact_unit_exponent, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_statement_text import original_resource_quote, reported_date_matches, reported_treo_species
from .resource_table_binding import (
    bind_page_row, candidate_header_role, candidate_header_unit, column_spans_overlap, is_numbered_table_caption,
    layout_line_spans,
)
from .sources import validate_edition_proofs

_FIELDS = {"INDICATED": ("mi", "INDICATED_ONLY"), "INFERRED": ("inf", "INFERRED_ONLY")}
_MEASURES = (("ore_mt", "Mt", "ORE"), ("treo_grade", "ppm", "TREO"))
_RULE = "census-class-section-restatements-v1"
_NATIVE_SUBTOTAL_RULE = "census-native-class-subtotal-v1"
_DRY_BASIS = re.compile(r"Mineral Resource tonnages (?:are|were) (?:estimated and )?reported on a dry basis\.", re.I)
_DRY_RESOURCE = re.compile(r"\btonnages (?:have been|are) estimated on a dry(?:, in situ)? basis\.", re.I)
_CONTAINED_FIELDS = ("ore_mt", "grade", "contained_treo_kt")
_CONTAINED_SUMMARY = re.compile(
    rf'\bMeasured and Indicated\b[^.]*?\bor (?P<tonnes>{NUMBER}) tonnes, of the .+? total contained TREO\.', re.I,
)
_UNCHANGED_ASX = re.compile(
    r"The work did not result in any material change to the previously reported Mineral Resources "
    r"for the project \(refer to ASX announcement (?P<day>\d{1,2} [A-Za-z]+ \d{4})\)\.", re.I,
)
_PROSPECT_RESTATEMENT = re.compile(
    rf"an Indicated Resource of (?P<indicated>{NUMBER})\s*Mt\s*@\s*{NUMBER}\s*ppm TREO "
    rf"and an Inferred Resource of (?P<inferred>{NUMBER})\s*Mt\s*@\s*{NUMBER}\s*ppm TREO",
    re.I,
)


def read_native_class_subtotal(document, pin, selected_total, cutoff):
    """Bind the adjacent reported subtotal to the selected native resource table."""
    caption, dry_basis, summary = (bound_line_anchor(document, pin[key]) for key in ("caption", "dry_basis", "summary"))
    if not all((caption, dry_basis, summary)) or not _DRY_BASIS.fullmatch(dry_basis["quote"]):
        raise ValueError("The subtotal requires exact caption, dry basis and summary witnesses")
    threshold = unique_match(reported_cutoff_values(caption["quote"]))
    if not threshold or tuple(threshold[k] for k in ("amount", "unit", "analyte")) != tuple(cutoff):
        raise ValueError("The native table does not reproduce the selected cutoff")
    match = REPORTED_MI_MASS.match(summary["quote"])
    page, total_line = caption["page"], pin["rows"][-1]
    dry_line, summary_line = (int(re.search(r"\blines? (\d+)", x["locator"])[1]) for x in (dry_basis, summary))
    lines = document.locate(page).text.splitlines()
    if (not match or not all(x["page"] == page for x in (dry_basis, summary, selected_total))
            or not total_line < dry_line < summary_line or any(line.strip() for line in lines[dry_line:summary_line - 1])):
        raise ValueError("The reported dry mass subtotal must immediately follow its table notes")
    masses = read_classification_mass_lanes(document, caption, pin["header_line"], pin["rows"], summary)
    total_anchor = masses["Total"]["value"]["locator"]
    if (selected_total["quote"] != " ".join(lines[total_line - 1].split())
            or selected_total["locator"].split(";", 1)[0] != total_anchor):
        raise ValueError("The native total row differs from the selected estimate's witness")
    components = [masses[name]["number"] for name in RESOURCE_MASS_CLASSES[:-1]]
    verify_printed_group(masses["Total"]["number"], components, ceiling=None)
    number = match["mass"]
    precision = verify_printed_group(number, components[:2], ceiling=None)
    return number, bool(match["approximate"]), precision, summary, {
        "table_caption": caption, "dry_basis_witness": dry_basis, "classification_masses": masses,
    }


def _native_subtotal_scope(entries, pin, sha):
    parent = unique_match(item for item in entries.get("mre_scope", ()) if item["scope"] == pin["scope"]
                          and item["category"] == "MEASURED_INDICATED_INFERRED_TOTAL"
                          and item["evidence"].get("sha256") == sha and item["statement_id"])
    if not parent:
        return None
    threshold = unique_match(item for item in entries.get("mre_cutoff", ())
                             if item["statement_id"] == parent["statement_id"]
                             and item["evidence"].get("sha256") == sha)
    if not threshold:
        return None
    evidence = threshold["evidence"]
    cutoff = (threshold["raw_value"], threshold["raw_unit"], evidence["metadata"]["cutoff_analyte"])
    return parent, evidence, cutoff


def native_class_subtotal_facts(entries, bindings, project_id, scoped, survey, qualified, cutoff):
    if entries.get("mi_ore_mt") or not cutoff:
        return
    for pin in bindings:
        if pin["project_id"] != project_id or not (edition := scoped.get(pin["source_sha256"])):
            continue
        try:
            bound = _native_subtotal_scope(entries, pin, edition["sha256"])
            temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
            if (not bound or not temporal or temporal.status != "ELIGIBLE"
                    or temporal.publication_date != pin["publication_date"]
                    or not (document := survey.document(edition["sha256"]))):
                continue
            parent, threshold, selected_cutoff = bound
            reading = read_native_class_subtotal(document, pin, parent["evidence"], selected_cutoff)
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        number, approximate, precision, summary, evidence = reading
        proof = source_anchor(edition, **summary, rule=_NATIVE_SUBTOTAL_RULE, published_at=temporal.publication_date,
                              temporal_decision_id=temporal.decision_id, selected_cutoff=threshold,
                              parent_scope=parent["evidence"], display_only=True, **evidence, **timing)
        yield "mi_ore_mt", f"≈{number}" if approximate else number, proof, {
            "raw_value": f"approximately {number}" if approximate else number, "raw_unit": "Mt", "unit": "Mt",
            "basis": "ORE", "material": "WHOLE_ORE", "category": "MEASURED_INDICATED_TOTAL",
            "scope": parent["scope"], "statement_date": parent["statement_date"], "statement_id": parent["statement_id"],
            "native_precision": precision,
        }


def _native_contained_row(document, caption, page, row, category):
    label, *_ = read_line_spans(document, page, row)
    if label.text.casefold() != category.casefold():
        raise ValueError("The printed JORC category does not match the partition")
    columns = bind_page_row(document, page=page, row_line=row, caption_line=caption)
    cells = {key: unique_match(cell for cell in columns if cell.variable == key) for key in _CONTAINED_FIELDS}
    if any(cell is None or cell.header is None or cell.unit_label is None for cell in cells.values()):
        raise ValueError("The resource row lacks one or more named quantity columns")
    ore, grade, mass = (cells[key] for key in _CONTAINED_FIELDS)
    if ore.unit != "Mt" or grade.unit not in ("%", "ppm") or grade.chemical_basis != "TREO" or mass.chemical_basis != "TREO":
        raise ValueError("Expected bulk ore tonnes, TREO grade and contained TREO mass")
    integral = mass.value.text.replace(",", "")
    if not integral.isdecimal() or int(integral) <= 0:
        raise ValueError("Expected a positive original integer mass")
    exponent = exact_unit_exponent(mass.unit, "t")
    bounds = tuple(a.scaleb(exponent) for a in reported_interval(integral, significant_figures=len(integral.rstrip("0"))))
    _, ore_low, ore_high = reported_interval(ore.value.text)
    _, grade_low, grade_high = reported_interval(grade.value.text)
    scale = 10_000 if grade.unit == "%" else 1
    if max(bounds[1], ore_low * grade_low * scale) > min(bounds[2], ore_high * grade_high * scale):
        raise ValueError("Contained TREO does not reconcile with the original ore mass and grade")
    evidence = {name: {"value": cell.value.to_dict(), "unit": cell.unit, "header": cell.header.to_dict(),
                       "unit_anchor": cell.unit_label.to_dict()} for name, cell in cells.items()}
    return bounds, {"label": label.to_dict(), "quantities": evidence,
                    "mass_precision_tonnes": [format(value, "f") for value in bounds[1:]]}


def _dry_treo_panel(document, profile):
    chemistry, material = (bound_line_anchor(document, profile[key]) for key in ("chemistry", "material"))
    if not chemistry or not material or not _DRY_RESOURCE.search(material["quote"]):
        raise ValueError("Missing dry material or TREO definition")
    definition = re.sub(r"\)\s*\+\s*Yttrium \(Y2O3\)\.?$", ", Y2O3)", chemistry["quote"].lstrip("* "), flags=re.I)
    if set(reported_treo_species([definition])) != set(TOTAL_REO_15):
        raise ValueError("The resource table does not define the canonical TREO species")
    return {"material_witness": material, "treo_definition": chemistry}


def _class_panel(document, profile):
    caption = bound_line_anchor(document, profile["caption"])
    page, first, rows = profile["caption"]["page"], profile["caption_line"], profile["rows"]
    if (not caption or not re.fullmatch(rf"PDF page {page}, (?:line {first}|lines {first}-\d+)", caption["locator"])
            or tuple(rows) != tuple(sorted(set(rows))) or len(rows) != len(RESOURCE_MASS_CLASSES) or rows[0] <= first
            or any(is_numbered_table_caption(text) for text in document.pages[page - 1].splitlines()[first:rows[-1]])):
        raise ValueError("The contained rows do not belong to the selected resource table")
    return caption, (page, first, rows)


def _grade_weight_envelope(ores, grades):
    ore_bounds = [reported_interval(token)[1:] for token in ores]
    grade_bounds = [reported_interval(token)[1:] for token in grades]
    if any(lo <= 0 for lo, _ in (*ore_bounds, *grade_bounds)):
        raise ValueError("Class grade verification requires positive ore and grade intervals")
    weighted = [(a * x + b * y) / (a + b)
                for a, b, x, y in product(*ore_bounds, *grade_bounds)]
    return min(weighted), max(weighted)


def read_native_reported_mi_grade(document, pin, parent, threshold):
    """Cross-check a directly reported grade against the same dated class partition."""
    caption, (page, first, rows) = _class_panel(document, pin)
    section, summary, chemistry = (bound_line_anchor(document, pin[key]) for key in ("partition", "summary", "chemistry"))
    if not (section and summary and chemistry and reported_date_matches(caption["quote"], parent["statement_date"], effective=True)
            and _matches_cutoff(caption["quote"], threshold)):
        raise ValueError("The summary requires the selected estimate, cutoff and chemical definition")
    definition = chemistry["quote"].removeprefix("• TREO = Total Rare Earth Oxides – ").rstrip(".")
    if set(definition.split(", ")) != set(TOTAL_REO_15):
        raise ValueError("The dated table does not define the reported TREO species")
    grade_match = re.search(rf"\bMeasured and Indicated Resources total (?P<ore>{NUMBER}) Mt @ (?P<grade>{NUMBER})% TREO\b", summary["quote"])
    header_row, ore_units, grade_units = pin["header_lines"]
    block = document.locate(page).text.splitlines()
    if (not grade_match or any(witness["page"] != page for witness in (section, chemistry, parent["evidence"]))
            or not first < header_row < ore_units < grade_units < pin["partition_line"] < rows[0]
            or section["locator"] != f"PDF page {page}, line {pin['partition_line']}"
            or not section["quote"].startswith(parent["scope"])
            or parent["evidence"]["quote"] != " ".join(block[rows[-1] - 1].split())):
        raise ValueError("The printed class partition differs from the selected resource panel")
    ore_head, grade_head, *_ = read_line_spans(document, page, header_row)
    ore_unit = unique_match(s for s in read_line_spans(document, page, ore_units) if s.text == "Mt")
    grade_unit, *_ = read_line_spans(document, page, grade_units)
    if (not ore_unit or not column_spans_overlap(ore_head, ore_unit)
            or (ore_head.text, grade_head.text, grade_unit.text) != ("Tonnage", "TREO", "%")):
        raise ValueError("The native ore and TREO grade headers could not be bound")
    classes = {}
    for label, line in zip(RESOURCE_MASS_CLASSES, rows, strict=True):
        category, ore, grade, *_ = read_line_spans(document, page, line)
        if (category.text != label or not column_spans_overlap(ore_head, ore)
                or not column_spans_overlap(grade_head, grade) or not column_spans_overlap(grade_unit, grade)):
            raise ValueError("A class row lies outside the ore and grade column rails")
        classes[label] = {"ore": ore.to_dict(), "grade": grade.to_dict()}
    keys = RESOURCE_MASS_CLASSES[:2]
    ores = [classes[key]["ore"]["text"] for key in keys]
    grades = [classes[key]["grade"]["text"] for key in keys]
    verify_printed_group(grade_match["ore"], ores, ceiling=None)
    verify_printed_group(classes["Total"]["ore"]["text"], [*ores, classes["Inferred"]["ore"]["text"]], ceiling=None)
    token = grade_match["grade"]
    _, low, high = reported_interval(token)
    weighted_low, weighted_high = _grade_weight_envelope(ores, grades)
    if max(low, weighted_low) > min(high, weighted_high):
        raise ValueError("The reported grade does not overlap the class-weighted precision interval")
    return token, (format(low, "f"), format(high, "f")), summary, {
        "class_rows": classes, "table_caption": caption, "partition_heading": section, "treo_definition": chemistry,
        "grade_header": grade_head.to_dict(), "grade_unit": grade_unit.to_dict(),
        "weighted_grade_interval": [format(weighted_low, "f"), format(weighted_high, "f")],
    }


def native_reported_mi_grade_facts(entries, bindings, project_id, scoped, survey, qualified, cutoff):
    if not cutoff or (entries.get("mi_treo_grade") and entries.get("mi_ore_mt")):
        return
    for pin in bindings:
        if pin["project_id"] != project_id or not (edition := scoped.get(pin["source_sha256"])):
            continue
        try:
            bound = _native_subtotal_scope(entries, pin, edition["sha256"])
            temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
            if not bound or not temporal or temporal.status != "ELIGIBLE" or not (document := survey.document(edition["sha256"])):
                continue
            parent, threshold, cutoff_triplet = bound
            token, precision, claim, details = read_native_reported_mi_grade(document, pin, parent, cutoff_triplet)
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        proof = source_anchor(edition, **claim, rule=_RULE, published_at=temporal.publication_date,
                              temporal_decision_id=temporal.decision_id, selected_cutoff=threshold,
                              parent_scope=parent["evidence"], display_only=True, **details, **timing)
        fields = {"category": "MEASURED_INDICATED_TOTAL", "material": "WHOLE_ORE", "scope": parent["scope"],
                  "statement_id": parent["statement_id"], "statement_date": parent["statement_date"]}
        if not entries.get("mi_treo_grade"):
            yield "mi_treo_grade", token, proof, {**fields, "raw_value": token, "raw_unit": "%", "unit": "%",
                                                 "basis": "TREO", "native_precision": precision}
        mass = REPORTED_MI_MASS.search(claim["quote"])
        if mass and not mass["approximate"] and not entries.get("mi_ore_mt"):
            ore = mass["mass"]
            _, low, high = reported_interval(ore)
            yield "mi_ore_mt", ore, proof, {**fields, "raw_value": ore, "raw_unit": "Mt", "unit": "Mt",
                                          "basis": "ORE", "native_precision": (format(low, "f"), format(high, "f"))}


def _partition_inventory(document, panel):
    page, first, rows = panel
    records = {category: _native_contained_row(document, first, page, row, category)
               for row, category in zip(rows, RESOURCE_MASS_CLASSES, strict=True)}
    subtotal = classified_treo_subtotal([reading[0] for reading in records.values()])
    return subtotal, {category: reading[1] for category, reading in records.items()}


def _matches_cutoff(quote, expected):
    cutoff = unique_match(reported_cutoff_values(re.sub(r"\bCOG\b", "cut-off grade", quote)))
    return cutoff if cutoff and tuple(cutoff[key] for key in ("amount", "unit", "analyte")) == tuple(expected) else None


def _read_classified_prospect_table(document, pin, selected_total, selected_cutoff):
    caption = bound_line_anchor(document, pin["caption"])
    page = pin["caption"]["page"]
    header, classes, units = pin["header_lines"]
    total_row = pin["total_row"]
    native = document.locate(page).text.splitlines()
    cutoff = unique_match(reported_cutoff_values(caption["quote"])) if caption else None
    if (not caption or caption["locator"] != f"PDF page {page}, line {pin['caption_line']}"
            or not cutoff or (cutoff["unit"], cutoff["analyte"]) != tuple(selected_cutoff[1:])
            or reported_interval(cutoff["amount"])[0] != reported_interval(selected_cutoff[0])[0]
            or not pin["caption_line"] < header < classes < units < total_row - 1
            or selected_total["page"] != page or selected_total["quote"] != " ".join(native[total_row - 1].split())
            or any(is_numbered_table_caption(line) for line in native[pin["caption_line"]:total_row])
            or [" ".join(native[i - 1].split()) for i in (total_row - 1, total_row + 1)] != ["Indicated", "& Inferred"]):
        raise ValueError("The original prospect table does not establish the selected two-class total")
    category, = (span for span in read_line_spans(document, page, classes) if span.text == "Category")
    lane = {"heading": (header, "Tonnes"), "unit_line": units, "unit": "Mt"}
    total = read_quantity_lane(document, page, {**lane, "row": total_row})
    if not total or selected_total["locator"].split(";", 1)[0] != total[3].locator:
        raise ValueError("The native tonnage total is not the selected estimate witness")
    prospects = []
    for line in range(units + 1, total_row - 1):
        name, label, *_ = read_line_spans(document, page, line)
        value = read_quantity_lane(document, page, {**lane, "row": line})
        if label.text not in ("Indicated", "Inferred") or not column_spans_overlap(category, label) or not value:
            raise ValueError("A prospect row lacks an exclusive class or native tonnage")
        prospects.append({"prospect": name.to_dict(), "category": label.to_dict(), "ore": value[3].to_dict()})
    indicated = unique_match(row for row in prospects if row["category"]["text"] == "Indicated")
    if not indicated or len({row["prospect"]["text"] for row in prospects}) != len(prospects):
        raise ValueError("The selected estimate must contain one unique Indicated prospect")
    precision = verify_printed_group(total[0], [row["ore"]["text"] for row in prospects], ceiling=None)
    return indicated["ore"], {
        "table_caption": caption, "classified_prospect_rows": prospects, "total_ore_precision": precision,
        "native_total": total[3].to_dict(), "native_unit": total[2].to_dict(),
    }


def _ore_fact(column, value, precision, proof, parent, category):
    return column, value, proof, {"raw_value": value, "raw_unit": "Mt", "unit": "Mt", "basis": "ORE",
        "material": "WHOLE_ORE", "category": category, "scope": parent["scope"],
        "statement_id": parent["statement_id"], "statement_date": parent["statement_date"], "native_precision": precision}


def read_single_indicated_prospect(document, pin, selected_total, selected_cutoff):
    """Read an Indicated-only mass when the prospect rows exhaust the selected estimate."""
    ore, details = _read_classified_prospect_table(document, pin, selected_total, selected_cutoff)
    return ore, _ore_precision(ore["text"]), details


def _ore_precision(value):
    _, low, high = reported_interval(value)
    return format(low, "f"), format(high, "f")


def read_reaffirmed_inferred_mass(document, reference, estimate_day, indicated, details):
    """Read the publisher's Inferred mass and corroborate the original class inventory."""
    day = date.fromisoformat(estimate_day)
    month = f"{month_name[day.month]} {day.year}"
    text = " ".join(document.locate(reference["page"]).text.split())
    prefix = reference["citation"].format(month=month)
    match = unique_match(_PROSPECT_RESTATEMENT.finditer(text))
    if not match or text.count(prefix) != 1 or text.index(prefix) + len(prefix) > match.start():
        raise ValueError("Restatement does not identify the original project's dated estimate")
    witness = _anchor(document, reference["page"], text[text.index(prefix):match.end()])
    if (witness["locator"] != reference["locator"]
            or Decimal(match["indicated"].replace(",", "")) != Decimal(indicated["text"].replace(",", ""))):
        raise ValueError("Restatement does not reproduce the original Indicated comparison")
    value = match["inferred"]
    rows = details["classified_prospect_rows"]
    precision = verify_printed_group(value, [row["ore"]["text"] for row in rows
                                            if row["category"]["text"] == "Inferred"], ceiling=None)
    verify_printed_group(details["native_total"]["text"], [indicated["text"], value], ceiling=None)
    return value, precision, witness


def _reaffirmed_prospect_fact(entries, pin, scoped, survey, qualified, cutoff, ore, details, parent, original):
    reference = pin["restatement"]
    document, proof = _edition(survey, scoped, qualified, cutoff, reference, pin["project_id"])
    if proof["published_at"] <= original["published_at"] or proof["sha256"] == original["sha256"]:
        raise ValueError("Restatement must be independently eligible and later than the original")
    timeline = unique_match(item for item in entries.get("mre_date", ())
                            if item["statement_id"] == parent["statement_id"] and item["evidence"]["sha256"] == original["sha256"])
    if not timeline or timeline["raw_value"] != original["published_at"]:
        raise ValueError("The selected estimate lacks its original publication date binding")
    value, precision, witness = read_reaffirmed_inferred_mass(document, reference, original["published_at"], ore, details)
    proof.update(witness, metadata={**proof["metadata"], "original_class_inventory": original, "display_only": True})
    return _ore_fact("inf_ore_mt", value, precision, proof, parent, "INFERRED_ONLY")


def single_indicated_prospect_facts(entries, bindings, project_id, scoped, survey, qualified, cutoff):
    if not cutoff:
        return
    for pin in bindings:
        sha = pin["source_sha256"]
        if pin["project_id"] != project_id or not (edition := scoped.get(sha)):
            continue
        parent = unique_match(item for item in entries.get("mre_scope", ()) if item["scope"] == pin["scope"]
                              and item["category"] == "INDICATED_INFERRED_TOTAL" and item["statement_id"]
                              and item["evidence"].get("sha256") == sha)
        accepted = unique_match(item for item in entries.get("mre_cutoff", ()) if parent
                                and item["statement_id"] == parent["statement_id"] and item["evidence"].get("sha256") == sha)
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        if not parent or not accepted or not temporal or temporal.status != "ELIGIBLE":
            continue
        try:
            document = survey.document(sha)
            if not document:
                continue
            threshold = (accepted["raw_value"], accepted["raw_unit"], accepted["evidence"]["metadata"]["cutoff_analyte"])
            ore, precision, details = read_single_indicated_prospect(document, pin, parent["evidence"], threshold)
        except (DocumentError, IndexError, KeyError, ValueError):
            continue
        proof = source_anchor(edition, page=ore["physical_page"], locator=ore["locator"], quote=ore["text"], rule=_RULE,
                              published_at=temporal.publication_date, temporal_decision_id=temporal.decision_id,
                              selected_cutoff=accepted["evidence"], parent_scope=parent["evidence"],
                              display_only=True, **details, **timing)
        if not entries.get("mi_ore_mt"):
            yield _ore_fact("mi_ore_mt", ore["text"], precision, proof, parent, "INDICATED_ONLY")
        if pin.get("restatement") and not entries.get("inf_ore_mt"):
            try:
                yield _reaffirmed_prospect_fact(entries, pin, scoped, survey, qualified, cutoff, ore, details, parent, proof)
            except (DocumentError, IndexError, KeyError, OSError, ValueError):
                continue


def read_original_classified_ore(document, pin, cutoff, effective_date):
    """Read a class mass within the selected table and its own reporting notes."""
    page, header, row, end = (pin[key] for key in ("page", "header", "row", "notes_end"))
    caption, threshold, dating = (bound_line_anchor(document, pin[key]) for key in ("caption", "cutoff", "effective"))
    lines = document.locate(page).text.splitlines()
    if (not all((caption, threshold, dating)) or any(ref["page"] != page for ref in (caption, threshold, dating))
            or not pin["caption"]["line"] < header < row < min(pin["effective"]["line"], pin["cutoff"]["line"]) <= end
            or any(is_numbered_table_caption(line) for line in lines[pin["caption"]["line"]:end])
            or unique_match(reported_cutoff_values(threshold["quote"])) != cutoff
            or not reported_date_matches(dating["quote"], effective_date, effective=True)):
        raise ValueError("The native class row lacks the exact selected table, cutoff, or effective date")
    category = unique_match(span for span in read_line_spans(document, page, row) if span.text == "Inferred")
    heading = unique_match(span for span in read_line_spans(document, page, header) if span.text == "Resource Category")
    value = read_quantity_lane(document, page, {"heading": (header, "Tonnes (Mt)"), "unit": "Mt", "row": row})
    if not category or not heading or not column_spans_overlap(category, heading) or not value:
        raise ValueError("The raw number is not in the Inferred whole-ore mass lane")
    raw, mass_heading, unit, anchor = value
    return raw, anchor, {"table_caption": caption, "cutoff_note": threshold, "effective_date_note": dating,
                        "ore_heading": mass_heading.to_dict(), "ore_unit": unit.to_dict(), "class_label": category.to_dict()}


def _selected_native_class_context(entries, pin):
    source = pin["source"]["sha256"]
    parent = unique_match(item for item in entries.get("mre_scope", ()) if item["scope"] == pin["scope"]
                          and item["statement_id"] and item["evidence"]["sha256"] == source)
    if not parent:
        raise ValueError("No selected resource statement matches the original table")
    threshold, effective = (unique_match(item for item in entries.get(field, ())
                            if item["statement_id"] == parent["statement_id"] and item["evidence"]["sha256"] == source)
                            for field in ("mre_cutoff", "mre_date"))
    if not threshold or not effective or effective["raw_value"] != effective["statement_date"]:
        raise ValueError("No same-edition cutoff or reported effective date matches the parent statement")
    if parent["evidence"]["locator"] != pin["caption"]["locator"]:
        raise ValueError("The selected statement points at a different table")
    return parent, threshold, effective


def original_classified_ore_facts(entries, bindings, project_id, scoped, survey, qualified, cutoff):
    if not cutoff or entries.get("inf_ore_mt"):
        return
    for pin in bindings:
        if pin["project_id"] != project_id:
            continue
        try:
            parent, threshold, effective = _selected_native_class_context(entries, pin)
            document, proof = _edition(survey, scoped, qualified, cutoff, pin["source"], project_id)
            raw, anchor, details = read_original_classified_ore(document, pin, threshold["evidence"]["metadata"]["cutoff"],
                                                                effective["raw_value"])
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        proof.update(page=pin["page"], quote=" ".join(document.locate(pin["page"], line=pin["row"]).text.split()),
                     locator=anchor.locator, metadata={**proof["metadata"], **details, "display_only": True,
                     "parent_scope": parent["evidence"], "selected_cutoff": threshold["evidence"]})
        yield _ore_fact("inf_ore_mt", raw, None, proof,
                        {**parent, "statement_date": effective["raw_value"]}, "INFERRED_ONLY")


def read_reported_contained_partition(document, profile, parent, selected_cutoff):
    """Use only a caption-linked, whole-ore partition from the selected estimate."""
    caption, panel = _class_panel(document, profile)
    page = caption["page"]
    before = original_resource_quote(document, page, parent["quote"])
    threshold = _matches_cutoff(caption["quote"], selected_cutoff)
    table = re.match(r"Table (\d+): .+\bMineral Resource\b", caption["quote"], re.I)
    if (not before or parent["page"] != page or not table or not threshold
            or not re.search(rf"\bsummari[sz]ed in Table {table[1]}\b", before.text, re.I)):
        raise ValueError("The contained rows do not belong to the selected resource table")
    evidence = _dry_treo_panel(document, profile)
    (value, low, high), rows = _partition_inventory(document, panel)
    return value, (low, high), caption, {
        "class_rows": rows, **evidence, "cutoff": threshold, "display_formula": CLASSIFIED_TREO_SUM,
        "formula_sha256": digest(CLASSIFIED_TREO_SUM), "rounding_interval": [low, high],
    }


def reported_contained_partition_facts(entries, bindings, project_id, scoped, survey, qualified, cutoff):
    if not cutoff or entries.get("mi_treo_kt"):
        return
    for profile in bindings:
        if profile["project_id"] != project_id or not (edition := scoped.get(profile["source_sha256"])):
            continue
        if edition["project_ids"] != [project_id]:
            continue
        try:
            bound = _native_subtotal_scope(entries, profile, edition["sha256"])
            temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
            if not bound or not temporal or temporal.status != "ELIGIBLE" or not (document := survey.document(edition["sha256"])):
                continue
            parent, threshold, selected_cutoff = bound
            value, precision, caption, derivation = read_reported_contained_partition(
                document, profile, parent["evidence"], selected_cutoff,
            )
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        proof = source_anchor(edition, **caption, rule="census-reported-group-lanes-v1", display_only=True,
                              temporal_decision_id=temporal.decision_id, published_at=temporal.publication_date,
                              selected_cutoff=threshold, parent_scope=parent["evidence"], **derivation, **timing)
        yield "mi_treo_kt", value, proof, {
            "unit": "kt", "basis": "TREO", "material": "WHOLE_ORE", "category": "MEASURED_INDICATED_TOTAL",
            "scope": parent["scope"], "statement_date": parent["statement_date"], "statement_id": parent["statement_id"],
            "native_precision": precision, "badges": ["CALCULATED"],
        }


def _restatement_quantities(document, profile, panel):
    page, caption, rows = panel
    tonnage_line, grade_line, scale_line = profile["header_lines"]
    if not caption < tonnage_line < grade_line < scale_line < rows[0]:
        raise ValueError("The restatement lacks an ordered header above the classes")
    ore, grade, scale = (
        unique_match(span for span in read_line_spans(document, page, line) if span.text == label)
        for line, label in zip(profile["header_lines"], profile["headers"], strict=True)
    )
    if (not all((ore, grade, scale)) or not column_spans_overlap(ore, scale)
            or candidate_header_unit(scale.text) != "Mt" or candidate_header_role(ore.text, "Mt") != ("ore_mt", None)
            or candidate_header_role(grade.text, "%") != ("grade", "TREO")):
        raise ValueError("The restatement does not bind million tonnes and TREO percent")
    records = {}
    for category, row in zip(RESOURCE_MASS_CLASSES, rows, strict=True):
        label, *values = read_line_spans(document, page, row)
        ore_cell = unique_match(cell for cell in values if column_spans_overlap(cell, ore) and column_spans_overlap(cell, scale))
        grade_cell = unique_match(cell for cell in values if column_spans_overlap(cell, grade))
        if label.text.casefold() != category.casefold() or not ore_cell or not grade_cell or ore_cell == grade_cell:
            raise ValueError("The restated row classification or quantities are ambiguous")
        records[category] = {"ore_mt": ore_cell.to_dict(), "grade": grade_cell.to_dict()}
    return records, {"ore_header": ore.to_dict(), "ore_unit": scale.to_dict(), "grade_header": grade.to_dict()}


def read_reaffirmed_contained_subtotal(original, document, profile, parent, threshold):
    """Reconcile an explicitly cited original and the selected classified restatement."""
    before, old_panel = _class_panel(original, profile["original"])
    after, new_panel = _class_panel(document, profile["restatement"])
    citation = bound_line_anchor(document, profile["citation"])
    original_cutoff = bound_line_anchor(original, profile["original"]["cutoff_note"])
    cited = _UNCHANGED_ASX.fullmatch(citation["quote"]) if citation else None
    if (not cited or publication_calendar_date(cited["day"]) != profile["original"]["publication_date"]
            or not original_cutoff or not all(_matches_cutoff(anchor["quote"], threshold)
                                             for anchor in (before, after, original_cutoff))
            or not all(profile["subject"].casefold() in anchor["quote"].casefold() for anchor in (before, after))
            or parent["page"] != after["page"]
            or parent["locator"].split(", columns", 1)[0] != f"PDF page {after['page']}, line {new_panel[2][-1]}"
            or parent["quote"] != " ".join(document.locate(after["page"], line=new_panel[2][-1]).text.split())):
        raise ValueError("The selected scope, restatement citation or reported cutoff differs")
    old_basis, new_basis = _dry_treo_panel(original, profile["original"]), _dry_treo_panel(document, profile["restatement"])
    (total_kt, low, high), contents = _partition_inventory(original, old_panel)
    quantities, columns = _restatement_quantities(document, profile["restatement"], new_panel)
    for label, values in quantities.items():
        expected = contents[label]["quantities"]
        if any(span["text"] != expected[key]["value"]["text"] for key, span in values.items()):
            raise ValueError("The classified ore or grade differs between the original and restatement")
    summary = bound_line_anchor(original, profile["original"]["summary"])
    printed = _CONTAINED_SUMMARY.search(summary["quote"]) if summary else None
    if not printed:
        raise ValueError("The original does not explicitly report a measured and indicated TREO mass")
    literal = printed["tonnes"].replace(",", "")
    if not literal.isdecimal() or int(literal) <= 0:
        raise ValueError("The as-reported subtotal is not a positive integer mass")
    amount, lower, upper = (n.scaleb(-3) for n in reported_interval(literal, significant_figures=len(literal.rstrip("0"))))
    if max(lower, Decimal(low)) > min(upper, Decimal(high)) or amount != Decimal(total_kt):
        raise ValueError("The reported subtotal does not reconcile to the partition")
    precision = (format(lower.normalize(), "f"), format(upper.normalize(), "f"))
    return format(amount.normalize(), "f"), precision, printed["tonnes"], after, {
        "original_evidence": {**before, **old_basis, "class_rows": contents, "applied_cutoff": original_cutoff,
                              "reported_subtotal": summary, "partition_rounding_kt": [low, high]},
        "restatement_citation": citation, "restatement_class_rows": quantities, "restatement_columns": columns,
        **new_basis,
    }


def _contained_edition_date(survey, edition, pin, cutoff):
    capture = edition["receipt_sha256"]
    bytes_receipt = survey.cas.read(capture)
    publisher = verify_publisher_edition(
        {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH", "source_sha256": edition["sha256"], "capture_sha256": capture},
        receipt=json.loads(bytes_receipt), edition=edition, timezone=survey.research_timezone, reference_sha=capture,
    )
    date = pin["effective_date"]
    if publisher.public_on != pin["publication_date"] or not reported_date_matches(pin["caption"]["quote"], date, effective=True):
        raise ValueError("Original edition or effective date does not match the verified resource panel")
    return evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, acquired_at=edition["acquired_at"],
        publication_date=publisher.public_on, effective_date=date,
        evidence=(*validate_edition_proofs(survey.cas, edition, survey.research_timezone), publisher),
    )


def reaffirmed_contained_subtotal_facts(entries, bindings, project_id, scoped, survey, cutoff):
    if not cutoff or entries.get("mi_treo_kt"):
        return
    for profile in bindings:
        if profile["project_id"] != project_id:
            continue
        try:
            before, after = (scoped[profile[role]["source_sha256"]] for role in ("original", "restatement"))
            bound = _native_subtotal_scope(entries, profile, after["sha256"])
            if not bound or before["project_ids"] != [project_id] or after["project_ids"] != [project_id]:
                continue
            old_date = _contained_edition_date(survey, before, profile["original"], cutoff)
            new_date = _contained_edition_date(survey, after, profile["restatement"], cutoff)
            parent, cutoff_evidence, threshold = bound
            if old_date.status != "ELIGIBLE" or new_date.status != "ELIGIBLE" or parent["statement_date"] != new_date.effective_date:
                continue
            original, current = survey.document(before["sha256"]), survey.document(after["sha256"])
            if not original or not current:
                continue
            value, precision, raw, caption, evidence = read_reaffirmed_contained_subtotal(
                original, current, profile, parent["evidence"], threshold,
            )
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        original_proof = evidence.pop("original_evidence")
        proof = source_anchor(
            after, **caption, rule=_RULE, display_only=True, published_at=new_date.publication_date,
            temporal_decision_id=new_date.decision_id, temporal_decision=new_date.to_dict(), selected_cutoff=cutoff_evidence,
            parent_scope=parent["evidence"], table_caption=caption["quote"], table_reference=caption,
            original_resource_release=source_anchor(
                before, **original_proof, published_at=old_date.publication_date, temporal_decision_id=old_date.decision_id,
                temporal_decision=old_date.to_dict(), capture_sha256=before["receipt_sha256"],
            ), **evidence,
        )
        yield "mi_treo_kt", value, proof, {
            "raw_value": raw, "raw_unit": "t", "unit": "kt", "basis": "TREO", "material": "WHOLE_ORE",
            "category": "MEASURED_INDICATED_TOTAL", "scope": parent["scope"], "statement_date": parent["statement_date"],
            "statement_id": parent["statement_id"], "native_precision": precision,
        }


def _anchor(document, page, text):
    found = original_resource_quote(document, page, text)
    if not found:
        raise ValueError("Class section source witness is missing or ambiguous")
    return {"page": found.page, "quote": found.text, "locator": found.locator}


def _edition(survey, scoped, qualified, cutoff, pin, project_id):
    edition = scoped[pin["sha256"]]
    if edition["project_ids"] != [project_id] or edition["receipt_sha256"] != pin["capture_sha256"]:
        raise ValueError("Class section edition is not bound to this project")
    temporal, context = resource_group_temporal(edition, survey, qualified, cutoff)
    document = survey.document(edition["sha256"])
    if (document is None or temporal is None or temporal.status != "ELIGIBLE"
            or temporal.publication_date != pin["publication_date"]):
        raise ValueError("Class section edition lacks exact temporal eligibility")
    proof = source_anchor(edition, rule=_RULE, published_at=temporal.publication_date,
                          temporal_decision_id=temporal.decision_id, capture_sha256=edition["receipt_sha256"], **context)
    return document, proof


def _reviewed_cutoff(entries, proof, review):
    required = (review["scope"], review["category"], review["effective_date"])
    parents = [item for item in entries.get("mre_scope", ()) if item["evidence"].get("sha256") == review["source_sha256"]
               and (item["scope"], item["category"], item["statement_date"]) == required and item["statement_id"]]
    parent, = parents
    cutoffs = [item["evidence"] for item in entries.get("mre_cutoff", ()) if item["statement_id"] == parent["statement_id"]
               and item["evidence"].get("sha256") == proof["sha256"]]
    evidence, = cutoffs
    binding = evidence["metadata"]["reported_base_cutoff_evidence"]
    if (binding["scope"] != parent["scope"] or binding["source_sha256"] != proof["sha256"]
            or [binding[key] for key in ("amount", "unit", "analyte")] != review["cutoff"]):
        raise ValueError("Class sections use a different cutoff than the selected estimate")
    return parent, evidence


def _study_rows(document, pin, review, original_date):
    page = pin["page"]
    citation = _anchor(document, page, pin["citation"])
    caption = _anchor(document, page, pin["caption"])
    threshold = _anchor(document, page, pin["threshold"])
    precision = _anchor(document, page, pin["precision"])
    reported, = reported_cutoff_values(threshold["quote"])
    if ([reported["amount"].replace(",", ""), reported["unit"], reported["analyte"]] != review["cutoff"]
            or publication_calendar_date(pin["original_date_text"]) != original_date
            or f"announced on {pin['original_date_text']}" not in citation["quote"]):
        raise ValueError("The study does not cite the original estimate and its headline cutoff")
    lines = document.pages[page - 1].splitlines()
    header, units, end = pin["header_line"], pin["unit_line"], pin["end_line"]
    if (not caption["locator"].endswith(f"line {pin['caption_line']}")
            or not precision["locator"].endswith(f"line {end}")
            or not pin["caption_line"] < header < units < end <= len(lines)
            or any(is_numbered_table_caption(line) for line in lines[pin["caption_line"]:end])):
        raise ValueError("The study class rows cross the original table boundary")
    rows = classified_cutoff_rows(lines[units:end - 1], review, column_count=len(lines[header - 1].split()), first_line=units + 1)
    return rows, {"table_caption": caption, "original_citation": citation, "headline_cutoff": threshold,
                  "precision_witness": precision}, header, units


def _section_lanes(document, page, row, header, units):
    def spans(index):
        return layout_line_spans(document.locate(page, line=index).text, page, index, disjoint=True)

    headings, suffixes, values = (spans(index) for index in (header, units, row["line"]))
    if tuple(span.text for span in values) != tuple(row["tokens"]):
        raise ValueError("The parsed category values must match native column spans")
    if ((headings[0].text, suffixes[0].text) not in {("Cut-", "off"), ("Cut-off", "TREO")}
            or not all(column_spans_overlap(values[0], span) for span in (headings[0], suffixes[0]))):
        raise ValueError("Class section cutoff is outside the native cutoff lane")
    reading = {}
    for index, labels in enumerate((("Million", "Tonnes"), ("TREO", "ppm")), start=1):
        heading, unit, value = headings[index], suffixes[index], values[index]
        if ((heading.text, unit.text) != labels or not column_spans_overlap(value, heading)
                or not column_spans_overlap(value, unit)):
            raise ValueError("Class section number lacks a matching native quantity header and unit")
        reading[index] = {"header": heading.to_dict(), "unit_anchor": unit.to_dict(), "value_anchor": value.to_dict()}
    return reading


def _verified_sections(pin, project_id, entries, scoped, survey, qualified, cutoff):
    primary, primary_proof = _edition(survey, scoped, qualified, cutoff, pin["original"], project_id)
    study, study_proof = _edition(survey, scoped, qualified, cutoff, pin["study"], project_id)
    review = REVIEWS[primary.source_sha256]
    if review["project_id"] != project_id or review["source_capture_sha256"] != pin["original"]["capture_sha256"]:
        raise ValueError("Source is outside the reviewed resource classification")
    parent, selected_cutoff = _reviewed_cutoff(entries, primary_proof, review)
    original = read_original(primary, review)
    study_rows, study_context, header, units = _study_rows(study, pin["study"], review, primary_proof["published_at"])
    corroborating = {row["category"]: row for row in study_rows}
    for row in original["rows"]:
        other = corroborating[row["category"]]
        first = _section_lanes(primary, original["physical_page"], row, original["header"]["line"], original["units"]["line"])
        second = _section_lanes(study, pin["study"]["page"], other, header, units)
        if any(Decimal(row["tokens"][i].replace(",", "")) != Decimal(other["tokens"][i].replace(",", "")) for i in first):
            raise ValueError("The original and restatement disagree about the reported class quantities")
        tag, classification = _FIELDS[row["category"]]
        for index, (suffix, unit, basis) in enumerate(_MEASURES, start=1):
            locus = first[index]["value_anchor"]
            _, low, high = reported_interval(locus["text"], significant_figures=original["significant_figures"])
            proof = {**primary_proof, "page": original["physical_page"], "locator": locus["locator"], "quote": row["quote"],
                     "metadata": {**primary_proof["metadata"], **first[index], "display_only": True,
                                  "publisher_significant_figures": original["significant_figures"],
                                  "class_heading": row["category_heading"], "parent_scope": parent["evidence"],
                                  "dry_basis_witness": review["dry_basis_witness"],
                                  "selected_cutoff": selected_cutoff,
                                  "restatement": {**study_proof, **study_context, **second[index], "quote": other["quote"],
                                                  "page": pin["study"]["page"],
                                                  "locator": second[index]["value_anchor"]["locator"]}}}
            yield f"{tag}_{suffix}", locus["text"], proof, {
                "raw_value": locus["text"], "raw_unit": unit, "unit": unit, "basis": basis, "material": "WHOLE_ORE",
                "category": classification, "scope": parent["scope"], "statement_date": parent["statement_date"],
                "statement_id": parent["statement_id"], "native_precision": (format(low, "f"), format(high, "f")),
            }


def class_section_resource_facts(entries, spec, project_id, scoped, survey, qualified, cutoff):
    if not cutoff:
        return
    for pin in spec:
        if pin["project_id"] != project_id:
            continue
        try:
            # Verify the complete set before exposing any individual value.
            facts = tuple(_verified_sections(pin, project_id, entries, scoped, survey, qualified, cutoff))
        except (DocumentError, IndexError, KeyError, OSError, ValueError):
            continue
        yield from (fact for fact in facts if not entries.get(fact[0]))
