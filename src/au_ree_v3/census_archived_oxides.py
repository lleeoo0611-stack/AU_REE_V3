"""Read historical oxide estimates isolated from the selected Census resource."""

from decimal import Decimal
import re
from subprocess import SubprocessError

from .census_display_evidence import display_temporal, source_anchor
from .census_public_disclosures import exact_dated_asx_pdf
from .census_raster_resources import read_embedded_resource_cells, verify_resource_raster_precision
from .census_resource_quantity_lanes import (
    bound_line_anchor, grade_weight_envelope, read_line_spans, read_panel_cells, read_quantity_lane,
    unique_match, verify_printed_group,
)
from .contracts.temporal import evaluate_temporal
from .development import reported_calendar_date
from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_table_binding import is_numbered_table_caption

_DRY_RESOURCE = re.compile(
    rf"JORC Code 2012, is estimated to be (?P<ore>{NUMBER}) million dry metric tonnes at "
    rf"(?P<grade>{NUMBER}) ppm Total Rare Earth Oxide plus Scandium Oxide \(TREO \+ Sc2O3\)"
)
_NDPR_DEFINITION = re.compile(r"\b(?:Nd2O3, Pr6O11|Pr6O11, Nd2O3) \(NdPr\)")


def _archived_panel_measurements(document, panel, species):
    header, units = panel["tiers"]
    mass = read_quantity_lane(document, panel["anchor"]["page"], {
        "heading": (header, panel["tonnage"]), "unit_line": units, "unit": "t", "row": panel["row"],
    })
    if not mass:
        raise ValueError("Historical composition requires an exact total dry tonnage lane")
    literal, heading, unit, value = mass
    row = read_panel_cells(document, panel, panel["row_label"], panel["row"],
                           [(panel["grade"], "ppm"), *((oxide, "ppm") for oxide in species)])
    return {**row, panel["tonnage"]: {"literal": literal, "header": heading.to_dict(),
                                     "unit": unit.to_dict(), "value": value.to_dict()}}


def _archived_panel(document, pin):
    publication, scope, jorc, basis = (bound_line_anchor(document, pin[key])
                                       for key in ("publication", "release_scope", "classification", "material"))
    if not all((publication, scope, jorc, basis)):
        return None
    day = reported_calendar_date(publication["quote"])
    resource, composition = pin["resource"], pin["composition"]
    subject = pin["subject"]
    month = publication["quote"].partition(" ")[2]
    caption = re.compile(rf"^Table\s+\d+(?:[.-]\d+)*:\s*{re.escape(subject)}\s+{re.escape(month)}\s+MRE\b", re.I)
    if not day or subject.casefold() not in scope["quote"].casefold() or not all(
        caption.match(panel["anchor"]["quote"]) for panel in (resource, composition)
    ):
        return None
    cutoffs = reported_cutoff_values(resource["anchor"]["quote"])
    if len(cutoffs) != 1 or cutoffs != reported_cutoff_values(composition["anchor"]["quote"]):
        return None
    minerals = tuple(pin["species"])
    if not minerals or set(minerals) - KNOWN_OXIDE_SPECIES or len(set(minerals)) != len(minerals):
        return None
    base = _archived_panel_measurements(document, resource, ())
    row = _archived_panel_measurements(document, composition, minerals)
    if any(base[resource[key]]["literal"].replace(",", "") != row[composition[key]]["literal"].replace(",", "")
           for key in ("tonnage", "grade")):
        return None
    page = composition["anchor"]["page"]
    if tuple(part.text.casefold() for part in read_line_spans(document, page, composition["row"])[:2]) != ("total", "total"):
        return None
    return day, cutoffs[0], row, {"release_scope": scope, "classification_witness": jorc, "dry_material_witness": basis,
                                 "publication_witness": publication, "whole_project_total": base}


def _appendix_original(pin, survey, cutoff):
    edition, witness = exact_dated_asx_pdf(survey.cas, {
        **pin["appendix"], "source_sha256": pin["source_sha256"],
    }, survey.research_timezone)
    temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                                 acquired_at=edition["acquired_at"], publication_date=witness.public_on, evidence=(witness,))
    return edition, temporal, survey.cache.pdf(survey.cas.read(edition["sha256"]), edition["sha256"])


def _parent_header_at(document, page, witness):
    locator = re.fullmatch(rf"PDF page {page}, line (\d+)", witness["locator"])
    if locator and witness["page"] == page:
        return unique_match(span for span in read_line_spans(document, page, int(locator[1])) if span.text == witness["quote"])
    return None


def _appendix_leaf_headers(document, panel):
    page = panel["anchor"]["page"]
    header = panel["tiers"][0]
    headings = read_line_spans(document, page, header)
    ree, competing = (_parent_header_at(document, page, panel[k]) for k in ("parent", "competing_parent"))
    split = unique_match(i for i in range(1, len(headings) - 1)
                         if (headings[i - 1].text, headings[i].text, headings[i + 1].text) ==
                         (panel["adjacent_lane"], panel["tonnage"], panel["grade"]))
    if (split is None or not ree or not competing
            or not panel["anchor_end"] < min(ree.line, competing.line) <= max(ree.line, competing.line) < header):
        return (), {}
    start, end = headings[split].start_column, headings[-1].end_column
    if not (competing.end_column < start <= ree.start_column <= ree.end_column <= end):
        return (), {}
    return headings[split:], {"parent_header": ree.to_dict(), "competing_header": competing.to_dict()}


def _appendix_subtotal_rows(document, panel, columns, required):
    page = panel["anchor"]["page"]
    units, end = panel["tiers"][1], panel["row"]
    seen = [n for n in range(units + 1, end + 1) if len(read_line_spans(document, page, n)) >= len(columns)]
    if seen != panel["label_rows"]:
        raise ValueError("The historical subtotal has unexpected numeric rows")
    start = columns[0].start_column
    components = []
    bound_panel = {**panel, "heading_locators": {col.text: col.locator for col in columns}}
    for n in seen[:-1]:
        row = read_line_spans(document, page, n)
        if n in panel["components"]:
            components.append(read_panel_cells(document, bound_panel, "Inferred", n, required))
        elif not all(span.text in {"-", "–", "—"} for span in row if span.start_column >= start):
            raise ValueError("A competing row has quantities in the historical REE columns")
    if len(components) != 2:
        raise ValueError("The historical aggregate requires its two printed Inferred contributions")
    return read_panel_cells(document, bound_panel, panel["row_label"], end, required), components


def _verify_appendix_partition(total, recognized, tonnage):
    masses = [component[tonnage]["literal"] for component in recognized]
    verify_printed_group(total[tonnage]["literal"], masses, ceiling=None)
    for name, row in total.items():
        if name == tonnage:
            continue
        low, high = grade_weight_envelope(masses, [component[name]["literal"] for component in recognized])
        _, left, right = reported_interval(row["literal"])
        if max(low, left) > min(high, right):
            raise ValueError("The historical printed grade is inconsistent with the original class rows")


def _appended_panel(document, pin):
    panel, appendix = pin["composition"], pin["appendix"]
    specs = {k: pin[k] for k in ("publication", "release_scope", "classification", "material")}
    specs.update({k: appendix[k] for k in ("cover", "release_identifier", "code")})
    specs["reported_cutoff"] = panel["cutoff"]
    evidence = {k: bound_line_anchor(document, spec) for k, spec in specs.items()}
    if not all(evidence.values()):
        return None
    day = reported_calendar_date(evidence["publication"]["quote"].lstrip("0"))
    subject = pin["subject"]
    if not day or not re.fullmatch(rf"Table\s+\d+:\s+{re.escape(subject)} Project {day[:4]} JORC MRE Update",
                                   panel["anchor"]["quote"], re.I):
        return None
    if not all(subject.casefold() in evidence[k]["quote"].casefold() for k in ("release_scope", "cover")):
        return None
    cutoffs = reported_cutoff_values(evidence["reported_cutoff"]["quote"])
    page = panel["anchor"]["page"]
    end = int(panel["cutoff"]["locator"].rsplit(" ", 1)[1])
    lines = document.locate(page).text.splitlines()
    if len(cutoffs) != 1 or panel["cutoff"]["page"] != page or not panel["row"] < end <= len(lines):
        return None
    if any(is_numbered_table_caption(line) for line in lines[panel["row"]:end]):
        return None
    columns, headings = _appendix_leaf_headers(document, panel)
    species = {re.sub(r"\s+", "", part.text): part.text for part in columns[2:]}
    if not set(pin["species"]) <= species.keys() or not set(pin["species"]) <= KNOWN_OXIDE_SPECIES:
        return None
    required = ((panel["tonnage"], panel["mass_unit"]), (panel["grade"], "ppm"),
                *((species[m], "ppm") for m in pin["species"]))
    total, parts = _appendix_subtotal_rows(document, panel, columns, required)
    _verify_appendix_partition(total, parts, panel["tonnage"])
    return day, cutoffs[0], {m: total[species[m]] for m in pin["species"]}, {
        **evidence, **headings, "whole_project_total": total, "inferred_components": parts,
    }


def _historical_group_statement(original, pin, publication_day):
    anchors = {key: bound_line_anchor(original, spec) for key, spec in pin["original_anchors"].items()}
    if not all(anchors.values()):
        raise ValueError("The original resource statement lacks its published context")
    printed_date = anchors["publication"]["quote"]
    month, year = printed_date.split()[1:]
    caption = anchors["resource_caption"]["quote"]
    cutoffs = reported_cutoff_values(caption)
    total = _DRY_RESOURCE.search(anchors["dry_basis"]["quote"])
    if (reported_calendar_date(printed_date) != publication_day or not total
            or f'{pin["subject"]} {month} {year} MRE' not in caption
            or not anchors["total_row"]["quote"].startswith("TOTAL ")
            or Decimal(anchors["total_row"]["quote"].split()[1].replace(",", "")) != Decimal(total["ore"]) * 1_000_000
            or len(cutoffs) != 1 or (cutoffs[0]["unit"], cutoffs[0]["analyte"]) != ("ppm", "TREO + Sc2O3")
            or not _NDPR_DEFINITION.search(anchors["oxide_definition"]["quote"])):
        raise ValueError("Resource edition, cutoff, dry material, or oxide group disagrees")
    return anchors, total, cutoffs[0], month, year


def _one_image_lane(positions, names, axis):
    boxes = [positions[key]["box_image_pixels"] for key in names]
    return max(box[axis] for box in boxes) < min(box[axis + 2] for box in boxes)


def _verified_historical_group_cells(raster, total, threshold, month, year):
    text = {key: item["text"] for key, item in raster.items()}
    expected = {"edition_month": f"MEC {month[:3]}", "edition_year": year, "cutoff_label": "CUTOFF",
                "cutoff_unit": "ppm", "cutoff_value": threshold["amount"],
                "mass_label": "Tonnage", "mass_unit": "Mt", "group_label": "NdPr", "group_unit": "ppm"}
    if any(text[key] != value for key, value in expected.items()):
        raise ValueError("The comparative table does not identify the exact estimate and grade lane")
    for column in ("cutoff", "mass", "group"):
        if not _one_image_lane(raster, (f"{column}_label", f"{column}_unit",
                                        "mass" if column == "mass" else f"{column}_value"), 0):
            raise ValueError("A comparative value or unit falls outside its header lane")
    if not _one_image_lane(raster, ("edition_year", "cutoff_value", "mass", "combined_grade",
                                    "contained", "group_value"), 1) or not _one_image_lane(raster, ("edition_month", "edition_year"), 0):
        raise ValueError("Comparative quantities do not share the named estimate row")
    _, mass_lo, mass_hi = reported_interval(text["mass"])
    if not (mass_lo <= Decimal(total["ore"]) <= mass_hi and Decimal(text["combined_grade"]) == Decimal(total["grade"])):
        raise ValueError("The comparative row does not match the original resource quantities")
    verify_resource_raster_precision(text["mass"], text["combined_grade"], text["contained"])
    value = text["group_value"]
    _, low, high = reported_interval(value)
    if not 0 < low <= high <= Decimal(total["grade"]):
        raise ValueError("The printed group grade exceeds its reported resource grade")
    return value, (format(low, "f"), format(high, "f"))


def _archived_group_result(pin, survey, cutoff, current):
    edition, latest, later_pdf = _appendix_original({**pin, "appendix": pin["comparison"]}, survey, cutoff)
    original_pin = {"source_sha256": pin["original"]["source_sha256"], "appendix": pin["original"]}
    first_edition, first, original_pdf = _appendix_original(original_pin, survey, cutoff)
    day, published = first.publication_date, latest.publication_date
    if (first.status != "ELIGIBLE" or latest.status != "ELIGIBLE" or not day or not published
            or not day[:7] < current or not day < published <= latest.cutoff):
        return
    anchors, total, threshold, month, year = _historical_group_statement(original_pdf, pin, day)
    report_scope = bound_line_anchor(later_pdf, pin["comparison_scope"])
    if not report_scope or pin["subject"] not in report_scope["quote"]:
        return
    panel = pin["raster"]
    cells = read_embedded_resource_cells(survey.cas.read(edition["sha256"]), panel)
    value, precision = _verified_historical_group_cells(cells, total, threshold, month, year)
    x0, y0, x1, y1 = cells["group_value"]["box_image_pixels"]
    locator = f'PDF page {panel["page"]}, embedded image pixels {x0}:{y0}:{x1}:{y1}'
    proof = source_anchor(edition, page=panel["page"], quote=f'{cells["group_label"]["text"]} {cells["group_unit"]["text"]} | '
                          f'{cells["edition_month"]["text"]} {year} | {value}', locator=locator, published_at=published,
                          rule="census-archived-reported-group-v1", display_only=True, cutoff=threshold,
                          temporal_decision_id=latest.decision_id, capture_sha256=edition["receipt_sha256"],
                          original_release=source_anchor(first_edition, published_at=day, anchors=anchors,
                                                         temporal_decision_id=first.decision_id,
                                                         capture_sha256=first_edition["receipt_sha256"]),
                          comparison_scope=report_scope, original_raster_cells=cells, current_estimate_month=current)
    statement = digest([first_edition["sha256"], day, anchors["resource_caption"], threshold])
    return "ndpr", value, proof, {"unit": "ppm", "raw_unit": "ppm", "basis": "Nd2O3 + Pr6O11", "category": "TOTAL",
                                  "statement_date": day[:7], "statement_id": statement, "scope": anchors["resource_caption"]["quote"],
                                  "material": "WHOLE_ORE_DRY", "native_precision": precision,
                                  "context": {"historical_estimate_month": day[:7]}}


def archived_resource_oxide_cells(project, scoped, survey, eligible, inputs, *, cutoff=None):
    """Show direct old project totals separately from the selected research statement."""
    profile = inputs.get("census_archived_oxide_panels_v1", {})
    if profile.get("schema") != "census-archived-oxide-panels-v1":
        return
    cells = project["cells"]
    current = max((item["statement_date"][:7] for item in cells["mre_date"]["entries"]), default="")
    if cutoff and cells.get("ndpr", {}).get("status") not in {None, "PRESENT"}:
        for pin in profile.get("reported_groups", ()):
            if pin["project_id"] != project["project_id"] or not project["name"].startswith(pin["subject"] + " "):
                continue
            try:
                result = _archived_group_result(pin, survey, cutoff, current)
            except (DocumentError, ImportError, IndexError, OSError, SubprocessError, ValueError):
                continue
            if result:
                yield result
    for pin in profile["panels"]:
        if pin["project_id"] != project["project_id"] or not project["name"].casefold().startswith(pin["subject"].casefold() + " "):
            continue
        appended = "appendix" in pin
        try:
            if appended and cutoff:
                edition, temporal, document = _appendix_original(pin, survey, cutoff)
            elif not appended and (edition := scoped.get(pin["source_sha256"])):
                temporal, document = display_temporal(eligible, edition), survey.document(edition["sha256"])
            else:
                continue
            if not temporal or temporal.status != "ELIGIBLE" or not document:
                continue
            decoded = _appended_panel(document, pin) if appended else _archived_panel(document, pin)
        except (DocumentError, IndexError, OSError, ValueError):
            continue
        if not decoded:
            continue
        day, threshold, row, witnesses = decoded
        published = temporal.publication_date or day
        if not (day and day[:7] < current and day <= published <= temporal.cutoff) or (not appended and day != published):
            continue
        if appended:
            witnesses["appendix_publication"] = {"published_at": published, "historical_release_day": day,
                                                   "capture_sha256": edition["receipt_sha256"]}
        panel = pin["composition"]
        page, line = panel["anchor"]["page"], panel["row"]
        quote = " ".join(document.locate(page, line=line).text.split())
        statement = digest([edition["sha256"], day, pin.get("resource", panel)["anchor"], threshold])
        for species in pin["species"]:
            field = f"el_{species.lower()}"
            if not cells.get(field) or cells[field]["status"] == "PRESENT":
                continue
            native = row[species]
            value, locator = native["literal"], native["value"]["locator"]
            _, low, high = reported_interval(value)
            proof = source_anchor(edition, page=page, quote=quote, locator=locator, published_at=published,
                                  rule="census-archived-oxide-panels-v1", display_only=True, cutoff=threshold,
                                  temporal_decision_id=temporal.decision_id, original_lane=native,
                                  current_estimate_month=current, **witnesses)
            yield field, value, proof, {"unit": "ppm", "raw_unit": "ppm", "basis": species, "category": "TOTAL",
                                       "statement_date": day[:7], "statement_id": statement, "scope": panel["anchor"]["quote"],
                                       "material": "WHOLE_ORE_REPORTED" if appended else "WHOLE_ORE_DRY",
                                       "native_precision": (format(low, "f"), format(high, "f")),
                                       "context": {"historical_estimate_month": day[:7]}}


def archived_oxide_export_label(item):
    value = " ".join(filter(None, (item["value"], item["unit"])))
    month = item.get("context", {}).get("historical_estimate_month")
    return f"{value} · historical MRE {month}" if month else value
