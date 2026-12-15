"""Build fresh decision inputs from governed, release-bound observations."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
from importlib.resources import files
import json
from math import fsum, log1p
from pathlib import Path

from .comparability import SEMANTIC_POLICY_VERSION, evaluate_comparability
from .contracts import ContractViolation, ResearchRelease, canonical_json
from .decision import LEAVE_OUT_VERSION, POINT_METHOD_VERSION, leave_one_out, rank_panel
from .registry import load_profile, load_registry
from .research_inputs import ResearchInputReader, checked_research_inputs
from .resource_policy import EFFECTIVE_DATE_BY_PUBLICATION, RELEASE_PIN as R1_POLICY_RELEASE_PIN

POLICY_FILENAME = "fresh_decision_policy_v1.json"
POLICY_SHA256 = "b8dd516b6f6a765f3a656630d91315061ff0a27bf2c57bef41c92a2dc80abf19"
POLICY_V1 = "fresh-decision-policy-v1"
POLICY_V2 = "fresh-decision-policy-v2"
POLICY_V3 = "fresh-decision-policy-v3"
POLICY_V4 = "fresh-decision-policy-v4"
R1_COMPARISON_VERSIONS = frozenset({POLICY_V2, POLICY_V3, POLICY_V4})
RESOURCE_METHOD_COMPARISONS = frozenset({POLICY_V3, POLICY_V4})
R80_RESEARCH_FLAGS = frozenset({
    "INTERPRETED_DEPOSIT_STYLE", "MILESTONE_BY_PUBLICATION", "TREO_EXCLUDES_Y2O3",
    "CONVERTED_FROM_HM_BASIS", "REAFFIRMED_ESTIMATE", "DERIVED_CONTAINED",
})
R1_RESEARCH_FLAGS = R80_RESEARCH_FLAGS | {
    "INFERRED_ONLY", "CUTOFF_TREO_EXCL_CE", "CUTOFF_BASIS_NON_TREO",
    "ESTIMATE_DATE_UPPER_BOUND_PUBLICATION", "SPECIES_CONVERTED_CE2O3_TO_CEO2", "PRIMARY_REPORTED_CUTOFF",
}
_POLICIES = {
    POLICY_V1: (POLICY_FILENAME, POLICY_SHA256),
    POLICY_V2: ("fresh_decision_policy_v2.json", "ca996acae6155bbe98bcc4d2653d5a4595c21ebfd1e251cddc26b84d5ac18f44"),
    POLICY_V3: ("fresh_decision_policy_v3.json", "2b06e30f1d76bdf1f472f21c9b18a9787f36828ff9514ba155dcdf46b633e1e6"),
    POLICY_V4: ("fresh_decision_policy_v4.json", "3327b2fad3e489ebadbdc1b8ecff3dd59b7db3305b2cf0e63037279c572d58f8"),
}


def _policy_artifact(version):
    try:
        return _POLICIES[POLICY_V1 if version is None else version]
    except KeyError as error:
        raise ValueError("Unsupported fresh decision policy version") from error


def policy_sha256(version=None) -> str:
    return _policy_artifact(version)[1]


def load_policy(version=None) -> dict:
    """Load the reviewed policy projection without loading a V2 result or checkout."""
    name, expected = _policy_artifact(version)
    data = files(__package__).joinpath(name).read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("Fresh decision policy SHA-256 differs from the reviewed version")
    return json.loads(data)


def _release_inputs(store, release_id, cutoff, project_ids):
    if store is None or release_id is None:
        if store is not None or release_id is not None:
            raise ValueError("A decision request requires both a Store and its release ID")
        return (), "FORMAL_RELEASE_NOT_SUPPLIED"
    release = store.get(ResearchRelease, release_id)
    if release is None:
        raise ContractViolation("Fresh decision release is absent from the supplied Store")
    if release.cutoff != cutoff or not set(release.cohort).issubset(project_ids):
        raise ContractViolation("Decision release cutoff or cohort disagrees with the fresh profile")
    if release.release_mode != "FORMAL" or release.validation_status != "PASS":
        return (), "FORMAL_RELEASE_UNAVAILABLE"
    if not store.accepted_for_release(release_id):
        return (), "NO_GOVERNED_ACCEPTED_SELECTIONS"
    return checked_research_inputs(store, release, purpose="MCDA"), None


def _utility(value: Decimal, criterion: dict) -> float:
    low, high = criterion["low"], criterion["high"]
    clipped = float(max(Decimal(low), min(Decimal(high), value)))
    if criterion["function"] == "log1p":
        score = (log1p(clipped) - log1p(low)) / (log1p(high) - log1p(low))
    else:
        score = (clipped - low) / (high - low)
    return 1.0 - score if criterion["direction"] == "MIN" else score


def _criterion_rows(project_ids, inputs, policy, blocked_reason):
    comparisons = evaluate_comparability(
        project_ids, inputs, policy=policy, blocked_reason=blocked_reason,
    )
    return {
        project_id: {
            code: {
                "state": "COMPARABLE" if item.comparable else "UNKNOWN",
                "reason": item.reason,
                "accepted_value": item.value,
                "source_token": item.source_token,
                "unit": item.unit,
                "utility": _utility(Decimal(item.value), policy["criteria"][code]) if item.comparable else None,
                "scientific_context": item.context,
                "lineage": [entry.lineage() for entry in item.inputs],
                "derivation": item.derivation,
            }
            for code, item in criteria.items()
        }
        for project_id, criteria in comparisons.items()
    }


def scenario_weights(codes, policy):
    """Allocate each scenario's domain budget across the requested criteria."""
    domains = Counter(policy["criteria"][code]["domain"] for code in codes)
    weights = {}
    for scenario, budgets in sorted(policy["scenarios"].items()):
        total = fsum(budgets[domain] for domain in sorted(domains))
        weights[scenario] = {}
        for code in codes:
            domain = policy["criteria"][code]["domain"]
            weights[scenario][code] = budgets[domain] / total / domains[domain]
    return weights


def score_panel(matrix, weights, codes, policy):
    """Rank one comparable cohort and compute its leave-one-out sensitivity."""
    domains = {code: policy["criteria"][code]["domain"] for code in codes}
    threshold = policy["promethee_threshold"]
    ranked, sensitivity = {}, {}
    for scenario, scenario_weights in weights.items():
        ranked[scenario] = {
            method: {pid: asdict(result) for pid, result in points.items()}
            for method, points in rank_panel(matrix, scenario_weights, threshold).items()
        }
        sensitivity[scenario] = [
            {"type": kind, "removed": removed, "projects": {
                pid: asdict(change) for pid, change in projects.items()
            }}
            for (kind, removed), projects in leave_one_out(matrix, scenario_weights, domains, threshold).items()
        ]
    return ranked, sensitivity


_scenario_weights = scenario_weights
_score_panel = score_panel


def _panels(rows, policy):
    inputs, results = {}, {}
    for name, codes in policy["panels"].items():
        matrix, exclusions = {}, {}
        for project_id, criteria in rows.items():
            missing = {code: criteria[code]["reason"] for code in codes
                       if criteria[code]["state"] != "COMPARABLE"}
            if missing:
                exclusions[project_id] = missing
            else:
                matrix[project_id] = {code: criteria[code]["utility"] for code in codes}
        weights = scenario_weights(codes, policy)
        eligible = len(matrix) >= policy["minimum_cohort"]
        inputs[name] = {
            "criterion_codes": codes,
            "eligible_projects": sorted(matrix),
            "benefit_matrix": matrix,
            "scenario_weights": weights,
            "project_exclusions": exclusions,
        }
        result = {
            "status": "PASS" if eligible else "INSUFFICIENT_COHORT",
            "eligible_count": len(matrix), "minimum_cohort": policy["minimum_cohort"],
            "point_rankings": {}, "leave_one_out": {},
        }
        if eligible:
            result["point_rankings"], result["leave_one_out"] = score_panel(matrix, weights, codes, policy)
        results[name] = result
    return inputs, results


def r1_research_flags(context, *, allow_census_publication_bound=False):
    """Validate method flags for governed R1 or the Census evidence display."""
    flags = context.get("research_flags", ())
    allowed = R1_RESEARCH_FLAGS | {EFFECTIVE_DATE_BY_PUBLICATION} if allow_census_publication_bound else R1_RESEARCH_FLAGS
    if (not isinstance(flags, (list, tuple)) or any(
            not isinstance(flag, str) or flag not in allowed for flag in flags)
            or len(flags) != len(set(flags))):
        raise ValueError("R1 research flags must contain distinct reviewed identifiers")
    return tuple(flags)


def r1_exclusion_flags(context, holds, policy_version):
    """Identify tested assumptions without reinterpreting the reported inventory."""
    context = context or {}
    if policy_version in RESOURCE_METHOD_COMPARISONS:
        markers = r1_research_flags(context)
    else:
        markers = context.get("resource_confidence"), context.get("cutoff_basis")
    return [flag for flag in holds if flag in markers]


def criterion_exclusion_flags(code, row, holds, policy_version):
    """Return explicit policy flags on an otherwise comparable criterion."""
    if row["state"] != "COMPARABLE":
        return []
    if code == "R1":
        return r1_exclusion_flags(row["scientific_context"], holds, policy_version)
    if policy_version == POLICY_V4:
        markers = r1_research_flags(row.get("scientific_context") or {})
        return [flag for flag in holds if flag in R80_RESEARCH_FLAGS and flag in markers]
    return []


def _comparison_rows(rows, holds, policy_version, *, evidence_flags=None):
    filtered, excluded = {}, {}
    for project, criteria in rows.items():
        project_rows, reasons = {}, {}
        for code, row in criteria.items():
            flags = criterion_exclusion_flags(code, row, holds, policy_version)
            if evidence_flags and row["state"] == "COMPARABLE":
                markers = evidence_flags(row)
                flags = [flag for flag in holds if flag in flags or flag in markers]
            if flags:
                reasons[code] = flags
                row = {**row, "state": "UNKNOWN", "reason": code + "_SENSITIVITY_EXCLUDED_" + "_AND_".join(flags)}
            project_rows[code] = row
        filtered[project] = project_rows
        if reasons:
            excluded[project] = reasons
    return filtered, excluded


def r1_policy_comparison(rows, policy, *, variants=None, evidence_flags=None):
    """Re-run complete-case MCDA for chosen cohorts without changing selection or scoring."""
    if variants is None:
        variants = policy.get("r1_admission", {}).get("comparison_variants", {})
    comparison = {}
    for name, holds in variants.items():
        version = policy["policy_version"]
        filtered, excluded = _comparison_rows(rows, holds, version, evidence_flags=evidence_flags)
        matrices, rankings = _panels(filtered, policy)
        comparison[name] = {
            "r1_comparable_projects": sorted(project for project, cells in filtered.items() if cells["R1"]["state"] == "COMPARABLE"),
            "excluded_projects": {project: reasons["R1"] for project, reasons in excluded.items() if "R1" in reasons},
            **({"excluded_criteria": excluded} if version == POLICY_V4 else {}),
            "panels": {key: {**result, "eligible_projects": matrices[key]["eligible_projects"]} for key, result in rankings.items()},
        }
    return comparison


def r1_comparison_summary(comparison):
    """Keep both comparable and complete study cohorts in the decision receipt."""
    return {name: {
        "r1_comparable_projects": variant["r1_comparable_projects"],
        "r1_comparable_count": len(variant["r1_comparable_projects"]),
        "excluded_projects": variant["excluded_projects"],
        **({"excluded_criteria": variant["excluded_criteria"]} if "excluded_criteria" in variant else {}),
        "panels": {panel: {key: row[key] for key in ("status", "eligible_count", "eligible_projects", "minimum_cohort")}
                   for panel, row in variant["panels"].items()},
    } for name, variant in comparison.items()}


def _write_json(path: Path, payload: dict) -> str:
    data = (canonical_json(payload) + "\n").encode("utf-8")
    path.write_bytes(data)
    return sha256(data).hexdigest()


def build_decision(
    profile: Path, out: Path, *, store: ResearchInputReader | None = None, release_id: str | None = None,
    policy_version: str | None = None,
) -> dict:
    """Build complete-case matrices and rank only governed, eligible panels."""
    research_profile = load_profile(profile)
    registry = load_registry(research_profile.registry_path)
    if len(registry.projects) != research_profile.project_count:
        raise ValueError("Decision profile Project count differs from the pinned registry")
    project_ids = sorted(project.project_id for project in registry.projects)
    cutoff = research_profile.research_cutoff.isoformat()
    policy = load_policy(policy_version)
    inputs, blocked = _release_inputs(store, release_id, cutoff, set(project_ids))
    if store is not None:
        release = store.get(ResearchRelease, release_id)
        expected = policy.get("r1_admission", {}).get("selection_policy_sha256")
        if (release.result_fingerprints or {}).get(R1_POLICY_RELEASE_PIN) != expected:
            raise ContractViolation("Decision policy must match the release-pinned resource admission")
    rows = _criterion_rows(project_ids, inputs, policy, blocked)
    panels, results = _panels(rows, policy)
    comparison = r1_policy_comparison(rows, policy)

    out.mkdir(parents=True, exist_ok=True)
    shared = {
        "profile_id": research_profile.profile_id,
        "profile_sha256": research_profile.sha256,
        "registry_sha256": registry.sha256,
        "research_cutoff": cutoff,
        "research_timezone": str(research_profile.timezone),
        "release_id": release_id,
        "policy_sha256": policy_sha256(policy_version),
        "policy_version": policy["policy_version"],
        "semantic_policy_version": SEMANTIC_POLICY_VERSION,
    }
    input_sha = _write_json(out / "mcda_inputs.json", {
        **shared, "schema": "fresh-decision-inputs-v1",
        "policy": policy, "criteria_by_project": rows, "panels": panels,
    })
    results_sha = _write_json(out / "mcda_results.json", {
        **shared, "schema": "fresh-decision-results-v1",
        "mcda_inputs_sha256": input_sha, "point_method_version": POINT_METHOD_VERSION,
        "deterministic_sensitivity_version": LEAVE_OUT_VERSION, "panels": results,
        **({"r1_policy_comparison": comparison} if comparison else {}),
    })
    scored = [name for name, result in results.items() if result["status"] == "PASS"]
    receipt = {
        **shared, "schema": "fresh-decision-receipt-v1",
        "status": "PASS" if scored else "BLOCKED",
        "reason": None if scored else blocked or "NO_PANEL_HAS_SUFFICIENT_COMPARABLE_PROJECTS",
        "accepted_selections": len(inputs),
        "project_count": len(project_ids),
        "comparable_project_criteria": sum(
            cell["state"] == "COMPARABLE" for project in rows.values() for cell in project.values()
        ),
        "panels": {
            name: {key: result[key] for key in ("status", "eligible_count", "minimum_cohort")}
            for name, result in results.items()
        },
        "mcda_inputs_sha256": input_sha,
        "mcda_results_sha256": results_sha,
        **({"r1_policy_comparison": r1_comparison_summary(comparison)} if comparison else {}),
    }
    _write_json(out / "decision_receipt.json", receipt)
    return receipt


# Public adapters shared by the persisted and file-based decision consumers.
criterion_utility = _utility
criterion_rows = _criterion_rows
comparison_panels = _panels
