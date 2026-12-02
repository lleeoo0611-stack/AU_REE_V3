"""Extract source-bound JORC table and technical evidence from exact local PDFs."""

from collections import Counter
from dataclasses import asdict
import re

from .documents import DocumentCache, DocumentError
from .resource_table_binding import candidate_number_match, layout_line_spans, resource_heading_type
from .table_geometry import open_table_geometry


_CLASSIFICATION = re.compile(r"\b(?:measured|indicated|inferred|proved|proven|probable|total)\b", re.I)
_REE = re.compile(r"\b(?:TREO|NdPr|MREO|HREO|Dy2O3|Tb4O7|Dy₂O₃|Tb₄O₇|rare earth)\b", re.I)
_CLAUSE = {
    "sampling_techniques": r"sampling techniques",
    "drilling_techniques": r"drilling techniques",
    "exploration_by_other_parties": r"exploration done by other parties",
    "geology": r"geology",
    "estimation_and_reporting": r"estimation and reporting of mineral resources",
    "cutoff_parameters": r"cut[\s-]*off parameters",
    "metallurgical_factors": r"metallurgical factors(?: or assumptions)?",
}
_CLAUSE_RE = {key: re.compile(rf"^\s*(?:[•·]\s*)?{pattern}\b", re.I) for key, pattern in _CLAUSE.items()}
_APPENDIX = re.compile(r"^\s*(?:appendix[^\n:]{0,20}:\s*)?(?:JORC(?: code)?[^.\n]{0,65}table\s*1|table\s*1[^.\n]{0,65}JORC)\b", re.I | re.M)
_SECTION = re.compile(
    r"^\s*section\s*([1-4])\s*[:–-]?\s*(sampling techniques and data|reporting of exploration results|"
    r"estimation and reporting of mineral resources|estimation and reporting of ore reserves)\b", re.I | re.M,
)
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_HEADLINE = re.compile(rf"\b({_NUMBER})\s*(Mt|million tonnes)\s*(?:@|at)\s*({_NUMBER})\s*(%|ppm)\s*TREO\b", re.I)
_PERSON = re.compile(r"\b(?:Competent Person(?:\s+is|\s*:)|(?:compiled|prepared) by)\s+"
                     r"((?:(?:Mr|Ms|Mrs|Dr|Prof)\.?\s+)?[A-Z][\w’'-]+(?:\s+[A-Z][\w’'-]+){1,3})")
_TECHNICAL = {
    "recovery": re.compile(rf"(?:recover(?:y|ies|ed)[^.;]{{0,48}}\d+(?:\.\d+)?\s*%|"
                           rf"\d+(?:\.\d+)?\s*%[^.;]{{0,32}}recover(?:y|ies|ed))", re.I),
    "acid_consumption": re.compile(rf"\bacid\s+consumption\b[^.;]{{0,48}}(?:{_NUMBER})"
                                   r"\s*(?:kg\s*/\s*t|kilograms per tonne)", re.I),
    "process": re.compile(r"\b(?:beneficiation|calcination|MREC|mixed rare earth carbonate|flowsheet)\b", re.I),
}
_HM_ASSEMBLAGE = re.compile(r"\b(?:mineral )?assemblage (?:in|of) (?:HM|heavy minerals?)(?:[0-9*†‡]+)?\b", re.I)
_HM_CUTOFF = re.compile(r"\bcut[ -]?off(?: grade)?(?: of| at|:)?\s*(?:\d+(?:\.\d+)?)\s*%\s*(?:HM|heavy minerals?)\b", re.I)
_HM_CAPTION = re.compile(r"^\s*(?:table\s+[\w.-]+[:.)]?\s|[^.!?]{0,85}\bmineral resources?\s+(?:estimate|summary)\s*$)", re.I)
_HM_UNITS = {"Mt", "kt", "t", "%"}
_RESOURCE_CLASS_LABEL = re.compile(r"^(measured|indicated|inferred|sub[ -]?total|total|all)(?:[0-9*†‡]+)?$", re.I)
_COMMENTARY = re.compile(r"^(?:commentary|comment|issuer commentary)$", re.I)


def _clean(text):
    return " ".join((text or "").split())


def _matches_text(text, number):
    for match in _HEADLINE.finditer(text):
        yield {"page": number, "raw": match[0], "tonnage": match[1], "tonnage_unit": match[2],
               "treo_grade": match[3], "grade_unit": match[4]}


def _summaries(pages):
    metrics, people = [], []
    for number, page in enumerate(pages, 1):
        text = _clean(page)
        if number <= 5:
            metrics.extend(_matches_text(text, number))
        if re.search(r"\bcompetent person\b", text, re.I):
            people.extend({"page": number, "name": match[1], "raw": match[0]}
                          for line in page.splitlines() for match in _PERSON.finditer(_clean(line)))
    return metrics, people


def _section_pages(pages):
    """Track an explicitly named JORC appendix and recognized section headings."""
    section = None
    active = False
    for number, page in enumerate(pages, 1):
        heading = _SECTION.search(page)
        if heading:
            section = int(heading[1])
        if heading or _APPENDIX.search(page):
            active = True
        if active:
            yield number, section


def _clause_key(text):
    return next((key for key, pattern in _CLAUSE_RE.items() if pattern.match(text)), None)


def _technical_notes(text):
    return {kind: [match[0] for match in pattern.finditer(text)] for kind, pattern in _TECHNICAL.items()
            if pattern.search(text)}


def _clause_record(key, text, number, section, table, row, locator):
    return {"criterion": key, "commentary": text[:2000], "commentary_truncated": len(text) > 2000,
            "physical_page": number, "section": section,
            "table_index": table, "row_index": row, "locator": locator,
            "technical_mentions": _technical_notes(text) if key == "metallurgical_factors" else {}}


def _table_clauses(page, number, section):
    for ordinal, table in enumerate(page.find_tables(), 1):
        commentary_column = None
        for row_index, raw_cells in enumerate(table.extract(), 1):
            cells = [_clean(cell) for cell in raw_cells]
            if not cells:
                continue
            if cells[0].casefold() in {"criteria", "criterion"}:
                columns = [offset for offset, cell in enumerate(cells) if _COMMENTARY.fullmatch(cell)]
                commentary_column = columns[0] if len(columns) == 1 else None
                continue
            key = _clause_key(cells[0])
            if key and commentary_column is not None and commentary_column < len(cells) and cells[commentary_column]:
                yield _clause_record(key, cells[commentary_column], number, section, ordinal, row_index,
                                     f"PDF page {number}, table {ordinal}, row {row_index}, column {commentary_column + 1}")


def _native_columns(lines):
    header = re.compile(r"criteri(?:a|on)\s+(?:(?P<explanation>JORC Code explanation)\s+)?(?P<commentary>commentary)\b", re.I)
    for index, line in enumerate(lines):
        if match := header.search(line):
            end_mid = match.end("explanation") if match["explanation"] else match.start("commentary") - 4
            anchors = Counter()
            for row in lines[index + 1:]:
                cells = list(re.finditer(r"\S(?:.*?\S)?(?=\s{3,}|$)", row))
                if len(cells) == 3 and match.start() < cells[1].start() <= end_mid < cells[2].start() <= match.end():
                    anchors[(cells[1].start(), cells[2].start())] += 1
            if anchors:
                return (index, *anchors.most_common(1)[0][0])
    return None


def _native_criterion(lines, index, middle):
    current = lines[index][:middle].strip()
    if not current:
        return None
    following = lines[index + 1:index + 3]
    return _clause_key(current) or _clause_key(" ".join([current, *(row[:middle].strip() for row in following)]))


def _native_clauses(text, number, section, found):
    lines = text.splitlines()
    if (columns := _native_columns(lines)) is None:
        return
    header, middle, right = columns
    active = None
    previous_left = ""
    notes = []
    for index in range(header + 1, len(lines)):
        line = lines[index]
        left = line[:middle].strip()
        label = _native_criterion(lines, index, middle)
        if label or (left and not previous_left):
            if active and notes:
                start, key = active
                yield _clause_record(key, _clean(" ".join(notes)), number, section, None, None,
                                     f"PDF page {number}, native commentary lines {start + 1}-{index}")
            active = (index, label) if label and label not in found else None
            notes = []
        if active and not line[right-2:right].strip() and line[right:].strip():
            notes.append(line[right:].strip())
        previous_left = left
    if active and notes:
        start, key = active
        yield _clause_record(key, _clean(" ".join(notes)), number, section, None, None,
                             f"PDF page {number}, native commentary lines {start + 1}-{len(lines)}")


def _table_1(document, pages):
    notes = []
    for number, section in _section_pages(pages):
        page = document.pages[number - 1]
        try:
            structured = list(_table_clauses(page, number, section))
        finally:
            page.close()
        notes.extend(structured)
        notes.extend(_native_clauses(pages[number - 1], number, section, {row["criterion"] for row in structured}))
    return notes


def _resource_pages(pages):
    return (number for number, page in enumerate(pages, 1) if _CLASSIFICATION.search(page) and _REE.search(page))


def _resource_category(row):
    role = resource_heading_type(row.caption or "")
    if role == "MINERAL_RESOURCE":
        return role, row.category
    label = row.row_label or ""
    if role == "ORE_RESERVE":
        if match := re.search(r"\b(proved|proven|probable)\b", label, re.I):
            return role, "PROBABLE" if match[1].casefold() == "probable" else "PROVED"
        if re.fullmatch(r"\s*total\s*", label, re.I):
            return role, "TOTAL_UNSPECIFIED"
    return role, None


def _resource_report(reader, pages):
    extracted = []
    for number in _resource_pages(pages):
        for ordinal, row in enumerate(reader.page(number), 1):
            role, category = _resource_category(row)
            if not category or not row.cells:
                continue
            excerpt = asdict(row)
            excerpt.update(locator=row.locator, row_index=ordinal, table_kind=role, category=category,
                           cells=[{**asdict(cell), "locator": cell.locator} for cell in row.cells])
            extracted.append(excerpt)
    return extracted


def _hm_cells(spans, units):
    values = tuple(span for span in spans if candidate_number_match(span.text))
    if len(values) != len(units) or any(
            abs(value.start_column - unit.start_column) > 3 for value, unit in zip(values, units, strict=True)):
        return []
    return [{**value.to_dict(), "unit": unit.text, "unit_witness": unit.to_dict(), "role": None}
            for value, unit in zip(values, units, strict=True)]


def _hm_panel(number, lines, units, caption, unit_index):
    headers = [{"locator": f"PDF page {number}, line {index + 1}", "text": line.strip()}
               for index, line in enumerate(lines[caption + 1:unit_index], caption + 1) if line.strip()]
    if not _HM_ASSEMBLAGE.search(" ".join(header["text"] for header in headers)):
        return []
    end = next((index for index in range(unit_index + 1, len(lines))
                if lines[index].strip().casefold() == "notes:" or resource_heading_type(lines[index])), len(lines))
    notes = [{"locator": f"PDF page {number}, line {index + 1}", "text": line.strip()}
             for index, line in enumerate(lines[end:end + 7], end)
             if _HM_CUTOFF.search(line) or re.search(r"percentage of the HM content", line, re.I)]
    rows = []
    for index in range(unit_index + 1, end):
        spans = layout_line_spans(lines[index], number, index + 1, disjoint=True)
        if not (cells := _hm_cells(spans, units)):
            continue
        labels = [span.text for span in spans if span.end_column < cells[0]["start_column"]]
        if not labels or not (category := _RESOURCE_CLASS_LABEL.fullmatch(labels[-1])):
            continue
        rows.append({"physical_page": number, "row_index": index + 1, "table_kind": "MINERAL_RESOURCE",
                     "category": category[1].upper(), "material_context": "HEAVY_MINERAL_ASSEMBLAGE",
                     "row_label": " ".join(labels), "text": lines[index].strip(),
                     "caption": lines[caption].strip(), "caption_locator": f"PDF page {number}, line {caption + 1}",
                     "header_lines": headers,
                     "material_and_cutoff_notes": notes, "locator": f"PDF page {number}, line {index + 1}", "cells": cells})
    return rows


def _heavy_mineral_rows(pages):
    for number, page in enumerate(pages, 1):
        if not _HM_ASSEMBLAGE.search(page):
            continue
        lines = page.splitlines()
        for index, line in enumerate(lines):
            units = layout_line_spans(line, number, index + 1, disjoint=True)
            if len(units) < 4 or not all(span.text in _HM_UNITS for span in units):
                continue
            if not {span.text for span in units} & {"Mt", "kt", "t"} or not any(span.text == "%" for span in units):
                continue
            caption = next((n for n in range(index - 1, max(-1, index - 14), -1)
                            if _HM_CAPTION.match(lines[n])), None)
            if caption is not None and resource_heading_type(lines[caption]) == "MINERAL_RESOURCE":
                yield from _hm_panel(number, lines, units, caption, index)


def parse_jorc_report(payload: bytes, source_sha256: str, *, cache=None) -> dict:
    """Keep original page positions and candidate text for follow-up adjudication."""
    original = (cache or DocumentCache()).pdf(payload, source_sha256)
    if not any(page.strip() for page in original.pages):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "SOURCE_TEXT_UNREADABLE")
    with open_table_geometry(payload, "pdfplumber") as reader:
        notes = _table_1(reader.document, original.pages)
        resources = _resource_report(reader, original.pages)
    resources.extend(_heavy_mineral_rows(original.pages))
    metrics, people = _summaries(original.pages)
    return {"physical_pages": len(original.pages), "pdf_text_engine": original.runtime, "resource_rows": resources,
            "table_1_sections": notes, "headline_metrics": metrics, "competent_person_candidates": people}
