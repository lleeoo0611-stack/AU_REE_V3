"""Release-pinned Census composition calculations and disclosure predicates."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
from importlib.resources import files
import json
from pathlib import Path
import re

from . import classified_oxide_mass as classified
from . import component_derivations as native
from .comparability import (
    HEAVY_OXIDE_SPECIES as HEAVY,
    MAGNET_OXIDE_SPECIES as MAGNET,
    SORTED_TOTAL_REO_SPECIES as SPECIES,
    NDPR_SPECIES, NDPR_VARIABLES, normalize_input, reported_ndpr_evidence,
    resource_context, resource_semantic_context,
)
from .contracts import ContractViolation, DerivedValue
from .normalization import exact_unit_exponent, reported_interval
from .observations import digest
from .research_inputs import checked_research_inputs

POLICY = "approved-census-composition-formulas-v1"
RELEASE_PIN = "census_composition_formula_registry"
RECEIPT_PIN = RELEASE_PIN + "_sha256"
ASSESSMENT_SCHEMA = "census-composition-formula-assessment-v1"
PURPOSE = "CENSUS_COMPOSITION_DERIVATION"
COUNT_PURPOSE = "CENSUS_CANONICAL_OXIDE_DISCLOSURE_COUNT"
ORE_FACTOR = Decimal("0.001")
OXIDES = {f"{species.lower()}_ppm": species for species in SPECIES}
GROUP_MEMBERS = {
    "COMPLETE_NdPr_MASS": tuple(NDPR_SPECIES),
    "COMPLETE_HREE8_MASS": tuple(HEAVY),
    "COMPLETE_MAGNET4_MASS": tuple(MAGNET),
    "MAGNET_SHARE_MATCHED_TREO": tuple(MAGNET),
    "FOUR_MAGNET_OXIDE_DISCLOSURE": tuple(MAGNET),
}
_SCOPE = ("project_id", "scope_id", "statement_id", "source_sha256", "effective_date")
_DRY = re.compile(r"\b(?:tonnages?|resource estimates?)[^.]{0,80}\bdry (?:tonnage |weight )?basis\b", re.I)
_DRY_UNCERTAIN = re.compile(r"\b(?:whether|not|wet)\b", re.I)
_TRUE_RESOURCE = re.compile(r"(?:JORC)[_ ]2012", re.I)


@dataclass(frozen=True)
class Formula:
    group: str
    outputs: tuple[str, ...]
    expression: str
    unit: str

    @property
    def id(self):
        return {"COMPLETE_NdPr_MASS": "census-complete-ndpr-mass-v1"}.get(
            self.group, "census-" + self.group.lower().replace("_", "-") + "-v1")

    @property
    def spec(self):
        return {"id": self.id, "group": self.group, "outputs": self.outputs, "expression": self.expression,
                "output_unit": self.unit, "required_members": GROUP_MEMBERS.get(self.group, ())}


def _f(group, output, expression, unit="kt"):
    return Formula(group, (output,) if isinstance(output, str) else tuple(output), expression, unit)


_COMPONENT_VARIABLES = tuple(sorted(f"{species.lower()}_kt" for species in SPECIES))
FORMULAS = (
    _f("INDIVIDUAL_OXIDE_MASS", _COMPONENT_VARIABLES, "ore_Mt × oxide_ppm × 0.001"),
    _f("COMPLETE_NdPr_MASS", "ndpr_kt", "ore_Mt × sum(Nd2O3_ppm, Pr6O11_ppm) × 0.001"),
    _f("COMPLETE_HREE8_MASS", "hree8_kt", "ore_Mt × sum(HREE8_ppm) × 0.001"),
    _f("COMPLETE_MAGNET4_MASS", "recalculated_magnet_oxide_kt", "ore_Mt × sum(magnet4_ppm) × 0.001"),
    _f("FOUR_MAGNET_OXIDE_DISCLOSURE", "has_four_magnet_oxides", "all four canonical magnet oxides explicitly disclosed", "boolean"),
    _f("DISCLOSED_CANONICAL_MEMBER_COUNT", "reported_oxide_count", "count(distinct disclosed canonical species)", "count"),
    _f("PARTIAL_DISCLOSED_OXIDE_MASS", "reported_oxide_sum_kt", "ore_Mt × sum(disclosed_oxide_ppm) × 0.001"),
    _f("PARTIAL_DISCLOSED_OXIDE_SHARE", "oxide_sum_over_treo", "disclosed_oxide_mass_kt / selected_contained_TREO_kt", "ratio"),
    _f("MAGNET_SHARE_MATCHED_TREO", "magnet_pct_of_treo", "100 × magnet4_mass_kt / selected_contained_TREO_kt", "%"),
    _f("AGGREGATE_OXIDE_MASS_RECONCILIATION", ("ceo2_kt", "yb2o3_kt"), "reconcile published named group and constituent masses"),
    _f("DISJOINT_BLOCK_OXIDE_MASS_SUM", "y2o3_kt", "sum(reconciled mutually exclusive block oxide masses)"),
    _f("CERIUM_MASS_FROM_PAIRED_TREO_GRADES", "ceo2_kt", "ore_Mt × (TREO_ppm − TREO_ex_CeO2_ppm) × 0.001"),
    _f("REPORTED_NDPR_AGGREGATE_MASS", "ndpr_kt", "ore_Mt × explicitly defined native NdPr oxide ppm × 0.001"),
)
CLASSIFIED_FORMULA = _f(classified.GROUP, _COMPONENT_VARIABLES, classified.EXPRESSION)
_AVAILABLE_FORMULAS = (*FORMULAS, CLASSIFIED_FORMULA)
BY_ID = {formula.id: formula for formula in _AVAILABLE_FORMULAS}
BY_GROUP = {formula.group: formula for formula in _AVAILABLE_FORMULAS}
_BY_COLUMN = {
    row["column_id"]: row["display_name"]
    for row in json.loads(files(__package__).joinpath("census_projection_policy_v1.json").read_bytes())["columns"]
}
COLUMNS = {key: _BY_COLUMN[key] for formula in FORMULAS if formula.unit != "boolean" for key in formula.outputs}
INPUT_CHEMISTRY = {**OXIDES, "grade_ex_ceo2": "TREO-CeO2"}
REGISTRY_SHA256 = digest({
    "schema": POLICY, "formulas": [formula.spec for formula in FORMULAS],
    "precision": "independent-decimal-reported-bounds-v1",
    "disclosure_native_inventory_sha256": native.SOURCE_REVIEW_SHA256,
    "select_single_scope": True, "require_formal_inputs": True,
})


POLICY_V2 = "approved-census-composition-formulas-v2"
REGISTRY_V2_SHA256 = digest({"schema": POLICY_V2, "extends_sha256": REGISTRY_SHA256,
                            "formula": CLASSIFIED_FORMULA.spec, "source_review_sha256": classified.REVIEW_SHA256})
REGISTRIES = {REGISTRY_SHA256: POLICY, REGISTRY_V2_SHA256: POLICY_V2}


def load_policy(path: Path | str) -> dict:
    body = json.loads(Path(path).read_bytes())
    registry = body.get("registry_sha256")
    if registry not in REGISTRIES or body != {"schema_version": REGISTRIES[registry], "registry_sha256": registry}:
        raise ValueError("Census composition formula profile has an unknown registry pin")
    return body


def registered_formula(column, formula_id, registry=REGISTRY_SHA256):
    rule = BY_ID.get(formula_id)
    if (registry in REGISTRIES and rule and (rule != CLASSIFIED_FORMULA or registry == REGISTRY_V2_SHA256)
            and any(COLUMNS.get(output) == column for output in rule.outputs)):
        return {**rule.spec, "sha256": digest(rule.spec)}
    return None


@dataclass(frozen=True)
class Quantity:
    point: Decimal
    lower: Decimal
    upper: Decimal

    def __post_init__(self):
        if not all(value.is_finite() for value in (self.point, self.lower, self.upper)) or not (
            Decimal(0) <= self.lower <= self.point <= self.upper
        ):
            raise ValueError("NONFINITE_OR_UNORDERED_REPORTED_INTERVAL")

    def as_tuple(self):
        return self.point, self.lower, self.upper


def _numbers(values):
    return tuple(map(Decimal, values))


def _quantities(proof):
    return Quantity(*_numbers((proof["normalized_value"], *proof["normalized_rounding_interval"])))


def _sum(parts):
    with localcontext() as context:
        bounds = [part.as_tuple() for part in parts]
        context.prec = sum(len(value.as_tuple().digits) + abs(value.adjusted()) for row in bounds for value in row) + 12
        return Quantity(*(sum(column, Decimal(0)) for column in zip(*bounds, strict=True)))


def _overlap(left, right):
    return left.lower <= right.upper and right.lower <= left.upper


def _mass(ore, concentration):
    if ore.lower <= 0:
        raise ValueError("POSITIVE_ORE_BOUNDS_REQUIRED")
    with localcontext() as context:
        context.prec = sum(len(value.as_tuple().digits) for value in (*ore.as_tuple(), *concentration.as_tuple())) + 12
        return Quantity(*(a * b * ORE_FACTOR for a, b in zip(ore.as_tuple(), concentration.as_tuple(), strict=True)))


def _ratio(numerator, denominator, *, percent):
    if denominator.lower <= 0 or numerator.lower > denominator.upper:
        raise ValueError("INCOMPATIBLE_OR_NONPOSITIVE_FORMAL_TREO_DENOMINATOR")
    scale = Decimal(100 if percent else 1)
    with localcontext() as context:
        context.prec = 40
        point = scale * numerator.point / denominator.point
        context.rounding = ROUND_FLOOR
        lower = scale * numerator.lower / denominator.upper
        context.rounding = ROUND_CEILING
        upper = scale * numerator.upper / denominator.lower
    return Quantity(point, lower, upper)


def _reconcile_aggregate(parts, context):
    if not context.get("exact_printed_component_species") or not context.get("same_named_group_population"):
        raise ValueError("ORIGINAL_UNAMBIGUOUS_GROUP_AND_COMPONENT_EVIDENCE_REQUIRED")
    published, group, *others = parts
    if not others or not _overlap(_sum([published, *others]), group):
        raise ValueError("PUBLISHED_GROUP_COMPONENT_MASS_RECONCILIATION_FAILED")
    return published


def _reconcile_blocks(parts, context):
    blocks = context.get("blocks", ())
    if len(blocks) < 2 or len(set(blocks)) != len(blocks) or not context.get("exhaustive_mutually_exclusive_block_scope"):
        raise ValueError("EXACT_EXHAUSTIVE_DISJOINT_BLOCKS_REQUIRED")
    tonnage, total, *triples = parts
    if len(triples) != 3 * len(blocks):
        raise ValueError("BLOCK_ORE_GRADE_AND_PUBLISHED_MASS_REQUIRED")
    rows = list(zip(triples[::3], triples[1::3], triples[2::3], strict=True))
    if not _overlap(_sum([row[0] for row in rows]), tonnage) or any(
        not _overlap(_mass(ore, grade), mass) for ore, grade, mass in rows
    ):
        raise ValueError("BLOCK_TONNAGE_OR_OXIDE_PRECISION_CONFLICT")
    combined = _sum([row[2] for row in rows])
    if not _overlap(combined, total):
        raise ValueError("PUBLISHED_TOTAL_BLOCK_MASS_CONFLICT")
    return combined


def _classified_mass(inputs, context, species):
    if len(inputs) != 2 or len(species) != 1:
        raise ValueError("Classified composition requires the selected ore and total TREO and one exact species")
    ore, grade = inputs
    rows = [(Quantity(*tonnage), Quantity(*treo), {member: Quantity(*bounds) for member, bounds in components.items()})
            for tonnage, treo, components in classified.native_quantities(context[classified.CLASSIFIED_OXIDE_EVIDENCE], species[0])]
    if not _overlap(ore, _sum([tonnage for tonnage, _, _ in rows])):
        raise ValueError("Classified resource ore does not reconcile with the selected resource")
    if not _overlap(_mass(ore, grade), _sum([_mass(tonnage, treo) for tonnage, treo, _ in rows])):
        raise ValueError("Classified resource TREO does not reconcile with the selected resource")
    if any(not _overlap(treo, _sum(components.values())) for _, treo, components in rows):
        raise ValueError("Classified resource oxides do not reconcile with the original category TREO")
    return _sum([_mass(tonnage, components[species[0]]) for tonnage, _, components in rows])


def evaluate_formula(group, inputs, *, context):
    """Evaluate normalized source quantities after enforcing formula-specific evidence roles."""
    rule = BY_GROUP[group]
    species = tuple(context.get("included_members", ()))
    if len(set(species)) != len(species) or not set(species) <= set(SPECIES):
        raise ValueError("DUPLICATE_OR_NONCANONICAL_DISCLOSED_MEMBER")
    if required := GROUP_MEMBERS.get(group):
        if set(required) != set(species):
            raise ValueError("COMPLETE_OXIDE_MEMBER_SET_REQUIRED")
    if rule.unit == "boolean":
        return True
    if rule.unit == "count":
        if not species or not context.get("exhaustive_original_table_inventory"):
            raise ValueError("EXHAUSTIVE_ORIGINAL_DISCLOSURE_INVENTORY_REQUIRED")
        count = Decimal(len(species))
        return Quantity(count, count, count)
    if group == "AGGREGATE_OXIDE_MASS_RECONCILIATION":
        return _reconcile_aggregate(inputs, context)
    if group == "DISJOINT_BLOCK_OXIDE_MASS_SUM":
        return _reconcile_blocks(inputs, context)
    if group == classified.GROUP:
        return _classified_mass(inputs, context, species)
    ore, treo, *concentrations = inputs
    if group == "CERIUM_MASS_FROM_PAIRED_TREO_GRADES":
        if set(species) != {"CeO2"} or len(concentrations) != 1 or not context.get("sole_source_definition_difference_is_ceo2"):
            raise ValueError("EXACT_PAIRED_TREO_DEFINITIONS_REQUIRED")
        ex, = concentrations
        concentrations = [Quantity(treo.point - ex.point, treo.lower - ex.upper, treo.upper - ex.lower)]
    if group == "REPORTED_NDPR_AGGREGATE_MASS":
        if set(species) != set(NDPR_SPECIES) or len(concentrations) != 1 or not context.get("exact_reported_ndpr_oxide_definition"):
            raise ValueError("ORIGINAL_ND2O3_PR6O11_AGGREGATE_DEFINITION_REQUIRED")
    ratio = group in {"PARTIAL_DISCLOSED_OXIDE_SHARE", "MAGNET_SHARE_MATCHED_TREO"}
    if ratio:
        if len(concentrations) < 2 or not context.get("formal_positive_treo_mass"):
            raise ValueError("FORMALLY_SELECTED_POSITIVE_TREO_MASS_REQUIRED")
        denominator, *concentrations = concentrations
    if not concentrations:
        raise ValueError("ORIGINAL_OXIDE_QUANTITIES_REQUIRED")
    quantities_per_member = {"INDIVIDUAL_OXIDE_MASS", "PARTIAL_DISCLOSED_OXIDE_MASS", "PARTIAL_DISCLOSED_OXIDE_SHARE",
                             *GROUP_MEMBERS}
    if group in quantities_per_member and (
        len(concentrations) != len(species) or group == "INDIVIDUAL_OXIDE_MASS" and len(species) != 1
    ):
        raise ValueError("EXACT_QUANTITY_CARDINALITY_FOR_DECLARED_MEMBERS_REQUIRED")
    concentration = _sum(concentrations)
    if concentration.upper > treo.upper:
        raise ValueError("OXIDE_PRECISION_EXCEEDS_SELECTED_TREO")
    if group in {"PARTIAL_DISCLOSED_OXIDE_MASS", "PARTIAL_DISCLOSED_OXIDE_SHARE"}:
        if not species or not context.get("exhaustive_original_table_inventory"):
            raise ValueError("EXHAUSTIVE_ORIGINAL_DISCLOSURE_INVENTORY_REQUIRED")
        if set(context.get("missing_members", ())) != set(SPECIES) - set(species):
            raise ValueError("INCOMPLETE_DISCLOSED_AND_MISSING_MEMBER_LEDGER")
    numerator = _mass(ore, concentration)
    return _ratio(numerator, denominator, percent=rule.unit == "%") if ratio else numerator


def _text(value):
    return format(value, "f")


def _bounds(token, unit, target, significant_figures=None):
    shift = exact_unit_exponent(unit, target)
    values = reported_interval(token, significant_figures=significant_figures)
    return Quantity(*(Decimal((value.as_tuple().sign, value.as_tuple().digits, value.as_tuple().exponent + shift))
                      for value in values))


def _valid_input(item, release):
    raw, score, source, anchor = item.raw, item.validation, item.source, item.anchor
    payload = json.loads(raw.original_payload)
    qualification = resource_semantic_context(item)
    return (raw.observation_role == "HISTORICAL_MEASUREMENT" and raw.status == "REPORTED"
            and item.accepted.release_id == release.release_id and score.outcome == "VALIDATED"
            and item.temporal_trace.get("status") == "ELIGIBLE"
            and item.temporal_trace.get("decision_id") in release.temporal_decision_ids
            and raw.scope_id == item.scope.scope_id
            and raw.material_basis == item.candidate.material_basis == "WHOLE_ORE"
            and (raw.source_sha, raw.source_key, raw.anchor_id) == (source.sha256, source.source_key, anchor.anchor_id)
            and (anchor.source_sha, anchor.source_key) == (source.sha256, source.source_key)
            and bool(anchor.page and anchor.table and anchor.row and anchor.column and anchor.locator and anchor.quote)
            and raw.raw_value is not None and raw.raw_unit is not None
            and _TRUE_RESOURCE.fullmatch(payload.get("reporting_standard") or "")
            and qualification.resource_class == "MINERAL_RESOURCE"
            and all(field is not None for field in resource_context(item)))


def _input_proof(item, target):
    raw, anchor = item.raw, item.anchor
    payload = json.loads(raw.original_payload)
    native_table = payload.get("native_table_binding", {})
    significant = native_table.get("reported_significant_figures")
    raw_interval = _bounds(raw.raw_value, raw.raw_unit, raw.raw_unit, significant)
    quantity = _bounds(raw.raw_value, raw.raw_unit, target, significant)
    normalized = normalize_input(item, target)
    governed = _bounds(raw.raw_value, raw.raw_unit, item.candidate.unit, significant)
    if (Decimal(item.candidate.value) != governed.point or not normalized.verify() or normalized.status != "NORMALIZED"
            or _numbers((normalized.value, *normalized.rounding_interval)) != quantity.as_tuple()):
        raise ValueError("NORMALIZATION_OR_INTERVAL_NOT_REPLAYABLE")
    keys = item.lineage()
    del keys["temporal_decision"]
    return {**keys, "variable": raw.variable, "raw_token": raw.raw_value, "raw_unit": raw.raw_unit,
            "raw_rounding_interval": [_text(raw_interval.lower), _text(raw_interval.upper)],
            "native_significant_figures": significant,
            "normalized_unit": target, "normalized_value": _text(quantity.point),
            "normalized_rounding_interval": [_text(quantity.lower), _text(quantity.upper)],
            "material_basis": raw.material_basis, "chemical_basis": raw.chemical_basis,
            "denominator_basis": raw.denominator_basis,
            "physical_page": anchor.page, "table": anchor.table, "row": anchor.row, "column": anchor.column,
            "locator": anchor.locator, "temporal_decision_id": item.temporal_trace["decision_id"],
            "statement_id": raw.statement_id, "effective_date": raw.effective_date,
            "original_payload_sha256": digest(payload)}


def _bound(item, target):
    if item is not None:
        try:
            return _input_proof(item, target)
        except (ArithmeticError, KeyError, ValueError):
            return None
    return None


def _row(item):
    return item.anchor.page, item.anchor.table, item.anchor.row, " ".join(item.anchor.quote.split())


def _native_reviewed(base, release):
    return ((release.result_fingerprints or {}).get(native.RELEASE_PIN) == native.REGISTRY_SHA256
            and (base.raw.project_id, base.raw.scope_id, base.raw.statement_id, base.source.sha256) ==
            (native.REVIEW["project_id"], native.REVIEW["scope_id"], native.REVIEW["statement_id"],
             native.REVIEW["source_sha256"]))


def _dry_witness(item):
    evidence = json.loads(item.raw.original_payload).get("statement_context", ())
    return next((quote for quote in evidence if isinstance(quote.get("physical_page"), int)
                 and _DRY.search(quote.get("quote", "")) and not _DRY_UNCERTAIN.search(quote["quote"])), None)


def _member(item, species):
    return (item.raw.chemical_basis == item.candidate.chemical_basis == species
            and item.raw.denominator_basis == item.candidate.denominator_basis == "WHOLE_ORE"
            and tuple(resource_semantic_context(item).chemical_species) == (species,)
            and item.anchor.column.casefold() == species.casefold())


def _companion_matches(publication, members, reviewed):
    """Allow reviewed companion tables only for the exact original scope."""
    return all(_row(member) == _row(publication) or (
        reviewed and (member.anchor.page, member.anchor.table, member.anchor.row) == (6, "Table 5", "Total")
        and " ".join(member.anchor.quote.split()) == native.REVIEW["composition_row"]
    ) for member in members.values())


def _native_inventory(reviewed):
    if reviewed:
        return {
            "source_review_sha256": native.SOURCE_REVIEW_SHA256, "physical_page": 6, "table": "Table 5", "row": "Total",
            "quote": native.REVIEW["composition_row"], "included_members": sorted(native.TOKENS),
            "missing_members": [],
        }
    return None


def _selected_components(by_variable, grade, reviewed):
    declared = set(resource_semantic_context(grade).treo_members)
    rows = {species: by_variable[key] for key, species in OXIDES.items()
            if key in by_variable and species in declared and _member(by_variable[key], species)}
    if not _companion_matches(grade, rows, reviewed):
        return {}
    return {species: proof for species, item in rows.items() if (proof := _bound(item, "ppm")) is not None}


def _assessment(rule, output, proof, source, registry):
    context = source["formula_context"]
    value = evaluate_formula(rule.group, [_quantities(item) for item in proof], context=context)
    if rule.unit == "boolean":
        raise ValueError("Boolean formula requires the typed disclosure projection")
    assessment = {
        **source, "schema_version": ASSESSMENT_SCHEMA, "policy_version": REGISTRIES[registry], "status": "APPROVED",
        "reason": "EXACT_ORIGINAL_SELECTED_CENSUS_FORMULA",
        "purpose": COUNT_PURPOSE if rule.unit == "count" else PURPOSE,
        "formula_id": rule.id, "formula_sha256": digest(rule.spec), "formula_registry_sha256": registry,
        "output_variable": output, "output_unit": rule.unit, "factor": _text(ORE_FACTOR) if rule.unit == "kt" else "1",
        "value": _text(value.point), "rounding_interval": [_text(value.lower), _text(value.upper)], "inputs": proof,
    }
    assessment["assessment_id"] = digest(assessment)
    return assessment


def _record(rule, output, proof, source, registry):
    assessment = _assessment(rule, output, proof, source, registry)
    members = source["formula_context"]["included_members"]
    basis = "+".join(members)
    if rule.unit == "count":
        basis, denominator = "CANONICAL_REO15_DISCLOSURE", "DISCLOSED_SPECIES_COUNT"
    elif rule.unit in {"ratio", "%"}:
        denominator = "MATCHED_CONTAINED_TREO"
    else:
        denominator = "ABSOLUTE_RESOURCE_MASS"
    return DerivedValue(
        derived_id=assessment["assessment_id"], release_id=assessment["release_id"],
        project_id=assessment["project_id"], scope_id=assessment["scope_id"], variable=output,
        value=assessment["value"], unit=assessment["output_unit"], factor=assessment["factor"], formula=rule.expression,
        transform_version=REGISTRIES[registry], denominator_basis=denominator, material_basis="WHOLE_ORE", chemical_basis=basis,
        input_observation_ids=tuple(item["raw_record_id"] for item in proof), assessment=assessment,
    )


def _proof_context(item, release, dry):
    raw = item.raw
    return {
        "project_id": raw.project_id, "scope_id": raw.scope_id, "statement_id": raw.statement_id,
        "source_sha256": item.source.sha256, "source_url": item.source.url, "source_key": item.source.source_key,
        "effective_date": raw.effective_date, "publication_date": raw.reported_publication_date,
        "resource_category": raw.category, "research_cutoff": release.cutoff, "release_id": release.release_id,
        "cutoff": [value if isinstance(value, str) else _text(value) for value in resource_context(item)[-3:]],
        "dry_basis_review": dry,
    }


def _options(prec, disclosure, inventory, bad):
    yield "INDIVIDUAL_OXIDE_MASS", [
        (f"{species.lower()}_kt", (species,), [value], {})
        for species, value in sorted(disclosure.items()) if species not in bad
    ]
    for group, species in GROUP_MEMBERS.items():
        if group == "FOUR_MAGNET_OXIDE_DISCLOSURE":
            continue
        if set(species) <= disclosure.keys() and not set(species) & bad:
            operation = BY_GROUP[group]
            extra = {"formal_positive_treo_mass": True} if group == "MAGNET_SHARE_MATCHED_TREO" else {}
            if not extra or prec is not None:
                values = [disclosure[key] for key in species]
                if extra:
                    values.insert(0, prec)
                yield group, [(operation.outputs[0], species, values, extra)]
    if inventory is not None and set(inventory["included_members"]) == disclosure.keys() and not bad:
        members = tuple(inventory["included_members"])
        values = [disclosure[key] for key in members]
        extra = {"exhaustive_original_table_inventory": True, "missing_members": inventory["missing_members"],
                 "inventory_evidence": inventory}
        yield "PARTIAL_DISCLOSED_OXIDE_MASS", [("reported_oxide_sum_kt", members, values, extra)]
        if prec is not None:
            yield "PARTIAL_DISCLOSED_OXIDE_SHARE", [("oxide_sum_over_treo", members, [prec, *values],
                                                    {**extra, "formal_positive_treo_mass": True})]


def _is_native_total(item):
    """Use the original label to restrict paired chemical readings to a total row."""
    return bool(re.search(r"\btotal\b", item.anchor.row, re.I))


def _paired_source_grade(items, grade):
    ex = items.get("grade_ex_ceo2")
    declared = set(resource_semantic_context(grade).treo_members)
    if (ex is None or ex.raw.chemical_basis != ex.candidate.chemical_basis
            or ex.raw.chemical_basis not in {"TREO-CeO2", "TREO_EXCL_CEO2"}
            or ex.raw.denominator_basis != ex.candidate.denominator_basis or ex.raw.denominator_basis != "WHOLE_ORE"
            or not _is_native_total(grade) or _row(ex) != _row(grade) or "CeO2" not in declared
            or set(resource_semantic_context(ex).treo_members) != declared - {"CeO2"}):
        return None
    return _bound(ex, "ppm")


def _named_source_ndpr(items, grade):
    candidates = [items[key] for key in NDPR_VARIABLES if key in items]
    if len(candidates) != 1:
        return None
    candidate, = candidates
    definition = reported_ndpr_evidence(candidate)
    proof = _bound(candidate, "ppm")
    if proof is None or definition is None or _row(grade) != _row(candidate):
        return None
    return proof, definition


def _additional_cases(items, grade, selected, conflicts):
    excluded = {"CeO2"} & conflicts
    if "CeO2" not in selected and not excluded and (grade_ex := _paired_source_grade(items, grade)) is not None:
        yield ("CERIUM_MASS_FROM_PAIRED_TREO_GRADES", "ceo2_kt", ("CeO2",), [grade_ex],
               {"sole_source_definition_difference_is_ceo2": True})
    if not set(NDPR_SPECIES) & conflicts and (reported := _named_source_ndpr(items, grade)) is not None:
        proof, definition = reported
        yield ("REPORTED_NDPR_AGGREGATE_MASS", "ndpr_kt", NDPR_SPECIES, [proof],
               {"exact_reported_ndpr_oxide_definition": definition})


def _classified_candidates(grade, registry):
    if registry != REGISTRY_V2_SHA256:
        return []
    evidence = json.loads(grade.raw.original_payload).get(classified.CLASSIFIED_OXIDE_EVIDENCE)
    review = classified.REVIEWS.get(grade.source.sha256)
    if not isinstance(evidence, dict) or not review or (grade.raw.project_id, grade.scope.name, grade.raw.effective_date,
                                                         grade.raw.category) != (
        review["project_id"], review["scope"], review["effective_date"], review["category"],
    ) or evidence.get("source_sha256") != grade.source.sha256:
        return []
    return [(classified.GROUP, f"{member.lower()}_kt", (member,), [], {classified.CLASSIFIED_OXIDE_EVIDENCE: evidence})
            for member in classified.MEMBERS if member in resource_semantic_context(grade).treo_members]


def _approved_bundle(by_variable, release, precedence, registry):
    if not {"ore_mt", "grade"} <= by_variable.keys():
        return ()
    ore, grade = (by_variable[key] for key in ("ore_mt", "grade"))
    if (ore.raw.chemical_basis != "TREO" or grade.raw.chemical_basis != "TREO"
            or grade.raw.denominator_basis != "WHOLE_ORE" or _row(ore) != _row(grade)):
        return ()
    native_source = _native_reviewed(grade, release)
    category_cases = _classified_candidates(grade, registry)
    dry = native.REVIEW["dry_basis"] if native_source else _dry_witness(ore) or _dry_witness(grade)
    if dry is None and category_cases:
        dry = category_cases[0][-1][classified.CLASSIFIED_OXIDE_EVIDENCE]["dry_basis_witness"]
    if dry is None:
        return ()
    ore_proof, grade_proof = _bound(ore, "Mt"), _bound(grade, "ppm")
    if ore_proof is None or grade_proof is None:
        return ()
    source = _proof_context(grade, release, dry)
    disclosure = _selected_components(by_variable, grade, native_source)
    inventory = _native_inventory(native_source)
    conflicts = set(native.HELD) if native_source else set()
    output = []
    if inventory is not None and set(disclosure) >= set(MAGNET):
        context = {"included_members": inventory["included_members"], "missing_members": inventory["missing_members"],
                   "exhaustive_original_table_inventory": True, "inventory_evidence": inventory}
        output.append(_record(BY_GROUP["DISCLOSED_CANONICAL_MEMBER_COUNT"], "reported_oxide_count",
                              [grade_proof, *[disclosure[key] for key in sorted(MAGNET)]],
                              {**source, "formula_context": context}, registry))
    denominator = by_variable.get("contained_treo_kt")
    contained = (_bound(denominator, "kt") if denominator is not None and denominator.raw.chemical_basis == "TREO"
                 and _row(grade) == _row(denominator) else None)
    aggregate = _named_source_ndpr(by_variable, grade)
    if any(key in by_variable for key in NDPR_VARIABLES) and set(NDPR_SPECIES) <= disclosure.keys():
        pair = _sum([_quantities(disclosure[key]) for key in NDPR_SPECIES])
        if aggregate is None or not _overlap(pair, _quantities(aggregate[0])):
            conflicts.update(NDPR_SPECIES)
    cases = [(group, *case) for group, choices in _options(contained, disclosure, inventory, conflicts)
             for case in choices]
    for special in (*_additional_cases(by_variable, grade, disclosure, conflicts), *category_cases):
        if not any(existing[1] == special[1] for existing in cases):
            cases.append(special)
    for group, variable, species, values, extra in cases:
        if variable in precedence or variable in by_variable:
            continue
        context = {"included_members": list(species), **extra}
        try:
            output.append(_record(BY_GROUP[group], variable, [ore_proof, grade_proof, *values],
                                  {**source, "formula_context": context}, registry))
        except (ArithmeticError, KeyError, TypeError, ValueError):
            continue
    return tuple(output)


def approved_records(inputs, release):
    registry = (release.result_fingerprints or {}).get(RELEASE_PIN)
    if release.release_mode != "FORMAL" or release.validation_status != "PASS" or registry not in REGISTRIES:
        return ()
    edition_projects = defaultdict(lambda: defaultdict(list))
    for item in inputs:
        if _valid_input(item, release):
            key = item.raw.project_id, item.temporal_trace["decision_id"], resource_context(item)
            edition_projects[key][item.raw.variable].append(item)
    precedence = defaultdict(set)
    for item in native.approved_records(inputs, release):
        precedence[item.project_id].add(item.variable)
    options = defaultdict(list)
    for scoped in edition_projects.values():
        if any(len(items) != 1 for items in scoped.values()):
            continue
        bound = {key: items[0] for key, items in scoped.items()}
        project = next(iter(bound.values())).raw.project_id
        for record in _approved_bundle(bound, release, precedence[project], registry):
            options[(record.project_id, record.variable)].append(record)
    return tuple(items[0] for _, items in sorted(options.items()) if len(items) == 1)


def verify_assessment(proof):
    try:
        rule = BY_ID[proof["formula_id"]]
        registry = proof["formula_registry_sha256"]
        if (registry not in REGISTRIES or proof["output_variable"] not in rule.outputs
                or rule == CLASSIFIED_FORMULA and registry != REGISTRY_V2_SHA256):
            return False
        inputs = proof["inputs"]
        if not valid_input_variables(rule.id, proof["output_variable"], [item["variable"] for item in inputs]):
            return False
        for part in inputs:
            rounding = _bounds(part["raw_token"], part["raw_unit"], part["normalized_unit"], part["native_significant_figures"])
            if rounding != _quantities(part) or any(part[key] != proof[key] for key in _SCOPE):
                return False
        if len({item["observation_id"] for item in inputs}) != len(inputs):
            return False
        formula_context = proof["formula_context"]
        if formula_context.get("exhaustive_original_table_inventory") and (
            formula_context.get("inventory_evidence") != _native_inventory(True)
            or proof["source_sha256"] != native.REVIEW["source_sha256"]
            or proof["statement_id"] != native.REVIEW["statement_id"]
        ):
            return False
        if rule == CLASSIFIED_FORMULA:
            evidence = formula_context[classified.CLASSIFIED_OXIDE_EVIDENCE]
            review = classified.REVIEWS[proof["source_sha256"]]
            if (evidence["source_sha256"] != proof["source_sha256"]
                    or [proof["project_id"], proof["effective_date"], proof["resource_category"], proof["cutoff"]] !=
                    [review["project_id"], review["effective_date"], review["category"], review["cutoff"]]
                    or formula_context["included_members"] != [next(member for member in classified.MEMBERS
                                                                     if member.lower() + "_kt" == proof["output_variable"])]):
                return False
        source = {key: proof[key] for key in (
            *_SCOPE, "source_url", "source_key", "publication_date", "resource_category", "research_cutoff",
            "release_id", "cutoff", "dry_basis_review", "formula_context",
        )}
        return proof == _assessment(rule, proof["output_variable"], inputs, source, registry)
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
        return False


def validate_derivation(store, release, record):
    allowed = approved_records(checked_research_inputs(store, release, purpose="CENSUS"), release)
    if record not in allowed:
        raise ContractViolation("Census composition calculation lacks current eligible source and formula lineage")


def persist_census_composition(store, release):
    if (release.result_fingerprints or {}).get(RELEASE_PIN) not in REGISTRIES:
        return ()
    records = approved_records(checked_research_inputs(store, release, purpose="CENSUS"), release)
    for record in records:
        store.add(record)
    return records


def checked_derivations(store, release):
    records = tuple(record for record in store.derivations_for_release(release.release_id)
                    if (record.assessment or {}).get("schema_version") == ASSESSMENT_SCHEMA)
    if not records:
        return ()
    allowed = approved_records(checked_research_inputs(store, release, purpose="CENSUS"), release)
    for record in records:
        if record not in allowed or store.derivation_input_keys(record.derived_id) != record.input_observation_ids:
            raise ContractViolation("Stored Census composition calculation differs from governed source inputs")
    return records


def valid_input_count(formula_id, count):
    """Screen a projection before its exact input lineage is available."""
    rule = BY_ID[formula_id]
    group = rule.group
    if group == "DISCLOSED_CANONICAL_MEMBER_COUNT":
        return count == 1 + len(MAGNET)
    if group == "INDIVIDUAL_OXIDE_MASS":
        return count == 3
    if group == classified.GROUP:
        return count == 2
    if members := GROUP_MEMBERS.get(group):
        return count == len(members) + (3 if group == "MAGNET_SHARE_MATCHED_TREO" else 2)
    if group == "PARTIAL_DISCLOSED_OXIDE_MASS":
        return 3 <= count <= 2 + len(SPECIES)
    if group == "PARTIAL_DISCLOSED_OXIDE_SHARE":
        return 4 <= count <= 3 + len(SPECIES)
    if group in {"CERIUM_MASS_FROM_PAIRED_TREO_GRADES", "REPORTED_NDPR_AGGREGATE_MASS"}:
        return count == 3
    if group == "AGGREGATE_OXIDE_MASS_RECONCILIATION":
        return count >= 3
    if group == "DISJOINT_BLOCK_OXIDE_MASS_SUM":
        return count >= 8 and (count - 2) % 3 == 0
    return False


def valid_input_variables(formula_id, output, values):
    """Verify ordered observation quantity roles, including variable member counts."""
    if not valid_input_count(formula_id, len(values)) or len(set(values)) != len(values):
        return False
    rule = BY_ID[formula_id]
    group = rule.group
    if output not in rule.outputs:
        return False
    if group == "DISCLOSED_CANONICAL_MEMBER_COUNT":
        return values[0] == "grade" and tuple(values[1:]) == tuple(f"{key.lower()}_ppm" for key in sorted(MAGNET))
    if group == "INDIVIDUAL_OXIDE_MASS":
        return tuple(values) == ("ore_mt", "grade", output.removesuffix("_kt") + "_ppm")
    if group == classified.GROUP:
        return tuple(values) == ("ore_mt", "grade")
    if members := GROUP_MEMBERS.get(group):
        base = ("ore_mt", "grade", "contained_treo_kt") if group == "MAGNET_SHARE_MATCHED_TREO" else ("ore_mt", "grade")
        return tuple(values) == (*base, *(f"{key.lower()}_ppm" for key in members))
    if group in {"PARTIAL_DISCLOSED_OXIDE_MASS", "PARTIAL_DISCLOSED_OXIDE_SHARE"}:
        base = ("ore_mt", "grade", "contained_treo_kt") if group == "PARTIAL_DISCLOSED_OXIDE_SHARE" else ("ore_mt", "grade")
        return tuple(values[:len(base)]) == base and set(values[len(base):]) <= OXIDES.keys()
    if group == "CERIUM_MASS_FROM_PAIRED_TREO_GRADES":
        return tuple(values) == ("ore_mt", "grade", "grade_ex_ceo2")
    if group == "REPORTED_NDPR_AGGREGATE_MASS":
        return tuple(values[:2]) == ("ore_mt", "grade") and values[2] in {"ndpr_ppm", "reported_resource_ndpr_ppm"}
    # The two mass-reconciliation forms use versioned original roles that do
    # not share the concentration-column schema. Their counters are checked
    # only with the separately paired source row proof.
    return group in {"AGGREGATE_OXIDE_MASS_RECONCILIATION", "DISJOINT_BLOCK_OXIDE_MASS_SUM"}


def historical_recipe(target, *, registry=REGISTRY_SHA256):
    """Identify a registered use from a frozen method and its Census target."""
    method, field = target["historical_method"], target["column_id"]
    if method == "SUM_COMPLETE_MATCHED_OXIDE_SET":
        group = {"has_four_magnet_oxides": "FOUR_MAGNET_OXIDE_DISCLOSURE", "ndpr_kt": "COMPLETE_NdPr_MASS",
                 "hree8_kt": "COMPLETE_HREE8_MASS", "recalculated_magnet_oxide_kt": "COMPLETE_MAGNET4_MASS"}.get(field)
    else:
        group = {
            "ORE_MT_X_OXIDE_PPM_X_0_001": "INDIVIDUAL_OXIDE_MASS",
            "COUNT_CANONICAL_INDIVIDUAL_OXIDES": "DISCLOSED_CANONICAL_MEMBER_COUNT",
            "SUM_AVAILABLE_MATCHED_OXIDES_NOT_TOTAL_RESOURCE": "PARTIAL_DISCLOSED_OXIDE_MASS",
            "AVAILABLE_OXIDE_SUM_DIVIDED_BY_MATCHED_TREO": "PARTIAL_DISCLOSED_OXIDE_SHARE",
            "SOURCE_TREO_PLUS_Y_MINUS_CE2O3_PLUS_CEO2": "MAGNET_SHARE_MATCHED_TREO",
            "SUM_SAME_CUTOFF_CATEGORY_OXIDE_MASSES": classified.GROUP if registry == REGISTRY_V2_SHA256 else None,
            "RECONCILED_AGGREGATE_OXIDE_RESIDUAL_KT": "AGGREGATE_OXIDE_MASS_RECONCILIATION",
            "SUM_RECONCILED_RESOURCE_BLOCK_MASSES": "DISJOINT_BLOCK_OXIDE_MASS_SUM",
            "DERIVED_SAME_ROW_TREO_MINUS_TREO_EX_CEO2_X_MATCHED_ORE_MT_X_0_001": "CERIUM_MASS_FROM_PAIRED_TREO_GRADES",
            "SOURCE_COMBINED_NDPR_OXIDE_PPM_X_ORE_MT": "REPORTED_NDPR_AGGREGATE_MASS",
        }.get(method)
    formula = BY_GROUP.get(group)
    return formula if formula and field in formula.outputs else None


def required_candidate_operands(formula, output):
    group = formula.group
    ore = ("ore_mt", "grade")
    if group == "INDIVIDUAL_OXIDE_MASS":
        return (*ore, output.removesuffix("_kt") + "_ppm")
    if group == classified.GROUP:
        return (*ore, "exhaustive_category_ore_and_native_species_ppm")
    if members := GROUP_MEMBERS.get(group):
        members = tuple(f"{key.lower()}_ppm" for key in members)
        if formula.unit == "boolean":
            return members
        if formula.unit == "%":
            return (*ore, "contained_treo_kt", *members)
        return (*ore, *members)
    return {
        "DISCLOSED_CANONICAL_MEMBER_COUNT": ("any_disclosed_oxide", "exhaustive_original_table_inventory"),
        "PARTIAL_DISCLOSED_OXIDE_MASS": (*ore, "any_disclosed_oxide", "exhaustive_original_table_inventory"),
        "PARTIAL_DISCLOSED_OXIDE_SHARE": (*ore, "contained_treo_kt", "any_disclosed_oxide", "exhaustive_original_table_inventory"),
        "CERIUM_MASS_FROM_PAIRED_TREO_GRADES": (*ore, "grade_ex_ceo2", "sole_source_definition_difference_is_ceo2"),
        "REPORTED_NDPR_AGGREGATE_MASS": (*ore, "reported_ndpr_ppm", "explicit_ndpr_oxide_group_definition"),
        "AGGREGATE_OXIDE_MASS_RECONCILIATION": ("exact_printed_component_species", "published_named_group_mass",
                                               "all_other_member_masses"),
        "DISJOINT_BLOCK_OXIDE_MASS_SUM": ("block_ore_tonnages", "block_grade_reconciliation",
                                        "exhaustive_mutually_exclusive_block_scope", "block_masses"),
    }[group]
