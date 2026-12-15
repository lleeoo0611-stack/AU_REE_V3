"""Admit Census oxide masses from reviewed same-statement dry-ore rows."""

from decimal import Decimal
from importlib.resources import files
import json

from .comparability import TOTAL_REO_15, normalize_input, resource_context, resource_semantic_context
from .contracts import ContractViolation, DerivedValue
from .derivation_math import contained_mass, converted_reported_interval, decimal_text
from .observations import CATEGORY, digest
from .research_inputs import RESOURCE_RULE, checked_research_inputs

POLICY = "approved-census-native-oxide-mass-v1"
PURPOSE = "CENSUS_FORMAL_NATIVE_OXIDE_MASS"
RELEASE_PIN = "census_component_derivation_registry"
RECEIPT_PIN = RELEASE_PIN + "_sha256"
FACTOR = "0.001"
NDPR = ("Nd2O3", "Pr6O11")
NDPR_BASIS = "Nd2O3+Pr6O11"
FORMULAS = {
    "component": {"id": "contained-native-oxide-mt-ppm-v1", "expression": "ore_mt × native_oxide_ppm × 0.001",
                  "factor": FACTOR, "output_unit": "kt", "purpose": PURPOSE, "input_role": "INDIVIDUAL_OXIDE"},
    "ndpr_kt": {"id": "contained-native-ndpr-mt-ppm-v1", "expression": "ore_mt × (Nd2O3_ppm + Pr6O11_ppm) × 0.001",
                "factor": FACTOR, "output_unit": "kt", "purpose": PURPOSE, "input_role": "COMPLETE_NDPR_PAIR",
                "oxide_species": list(NDPR)},
}

# Exact native p5/p6 rows and same-edition JORC moisture statement. Table 2
# supplies the governed ore mass and its published precision. The Table 5
# tonnage is a scope witness, so its formatting does not tighten that precision.
TOKENS = dict(zip(
    ("La2O3", "CeO2", "Pr6O11", "Nd2O3", "Sm2O3", "Eu2O3", "Gd2O3", "Tb4O7",
     "Dy2O3", "Ho2O3", "Er2O3", "Tm2O3", "Yb2O3", "Lu2O3", "Y2O3"),
    ("170", "420", "60", "280", "200", "40", "560", "120", "840", "170", "490", "70", "380", "50", "5,700"),
    strict=True,
))
HELD = {
    "Dy2O3": "Table 2 reports 0.85 kg/t and Table 5 reports 840 ppm",
    "Y2O3": "Table 2 reports 5.68 kg/t and Table 5 reports 5,700 ppm",
}
MEMBERS = {f"{species.lower()}_kt": (species,) for species in TOKENS if species not in HELD} | {"ndpr_kt": NDPR}
REVIEW = {
    "project_id": "AU-9bd8e5ed8408cd84d876",
    "source_sha256": "e29ab1305c8edb5bd1074806d5cf31c323c82cfd68c5c5b2e9b545137f09ccb0",
    "source_key": "asx_document_02904920",
    "scope_id": "83f8b8b64b1d647712d4ca3ace94c02f1140cc59de988c8945cccf79d616f564",
    "scope": "Wolverine Total Mineral Resource",
    "statement_id": "81f27299da02fbba3ba82660d49437021544e8bad8b182685173dbdf68347fa0",
    "effective_date": "2025-01-15", "publication_date": "2025-01-16", "category": CATEGORY,
    "cutoff": ["0.15", "%", "TREO"], "source_treo_members": sorted(TOTAL_REO_15),
    "resource_caption": "Table 2: Mineral Resource estimate for the Wolverine deposit as at 15 January 2025 reported above a 0.15 % TREO cut-off grade.",
    "resource_section": "Wolverine Total Mineral Resource estimate",
    "resource_row": "Total 7.3 0.96 0.85 5.68 0.12 89 70,500",
    "composition_caption": "Table 5: Wolverine Total Mineral Resource estimate at 15 January 2025 reported above a 0.15 % TREO cut-off grade – all TREO variables.",
    "composition_row": "Total 7,300 " + " ".join(TOKENS.values()),
    "composition_header": "Tonnes La2O3 CeO2 Pr6O11 Nd2O3 SM2O3 Eu2O3 Gd2O3 TB4O7 Dy2O3 Ho2O3 Er2O3 Tm2O3 Yb2O3 Lu2O3 Y2O3 Class (kt) " + " ".join(["ppm"] * 15),
    "dry_basis": {"physical_page": 39, "quote": "Tonnage was estimated on a dry basis."},
    "component_tokens": TOKENS, "held_members": HELD,
}
SOURCE_REVIEW_SHA256 = digest(REVIEW)
REGISTRY_SHA256 = digest({
    "policy": POLICY, "input_selection_rule": RESOURCE_RULE, "source_review_sha256": SOURCE_REVIEW_SHA256,
    "formulas": FORMULAS, "output_members": MEMBERS, "precision": "independently-reported-last-digit-v1",
})


def _headings():
    contract = json.loads(files(__package__).joinpath("census_projection_policy_v1.json").read_bytes())
    return {row["column_id"]: row["display_name"] for row in contract["columns"] if row["column_id"] in MEMBERS}


def __getattr__(name):
    # Only a legacy export asks for translated headings. Science uses variable IDs.
    if name == "COLUMNS":
        return _headings()
    raise AttributeError(name)


def registered_formula(variable, formula_id):
    if variable not in MEMBERS:
        return None
    formula = FORMULAS.get(variable, FORMULAS["component"])
    return {**formula, "sha256": digest(formula)} if formula["id"] == formula_id else None


def shared_formula(variable):
    formula = FORMULAS.get(variable, FORMULAS["component"])
    return registered_formula(variable, formula["id"])


def verify_reviewed_document(document):
    if document.source_sha256 != REVIEW["source_sha256"] or len(document.pages) < REVIEW["dry_basis"]["physical_page"]:
        return False
    resources, composition, dry = (" ".join(document.pages[page - 1].split()) for page in (5, 6, 39))
    if (resources.count(REVIEW["resource_caption"]) != 1 or resources.count(REVIEW["resource_section"]) != 1
            or composition.count(REVIEW["composition_caption"]) != 1 or dry.count(REVIEW["dry_basis"]["quote"]) != 1):
        return False
    _, _, table_2 = resources.partition(REVIEW["resource_caption"])
    _, _, total_2 = table_2.partition(REVIEW["resource_section"])
    _, _, total_5 = composition.partition(REVIEW["composition_caption"])
    rows_5, _, _ = total_5.partition("Notes:")
    return (total_2.partition("Notes:")[0].count(REVIEW["resource_row"]) == 1
            and rows_5.count(REVIEW["composition_header"]) == 1 and rows_5.count(REVIEW["composition_row"]) == 1)


def input_variables(variable):
    return ("ore_mt", "grade", *(f"{member.lower()}_ppm" for member in MEMBERS[variable]))


def _native(variable):
    if variable == "ore_mt":
        return "TREO", "7.3", "Mt", "Mt", 5, "Table 2", "Total Total", "Tonnage", REVIEW["resource_row"]
    if variable == "grade":
        return "TREO", "0.96", "%", "ppm", 5, "Table 2", "Total Total", "TREO grade", REVIEW["resource_row"]
    species = next(species for species in TOKENS if f"{species.lower()}_ppm" == variable and species not in HELD)
    return species, TOKENS[species], "ppm", "ppm", 6, "Table 5", "Total", species, REVIEW["composition_row"]


def _input_fields(variable):
    species, token, unit, target, page, table, row, column, _ = _native(variable)
    point, *interval = converted_reported_interval(token, unit, target, None)
    return {"variable": variable, "chemical_basis": species, "raw_token": token, "raw_unit": unit,
            "normalized_value": decimal_text(point), "normalized_unit": target,
            "raw_rounding_interval": list(map(decimal_text, converted_reported_interval(token, unit, unit, None)[1:])),
            "normalized_rounding_interval": list(map(decimal_text, interval)),
            "physical_page": page, "table": table, "row": row, "column": column}


def _equals(actual, expected):
    return all(actual.get(key) == value for key, value in expected.items())


def _context():
    return {key: REVIEW[key] for key in ("project_id", "scope_id", "statement_id", "source_sha256", "source_key",
                                         "effective_date", "publication_date", "cutoff")}


def _input(item, release):
    raw, anchor, candidate = item.raw, item.anchor, item.candidate
    species, token, unit, target, page, table, row, column, quote = _native(raw.variable)
    denominator = None if raw.variable == "ore_mt" else "WHOLE_ORE"
    payload = json.loads(raw.original_payload)
    if not _equals(_context(), {"project_id": raw.project_id, "scope_id": raw.scope_id, "statement_id": raw.statement_id,
                               "source_sha256": raw.source_sha, "source_key": raw.source_key,
                               "effective_date": raw.effective_date, "publication_date": raw.reported_publication_date,
                               "cutoff": [payload.get(key) for key in ("cutoff_grade", "cutoff_unit", "cutoff_analyte")]}):
        return None
    if (item.scope.name != REVIEW["scope"] or raw.category != REVIEW["category"]
            or raw.reported_publication_date != item.source.publication_date
            or (raw.source_sha, raw.source_key) != (item.source.sha256, item.source.source_key)
            or (raw.anchor_id, raw.source_sha, raw.source_key) != (anchor.anchor_id, anchor.source_sha, anchor.source_key)
            or (raw.raw_value, raw.raw_unit) != (token, unit)
            or (anchor.page, anchor.table, anchor.row, anchor.column, " ".join((anchor.quote or "").split())) != (page, table, row, column, quote)
            or (raw.material_basis, candidate.material_basis) != ("WHOLE_ORE", "WHOLE_ORE")
            or (raw.chemical_basis, candidate.chemical_basis) != (species, species)
            or (raw.denominator_basis, candidate.denominator_basis) != (denominator, denominator)
            or payload.get("reporting_standard") != "JORC 2012" or raw.status != "REPORTED"
            or raw.observation_role != "HISTORICAL_MEASUREMENT" or item.validation.outcome != "VALIDATED"
            or not item.validation.comparable or item.accepted.reason != RESOURCE_RULE
            or item.accepted.release_id != release.release_id or item.temporal_trace.get("status") != "ELIGIBLE"
            or item.temporal_trace.get("decision_id") not in release.temporal_decision_ids):
        return None
    normalized = normalize_input(item, target)
    values = _input_fields(raw.variable)
    if (not normalized.verify() or normalized.status != "NORMALIZED"
            or Decimal(normalized.value) != Decimal(values["normalized_value"])
            or tuple(map(Decimal, normalized.rounding_interval)) != tuple(map(Decimal, values["normalized_rounding_interval"]))
            or candidate.unit != unit or Decimal(candidate.value) != converted_reported_interval(token, unit, unit, None)[0]):
        return None
    context = resource_semantic_context(item)
    if context.resource_class != "MINERAL_RESOURCE" or (
        raw.variable == "grade" and sorted(context.treo_members) != REVIEW["source_treo_members"]
    ) or (raw.variable not in {"ore_mt", "grade"} and context.chemical_species != (species,)):
        return None
    return {
        **values, "observation_id": raw.observation_id, "raw_record_id": raw.raw_record_id,
        "selection_id": item.accepted.acceptance_id, "validation_id": item.validation.validation_id,
        "candidate_id": candidate.candidate_id, "anchor_id": anchor.anchor_id,
        "temporal_decision_id": item.temporal_trace["decision_id"], "original_payload_sha256": digest(payload),
    }


def _result(inputs):
    ore, treo, *components = (converted_reported_interval(item["raw_token"], item["raw_unit"], item["normalized_unit"], None) for item in inputs)
    total = tuple(sum(values, Decimal(0)) for values in zip(*components, strict=True))
    if ore[1] <= 0 or total[1] <= 0 or total[2] > treo[1]:
        raise ValueError("REVIEWED_OXIDE_MASS_EXCEEDS_WHOLE_ORE_TREO_BOUNDS")
    value, interval = contained_mass(ore, total, FACTOR)
    return value, list(interval)


def _static_proof(variable):
    formula = shared_formula(variable)
    return {
        **_context(), "schema_version": "census-native-oxide-derivation-assessment-v1", "status": "APPROVED",
        "reason": "EXACT_NATIVE_DRY_WHOLE_ORE_COMPONENT_MASS", "purpose": PURPOSE, "policy_version": POLICY,
        "formula_id": formula["id"], "formula_sha256": formula["sha256"], "formula_registry_sha256": REGISTRY_SHA256,
        "source_review_sha256": SOURCE_REVIEW_SHA256, "dry_basis_review": REVIEW["dry_basis"],
        "resource_category": REVIEW["category"], "oxide_species": list(MEMBERS[variable]),
        "output_variable": variable, "output_unit": "kt", "factor": FACTOR,
    }


def approved_records(inputs, release):
    if (release.release_mode != "FORMAL" or release.validation_status != "PASS"
            or (release.result_fingerprints or {}).get(RELEASE_PIN) != REGISTRY_SHA256):
        return ()
    selected = [item for item in inputs if item.raw.project_id == REVIEW["project_id"]]
    unique = {item.raw.variable: item for item in selected}
    if len(unique) != len(selected) or "ore_mt" not in unique:
        return ()
    base = unique["ore_mt"]
    context = resource_context(base)
    variables = {key for variable in MEMBERS for key in input_variables(variable)}
    valid = {key: _input(item, release) for key, item in unique.items()
             if key in variables and resource_context(item) == context and item.source == base.source and item.scope == base.scope}
    records = []
    for variable, members in MEMBERS.items():
        binding = [valid.get(key) for key in input_variables(variable)]
        if variable in unique or not all(binding) or (variable == "ndpr_kt" and "ndpr_ppm" in unique):
            continue
        value, interval = _result(binding)
        proof = {**_static_proof(variable), "inputs": binding, "release_id": release.release_id,
                 "research_cutoff": release.cutoff, "source_url": base.source.url, "value": value, "rounding_interval": interval}
        proof["assessment_id"] = digest(proof)
        records.append(DerivedValue(
            derived_id=proof["assessment_id"], release_id=release.release_id, project_id=base.raw.project_id,
            scope_id=base.scope.scope_id, variable=variable, value=value, unit="kt", factor=FACTOR,
            formula=shared_formula(variable)["expression"], transform_version=POLICY, material_basis="WHOLE_ORE",
            chemical_basis=members[0] if len(members) == 1 else NDPR_BASIS, denominator_basis="ABSOLUTE_RESOURCE_MASS",
            input_observation_ids=tuple(entry["raw_record_id"] for entry in binding), assessment=proof,
        ))
    return tuple(records)


def verify_assessment(proof):
    try:
        variable = proof["output_variable"]
        return (_equals(proof, _static_proof(variable))
                and proof["assessment_id"] == digest({key: value for key, value in proof.items() if key != "assessment_id"})
                and all(_equals(entry, _input_fields(key)) for entry, key in zip(proof["inputs"], input_variables(variable), strict=True))
                and _result(proof["inputs"]) == (proof["value"], proof["rounding_interval"]))
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
        return False


def validate_component_derivation(store, release, record):
    allowed = approved_records(checked_research_inputs(store, release, purpose="CENSUS"), release)
    if not any(record.to_dict() == item.to_dict() for item in allowed):
        raise ContractViolation("component derivation lacks the approved original formula and governed selections")
