"""Recover explicitly classified original composition when layout text has no bound row."""

from collections import defaultdict
from importlib.metadata import PackageNotFoundError, version
from itertools import pairwise
from types import SimpleNamespace
import re

from .census_display_evidence import display_temporal, source_anchor
from .census_resource_quantity_lanes import bound_line_anchor, read_line_spans, read_panel_cells, read_quantity_lane
from .development import reported_calendar_date
from .documents import DocumentError
from .issuer_status import index_scope_aliases
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_attribute_geometry import heavy_mineral_oxide_facts, transposed_oxide_facts
from .resource_statement_qualifiers import (
    bind_statement_qualifiers, reported_cutoff_values, resource_effective_by_cutoff, reviewed_resource_effective_date,
)
from .resource_statement_text import original_resource_quote, registered_resource_scope, reported_date_matches
from .resource_table_binding import (
    candidate_header_role, candidate_header_unit, is_numbered_table_caption, layout_line_spans,
    column_spans_overlap, linked_panel_denominator, original_line_span,
)
from .resource_treo_proportions import linked_treo_proportions
from .table_geometry import join_positioned_text, open_table_geometry, same_word_lane

_AGGREGATE = re.compile(r"(?:all\s+inferred|totals?(?:\s+inferred)?)", re.I)
_ROW = re.compile(r"^\s*" + _AGGREGATE.pattern + r"\s{2,}\d", re.I | re.M)
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SPECIES = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(KNOWN_OXIDE_SPECIES))) + r")(?!\w)", re.I)
_CUTOFF_HEADER = re.compile(r"\bcut[ -]?off\d*\b", re.I)
_CUTOFF_BASIS = re.compile(r"\bTREO\d*\s*[-−–]\s*CeO2\b", re.I)
RULE = "census-oxide-aggregate-coordinate-v1"
_AREA_SCOPE = re.compile(r"(?P<area>area [\dA-Z]+) resource scope", re.I)
_OXIDE_PANEL = re.compile(r"Rare Earth Oxides?\s*\(\d{1,2}\)", re.I)
_THM_NOTE = re.compile(r"\breported as a percentage of in[- ]situ (?:THM|total heavy minerals?)\b", re.I)
_JOINED_RESOURCE = re.compile(r"(?<=\d)(?=mineral resources?\b)", re.I)
_PANEL_ROW = re.compile(r"(?:Measured|Indicated|Inferred|Totals?)(?:\s*\(\d{1,2}\))?", re.I)
_CLASSES = {"measured", "indicated", "inferred"}

_INFERRED_HEADING = re.compile(r"^Table\s+\d+(?:[.-]\d+)*\s*:\s*(?P<scope>.+?)\s+Mineral Resource Estimate\s*\(Inferred\)\s*$", re.I)
_INLINE_OXIDE_PANEL = re.compile(r"Rare Earth Oxides?", re.I)
_TVHM_NOTE = re.compile(rf"\bcut[ -]?off\s+of\s+(?P<amount>{NUMBER})\s*%\s+TVHM\b", re.I)
_SCREENED_CAPTION = re.compile(r"\bInferred Mineral Resources?(?: Estimate)? of (?:Rare Earth Oxides?|REO)\b", re.I)
_SCREENED_BASIS = re.compile(
    rf"\b(?:REE|rare earth|REO) content reported in this resource only reflects the "
    rf"(?P<fraction>[-−]\s*{NUMBER}\s*[μµųu]m) size fraction\b", re.I,
)
_SCREENED_SUBTITLE = re.compile(r"Rare Earth Oxide Resources?", re.I)
_FOOTER_COMBINED = re.compile(r"\b(?:Indicated and Inferred|Inferred and Indicated)\s+TREO Mineral Resources?\b", re.I)
_FOOTER_TREO = re.compile(r"^\*\s*TREO\s*=", re.I)
_BASKET_CAPTION = re.compile(r"^\s*Table\s+\d+(?:[.-]\d+)*\s*[.:]\s*Mineral Resource[-– ]Based Basket Price\s*$", re.I)
_BASKET_ESTIMATE = re.compile(r"^Table\s+\d+(?:[.-]\d+)*\s*[.:]\s*(?P<name>.+?)\s+Mineral Resource Estimate\b", re.I)
_BASKET_HEADER = re.compile(r"^\s*Element\s{2,}Price US\$/kg\s{2,}% of TREO\s{2,}Basket Price US\$/kg\s{2,}% of Basket Price\s*$", re.I)
_BASKET_ROW = re.compile(
    rf"^\s*(?P<species>{_SPECIES.pattern})\s{{2,}}(?:{NUMBER}|[-–])\s{{2,}}(?P<share>{NUMBER})%"
    rf"\s{{2,}}(?:{NUMBER}|[-–])\s{{2,}}{NUMBER}%\s*$", re.I,
)
_END_BASKET = re.compile(r"^\s*Total Basket Price(?:\s+US\$/kg)?\b", re.I)
_NDPR_PAIR = r"(?:Nd2O3\s*\+\s*Pr6O11|Pr6O11\s*\+\s*Nd2O3)"
_NDPR_HEADER = re.compile(rf"(?P<prefix>%\s+)?(?P<name>{_NDPR_PAIR}|NdPr(?: enrichment)?)(?:\s+(?P<suffix>%))?", re.I)
_NDPR_DEFINITION = re.compile(rf"^NdPr\s*=\s*{_NDPR_PAIR}\.?$", re.I)
_NDPR_SHARE_NOTE = re.compile(
    r"\bNdPr enrichment[”\"]?\s+is the proportion of TREO comprising\s+"
    r"(?:neodymium oxide\s+)?Nd2O3\s+and\s+(?:praseodymium oxide\s+)?Pr6O11\b", re.I,
)



def oxide_geometry_runtime():
    try:
        return version("PyMuPDF")
    except PackageNotFoundError:
        return None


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


def archived_resource_oxide_cells(project, scoped, survey, eligible, profile):
    """Show direct old project totals separately from the selected research statement."""
    if profile.get("schema") != "census-archived-oxide-panels-v1":
        return
    cells = project["cells"]
    current = max((item["statement_date"][:7] for item in cells["mre_date"]["entries"]), default="")
    for pin in profile["panels"]:
        if (pin["project_id"] != project["project_id"] or not project["name"].casefold().startswith(pin["subject"].casefold() + " ")
                or not (edition := scoped.get(pin["source_sha256"]))):
            continue
        temporal = display_temporal(eligible, edition)
        if not temporal or temporal.status != "ELIGIBLE" or not (document := survey.document(edition["sha256"])):
            continue
        try:
            decoded = _archived_panel(document, pin)
        except (DocumentError, IndexError, ValueError):
            continue
        if not decoded:
            continue
        day, cutoff, row, witnesses = decoded
        if not day or not day[:7] < current or day > temporal.cutoff or (temporal.publication_date and day != temporal.publication_date):
            continue
        panel = pin["composition"]
        page, line = panel["anchor"]["page"], panel["row"]
        quote = " ".join(document.locate(page, line=line).text.split())
        statement = digest([edition["sha256"], day, pin["resource"]["anchor"], cutoff])
        for species in pin["species"]:
            field = f"el_{species.lower()}"
            if not cells.get(field) or cells[field]["status"] == "PRESENT":
                continue
            native = row[species]
            value, locator = native["literal"], native["value"]["locator"]
            _, low, high = reported_interval(value)
            proof = source_anchor(edition, page=page, quote=quote, locator=locator, published_at=day,
                                  rule="census-archived-oxide-panels-v1", display_only=True, cutoff=cutoff,
                                  temporal_decision_id=temporal.decision_id, original_lane=native,
                                  current_estimate_month=current, **witnesses)
            yield field, value, proof, {"unit": "ppm", "raw_unit": "ppm", "basis": species, "category": "TOTAL",
                                       "statement_date": day[:7], "statement_id": statement, "scope": panel["anchor"]["quote"],
                                       "material": "WHOLE_ORE_DRY", "native_precision": (format(low, "f"), format(high, "f")),
                                       "context": {"historical_estimate_month": day[:7]}}


def archived_oxide_export_label(item):
    value = " ".join(filter(None, (item["value"], item["unit"])))
    month = item.get("context", {}).get("historical_estimate_month")
    return f"{value} · historical MRE {month}" if month else value


def _candidate_pages(document):
    for page, text in enumerate(document.pages, 1):
        if _ROW.search(text) and len(set(_SPECIES.findall(text.translate(_SUBSCRIPTS)))) >= 4:
            yield page


def _row_group(rows):
    """Keep one aggregate per original caption and printed classification."""
    matches = defaultdict(list)
    for row in rows:
        if (row.table_kind == "MINERAL_RESOURCE" and row.caption and row.caption_bbox
                and row.row_label and _AGGREGATE.fullmatch(row.row_label)):
            matches[row.caption_bbox, row.category].append(row)
    for group in matches.values():
        # Two grids may report complementary species under one caption.
        # Repeated species under that caption could be unlabelled subgroups.
        species = [{cell.chemical_basis for cell in row.cells if cell.chemical_basis
                    and cell.unit == "ppm" and cell.role} & KNOWN_OXIDE_SPECIES for row in group]
        if len(group) == 1 or all(species) and len(set.union(*species)) == sum(map(len, species)):
            yield from group


def _table_context(document, project, row, survey):
    page = row.physical_page
    original = original_resource_quote(document, page, row.text)
    printed_caption = original_resource_quote(document, page, row.caption)
    if not original or not printed_caption or re.search(r"\blines\b", printed_caption.locator + original.locator):
        return None
    lines = document.locate(page).text.splitlines()
    caption_line = int(printed_caption.locator.split(", line")[1].split()[-1])
    row_line = int(original.locator.split(", line")[1].split()[-1])
    if caption_line >= row_line:
        return None
    caption = (original_line_span(lines, caption_line, page),)
    scope = registered_resource_scope({"caption_anchors": [caption[0].to_dict()]}, project)
    if not scope:
        return None
    roles = bind_statement_qualifiers(document, caption, physical_page=page, row_line=row_line,
                                     row_text=lines[row_line - 1], reviewed=survey.date_candidates(document.source_sha256))["roles"]
    if any(roles[key]["status"] == "CONFLICT" for key in ("CUTOFF", "MATERIAL_BASIS", "ESTIMATE_EFFECTIVE_DATE")):
        return None
    return original, scope, roles, caption_line, row_line


def _measurements(row, needed):
    for cell in row.cells:
        species = cell.chemical_basis or ""
        field = "el_" + species.lower()
        if (field in needed and cell.role == species.lower() + "_ppm" and cell.unit == "ppm"
                and cell.unit_bbox and cell.unit_text and cell.header_bbox and re.fullmatch(NUMBER, cell.text)):
            yield field, cell, species


def _printed_cutoff(row):
    """Preserve a unique cutoff whose analyte and value occupy the same printed lane."""
    candidates = []
    for cell in row.cells:
        header = cell.header or ""
        if (cell.unit == "ppm" and cell.unit_bbox and cell.header_bbox and re.fullmatch(NUMBER, cell.text)
                and _CUTOFF_HEADER.search(header) and _CUTOFF_BASIS.search(header)):
            candidates.append({
                "kind": "GRADE", "amount": cell.text, "unit": cell.unit, "analyte": "TREO-CeO2", "operator": "",
                "header": header, "header_bbox": cell.header_bbox, "unit_bbox": cell.unit_bbox, "locator": cell.locator,
            })
    return candidates[0] if len(candidates) == 1 else None


def _reading(project, edition, survey, temporal, document, row, needed):
    if not (context := _table_context(document, project, row, survey)):
        return
    original, scope, roles, caption_line, row_line = context
    estimate = roles["ESTIMATE_EFFECTIVE_DATE"].get("value") or {}
    material = roles["MATERIAL_BASIS"].get("value")
    cutoff = roles["CUTOFF"].get("value") or _printed_cutoff(row)
    statement = digest([edition["sha256"], row.physical_page, caption_line, row_line])
    for field, cell, species in _measurements(row, needed):
        _, low, high = reported_interval(cell.text)
        proof = source_anchor(edition, page=row.physical_page, quote=original.text, locator=cell.locator,
                              published_at=temporal.publication_date or "", material=material, cutoff=cutoff,
                              roles=roles, rule=RULE, temporal_decision_id=temporal.decision_id,
                              scope_locator=scope.locator, row_locator=original.locator,
                              header=cell.header, header_bbox=cell.header_bbox,
                              unit_label=cell.unit_text, unit_bbox=cell.unit_bbox)
        yield field, cell.text, proof, {
            "raw_value": cell.text, "raw_unit": cell.unit, "unit": cell.unit, "basis": species,
            "category": "INFERRED_ONLY" if row.row_label.lower().endswith("inferred") else "TOTAL",
            "scope": scope.text, "statement_date": estimate.get("date", ""),
            "statement_id": statement, "native_precision": (format(low, "f"), format(high, "f")),
            "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
        }


def _basket_scope(project, lines, table_index, page):
    anchors = [original_line_span(lines, i, page) for i, line in enumerate(lines[:table_index], 1)
               if is_numbered_table_caption(line)]
    if not anchors or not (scope := registered_resource_scope({"caption_anchors": [anchors[-1].to_dict()]}, project)):
        return None
    front = " ".join(" ".join(line.split()) for line in lines[max(0, table_index - 5):table_index])
    statement = _BASKET_ESTIMATE.match(scope.text)
    link = statement and re.search(rf"\bcontent at {re.escape(statement['name'])}\b.{{1,260}}\bfor the Project as shown below", front, re.I)
    if not link:
        return None
    return scope, link[0]


def _basket_shares(document, page, lines, start, header):
    following = (page + 1, document.pages[page].splitlines()) if page < len(document.pages) else None
    blocks = [(page, lines, start, header)]
    if following:
        physical, remaining = following
        headers = [n for n, line in enumerate(remaining[:8]) if _BASKET_HEADER.fullmatch(line)]
        if len(headers) == 1:
            blocks.append((physical, remaining, headers[0] + 1, remaining[headers[0]]))
    found = {}
    for physical, rows, first, printed_header in blocks:
        heading = original_resource_quote(document, physical, " ".join(printed_header.split()))
        for raw in rows[first:]:
            if _END_BASKET.search(raw):
                return found
            if heading and (match := _BASKET_ROW.fullmatch(raw)):
                field = "el_" + match["species"].lower()
                quote = original_resource_quote(document, physical, " ".join(raw.split()))
                if field in found or quote is None:
                    return {}
                found[field] = match["species"], match["share"], quote, heading
    return {}


def basket_oxide_facts(project, edition, temporal, document, needed):
    """Show an expressly reported oxide share of TREO from a scoped resource composition table."""
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        for index, caption in enumerate(lines):
            if not _BASKET_CAPTION.fullmatch(caption) or not (binding := _basket_scope(project, lines, index, page)):
                continue
            scope, link = binding
            heading_index = index + 1
            if heading_index >= len(lines) or not _BASKET_HEADER.fullmatch(header := lines[heading_index]):
                continue
            caption_quote = original_resource_quote(document, page, " ".join(caption.split()))
            scope_quote = original_resource_quote(document, page, link)
            if caption_quote is None or scope_quote is None:
                continue
            statement = digest([edition["sha256"], page, scope.locator, caption_quote.locator, "% of TREO"])
            cutoffs = reported_cutoff_values(scope.text)
            cutoff = cutoffs[0] if len(cutoffs) == 1 else None
            for field, (species, value, row, header_witness) in _basket_shares(document, page, lines, heading_index + 1, header).items():
                point, low, high = reported_interval(value)
                if field not in needed or not 0 <= point <= 100:
                    continue
                proof = source_anchor(edition, page=row.page, quote=row.text, locator=row.locator,
                    published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                    rule="census-original-resource-treo-share-v1", unit_label="% of TREO", material="REPORTED_TREO", cutoff=cutoff,
                    estimate_anchor={"page":scope.page,"quote":scope.text,"locator":scope.locator},
                    header_anchor={"page":header_witness.page,"quote":header_witness.text,"locator":header_witness.locator},
                    interpretation_anchor={"page":scope_quote.page,"quote":scope_quote.text,"locator":scope_quote.locator},
                    table_anchor={"page":caption_quote.page,"quote":caption_quote.text,"locator":caption_quote.locator})
                yield field, value, proof, {"raw_value": value, "raw_unit": "%", "unit": "% of TREO", "basis": species,
                    "category": "TOTAL_UNSPECIFIED", "scope": scope.text, "statement_id": statement, "material": "REPORTED_TREO",
                    "native_precision": (format(low, "f"), format(high, "f"))}


def _ndpr_total_panel(document, page, parent, project):
    original = original_resource_quote(document, page, parent["quote"])
    if not original or not (location := re.search(r"\blines? (\d+)", original.locator)):
        return None
    anchor_row = int(location[1])
    lines = document.locate(page).text.splitlines()
    captions = [i for i, line in enumerate(lines, 1) if is_numbered_table_caption(line)]
    start = max((i for i in captions if i <= anchor_row), default=0)
    if not start:
        return None
    caption = original_line_span(lines, start, page)
    if not registered_resource_scope({"caption_anchors": [caption.to_dict()]}, project):
        return None
    end = next((i for i in captions if i > start), len(lines) + 1)
    cells = {i: layout_line_spans(lines[i - 1], page, i, disjoint=True) for i in range(start + 1, end)}
    total = [spans for spans in cells.values() if len(spans) >= 3 and spans[0].text.casefold() == "total"]
    if len(total) != 1 or anchor_row not in {start, total[0][0].line}:
        return None
    return caption, lines, cells, total[0]


def _ndpr_lane(cells, row):
    headings = [(span, match) for spans in cells.values() if spans and spans[0].line < row[0].line
                for span in spans if (match := _NDPR_HEADER.fullmatch(span.text.translate(_SUBSCRIPTS)))]
    if len(headings) != 1:
        return None
    heading, match = headings[0]
    values = [span for span in row[1:] if column_spans_overlap(span, heading)]
    if len(values) != 1 or not re.fullmatch(NUMBER, values[0].text):
        return None
    if any(span != heading and column_spans_overlap(span, values[0]) for span in cells[heading.line]):
        return None
    following = cells.get(heading.line + 1, ())
    adjoining = [span for span in following if column_spans_overlap(span, heading)]
    if match["prefix"] or match["suffix"]:
        if any(re.search(r"\b(?:TREO|ppm)\b", span.text, re.I) for span in adjoining):
            return None
        return heading, heading, "%", values[0], match["name"]
    if len(adjoining) == 1 and adjoining[0].text.casefold() in {"(%)", "(ppm)", "%", "ppm"}:
        return heading, adjoining[0], adjoining[0].text.strip("()").casefold(), values[0], match["name"]
    return None


def _ndpr_oxide_role(document, page, lines, row_line, stop, name, unit):
    if re.fullmatch(_NDPR_PAIR, name, re.I):
        return "AS_REPORTED_NDPR_GRADE", unit, None
    tail = [line.strip() for line in lines[row_line:stop] if line.strip()]
    if name.casefold() == "ndpr enrichment" and unit == "%":
        native_tail = " ".join(" ".join(tail).split())
        if match := _NDPR_SHARE_NOTE.search(native_tail.translate(_SUBSCRIPTS)):
            quote = original_resource_quote(document, page, native_tail[match.start():match.end()])
            if quote:
                return "AS_REPORTED_NDPR_TREO_SHARE", "% of TREO", quote
        return None
    if name.casefold() != "ndpr":
        return None
    definitions = [line for line in tail if _NDPR_DEFINITION.fullmatch(line.translate(_SUBSCRIPTS))]
    if len(definitions) == 1 and (quote := original_resource_quote(document, page, definitions[0])):
        return "AS_REPORTED_NDPR_GRADE", unit, quote
    return None


def reported_ndpr_total(entries, project, scoped, survey, eligibility):
    """Reproject the measured NdPr attribute of the already scoped native total."""
    parents = entries.get("mre_scope", ())
    if entries.get("ndpr") or len(parents) != 1:
        return
    parent, = parents
    anchor = parent.get("evidence", {})
    edition = scoped.get(anchor.get("sha256"))
    temporal = display_temporal(eligibility, edition) if edition else None
    if not (temporal and temporal.status == "ELIGIBLE" and temporal.source_sha256 == edition["sha256"]):
        return
    document = survey.document(edition["sha256"])
    page = anchor.get("page")
    if document is None or not (panel := _ndpr_total_panel(document, page, anchor, project)):
        return
    caption, lines, cells, row = panel
    if not (lane := _ndpr_lane(cells, row)):
        return
    heading, unit_anchor, unit, value, name = lane
    role = _ndpr_oxide_role(document, page, lines, value.line, max(cells), name, unit)
    point, low, high = reported_interval(value.text)
    if not role or not 0 <= point <= (100 if unit == "%" else 1_000_000):
        return
    quantity_role, display_unit, definition = role
    estimate_date = reviewed_resource_effective_date(caption.text)
    if estimate_date and not resource_effective_by_cutoff(estimate_date, temporal.cutoff):
        return
    day = temporal.publication_date or anchor.get("published_at") or ""
    timestamp = temporal.decision_id
    checked = edition.get("display_announcement_temporal_decision", {})
    if (checked.get("status"), checked.get("source_sha256"), checked.get("cutoff")) == (
        "ELIGIBLE", edition["sha256"], temporal.cutoff,
    ):
        day, timestamp = checked["publication_date"], checked["decision_id"]
    proof = source_anchor(
        edition, page=page, quote=" ".join(lines[value.line - 1].split()), locator=value.locator,
        published_at=day, temporal_decision_id=timestamp, rule="census-original-ndpr-total-v1",
        caption=caption.to_dict(), header=heading.to_dict(), unit_anchor=unit_anchor.to_dict(),
        role=quantity_role, display_only=True, parent_scope=anchor,
        chemical_definition={"page": definition.page, "quote": definition.text, "locator": definition.locator}
        if definition else heading.to_dict(),
    )
    yield "ndpr", value.text, proof, {
        "raw_value": value.text, "raw_unit": unit, "unit": display_unit, "basis": "Nd2O3+Pr6O11",
        "category": parent["category"] or "TOTAL", "scope": parent["scope"],
        "statement_date": parent["statement_date"] or (estimate_date or {}).get("date", ""),
        "statement_id": parent["statement_id"] or digest([edition["sha256"], page, caption.line, value.line]),
        "material": "原報 TREO 內的氧化物比例" if display_unit == "% of TREO" else "原報資源表品位",
        "native_precision": (format(low, "f"), format(high, "f")),
    }


def coordinate_oxide_facts(project, edition, survey, temporal, needed):
    """Match both native engines and preserve the printed aggregate class and positions."""
    document = survey.document(edition["sha256"])
    if not document or not needed:
        return
    yield from basket_oxide_facts(project, edition, temporal, document, needed)
    yield from linked_treo_proportions(project, edition, temporal, document, needed)
    yield from transposed_oxide_facts(project, edition, survey, temporal, document, needed)
    yield from heavy_mineral_oxide_facts(project, edition, temporal, document, needed)
    yield from _inline_inferred_oxides(project, edition, temporal, document, needed)
    yield from _grouped_oxide_facts(project, edition, survey, temporal, document, needed)
    if not oxide_geometry_runtime():
        return
    yield from _screened_fraction_oxides(project, edition, survey, temporal, document, needed)
    yield from _trailing_caption_oxides(project, edition, survey, temporal, document, needed)
    if not (pages := tuple(_candidate_pages(document))):
        return
    try:
        with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as geometry:
            for page in pages:
                for row in _row_group(geometry.page(page)):
                    yield from _reading(project, edition, survey, temporal, document, row, needed)
    except DocumentError:
        return


def _screened_source_basis(document):
    witnesses = []
    for page, text in enumerate(document.pages, 1):
        joined = " ".join(text.split())
        for match in _SCREENED_BASIS.finditer(joined):
            if original := original_resource_quote(document, page, match[0]):
                # Preserve the publisher's typography in the quote independently
                # of the normalized size-fraction label used for comparison.
                fraction = re.search(NUMBER, match["fraction"])[0]
                witnesses.append((f"−{fraction} µm", original))
    return witnesses[0] if len(witnesses) == 1 else None


def _screened_tables(document, project):
    for page, text in enumerate(document.pages, 1):
        for n, line in enumerate(lines := tuple(text.splitlines()), 1):
            if not (is_numbered_table_caption(line) and _SCREENED_CAPTION.search(line)):
                continue
            caption = original_line_span(lines, n, page)
            if not registered_resource_scope({"caption_anchors": [caption.to_dict()]}, project):
                continue
            cutoff = reported_cutoff_values(caption.text)
            if len(cutoff) == 1 and cutoff[0]["analyte"].casefold() == "treo":
                yield caption, cutoff[0]


def _screened_tiers(reader, caption):
    found = []
    page = caption.physical_page
    rows = reader.word_lines(page)
    printed = [" ".join(word.text for word in row) for row in rows]
    for i, text in enumerate(printed[:-3]):
        if text != caption.text or not _SCREENED_SUBTITLE.fullmatch(printed[i + 1]):
            continue
        units, values = rows[i + 2], rows[i + 3]
        if len(units) != len(values) or not all(re.fullmatch(NUMBER, value.text) for value in values):
            continue
        # The panel is a one-row whole-deposit Inferred summary. A second
        # numeric line would make the unlabeled first row ambiguous.
        following = rows[i + 4] if i + 4 < len(rows) else ()
        if len(following) == len(values) and any(re.fullmatch(NUMBER, word.text) for word in following):
            continue
        low = min(word.bbox[3] for word in rows[i + 1])
        high = min(word.bbox[1] for word in units)
        labels = tuple(word for word in reader.vertical_labels(page) if low <= word.bbox[1] < word.bbox[3] <= high)
        if len(labels) == len(units):
            found.append((labels, units, values))
    return found[0] if len(found) == 1 else None


def _native_ppm_oxide_columns(tiers, needed):
    labels, units, values = tiers
    for unit, value in zip(units, values, strict=True):
        if candidate_header_unit(unit.text) != "ppm":
            continue
        headers = [label for label in labels if same_word_lane(label, unit)]
        if len(headers) != 1 or [label for label in labels if same_word_lane(label, value)] != headers:
            continue
        header, = headers
        if (role := candidate_header_role(header.text, "ppm")) and role[1] in KNOWN_OXIDE_SPECIES:
            key = f"el_{role[1].casefold()}"
            if key in needed:
                yield key, role[1], header, unit, value


def _screened_fraction_oxides(project, edition, survey, temporal, document, needed):
    panels = tuple(_screened_tables(document, project))
    if len(panels) != 1 or temporal.status != "ELIGIBLE" or not (basis := _screened_source_basis(document)):
        return
    fraction, note = basis
    material = {"basis": "SCREENED_SIZE_FRACTION", "size_fraction": fraction}
    try:
        with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as reader:
            for caption, cutoff in panels:
                if not (tiers := _screened_tiers(reader, caption)):
                    continue
                page = caption.physical_page
                native = join_positioned_text(tiers[-1])
                row = original_resource_quote(document, page, native.text)
                if row is None:
                    continue
                yield from _screened_facts(edition, temporal, caption, cutoff, note, material, row, tiers, needed)
    except (DocumentError, OSError, ValueError):
        return


def _screened_facts(edition, temporal, caption, cutoff, note, material, row, tiers, needed):
    statement = digest([edition["sha256"], row.page, caption.line, row.locator, material])
    for field, species, header, unit, value in _native_ppm_oxide_columns(tiers, needed):
        _, low, high = reported_interval(value.text)
        proof = source_anchor(edition, page=row.page, quote=row.text, locator=row.locator,
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              first_proven_public_by=temporal.earliest_proven_public_date,
                              cutoff=cutoff, cutoff_anchor=caption.to_dict(), scope_anchor=caption.to_dict(),
                              material=material, denominator_anchor={"physical_page": note.page, "quote": note.text, "locator": note.locator},
                              header=header.text, unit_anchor=unit.text,
                              physical_boxes={kind: part.bbox for kind, part in (("header", header), ("unit", unit), ("value", value))},
                              rule="census-screened-fraction-oxide-columns-v1")
        yield field, value.text, proof, {
            "raw_value": value.text, "raw_unit": "ppm", "unit": "ppm", "basis": species,
            "category": "INFERRED_ONLY", "scope": caption.text, "statement_id": statement,
            "material": f"{material['basis']} · {material['size_fraction']}",
            "native_precision": (format(low, "f"), format(high, "f")),
        }


def _combined_footer_captions(document, project):
    for page, text in enumerate(document.pages, 1):
        lines = tuple(text.splitlines())
        for n, line in enumerate(lines, 1):
            if not (is_numbered_table_caption(line) and _FOOTER_COMBINED.search(" ".join(line.split()))):
                continue
            caption = original_line_span(lines, n, page)
            if registered_resource_scope({"caption_anchors": [caption.to_dict()]}, project):
                yield caption
            elif " — " not in project.name and any(
                re.match(rf"^Table\s+[\w.-]+[:.]?\s+{re.escape(alias)}\s+Project\b", " ".join(line.split()), re.I)
                for alias in index_scope_aliases(project)
            ):
                yield caption


def _footer_cutoff(window):
    labels = [word for row in window[:5] for word in row if word.text.casefold() in {"cut-off", "(treo", "ppm)"}]
    if [word.text.casefold() for word in labels] != ["cut-off", "(treo", "ppm)"]:
        return None
    heading, analyte, unit = labels
    if not all(same_word_lane(heading, word) for word in (analyte, unit)):
        return None
    values = [word for row in window[5:] if len(row) == 1 for word in row
              if same_word_lane(heading, word) and re.fullmatch(NUMBER, word.text)]
    if len(values) != 1:
        return None
    value, = values
    return {"kind": "GRADE", "amount": value.text, "analyte": "TREO", "operator": "", "unit": "ppm"}, (*labels, value)


def _footer_category(window, i, total):
    category = [word for line in window[:4] for word in line if word.text.casefold() == "category"]
    if len(category) != 1:
        return ()
    above = [word for word in window[i - 1] if word.text.casefold() == "indicated" and same_word_lane(category[0], word)]
    below = [word for word in window[i + 1] if word.text.casefold() == "inferred" and same_word_lane(category[0], word)]
    deposit = [word for line in window[:4] for word in line if word.text.casefold() == "deposit"]
    if len(above) == len(below) == len(deposit) == 1 and same_word_lane(deposit[0], total):
        if " ".join(word.text for word in window[i - 1]).casefold() == "indicated +":
            return above[0], below[0]
    return ()


def read_footer_estimate_panel(reader, caption):
    """Read a combined resource table and its cutoff above a footer caption."""
    page = caption.physical_page
    words = reader.word_lines(page)
    flattened = [" ".join(word.text for word in line) for line in words]
    caption_text = " ".join(caption.text.split())
    if flattened.count(caption_text) != 1:
        return None
    end = flattened.index(caption_text)
    parent = max((i for i in range(end) if is_numbered_table_caption(flattened[i])), default=-1)
    window = words[max(end - 24, parent + 1):end]
    starts = [i for i, line in enumerate(window) if " ".join(word.text for word in line).casefold() == "cut-off"]
    if len(starts) != 1:
        return None
    window = window[starts[0]:]
    if len(window) < 8 or not (cutoff := _footer_cutoff(window)):
        return None
    header, units = window[1], window[3]
    labels = [word.text.casefold() for word in header]
    if labels[:2] != ["tonnes", "treo*"] or len(labels) != len(units):
        return None
    rows = [(i, row) for i, row in enumerate(window[5:-1], 5) if row[0].text.casefold() == "total"]
    if len(rows) != 1:
        return None
    (i, row), = rows
    values = row[1:]
    classification = _footer_category(window, i, row[0])
    if not classification or len(values) != len(labels) or any(not re.fullmatch(NUMBER, v.text) for v in values):
        return None
    if i + 2 >= len(window) or not _FOOTER_TREO.match(" ".join(word.text for word in window[i + 2])):
        return None
    return (header, units, values), row, cutoff, classification


def _trailing_caption_oxides(project, edition, survey, temporal, document, needed):
    captions = tuple(_combined_footer_captions(document, project))
    if not captions or temporal.status != "ELIGIBLE":
        return
    try:
        with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as reader:
            for caption in captions:
                if panel := read_footer_estimate_panel(reader, caption):
                    yield from _combined_footer_facts(edition, temporal, document, caption, panel, needed)
    except (DocumentError, OSError, ValueError):
        return


def _combined_footer_facts(edition, temporal, document, caption, panel, needed):
    tiers, printed_row, (cutoff, cutoff_words), classes = panel
    page = caption.physical_page
    row = original_resource_quote(document, page, join_positioned_text(printed_row).text)
    if not row:
        return
    statement = digest([edition["sha256"], page, caption.line, row.locator, cutoff])
    for field, species, header, unit, value in _native_ppm_oxide_columns(tiers, needed):
        _, low, high = reported_interval(value.text)
        proof = source_anchor(edition, page=page, quote=row.text, locator=row.locator,
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              cutoff=cutoff, material=None, table_caption=caption.to_dict(), header=header.text, unit_anchor=unit.text,
                              printed_cutoff=[{"text": w.text, "bbox": w.bbox} for w in cutoff_words],
                              printed_classes=[{"text": w.text, "bbox": w.bbox} for w in classes],
                              physical_boxes={kind: part.bbox for kind, part in (("header", header), ("unit", unit), ("value", value))},
                              rule="census-original-footer-caption-oxides-v1")
        yield field, value.text, proof, {
            "raw_value": value.text, "raw_unit": "ppm", "unit": "ppm", "basis": species,
            "category": "TOTAL", "scope": caption.text, "statement_id": statement,
            "material": "材料未另註 · 資源表原報", "native_precision": (format(low, "f"), format(high, "f")),
        }


def _scope_relation(document, parent, area):
    # The same publisher edition must print the owner project and the area
    # together in a table row. A generic "Area 1" heading alone is ambiguous.
    parent = re.escape(parent)
    area = re.escape(area)
    pattern = re.compile(rf"^\s*(?:{area}\s{{2,}}{parent}|{parent}\s{{2,}}{area})(?=\s{{2,}}|$)", re.I)
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        heading = None
        for line, raw in enumerate(lines, 1):
            if is_numbered_table_caption(raw):
                heading = line
            if heading and line - heading < 25 and pattern.search(raw):
                yield (original_line_span(lines, heading, page), original_line_span(lines, line, page))


def _wrapped_treo_lane(lines, page, panel, line, unit):
    """Match a wrapped trailing aggregate on the same physical rail."""
    numerals = [part.text for row in range(panel + 1, line + 1)
                for part in layout_line_spans(lines[row - 1], page, row, disjoint=True)
                if max(part.start_column, unit.start_column) - min(part.end_column, unit.end_column) <= 2]
    return bool(re.fullmatch(r"TREO\s*\+\s*Y2O3", " ".join(numerals), re.I))


def _panel_lanes(lines, page, panel, stop, *, wrapped_aggregate=False):
    for line in range(panel + 1, min(panel + 7, stop)):
        spans = layout_line_spans(lines[line - 1], page, line, disjoint=True)
        lanes = tuple((index, span, species[0]) for index, span in enumerate(spans)
                      if _SPECIES.fullmatch(label := span.text.replace(" ", "")) and (species := candidate_header_role(label, "%")))
        if len(lanes) < 4:
            continue
        tier = spans[lanes[0][0]:]
        for unit_row in range(line + 1, min(line + 5, stop)):
            units = layout_line_spans(lines[unit_row - 1], page, unit_row, disjoint=True)
            rails = tier
            if wrapped_aggregate and len(units) == len(tier) + 1 and _wrapped_treo_lane(lines, page, panel, line, units[-1]):
                rails = (*tier, units[-1])
            if len(units) == len(rails) and all(candidate_header_unit(unit.text) == "%" for unit in units):
                return unit_row, rails, units, lanes, lanes[0][0]
    return None


def _panel_total(lines, page, start, stop, area, count):
    names, found, total = set(), False, None
    for line in range(start + 1, min(start + 10, stop)):
        spans = list(layout_line_spans(lines[line - 1], page, line, disjoint=True))
        if not spans:
            continue
        if spans[0].text.casefold() == area.casefold():
            found = True
            spans.pop(0)
        if not spans or not _PANEL_ROW.fullmatch(spans[0].text) or len(spans) != count + 1:
            break
        label = spans[0].text.split("(")[0].strip().casefold()
        if label in _CLASSES and label not in names:
            names.add(label)
        elif label in {"total", "totals"}:
            total = line, spans[1:]
            break
        else:
            return None
    return total if found and names else None


def _panel_cells(page, lines, panel, stop, area):
    layout = _panel_lanes(lines, page, panel, stop)
    if layout is None:
        return None
    start, rails, _, _, _ = layout
    reading = _panel_total(lines, page, start, stop, area, len(rails))
    if reading is None:
        return None
    row, values = reading
    note = linked_panel_denominator(lines[:stop - 1], page, panel, start, row)
    if not note or note[0].line != panel or not _THM_NOTE.search(note[1].text):
        return None
    cells = _bound_panel_values(layout, values)
    return (row, note, cells) if cells else None


def _bound_panel_values(layout, values, *, inline_percent=False):
    _, rails, units, lanes, offset = layout
    for position, (header, unit, value) in enumerate(zip(rails, units, values, strict=True)):
        close = [i for i, rail in enumerate(rails)
                 if max(rail.start_column, value.start_column) - min(rail.end_column, value.end_column) <= 3]
        token = value.text.removesuffix("%") if inline_percent else value.text
        if close != [position] or abs(unit.end_column - value.end_column) > 4 or not re.fullmatch(NUMBER, token):
            return None
    return [(role, header, units[index - offset], values[index - offset])
                       for index, header, role in lanes]


def _grouped_oxide_facts(project, edition, survey, temporal, document, needed):
    parent, _, suffix = project.name.partition(" — ")
    target = _AREA_SCOPE.fullmatch(suffix)
    if target is None or not (relations := tuple(_scope_relation(document, parent, target["area"]))):
        return
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        tables = [i for i, line in enumerate(lines, 1) if is_numbered_table_caption(line)]
        for first, stop in pairwise((*tables, len(lines) + 1)):
            raw = original_line_span(lines, first, page)
            caption = {**raw.to_dict(), "text": _JOINED_RESOURCE.sub(" ", raw.text)}
            if not registered_resource_scope({"caption_anchors": [caption]}, project):
                continue
            panels = [i for i in range(first + 1, stop) if _OXIDE_PANEL.fullmatch(lines[i - 1].strip())]
            if len(panels) != 1:
                continue
            case = _panel_cells(page, lines, panels[0], stop, target["area"])
            if case:
                yield from _grouped_values(edition, temporal, document, raw, relations, case, needed, survey)


def _grouped_values(edition, temporal, document, caption, relations, case, needed, survey):
    row, note, cells = case
    page = caption.physical_page
    raw = document.locate(page, line=row).text.strip()
    try:
        roles = bind_statement_qualifiers(document, (caption,), physical_page=page, row_line=row,
                                         row_text=raw, reviewed=survey.date_candidates(edition["sha256"]))["roles"]
    except DocumentError:
        return
    if any(roles[key]["status"] == "CONFLICT" for key in ("CUTOFF", "MATERIAL_BASIS", "ESTIMATE_EFFECTIVE_DATE")):
        return
    if (stated := roles["MATERIAL_BASIS"]["value"]) and stated["basis"] != "HEAVY_MINERAL":
        return
    cutoff = roles["CUTOFF"]["value"]
    estimate = roles["ESTIMATE_EFFECTIVE_DATE"]["value"] or {}
    relation = next((pair for pair in relations if estimate.get("date")
                     and reported_date_matches(pair[0].text, estimate["date"], effective=True)), None)
    if not relation:
        return
    statement = digest([edition["sha256"], page, caption.line, row])
    for role, header, unit, value in cells:
        field = "el_" + role.removesuffix("_ppm")
        if field not in needed:
            continue
        _, lower, upper = reported_interval(value.text)
        material = {"basis": "HEAVY_MINERAL", "denominator": "IN_SITU_THM"}
        proof = source_anchor(
            edition, page=page, quote=" ".join(raw.split()), locator=value.locator,
            published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
            rule="census-grouped-oxide-denominator-v1", material=material, cutoff=cutoff, roles=roles,
            header=header.to_dict(), unit_anchor=unit.to_dict(), panel=[part.to_dict() for part in note],
            scope_anchor=caption.to_dict(), project_area_relation=[part.to_dict() for part in relation],
        )
        yield field, value.text, proof, {
            "raw_value": value.text, "raw_unit": "%", "unit": "%", "basis": header.text,
            "category": "TOTAL", "scope": caption.text, "statement_id": statement,
            "statement_date": estimate.get("date", ""),
            "material": "HEAVY_MINERAL · in situ THM", "native_precision": (format(lower, "f"), format(upper, "f")),
        }


def _inline_panel_note(lines, page, stop, scope):
    note = re.compile(rf"\bthe {re.escape(scope)} mineral resource\b.*\boxide percentages? based on THM percentages?\b", re.I)
    if stop > len(lines) or not re.match(rf"^Table\s+\d+\s*:\s*{re.escape(scope)}\b", lines[stop - 1].strip(), re.I):
        return None
    end = next((number for number in range(stop + 1, len(lines) + 1)
                if is_numbered_table_caption(lines[number - 1])), len(lines) + 1)
    text = [(number, lines[number - 1].strip()) for number in range(stop + 1, end)]
    notes = [number for number, raw in text if note.search(raw)]
    thresholds = [(number, found) for number, raw in text if (found := _TVHM_NOTE.search(raw))]
    if len(notes) != 1 or len(thresholds) != 1:
        return None
    (cutoff_line, value), = thresholds
    return original_line_span(lines, notes[0], page), original_line_span(lines, cutoff_line, page), {
        "kind": "GRADE", "amount": value["amount"], "unit": "%", "analyte": "TVHM", "operator": "",
    }, {"basis": "HEAVY_MINERAL", "denominator": "THM"}


def _inline_inferred_row(lines, page, start, stop, scope, count):
    matches = []
    for number in range(start + 1, min(start + 11, stop)):
        spans = layout_line_spans(lines[number - 1], page, number, disjoint=True)
        if (len(spans) == count + 2 and spans[0].text.casefold() == scope.casefold()
                and spans[1].text.casefold() == "inferred"):
            matches.append((number, spans[2:]))
    return matches[0] if len(matches) == 1 else None


_PERCENT_COMPANION = re.compile(
    r"\bIn-Situ TREO Grade is calculated by THM Grade\b.{0,80}\bmultiplied by TREO Grade\b", re.I,
)


def _local_panel_notes(lines, page, start, stop):
    headers = [number for number in range(start, stop) if lines[number - 1].lstrip().startswith("Notes:")]
    if len(headers) != 1:
        return None
    note_start, = headers
    notes = [(number, lines[number - 1]) for number in range(note_start + 1, stop)]
    material_witness = [number for number, text in notes if _PERCENT_COMPANION.search(text)]
    threshold_witness = [(number, value) for number, text in notes for value in reported_cutoff_values(text)
                         if (value.get("analyte") or "").upper() == "THM"]
    if len(material_witness) != 1 or len(threshold_witness) != 1:
        return None
    (number, cutoff), = threshold_witness
    # The companion formula explains the table-level materials. It does not
    # explicitly label the denominator of each original oxide percentage.
    return (original_line_span(lines, material_witness[0], page), original_line_span(lines, number, page), cutoff, None)


def _centered_project_row(lines, page, panel, start, stop, scope, count):
    headers = [span for number in range(panel + 1, start)
               for span in layout_line_spans(lines[number - 1], page, number, disjoint=True)
               if span.text.casefold() == "project"]
    if len(headers) != 1:
        return None
    header, = headers
    matches = []
    for number in range(start + 1, min(start + 8, stop - 2)):
        row, stub, total = (layout_line_spans(lines[index - 1], page, index, disjoint=True)
                            for index in (number, number + 1, number + 2))
        if (len(row) != count + 1 or len(total) != count + 1 or len(stub) != 1
                or row[0].text.casefold() != "inferred" or stub[0].text.casefold() != scope.casefold()
                or not _PANEL_ROW.fullmatch(total[0].text) or not total[0].text.casefold().startswith("total")
                or not column_spans_overlap(header, stub[0])):
            continue
        if all(left.text == right.text and column_spans_overlap(left, right)
               for left, right in zip(row[1:], total[1:], strict=True)):
            matches.append((number, row[1:]))
    return matches[0] if len(matches) == 1 else None


def _inline_scoped_panels(document, project):
    name, _, variant = project.name.partition(" — ")
    if variant.casefold().endswith("scope"):
        return
    parent = SimpleNamespace(name=name)
    aliases = {alias.casefold() for alias in index_scope_aliases(parent) if len(alias) > 4}
    for page, text in enumerate(document.pages, 1):
        if not _INLINE_OXIDE_PANEL.search(text):
            continue
        lines = text.splitlines()
        tables = [i for i, line in enumerate(lines, 1) if is_numbered_table_caption(line)]
        for first, stop in pairwise((*tables, len(lines) + 1)):
            heading = original_line_span(lines, first, page)
            named = _INFERRED_HEADING.fullmatch(" ".join(heading.text.split()))
            if not named:
                continue
            scope = re.sub(r"\s+Project$", "", named["scope"], flags=re.I)
            if (scope.casefold() not in aliases
                    and not registered_resource_scope({"caption_anchors": [heading.to_dict()]}, parent)):
                continue
            panels = [i for i in range(first + 1, stop) if _INLINE_OXIDE_PANEL.fullmatch(lines[i - 1].strip())]
            if len(panels) != 1:
                continue
            panel, = panels
            notes = _inline_panel_note(lines, page, stop, scope) or _local_panel_notes(lines, page, panel, stop)
            if notes:
                yield heading, scope, lines, panel, stop, notes


def _inline_inferred_oxides(project, edition, temporal, document, needed):
    for caption, scope, lines, panel, stop, notes in _inline_scoped_panels(document, project):
        page = caption.physical_page
        if not (layout := _panel_lanes(lines, page, panel, stop, wrapped_aggregate=True)):
            continue
        start, rails, _, _, _ = layout
        if notes[3] is None:
            reading = _centered_project_row(lines, page, panel, start, stop, scope, len(rails))
        else:
            reading = _inline_inferred_row(lines, page, start, stop, scope, len(rails))
        if not reading:
            continue
        line, values = reading
        if cells := _bound_panel_values(layout, values, inline_percent=True):
            row = original_line_span(lines, line, page)
            stub = original_line_span(lines, line + 1, page) if notes[3] is None else None
            yield from _inline_oxide_facts(edition, temporal, caption, row, notes, cells, needed, stub)


def _inline_oxide_facts(edition, temporal, caption, row, notes, cells, needed, stub):
    basis_note, cutoff_note, cutoff, material = notes
    statement = digest([edition["sha256"], row.physical_page, caption.line, row.line])
    display_material = "HEAVY_MINERAL · THM" if material else "材料未另註 · 資源表原報"
    basis_role = "denominator_anchor" if material else "material_context_anchor"
    scope_witness = {"project_stub_anchor": stub.to_dict()} if stub else {}
    for role, header, unit, value in cells:
        field = "el_" + role.removesuffix("_ppm")
        if field not in needed:
            continue
        token = value.text.removesuffix("%")
        _, low, high = reported_interval(token)
        proof = source_anchor(edition, page=row.physical_page, quote=" ".join(row.text.split()), locator=value.locator,
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              rule="census-inferred-oxide-panel-v1", material=material, cutoff=cutoff,
                              header=header.to_dict(), unit_anchor=unit.to_dict(), value_anchor=value.to_dict(),
                              scope_anchor=caption.to_dict(), cutoff_anchor=cutoff_note.to_dict(),
                              **{basis_role: basis_note.to_dict()}, **scope_witness)
        yield field, token, proof, {
            "raw_value": token, "raw_unit": "%", "unit": "%", "basis": header.text.replace(" ", ""),
            "category": "INFERRED_ONLY", "scope": caption.text, "statement_id": statement, "statement_date": "",
            "material": display_material, "native_precision": (format(low, "f"), format(high, "f")),
        }
