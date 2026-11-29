"""Recheck the fixed 152 Census formula and disclosure targets against verified V3 builds."""

import argparse
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from subprocess import run

from au_ree_v3.census_composition_formulas import (
    BY_GROUP, COLUMNS, REGISTRY_SHA256, RECEIPT_PIN, Quantity, evaluate_formula, verify_assessment,
)
from au_ree_v3.research_delta import ResearchBuild

SCHEMA = "census-composition-admission-replay-v1"
FROZEN_NUMERIC_SHA = "9870df882ce4223242807983b3a061986eaf89ecc3c0df03928a2c2f60ed3fec"
HOLDING = {"FORMAL_SELECTION", "FORMAL_DERIVED", "EVIDENCE_REFERENCE"}
_RELATION = re.compile(r"PDF page (\d+), line (\d+)")
_ROOT = Path(__file__).resolve().parents[1]
INVENTORY = _ROOT / "docs/research/census_derivation_route_inventory_v1.json"
ORACLE = _ROOT / "tests/fixtures/census_component_derivation_oracle_v1.json"


def _source_status(roots, objects):
    status, pages = {}, {}
    for row in roots:
        source = row["source_sha256"]
        page = row["physical_page"]
        if source not in status:
            path = objects / source
            if not path.is_file():
                status[source] = "BLOCKED"
            else:
                with path.open("rb") as body:
                    if file_digest(body, "sha256").hexdigest() != source:
                        raise ValueError(f"Original CAS SHA differs: {source}")
                status[source] = "PASS"
        if status[source] != "PASS":
            continue
        key = source, page
        if key not in pages:
            output = run(["pdftotext", "-layout", "-f", str(page), "-l", str(page), str(objects / source), "-"],
                         capture_output=True, text=True, check=True).stdout
            pages[key] = output.split("\f")[0].splitlines()
        address = _RELATION.fullmatch(row["row_locator"])
        if address is None or int(address[1]) != page:
            raise ValueError(f"Frozen route has an invalid original row address: {row['row_locator']}")
        column = int(address[2]) - 1
        if len(pages[key]) <= column or not " ".join(pages[key][column].split()).startswith(row["row_label"]):
            raise ValueError(f"Frozen route original row no longer replays: {row['row_locator']}")
    return status, pages


def _reading(cells, observed, source_integrity):
    result = {
        "original_sources": sorted({row["source_sha256"] for row in cells["source_rows"].values()}),
        "source_row_locators": sorted({row["row_locator"] for row in cells["source_rows"].values()}),
        "historical_method": cells["historical_method"], "kind": cells["kind"],
        "current_origin": observed["value_origin"], "release_id": observed["release_id"],
        "accepted_value": observed["value"] if observed["value_origin"] in HOLDING else None,
        "formal_formula_id": observed["formula_id"] or None,
        "formal_source_sha256": observed["source_sha256"] or None,
        "first_open_gate": None, "reason": observed["reason"], "checks": {},
    }
    ok = all(source_integrity[sha] == "PASS" for sha in result["original_sources"])
    result["checks"]["ORIGINAL_SHA_AND_LOCATOR"] = "PASS" if ok else "BLOCKED"
    if observed["value_origin"] in HOLDING:
        result["checks"]["RELEASE_LINEAGE"] = "PASS"
        return result
    result["first_open_gate"] = "ORIGINAL" if not ok else "SELECTION"
    return result


def _formula_gates(result, recipe, observed):
    if recipe is None:
        return
    group = recipe["formula_group"]
    result["recipe_id"] = BY_GROUP[group].id
    result["checks"]["VERSIONED_FORMULA_METHOD"] = "PASS"
    result["declared_roles"] = recipe["required_native_roles"]
    result["candidate_row_roles"] = [
        {"source_sha256": row["source_sha256"], "physical_page": row["physical_page"],
         "row_locator": row["row_locator"], "unbound_roles": row["unbound_roles"],
         "qualifier_states": row["qualifier_states"]}
        for row in recipe["exact_statement_input_coverage"]
    ]
    if observed["value_origin"] in HOLDING:
        return
    if recipe["existing_v3_evidence"]["related_science_conflicts"]:
        result["checks"]["CONFLICT"] = "FAIL"
        result["reason"] = "SAME_SCOPE_COMPANION_OXIDE_PRECISION_DISAGREEMENT"
        result["first_open_gate"] = "CONFLICT"
    elif not recipe["complete_role_set_found"]:
        result["checks"]["SAME_STATEMENT_INPUT_ROLE"] = "BLOCKED"
        result["reason"] = "MISSING_REQUIRED_ORIGINAL_FORMULA_ROLE"
        result["first_open_gate"] = "INPUT_ROLE"
    else:
        result["checks"]["FORMAL_INPUT_SCOPE"] = "BLOCKED"
        result["reason"] = "CANDIDATE_QUANTITIES_LACK_SELECTED_STATEMENT_PROOF"
        result["first_open_gate"] = "FORMAL_INPUT_SCOPE"


def _preserved_wolverine(oracle, build):
    project = oracle["project_id"]
    source = oracle["source_sha256"]
    for name, expected in oracle["expected"].items():
        cell = build.census[project, COLUMNS[name.lower()]]
        interval = json.loads(cell["precision"])["rounding_interval"]
        if (cell["source_sha256"] != source or cell["value_origin"] != "FORMAL_DERIVED"
                or Decimal(cell["value"]) != Decimal(expected["value"])
                or list(map(Decimal, interval)) != list(map(Decimal, expected["rounding_interval"]))):
            raise ValueError(f"Published Wolverine component formula changed: {name}")
    for species in oracle["held_components"]:
        cell = build.census[project, COLUMNS[f"{species.lower()}_kt"]]
        if cell["value_origin"] in HOLDING:
            raise ValueError(f"Conflicting Wolverine oxide was admitted to Census: {species}")
    return len(oracle["expected"]), sorted(oracle["held_components"])


def _native_bounds(token, scale=1):
    """Independent printed last-place interval using exact integer fractions."""
    token = token.replace(",", "")
    digits = len(token.partition(".")[2])
    width = Fraction(1, 2 * 10 ** digits)
    center = Fraction(token)
    return (center * scale, max(Fraction(0), center - width) * scale, (center + width) * scale)


def _decimal(fraction):
    return Decimal(fraction.numerator) / Decimal(fraction.denominator)


def _quantity(values):
    return Quantity(*map(_decimal, values))


def _read_native(text, prefix):
    words = text.split()
    if words[:len(prefix)] != prefix:
        raise ValueError("Independent real-source table row is displaced")
    return words[len(prefix):]


def _assay(group, numbers, expected, ctx, source, locators):
    result = evaluate_formula(group, [_quantity(value) for value in numbers], context=ctx)
    exact = tuple(map(_decimal, expected))
    if result.as_tuple() != exact:
        raise ValueError(f"Independent original-source arithmetic differs for {group}")
    return {"status": "PASS", "formula_group": group, "source_sha256": source, "locators": locators,
            "source_challenge_value": str(exact[0]), "source_challenge_rounding_interval": list(map(str, exact[1:])),
            "use": "ORIGINAL_ARITHMETIC_CHALLENGE_ONLY"}


def _circle_valley(pages, source):
    page = pages[source, 2]
    if ("TREO-CeO2 = TREO grade minus CeO2" not in page[29]
            or "NdPr = Nd2O3 + Pr6O11" not in page[31]):
        raise ValueError("Circle Valley original chemistry definitions changed")
    ore, grade, excl, ndpr, _ = map(_native_bounds, _read_native(page[24], ["Total"]))
    ce = grade[0] - excl[0], grade[1] - excl[2], grade[2] - excl[1]
    output = (
        ("CERIUM_MASS_FROM_PAIRED_TREO_GRADES", excl, ce, {"included_members": ["CeO2"],
            "sole_source_definition_difference_is_ceo2": True}, "PDF page 2, line 30"),
        ("REPORTED_NDPR_AGGREGATE_MASS", ndpr, ndpr, {"included_members": ["Nd2O3", "Pr6O11"],
            "exact_reported_ndpr_oxide_definition": {"quote": "NdPr = Nd2O3 + Pr6O11"}}, "PDF page 2, line 32"),
    )
    return [_assay(group, (ore, grade, extra), tuple(a * b / 1000 for a, b in zip(ore, factor, strict=True)),
                   context, source, ["PDF page 2, line 25", locator])
            for group, extra, factor, context, locator in output]


def _mount_ridley(pages, source, objects):
    rows = pages[source, 6]
    headings = _read_native(rows[40], ["Block", "Id"])
    grade_headings = _read_native(rows[30], ["Block", "Id"])
    y = headings.index("Y2O3")
    assert grade_headings[y] == "Y2O3"
    blocks = (["Block", "1"], ["Block", "2"])
    block_ids = [" ".join(label) for label in blocks]
    fields = [
        (_native_bounds(_read_native(rows[index + 6], [*block, "Inferred"])[1], Fraction(1, 1_000_000)),
         _native_bounds(_read_native(rows[index + 32], block)[y]),
         _native_bounds(_read_native(rows[index + 42], block)[y], Fraction(1, 1000)))
        for index, block in enumerate(blocks)
    ]
    totals = _read_native(rows[44], ["Total"])
    tonnage = _native_bounds(_read_native(rows[8], ["Total", "Inferred"])[1], Fraction(1, 1_000_000))
    total_y = _native_bounds(totals[y], Fraction(1, 1000))
    block_y = tuple(sum(values) for values in zip(*(row[2] for row in fields), strict=True))
    block = _assay("DISJOINT_BLOCK_OXIDE_MASS_SUM", [tonnage, total_y, *(item for row in fields for item in row)],
                   block_y, {"included_members": ["Y2O3"], "blocks": block_ids,
                             "exhaustive_mutually_exclusive_block_scope": True}, source,
                   ["PDF page 6, lines 7-9", "PDF page 6, lines 33-35", "PDF page 6, lines 43-45"])
    appendix = run(["pdftotext", "-layout", "-f", "22", "-l", "22", str(objects / source), "-"],
                   capture_output=True, text=True, check=True).stdout.splitlines()
    hreo = _read_native(appendix[37], ["HREO:", "the", "sum", "of"])
    names = [token.rstrip(",.") for token in hreo]
    group = _native_bounds(_read_native(rows[24], ["Total", "Inferred"])[1], Fraction(1, 1000))
    quantities = {species: _native_bounds(totals[headings.index(species)], Fraction(1, 1000)) for species in names}
    yb = quantities.pop("Yb2O3")
    challenge = _assay("AGGREGATE_OXIDE_MASS_RECONCILIATION", [yb, group, *quantities.values()], yb,
                       {"included_members": ["Yb2O3"], "same_named_group_population": True,
                        "exact_printed_component_species": True}, source,
                       ["PDF page 6, line 25", "PDF page 6, line 45", "PDF page 22, line 38"])
    if "Ce2O3" not in headings or "CeO2" not in appendix[38]:
        raise ValueError("Mount Ridley conflicting reported cerium species witness changed")
    dispute = {"status": "SCIENTIFIC_CONFLICT", "formula_group": "AGGREGATE_OXIDE_MASS_RECONCILIATION",
               "source_sha256": source, "locators": ["PDF page 6, line 41", "PDF page 22, line 39"],
               "reason": "PRINTED_CE2O3_CONFLICTS_WITH_DECLARED_LREO_CEO2"}
    return [block, challenge, dispute]


def _real_challenges(integrity, pages, objects):
    circle = "259ebe012c6b6e2048ca2f50f5b47e4c91d9a56e520c97f6deee554d069a54ad"
    ridley = "245f282102453bf6dc97056eba1ac4b889f8d506d07b5515bc354caec94ab170"
    valid = []
    if integrity.get(circle) == "PASS":
        valid.extend(_circle_valley(pages, circle))
    if integrity.get(ridley) == "PASS":
        valid.extend(_mount_ridley(pages, ridley, objects))
    return valid


def _original_count_oracle(oracle, objects, build, science):
    source = objects / oracle["source_sha256"]
    if not source.is_file():
        return {"status": "BLOCKED", "reason": "WOLVERINE_ORIGINAL_UNAVAILABLE"}
    with source.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != oracle["source_sha256"]:
            raise ValueError("Wolverine Oracle requires its exact original")
    page = run(["pdftotext", "-layout", "-f", "6", "-l", "6", str(source), "-"],
               capture_output=True, text=True, check=True).stdout.split("\f")[0].splitlines()
    header = next(w for w in oracle["evidence"] if w["page"] == 6 and w["lines"] == [18])
    row = next(w for w in oracle["evidence"] if w["page"] == 6 and w["lines"] == [29])
    headings = page[17].split()
    tokens = page[28].split()
    if " ".join(headings) != header["quote"] or " ".join(tokens) != row["quote"]:
        raise ValueError("Independent Wolverine printed member columns differ from the original")
    recognized = [part.casefold() for part in headings[1:]]
    if any(not re.fullmatch(r"[a-z]+\d*o\d+", part) for part in recognized):
        raise ValueError("Independent Wolverine header contains a non-oxide role")
    expected = str(len(set(recognized)))
    key = oracle["project_id"], "已公布元素數_共15項"
    actual = build.census[key]
    assessments = [r["assessment"] for r in science["formal_derivations"] if r["project_id"] == key[0]
                   and r["variable"] == "reported_oxide_count"]
    if (actual["value"] != expected or actual["source_sha256"] != oracle["source_sha256"]
            or len(assessments) != 1 or not verify_assessment(assessments[0])):
        raise ValueError("Wolverine governed count differs from the independent original header")
    preserved, held = _preserved_wolverine(oracle, build)
    return {"status": "PASS", "project_id": key[0], "source_sha256": oracle["source_sha256"],
            "preserved_existing_formal_components": preserved, "held_conflicting_oxide_species": held,
            "expected_disclosed_oxide_count": expected, "matched_cell": key[1],
            "original_locators": [f"PDF page 6, line {line}" for line in (18, 29)]}


def audit(numeric, inventory, current, baseline, source_status):
    recipes = {(item["project_id"], item["column"]): item for item in inventory["cells"]}
    seen = set()
    cases = []
    for cell in numeric["cells"]:
        key = cell["project_id"], cell["column"]
        if key in seen:
            raise ValueError("Repeated frozen numeric target")
        seen.add(key)
        observed = current.census[key]
        old = baseline.census[key]
        case = _reading(cell, observed, source_status)
        _formula_gates(case, recipes.get(key), observed)
        cases.append({"project_id": key[0], "column": key[1], "column_id": cell["column_id"],
                      "baseline_origin": old["value_origin"], "baseline_value": old["value"], **case})
    if len(seen) != 152 or len(recipes) != 120 or not set(recipes) <= seen:
        raise ValueError("Fixed Census target axes differ from the 152/120 receipt contract")
    if not all(cell["recipe_id"] in {rule.id for rule in BY_GROUP.values()} for cell in cases if "recipe_id" in cell):
        raise ValueError("A historical target has no approved formula contract")
    return {"schema": SCHEMA, "status": "PASS", "formula_registry_sha256": REGISTRY_SHA256,
            "cells": cases, "summary": {"fixed_targets": len(seen), "registered_formula_targets": len(recipes),
                 "new_fills": sum(bool(row["accepted_value"]) and not row["baseline_value"] for row in cases),
                 "formal_current": sum(row["current_origin"] in HOLDING - {"EVIDENCE_REFERENCE"} for row in cases),
                 "descriptive_current": sum(row["current_origin"] == "EVIDENCE_REFERENCE" for row in cases),
                 "formula_groups": dict(Counter(row["recipe_id"] for row in cases if "recipe_id" in row)),
                 "open_gates": dict(Counter(row["first_open_gate"] for row in cases if row["first_open_gate"]))}}


def _read(path):
    value = path.read_bytes()
    return json.loads(value), sha256(value).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--numeric", required=True, type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--objects", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    numeric, numeric_sha = _read(args.numeric)
    if numeric_sha != FROZEN_NUMERIC_SHA:
        raise ValueError("Census formula replay requires the pinned numerical target inventory")
    frozen, inventory_sha = _read(INVENTORY)
    oracle, oracle_sha = _read(ORACLE)
    baseline, current = ResearchBuild.load(args.baseline), ResearchBuild.load(args.build)
    if current.receipt.get(RECEIPT_PIN) != REGISTRY_SHA256:
        raise ValueError("Live study does not reference the authorized formula decision")
    roots = [item for cell in numeric["cells"] for item in cell["source_rows"].values()]
    integrity, pages = _source_status(roots, args.objects)
    report = audit(numeric, frozen, current, baseline, integrity)
    census, _ = _read(args.build / "census/census_receipt.json")
    report["independent_oracle"] = _original_count_oracle(oracle, args.objects, current, census["science_views"])
    report["source_integrity"] = integrity
    report["independent_original_formula_challenges"] = _real_challenges(integrity, pages, args.objects)
    if report["independent_oracle"]["status"] != "PASS" or "BLOCKED" in integrity.values():
        report["status"] = "BLOCKED"
    report["input_sha256"] = {"numeric": numeric_sha, "inventory": inventory_sha, "oracle": oracle_sha,
                              "build": current.receipt_sha, "baseline": baseline.receipt_sha}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
