"""Read historical oxide estimates isolated from the selected Census resource."""

import re

from .census_display_evidence import display_temporal, source_anchor
from .census_public_disclosures import exact_dated_asx_pdf
from .census_resource_quantity_lanes import (
    bound_line_anchor, grade_weight_envelope, read_line_spans, read_panel_cells, read_quantity_lane,
    unique_match, verify_printed_group,
)
from .contracts.temporal import evaluate_temporal
from .development import reported_calendar_date
from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_table_binding import is_numbered_table_caption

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


def archived_resource_oxide_cells(project, scoped, survey, eligible, inputs, *, cutoff=None):
    """Show direct old project totals separately from the selected research statement."""
    profile = inputs.get("census_archived_oxide_panels_v1", {})
    if profile.get("schema") != "census-archived-oxide-panels-v1":
        return
    cells = project["cells"]
    current = max((item["statement_date"][:7] for item in cells["mre_date"]["entries"]), default="")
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
