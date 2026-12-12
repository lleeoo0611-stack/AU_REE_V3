"""Evaluate and ablate the approved researcher rules on a frozen set of Census proposals."""

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import re

from .census_display_recovery import select_readback_items
from .contracts import canonical_json
from .census_resource_rebinding import reconcile_restatement
from .normalization import reported_interval
from .researcher_resource_rules import (
    CUTOFF, DATES, LABEL, RESTATEMENT, SCOPE, SCREENS, cutoff_receipt, date_receipt, label_receipt,
    restatement_receipt, scope_receipt,
)
from .resource_table_binding import candidate_header_role

RULES = tuple(SCREENS)
SCENARIOS = {"A": frozenset(RULES), "B0": frozenset(), **{
    f"B{offset}": frozenset(RULES) - {rule} for offset, rule in enumerate(RULES, 1)
}}
TARGET_REASONS = frozenset({
    "EVIDENCE_UNBOUND", "PUBLICATION_DATE_UNBOUND", "JORC_CLASSIFICATION_UNBOUND",
    "PROJECT_SCOPE_UNBOUND", "APPLICABILITY_UNPROVEN",
})
MRE_FIELDS = frozenset({"mre_scope", "mre_status", "mre_date", "mre_cutoff"})
RESOURCE_FIELDS = frozenset(f"{tag}_{field}" for tag in ("mi", "inf") for field in ("ore_mt", "treo_grade", "treo_kt"))
COMPOSITION_FIELDS = frozenset({"ndpr", "magnet_reo", "hree_dytb", "elements_reported"})
_SCOPE_SPACE = re.compile(r"[^\w]+")
_MASS_EXPONENT = {"Mt": 0, "kt": -3, "t": -6}
_CONTAINED_EXPONENT = {"Mt": 6, "kt": 3, "t": 0, "kg": -3}
_GRADE_EXPONENT = {"%": 4, "ppm": 0}


def is_resource_field(field):
    return field in MRE_FIELDS or field in RESOURCE_FIELDS or field in COMPOSITION_FIELDS or field.startswith("el_")


def _canonical_scope(value):
    return _SCOPE_SPACE.sub(" ", value.casefold()).strip()


def _interval(measurement, exponents):
    fields = measurement["fields"]
    token = fields["raw_value"]
    return tuple(value.scaleb(exponents[fields["raw_unit"]]) for value in reported_interval(token))


def check_native_resource_triplet(row, field):
    """Check the printed precision of one positioned tonnage, grade and contained-mass row."""
    prefix = field.partition("_")[0]
    table = row["measurements"]
    keys = [f"{prefix}_{role}" for role in ("ore_mt", "treo_grade", "treo_kt")]
    if prefix not in {"mi", "inf"} or not all(key in table for key in keys):
        return {"status": "BLOCKED", "missing_columns": [key for key in keys if key not in table]}
    values = [table[key] for key in keys]
    measurements = [value["fields"] for value in values]
    if ({row["statement_id"]} != {item["statement_id"] for item in measurements}
            or {row["category"]} != {item["category"] for item in measurements}
            or {row["scope"]} != {item["scope"] for item in measurements}
            or len({item["material"] for item in measurements}) != 1
            or measurements[1]["basis"] != measurements[2]["basis"] or measurements[1]["basis"] != "TREO"):
        return {"status": "FAIL", "detail": "TRIPLET_CONTEXT_DIFFERENT"}
    try:
        ore, grade, contained = [_interval(v, e) for v, e in zip(
            values, (_MASS_EXPONENT, _GRADE_EXPONENT, _CONTAINED_EXPONENT), strict=True)]
    except (InvalidOperation, KeyError, ValueError):
        return {"status": "FAIL", "detail": "TRIPLET_UNIT_OR_PRECISION_UNBOUND"}
    expected = ore[1] * grade[1], ore[2] * grade[2]
    observed = contained[1], contained[2]
    passed = all(value[0] > 0 for value in (ore, grade, contained)) and grade[0] <= 1_000_000
    passed = passed and max(expected[0], observed[0]) <= min(expected[1], observed[1])
    return {
        "status": "PASS" if passed else "FAIL", "method": "SAME_TABLE_ARITHMETIC", "statement_id": row["statement_id"],
        "expected_contained_t": [str(n) for n in expected], "reported_contained_t": [str(n) for n in observed],
        "operands": [{k: value["fields"][k] for k in ("raw_value", "raw_unit", "native_precision")}
                     | {"locator": value["proof"]["locator"]} for value in values],
    }


def _class_group(row):
    return "inf" if row["category"] == "INFERRED_ONLY" else "mi"


def _context_agrees(row, siblings):
    return all(any(
        item["statement_id"] == row["statement_id"] and item["category"] == row["category"]
        and _canonical_scope(item["scope"]) == _canonical_scope(row["scope"])
        for item in used
    ) for used in siblings if used)


def _scope_known(row, entries):
    target = _canonical_scope(row["scope"])
    return bool(target and any(_canonical_scope(item["scope"] or item["value"]) == target for item in entries))


def _metadata_proposal(row, field, details):
    if field == "mre_date":
        value = (details[DATES] or {}).get("value")
    elif field == "mre_cutoff":
        raw = details[CUTOFF]
        old = row["cutoff"]
        value = raw["value"] if raw else (" ".join((old["amount"], old["unit"], old["analyte"])) if old else None)
        if raw and raw["cutoff_basis"] != "NOT_STATED":
            value += " " + raw["cutoff_basis"].removesuffix(" " + raw["raw_unit"])
    elif field == "mre_scope":
        value = row["scope"]
    else:
        value = "有 MRE（展示證據）"
    if not value:
        return None
    witness = None
    if field == "mre_date":
        witness = next(iter(details[DATES]["estimate_date_witnesses"]), None)
    if field == "mre_cutoff" and details[CUTOFF]:
        witness = details[CUTOFF]["cutoff_witness"]
    proof = row["evidence"]
    if witness:
        proof = {**proof, "page": witness["physical_page"], "quote": witness["quote"], "locator": witness["locator"]}
    return {"value": value, "proof": proof, "fields": {"scope": row["scope"], "category": row["category"],
            "statement_id": row["statement_id"]}}


def _traits(row, field, measurement, known_scope, cutoff):
    proof, witnesses = row["evidence"], row["witnesses"]
    dated, date_problem = date_receipt(proof, row["roles"], witnesses, cutoff)
    restated = restatement_receipt(row["cover"], witnesses, proof,
                                   (row["roles"].get("ESTIMATE_EFFECTIVE_DATE", {}).get("value") or {}).get("date"))
    outcomes = {DATES: dated, RESTATEMENT: restated, CUTOFF: cutoff_receipt(witnesses), SCOPE: scope_receipt(witnesses)}
    required = set()
    if field == "mre_date" and (not dated or dated["date_basis"] == "UPPER_BOUND_BY_PUBLICATION"):
        required.add(DATES)
    if not known_scope:
        required.add(SCOPE)
    if restated:
        required.add(RESTATEMENT)
    if field == "mre_cutoff" and not row["cutoff"]:
        required.add(CUTOFF)
    if measurement and measurement.get("tiers") and not candidate_header_role(
            measurement["header"]["text"], measurement["fields"]["raw_unit"]):
        required.add(LABEL)
        header = measurement["header"]["text"]
        parents = [tier["text"] for tier in measurement["tiers"] if tier != measurement["header"]]
        outcomes[LABEL] = label_receipt(row["row_label"], header, inherited=parents)
    return required, outcomes, date_problem


def _hard_resource_check(row, field, project, arithmetic):
    if field in RESOURCE_FIELDS:
        tag = _class_group(row)
        siblings = [project["cells"][other]["entries"] for other in RESOURCE_FIELDS
                    if other != field and other.startswith(tag + "_")]
        if not _context_agrees(row, siblings):
            return "RESOURCE_STATEMENT_CONFLICT"
        return {"PASS": "", "FAIL": "ROUNDING_CONFLICT", "BLOCKED": "RESOURCE_QUANTITY_PAIR_UNBOUND"}[arithmetic["status"]]
    if field.startswith("el_"):
        tag = _class_group(row)
        existing = [project["cells"][f"{tag}_{suffix}"]["entries"] for suffix in ("ore_mt", "treo_grade")]
        if row["category"] == "TOTAL" or not all(existing) or not _context_agrees(row, existing):
            return "RESOURCE_STATEMENT_UNBOUND"
    return ""


def native_proposals(project, needed, rows, cutoff, conflicts, entry):
    """Use only rows already bound by the production native table and qualifier readers."""
    selected = project["cells"]["mre_scope"]["entries"]
    for row in rows:
        known = _scope_known(row, selected)
        for field in sorted(needed & (row["measurements"].keys() | MRE_FIELDS)):
            measurement = row["measurements"].get(field)
            required, details, date_problem = _traits(row, field, measurement, known, cutoff)
            data = measurement or _metadata_proposal(row, field, details)
            if data is None:
                continue
            proof = data["proof"]
            then = details[DATES] or {}
            fields = {**data["fields"], "statement_date": then["value"] if then.get("date_basis") == "DISCLOSED" else ""}
            scope = details[SCOPE] if SCOPE in required else None
            if scope:
                fields["scope_basis"] = scope["scope_basis"]
            if field == "mre_date":
                fields["date_basis"] = then.get("date_basis", "")
            arithmetic = check_native_resource_triplet(row, field) if field in RESOURCE_FIELDS else None
            blocker = date_problem if date_problem in {"PUBLICATION_DATE_UNBOUND", "DATE_CONFLICT"} or field == "mre_date" else ""
            blocker = blocker or _hard_resource_check(row, field, project, arithmetic)
            if selected and not known:
                blocker = blocker or "PROJECT_SCOPE_UNBOUND"
            if field in conflicts:
                blocker = "VALUE_CONFLICT"
            applicable = required | ({"mre_date": {DATES}, "mre_cutoff": {CUTOFF}}.get(field, set()))
            rules_passed = {rule: details[rule] for rule in sorted(applicable) if details.get(rule)}
            if field == "mre_cutoff" and not details[CUTOFF] and row["cutoff"]:
                rules_passed[CUTOFF] = {"basis_source": "EXISTING_TABLE_QUALIFIER", "cutoff": row["cutoff"]}
            comparison = None
            if RESTATEMENT in required and measurement:
                matched, rule, comparison = reconcile_restatement(row, field, measurement, details[RESTATEMENT], rows)
                if comparison:
                    blocker = "VALUE_CONFLICT"
                    rules_passed.pop(RESTATEMENT, None)
                elif rule:
                    rules_passed[RESTATEMENT] = rule
                    data = matched
                    proof = matched["proof"]
                    fields.update(matched["fields"])
                    fields["statement_date"] = then["value"] if then.get("date_basis") == "DISCLOSED" else ""
            if field in conflicts:
                rules_passed.pop(RESTATEMENT, None)
            if project["cells"][field]["status"] == "NOT_APPLICABLE":
                blocker = "CENSUS_VALUE_NOT_APPLICABLE"
            value = entry(data["value"], "AS_REPORTED_RESOURCE", {
                **proof, "metadata": {**proof["metadata"], "researcher_rules": rules_passed,
                                       **({"same_table_value_check": arithmetic} if arithmetic else {})},
            }, **fields)
            yield field, {
                "entry": value, "required": sorted(required), "applicable": sorted(applicable), "passed": rules_passed,
                "blocking_reason": blocker, "value_check": arithmetic, "source_role": "RESTATEMENT" if details[RESTATEMENT] else "ORIGINAL",
                "labels": measurement["tiers"] or [measurement["header"]] if measurement else [], "row_label": row["row_label"],
                "restatement_conflict": comparison,
            }


def select_trial_items(field, items):
    """Reuse the production reducer for its resource and issuer reference lanes."""
    if is_resource_field(field) or field == "issuer_website":
        return select_readback_items(field, items)
    # The existing specialty adapters already return purpose-validated records.
    groups = defaultdict(list)
    for item in items:
        signature = (item["value"], item["scope"], item["unit"], canonical_json(item.get("context", {})))
        groups[signature].append(item)
    if field == "tenements":
        return tuple(min(group, key=canonical_json) for group in groups.values())
    if field in {"latest_study", "latest_announcement"} and items:
        latest = max(item["statement_date"] for item in items)
        groups = {key: [item for item in rows if item["statement_date"] == latest] for key, rows in groups.items()}
        groups = {key: group for key, group in groups.items() if group}
    return (min(next(iter(groups.values())), key=canonical_json),) if len(groups) == 1 else ()


def trial_choice(field, proposals, enabled):
    items = [p["entry"] for p in proposals if not p["blocking_reason"] and set(p["required"]) <= enabled
             and set(p["required"]) <= p["passed"].keys()]
    if not items:
        return ()
    # The existing selector handles duplicate editions, cutoff differences and class context.
    return select_trial_items(field, items)


def choices_by_scenario(cells):
    return {name: {key: selected for key, options in cells.items()
                   if (selected := trial_choice(key[1], options, enabled))}
            for name, enabled in SCENARIOS.items()}


def baseline_reference(cells):
    """Independent R317 reader reduction on inputs that require no post-R317 decision."""
    return {key: current for key, options in cells.items()
            if (current := select_trial_items(key[1], [source["entry"] for source in options
                                                         if not source["required"] and not source["blocking_reason"]]))}


def validate_stacks(choices):
    """Prevent choosing differing table rows across new positions of the same resource class."""
    for selected in choices.values():
        rows = defaultdict(set)
        fields = defaultdict(set)
        project_scopes, project_bases = defaultdict(set), defaultdict(set)
        resource_cells = defaultdict(set)
        for (pid, field), items in tuple(selected.items()):
            if is_resource_field(field):
                project_scopes[pid].update(_canonical_scope(item["scope"]) for item in items if item["scope"])
                project_bases[pid].update(item["scope_basis"] for item in items if item.get("scope_basis"))
                resource_cells[pid].add(field)
            if field not in RESOURCE_FIELDS:
                continue
            key = (pid, field.partition("_")[0])
            rows[key].update(item["statement_id"] for item in items)
            fields[key].add(field)
        for key, signatures in rows.items():
            if len(signatures) > 1:
                for field in fields[key]:
                    selected.pop((key[0], field), None)
        for pid, scopes in project_scopes.items():
            if len(scopes) > 1 or len(project_bases[pid]) > 1:
                for field in resource_cells[pid]:
                    selected.pop((pid, field), None)


def scenario_summary(choices):
    active, baseline = choices["A"], choices["B0"]
    overlaps = Counter()
    independent = {}
    for index, rule in enumerate(RULES, 1):
        removed = choices[f"B{index}"]
        independent[rule] = {"difference_A_minus_disabled": len(active) - len(removed),
                             "lost_cells": [list(key) for key in sorted(active.keys() - removed.keys())]}
    for key in active:
        mandatory = [rule for index, rule in enumerate(RULES, 1) if key not in choices[f"B{index}"]]
        if len(mandatory) > 1:
            overlaps[tuple(mandatory)] += 1
    return {
        "scenarios": {name: {"enabled": sorted(SCENARIOS[name]), "written": len(values),
                             "selection_sha256": _selection_digest(values)} for name, values in choices.items()},
        "A_minus_B0": len(active) - len(baseline), "independent": independent,
        "overlaps": [{"rules": list(rules), "cells": count} for rules, count in sorted(overlaps.items())],
    }


def _selection_digest(values):
    from hashlib import sha256

    return sha256(canonical_json([[*key, val] for key, val in sorted(values.items())]).encode()).hexdigest()
