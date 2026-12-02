"""Inventory the scientific evidence needed by Census targets without a formal formula."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from au_ree_v3.census_science import HEAVY, MAGNET, SPECIES
from au_ree_v3.comparability import NDPR_SPECIES
from au_ree_v3.normalization import exact_unit_exponent
from au_ree_v3.numeric_routes import SCHEMA as NUMERIC_SCHEMA


SCHEMA = "census-derivation-route-inventory-v1"
MISSING = "NO_REGISTERED_FORMULA_FOR_FIELD"
SPECIES_BY_FIELD = {f"{species.lower()}_kt": species for species in SPECIES}
GROUPS = {
    "ndpr_kt": ("NdPr", NDPR_SPECIES),
    "hree8_kt": ("HREE8", HEAVY),
    "recalculated_magnet_oxide_kt": ("MAGNET4", MAGNET),
}
INDIVIDUAL = "ORE_MT_X_OXIDE_PPM_X_0_001"
COMPLETE = "SUM_COMPLETE_MATCHED_OXIDE_SET"
DENOMINATOR = "SOURCE_TREO_PLUS_Y_MINUS_CE2O3_PLUS_CEO2"
RESIDUAL = "RECONCILED_AGGREGATE_OXIDE_RESIDUAL_KT"
BLOCKS = "SUM_RECONCILED_RESOURCE_BLOCK_MASSES"
CERIUM_DIFFERENCE = "DERIVED_SAME_ROW_TREO_MINUS_TREO_EX_CEO2_X_MATCHED_ORE_MT_X_0_001"
NDPR_AGGREGATE = "SOURCE_COMBINED_NDPR_OXIDE_PPM_X_ORE_MT"
# Frozen V2 reused this provenance label in its generic division branch.
# Its separate Ce2O3 exception pins a 2015 source outside this audited cohort.
_PARTIAL = {
    "COUNT_CANONICAL_INDIVIDUAL_OXIDES": (
        "DISCLOSED_CANONICAL_MEMBER_COUNT", "count(distinct disclosed canonical oxide species)",
        "An original table inventory must establish coverage and deduplicate equivalent forms and alternative rows.",
    ),
    "SUM_AVAILABLE_MATCHED_OXIDES_NOT_TOTAL_RESOURCE": (
        "PARTIAL_DISCLOSED_OXIDE_MASS", "sum(mass_kt of disclosed, deduplicated members)",
        "Keep the explicit included-member list and uncovered species. Partial mass differs from complete TREO.",
    ),
    "AVAILABLE_OXIDE_SUM_DIVIDED_BY_MATCHED_TREO": (
        "PARTIAL_DISCLOSED_OXIDE_SHARE", "partial disclosed oxide mass (kt) / matched positive TREO mass (kt)",
        "The disclosed subset and denominator must share one source statement and oxide definition.",
    ),
}
_REQUIRED = (
    "Versioned approved Census use; exact edition and cutoff decision; original cell locators and token precision.",
    "Bind the same Project, resource statement, scope, date, JORC category and cutoff; keep unsupported relationships open.",
)


def _members(species):
    return tuple(f"oxide:{member}" for member in sorted(species))


def _recipe(name, expression, roles, extra, *, existing_use="NONE"):
    return {"group": name, "expression": expression, "roles": list(roles),
            "scientific_requirements": [*_REQUIRED, extra], "existing_use": existing_use}


def recipe(target):
    method, field = target["historical_method"], target["column_id"]
    if method == INDIVIDUAL:
        species = SPECIES_BY_FIELD[field]
        return _recipe("INDIVIDUAL_OXIDE_MASS", "ore Mt × matching whole-ore oxide ppm × 0.001",
                       ("ore_mt", "grade", *_members((species,))),
                       "Require the exact oxide in the declared TREO member set, common dry whole-ore basis and compatible precision.",
                       existing_use="SHADOW_COMPONENT_MASS")
    if method == COMPLETE and field == "has_four_magnet_oxides":
        return _recipe("FOUR_MAGNET_OXIDE_DISCLOSURE", "all four native oxide members are explicitly disclosed",
                       _members(MAGNET), "A typed disclosure may survive precision conflict that withholds a mass calculation.",
                       existing_use="GOVERNED_DESCRIPTIVE_DISCLOSURE")
    if method == COMPLETE:
        name, species = GROUPS[field]
        return _recipe(f"COMPLETE_{name}_MASS", "sum(matching contained masses of the complete specified member set)",
                       ("ore_mt", "grade", *_members(species)),
                       "Require every member with same basis and propagated intervals; omit the result for partial or conflicting evidence.",
                       existing_use="SHADOW_COMPLETE_GROUP_MASS")
    if method in _PARTIAL:
        name, expression, extra = _PARTIAL[method]
        roles = ("any_disclosed_oxide",)
        if method != "COUNT_CANONICAL_INDIVIDUAL_OXIDES":
            roles += ("ore_mt",)
        if method == "AVAILABLE_OXIDE_SUM_DIVIDED_BY_MATCHED_TREO":
            roles += ("contained_treo_kt",)
        return _recipe(name, expression, roles, extra)
    if method == DENOMINATOR:
        return _recipe("MAGNET_SHARE_MATCHED_TREO", "100 × magnet4 mass / matched TREO mass",
                       ("ore_mt", "grade", *_members(MAGNET)),
                       "Require four same-basis oxide masses and a positive TREO denominator defined for the same statement.")
    if method == RESIDUAL:
        species = SPECIES_BY_FIELD[field]
        return _recipe("AGGREGATE_OXIDE_MASS_RECONCILIATION",
                       "match named-group mass (t) to published component mass (t) + sum(all other member masses (t))",
                       (f"published_component_mass:{species}", "published_named_group_mass", "all_other_member_masses"),
                       "Reconcile every printed mass through block totals and rounding. A residual cannot replace a conflicting printed species label.")
    if method == BLOCKS:
        species = SPECIES_BY_FIELD[field]
        return _recipe("DISJOINT_BLOCK_OXIDE_MASS_SUM", "sum(disjoint block oxide masses in t) / 1000",
                       (f"block_masses:{species}", "block_ore_tonnages", "block_grade_reconciliation"),
                       "Require complete, non-overlapping blocks and reconcile their mass, tonnage and published precision to the intended scope.")
    if method == CERIUM_DIFFERENCE:
        return _recipe("CERIUM_MASS_FROM_PAIRED_TREO_GRADES",
                       "ore Mt × (matched TREO ppm − matching TREO-ex-CeO2 ppm) × 0.001",
                       ("ore_mt", "grade", "grade_ex_ceo2"),
                       "Confirm sole species difference is CeO2, use same ore basis and propagate independent rounding through the difference.")
    if method == NDPR_AGGREGATE:
        return _recipe("REPORTED_NDPR_AGGREGATE_MASS", "ore Mt × reported (Nd2O3 + Pr6O11) ppm × 0.001",
                       ("ore_mt", "reported_ndpr_ppm"),
                       "Require publisher's named NdPr chemical definition; test against any separately reported constituent sum.",
                       existing_use="SHADOW_REPORTED_GROUP_MASS")
    raise ValueError(f"Unmapped Census derivation method {method}")


def _unit_matches(unit, expected):
    try:
        exact_unit_exponent(unit, expected)
    except ValueError:
        return False
    return True


def _position_roles(position):
    native = position["native_unit"]
    variable, basis = position["variable"], position["chemical_basis"]
    if variable in {"ore_mt", "contained_treo_kt"} and _unit_matches(native, "Mt"):
        return [variable]
    if not _unit_matches(native, "ppm"):
        return []
    if (variable, basis) == ("grade", "TREO") or variable == "grade_ex_ceo2" and basis == "TREO-CeO2":
        return [variable]
    if variable in {"ndpr_ppm", "reported_resource_ndpr_ppm"} and basis in {"NdPr_OXIDES", "Nd2O3+Pr6O11"}:
        return ["reported_ndpr_ppm"]
    if basis in SPECIES and variable == f"{basis.lower()}_ppm":
        return [f"oxide:{basis}", "any_disclosed_oxide"]
    return []


_TABLE = re.compile(r"^Table\s+([0-9]+(?:[-.]\d+)*)\b", re.I)


def _same_table(left, right):
    a, b = _TABLE.match(left), _TABLE.match(right)
    return " ".join(left.casefold().split()) == " ".join(right.casefold().split()) or bool(a and b and a[1] == b[1])


def _on_route(record, source_rows, *, require_all_inputs=False):
    inputs = record.get("inputs", [])
    if require_all_inputs:
        context = record.get("context", {})
        bindings = {(i["source_sha256"], i["scope_id"], i["statement_id"]) for i in inputs}
        if not inputs or bindings != {(context["source_sha256"], context["scope_id"], context["statement_id"])}:
            return False
    return any(i["source_sha256"] == r["source_sha256"] and i["physical_page"] == r["physical_page"]
               and _same_table(i["table"], r["table"]) and i["row"].casefold() == r["row_label"].casefold()
               for i in inputs for r in source_rows.values())


def _proof(record):
    return {"derivation_id": record.get("derivation_id"), "reason": record.get("reason"),
            "formula_id": record.get("formula", {}).get("id"),
            "input_observation_ids": [i["observation_id"] for i in record.get("inputs", ())],
            "source_sha256": sorted({i["source_sha256"] for i in record.get("inputs", ())})}


def _science_layers(cell, science):
    key, field = cell["project_id"], cell["column_id"]
    rows = cell["source_rows"]
    candidates = [r for r in science.get("derived_candidates", ()) if r["project_id"] == key
                  and r["census_column"] == cell["column"] and r["status"] == "SHADOW_VALIDATED"
                  and _on_route(r, rows, require_all_inputs=True)]
    rejects = {field, field.replace("_kt", "_ppm"), "oxide_mass"}
    if field == "recalculated_magnet_oxide_kt":
        rejects.add("magnet_recalculated_kt")
    if field in {"reported_oxide_sum_kt", "oxide_sum_over_treo"}:
        rejects.add("complete_oxide_sum_kt")
    if field == "magnet_pct_of_treo":
        rejects.add("magnet_recalculated_kt")
    conflicts = [r for r in science.get("rejected_derivations", ()) if r["project_id"] == key and r["key"] in rejects
                 and r["status"] == "SCIENTIFIC_CONFLICT" and _on_route(r, rows)]
    disclosure = science.get("verified_magnet_oxide_disclosure", {}).get(key)
    disclosed = (field == "has_four_magnet_oxides" and cell["existing_census_origin"] == "EVIDENCE_REFERENCE"
                 and disclosure and _on_route(disclosure, rows, require_all_inputs=False))
    return {"shadow_matches": [_proof(r) for r in candidates], "related_science_conflicts": [_proof(r) for r in conflicts],
            "existing_governed_descriptive": bool(disclosed)}


def _native_input_coverage(rows, by_statement, roles):
    coverage = []
    for statement_id, basic in sorted(rows.items()):
        hits = by_statement.get(statement_id, {})
        available = {role: hits[role] for role in roles if role in hits}
        coverage.append({
            "statement_id": statement_id, "source_sha256": basic["source_sha256"],
            "physical_page": basic["physical_page"], "row_locator": basic["row_locator"],
            "observed_role_evidence": available, "unbound_roles": sorted(set(roles) - available.keys()),
            "qualifier_states": {k: v["status"] for k, v in basic["qualifiers"].items()},
        })
    return coverage


def assess(numeric, relationships, science):
    if numeric.get("status") != "PASS" or numeric["schema"] != NUMERIC_SCHEMA:
        raise ValueError("Formula audit requires the verified numeric route receipt")
    if relationships["database_sha256"] != numeric["database_sha256"]:
        raise ValueError("Formula audit relationship database differs from the numeric route receipt")
    by_statement = defaultdict(lambda: defaultdict(list))
    for identity, position in sorted(relationships["positions"].items()):
        for role in _position_roles(position):
            by_statement[position["statement_id"]][role].append(
                {"candidate_id": identity, "locator": position["value_anchor"]["locator"]})
    cells, kinds = [], {}
    for cell in numeric["cells"]:
        if cell["reason"] != MISSING:
            continue
        spec = recipe(cell)
        group = spec.pop("group")
        layers = _science_layers(cell, science)
        fields = {k: cell[k] for k in ("project_id", "column", "column_id", "historical_method")}
        coverage = _native_input_coverage(cell["source_rows"], by_statement, spec["roles"])
        cells.append({
            **fields, "formula_group": group, "required_native_roles": spec["roles"],
            "existing_v3_evidence": layers, "formal_application_status":
                "NOT_APPLICABLE" if group == "FOUR_MAGNET_OXIDE_DISCLOSURE" else "BLOCKED",
            "exact_statement_input_coverage": coverage,
            "complete_role_set_found": any(not row["unbound_roles"] for row in coverage),
        })
        group_spec = {key: value for key, value in spec.items() if key != "roles"}
        if kinds.setdefault(group, group_spec) != group_spec:
            raise ValueError("Formula group semantics vary across cells")
    distribution = Counter(row["formula_group"] for row in cells)
    keys = {(row["project_id"], row["column_id"]) for row in cells}
    if len(cells) != len(keys) or len(cells) != numeric["coverage"]["reasons"][MISSING]:
        raise ValueError("Formula audit does not cover each expected unique cell")
    return {"schema": SCHEMA, "status": "PASS", "group_inventory": {
        group: {**spec, "cells": distribution[group]} for group, spec in sorted(kinds.items())},
        "summary": {"cells": len(cells), "exact_target_validated_shadow": sum(
            bool(c["existing_v3_evidence"]["shadow_matches"]) for c in cells),
            "related_science_conflicts": sum(bool(c["existing_v3_evidence"]["related_science_conflicts"]) for c in cells),
            "existing_governed_descriptive": sum(c["existing_v3_evidence"]["existing_governed_descriptive"] for c in cells),
            "complete_candidate_role_sets": sum(c["complete_role_set_found"] for c in cells),
            "missing_candidate_role_sets": sum(not c["complete_role_set_found"] for c in cells),
            "new_formal_cells": 0},
        "cells": sorted(cells, key=lambda row: (row["formula_group"], row["project_id"], row["column_id"])),
        "note": "Physical candidate roles cover the pinned SQLite cohort; absent roles require source search. This inventory performs no calculations or promotions."
    }


def _read(path):
    raw = path.read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--numeric", type=Path, required=True)
    parser.add_argument("--expected-numeric-sha256", required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--display", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    numeric, numeric_sha = _read(args.numeric)
    display, display_sha = _read(args.display / "display_package_receipt.json")
    build, build_sha = _read(args.build / "build_receipt.json")
    census, census_sha = _read(args.build / "census/census_receipt.json")
    if (numeric_sha != args.expected_numeric_sha256 or numeric["input_sha256"]["display_receipt"] != display_sha
            or numeric["build_receipt_sha256"] != build_sha or display["build_receipt_sha256"] != build_sha
            or build["scientific_artifacts"]["census/census_receipt.json"] != census_sha):
        raise ValueError("Census derivation route evidence does not match the frozen receipt pins")
    report = assess(numeric, display["statement_relationships"], census["science_views"])
    report["input_sha256"] = {"numeric": numeric_sha, "display_receipt": display_sha,
                              "build_receipt": build_sha, "census_receipt": census_sha}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
