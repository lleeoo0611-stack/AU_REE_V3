"""Release-pinned composition calculations and disclosure predicates."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import json
from pathlib import Path

from . import classified_oxide_mass as classified
from . import component_derivations as native
from .comparability import (
    HEAVY_OXIDE_SPECIES as HEAVY,
    MAGNET_OXIDE_SPECIES as MAGNET,
    SORTED_TOTAL_REO_SPECIES as SPECIES,
    NDPR_SPECIES, NDPR_VARIABLES, normalize_input, reported_ndpr_evidence,
    resource_context, resource_semantic_context,
)
from .observations import digest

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


def exact_numbers(values):
    return tuple(map(Decimal, values))


def proof_quantities(proof):
    return Quantity(*exact_numbers((proof["normalized_value"], *proof["normalized_rounding_interval"])))


def sum_quantities(parts):
    with localcontext() as context:
        bounds = [part.as_tuple() for part in parts]
        context.prec = sum(len(value.as_tuple().digits) + abs(value.adjusted()) for row in bounds for value in row) + 12
        return Quantity(*(sum(column, Decimal(0)) for column in zip(*bounds, strict=True)))


def intervals_overlap(left, right):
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
    if not others or not intervals_overlap(sum_quantities([published, *others]), group):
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
    if not intervals_overlap(sum_quantities([row[0] for row in rows]), tonnage) or any(
        not intervals_overlap(_mass(ore, grade), mass) for ore, grade, mass in rows
    ):
        raise ValueError("BLOCK_TONNAGE_OR_OXIDE_PRECISION_CONFLICT")
    combined = sum_quantities([row[2] for row in rows])
    if not intervals_overlap(combined, total):
        raise ValueError("PUBLISHED_TOTAL_BLOCK_MASS_CONFLICT")
    return combined


def _classified_mass(inputs, context, species):
    if len(inputs) != 2 or len(species) != 1:
        raise ValueError("Classified composition requires the selected ore and total TREO and one exact species")
    ore, grade = inputs
    rows = [(Quantity(*tonnage), Quantity(*treo), {member: Quantity(*bounds) for member, bounds in components.items()})
            for tonnage, treo, components in classified.native_quantities(context[classified.CLASSIFIED_OXIDE_EVIDENCE], species[0])]
    if not intervals_overlap(ore, sum_quantities([tonnage for tonnage, _, _ in rows])):
        raise ValueError("Classified resource ore does not reconcile with the selected resource")
    if not intervals_overlap(_mass(ore, grade), sum_quantities([_mass(tonnage, treo) for tonnage, treo, _ in rows])):
        raise ValueError("Classified resource TREO does not reconcile with the selected resource")
    if any(not intervals_overlap(treo, sum_quantities(components.values())) for _, treo, components in rows):
        raise ValueError("Classified resource oxides do not reconcile with the original category TREO")
    return sum_quantities([_mass(tonnage, components[species[0]]) for tonnage, _, components in rows])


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
    concentration = sum_quantities(concentrations)
    if concentration.upper > treo.upper:
        raise ValueError("OXIDE_PRECISION_EXCEEDS_SELECTED_TREO")
    if group in {"PARTIAL_DISCLOSED_OXIDE_MASS", "PARTIAL_DISCLOSED_OXIDE_SHARE"}:
        if not species or not context.get("exhaustive_original_table_inventory"):
            raise ValueError("EXHAUSTIVE_ORIGINAL_DISCLOSURE_INVENTORY_REQUIRED")
        if set(context.get("missing_members", ())) != set(SPECIES) - set(species):
            raise ValueError("INCOMPLETE_DISCLOSED_AND_MISSING_MEMBER_LEDGER")
    numerator = _mass(ore, concentration)
    return _ratio(numerator, denominator, percent=rule.unit == "%") if ratio else numerator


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
