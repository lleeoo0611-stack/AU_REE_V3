"""Propose resource selections under the existing Census and MCDA policies."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json

from .comparability import TOTAL_REO_15, inventory_range, reported_inventory_bounds
from .normalization import reported_interval
from .observations import CATEGORY, digest
from .research_inputs import CENSUS_RESOURCE_RULE, CENSUS_RESOURCE_USE, MCDA_RESOURCE_USE, RESOURCE_RULE
from .resource_basis import replay_heavy_mineral_grade, verified_yttrium_exclusion
from .resource_context import BoundStatement, Measurement
from .resource_adjudication import cutoff_identity
from .resource_measurements import ResourceCell, ResourceStatement
from .resource_policy import CERIUM_EXCLUDED_ANALYTE, INFERRED_ONLY, LINKED_RESOURCE_RULES, NON_TREO_CUTOFF_ANALYTES

_CENSUS_FIELDS = frozenset(("ore_mt", "grade"))
_RESOURCE_CATEGORIES = {CATEGORY, "INDICATED_INFERRED_TOTAL", "MEASURED_INDICATED_TOTAL"}
_NATIVE_FORMAL_USES = {CENSUS_RESOURCE_USE, MCDA_RESOURCE_USE}


def select_reported_resources(statements: list[BoundStatement]) -> tuple[dict[str, tuple[Measurement, ...]], dict[str, str]]:
    groups = defaultdict(list)
    selection = {}
    reasons = {}
    for item in statements:
        if item.statement.primary and item.decision.status == "ELIGIBLE":
            groups[item.project.entity_id].append(item)
    for project_id, choices in groups.items():
        if len({item.scope.scope_id for item in choices}) != 1:
            reasons[project_id] = "CONFLICTING_RESEARCH_SCOPES"
            continue
        if len(choices) > 1 and any(item.statement.effective_date is None for item in choices):
            reasons[project_id] = "ESTIMATE_ORDER_UNRESOLVED"
            continue
        effective = max(item.statement.effective_date or "" for item in choices)
        if any(
            date != effective and effective.startswith(date + "-")
            for date in (item.statement.effective_date for item in choices)
            if date
        ):
            reasons[project_id] = "ESTIMATE_ORDER_PRECISION_UNRESOLVED"
            continue
        current = [item for item in choices if (item.statement.effective_date or "") == effective]
        signatures = {
            tuple(
                (m.raw.variable, Decimal(m.candidate.value), m.candidate.unit,
                 m.candidate.chemical_basis, m.candidate.material_basis, m.validation.outcome)
                for m in item.measurements
            )
            for item in current
        }
        if len(signatures) != 1:
            reasons[project_id] = "CONFLICTING_SAME_DATE_ESTIMATES"
            continue
        chosen = min(current, key=lambda item: (item.source.sha256, item.source.source_key))
        selection[project_id] = tuple(m for m in chosen.measurements if m.validation.outcome == "VALIDATED")
        reasons[project_id] = "APPROVED_REPORTING_SCOPE"
    return selection, reasons


def _statement_issue(statement: ResourceStatement, *, r1_v2=False, method_decisions=False,
                     extended_methods=False) -> tuple[str, str] | None:
    if not statement.primary or statement.resource_class != "MINERAL_RESOURCE" or statement.reporting_standard != "JORC 2012":
        return "REJECTED", "PRIMARY_JORC_MINERAL_RESOURCE_REQUIRED"
    if issue := resource_category_issue(statement.category, r1_v2=r1_v2):
        return issue
    alternative_cutoff = method_decisions and bool(statement.reported_cutoff_evidence)
    if issue := primary_treo_cutoff_issue(statement.cutoff_analyte, statement.cutoff_unit, statement.cutoff,
                                          r1_v2=r1_v2, alternative_cutoff=alternative_cutoff):
        return issue
    if not method_decisions and getattr(statement, "effective_date_upper_bound", None):
        return "REJECTED", "FIRST_PUBLICATION_UPPER_BOUND_REQUIRES_RESOURCE_POLICY"
    members = statement.treo_members
    if method_decisions and statement.chemical_reconciliation:
        members = statement.chemical_reconciliation["normalized_treo_members"]
    if extended_methods and (proof := statement.chemistry_evidence) and verified_yttrium_exclusion(
        proof, (proof.get("source_sha256"), statement.scope, members), TOTAL_REO_15,
    ):
        return None
    if tuple(sorted(members)) != tuple(sorted(TOTAL_REO_15)):
        return "EVIDENCE_INSUFFICIENT", "EXACT_TREO_MEMBER_SET_REQUIRED"
    return None


def resource_category_issue(category: str | None, *, r1_v2=False) -> tuple[str, str] | None:
    """Check whether a report category is supported for formal Census and MCDA resources."""
    if category not in _RESOURCE_CATEGORIES and not (r1_v2 and category == INFERRED_ONLY):
        return "REJECTED", "APPROVED_PROJECT_RESOURCE_CATEGORY_REQUIRED"
    return None


def primary_treo_cutoff_issue(analyte: str | None, unit: str | None,
                              value: str | Decimal | None, *, r1_v2=False, alternative_cutoff=False) -> tuple[str, str] | None:
    """Check the approved primary TREO cutoff basis and numeric range."""
    allowed = (analyte == "TREO" or (r1_v2 and analyte == CERIUM_EXCLUDED_ANALYTE)
               or (alternative_cutoff and analyte in NON_TREO_CUTOFF_ANALYTES))
    if not allowed or unit not in {"ppm", "%"} or value is None:
        return "REJECTED", "EXACT_PRIMARY_TREO_CUTOFF_REQUIRED"
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return "SCIENTIFIC_CONFLICT", "INVALID_PRIMARY_TREO_CUTOFF"
    if not amount.is_finite() or not 0 < amount <= (100 if unit == "%" else 1_000_000):
        return "SCIENTIFIC_CONFLICT", "INVALID_PRIMARY_TREO_CUTOFF"
    return None


def _native_cell_issue(measurement: Measurement, *, extended_methods=False) -> tuple[str, str] | None:
    raw = measurement.raw
    payload = json.loads(raw.original_payload)
    evidence = payload.get("native_table_binding")
    if (measurement.validation.outcome != "VALIDATED" or not isinstance(evidence, dict)
            or not all(evidence.get(key) for key in ("value_anchor", "header_anchor", "unit_anchor", "caption_anchors"))):
        return "EVIDENCE_INSUFFICIENT", "NATIVE_CELL_EVIDENCE_REQUIRED"
    conversion = extended_methods and raw.variable == "grade" and payload.get("heavy_mineral_conversion")
    if conversion:
        try:
            replay_heavy_mineral_grade(raw, measurement.candidate)
        except (ArithmeticError, KeyError, TypeError, ValueError):
            return "SCIENTIFIC_CONFLICT", "HEAVY_MINERAL_GRADE_CONVERSION_INVALID"
    elif raw.material_basis != "WHOLE_ORE" or raw.chemical_basis != "TREO" or (
        raw.variable == "grade" and raw.denominator_basis != "WHOLE_ORE"
    ):
        return "REJECTED", "WHOLE_ORE_TREO_QUANTITY_REQUIRED"
    units = {"ore_mt": {"Mt"}, "grade": {"ppm", "%"}, "contained_treo_kt": {"kt TREO"}}
    if measurement.candidate.unit not in units[raw.variable]:
        return "REJECTED", "CENSUS_RESOURCE_UNIT_NOT_SUPPORTED"
    max_grade = 100 if measurement.candidate.unit == "%" else 1_000_000
    value = Decimal(measurement.candidate.value)
    if value <= 0 or (raw.variable == "grade" and value > max_grade):
        return "SCIENTIFIC_CONFLICT", "CENSUS_RESOURCE_QUANTITY_OUT_OF_RANGE"
    return None


def _same_linked_report(measurements):
    links = [json.loads(item.raw.original_payload).get("native_table_binding", {}).get("linked_statement")
             for item in measurements]
    proof = links[0]
    if not isinstance(proof, dict) or proof.get("rule") not in LINKED_RESOURCE_RULES or any(link != proof for link in links):
        return False
    if proof.get("link_sha256") != digest({key: value for key, value in proof.items() if key != "link_sha256"}):
        return False
    exact_scope = {(item.raw.project_id, item.raw.scope_id, item.raw.statement_id, item.raw.effective_date)
                   for item in measurements}
    return len(exact_scope) == 1 and all(item.raw.source_sha == proof.get("source_sha256") for item in measurements)


def _native_bundle_issue(measurements: tuple[Measurement, ...], full: bool, *, r1_v2=False,
                         extended_methods=False) -> tuple[str, str] | None:
    needed = _CENSUS_FIELDS | {"contained_treo_kt"} if full else _CENSUS_FIELDS
    if len(measurements) != len(needed) or {cell.raw.variable for cell in measurements} != needed:
        return "REJECTED", "EXACT_REPORTED_RESOURCE_BUNDLE_REQUIRED" if full else "EXACT_ORE_AND_GRADE_PAIR_REQUIRED"
    anchors = {(cell.anchor.page, cell.anchor.table, cell.anchor.row) for cell in measurements}
    if (not all(all(anchor) for anchor in anchors) or len({cell.anchor.column for cell in measurements}) != len(needed)
            or (len(anchors) != 1 and not (full and r1_v2 and _same_linked_report(measurements)))):
        return "EVIDENCE_INSUFFICIENT", "EXACT_SAME_ROW_AND_DISTINCT_FIELDS_REQUIRED"
    for cell in measurements:
        if issue := _native_cell_issue(cell, extended_methods=extended_methods):
            return issue
    return None


def _selected_precision(cell: ResourceCell) -> tuple[Decimal, Decimal]:
    raw, low, _ = reported_interval(cell.token)
    return Decimal(cell.value), (raw - low) * Decimal(cell.factor)


def _reported_bundle_verdict(statement: ResourceStatement) -> tuple[str, str]:
    cells = {cell.variable: cell for cell in statement.measurements}
    ore, grade, contained = (cells[name] for name in ("ore_mt", "grade", "contained_treo_kt"))
    ore_value, ore_half = _selected_precision(ore)
    if not _reported_mass_consistent(ore_value, ore_half, grade, contained):
        return "SCIENTIFIC_CONFLICT", "REPORTED_CONTAINED_OUTSIDE_ROUNDING_INTERVAL"
    return "ADMISSIBLE", "COMPLETE_DIRECT_REPORTED_RESOURCE_BUNDLE"


def _reported_mass_consistent(ore_value, ore_half, grade, contained):
    percent = grade.normalized_unit == "%"
    if grade.material_correction:
        interval = tuple(map(Decimal, grade.material_correction["normalized_interval"]))
        low, high = inventory_range((ore_value - ore_half, ore_value + ore_half), interval, percent=percent)
        contained_value, contained_half = _selected_precision(contained)
        return low <= contained_value + contained_half and contained_value - contained_half <= high
    if grade.chemical_correction and contained.chemical_correction:
        grade_interval = tuple(map(Decimal, grade.chemical_correction["normalized_interval"]))
        contained_low, contained_high = map(Decimal, contained.chemical_correction["normalized_interval"])
        low, high = inventory_range((ore_value - ore_half, ore_value + ore_half), grade_interval, percent=percent)
        return low <= contained_high and contained_low <= high
    grade_value, grade_half = _selected_precision(grade)
    inventory = Decimal(contained.value)
    low, high = reported_inventory_bounds(ore_value, ore_half, grade_value, grade_half, inventory, percent)
    return low <= inventory <= high


def _is_composition_measurement(measurement):
    raw = measurement.raw
    return (raw.chemical_basis in TOTAL_REO_15
            and raw.variable == f"{raw.chemical_basis.lower()}_ppm"
            and json.loads(raw.original_payload).get("native_table_binding", {}).get("reviewed_composition_component") is True)


def _approved_native_components(item):
    """Pass exact, selected-statement oxide inputs to Census alone."""
    grades = [cell for cell in item.measurements if cell.raw.variable == "grade"]
    if len(grades) != 1:
        return ()
    grade, = grades
    groups = defaultdict(list)
    for cell in item.measurements:
        if _is_composition_measurement(cell):
            groups[cell.raw.variable].append(cell)
    approved = []
    for choices in groups.values():
        if len(choices) != 1:
            continue
        cell, = choices
        raw, anchor = cell.raw, cell.anchor
        binding = json.loads(raw.original_payload).get("native_table_binding", {})
        if (cell.validation.outcome == "VALIDATED" and raw.raw_unit == cell.candidate.unit == "ppm"
                and raw.chemical_basis in item.statement.treo_members
                and raw.chemical_basis == cell.candidate.chemical_basis
                and raw.material_basis == raw.denominator_basis == "WHOLE_ORE"
                and cell.candidate.material_basis == cell.candidate.denominator_basis == "WHOLE_ORE"
                and (raw.project_id, raw.scope_id, raw.statement_id, raw.source_sha) ==
                    (grade.raw.project_id, grade.raw.scope_id, grade.raw.statement_id, grade.raw.source_sha)
                and (anchor.page, anchor.table, anchor.row, anchor.quote) ==
                    (grade.anchor.page, grade.anchor.table, grade.anchor.row, grade.anchor.quote)
                and anchor.column.casefold() == raw.chemical_basis.casefold()
                and all(binding.get(key) for key in ("value_anchor", "header_anchor", "unit_anchor", "caption_anchors"))):
            approved.append(cell)
    return tuple(approved)


def native_resource_verdict(item: BoundStatement, *, r1_v2=False, method_decisions=False,
                            extended_methods=False) -> tuple[str, str]:
    if item.research_use not in _NATIVE_FORMAL_USES:
        return "CANDIDATE_ONLY", "NO_AUTHORIZED_NATIVE_RESOURCE_USE"
    bundle = tuple(cell for cell in item.measurements if not _is_composition_measurement(cell))
    if any(cell.validation.outcome == "SCIENTIFIC_CONFLICT" for cell in bundle):
        return "SCIENTIFIC_CONFLICT", "CONFLICTING_NATIVE_MEASUREMENT"
    if item.decision.status != "ELIGIBLE":
        return item.decision.status, item.decision.reason
    if issue := _statement_issue(item.statement, r1_v2=r1_v2, method_decisions=method_decisions,
                                 extended_methods=extended_methods):
        return issue
    full = item.research_use == MCDA_RESOURCE_USE
    if issue := _native_bundle_issue(bundle, full, r1_v2=r1_v2, extended_methods=extended_methods):
        return issue
    if full:
        return _reported_bundle_verdict(item.statement)
    return "ADMISSIBLE", "EXACT_DIRECT_CENSUS_RESOURCE_OBSERVATION"


@dataclass(frozen=True, slots=True)
class NativeAdmission:
    statement: BoundStatement
    verdict: str
    reason: str

    @property
    def policy(self) -> str:
        return RESOURCE_RULE if self.statement.research_use == MCDA_RESOURCE_USE else CENSUS_RESOURCE_RULE


@dataclass(frozen=True, slots=True)
class SelectionProposal:
    selected: dict[str, Measurement]
    reasons: dict[str, str]
    admissions: list[NativeAdmission]
    scoped_ids: set[str]

    def selection_rule(self, observation_id: str) -> str:
        return CENSUS_RESOURCE_RULE if observation_id in self.scoped_ids else RESOURCE_RULE


def _preferred_native_report(options, *, extended_methods):
    if len(options) == 1:
        return options[0], None
    unresolved = "ALTERNATIVE_CENSUS_RESOURCE_STATEMENTS_REQUIRE_RESOLUTION"
    if not extended_methods:
        return None, unresolved
    origin = {(item.source.sha256, item.scope.name, item.statement.category, item.statement.effective_date,
               item.statement.resource_class, item.research_use) for item in options}
    cutoffs = {cutoff_identity(item.statement) for item in options}
    if len(origin) == 1 and None not in cutoffs and len(cutoffs) == len(options):
        reported = [item for item in options if item.statement.reported_base_cutoff_evidence]
        return (reported[0], None) if len(reported) == 1 else (None, "ISSUER_REPORTED_BASE_CUTOFF_REQUIRED")
    if len(options) == 2:
        for report, original in (options, options[::-1]):
            proof = report.statement.reaffirmed_estimate_evidence
            if proof and proof["original_statement_id"] == original.statement_id and report.research_use == original.research_use:
                return report, None
    return None, unresolved


def _native_decisions(statements: list[BoundStatement], covered_projects: set[str], *, r1_v2=False,
                      method_decisions=False, extended_methods=False) -> list[NativeAdmission]:
    native = [item for item in statements if item.research_use is not None]
    requested = defaultdict(list)
    for item in native:
        if item.research_use in _NATIVE_FORMAL_USES and item.statement.primary:
            requested[item.project.entity_id].append(item)
    decisions = []
    for item in native:
        project_id = item.project.entity_id
        verdict, reason = native_resource_verdict(item, r1_v2=r1_v2, method_decisions=method_decisions,
                                                  extended_methods=extended_methods)
        if verdict == "ADMISSIBLE":
            preferred, unresolved = _preferred_native_report(requested[project_id], extended_methods=extended_methods)
            if project_id in covered_projects:
                verdict, reason = "REJECTED", "EXISTING_RESEARCH_STATEMENT_PRESERVED"
            elif unresolved:
                verdict, reason = "SCIENTIFIC_CONFLICT", unresolved
            elif preferred != item:
                verdict, reason = "REJECTED", "NOT_ISSUER_DESIGNATED_RESEARCH_STATEMENT"
            else:
                verdict = "SELECTED"
        decisions.append(NativeAdmission(item, verdict, reason))
    return decisions


def propose_selections(statements: list[BoundStatement], *, r1_v2=False, method_decisions=False,
                       extended_methods=False) -> SelectionProposal:
    legacy = [item for item in statements if item.research_use is None]
    selection, reasons = select_reported_resources(legacy)
    legacy_primary = {item.project.entity_id for item in legacy if item.statement.primary}
    admissions = _native_decisions(statements, legacy_primary | selection.keys(), r1_v2=r1_v2,
                                   method_decisions=method_decisions, extended_methods=extended_methods)
    scoped_ids = set()
    for decision in admissions:
        if decision.verdict != "SELECTED":
            continue
        item = decision.statement
        project_id = item.project.entity_id
        bundle = tuple(cell for cell in item.measurements if not _is_composition_measurement(cell))
        components = _approved_native_components(item)
        selection[project_id] = bundle + components
        reasons[project_id] = decision.policy
        scoped_ids.update(cell.raw.observation_id for cell in (bundle + components if item.research_use == CENSUS_RESOURCE_USE
                                                               else components))
    selected = {item.raw.observation_id: item for items in selection.values() for item in items}
    return SelectionProposal(selected, reasons, admissions, scoped_ids)
