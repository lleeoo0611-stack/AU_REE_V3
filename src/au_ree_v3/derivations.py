"""Registered, Census-only calculations over immutable release selections."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from decimal import Decimal, InvalidOperation
import json
import re

from .comparability import TOTAL_REO_15, normalize_input
from .cerium_reconciliation import recompute_cerium_quantity, replay_cerium_quantity
from .contracts import ContractViolation, DerivedValue, RawObservation, ResearchRelease, canonical_json
from .derivation_math import contained_mass, converted_reported_interval, decimal_text
from .observations import digest
from .research_inputs import CENSUS_RESOURCE_RULE, CENSUS_RESOURCE_USE, DerivationLedger, ResearchInput, checked_research_inputs
from .resource_adjudication import PRIMARY_REPORTED_CUTOFF, REAFFIRMED_ESTIMATE, publication_bound_origin
from .resource_basis import replay_heavy_mineral_evidence, replay_heavy_mineral_grade, verified_yttrium_exclusion
from .resource_policy import (
    CONVERTED_FROM_HM_BASIS, ESTIMATE_DATE_UPPER_BOUND, FIRST_PUBLIC_RESOURCE_RULE, FIRST_PUBLICATION_UPPER_BOUND,
    EFFECTIVE_DATE_BY_PUBLICATION, EFFECTIVE_DATE_PUBLICATION_RULE, INFERRED_ONLY, TREO_EXCLUDES_Y2O3,
    RELEASE_PIN as R1_RELEASE_PIN, RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256,
    resource_method_context, resource_research_flags,
)
from .resource_selection import primary_treo_cutoff_issue

POLICY_VERSION = "approved-census-contained-treo-derivation-v1"
ASSESSMENT_VERSION = "census-derivation-assessment-v1"
PURPOSE = "CENSUS_FORMAL_DERIVATION"
RELEASE_REGISTRY_PIN = "census_derivation_registry"
VARIABLE = "contained_treo_kt"
DERIVED_CONTAINED = "DERIVED_CONTAINED"
_OUTPUT_UNIT = "kt TREO"
_VARIABLES = ("ore_mt", "grade")
_CATEGORIES = ("INDICATED_INFERRED_TOTAL", "MEASURED_INDICATED_INFERRED_TOTAL")
_RAW_UNITS = {"ore_mt": {"t", "kt", "Mt", "Bt"}, "grade": {"ppm", "%", "kg/t"}}
_DRY = re.compile(r"\b(?:tonnages?|resource estimates?)[^.]{0,80}\bdry (?:tonnage |weight )?basis\b", re.I)
_AMBIGUOUS_BASIS = re.compile(r"\b(?:whether|wet|not)\b", re.I)
_SIGFIGS = re.compile(r"\b(?:grades and tonnages|tonnages and grades)\s+are\s+rounded\s+to\s+(\d+)\s+significant figures\b", re.I)


@dataclass(frozen=True)
class Formula:
    formula_id: str
    expression: str
    factor: str
    grade_unit: str
    output_unit: str = _OUTPUT_UNIT
    purpose: str = PURPOSE

    @property
    def sha256(self) -> str:
        return digest(asdict(self))


_FORMULAS = (
    Formula("contained-treo-from-mt-ppm-v1", "ore_mt × grade_ppm × 0.001", "0.001", "ppm"),
    Formula("contained-treo-from-mt-pct-v1", "ore_mt × grade_pct × 10", "10", "%"),
)
FORMULA_REGISTRY_SHA256 = digest({
    "policy_version": POLICY_VERSION, "input_rule": CENSUS_RESOURCE_RULE,
    "formulas": [asdict(formula) for formula in _FORMULAS], "output_variable": VARIABLE,
    "material_and_grade_denominator": "DRY_WHOLE_ORE", "categories": _CATEGORIES,
    "treo_members": sorted(TOTAL_REO_15), "precision_policy": "evidenced-significant-figures-or-last-digit-v1",
})


def registered_formula(formula_id: str) -> Formula | None:
    return next((formula for formula in _FORMULAS if formula.formula_id == formula_id), None)


@dataclass(frozen=True)
class DerivationAssessment:
    assessment_id: str
    project_id: str
    release_id: str
    status: str
    reason: str
    scope_id: str | None = None
    deposit_id: str | None = None
    statement_id: str | None = None
    source_sha256: str | None = None
    source_key: str | None = None
    source_url: str | None = None
    effective_date: str | None = None
    publication_date: str | None = None
    research_cutoff: str | None = None
    resource_category: str | None = None
    cutoff: tuple[str, str, str] = ()
    treo_members: tuple[str, ...] = ()
    formula_id: str | None = None
    formula_sha256: str | None = None
    factor: str | None = None
    value: str | None = None
    rounding_interval: tuple[str, str] | None = None
    inputs: tuple[dict, ...] = ()
    schema_version: str = ASSESSMENT_VERSION
    purpose: str = PURPOSE
    policy_version: str = POLICY_VERSION
    formula_registry_sha256: str = FORMULA_REGISTRY_SHA256
    output_variable: str = VARIABLE
    output_unit: str = _OUTPUT_UNIT
    resource_methods: dict | None = None

    def to_dict(self) -> dict:
        fields = asdict(self)
        if self.resource_methods is None:
            del fields["resource_methods"]
        return json.loads(canonical_json(fields))


def _receipt(project: str, release: ResearchRelease, status: str, reason: str, **payload) -> DerivationAssessment:
    draft = DerivationAssessment("", project, release.release_id, status, reason, research_cutoff=release.cutoff, **payload)
    contents = draft.to_dict()
    del contents["assessment_id"]
    return replace(draft, assessment_id=digest(contents))


def _normalized_interval(item, target, raw_values, correction, heavy_mineral):
    if heavy_mineral and item.raw.variable == "grade":
        if correction or target != item.candidate.unit:
            raise ValueError("HEAVY_MINERAL_CONVERSION_UNIT_OR_CHEMISTRY_MISMATCH")
        return replay_heavy_mineral_grade(item.raw, item.candidate, item.scope.name)
    if correction and item.raw.variable == "grade":
        if target != item.candidate.unit:
            raise ValueError("CERIUM_RECONCILIATION_UNIT_MISMATCH")
        return replay_cerium_quantity(item.raw, item.candidate, item.scope.name, correction)
    transformed = normalize_input(item, target)
    if (transformed.status != "NORMALIZED" or not transformed.verify() or item.candidate.unit != target
            or Decimal(item.candidate.value) != raw_values[0] or Decimal(transformed.value) != raw_values[0]
            or tuple(map(Decimal, transformed.rounding_interval)) != raw_values[1:]):
        raise ValueError("NORMALIZED_VALUE_OR_PRECISION_MISMATCH")
    return raw_values


def _raw_input(item: ResearchInput, payload: dict, target: str, correction=None,
               heavy_mineral=None) -> tuple[dict, tuple[Decimal, Decimal, Decimal]]:
    raw, candidate, anchor = item.raw, item.candidate, item.anchor
    native = payload["native_table_binding"]
    position = native["value_anchor"]
    if (position.get("text") != raw.raw_value or position.get("physical_page") != anchor.page
            or not all(native.get(key) for key in ("header_anchor", "unit_anchor", "caption_anchors"))
            or native.get("contextual_holds") or not all((anchor.locator, anchor.table, anchor.row, anchor.column))
            or not all(type(position.get(key)) is int and position[key] > 0
                       for key in ("line", "start_column", "end_column"))
            or position["start_column"] > position["end_column"]):
        raise ValueError("EXACT_NATIVE_ROW_EVIDENCE_REQUIRED")
    if raw.raw_unit not in _RAW_UNITS[raw.variable]:
        raise ValueError("NATIVE_UNIT_OUTSIDE_APPROVED_FORMULA_INPUTS")
    significant = native.get("reported_significant_figures")
    context = [entry["quote"] for entry in payload["statement_context"]]
    disconnected = {entry["quote"] for entry in native.get("context_links_not_established", ())}
    quotes = [quote for quote in context if quote not in disconnected]
    if (not any(_DRY.search(quote) and not _AMBIGUOUS_BASIS.search(quote) for quote in quotes)
            or any(re.search(r"\bwet (?:tonnage |weight )?basis\b", quote, re.I) for quote in quotes)):
        raise ValueError("EXACT_DRY_WHOLE_ORE_EVIDENCE_REQUIRED")
    stated_precision = {int(match[1]) for quote in quotes for match in _SIGFIGS.finditer(quote)}
    if stated_precision != (set() if significant is None else {significant}):
        raise ValueError("PUBLISHER_SIGNIFICANT_FIGURES_EVIDENCE_MISMATCH")
    raw_values = converted_reported_interval(raw.raw_value, raw.raw_unit, raw.raw_unit, significant)
    if tuple(map(Decimal, native["raw_rounding_interval"])) != raw_values[1:]:
        raise ValueError("STORED_NATIVE_ROUNDING_INTERVAL_MISMATCH")
    converted = converted_reported_interval(raw.raw_value, raw.raw_unit, target, significant)
    values = _normalized_interval(item, target, converted, correction, heavy_mineral)
    fields = {
        "variable": raw.variable, "observation_id": raw.observation_id, "raw_record_id": raw.raw_record_id,
        "selection_id": item.accepted.acceptance_id, "validation_id": item.validation.validation_id,
        "candidate_id": candidate.candidate_id, "anchor_id": anchor.anchor_id,
        "temporal_decision_id": item.temporal_trace["decision_id"], "raw_token": raw.raw_value, "raw_unit": raw.raw_unit,
        "raw_rounding_interval": tuple(map(decimal_text, raw_values[1:])), "reported_significant_figures": significant,
        "normalized_value": decimal_text(values[0]), "normalized_unit": target,
        "normalized_rounding_interval": tuple(map(decimal_text, values[1:])),
        "physical_page": anchor.page, "table": anchor.table, "row": anchor.row, "column": anchor.column,
        "native_value_anchor": position,
        "original_payload_sha256": digest(payload),
    }
    return fields, values


def _scope_signature(item: ResearchInput) -> tuple:
    raw, anchor = item.raw, item.anchor
    return (raw.project_id, raw.scope_id, raw.deposit_id, item.scope.deposit_id, raw.statement_id, raw.source_key, raw.source_sha,
            raw.effective_date, raw.reported_publication_date, raw.category, anchor.page, anchor.table, anchor.row,
            item.validation.cutoff, item.temporal_trace.get("decision_id"))


def _scientific_scope(payload: dict) -> tuple:
    return (payload.get("reporting_standard"), payload.get("resource_class"), payload.get("resource_category"),
            payload.get("cutoff_grade"), payload.get("cutoff_unit"), payload.get("cutoff_analyte"),
            tuple(payload.get("treo_members", ())), payload.get("includes_stockpiles"),
            tuple(payload.get("combined_deposit_ids", ())))


def _selected_for_census(item: ResearchInput, release: ResearchRelease) -> bool:
    accepted, validation, candidate, raw, source, scope, anchor, trace = (
        item.accepted, item.validation, item.candidate, item.raw, item.source, item.scope, item.anchor, item.temporal_trace,
    )
    return (accepted.release_id == release.release_id and accepted.reason == CENSUS_RESOURCE_RULE
            and raw.project_id in release.cohort and accepted.validation_id == validation.validation_id
            and validation.outcome == "VALIDATED" and validation.rules_sha == release.rules_sha
            and validation.candidate_id == candidate.candidate_id and candidate.observation_id == raw.observation_id
            and candidate.raw_record_id in {None, raw.raw_record_id} and raw.status == "REPORTED"
            and raw.observation_role == "HISTORICAL_MEASUREMENT"
            and (raw.scope_id, raw.project_id) == (scope.scope_id, scope.project_id)
            and raw.deposit_id in {None, scope.deposit_id} and raw.anchor_id == anchor.anchor_id
            and (raw.source_key, raw.source_sha) == (source.source_key, source.sha256) == (anchor.source_key, anchor.source_sha)
            and trace.get("status") == "ELIGIBLE" and trace.get("source_sha256") == raw.source_sha
            and trace.get("decision_id") == validation.temporal_decision_id
            and trace.get("decision_id") in release.temporal_decision_ids)


def _valid_estimate_bound(methods, effective, public, source):
    bound = methods.get("effective_date_upper_bound")
    proof = methods.get("estimate_date_evidence")
    flagged = EFFECTIVE_DATE_BY_PUBLICATION in methods["research_flags"]
    if effective:
        return bound is None and proof is None and not flagged
    try:
        origin = publication_bound_origin(methods.get("reaffirmed_estimate_evidence"), proof, source, public)
    except (KeyError, TypeError, ValueError):
        return False
    if isinstance(proof, dict) and flagged != (proof.get("estimate_publication_policy") == EFFECTIVE_DATE_PUBLICATION_RULE):
        return False
    original_day = origin.publication_date if origin else public
    original_sha = origin.source_sha256 if origin else source
    return (isinstance(bound, str) and len(bound) == 10 and bound == original_day
            and isinstance(proof, dict) and proof.get("date") == bound and proof.get("source_sha256") == original_sha
            and proof.get("mode") == FIRST_PUBLICATION_UPPER_BOUND and proof.get("rule") == FIRST_PUBLIC_RESOURCE_RULE
            and type(proof.get("physical_page")) is int and proof["physical_page"] > 0
            and bool(proof.get("locator")) and bool(proof.get("quote")) and ESTIMATE_DATE_UPPER_BOUND in methods["research_flags"])


def _original_alt_cutoff(methods, cutoff, source):
    proof = methods.get("reported_cutoff_evidence", {})
    amount, unit, analyte = cutoff
    return (proof.get("source_sha256") == source and proof.get("unit") == unit and proof.get("analyte") == analyte
            and proof.get("amount") is not None and Decimal(proof["amount"]) == Decimal(amount)
            and bool(proof.get("witnesses")))


def _admission_methods(pair, payloads, release, cutoff):
    raw = pair[0].raw
    pin = (release.result_fingerprints or {}).get(R1_RELEASE_PIN)
    if pin not in {RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256}:
        return None
    methods = [resource_method_context(payload, item.raw.category) for item, payload in zip(pair, payloads, strict=True)]
    mineral = methods[1].pop("heavy_mineral_conversion", None) if pin == RESOURCE_POLICY_V4_SHA256 else None
    if methods[0] != methods[1]:
        raise ValueError("RESOURCE_METHOD_FLAGS_OR_SCOPE_MISMATCH")
    certificate = {**methods[0], "r1_resource_selection_policy_sha256": pin}
    if pin == RESOURCE_POLICY_V4_SHA256:
        certificate["derivation_research_flags"] = [DERIVED_CONTAINED]
        if mineral:
            certificate["heavy_mineral_conversion"] = mineral
    if (not _valid_estimate_bound(certificate, raw.effective_date, raw.reported_publication_date, raw.source_sha)
            or any(item.temporal_trace.get("historical_date_upper_bound") != certificate.get("effective_date_upper_bound")
                   for item in pair)):
        raise ValueError("ORIGINAL_ESTIMATE_DATE_BOUND_MISSING")
    if "reported_cutoff_evidence" in certificate and not _original_alt_cutoff(certificate, cutoff, raw.source_sha):
        raise ValueError("ORIGINAL_ALTERNATIVE_CUTOFF_EVIDENCE_MISMATCH")
    return certificate


def _resource_admission(pair, payloads, release):
    contexts = tuple(_scientific_scope(payload) for payload in payloads)
    if contexts[0] != contexts[1]:
        raise ValueError("RESOURCE_CATEGORY_CUTOFF_OR_CHEMISTRY_MISMATCH")
    standard, resource_class, category, amount, unit, analyte, members, *_ = contexts[0]
    cutoff = amount, unit, analyte
    methods = _admission_methods(pair, payloads, release, cutoff)
    if methods and (conversion := methods.get("chemical_reconciliation")):
        members = tuple(conversion["normalized_treo_members"])
    yttrium = (methods or {}).get("resource_chemistry_evidence")
    exact_chemistry = tuple(sorted(members)) == tuple(sorted(TOTAL_REO_15)) or (
        methods and methods.get("r1_resource_selection_policy_sha256") == RESOURCE_POLICY_V4_SHA256
        and verified_yttrium_exclusion(yttrium, (pair[0].raw.source_sha, pair[0].scope.name, members), TOTAL_REO_15)
    )
    if (standard != "JORC 2012" or resource_class != "MINERAL_RESOURCE" or category != pair[0].raw.category
            or (category not in _CATEGORIES and not (methods and category == INFERRED_ONLY))
            or primary_treo_cutoff_issue(analyte, unit, amount, r1_v2=bool(methods),
                                         alternative_cutoff=bool(methods and methods.get("reported_cutoff_evidence")))
            or not exact_chemistry):
        raise ValueError("JORC_SCOPE_EXACT_TREO_CUTOFF_AND_MEMBER_SET_REQUIRED")
    if not (pair[0].raw.effective_date or (methods and methods.get("effective_date_upper_bound"))):
        raise ValueError("SOURCE_STATEMENT_SCOPE_DATE_OR_NATIVE_ROW_MISMATCH")
    return cutoff, members, methods


def _measurement_bases_match(pair, payloads, heavy_mineral):
    raw_grade_basis = "HEAVY_MINERAL" if heavy_mineral else "WHOLE_ORE"
    return (pair[0].raw.material_basis == "WHOLE_ORE"
            and pair[1].raw.material_basis == raw_grade_basis
            and all(item.raw.chemical_basis == item.candidate.chemical_basis == "TREO"
                    and item.candidate.material_basis == "WHOLE_ORE"
                    and payload.get("research_use") == CENSUS_RESOURCE_USE
                    for item, payload in zip(pair, payloads, strict=True)))


def assess_census_pair(ore: ResearchInput, grade: ResearchInput, release: ResearchRelease) -> DerivationAssessment:
    """Assess the science, with Store authority required separately for admission."""
    pair = (ore, grade)
    raw = ore.raw
    attach = {"scope_id": raw.scope_id, "deposit_id": ore.scope.deposit_id, "statement_id": raw.statement_id,
              "source_sha256": raw.source_sha, "source_key": raw.source_key, "source_url": ore.source.url,
              "effective_date": raw.effective_date, "publication_date": raw.reported_publication_date,
              "resource_category": raw.category}

    def reject(reason: str, status: str = "EVIDENCE_INSUFFICIENT") -> DerivationAssessment:
        return _receipt(raw.project_id, release, status, reason, **attach)

    if release.release_mode != "FORMAL" or release.validation_status != "PASS" or not release.temporal_policy_version:
        return reject("FORMAL_TEMPORALLY_GOVERNED_RELEASE_REQUIRED")
    if tuple(item.raw.variable for item in pair) != _VARIABLES or ore.raw.raw_record_id == grade.raw.raw_record_id:
        return reject("DISTINCT_ORDERED_ORE_AND_GRADE_REQUIRED")
    if any(not _selected_for_census(item, release) for item in pair):
        return reject("EXACT_RELEASE_CENSUS_SELECTIONS_REQUIRED")
    if (_scope_signature(ore) != _scope_signature(grade) or not raw.statement_id
            or ore.anchor.column == grade.anchor.column or ore.validation.cutoff != release.cutoff):
        return reject("SOURCE_STATEMENT_SCOPE_DATE_OR_NATIVE_ROW_MISMATCH", "SCIENTIFIC_CONFLICT")
    payloads = tuple(json.loads(item.raw.original_payload) for item in pair)
    try:
        cutoff, members, methods = _resource_admission(pair, payloads, release)
    except (KeyError, TypeError, InvalidOperation):
        return reject("UNREADABLE_SCIENTIFIC_CONTEXT")
    except ValueError as error:
        reason = str(error)
        status = "SCIENTIFIC_CONFLICT" if reason.endswith("MISMATCH") else "EVIDENCE_INSUFFICIENT"
        return reject(reason, status)
    heavy_mineral = (methods or {}).get("heavy_mineral_conversion")
    if not _measurement_bases_match(pair, payloads, heavy_mineral):
        return reject("WHOLE_ORE_CANONICAL_TREO_SELECTION_REQUIRED")
    expected_denominator = "HEAVY_MINERAL" if heavy_mineral else "WHOLE_ORE"
    if grade.raw.denominator_basis != expected_denominator or grade.candidate.denominator_basis != "WHOLE_ORE":
        return reject("GRADE_DENOMINATOR_MUST_BE_WHOLE_ORE")
    if any(item.denominator_basis not in {None, "ABSOLUTE_RESOURCE_MASS"} for item in (ore.raw, ore.candidate)):
        return reject("ORE_DENOMINATOR_MUST_BE_ABSOLUTE_RESOURCE_MASS")
    formula = next((entry for entry in _FORMULAS if entry.grade_unit == grade.candidate.unit), None)
    if formula is None:
        return reject("UNREGISTERED_GRADE_UNIT")
    try:
        ore_input, ore_values = _raw_input(ore, payloads[0], "Mt")
        correction = methods.get("chemical_reconciliation") if methods else None
        grade_input, grade_values = _raw_input(grade, payloads[1], formula.grade_unit, correction, heavy_mineral)
    except (KeyError, TypeError, InvalidOperation):
        return reject("UNREADABLE_NATIVE_PRECISION_OR_LINEAGE")
    except ValueError as error:
        return reject(str(error), "SCIENTIFIC_CONFLICT")
    ore_anchor, grade_anchor = ore_input["native_value_anchor"], grade_input["native_value_anchor"]
    if (ore_anchor["line"] != grade_anchor["line"]
            or max(ore_anchor["start_column"], grade_anchor["start_column"])
            <= min(ore_anchor["end_column"], grade_anchor["end_column"])):
        return reject("SAME_PHYSICAL_ROW_AND_DISTINCT_VALUE_SPANS_REQUIRED", "SCIENTIFIC_CONFLICT")
    if ore_values[1] <= 0 or grade_values[1] <= 0 or grade_values[2] > (100 if formula.grade_unit == "%" else 1_000_000):
        return reject("INVALID_PHYSICAL_MASS_OR_GRADE_INTERVAL", "SCIENTIFIC_CONFLICT")
    value, interval = contained_mass(ore_values, grade_values, formula.factor)
    return _receipt(raw.project_id, release, "APPROVED", "SAME_STATEMENT_APPROVED_CENSUS_TREO_DERIVATION",
                    **attach, cutoff=cutoff, treo_members=members, resource_methods=methods,
                    formula_id=formula.formula_id, formula_sha256=formula.sha256, factor=formula.factor,
                    value=value, rounding_interval=interval, inputs=(ore_input, grade_input))


def _verified_method_assumptions(receipt):
    methods = receipt.resource_methods
    if methods is None:
        return True
    extended = methods.get("r1_resource_selection_policy_sha256") == RESOURCE_POLICY_V4_SHA256
    if set(methods) - {
        "r1_resource_selection_policy_sha256", "research_flags", "effective_date_upper_bound",
        "estimate_date_evidence", "reported_cutoff_evidence", "chemical_reconciliation",
        *({"derivation_research_flags", "reaffirmed_estimate_evidence", "reported_base_cutoff_evidence",
           "resource_chemistry_evidence", "heavy_mineral_conversion"} if extended else ()),
    }:
        return False
    if (methods.get("r1_resource_selection_policy_sha256") not in {RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256}
            or not _valid_estimate_bound(methods, receipt.effective_date, receipt.publication_date, receipt.source_sha256)
            or (receipt.resource_category not in _CATEGORIES and receipt.resource_category != INFERRED_ONLY)):
        return False
    if extended and methods.get("derivation_research_flags") != [DERIVED_CONTAINED]:
        return False
    value, unit, analyte = receipt.cutoff
    cutoff_proof = methods.get("reported_cutoff_evidence")
    if primary_treo_cutoff_issue(analyte, unit, value, r1_v2=True, alternative_cutoff=bool(cutoff_proof)):
        return False
    if cutoff_proof and not _original_alt_cutoff(methods, receipt.cutoff, receipt.source_sha256):
        return False
    extra = []
    if methods.get("effective_date_upper_bound"):
        extra.append(ESTIMATE_DATE_UPPER_BOUND)
        if methods["estimate_date_evidence"].get("estimate_publication_policy") == EFFECTIVE_DATE_PUBLICATION_RULE:
            extra.append(EFFECTIVE_DATE_BY_PUBLICATION)
    if extended:
        method_flags = _derived_method_witnesses(methods, receipt)
        if method_flags is None:
            return False
        extra.extend(method_flags)
    if conversion := methods.get("chemical_reconciliation"):
        from .cerium_reconciliation import CERIUM_FLAG, CERIUM_POLICY_SHA256

        if (conversion["policy_sha256"] != CERIUM_POLICY_SHA256 or conversion["source_sha256"] != receipt.source_sha256
                or sorted(conversion["normalized_treo_members"]) != sorted(TOTAL_REO_15)
                or conversion["reconciliation_sha256"] != digest({key: item for key, item in conversion.items()
                                                                  if key != "reconciliation_sha256"})):
            return False
        extra.append(CERIUM_FLAG)
    return methods["research_flags"] == resource_research_flags(receipt.resource_category, analyte, extra)


def _derived_method_witnesses(methods, receipt):
    flags = []
    if proof := methods.get("reaffirmed_estimate_evidence"):
        if (proof["source_sha256"] != receipt.source_sha256 or proof["effective_date"] != receipt.effective_date
                or proof["policy_sha256"] != RESOURCE_POLICY_V4_SHA256
                or proof["proof_sha256"] != digest({key: value for key, value in proof.items() if key != "proof_sha256"})):
            return None
        flags.append(REAFFIRMED_ESTIMATE)
    if proof := methods.get("reported_base_cutoff_evidence"):
        if (proof["source_sha256"] != receipt.source_sha256 or proof["policy_sha256"] != RESOURCE_POLICY_V4_SHA256
                or (proof["amount"], proof["unit"], proof["analyte"]) != tuple(receipt.cutoff)):
            return None
        flags.append(PRIMARY_REPORTED_CUTOFF)
    if proof := methods.get("resource_chemistry_evidence"):
        if not verified_yttrium_exclusion(proof, (receipt.source_sha256, proof["scope"], receipt.treo_members), TOTAL_REO_15):
            return None
        flags.append(TREO_EXCLUDES_Y2O3)
    if proof := methods.get("heavy_mineral_conversion"):
        if proof["source_sha256"] != receipt.source_sha256:
            return None
        flags.append(CONVERTED_FROM_HM_BASIS)
    return flags


def _verified_formula_input(entry, unit, methods):
    token, raw_unit, significant = (entry[key] for key in ("raw_token", "raw_unit", "reported_significant_figures"))
    if raw_unit not in _RAW_UNITS[entry["variable"]]:
        raise ValueError("Native formula input unit changed")
    native = converted_reported_interval(token, raw_unit, raw_unit, significant)
    conversion = (methods or {}).get("chemical_reconciliation")
    mineral = (methods or {}).get("heavy_mineral_conversion")
    if mineral and entry["variable"] == "grade":
        if (conversion or (mineral["grade_token"], mineral["grade_unit"], mineral["grade_value"])
                != (token, unit, entry["native_value_anchor"]) or raw_unit != unit):
            raise ValueError("Heavy-mineral conversion quantities do not match the formula input")
        normalized = replay_heavy_mineral_evidence(mineral)
    elif conversion and entry["variable"] == "grade":
        data = conversion["quantities"]["grade"]
        if (data["raw_total"]["token"], data["raw_total"]["unit"], data["normalized_unit"],
                data["reported_significant_figures"]) != (token, raw_unit, unit, significant):
            raise ValueError("Cerium reconciliation quantities do not match the formula input")
        normalized = recompute_cerium_quantity(data)
    else:
        normalized = converted_reported_interval(token, raw_unit, unit, significant)
    if (list(map(decimal_text, native[1:])) != list(entry["raw_rounding_interval"])
            or list(map(decimal_text, normalized[1:])) != list(entry["normalized_rounding_interval"])
            or decimal_text(normalized[0]) != entry["normalized_value"] or unit != entry["normalized_unit"]):
        raise ValueError("Stored formula input differs from the reported precision")
    return normalized


def verify_derivation_assessment(payload: dict) -> bool:
    """Verify the registered formula, digest, unit conversions and interval without SQLite."""
    try:
        receipt = DerivationAssessment(**payload)
        signed = receipt.to_dict()
        fingerprint = signed.pop("assessment_id")
        formula = registered_formula(receipt.formula_id)
        if (formula is None or fingerprint != digest(signed) or receipt.status != "APPROVED"
                or (receipt.schema_version, receipt.policy_version, receipt.purpose, receipt.formula_registry_sha256)
                != (ASSESSMENT_VERSION, POLICY_VERSION, PURPOSE, FORMULA_REGISTRY_SHA256)
                or (receipt.formula_sha256, receipt.factor, receipt.output_variable, receipt.output_unit)
                != (formula.sha256, formula.factor, VARIABLE, _OUTPUT_UNIT)):
            return False
        if tuple(item["variable"] for item in receipt.inputs) != _VARIABLES or not _verified_method_assumptions(receipt):
            return False
        measurements = [_verified_formula_input(entry, unit, receipt.resource_methods)
                        for entry, unit in zip(receipt.inputs, ("Mt", formula.grade_unit), strict=True)]
        value, interval = contained_mass(*measurements, formula.factor)
        return value == receipt.value and interval == tuple(receipt.rounding_interval)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return False


def assess_census_treo(store: DerivationLedger, release: ResearchRelease) -> tuple[DerivationAssessment, ...]:
    """Assess in-scope rows from the authoritative accepted observation chain."""
    selected = checked_research_inputs(store, release, purpose="CENSUS")
    grouped: dict[str, dict[str, list[ResearchInput]]] = defaultdict(lambda: defaultdict(list))
    for item in selected:
        if item.raw.variable == VARIABLE or item.accepted.reason == CENSUS_RESOURCE_RULE:
            grouped[item.raw.project_id][item.raw.variable].append(item)
    reported_scopes = {(raw.project_id, raw.scope_id) for raw in store.records(RawObservation)
                       if raw.variable == VARIABLE and raw.status == "REPORTED" and raw.raw_value is not None}
    results = []
    for project, by_variable in sorted(grouped.items()):
        if not any(by_variable.get(key) for key in _VARIABLES):
            continue
        pair = [by_variable.get(variable, ()) for variable in _VARIABLES]
        if any(len(items) != 1 for items in pair):
            results.append(_receipt(project, release, "EVIDENCE_INSUFFICIENT", "EXACT_ORE_AND_GRADE_PAIR_REQUIRED"))
            continue
        ore, grade = (items[0] for items in pair)
        if by_variable.get(VARIABLE) or (project, ore.raw.scope_id) in reported_scopes:
            results.append(_receipt(project, release, "EVIDENCE_INSUFFICIENT", "REPORTED_CONTAINED_TREO_TAKES_PRECEDENCE",
                                    scope_id=ore.raw.scope_id, statement_id=ore.raw.statement_id))
            continue
        results.append(assess_census_pair(ore, grade, release))
    return tuple(results)


def _value(assessment: DerivationAssessment) -> DerivedValue:
    formula = registered_formula(assessment.formula_id)
    return DerivedValue(derived_id=assessment.assessment_id, release_id=assessment.release_id,
                        project_id=assessment.project_id, scope_id=assessment.scope_id, variable=VARIABLE,
                        value=assessment.value, unit=_OUTPUT_UNIT, formula=formula.expression, transform_version=POLICY_VERSION,
                        factor=formula.factor, denominator_basis="ABSOLUTE_RESOURCE_MASS", material_basis="WHOLE_ORE",
                        chemical_basis="TREO", input_observation_ids=tuple(entry["raw_record_id"] for entry in assessment.inputs),
                        assessment=assessment.to_dict())


def _require_registry_pin(release: ResearchRelease) -> None:
    if (release.result_fingerprints or {}).get(RELEASE_REGISTRY_PIN) != FORMULA_REGISTRY_SHA256:
        raise ContractViolation("formal derivation requires the exact Formula Registry pin in its immutable release")


def persist_census_treo(store: DerivationLedger, release: ResearchRelease) -> tuple[DerivationAssessment, ...]:
    """Persist approved calculations using the caller's existing Store transaction."""
    _require_registry_pin(release)
    assessments = assess_census_treo(store, release)
    for result in assessments:
        if result.status == "APPROVED":
            store.add(_value(result))
    return assessments


def validate_census_derivation(store: DerivationLedger, release: ResearchRelease, value: DerivedValue) -> None:
    """Recompute the exact authorized payload for a Store write."""
    _require_registry_pin(release)
    expected = next((result for result in assess_census_treo(store, release)
                     if result.status == "APPROVED" and result.project_id == value.project_id), None)
    if expected is None or _value(expected).to_dict() != value.to_dict():
        raise ContractViolation("derived value lacks the exact approved Census assessment and input selection lineage")


def checked_census_derivations(store: DerivationLedger, release: ResearchRelease) -> tuple[DerivedValue, ...]:
    """Read only Store-authorized rows with recomputed formula and exact input links."""
    records = store.derivations_for_release(release.release_id)
    formal = tuple(value for value in records if value.assessment is not None and value.variable == VARIABLE)
    if not formal:
        return ()
    _require_registry_pin(release)
    expected = {entry.assessment_id: _value(entry) for entry in assess_census_treo(store, release) if entry.status == "APPROVED"}
    for value in formal:
        approved = expected.get(value.derived_id)
        if approved is None or approved.to_dict() != value.to_dict() or (
            store.derivation_input_keys(value.derived_id) != value.input_observation_ids
        ):
            raise ContractViolation("stored derivation diverges from its approved Census assessment or exact inputs")
    return formal
