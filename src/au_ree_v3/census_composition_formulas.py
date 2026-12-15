"""Frozen selection/receipt adapter. The underlying formulas are presentation independent."""

from collections import defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import json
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

from importlib.resources import files
from .composition_formulas import (
    POLICY, RELEASE_PIN, RECEIPT_PIN, ASSESSMENT_SCHEMA, PURPOSE,
    COUNT_PURPOSE, ORE_FACTOR, OXIDES, GROUP_MEMBERS, Formula,
    FORMULAS, CLASSIFIED_FORMULA,
    BY_ID, BY_GROUP, INPUT_CHEMISTRY, REGISTRY_SHA256, POLICY_V2,
    REGISTRY_V2_SHA256, REGISTRIES, load_policy, Quantity, exact_numbers,
    proof_quantities, sum_quantities, intervals_overlap,
    evaluate_formula, valid_input_count,
    valid_input_variables, historical_recipe, required_candidate_operands,
)

_BY_COLUMN = {row["column_id"]: row["display_name"] for row in
              json.loads(files(__package__).joinpath("census_projection_policy_v1.json").read_bytes())["columns"]}

COLUMNS = {key: _BY_COLUMN[key] for formula in FORMULAS if formula.unit != "boolean" for key in formula.outputs}


def registered_formula(column, formula_id, registry=REGISTRY_SHA256):
    rule = BY_ID.get(formula_id)
    if (registry in REGISTRIES and rule and (rule != CLASSIFIED_FORMULA or registry == REGISTRY_V2_SHA256)
            and any(COLUMNS.get(output) == column for output in rule.outputs)):
        return {**rule.spec, "sha256": digest(rule.spec)}
    return None


_SCOPE = ("project_id", "scope_id", "statement_id", "source_sha256", "effective_date")
_DRY = re.compile(r"\b(?:tonnages?|resource estimates?)[^.]{0,80}\bdry (?:tonnage |weight )?basis\b", re.I)
_DRY_UNCERTAIN = re.compile(r"\b(?:whether|not|wet)\b", re.I)
_TRUE_RESOURCE = re.compile(r"(?:JORC)[_ ]2012", re.I)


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
            or exact_numbers((normalized.value, *normalized.rounding_interval)) != quantity.as_tuple()):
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
    value = evaluate_formula(rule.group, [proof_quantities(item) for item in proof], context=context)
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
        pair = sum_quantities([proof_quantities(disclosure[key]) for key in NDPR_SPECIES])
        if aggregate is None or not intervals_overlap(pair, proof_quantities(aggregate[0])):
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
            if rounding != proof_quantities(part) or any(part[key] != proof[key] for key in _SCOPE):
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
