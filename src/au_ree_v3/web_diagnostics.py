"""Bind public Census diagnostic codes to the exact candidate grid."""

import gzip
import json

from .reason_catalog import BLOCKING_GATE_CODES, CODE

DIAGNOSTIC_FILE = "census_diagnostics.json"
DIAGNOSTIC_SCHEMA = "web-census-diagnostics-v1"
_FIELDS = ("final_reason", "blocking_gate", "blocking_reason")


class WebDiagnosticError(ValueError):
    """A diagnostic fails candidate grid, release, or code validation."""


def _states(projects):
    return {cell["lineage_id"]: cell["state"] for project in projects for cell in project["cells"]}


def verify_diagnostics(document, release_id, projects):
    if set(document) != {"schema_version", "release_id", "cells"} or (
        document["schema_version"], document["release_id"]
    ) != (DIAGNOSTIC_SCHEMA, release_id):
        raise WebDiagnosticError("Census diagnostics do not belong to this candidate release")
    states = _states(projects)
    cells = document["cells"]
    if not isinstance(cells, dict) or not cells or not set(cells) <= set(states):
        raise WebDiagnosticError("Census diagnostics reference an unknown or empty cell set")
    for lineage, values in cells.items():
        if not isinstance(values, dict) or set(values) != set(_FIELDS) or not isinstance(values["final_reason"], str):
            raise WebDiagnosticError("Census diagnostics require the final reason and blocker fields")
        if any(code is not None and (not isinstance(code, str) or not CODE.fullmatch(code)) for code in values.values()):
            raise WebDiagnosticError("Census diagnostics contain an invalid reason code")
        gate, reason = values["blocking_gate"], values["blocking_reason"]
        if gate is not None and gate not in BLOCKING_GATE_CODES:
            raise WebDiagnosticError("Census diagnostics require a recognized blocking gate")
        if (gate is None) != (reason is None) or gate is not None and states[lineage] != "UNKNOWN":
            raise WebDiagnosticError("Census blockers require a complete pair on an unknown cell")


def candidate_diagnostics(ledger_path, release_id, columns, projects):
    """Produce only public code fields, preserving the exact ledger in the research archive."""
    if ledger_path is None:
        return None
    raw = ledger_path.read_bytes()
    ledger = json.loads(gzip.decompress(raw) if ledger_path.suffix == ".gz" else raw)
    if ledger.get("after_release") != release_id:
        raise WebDiagnosticError("Census diagnostics ledger is pinned to another release")
    key_map = {(project["id"], column["column_id"]): cell["lineage_id"] for project in projects
               for column, cell in zip(columns, project["cells"], strict=True)}
    cells = {}
    for row in ledger["cells"]:
        lineage = key_map.get((row["project_id"], row["column_id"]))
        if lineage is None or lineage in cells:
            raise WebDiagnosticError("Census diagnostics ledger repeats or misidentifies a cell")
        cells[lineage] = {field: None if row[field] == "" else row[field] for field in _FIELDS}
    document = {"schema_version": DIAGNOSTIC_SCHEMA, "release_id": release_id, "cells": cells}
    verify_diagnostics(document, release_id, projects)
    return document
