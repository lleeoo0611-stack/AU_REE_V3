"""Review positioned OCR table candidates through original geometry and precision rules."""

from dataclasses import asdict
from decimal import Decimal

from .documents import DocumentError
from .normalization import reported_interval
from .resource_measurements import ResourceCell, check_resource_estimate, precision_interval
from .table_geometry import PositionedText, geometry_rows, group_line_cells, group_words_by_line


RULE = "ocr-resource-table-review-v1"
_MEASURES = ("ore_mt", "grade", "contained_treo_kt")
_CLASSES = frozenset(("MEASURED_ONLY", "INDICATED_ONLY", "INFERRED_ONLY"))


def _check(status, reason, **detail):
    return {"status": status, "reason": reason, **detail}


def _inside(word, bbox):
    x = (word.bbox[0] + word.bbox[2]) / 2
    y = (word.bbox[1] + word.bbox[3]) / 2
    return bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]


def _words(words, bbox):
    return tuple(word for word in words if bbox and _inside(word, bbox))


def _cell_evidence(row, cell, words):
    anchors = {"value": _words(words, cell.bbox), "header": _words(words, cell.header_bbox),
               "unit": _words(words, cell.unit_bbox), "scope": _words(words, row.caption_bbox),
               "row_label": tuple(word for word in _words(words, row.bbox)
                                  if word.bbox[2] <= min(item.bbox[0] for item in row.cells) + .01)}
    if cell.role is None:
        confidence = _check("NOT_RUN", "FIELD_BINDING_UNBOUND")
    elif any(not parts for parts in anchors.values()):
        confidence = _check("BLOCKED", "EVIDENCE_UNBOUND")
    else:
        low = [part.text for parts in anchors.values() for part in parts if part.low_confidence]
        confidence = (_check("BLOCKED", "EVIDENCE_UNBOUND", low_confidence_words=sorted(set(low)))
                      if low else _check("PASS", "SOURCE_EVIDENCE_VERIFIED"))
    return {
        "variable": cell.role, "chemical_basis": cell.chemical_basis,
        "raw_token": cell.text, "raw_unit": cell.unit, "bbox": cell.bbox,
        "header": cell.header, "unit_label": cell.unit_text,
        "confidence_status": confidence["status"], "confidence_reason": confidence["reason"],
        "low_confidence_words": confidence.get("low_confidence_words", []),
        "anchors": {name: [asdict(word) for word in matches] for name, matches in anchors.items()},
    }


def _qualified_cells(row, evidence):
    selected = {}
    duplicates = set()
    for cell, proof in zip(row.cells, evidence, strict=True):
        if proof["confidence_status"] != "PASS":
            continue
        if cell.role in selected:
            duplicates.add(cell.role)
        selected[cell.role] = cell
    return {key: cell for key, cell in selected.items() if key not in duplicates}


def _resource_measurement(row, cell):
    _, low, high = reported_interval(cell.text)
    return ResourceCell(
        cell.role, cell.text, cell.unit, cell.physical_page, row.caption, row.row_label,
        cell.header, row.text, chemical_basis=cell.chemical_basis,
        evidence_context={"native_table_binding": {"raw_rounding_interval": (str(low), str(high))}},
    )


def _same_row(row, cells):
    if not all(role in cells for role in _MEASURES):
        return _check("BLOCKED", "MISSING_REQUIRED_INPUT", missing=[role for role in _MEASURES if role not in cells])
    try:
        check_resource_estimate(tuple(_resource_measurement(row, cells[role]) for role in _MEASURES),
                                native_precision=True)
    except DocumentError as error:
        return _check("FAIL", "ROUNDING_CONFLICT", validator_result=str(error))
    except (ArithmeticError, ValueError):
        return _check("BLOCKED", "UNIT_UNBOUND")
    return _check("PASS", "ARITHMETIC")


def _mass_bounds(cell):
    unit = "Mt" if cell.role == "ore_mt" else "kt TREO"
    return precision_interval(cell.text, cell.unit, unit)[1:]


def _summed_bounds(bounds):
    return tuple(sum(side, Decimal(0)) for side in zip(*bounds, strict=True))


def _mass_comparison(total, components):
    target_low, target_high = _mass_bounds(total)
    low, high = _summed_bounds(tuple(_mass_bounds(part) for part in components))
    return {"total_interval": [str(target_low), str(target_high)], "sum_interval": [str(low), str(high)],
            "compatible": low <= target_high and target_low <= high}


def _class_total(row, cells, table_rows):
    if row.category != "TOTAL_UNSPECIFIED":
        return _check("NOT_RUN", "VALIDATION_NOT_RUN")
    classes = [(other.category, fields) for other, fields in table_rows
               if other.caption_bbox == row.caption_bbox and other.bbox[3] <= row.bbox[1]
               and other.category in _CLASSES]
    if not classes or len({category for category, _ in classes}) != len(classes) or "ore_mt" not in cells:
        return _check("BLOCKED", "MISSING_REQUIRED_INPUT")
    totals = {}
    for role in ("ore_mt", "contained_treo_kt"):
        if (total := cells.get(role)) is None:
            continue
        quantities = [fields.get(role) for _, fields in classes]
        if any(part is None or (part.header_bbox, part.unit_bbox, part.chemical_basis) != (
            total.header_bbox, total.unit_bbox, total.chemical_basis,
        ) for part in quantities):
            return _check("BLOCKED", "FORMAL_SCOPE_MISMATCH")
        try:
            totals[role] = _mass_comparison(total, quantities)
        except (ValueError, ArithmeticError):
            return _check("BLOCKED", "UNIT_UNBOUND")
    if not all(value["compatible"] for value in totals.values()):
        return _check("FAIL", "ROUNDING_CONFLICT", mass_columns=totals)
    return _check("PASS", "ARITHMETIC", mass_columns=totals, classifications=[name for name, _ in classes])


def _oxide_sum(row, cells):
    grade = cells.get("grade")
    components = [cell for name, cell in cells.items() if name.endswith("_ppm")]
    observed = [cell.role for cell in row.cells if cell.role and cell.role.endswith("_ppm")]
    if grade is None or not components or len(components) != len(observed):
        return _check("BLOCKED", "MISSING_REQUIRED_INPUT")
    try:
        bounds = tuple(precision_interval(cell.text, cell.unit, "ppm")[1:] for cell in components)
        limit = precision_interval(grade.text, grade.unit, "ppm")[1:]
        low, high = _summed_bounds(bounds)
    except (ValueError, ArithmeticError):
        return _check("BLOCKED", "UNIT_UNBOUND")
    details = {"disclosed_species": [cell.chemical_basis for cell in components],
               "oxide_sum_interval_ppm": [str(low), str(high)], "treo_interval_ppm": list(map(str, limit))}
    if low > limit[1]:
        return _check("FAIL", "ROUNDING_CONFLICT", **details)
    return _check("PASS", "ARITHMETIC", **details)


def _row_receipt(row, evidence, cells, table_rows):
    arithmetic = {
        "row_tonnes_grade_content": _same_row(row, cells),
        "class_total": _class_total(row, cells, table_rows),
        "oxide_sum_treo": _oxide_sum(row, cells),
    }
    first_issue = next((result for result in arithmetic.values() if result["status"] == "FAIL"), None)
    if first_issue is None:
        first_issue = next((result for result in arithmetic.values() if result["status"] == "BLOCKED"), None)
    checks = {
        "ARITHMETIC": first_issue or _check("PASS", "ARITHMETIC"),
        "SELECTION": _check("BLOCKED", "EVIDENCE_UNBOUND",
                            missing=["ORIGINAL_STATEMENT", "TEMPORAL", "MATERIAL", "CHEMISTRY", "SELECTION"]),
    }
    return {
        "table_kind": row.table_kind, "row_label": row.row_label, "caption": row.caption,
        "bbox": row.bbox, "category": row.category, "cells": evidence,
        "arithmetic": arithmetic, "checks": checks, "formal_admission": False,
    }


def review_ocr_tables(result):
    """Reuse native row geometry without treating rendered transcription as source quotation."""
    lines = tuple(group_line_cells(line) for line in group_words_by_line(
        tuple(PositionedText(word.text, word.bbox) for word in result.words),
    ))
    rows = tuple(geometry_rows(result.physical_page, lines, lines))
    reviewed = [(row, [_cell_evidence(row, cell, result.words) for cell in row.cells]) for row in rows]
    candidates = [(row, _qualified_cells(row, evidence)) for row, evidence in reviewed]
    return {
        "rule": RULE, "source_sha256": result.source_sha256, "physical_page": result.physical_page,
        "image_sha256": result.image_sha256, "policy_sha256": result.policy_sha256,
        "rows": [_row_receipt(row, evidence, fields, candidates)
                 for (row, evidence), (_, fields) in zip(reviewed, candidates, strict=True)],
    }
