"""Trace the fixed Census blockers to original, statement-scoped formula operands."""

import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile

from au_ree_v3 import census_composition_formulas as formulas
from au_ree_v3.comparability import MAGNET_OXIDE_SPECIES, RESOURCE_VARIABLES
from au_ree_v3.documents import DocumentCache
from au_ree_v3.fresh_census import FORMAL_CENSUS_ORIGINS

NO_DIRECT = "NO_DIRECT_VALUE_ROLE_FOR_TARGET_FIELD"
PUBLISHED_ONLY_DATE_REASONS = {
    "NO_LINKED_ESTIMATE_EFFECTIVE_DATE",
    "PUBLICATION_DATE_NOT_PROOF_OF_ESTIMATE_EFFECTIVE_DATE",
}
NON_TREO_POLICY_REASONS = {
    "EXACT_PRIMARY_TREO_CUTOFF_REQUIRED",
    "NIOBIUM_OXIDE_CUTOFF_NOT_TREO",
}
GATES = (
    "ORIGINAL", "CUTOFF", "COLUMN_ROLE", "SCOPE", "JORC_CATEGORY", "ESTIMATE_DATE",
    "RESOURCE_CUTOFF", "MATERIAL_BASIS", "CHEMICAL_BASIS", "PRECISION", "CONFLICT",
)
OPEN = {"BLOCKED", "FAIL", "NOT_RUN"}
MAGNET_ROLES = tuple(species.lower() + "_ppm" for species in MAGNET_OXIDE_SPECIES)
CENSUS_ROLES = {"treo_grade_pct": "grade"}
CENSUS_COLUMNS = {role: column for column, role in CENSUS_ROLES.items()}
R75_COUNTS = (475, 142, 41)

# These frozen task-1 anchors qualify a publication event for dependency
# accounting only. The production validator still binds a statement and date.
DATE_WITNESSES = {
    "259ebe012c6b6e2048ca2f50f5b47e4c91d9a56e520c97f6deee554d069a54ad": (
        "FIRST_OF_THIS_STATEMENT", ((1, "This is the first rare earth Mineral Resource reported for Circle Valley"),),
    ),
    "56b1bb55bef057af81a1d31faa701e69bef70c9eb95fc7d46ffd1174f5186ca9": (
        "FIRST_OF_THIS_STATEMENT", ((1, "The MRE has doubled the previously announced Mineral Resource estimate"),),
    ),
    "5c0fe372d968048482b4c5a1faf80fb8927fa377882ae3b745588d9d5b43bfd9": (
        "FIRST_OF_THIS_STATEMENT", (
            (3, "RareX is pleased to present an updated Mineral Resource Estimate (MRE) for its 100%-owned Cummins Range"),
            (3, "includes an additional 50 drill holes that were drilled in 2023"),
        ),
    ),
    "245f282102453bf6dc97056eba1ac4b889f8d506d07b5515bc354caec94ab170": (
        "FIRST_OF_THIS_STATEMENT", (
            (5, "Table 1 presents the new JORC 2012 Resource Estimate (JORC 2012) for the Inferred category"),
            (1, "Inferred Mineral Resource of 122.56Mt @ 889 ppm TREO"),
            (5, "The resource currently stands at 122.54Mt at 889 ppm TREO"),
        ),
    ),
    "7595d024b25438cd5795635cb43f5f87717b9b5ac9a935eff7d1d3c07562fd01": (
        "FIRST_PUBLICATION_NOT_ESTABLISHED", (
            (1, "Pre-Feasibility Study and maiden Ore Reserve"),
            (7, "The Mineral Resource estimate was updated in 2026 and is summarised in Table 2"),
        ),
    ),
    "88dfed30776b41d3739253fefaa1e5972a0b9969ec4db39dc1130efa2164775a": (
        "REFERENCES_PRIOR_STATEMENT", ((9, "Table 1 – Aileron Project Inferred Mineral Resource Estimate (April 2026)1"),),
    ),
    "a861c5b1088895ecd45210d6d7d3e3a319deee81dd85853ebdc184fd4c1b8acb": (
        "REFERENCES_PRIOR_STATEMENT", ((14, "The Brockman Mineral Resource estimate was first reported in September 2011"),),
    ),
    "63bc0386c935658dc977d4a5552390ad51ba2f0c7ce0e5c2b31754b8e7a1a5eb": (
        "REFERENCES_PRIOR_STATEMENT", (
            (36, "Statement of Mineral Resources for the Nolans Bore Rare Earth Deposit Announced 7 June 2017"),),
    ),
}


def parse(path):
    content = path.read_bytes()
    return gzip.decompress(content) if path.suffix == ".gz" else content


def pin(content):
    return sha256(content).hexdigest()


def keyed(rows, *fields):
    result = {}
    for row in rows:
        key = tuple(row[field] for field in fields)
        if key in result:
            raise ValueError(f"Repeated key for fields {fields}")
        result[key] = row
    return result


def frozen_json(path, expected):
    data = parse(path)
    if pin(data) != expected:
        raise ValueError(f"Frozen replay fingerprint differs: {path.name}")
    document = json.loads(data)
    if document["status"] != "PASS":
        raise ValueError(f"Frozen replay did not pass: {path.name}")
    return document


def release_artifacts(directory, manifest):
    paths = ("census/cell_status.csv", "observations/observations.jsonl")
    result = {}
    with tarfile.open(directory / "candidate-thin-cas.tar.gz", "r:gz") as bundle:
        for path in paths:
            expected = manifest["output_hashes"][path]
            with bundle.extractfile(f"objects/{expected}") as stream:
                content = stream.read()
            if pin(content) != expected:
                raise ValueError(f"Frozen release object fingerprint differs: {path}")
            result[path] = content
    ledger_rows = csv.DictReader(io.StringIO(result[paths[0]].decode()))
    observations = map(json.loads, result[paths[1]].splitlines())
    return keyed(ledger_rows, "project_id", "column_id"), keyed(observations, "observation_id")


def load_inputs(directory, production):
    checksum = production["dual_replay"]["stages"]
    names = ("funnel", "numeric", "statement")
    frozen = {name: frozen_json(directory / f"candidate-{name}.json.gz", checksum[f"{name}.json"]) for name in names}
    manifest_bytes = (directory / "release_manifest.json").read_bytes()
    if pin(manifest_bytes) != production["candidate_release_id"]:
        raise ValueError("The archive is not the fixed production candidate")
    manifest = json.loads(manifest_bytes)
    expected = production["candidate_build_receipt_sha256"]
    if any(value != expected for value in (
        manifest["build_receipt_sha256"], frozen["funnel"]["input_sha256"]["current_build"],
        frozen["numeric"]["build_receipt_sha256"], frozen["statement"]["governed_build_receipt_sha256"],
    )):
        raise ValueError("Frozen funnel, original rows, and published Census belong to different builds")
    return frozen, manifest, release_artifacts(directory, manifest)


def target_keys(funnel, production):
    keys = keyed(funnel["cells"], "project_id", "column_id")
    baseline_keys = keyed(production["rows"], "project_id", "column_id")
    formal = {key for key, row in keys.items() if row["formal"]["reason"] == NO_DIRECT}
    mcda = {key for key, row in keys.items() if row["mcda"]["reason"] == NO_DIRECT}
    if keys.keys() != baseline_keys.keys() or (len(keys), len(formal), len(mcda)) != R75_COUNTS or not mcda <= formal:
        raise ValueError("Frozen Census dependency denominator differs")
    for key in formal:
        if baseline_keys[key]["after"]["formal"]["reason"] != NO_DIRECT:
            raise ValueError("Frozen Census dependency key differs from tracked production receipt")
    return keys, formal, mcda


def native_gate(gate, check):
    return [gate, check["status"], check["reason"]]


def native_witnesses(check):
    return [w["locator"] if isinstance(w, dict) else w
            for w in check.get("proof", check.get("proof_locators", ()))]


def read_date_witnesses(directory, manifest):
    references = json.loads((directory / "retention.json").read_bytes())["retained_reference_inventory"]
    cache = DocumentCache()
    reviews = {}
    allowed = set(manifest["source_and_evidence_sha256"])
    for source, (result, quotes) in DATE_WITNESSES.items():
        if source not in allowed:
            raise ValueError("Publication proof is detached from the frozen research release")
        content = Path(references[source]).read_bytes()
        doc = cache.pdf(content, source, max(page for page, _ in quotes))
        anchors = []
        for page, quote in quotes:
            page_text = " ".join(doc.pages[page - 1].split())
            if page_text.count(quote) != 1:
                raise ValueError(f"Publication witness was not uniquely reproduced at {source}, page {page}: {quote}")
            offset = page_text.index(quote)
            anchors.append({"exact_quote": quote, "page": page,
                            "locator": f"PDF page {page}, native whitespace-folded characters {offset + 1}-{offset + len(quote)}"})
        reviews[source] = {"result": result, "parser": doc.runtime, "anchors": anchors}
    return reviews


def affected_methods(row, *, require_first_publication):
    gates = row["gates"]
    cutoff = row["native_cutoff"]
    decisions = set()
    date_gate = gates.get("ESTIMATE_DATE", {})
    publication = row.get("date_publication_review", {})
    if (date_gate.get("reason") in PUBLISHED_ONLY_DATE_REASONS
            and (not require_first_publication or publication.get("result") == "FIRST_OF_THIS_STATEMENT")):
        decisions.add(8)
    if (gates.get("RESOURCE_CUTOFF", {}).get("reason") in NON_TREO_POLICY_REASONS
            and cutoff.get("status") == "BOUND" and cutoff.get("value", {}).get("analyte") not in
            {None, "TREO", "TREO-CeO2"}):
        decisions.add(9)
    if gates.get("CHEMICAL_BASIS", {}).get("reason") == "PRINTED_CE2O3_REQUIRES_EXACT_SPECIES_RECONCILIATION":
        decisions.add(12)
    return decisions


def read_independent_conflict(receipt_path, production):
    proof = production["independent_conflict_receipt"]
    path = receipt_path.parent / proof["file"]
    content = path.read_bytes()
    result = json.loads(content)
    if (pin(content) != proof["sha256"] or not proof["confirmed_conflict"]
            or result["status"] != "BLOCKED" or result["original_locators"] != proof["locators"]):
        raise ValueError("Independent original conflict witness differs from fixed receipt")
    return {**proof, **{key: result[key] for key in ("project_id", "source_sha256", "column_id", "reason", "readings")}}


def original_rows(numeric, statements, date_witnesses, conflict):
    rows = {}
    for target in numeric.values():
        for identifier, entry in target["source_rows"].items():
            key = target["project_id"], entry["source_sha256"], entry["row_locator"]
            original = statements[key]
            gate_map = {"CUTOFF": "RESOURCE_CUTOFF"}
            gates = {gate_map.get(name, name): check for name, check in original["checks"].items()}
            row = {
                "project_id": key[0], "source_sha256": key[1], "row_locator": key[2],
                "physical_page": original["physical_page"], "table": entry["table"], "scope": entry["scope"],
                "capture_sha256": original["capture_sha256"], "temporal_decision_id": original["temporal_decision_id"],
                "gates": gates, "native_cutoff": entry["qualifiers"].get("CUTOFF", {}),
                "observations": original["observations"],
                **({"date_publication_review": date_witnesses[key[1]]} if key[1] in date_witnesses else {}),
            }
            if (conflict["project_id"], conflict["source_sha256"]) == key[:2]:
                row["independent_original_conflict"] = conflict
            if identifier in rows and rows[identifier] != row:
                raise ValueError("Same original row is described inconsistently by numeric replay")
            rows[identifier] = row
    return rows


def target_paths(numeric):
    field = numeric["column_id"]
    expected_direct = CENSUS_ROLES.get(field, field)
    if numeric["kind"] == "DIRECT_TARGET":
        return [("DIRECT_TARGET", (expected_direct,))]
    if checked := numeric.get("composition_formula"):
        recipe = formulas.historical_recipe(numeric)
        if (recipe is None or checked["recipe_id"] != recipe.id or checked["registry_sha256"] != formulas.REGISTRY_SHA256
                or tuple(checked["required_operands"]) != formulas.required_candidate_operands(recipe, field)):
            raise ValueError(f"Formula recipe differs from registered inputs: {field}")
        return [(recipe.id, tuple(checked["required_operands"]))]
    if field == "contained_treo_kt":
        return [("REGISTERED_TREO_MASS_FROM_MASS_AND_GRADE", ("ore_mt", "grade"))]
    if field == "magnet_oxide_kt":
        return [("PINNED_REPORTED_MREO_SCOPE_ONLY", ("ore_mt", "grade", "mreo_ppm"))]
    if field == "has_treo_resource":
        return [("RESOURCE_DISCLOSURE", ("ore_mt", "grade"))]
    if field == "project_name":
        return [("PROJECT_REGISTRY_NAME", ("project_registry_identity",))]
    if field == "overview_note":
        return [("REGISTRY_AND_AVAILABLE_SOURCES", ("project_registry_identity", "verified_project_sources"))]
    raise ValueError(f"No pinned operand recipe for {field}")


def matching_observations(role, original):
    if role == "any_disclosed_oxide":
        return [item for item in original["observations"] if item["variable"] in formulas.OXIDES]
    possible_roles = ({role, "ndpr_ppm", "reported_resource_ndpr_ppm"} if role == "reported_ndpr_ppm" else {role})
    return [item for item in original["observations"] if item["variable"] in possible_roles]


def selected_original(item, original, observations):
    matches = []
    for match in item.get("governed_matches", ()):
        if match["outcome"] != "VALIDATED" or not match["selected_for_census"]:
            continue
        selected = observations[(match["observation_id"],)]
        expected = (original["project_id"], original["source_sha256"], match["scope_id"], match["statement_id"])
        if expected != tuple(selected[field] for field in ("project_id", "source_sha256", "scope_id", "statement_id")):
            raise ValueError("Selected observation does not join its reviewed source row")
        matches.append(match["observation_id"])
    return matches


def observed_operand(item, original, observations):
    checks = {**original["gates"], **item["checks"]}
    relevant = [native_gate(gate, checks[gate]) for gate in GATES
                if gate in checks and checks[gate]["status"] in OPEN]
    selected = selected_original(item, original, observations)
    locator = native_witnesses(item["checks"].get("COLUMN_ROLE", {}))[0]
    if selected:
        status = ["SELECTION", "PASS", "EXACT_SOURCE_ROW_FORMAL_OBSERVATION"]
    else:
        status = relevant[0] if relevant else ["SELECTION", "NOT_RUN", "NO_EXACT_RELEASE_SELECTION_FOR_ORIGINAL_OPERAND"]
    return {"candidate_id": item["observation_id"], "role": item["variable"], "locator": locator,
            "first_gate": status, "selected": selected,
            **({"open_gates": relevant} if relevant and not selected else {})}


def operand_candidates(role, original, numeric, statement_id, observations):
    direct = matching_observations(role, original)
    proven = [observed_operand(item, original, observations) for item in direct]
    if proven:
        return proven
    positioned = numeric["formula_paths"].get(statement_id, {}).get("inputs", [])
    if len(numeric["source_rows"]) == 1:
        positioned = [*positioned, *numeric["direct_original_quantities"]]
    return [{"candidate_id": item["candidate_id"], "role": item["variable"], "locator": item["locator"],
             "first_gate": ["SELECTION", "NOT_RUN", "POSITIONED_ORIGINAL_OPERAND_NOT_FORMALLY_SELECTED"],
             "selected": []}
            for item in {entry["candidate_id"]: entry for entry in positioned if entry["variable"] == role}.values()]


def census_key_for_role(role):
    if role == "mreo_ppm":
        return "magnet_oxide_kt"
    if role in formulas.OXIDES:
        return role.removesuffix("_ppm") + "_kt"
    return CENSUS_COLUMNS.get(role, role)


def census_operand(original, target, role, ledger, funnel):
    field = census_key_for_role(role)
    if field == target or (cell := ledger.get((original["project_id"], field))) is None:
        return None
    public = {"column_id": field, "value_state": cell["value_state"], "reason": cell["reason"]}
    if cell["value_origin"] in FORMAL_CENSUS_ORIGINS and cell["source_sha256"]:
        return {**public, "source_sha256": cell["source_sha256"], "scope_id": cell["scope_id"],
                "statement_id": cell["statement_id"], "selection_id": cell["selection_id"], "locator": cell["locator"],
                "relationship": ("SAME_DOCUMENT_CHECK_STATEMENT" if cell["source_sha256"] == original["source_sha256"]
                                 else "DIFFERENT_DOCUMENT_UNAVAILABLE_AS_AN_OPERAND")}
    if upstream := funnel.get((original["project_id"], field)):
        first = upstream["formal"]
        public["first_gate"] = [first["first_open_gate"], first["status"], first["reason"]]
    return public


def missing_role(role, original):
    if role in {"exhaustive_original_table_inventory", "exhaustive_mutually_exclusive_block_scope"}:
        return ["SCOPE", "BLOCKED", "EXHAUSTIVE_SAME_STATEMENT_ORIGINAL_PROOF_NOT_ESTABLISHED"]
    if role == "ceo2_ppm" and matching_observations("ce2o3_ppm", original):
        return ["CHEMICAL_BASIS", "BLOCKED", "CE2O3_IS_NOT_AN_APPROVED_CEO2_OPERAND_IN_BASELINE"]
    return ["COLUMN_ROLE", "BLOCKED", "NO_MATCHING_ORIGINAL_OPERAND"]


def operand(role, original, numeric, statement_id, ledger, observations, funnel, *, child=False):
    candidates = operand_candidates(role, original, numeric, statement_id, observations)
    result = {"role": role, "original_candidates": candidates}
    if conflict := original.get("independent_original_conflict"):
        perhaps_roles = {role, *(item["role"] for item in candidates)}
        if conflict["column_id"].removesuffix("_kt") + "_ppm" in perhaps_roles:
            result["first_independent_resolution_gate"] = ["CONFLICT", "BLOCKED", conflict["reason"]]
            result["independent_conflict_sha256"] = conflict["sha256"]
    if upstream := census_operand(original, numeric["column_id"], role, ledger, funnel):
        result["related_census_cell"] = upstream
    if not candidates:
        result["first_gate"] = missing_role(role, original)
        if role == "ceo2_ppm":
            witness = matching_observations("ce2o3_ppm", original)
            if witness:
                result["noncanonical_original_candidates"] = [item["observation_id"] for item in witness]
        if role == "contained_treo_kt" and not child:
            result["census_formula_operand_alternative"] = [
                operand(parent, original, numeric, statement_id, ledger, observations, funnel, child=True)
                for parent in ("ore_mt", "grade")
            ]
            result["census_formula_alternative_applies_to_mcda"] = False
    return result


def decision_category(decisions):
    if not decisions:
        return "UNRELATED_TO_DECISIONS_8_9_12"
    if len(decisions) == 1:
        return f"DECISION_{next(iter(decisions))}_MAY_CHANGE_INPUT_GATE"
    return "MULTIPLE_DECISIONS_MAY_CHANGE_INPUT_GATES"


def graph(paths, identity, original, target, ledger, observations, funnel):
    return {
        "original_row_id": identity,
        "paths": [{"formula_or_policy": formula,
                   "inputs": [operand(role, original, target, identity, ledger, observations, funnel) for role in roles]}
                  for formula, roles in paths],
    }


def audit_rows(frozen, ledger, observations, production, date_witnesses, conflict):
    funnel, workload, mcda = target_keys(frozen["funnel"], production)
    numeric = keyed(frozen["numeric"]["cells"], "project_id", "column_id")
    statements = keyed(frozen["statement"]["records"], "project_id", "source_sha256", "row_locator")
    originals = original_rows(numeric, statements, date_witnesses, conflict)
    results = []
    used = set()
    for key in sorted(workload):
        raw = funnel[key]
        target = numeric[key]
        paths = target_paths(target)
        mcda_status = raw["mcda"]
        if key in mcda:
            if "R1" in mcda_status["criteria"]:
                paths.append(("MCDA_R1_REPORTED_RESOURCE_BUNDLE", RESOURCE_VARIABLES))
            if "S1" in mcda_status["criteria"]:
                paths.extend((
                    ("MCDA_S1_RESOURCE_PLUS_FOUR_OXIDES", (*RESOURCE_VARIABLES, *MAGNET_ROLES)),
                    ("MCDA_S1_RESOURCE_PLUS_EXACT_DEFINED_AGGREGATE", (*RESOURCE_VARIABLES, "mreo_ppm")),
                ))
        sources = sorted(target["source_rows"])
        used.update(sources)
        method_sources = [originals[ref] for ref in sources
                          if target["kind"] != "CONTEXT_OR_DISCLOSURE" or target["column_id"] == "has_treo_resource"]
        decisions = set().union(*(affected_methods(row, require_first_publication=True) for row in method_sources))
        gate_signals = set().union(*(affected_methods(row, require_first_publication=False) for row in method_sources))
        results.append({
            "project_id": key[0], "column_id": key[1], "numeric_kind": target["kind"],
            "history": target["historical_method"], "numeric_diagnosis": target["reason"], "mcda_target": key in mcda,
            "mcda_criteria_before": mcda_status.get("criteria", {}),
            "decision_dependencies": sorted(decisions), "potential_category": decision_category(decisions),
            "raw_gate_signals": sorted(gate_signals),
            "date_first_publication_unresolved": any(
                row.get("date_publication_review", {}).get("result") == "FIRST_PUBLICATION_NOT_ESTABLISHED"
                for row in method_sources),
            "governance_proofs": [graph(paths, ref, originals[ref], target, ledger, observations, funnel) for ref in sources],
        })
    return results, {identity: originals[identity] for identity in sorted(used)}


def compare_outcomes(rows, current, manifest, baseline_funnel):
    data, manifest_data = parse(current), manifest.read_bytes()
    replay, final = json.loads(data), json.loads(manifest_data)
    lookup = keyed(replay["cells"], "project_id", "column_id")
    baseline_lookup = keyed(baseline_funnel["cells"], "project_id", "column_id")
    expected_cutoff = baseline_funnel["cutoff"], baseline_funnel["timezone"]
    if (replay["status"] != "PASS" or replay["input_sha256"]["current_build"] != final["build_receipt_sha256"]
            or replay["input_sha256"]["fixed_cohort"] != baseline_funnel["input_sha256"]["fixed_cohort"]
            or lookup.keys() != baseline_lookup.keys() or final["release_mode"] != "RESEARCH_CANDIDATE"
            or (replay["cutoff"], replay["timezone"]) != expected_cutoff
            or (final["cutoff"], final["timezone"]) != expected_cutoff):
        raise ValueError("Outcome replay is not the fixed candidate cohort")
    formal, mcda, criteria = set(), set(), set()
    for row in rows:
        key = row["project_id"], row["column_id"]
        check = lookup[key]
        projection = check["checked_projection"]["after"]
        replaced = projection["value_origin"] in FORMAL_CENSUS_ORIGINS
        after = check["mcda"]
        row["actual"] = {
            "census_formal": replaced, "formal": [check["formal"][field] for field in ("first_open_gate", "status", "reason")],
            "origin": projection["value_origin"], "source_sha256": projection["source_sha256"],
            "locator": projection["locator"], "formula_id": projection["formula_id"],
            "mcda": [after[field] for field in ("first_open_gate", "status", "reason")],
            "mcda_criteria": after.get("criteria", {}),
        }
        if replaced:
            formal.add(key)
        if not row["mcda_target"]:
            continue
        if after["status"] == "PASS":
            mcda.add(key)
        for name, status in after.get("criteria", {}).items():
            before = row["mcda_criteria_before"].get(name, {})
            if status["state"] == "COMPARABLE" and before.get("state") != "COMPARABLE":
                criteria.add((key[0], name))
    return {"candidate_release_id": pin(manifest_data), "funnel_sha256": pin(data), "formal_cells": len(formal),
            "comparable_routes": len(mcda), "new_comparable_project_criterion": sorted(criteria),
            "actual_formal_by_potential_category": dict(Counter(
                row["potential_category"] for row in rows if (row["project_id"], row["column_id"]) in formal)),
            }


def summarize(rows, originals):
    return {"frozen_cells": R75_COUNTS[0], "formal_no_direct_keys": len(rows),
            "mcda_no_direct_subset": sum(row["mcda_target"] for row in rows), "exact_original_rows": len(originals),
            "numeric_kinds": dict(Counter(row["numeric_kind"] for row in rows)),
            "upstream_numeric_diagnosis": dict(Counter(row["numeric_diagnosis"] for row in rows)),
            "mcda_already_comparable_criterion_routes": sum(
                any(status["state"] == "COMPARABLE" for status in row["mcda_criteria_before"].values())
                for row in rows if row["mcda_target"]),
            "indication_semantics": "Observed baseline input gates may be affected. First-publication, exact "
                                    "chemistry, scope and remaining inputs require separate verification.",
            "potential_flags": dict(Counter(row["potential_category"] for row in rows)),
            "potential_flags_mcda_subset": dict(Counter(row["potential_category"] for row in rows if row["mcda_target"])),
            "date_first_publication_unresolved_targets": sum(row["date_first_publication_unresolved"] for row in rows),
            "raw_gate_indication_counts": dict(Counter(str(code) for row in rows for code in row["raw_gate_signals"])),
            "verified_dependency_counts": dict(Counter(str(code) for row in rows for code in row["decision_dependencies"])),
            "verified_dependency_counts_mcda_subset": dict(Counter(
                str(code) for row in rows if row["mcda_target"] for code in row["decision_dependencies"])),
            }


def build(args):
    baseline_data = args.production_receipt.read_bytes()
    baseline = json.loads(baseline_data)
    frozen, manifest, (ledger, observations) = load_inputs(args.baseline_artifacts, baseline)
    date_witnesses = read_date_witnesses(args.baseline_artifacts, manifest)
    conflict = read_independent_conflict(args.production_receipt, baseline)
    rows, originals = audit_rows(frozen, ledger, observations, baseline, date_witnesses, conflict)
    outcome = (compare_outcomes(rows, args.current_funnel, args.current_manifest, frozen["funnel"])
               if args.current_funnel else None)
    return {
        "schema": "frozen-census-formula-dependencies-v1", "status": "PASS",
        "baseline_release_id": baseline["candidate_release_id"], "baseline_code_commit": baseline["candidate_code_commit"],
        "baseline_output_hashes": manifest["output_hashes"], "baseline_production_receipt_sha256": pin(baseline_data),
        "baseline_replay_pins": baseline["dual_replay"]["stages"],
        "cutoff": manifest["cutoff"], "timezone": manifest["timezone"], "summary": summarize(rows, originals),
        "candidate_outcome": outcome, "rows": rows, "original_rows": originals,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-artifacts", type=Path, required=True)
    parser.add_argument("--production-receipt", type=Path, required=True)
    parser.add_argument("--current-funnel", type=Path)
    parser.add_argument("--current-manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (args.current_funnel is None) != (args.current_manifest is None):
        parser.error("Supply both the current candidate funnel and manifest for outcome comparison")
    receipt = build(args)
    data = (json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
    with args.out.open("xb") as stream:
        stream.write(gzip.compress(data, mtime=0) if args.out.suffix == ".gz" else data)
    print(json.dumps(receipt["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
