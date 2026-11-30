"""Check the R84A two-mode projection against the exact R83 scientific artifacts."""

import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from au_ree_v3.contracts import canonical_json
from au_ree_v3.decision_comparison import consolidate_decision_comparison


def fingerprint(data):
    return sha256(canonical_json(data).encode()).hexdigest()


def numbers(value):
    """Independently visit the archived numeric nodes with lexical decimal precision."""
    pending = [("", value)]
    while pending:
        path, item = pending.pop()
        if isinstance(item, (int, Decimal)) and not isinstance(item, bool):
            yield path, Decimal(item).as_tuple()
        elif isinstance(item, list):
            pending.extend((f"{path}/{index}", row) for index, row in enumerate(item))
        elif isinstance(item, dict):
            pending.extend((f"{path}/{key.replace('~', '~0').replace('/', '~1')}", row) for key, row in item.items())


def opened(path, expected_sha):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected_sha:
        raise ValueError(f"Fixed R83 artifact differs from its acceptance specification: {path.name}")
    return data


def _expected_flags(row, approved):
    context = row.get("scientific_context") or {}
    flags = set(context.get("research_flags", ())) | set(context.get("evidence_flags", ()))
    for link in (context, *(row.get("lineage") or ())):
        flags.update(link.get("evidence_flags", ()))
        if link.get("temporal_evidence_flag") == "V2_ARCHIVED_PRECUTOFF_CAPTURE" or (
            (link.get("temporal_decision") or {}).get("relies_on_archived_publication") is True
        ):
            flags.add("V2_ARCHIVED_PRECUTOFF_CAPTURE")
    return sorted(flags & approved)


def strict_oracle(inputs, strict):
    """Independently derive the fixed R83 strict cohort and below-threshold statuses."""
    expected_flags = {
        "CAPTURE_AS_EDITION", "CONVERTED_FROM_HM_BASIS", "CUTOFF_BASIS_NON_TREO", "CUTOFF_TREO_EXCL_CE",
        "DERIVED_CONTAINED", "EFFECTIVE_DATE_BY_PUBLICATION", "ESTIMATE_DATE_UPPER_BOUND_PUBLICATION", "INFERRED_ONLY",
        "INTERPRETED_DEPOSIT_STYLE", "MILESTONE_BY_PUBLICATION", "PRIMARY_REPORTED_CUTOFF", "REAFFIRMED_ESTIMATE",
        "SPECIES_CONVERTED_CE2O3_TO_CEO2", "TREO_EXCLUDES_Y2O3", "V2_ARCHIVED_PRECUTOFF_CAPTURE",
    }
    policy = inputs["policy"]
    cases = {}
    excluded = {}
    for project, cell in inputs["criteria_by_project"].items():
        cases[project] = set()
        for code, criterion in cell.items():
            if criterion["state"] == "COMPARABLE":
                flags = _expected_flags(criterion, expected_flags)
                if flags:
                    excluded.setdefault(project, {})[code] = flags
                else:
                    cases[project].add(code)
    comparable = sorted(project for project, codes in cases.items() if "R1" in codes)
    if strict["excluded_criteria"] != excluded or strict["r1_comparable_projects"] != comparable:
        raise ValueError("Strict criteria and exclusions disagree with the independent R83 oracle")
    panels = {}
    for name, codes in policy["panels"].items():
        eligible = sorted(project for project, allowed in cases.items() if set(codes) <= allowed)
        if len(eligible) >= policy["minimum_cohort"]:
            raise ValueError("The R83 Oracle fixture requires all strict cohorts below the ranking threshold")
        panels[name] = {"status": "INSUFFICIENT_COHORT", "eligible_count": len(eligible),
                        "eligible_projects": eligible, "minimum_cohort": policy["minimum_cohort"],
                        "point_rankings": {}, "leave_one_out": {}}
    if panels != strict["panels"]:
        raise ValueError("Strict comparison disagrees with independently enumerated complete cases")
    return {"status": "PASS", "flags": sorted(expected_flags), "r1_comparable_projects": comparable,
            "excluded_criteria": excluded, "panels": panels}


def numeric_parity(compact, sources):
    annex = compact["annex"]
    columns = {column["id"]: index for index, column in enumerate(annex["columns"])}
    counts = {}
    for key, original in sources.items():
        actual = {row["metric"]: Decimal(token).as_tuple() for row in annex["rows"]
                  if (token := row["values"][columns[key]]) is not None}
        expected = dict(numbers(original))
        if expected != {path: actual.get(path) for path in expected}:
            raise ValueError(f"MCDA annex differs from the exact archived precision in {key}")
        counts[key] = len(expected)
    return counts


def verify(spec, build, previous_evidence, compact_view=None):
    file_pins = {(row["namespace"], row["path"]): row["sha256"] for row in spec["artifacts"]
                 if "json_pointer" not in row}
    inputs = json.loads(opened(build / "mcda_inputs.json", file_pins["research-build", "decision/mcda_inputs.json"]))
    results_raw = opened(build / "mcda_results.json", file_pins["research-build", "decision/mcda_results.json"])
    evidence_raw = opened(previous_evidence, file_pins["r83-replay-bundle", "science/decision_evidence_comparison.json"])
    results = json.loads(results_raw)
    compact = consolidate_decision_comparison(inputs, results)
    archived_current = results["r1_policy_comparison"]["all_eligible"]
    if canonical_json(compact["modes"]["all_eligible"]) != canonical_json(archived_current):
        raise ValueError("Current decision comparison changed")
    official_baseline = json.loads(results_raw, parse_float=Decimal)["r1_policy_comparison"]
    auxiliary_baseline = json.loads(evidence_raw, parse_float=Decimal)["variants"]
    source_numeric = {key: row for key, row in official_baseline.items() if key != "all_eligible"} | auxiliary_baseline
    numeric = numeric_parity(compact, source_numeric)
    independent = strict_oracle(inputs, compact["modes"]["strict"])
    if independent["flags"] != compact["strict_flags"]:
        raise ValueError("Strict comparison and independent Oracle use different policy flags")
    if compact_view is not None:
        published = json.loads(compact_view.read_bytes())
        if (published["r1_comparison_annex"] != compact["annex"]
                or set(published["r1_policy_comparison"]) != set(compact["modes"])):
            raise ValueError("Browser comparison does not match the verified two-mode annex")
        for group, data in compact["modes"].items():
            for panel in published["r1_policy_comparison"][group]["panels"]:
                expected = data["panels"][panel["id"]]
                if canonical_json({name: panel[name] for name in expected}) != canonical_json(expected):
                    raise ValueError("Browser panel changed a strict or current ranking value")
    return {
        "schema": "consolidated-decision-verification-v1", "status": "PASS",
        "release_id": spec["reference_release_id"],
        "current_panels_sha256": compact["current_panel_sha256"],
        "current_comparison_sha256": fingerprint(compact["modes"]["all_eligible"]),
        "strict_sha256": fingerprint(compact["modes"]["strict"]),
        "strict_oracle": independent,
        "annex": {"columns": len(compact["annex"]["columns"]), "matched_archived_numbers": numeric,
                  "matched_archived_total": sum(numeric.values()),
                  "published_numbers": sum(column["numbers"] for column in compact["annex"]["columns"]),
                  "sha256": fingerprint(compact["annex"])},
        **({"web_mcda_sha256": sha256(compact_view.read_bytes()).hexdigest()} if compact_view else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("spec", "build", "previous-evidence", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--view", type=Path)
    args = parser.parse_args()
    result = verify(json.loads(args.spec.read_bytes()), args.build, args.previous_evidence, args.view)
    args.out.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
