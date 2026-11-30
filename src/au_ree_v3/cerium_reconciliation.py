"""Reconcile exact printed Ce₂O₃ quantities with the CeO₂ reporting basis."""

from dataclasses import asdict, replace
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, localcontext
from hashlib import sha256
from importlib.resources import files
import json
import re
import unicodedata

from .derivation_math import converted_reported_interval
from .documents import DocumentError
from .normalization import NormalizationResult, SCHEMA_VERSION, exact_unit_exponent, reported_interval
from .observations import digest
from .resource_statement_text import original_resource_quote, reported_treo_species
from .resource_table_binding import Span, column_spans_overlap, printed_unit

CERIUM_RULE = "resource-cerium-stoichiometry-v1"
CERIUM_FLAG = "SPECIES_CONVERTED_CE2O3_TO_CEO2"
_POLICY_BYTES = files("au_ree_v3").joinpath("cerium_atomic_weights_v1.json").read_bytes()
CERIUM_POLICY_SHA256 = sha256(_POLICY_BYTES).hexdigest()
_POLICY = json.loads(_POLICY_BYTES)
_OXIDES = ("Ce2O3", "CeO2")
_ROLES = frozenset(("grade", "contained_treo_kt"))
_DEFINITION = re.compile(r"^TREO\s*:\s*the sum of\s+", re.I)


def _weight(symbol, direction):
    specification = _POLICY["weights"][symbol]
    return Decimal(specification["value"]) + direction * Decimal(specification["uncertainty"])


def _molar_ratio(before, after, cerium, oxygen):
    source, target = (_POLICY["formulae"][name] for name in (before, after))
    source_mass = source["Ce"] * cerium + source["O"] * oxygen
    target_mass = target["Ce"] * cerium + target["O"] * oxygen
    return (source["Ce"] * target_mass) / (target["Ce"] * source_mass)


def cerium_factor(source_species: str, target_species: str) -> tuple[Decimal, Decimal, Decimal]:
    """Return Ce-atom-preserving point and conservative molar-ratio bounds."""
    if {source_species, target_species} != set(_OXIDES) or _POLICY["schema"] != CERIUM_RULE:
        raise ValueError("Cerium stoichiometry requires the approved directed oxide pair")
    forward = source_species == _OXIDES[0]
    with localcontext() as arithmetic:
        arithmetic.prec = 60
        arithmetic.rounding = ROUND_HALF_EVEN
        point = _molar_ratio(source_species, target_species, _weight("Ce", 0), _weight("O", 0))
        direction = 1 if forward else -1
        arithmetic.rounding = ROUND_FLOOR
        low = _molar_ratio(source_species, target_species, _weight("Ce", direction), _weight("O", -direction))
        arithmetic.rounding = ROUND_CEILING
        high = _molar_ratio(source_species, target_species, _weight("Ce", -direction), _weight("O", direction))
    return point, low, high


def reconcile_cerium_quantity(component, *, total=None):
    """Transform one precision interval or replace its contribution to a proven total."""
    factor = cerium_factor(*_OXIDES)
    if total is not None and (component[0] > total[0] or component[1] > total[2]):
        raise DocumentError("SCIENTIFIC_CONFLICT", "CERIUM_COMPONENT_EXCEEDS_REPORTED_TREO")
    with localcontext() as arithmetic:
        arithmetic.prec = 80
        results = []
        for index, rounding in enumerate((ROUND_HALF_EVEN, ROUND_FLOOR, ROUND_CEILING)):
            arithmetic.rounding = rounding
            if total is None:
                results.append(component[index] * factor[index])
            else:
                # TREO and its Ce member are correlated. Reuse that member once.
                results.append(total[index] + component[index] * (factor[index] - 1))
    return tuple(results)


def verify_cerium_component(pdf, cell, target_unit):
    """Normalize a Ce₂O₃ grade or contained mass after independent scope verification."""
    native = (cell.evidence_context or {}).get("native_table_binding", {})
    if not {"value_anchor", "header_anchor", "unit_anchor"} <= native.keys():
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_ORIGINAL_COMPONENT_UNBOUND")
    if (cell.chemical_basis != _OXIDES[0] or cell.material_basis != "WHOLE_ORE" or cell.conflict
            or (target_unit in {"ppm", "%"} and cell.denominator_basis != "WHOLE_ORE")
            or target_unit not in {"ppm", "%", "t", "kt", "kg"}):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_COMPONENT_SCOPE_OR_SPECIES_UNBOUND")
    anchors = {name: native[name] for name in ("value_anchor", "header_anchor", "unit_anchor")}
    spans = {name: _span(pdf, {"page": anchor["physical_page"], "line": anchor["line"],
                              "start": anchor["start_column"], "end": anchor["end_column"]})
             for name, anchor in anchors.items()}
    if (unicodedata.normalize("NFKC", spans["header_anchor"].text) != _OXIDES[0]
            or spans["value_anchor"].text != cell.token or printed_unit(spans["unit_anchor"].text) != cell.raw_unit
            or spans["value_anchor"].physical_page != cell.page
            or len({span.physical_page for span in spans.values()}) != 1
            or not all(column_spans_overlap(witness, spans["value_anchor"])
                       for name, witness in spans.items() if name != "value_anchor")):
        raise DocumentError("SCIENTIFIC_CONFLICT", "CERIUM_ORIGINAL_COMPONENT_WITNESS_CHANGED")
    precision = native.get("reported_significant_figures")
    printed = converted_reported_interval(cell.token, cell.raw_unit, target_unit, precision)
    point, low, high = reconcile_cerium_quantity(printed)
    factor, low_factor, high_factor = cerium_factor(*_OXIDES)
    return {
        "rule": CERIUM_RULE, "decision": _POLICY["decision"], "policy_sha256": CERIUM_POLICY_SHA256,
        "source_sha256": pdf.source_sha256, "source_species": _OXIDES[0], "target_species": _OXIDES[1],
        "raw_token": cell.token, "raw_unit": cell.raw_unit, "anchors": anchors,
        "raw_rounding_interval": list(map(str, reported_interval(cell.token, significant_figures=precision)[1:])),
        "factor": str(factor), "factor_interval": [str(low_factor), str(high_factor)],
        "normalized_decimal": str(point), "normalized_interval": [str(low), str(high)],
        "normalized_unit": target_unit, "formula": "Ce2O3 × 2·M(CeO2)/M(Ce2O3)",
    }


def _definition_witness(pdf, statement, native_members):
    definitions = []
    for page, quote in statement.context:
        normalized = unicodedata.normalize("NFKC", quote)
        definition = _DEFINITION.sub("TREO = ", normalized)
        if members := reported_treo_species((definition,)):
            witness = original_resource_quote(pdf, page, quote)
            if witness is None:
                raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_TREO_DEFINITION_QUOTE_UNBOUND")
            definitions.append((members, witness))
    if not definitions:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_TREO_INCLUSION_UNPROVEN")
    if any(set(members) != native_members for members, _ in definitions):
        raise DocumentError("SCIENTIFIC_CONFLICT", "PRINTED_CERIUM_SPECIES_CONFLICTS_WITH_TREO_DEFINITION")
    if statement.treo_members and set(statement.treo_members) != native_members:
        raise DocumentError("SCIENTIFIC_CONFLICT", "PRINTED_CERIUM_SPECIES_CONFLICTS_WITH_TREO_DEFINITION")
    return [{"physical_page": witness.page, "locator": witness.locator, "quote": witness.text}
            for _, witness in definitions]


def _span(pdf, spec):
    anchor = pdf.locate(spec["page"], line=spec["line"], column=spec["start"], end_column=spec["end"])
    return Span(spec["page"], spec["line"], spec["start"], spec["end"], anchor.text.strip())


def _component_spans(pdf, cell, spec):
    native = (cell.evidence_context or {}).get("native_table_binding", {})
    raw = native.get("value_anchor", {})
    original_header = native.get("header_anchor", {})
    original_unit = native.get("unit_anchor", {})
    coordinates = ("physical_page", "line", "start_column", "end_column")
    if (set(spec) != {"species", "unit", "value"} or not all(raw.get(key) for key in coordinates)
            or not all(isinstance(anchor.get("line"), int) for anchor in (original_header, original_unit))):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_ORIGINAL_QUANTITY_ROLE_UNBOUND")
    species, unit, value = (_span(pdf, spec[key]) for key in ("species", "unit", "value"))
    _verify_total_position(pdf, cell, raw)
    if (unicodedata.normalize("NFKC", species.text) != _OXIDES[0]
            or len({species.physical_page, unit.physical_page, value.physical_page, raw["physical_page"]}) != 1
            or value.line != raw["line"] or species.line != original_header["line"] or unit.line != original_unit["line"]
            or not all(column_spans_overlap(item, value) for item in (species, unit))
            or max(value.start_column, raw["start_column"]) <= min(value.end_column, raw["end_column"])):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_SAME_ROW_SPECIES_AND_UNIT_UNBOUND")
    if parent := native.get("parent_header"):
        if not parent["start_column"] <= species.start_column <= species.end_column <= parent["end_column"]:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_MATERIAL_PARENT_HEADER_UNBOUND")
    return {"species": species, "unit": unit, "value": value}


def _verify_total_position(pdf, cell, raw):
    total_span = pdf.locate(raw["physical_page"], line=raw["line"],
                            column=raw["start_column"], end_column=raw["end_column"])
    if total_span.text.strip() != cell.token or raw["physical_page"] != cell.page:
        raise DocumentError("SCIENTIFIC_CONFLICT", "CERIUM_ORIGINAL_AGGREGATE_WITNESS_CHANGED")


def _quantity_proof(pdf, cell, spec):
    if cell.material_basis != "WHOLE_ORE" or (cell.variable == "grade" and cell.denominator_basis != "WHOLE_ORE"):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_WHOLE_ORE_MATERIAL_OR_DENOMINATOR_UNBOUND")
    if cell.chemical_basis != "TREO" or cell.conflict:
        raise DocumentError("SCIENTIFIC_CONFLICT", "CERIUM_AGGREGATE_ORIGINAL_QUANTITY_CONFLICT")
    spans = _component_spans(pdf, cell, spec)
    native = cell.evidence_context["native_table_binding"]
    unit = printed_unit(spans["unit"].text)
    if unit is None:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_COMPONENT_UNIT_UNBOUND")
    target = cell.normalized_unit
    precision = native.get("reported_significant_figures")
    try:
        total = converted_reported_interval(cell.token, cell.raw_unit, target, precision)
        component = converted_reported_interval(spans["value"].text, unit, target, precision)
    except (ArithmeticError, ValueError) as error:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_COMPONENT_QUANTITY_OR_UNIT_UNSUPPORTED") from error
    point, low, high = reconcile_cerium_quantity(component, total=total)
    ce, ce_low, ce_high = reconcile_cerium_quantity(component)
    max_fraction = {"ppm": 1_000_000, "%": 100}.get(target)
    if max_fraction is not None and high > max_fraction:
        raise DocumentError("SCIENTIFIC_CONFLICT", "CERIUM_CORRECTED_TREO_OUTSIDE_PHYSICAL_RANGE")
    return {
        "raw_total": {"token": cell.token, "unit": cell.raw_unit, "value_anchor": native["value_anchor"]},
        "raw_cerium": {"token": spans["value"].text, "unit": unit,
                       "anchors": {role: anchor.to_dict() for role, anchor in spans.items()}},
        "raw_total_in_normalized_unit": list(map(str, total)),
        "raw_cerium_in_normalized_unit": list(map(str, component)),
        "normalized_decimal": str(point), "normalized_interval": [str(low), str(high)],
        "normalized_cerium_decimal": str(ce), "normalized_cerium_interval": [str(ce_low), str(ce_high)],
        "normalized_unit": target, "reported_significant_figures": precision, "formula": "TREO − Ce2O3 + CeO2",
    }


def _reconciled_cell(cell, quantities):
    chemistry_gap = "TREO_CHEMICAL_DEFINITION_UNBOUND"
    context = cell.evidence_context or {}
    native = context.get("native_table_binding", {})
    remaining = [issue for issue in native.get("contextual_holds", ()) if issue != chemistry_gap]
    updated = dict(context, native_table_binding={**native, "contextual_holds": remaining}) if native else context
    chemistry = cell.chemical_basis or ("TREO" if cell.variable == "ore_mt" and cell.material_basis == "WHOLE_ORE" else None)
    issue = (remaining[0] if remaining else None) if cell.evidence_issue == chemistry_gap else cell.evidence_issue
    return replace(cell, chemical_correction=quantities.get(cell.variable), chemical_basis=chemistry,
                   evidence_issue=issue, evidence_context=updated or None)


def verify_cerium_statement(pdf, review, statement, canonical_members):
    """Return a normalized statement only from exact same-ore printed quantities."""
    if not statement.primary or statement.resource_class != "MINERAL_RESOURCE" or statement.chemical_reconciliation:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_PRIMARY_MINERAL_RESOURCE_REQUIRED")
    wanted = set(canonical_members)
    if len(wanted) != 15 or _OXIDES[1] not in wanted or _OXIDES[0] in wanted:
        raise ValueError("Cerium reconciliation requires the canonical 15-member TREO definition")
    native_members = wanted - {_OXIDES[1]} | {_OXIDES[0]}
    definitions = _definition_witness(pdf, statement, native_members)
    originals = [cell for cell in statement.measurements if cell.variable in _ROLES]
    use = {cell.variable: cell for cell in originals}
    if len(use) != len(originals) or "grade" not in use or set(review) != set(use):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CERIUM_COMPONENT_REQUIRED_FOR_EACH_TREO_QUANTITY")
    quantities = {field: _quantity_proof(pdf, cell, review[field]) for field, cell in use.items()}
    factor, low, high = cerium_factor(*_OXIDES)
    receipt = {
        "rule": CERIUM_RULE, "decision": _POLICY["decision"], "policy_sha256": CERIUM_POLICY_SHA256,
        "source_sha256": pdf.source_sha256, "source_species": _OXIDES[0], "target_species": _OXIDES[1],
        "scope": statement.scope, "category": statement.category,
        "cutoff_preserved": [statement.cutoff, statement.cutoff_unit, statement.cutoff_analyte],
        "source_treo_members": sorted(native_members), "normalized_treo_members": sorted(wanted),
        "factor": str(factor), "factor_interval": [str(low), str(high)], "atomic_weights": _POLICY["weights"],
        "atomic_weights_version": _POLICY["atomic_weights_version"], "atomic_weights_source": _POLICY["source"],
        "definition": definitions, "quantities": quantities,
    }
    receipt["reconciliation_sha256"] = digest(receipt)
    return replace(
        statement, chemical_reconciliation=receipt, research_flags=(*statement.research_flags, CERIUM_FLAG),
        measurements=tuple(_reconciled_cell(cell, quantities) if cell.variable in {"ore_mt", *_ROLES} else cell
                           for cell in statement.measurements),
    )


def verify_cerium_ledger(raw, scope_name, proof):
    """Verify that persisted evidence belongs to the released original statement."""
    if (proof.get("rule") != CERIUM_RULE or proof.get("policy_sha256") != CERIUM_POLICY_SHA256
            or proof.get("source_sha256") != raw.source_sha or proof.get("scope") != scope_name
            or proof.get("category") != raw.category
            or proof.get("reconciliation_sha256") != digest({key: value for key, value in proof.items()
                                                            if key != "reconciliation_sha256"})):
        raise ValueError("Unbound cerium reconciliation")


def replay_cerium_quantity(raw, candidate, scope_name, proof):
    """Verify one persisted correction against its anchored inputs and normalized record."""
    verify_cerium_ledger(raw, scope_name, proof)
    data = proof["quantities"][raw.variable]
    total, component = data["raw_total"], data["raw_cerium"]
    if ((total["token"], total["unit"]) != (raw.raw_value, raw.raw_unit)
            or raw.material_basis != candidate.material_basis or candidate.material_basis != "WHOLE_ORE"
            or candidate.unit != data["normalized_unit"]):
        raise ValueError("Cerium correction differs from the bound original quantity")
    point, low, high = recompute_cerium_quantity(data)
    if Decimal(candidate.value) != point or data["normalized_interval"] != [str(low), str(high)]:
        raise ValueError("Cerium correction differs from the independently recomputed value")
    return point, low, high


def recompute_cerium_quantity(data):
    """Reconstruct a correction from its original reported quantity proof."""
    total, component = data["raw_total"], data["raw_cerium"]
    target, precision = data["normalized_unit"], data["reported_significant_figures"]
    native_total = converted_reported_interval(total["token"], total["unit"], target, precision)
    native_component = converted_reported_interval(component["token"], component["unit"], target, precision)
    return reconcile_cerium_quantity(native_component, total=native_total)


def normalize_reconciled_cerium(item, target_unit, source_context, target_context, definitions, proof):
    """Produce the existing normalization contract for a replayed D12 correction."""
    raw, candidate = item.raw, item.candidate
    unit_change = exact_unit_exponent(candidate.unit, target_unit)
    values = replay_cerium_quantity(raw, candidate, item.scope.name, proof)
    with localcontext() as arithmetic:
        arithmetic.prec = max(len(value.as_tuple().digits) for value in values)
        point, low, high = (value.scaleb(unit_change) for value in values)
    receipt = {
        "schema_version": SCHEMA_VERSION, "layer": "SHADOW", "status": "NORMALIZED",
        "reason": "EVIDENCE_BOUND_CERIUM_RECONCILIATION", "original_token": raw.raw_value,
        "original_unit": raw.raw_unit, "target_unit": target_unit, "source_sha256": raw.source_sha,
        "observation_id": raw.raw_record_id, "evidence_anchor_id": item.anchor.anchor_id,
        "original_context": asdict(source_context), "target_context": asdict(target_context),
        "context_evidence": (*definitions, *proof["definition"]), "value": format(point, "f"),
        "rounding_interval": (format(low, "f"), format(high, "f")), "transform": {
            "policy_version": CERIUM_RULE, "factor": str(Decimal(1).scaleb(unit_change)), "decision": _POLICY["decision"],
            "reconciliation_sha256": proof["reconciliation_sha256"], "quantities": proof["quantities"][raw.variable],
            "formula": "reported TREO – original Ce2O3 + normalized CeO2, with exact unit conversion",
        },
    }
    return NormalizationResult(digest(receipt), **receipt)
