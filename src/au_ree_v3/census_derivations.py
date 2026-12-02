"""Project approved Census formulas and verify their serialized lineage."""

from decimal import Decimal
import json

from . import census_composition_formulas as composition_formulas
from .classified_oxide_mass import CLASSIFIED_OXIDE_EVIDENCE
from . import component_derivations as components
from .census import COLUMNS
from .contracts import ContractViolation, DerivedValue, canonical_json
from .derivations import FORMULA_REGISTRY_SHA256, checked_census_derivations, registered_formula, verify_derivation_assessment
from .oxide_derivations import (
    OXIDE_FORMULA_REGISTRY_SHA256, checked_census_oxide_derivations,
    registered_oxide_formula, verify_oxide_derivation_assessment,
)

CONTAINED_COLUMN = COLUMNS["contained_treo_kt"]
REPORTED_MREO_COLUMN = "磁鐵稀土氧化物蘊藏量_kt"
DERIVED_COLUMN_FOR_VARIABLE = {
    "contained_treo_kt": CONTAINED_COLUMN, "mreo_kt": REPORTED_MREO_COLUMN, **components.COLUMNS,
    **composition_formulas.COLUMNS,
}
COMPONENT_COLUMN_FOR_VARIABLE = {column: variable for variable, column in components.COLUMNS.items()}
FORMULA_INPUT_COLUMNS = {
    CONTAINED_COLUMN: (COLUMNS["ore_mt"], COLUMNS["grade"]),
    REPORTED_MREO_COLUMN: (COLUMNS["ore_mt"], COLUMNS["grade"], "mreo_ppm"),
    **{column: (COLUMNS["ore_mt"], COLUMNS["grade"], *components.input_variables(variable)[2:])
       for variable, column in components.COLUMNS.items()},
}
FORMULA_INPUT_CHEMISTRY = {
    COLUMNS["ore_mt"]: "TREO", COLUMNS["grade"]: "TREO", "mreo_ppm": "PrNdDyTb_REO",
    **composition_formulas.INPUT_CHEMISTRY,
    "ndpr_ppm": "NdPr_OXIDES", "reported_resource_ndpr_ppm": "NdPr_OXIDES",
}


def registered_projection_formula(column, formula_id, registry_sha=None):
    composition_pin = registry_sha or composition_formulas.REGISTRY_SHA256
    if formula := composition_formulas.registered_formula(column, formula_id, composition_pin):
        return formula, composition_pin
    if column == CONTAINED_COLUMN:
        formula = registered_formula(formula_id)
        return ({"expression": formula.expression, "sha256": formula.sha256} if formula else None), FORMULA_REGISTRY_SHA256
    if column == REPORTED_MREO_COLUMN:
        return registered_oxide_formula(formula_id), OXIDE_FORMULA_REGISTRY_SHA256
    if column in COMPONENT_COLUMN_FOR_VARIABLE:
        return components.registered_formula(COMPONENT_COLUMN_FOR_VARIABLE[column], formula_id), components.REGISTRY_SHA256
    return None, None


def _precision(assessment):
    return {
        "mode": "DERIVED_FROM_REPORTED_PRECISION",
        "unit": assessment["output_unit"],
        "rounding_interval": assessment["rounding_interval"],
    }


def _evidence(record, assessment):
    methods = dict(assessment.get("resource_methods") or {})
    if derived_flags := methods.pop("derivation_research_flags", None):
        methods["research_flags"] = sorted({*methods.get("research_flags", ()), *derived_flags})
    if classified := assessment.get("formula_context", {}).get(CLASSIFIED_OXIDE_EVIDENCE):
        methods.update(
            formula_operand_locator=f"physical PDF page {classified['physical_page']}; {classified['table']}",
            formula_operand_quote=" | ".join(f"{row['category_heading']}: {row['quote']}" for row in classified["rows"]),
        )
    return {
        "derived_value_id": record.derived_id,
        "assessment_id": assessment["assessment_id"],
        "formula": record.formula,
        "formula_registry_sha256": assessment["formula_registry_sha256"],
        "evidence_type": assessment["purpose"],
        **methods,
    }


def governed_derived_projection(store, release, inputs):
    """Use exact release-approved values and retain the proof in the Census receipt."""
    selected = {row.raw.raw_record_id: row for row in inputs}
    cells, proofs = {}, []
    for record in (*checked_census_derivations(store, release), *checked_census_oxide_derivations(store, release),
                   *composition_formulas.checked_derivations(store, release)):
        assessment = record.assessment
        grade = selected[record.input_observation_ids[-1]]
        trace, anchor = grade.temporal_trace, grade.anchor
        key = record.project_id, DERIVED_COLUMN_FOR_VARIABLE[record.variable]
        if key in cells:
            raise ContractViolation("Multiple formal formulas select one Census cell")
        cells[key] = {
            "value": record.value, "unit": record.unit, "value_state": "PRESENT",
            "reason": assessment["purpose"], "value_origin": "FORMAL_DERIVED", "evidence_state": "FORMAL_DERIVED",
            "release_id": record.release_id, "source_key": grade.source.source_key,
            "source_sha256": grade.source.sha256, "source_url": grade.source.url,
            "anchor_id": anchor.anchor_id, "locator": anchor.locator, "physical_page": anchor.page,
            "source_table": anchor.table, "source_row": anchor.row, "source_column": anchor.column,
            "scope_id": record.scope_id, "scope": grade.scope.name, "statement_id": grade.raw.statement_id,
            "effective_date": grade.raw.effective_date, "category": grade.raw.category,
            "material_basis": record.material_basis, "chemical_basis": record.chemical_basis,
            "denominator_basis": record.denominator_basis, "comparable": "NO",
            "temporal_policy_version": trace["policy_version"], "temporal_status": trace["status"],
            "temporal_decision_id": trace["decision_id"],
            "temporal_evidence_ids": canonical_json(trace["matching_evidence_ids"]),
            "rules_sha256": release.rules_sha, "formula_id": assessment["formula_id"],
            "formula_sha256": assessment["formula_sha256"], "precision": canonical_json(_precision(assessment)),
            "input_observation_ids": canonical_json([row["observation_id"] for row in assessment["inputs"]]),
            "metadata_evidence": canonical_json(_evidence(record, assessment)),
        }
        proofs.append(record.to_dict())
    return cells, proofs


def _match(cell, pairs):
    return all(cell.get(key) == value for key, value in pairs.items())


def _check_input(proof, assessment, selected, ledger):
    source_fields = {
        "source_sha256": assessment["source_sha256"], "scope_id": assessment["scope_id"],
        "statement_id": assessment["statement_id"], "effective_date": assessment["effective_date"],
    }
    source_value = selected.get(proof["observation_id"], {})
    row = ledger[assessment["project_id"], COLUMNS[proof["variable"]]]
    if not _match(source_value, {
        **source_fields, "project_id": assessment["project_id"], "variable": proof["variable"],
        "raw_value": proof["raw_token"], "raw_unit": proof["raw_unit"],
        "publication_date": assessment["publication_date"],
    }) or not _match(row, {
        **source_fields, "effective_date": assessment["effective_date"] or "",
        "release_id": assessment["release_id"], "value_origin": "FORMAL_SELECTION",
        "observation_id": proof["observation_id"], "raw_record_id": proof["raw_record_id"],
        "selection_id": proof["selection_id"], "validation_id": proof["validation_id"],
        "candidate_id": proof["candidate_id"], "anchor_id": proof["anchor_id"],
        "temporal_decision_id": proof["temporal_decision_id"], "temporal_status": "ELIGIBLE",
        "material_basis": "WHOLE_ORE", "chemical_basis": "TREO",
    }):
        raise ValueError("Census derivation has an unselected, unverified or differently scoped input")
    precision = json.loads(row["precision"])
    if list(map(Decimal, precision["rounding_interval"])) != list(map(Decimal, proof["raw_rounding_interval"])):
        raise ValueError("Census derivation input precision differs from its approved cell")
    if methods := assessment.get("resource_methods"):
        original_methods = json.loads(row["metadata_evidence"])
        derived_only = {"derivation_research_flags"}
        if proof["variable"] == "ore_mt":
            derived_only.add("heavy_mineral_conversion")
        if any(original_methods.get(key) != value for key, value in methods.items() if key not in derived_only):
            raise ValueError("Census derivation resource methods differ from its selected input")


def _check_oxide_input(proof, assessment, selected, composition):
    source_fields = {key: assessment[key] for key in ("project_id", "source_sha256", "scope_id", "statement_id", "effective_date")}
    observation = selected.get(proof["observation_id"], {})
    linked = composition.get(proof["observation_id"], {})
    proof_keys = ("observation_id", "raw_record_id", "selection_id", "validation_id", "candidate_id", "anchor_id",
                  "raw_token", "raw_unit", "physical_page", "table", "row", "column")
    quantity = proof["variable"]
    chemistry = FORMULA_INPUT_CHEMISTRY.get(COLUMNS.get(quantity, quantity))
    trace = linked.get("temporal_decision", {})
    if not _match(observation, {
        **source_fields, "publication_date": assessment["publication_date"], "variable": quantity,
        "raw_value": proof["raw_token"], "raw_unit": proof["raw_unit"], "chemical_basis": chemistry,
        "material_basis": "WHOLE_ORE",
    }) or not _match(linked, {
        **source_fields, **{key: proof[key] for key in proof_keys}, "release_id": assessment["release_id"],
        "chemical_basis": chemistry, "material_basis": "WHOLE_ORE",
    }) or trace.get("status") != "ELIGIBLE" or trace.get("decision_id") != proof["temporal_decision_id"]:
        raise ValueError("Census oxide calculation lacks exact formal input and source lineage")


def verify_census_derivation(cell, document, selected, ledger, release_id, *, composition):
    """Check the archived candidate using the formula registry and the direct evidence ledger."""
    record = DerivedValue.from_dict(document)
    proof = record.assessment
    composition_formula = proof["schema_version"] == composition_formulas.ASSESSMENT_SCHEMA
    component = cell["column"] in COMPONENT_COLUMN_FOR_VARIABLE and not composition_formula
    oxide = composition_formula or component or cell["column"] == REPORTED_MREO_COLUMN
    verify = (composition_formulas.verify_assessment if composition_formula else
              components.verify_assessment if component else
              verify_oxide_derivation_assessment if oxide else verify_derivation_assessment)
    if not verify(proof):
        raise ValueError("Census formula, precision or derivation assessment fingerprint differs")
    formula, registry = registered_projection_formula(cell["column"], proof["formula_id"], proof["formula_registry_sha256"])
    inputs = proof["inputs"]
    grade = inputs[-1]
    if not _match(cell, {
        "project_id": record.project_id, "column": DERIVED_COLUMN_FOR_VARIABLE.get(record.variable), "release_id": release_id,
        "scope_id": record.scope_id, "source_sha256": proof["source_sha256"],
        "statement_id": proof["statement_id"], "source_key": proof["source_key"], "source_url": proof["source_url"],
        "effective_date": proof["effective_date"] or "", "category": proof["resource_category"],
        "value": record.value, "unit": record.unit, "reason": proof["purpose"],
        "anchor_id": grade["anchor_id"], "temporal_status": "ELIGIBLE",
        "temporal_decision_id": grade["temporal_decision_id"],
        "formula_id": proof["formula_id"], "formula_sha256": proof["formula_sha256"],
        "material_basis": record.material_basis, "chemical_basis": record.chemical_basis,
        "denominator_basis": record.denominator_basis, "observation_id": "", "raw_value": "", "raw_unit": "",
    }) or proof["release_id"] != record.release_id or record.release_id != release_id:
        raise ValueError("Census derivation differs from its release-scoped record")
    if (
        record.input_observation_ids != tuple(item["raw_record_id"] for item in inputs)
        or formula is None or record.derived_id != proof["assessment_id"] or record.formula != formula["expression"]
        or proof["formula_registry_sha256"] != registry
        or json.loads(cell["input_observation_ids"]) != [item["observation_id"] for item in inputs]
        or json.loads(cell["precision"]) != _precision(proof)
        or json.loads(cell["metadata_evidence"]) != _evidence(record, proof)
        or record.value != proof["value"] or record.unit != proof["output_unit"]
        or record.variable != proof["output_variable"] or record.factor != proof["factor"]
    ):
        raise ValueError("Census derived output or stored input links differ from their assessment")
    if component and (
        record.denominator_basis != "ABSOLUTE_RESOURCE_MASS" or record.material_basis != "WHOLE_ORE"
        or record.chemical_basis != (components.NDPR_BASIS if record.variable == "ndpr_kt" else proof["oxide_species"][0])
    ):
        raise ValueError("Census native oxide calculation has a different output basis")
    for entry in inputs:
        if oxide:
            _check_oxide_input(entry, proof, selected, composition)
        else:
            _check_input(entry, proof, selected, ledger)
