"""Assess original numeric routes against existing Census selections and formula evidence."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import json

from . import component_derivations as components
from .census_derivations import (
    COMPONENT_COLUMN_FOR_VARIABLE, CONTAINED_COLUMN, REPORTED_MREO_COLUMN, registered_projection_formula,
)
from .normalization import exact_unit_exponent
from .oxide_derivations import FORMULA, REVIEW
from .resource_relationships import SCHEMA as RELATIONSHIP_SCHEMA

SCHEMA = "census-numeric-route-assessment-v1"
QUEUE_SCHEMA = "resource-column-review-v1"
_DIRECT = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}
_CONTAINED_FORMULAS = {
    "ppm": "contained-treo-from-mt-ppm-v1",
    "%": "contained-treo-from-mt-pct-v1",
}
_FORMAL = {"FORMAL_SELECTION", "FORMAL_DERIVED"}


def _plain(text):
    return " ".join(text.split())


def _decimal(text):
    return Decimal(text.replace(",", ""))


@dataclass(frozen=True, slots=True)
class Quantity:
    candidate_id: str
    variable: str
    unit: str
    token: str
    locator: str
    header: str
    chemical_basis: str | None
    origin: str

    @classmethod
    def from_native(cls, record):
        anchor = record["value_anchor"]
        return cls(record["candidate_id"], record["variable"], record["native_unit"], anchor["text"],
                   anchor["locator"], record["header_anchor"]["text"], record["chemical_basis"], "CANDIDATE_SQLITE")

    @classmethod
    def from_display(cls, item):
        context = item["context"]
        return cls(context["candidate_id"], context["quantity_role"], context["raw_unit"], context["raw_token"],
                   item["locator"], context["original_header"], context.get("chemical_basis"), "POSITIONED_DISPLAY")

    def evidence(self):
        return {"candidate_id": self.candidate_id, "variable": self.variable, "native_unit": self.unit,
                "raw_token": self.token, "locator": self.locator, "header": self.header,
                "chemical_basis": self.chemical_basis, "evidence_origin": self.origin}


def _verify_record(record, position, row):
    if any(row[key] != record[key] for key in ("project_id", "source_sha256", "physical_page")):
        raise ValueError("Resource relationship crosses candidate Project, SHA or page")
    if (position["value_anchor"] != record["value_anchor"] or position["header_anchor"] != record["header_anchor"]
            or position["unit_anchor"] != record["unit_anchor"] or position["variable"] != record["variable"]
            or position["native_unit"] != record["native_unit"] or position["chemical_basis"] != record["chemical_basis"]
            or row["row_locator"] != record["row_anchor"]["locator"]
            or _plain(row["row_text"]) != _plain(record["row_anchor"]["text"])):
        raise ValueError("Resource relationship differs from its original SQLite cell")


def _index_native(records, relationships):
    rows, positions = relationships["rows"], relationships["positions"]
    quantities = defaultdict(list)
    if relationships["schema"] != RELATIONSHIP_SCHEMA or set(positions) != set(records):
        raise ValueError("Numeric routes require the complete verified statement relationship cohort")
    for identity, record in records.items():
        position = positions[identity]
        statement = position["statement_id"]
        _verify_record(record, position, rows[statement])
        quantities[statement].append(Quantity.from_native(record))
    return quantities


def _add_display(quantities, records, relationships, displayed):
    for item in displayed:
        context = item["context"]
        identity = context.get("candidate_id")
        statement = context.get("resource_relationship_id")
        if not identity or identity in records or not statement or not context.get("positioned_review_rule"):
            continue
        row = relationships["rows"][statement]
        if (item["state"] != "CANDIDATE" or item["data_role"] != "REPORTED_RESOURCE"
                or item["project_id"] != row["project_id"] or item["source_sha256"] != row["source_sha256"]
                or int(context["physical_page"]) != row["physical_page"]
                or _plain(item["quote"]) != _plain(row["row_text"])):
            raise ValueError("Positioned resource quantity lacks the exact original row cited by the display")
        quantities[statement].append(Quantity.from_display(item))


def _formal_context(source, scope, statement, effective_date, page, table, row):
    return source, scope, statement, effective_date, int(page), _plain(table), _plain(row)


def _formal_cell_context(cell):
    return _formal_context(cell["source_sha256"], cell["scope_id"], cell["statement_id"], cell["effective_date"],
                           cell["physical_page"], cell["source_table"], cell["source_row"])


def _observation_context(observation):
    return _formal_context(observation["source_sha256"], observation["scope_id"], observation["statement_id"],
                           observation["effective_date"], observation["page"], observation["table"], observation["row"])


def _formal_same_row(project, row, quantities, build):
    original = project, row["source_sha256"], row["physical_page"], _plain(row["caption"]), _plain(row["row_label"])
    keys = {(q.variable, q.header, q.unit, q.token) for q in quantities}
    for item in build.observations.values():
        address = item["project_id"], item["source_sha256"], item["page"], _plain(item["table"]), _plain(item["row"])
        if address == original and (item["variable"], item["column"], item["raw_unit"], item["raw_value"]) in keys:
            yield item


def _existing_formal(cell, same_rows):
    origin = cell["value_origin"]
    if origin not in _FORMAL:
        return None
    matching = [statement for statement, selected in same_rows.items()
                if any(_observation_context(proof) == _formal_cell_context(cell) for proof in selected)]
    info = {
        "origin": origin, "value": cell["value"], "unit": cell["unit"], "source_sha256": cell["source_sha256"],
        "scope_id": cell["scope_id"], "statement_id": cell["statement_id"], "effective_date": cell["effective_date"],
        "locator": cell["locator"], "source_column": cell["source_column"], "chemical_basis": cell["chemical_basis"],
        "same_original_row_ids": sorted(matching),
    }
    if origin == "FORMAL_SELECTION":
        return {**info, "observation_id": cell["observation_id"], "selection_id": cell["selection_id"]}
    metadata = json.loads(cell["metadata_evidence"])
    formula, registry = registered_projection_formula(cell["column"], cell["formula_id"],
                                                      metadata.get("formula_registry_sha256"))
    if formula is None or formula["sha256"] != cell["formula_sha256"]:
        raise ValueError("Existing formal calculation differs from its registered projection")
    return {**info, "formula_id": cell["formula_id"], "formula_sha256": formula["sha256"],
            "formula_registry_sha256": registry, "input_observation_ids": json.loads(cell["input_observation_ids"]),
            "rounding_interval": json.loads(cell["precision"])["rounding_interval"]}


def _role_units(quantity, role, basis):
    if quantity.variable != role or (basis and quantity.chemical_basis != basis):
        return False
    target = "Mt" if role == "ore_mt" else "%" if quantity.unit == "%" else "ppm"
    try:
        exact_unit_exponent(quantity.unit, target)
    except ValueError:
        return False
    return True


def _formula_path(column, row, values):
    if column == CONTAINED_COLUMN:
        roles = {"ore_mt": None, "grade": "TREO"}
    elif column == REPORTED_MREO_COLUMN and (row["project_id"], row["source_sha256"], row["physical_page"],
            _plain(row["caption"]), _plain(row["row_label"])) == (
            REVIEW["project_id"], REVIEW["source_sha256"], REVIEW["physical_page"],
            _plain(REVIEW["table"]), _plain(REVIEW["row"])):
        roles = {"ore_mt": None, "grade": "TREO", "mreo_ppm": "PrNdDyTb_REO"}
    else:
        return None
    by_role = {}
    for role, basis in roles.items():
        by_role[role] = {(q.locator, q.unit, _decimal(q.token)): q for q in values if _role_units(q, role, basis)}
    missing = sorted(role for role, options in by_role.items() if not options)
    ambiguous = sorted(role for role, options in by_role.items() if len(options) > 1)
    found = [q for options in by_role.values() for q in options.values()]
    grade_units = {q.unit for q in found if q.variable == "grade"}
    if column == CONTAINED_COLUMN:
        grade_units = {unit if unit == "%" else "ppm" for unit in grade_units}
        formula_ids = sorted(_CONTAINED_FORMULAS[unit] for unit in grade_units or _CONTAINED_FORMULAS)
    else:
        formula_ids = [FORMULA["id"]]
    registered = {}
    for formula_id in formula_ids:
        formula, registry = registered_projection_formula(column, formula_id)
        if formula is None:
            raise ValueError("Numeric route needs an existing registered Census formula")
        registered[formula_id] = {**formula, "registry_sha256": registry}
    return {
        "registered_formulas": registered, "missing_roles": missing, "ambiguous_roles": ambiguous,
        "inputs": [q.evidence() for q in sorted(found, key=lambda q: (q.variable, q.locator))],
    }


def _statement_summary(row):
    return {
        "source_sha256": row["source_sha256"], "physical_page": row["physical_page"],
        "table": row["caption"], "row_locator": row["row_locator"], "row_label": row["row_label"], "scope": row["scope"],
        "qualifiers": {key: {"status": role["status"], "value": role["value"], "reason": role["reason"],
                             "locators": [item["locator"] for item in role["witnesses"]]}
                       for key, role in row["qualifiers"]["roles"].items()},
    }


def _direct(target, official, rows):
    direct = _DIRECT[target["column_id"]]
    typed = [q.evidence() for values in rows.values() for q in values if q.variable == direct]
    if official and official["same_original_row_ids"]:
        return "EXISTING_EXACT_ROW_FORMAL_SELECTION", typed
    if typed:
        return "DIRECT_ORIGINAL_VALUE_CANDIDATE", typed
    return "MISSING_BOUND_DIRECT_QUANTITY", typed


def _derived(target, official, paths, formal_same):
    if official and official["origin"] == "FORMAL_DERIVED":
        required = set(official["input_observation_ids"])
        for statement, selected in formal_same.items():
            exact = {item["observation_id"] for item in selected
                     if (item["scope_id"], item["statement_id"], item["source_sha256"], item["effective_date"])
                     == (official["scope_id"], official["statement_id"], official["source_sha256"], official["effective_date"])}
            if statement in official["same_original_row_ids"] and required <= exact:
                return "EXISTING_EXACT_ROW_FORMAL_DERIVATION"
    if not paths:
        return ("REGISTERED_FORMULA_FOR_OTHER_ORIGINAL_SCOPE" if target["column"] == REPORTED_MREO_COLUMN
                else "NO_REGISTERED_FORMULA_FOR_FIELD")
    if any(not path["missing_roles"] and not path["ambiguous_roles"] for path in paths.values()):
        return "COMPLETE_ORIGINAL_ROLES_WITHOUT_FORMAL_INPUTS"
    if any(path["ambiguous_roles"] and not path["missing_roles"] for path in paths.values()):
        return "AMBIGUOUS_SAME_ROW_FORMULA_INPUTS"
    return "MISSING_SAME_ROW_FORMULA_INPUTS"


def _component_reason(target, official, rows, build):
    """Recognize only the exact reviewed cross-table statement in a pinned build."""
    review = components.REVIEW
    if (target["column"] not in COMPONENT_COLUMN_FOR_VARIABLE
            or build.receipt.get(components.RECEIPT_PIN) != components.REGISTRY_SHA256):
        return None
    if not any((row["project_id"], row["source_sha256"], row["physical_page"], _plain(row["caption"]),
                _plain(row["row_label"]), _plain(row["row_text"]))
               == (review["project_id"], review["source_sha256"], 6, review["composition_caption"], "Total",
                   review["composition_row"]) for row in rows):
        return "REGISTERED_FORMULA_FOR_OTHER_ORIGINAL_SCOPE"
    if (official and official["origin"] == "FORMAL_DERIVED"
            and official["formula_registry_sha256"] == components.REGISTRY_SHA256
            and all(official[key] == review[key] for key in ("source_sha256", "scope_id", "statement_id", "effective_date"))):
        # ResearchBuild already verified every linked formal input and supplied the exact archived formula.
        return "EXISTING_REVIEWED_STATEMENT_FORMAL_DERIVATION"
    return "REGISTERED_FORMULA_LACKS_GOVERNED_COMPONENT_INPUTS"


def _composition_path(target, official, rows, quantities, cell, build):
    """Report the exact first remaining operand against the new released rule."""
    from . import census_composition_formulas as formulas

    if build.receipt.get(formulas.RECEIPT_PIN) != formulas.REGISTRY_SHA256:
        return None
    rule = formulas.historical_recipe(target)
    if rule is None:
        return None
    required = formulas.required_candidate_operands(rule, target["column_id"])
    proofs = {}
    for identity, row in rows.items():
        hit = set()
        for quantity in quantities[identity]:
            variable = quantity.variable
            chemistry = formulas.INPUT_CHEMISTRY.get(variable)
            if chemistry and _role_units(quantity, variable, chemistry):
                hit.update(("any_disclosed_oxide", variable) if variable in formulas.OXIDES else (variable,))
            elif variable in {"ore_mt", "grade", "contained_treo_kt"}:
                try:
                    exact_unit_exponent(quantity.unit, "ppm" if variable == "grade" else "Mt")
                except ValueError:
                    continue
                if variable == "ore_mt" or quantity.chemical_basis == "TREO":
                    hit.add(variable)
            elif variable in {"ndpr_ppm", "reported_resource_ndpr_ppm"} and _role_units(quantity, variable, "NdPr_OXIDES"):
                hit.add("reported_ndpr_ppm")
        proofs[identity] = {"source_sha256": row["source_sha256"], "row_locator": row["row_locator"],
                            "missing_roles": sorted(set(required) - hit)}
    same_edition = any(cell["source_sha256"] == row["source_sha256"] for row in rows.values())
    if (official and same_edition and official["origin"] == "FORMAL_DERIVED"
            and official["formula_registry_sha256"] == formulas.REGISTRY_SHA256):
        reason = "EXISTING_VERIFIED_FORMAL_COMPOSITION_FORMULA"
    elif rule.unit == "boolean" and same_edition and cell["value_origin"] == "EVIDENCE_REFERENCE":
        reason = "EXISTING_GOVERNED_TYPED_OXIDE_DISCLOSURE"
    else:
        reason = ("MISSING_REGISTERED_COMPOSITION_FORMULA_OPERANDS"
                  if all(proof["missing_roles"] for proof in proofs.values()) else
                  "REGISTERED_COMPOSITION_FORMULA_LACKS_FORMAL_SCOPE_OR_INPUTS")
    return {"recipe_id": rule.id, "registry_sha256": formulas.REGISTRY_SHA256, "reason": reason,
            "required_operands": list(required), "attempts": proofs}


def _assess(target, build, rows, quantities, positions):
    project, column = target["project_id"], target["column"]
    cell = build.census[project, column]
    if cell["column_id"] != target["column_id"]:
        raise ValueError("Numeric target differs from the versioned Census column")
    identity = sorted({positions[key]["statement_id"] for key in target["evidence_ids"]})
    if not identity or any(rows[statement]["project_id"] != project for statement in identity):
        raise ValueError("Numeric target lacks a matching project and original row")
    row_quantities = {statement: quantities[statement] for statement in identity}
    formal_same = {statement: list(_formal_same_row(project, rows[statement], values, build))
                   for statement, values in row_quantities.items()}
    official = _existing_formal(cell, formal_same)
    paths, direct = {}, []
    if target["kind"] == "DIRECT_TARGET":
        reason, direct = _direct(target, official, row_quantities)
    elif target["kind"] == "DERIVED_INPUTS":
        paths = {statement: result for statement, values in row_quantities.items()
                 if (result := _formula_path(column, rows[statement], values)) is not None}
        reason = (_component_reason(target, official, (rows[statement] for statement in identity), build)
                  or _derived(target, official, paths, formal_same))
    elif target["kind"] == "CONTEXT_OR_DISCLOSURE":
        reason = "REQUIRES_CONTEXT_OR_DISCLOSURE_PROOF"
    else:
        raise ValueError("Unknown numeric route use")
    diagnostic = _composition_path(target, official, {statement: rows[statement] for statement in identity},
                                   row_quantities, cell, build)
    if diagnostic is not None and reason != "EXISTING_REVIEWED_STATEMENT_FORMAL_DERIVATION":
        reason = diagnostic["reason"]
    return {
        "project_id": project, "column": column, "column_id": target["column_id"], "kind": target["kind"],
        "historical_method": target["historical_method"], "reason": reason, "existing_formal": official,
        "existing_census_origin": cell["value_origin"], "direct_original_quantities": direct, "formula_paths": paths,
        "source_rows": {statement: _statement_summary(rows[statement]) for statement in identity},
        **({"composition_formula": diagnostic} if diagnostic is not None else {}),
    }


def assess_numeric_routes(queue, records, build, *, relationships, displayed=()):
    """Audit existing evidence and selections without writing observations or calculating unapproved values."""
    if queue["schema"] != QUEUE_SCHEMA or queue["inputs"]["candidate_sqlite_sha256"] != relationships["database_sha256"]:
        raise ValueError("Numeric routes require the same pinned candidate SQLite and column review")
    quantities = _index_native(records, relationships)
    _add_display(quantities, records, relationships, displayed)
    rows, positions = relationships["rows"], relationships["positions"]
    cells = [_assess(target, build, rows, quantities, positions) for target in queue["targets"]]
    keys = {(cell["project_id"], cell["column"]) for cell in cells}
    if len(keys) != len(cells):
        raise ValueError("Numeric route access repeats a Project and Census field")
    return {
        "schema": SCHEMA, "status": "PASS", "database_sha256": relationships["database_sha256"],
        "build_receipt_sha256": build.receipt_sha,
        "coverage": {"target_cells": len(cells), "kinds": dict(Counter(cell["kind"] for cell in cells)),
                     "reasons": dict(Counter(cell["reason"] for cell in cells)),
                     "already_formal_cells": sum(cell["existing_formal"] is not None for cell in cells)},
        "new_formal_cells": 0, "cells": cells,
    }
