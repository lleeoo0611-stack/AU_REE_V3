"""Consolidated MCDA presentation over immutable decision results."""

from collections import defaultdict
import json

from .contracts import canonical_json
from .contracts.temporal import ARCHIVED_V2_PUBLICATION
from .fresh_decision import (
    POLICY_V4, R1_COMPARISON_VERSIONS, criterion_exclusion_flags, load_policy, policy_sha256, r1_policy_comparison,
)
from .observations import digest
from .resource_policy import EFFECTIVE_DATE_BY_PUBLICATION

COMPARISON_VERSION = "mcda-comparison-presentation-v1"
CURRENT_MODE = "all_eligible"
STRICT_MODE = "strict"
CAPTURE_AS_EDITION = "CAPTURE_AS_EDITION"
METHOD_EVIDENCE_FLAGS = (CAPTURE_AS_EDITION, EFFECTIVE_DATE_BY_PUBLICATION)
_ADDITIONAL_HOLDS = (*METHOD_EVIDENCE_FLAGS, ARCHIVED_V2_PUBLICATION, "PRIMARY_REPORTED_CUTOFF")


def criterion_method_evidence(row):
    """Read explicit selection-evidence qualifiers and actual reliance on the V2 time bound."""
    items = (row.get("scientific_context") or {}, *(row.get("lineage") or ()))
    found = set()
    for item in items:
        for key in ("research_flags", "evidence_flags"):
            flags = item.get(key, ())
            if not isinstance(flags, (list, tuple)) or not all(type(flag) is str for flag in flags):
                raise ValueError("Decision evidence flags must be an explicit list")
            found.update(flags)
        trace = item.get("temporal_decision") or {}
        if item.get("temporal_evidence_flag") == ARCHIVED_V2_PUBLICATION or trace.get("relies_on_archived_publication"):
            found.add(ARCHIVED_V2_PUBLICATION)
    return found.intersection(_ADDITIONAL_HOLDS)


def strict_flags(policy):
    """Derive the complete review-exclusion union from the pinned v4 policy."""
    if policy["policy_version"] != POLICY_V4:
        raise ValueError("Consolidated comparison requires the reviewed v4 policy")
    variants = policy["r1_admission"]["comparison_variants"]
    return sorted({flag for flags in variants.values() for flag in flags}.union(_ADDITIONAL_HOLDS))


def json_numeric_values(document, pointer=""):
    """Read finite JSON numeric tokens, preserving their archived canonical precision."""
    if type(document) in {int, float}:
        yield pointer or "/", json.dumps(document, allow_nan=False)
    elif isinstance(document, dict):
        for key, item in sorted(document.items()):
            escaped = key.replace("~", "~0").replace("/", "~1")
            yield from json_numeric_values(item, f"{pointer}/{escaped}")
    elif isinstance(document, list):
        for index, item in enumerate(document):
            yield from json_numeric_values(item, f"{pointer}/{index}")


def _numeric_annex(variants, archived_variants, flags):
    """Arrange numbers as metric rows and exclusion scenarios as columns."""
    values = defaultdict(dict)
    for column, variant in sorted(variants.items()):
        for pointer, value in json_numeric_values(variant):
            values[pointer][column] = value
        values["/r1_comparable_count"][column] = str(len(variant["r1_comparable_projects"]))
    rows = [{"metric": metric, "values": [numbers.get(column) for column in sorted(variants)]}
            for metric, numbers in sorted(values.items())]
    columns = [{
        "id": column, "excludes": flags[column], "numbers": sum(column in row for row in values.values()),
        **({"archived_pointer": f"/r1_policy_comparison/{column}", "archived_variant_sha256": digest(variant)}
           if (variant := archived_variants.get(column)) is not None else {}),
    } for column in sorted(variants)]
    return {"columns": columns, "rows": rows}


def _covered_holdings(archived, flags):
    singletons = {tuple(holds) for holds in flags.values() if len(holds) == 1}
    return {f"exclude_{flag.lower()}": [flag] for flag in archived if (flag,) not in singletons}


def _method_scenarios():
    combinations = ((), (METHOD_EVIDENCE_FLAGS[0],), (METHOD_EVIDENCE_FLAGS[1],), METHOD_EVIDENCE_FLAGS)
    return {"include" if not flags else "exclude_" + "_and_".join(flags): list(flags) for flags in combinations}


def _check_current(results, archived):
    current = archived[CURRENT_MODE]
    panels = {name: {key: value for key, value in panel.items() if key != "eligible_projects"}
              for name, panel in current["panels"].items()}
    if canonical_json(panels) != canonical_json(results["panels"]):
        raise ValueError("Archived current comparison must preserve the exact ranked panels")
    return current


def consolidate_decision_comparison(inputs, results):
    """Preserve current panels and replace full historical exclusions with a numeric annex."""
    policy = inputs["policy"]
    archived = results["r1_policy_comparison"]
    old = policy["r1_admission"]["comparison_variants"]
    if set(archived) != set(old):
        raise ValueError("Consolidation requires the full pinned comparison baseline")
    current = _check_current(results, archived)
    strict = strict_flags(policy)
    resource_holds = [flag for flag in strict if flag not in METHOD_EVIDENCE_FLAGS]
    method_scenarios = _method_scenarios()
    scenarios = _covered_holdings(resource_holds, old) | method_scenarios
    criteria = inputs["criteria_by_project"]
    evaluated = r1_policy_comparison(criteria, policy,
                                     variants={STRICT_MODE: strict, **{k: v for k, v in scenarios.items() if k != "include"}},
                                     evidence_flags=criterion_method_evidence)
    filtered = evaluated.pop(STRICT_MODE)
    comparables = sum(cell["state"] == "COMPARABLE" for row in criteria.values() for cell in row.values())
    for column in method_scenarios:
        if column == "include":
            evaluated[column] = current
        group = evaluated[column]
        evaluated[column] = {**group, "comparables": comparables - sum(map(len, group["excluded_criteria"].values()))}
    variants = {key: value for key, value in archived.items() if key != CURRENT_MODE} | evaluated
    return {
        "version": COMPARISON_VERSION,
        "strict_flags": strict,
        "current_panel_sha256": digest(results["panels"]),
        "modes": {CURRENT_MODE: current, STRICT_MODE: filtered},
        "annex": _numeric_annex(variants, archived, old | scenarios),
    }


def check_comparison_annex(annex, policy):
    """Reject altered coverage, flag names, and nonnumeric or duplicate annex entries."""
    if not isinstance(annex, dict) or set(annex) != {"columns", "rows"}:
        raise ValueError("Invalid numeric MCDA comparison annex shape")
    anchored = policy["r1_admission"]["comparison_variants"]
    flags = strict_flags(policy)
    method_scenarios = _method_scenarios()
    held = {name: hold for name, hold in anchored.items() if name != CURRENT_MODE}
    expected = held | _covered_holdings([flag for flag in flags if flag not in METHOD_EVIDENCE_FLAGS], anchored) | method_scenarios
    columns = annex["columns"]
    counts = {}
    for entry in columns:
        key = entry["id"]
        witness = {"archived_pointer", "archived_variant_sha256"} if key in held else set()
        if (key in counts or set(entry) != {"id", "excludes", "numbers"} | witness or expected.get(key) != entry["excludes"]
                or type(entry["numbers"]) is not int or entry["numbers"] < 1):
            raise ValueError("Invalid or duplicate MCDA comparison annex column")
        if witness and (entry["archived_pointer"] != f"/r1_policy_comparison/{key}"
                        or len(entry["archived_variant_sha256"]) != 64
                        or any(char not in "0123456789abcdef" for char in entry["archived_variant_sha256"])):
            raise ValueError("Invalid original comparison citation")
        counts[key] = 0
    if set(counts) != set(expected):
        raise ValueError("MCDA comparison annex does not cover every authorized comparison")
    last = ""
    for row in annex["rows"]:
        values = row["values"]
        if (set(row) != {"metric", "values"} or not row["metric"].startswith("/") or not last < row["metric"]
                or not isinstance(values, list) or len(values) != len(columns) or not any(value is not None for value in values)):
            raise ValueError("Invalid numeric MCDA comparison metric")
        for column, token in zip(columns, values, strict=True):
            if token is None:
                continue
            if type(token) is not str or list(json_numeric_values(json.loads(token))) != [("/", token)]:
                raise ValueError("Invalid numeric precision token in MCDA comparison annex")
            counts[column["id"]] += 1
        last = row["metric"]
    if any(counts[entry["id"]] != entry["numbers"] for entry in annex["columns"]):
        raise ValueError("MCDA comparison annex numeric coverage differs from its column counts")


def _excluded(code, cell, flags, version, compact):
    return bool(criterion_exclusion_flags(code, cell, flags, version)) or (
        compact and cell["state"] == "COMPARABLE" and bool(criterion_method_evidence(cell).intersection(flags))
    )


def _check_comparison_group(group, exclusions, eligible, base_panels, *, current):
    if (set(group) != {"r1_comparable_projects", "panels"} or group["r1_comparable_projects"] != eligible
            or [panel["id"] for panel in group["panels"]] != sorted(base_panels)):
        raise ValueError("MCDA comparison does not match its admitted Project set or panel definitions")
    for panel in group["panels"]:
        base = base_panels[panel["id"]]
        expected = sorted(project for project in base["eligible_projects"]
                          if not exclusions[project].intersection(base["criterion_codes"]))
        if (panel["eligible_projects"] != expected
                or any(panel[key] != base[key] for key in ("criterion_codes", "scenario_weights", "minimum_cohort"))
                or (current and panel != base)):
            raise ValueError("MCDA comparison modifies fixed weights, criteria or membership")


def check_web_comparisons(mcda, project_ids, codes, check_panel):
    """Verify current cohort and strict eligibility, retaining historical v2–v4 format support."""
    comparison = mcda.get("r1_policy_comparison")
    version = mcda["policy_version"]
    compact = "r1_comparison_annex" in mcda
    if comparison is None and version not in R1_COMPARISON_VERSIONS and not compact:
        return
    if version not in R1_COMPARISON_VERSIONS or mcda["policy_sha256"] != policy_sha256(version):
        raise ValueError("MCDA comparison lacks a pinned policy")
    policy = load_policy(version)
    variants = policy["r1_admission"]["comparison_variants"]
    if compact:
        check_comparison_annex(mcda["r1_comparison_annex"], policy)
        variants = {CURRENT_MODE: (), STRICT_MODE: strict_flags(policy)}
    if not isinstance(comparison, dict) or set(comparison) != set(variants):
        raise ValueError("MCDA comparison requires the exact policy cohorts")
    criteria = mcda["project_criteria"]
    base_panels = {panel["id"]: panel for panel in mcda["panels"]}
    for variant, flags in variants.items():
        group = comparison[variant]
        exclusions = {
            project: {code for code, row in cells.items() if _excluded(code, row, flags, version, compact)}
            for project, cells in criteria.items()
        }
        eligible = sorted(project for project, cells in criteria.items() if cells["R1"]["state"] == "COMPARABLE"
                          and "R1" not in exclusions[project])
        _check_comparison_group(group, exclusions, eligible, base_panels, current=variant == CURRENT_MODE)
        for panel in group["panels"]:
            check_panel(panel, project_ids, codes)
