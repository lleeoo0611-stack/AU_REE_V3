"""Recover explicitly classified original composition when layout text has no bound row."""

from collections import defaultdict
from importlib.metadata import PackageNotFoundError, version
import re

from .census_display_evidence import source_anchor
from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import bind_statement_qualifiers
from .resource_statement_text import original_resource_quote, registered_resource_scope
from .resource_table_binding import original_line_span
from .table_geometry import open_table_geometry

_AGGREGATE = re.compile(r"(?:all|total)\s+inferred", re.I)
_ROW = re.compile(r"^\s*" + _AGGREGATE.pattern + r"\s{2,}\d", re.I | re.M)
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SPECIES = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(KNOWN_OXIDE_SPECIES))) + r")(?!\w)", re.I)
_CUTOFF_HEADER = re.compile(r"\bcut[ -]?off\d*\b", re.I)
_CUTOFF_BASIS = re.compile(r"\bTREO\d*\s*[-−–]\s*CeO2\b", re.I)
RULE = "census-oxide-aggregate-coordinate-v1"


def oxide_geometry_runtime():
    try:
        return version("PyMuPDF")
    except PackageNotFoundError:
        return None


def _candidate_pages(document):
    for page, text in enumerate(document.pages, 1):
        if _ROW.search(text) and len(set(_SPECIES.findall(text.translate(_SUBSCRIPTS)))) >= 4:
            yield page


def _row_group(rows):
    """Keep one whole-scope Inferred aggregate per printed caption."""
    matches = defaultdict(list)
    for row in rows:
        if (row.table_kind == "MINERAL_RESOURCE" and row.caption and row.caption_bbox
                and row.row_label and _AGGREGATE.fullmatch(row.row_label)):
            matches[row.caption_bbox].append(row)
    for group in matches.values():
        if len(group) == 1:
            yield group[0]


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
            "category": "INFERRED_ONLY", "scope": scope.text, "statement_date": estimate.get("date", ""),
            "statement_id": statement, "native_precision": (format(low, "f"), format(high, "f")),
            "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
        }


def coordinate_oxide_facts(project, edition, survey, temporal, needed):
    """Match both native engines and preserve the printed aggregate class and positions."""
    document = survey.document(edition["sha256"])
    if not document or not needed or not oxide_geometry_runtime():
        return
    if not (pages := tuple(_candidate_pages(document))):
        return
    try:
        with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as geometry:
            for page in pages:
                for row in _row_group(geometry.page(page)):
                    yield from _reading(project, edition, survey, temporal, document, row, needed)
    except DocumentError:
        return
