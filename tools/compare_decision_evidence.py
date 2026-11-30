"""Recompute complete-case panels after excluding evidence-method flags."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from au_ree_v3.fresh_decision import load_policy, policy_sha256, scenario_weights, score_panel


METHOD_FLAGS = ("CAPTURE_AS_EDITION", "EFFECTIVE_DATE_BY_PUBLICATION")


def pinned_decision(build, receipt):
    files = []
    for name in ("mcda_inputs.json", "mcda_results.json"):
        payload = (build / "decision" / name).read_bytes()
        if sha256(payload).hexdigest() != receipt["scientific_artifacts"][f"decision/{name}"]:
            raise ValueError(f"MCDA input fingerprint differs from the build receipt: {name}")
        files.append(json.loads(payload))
    inputs, results = files
    policy = load_policy(inputs["policy_version"])
    if inputs["policy"] != policy or inputs["policy_sha256"] != policy_sha256(inputs["policy_version"]):
        raise ValueError("Decision evidence comparison requires the pinned research policy")
    return inputs, results, policy


def evidence_flags(criterion):
    evidence = [criterion.get("scientific_context") or {}, *(criterion.get("lineage") or ())]
    flags = set()
    for item in evidence:
        for name in ("research_flags", "evidence_flags"):
            raw = item.get(name, ())
            if not isinstance(raw, (list, tuple)) or not all(isinstance(flag, str) for flag in raw):
                raise ValueError("Decision evidence flags must be an explicit list")
            flags.update(raw)
    return flags.intersection(METHOD_FLAGS)


def panel_result(rows, codes, policy, archived):
    matrix = {project: {code: cells[code]["utility"] for code in codes}
              for project, cells in rows.items() if all(code in cells for code in codes)}
    weights = scenario_weights(codes, policy)
    if weights != archived["scenario_weights"]:
        raise ValueError("Evidence comparison changed approved scenario weights")
    eligible = len(matrix) >= policy["minimum_cohort"]
    point, leave_one_out = score_panel(matrix, weights, codes, policy) if eligible else ({}, {})
    return {
        "status": "PASS" if eligible else "INSUFFICIENT_COHORT",
        "eligible_count": len(matrix), "minimum_cohort": policy["minimum_cohort"],
        "point_rankings": point, "leave_one_out": leave_one_out,
    }


def compare(build, destination):
    receipt = json.loads((build / "build_receipt.json").read_bytes())
    inputs, actual, policy = pinned_decision(build, receipt)
    rows = {project: {code: cell for code, cell in criteria.items() if cell["state"] == "COMPARABLE"}
            for project, criteria in inputs["criteria_by_project"].items()}
    flags_by_key = {(project, code): evidence_flags(cell)
                    for project, criteria in rows.items() for code, cell in criteria.items()}
    variants = {}
    for excluded in ((), (METHOD_FLAGS[0],), (METHOD_FLAGS[1],), METHOD_FLAGS):
        retained = {project: {code: cell for code, cell in criteria.items()
                              if not flags_by_key[project, code].intersection(excluded)}
                    for project, criteria in rows.items()}
        panels = {name: panel_result(retained, codes, policy, inputs["panels"][name])
                  for name, codes in policy["panels"].items()}
        if not excluded and panels != actual["panels"]:
            raise ValueError("Independent complete-case evaluation differs from archived MCDA output")
        variant = "include" if not excluded else f"exclude_{'_and_'.join(excluded)}"
        variants[variant] = {
            "excluded_flags": excluded, "comparables": sum(map(len, retained.values())),
            "excluded_criteria": [{"project_id": project, "criterion": code, "flags": sorted(flags)}
                                  for (project, code), flags in flags_by_key.items() if flags.intersection(excluded)],
            "panels": panels,
        }
    document = {
        "schema": "decision-evidence-comparison-v1", "status": "PASS", "cutoff": inputs["research_cutoff"],
        "input_sha256": receipt["scientific_artifacts"]["decision/mcda_inputs.json"],
        "decision_policy_sha256": inputs["policy_sha256"], "variants": variants,
    }
    destination.write_text(json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    settings = parser.parse_args()
    compare(settings.build, settings.out)
