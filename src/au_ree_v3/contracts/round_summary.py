"""Structural and accounting checks for versioned research-round receipts."""

from datetime import date
import json
import math
import re

SCHEMA = "round-summary-v1"
SUMMARY_PATH = re.compile(r"docs/research/round_summary_r[1-9][0-9]*\.json")
FORECAST_PATH = re.compile(r"docs/research/blocker_forecast_r([1-9][0-9]*)\.json")
R83_SUMMARY = "docs/research/round_summary_r83.json"
GOVERNANCE_PATH = "docs/development/au_ree_development_governance_v3.3.txt"
_COMMIT = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_DECISION_ID = re.compile(r"[1-9][0-9]*")
_ACTIONS_RUN = re.compile(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/[0-9]+(?:/job/[0-9]+)?")
_COVERAGE = {"census_present", "website_present", "validated_descriptive", "formal_scientific",
             "comparable_project_criteria", "complete_r1_s1"}
_WORK_STATES = {"PASS", "BLOCKED", "FAIL", "NOT_RUN"}
_LISTING = {"LISTED", "DELISTED", "UNKNOWN"}
_OTHER_LISTING = {"UNLISTED_PRIVATE", "UNLISTED_GOVERNMENT"}
_GAPS = set("ABCDEF") | {"RESOLVED", "UNRESOLVED"}
_ENGINEERING = {"cycles", "private_references", "max_ast_branch_score", "duplicate_function_groups",
                "src_python_loc", "tools_python_loc", "tests_python_loc"}
_GATES = {f"F{index}" for index in range(6)}
_STATUSES = _WORK_STATES | {"UNMEASURED"}
_CI_CONCLUSIONS = {"success", "failure", "skipped", "cancelled", "neutral", "timed_out",
                   "action_required", "stale", "startup_failure"}
_UNEXECUTED = {"NOT_RUN", "UNMEASURED"}


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _calendar_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _integer_counts(values, required=frozenset(), optional=frozenset()):
    return (isinstance(values, dict) and required <= values.keys() <= required | optional
            and all(type(count) is int and count >= 0 for count in values.values()))


def _count_mapping(values):
    return (isinstance(values, dict) and all(isinstance(key, str) and key.strip() for key in values)
            and _integer_counts(values, set(values)))


def _cohort_counts(document):
    work = document.get("worklist_1180")
    if (not isinstance(work, dict) or not _integer_counts({k: v for k, v in work.items() if k != "blocking_reason_counts"}, _WORK_STATES)
            or sum(work[key] for key in _WORK_STATES) != 1180 or not _count_mapping(work.get("blocking_reason_counts"))):
        yield "worklist_1180 requires four counts totaling 1,180 and blocking_reason_counts."
    listing = document.get("listing_status")
    if not _integer_counts(listing, _LISTING, _OTHER_LISTING) or sum(listing.values()) != 93:
        yield "listing_status requires the governed listing counts totaling 93."
    gaps = document.get("gaps_67")
    if not _integer_counts(gaps, _GAPS) or sum(gaps.values()) != 67:
        yield "gaps_67 requires classifications A–F, RESOLVED and UNRESOLVED totaling 67."


def _decision_counts(decisions):
    return isinstance(decisions, dict) and all(
        _matches(_DECISION_ID, decision) and _integer_counts(row, {"in_scope", "passed"})
        and row["passed"] <= row["in_scope"] for decision, row in decisions.items()
    )


def _engineering_counts(engineering):
    if not isinstance(engineering, dict) or not _integer_counts({key: engineering.get(key) for key in _ENGINEERING}, _ENGINEERING):
        return False
    megabytes = engineering.get("receipt_mb")
    return type(megabytes) in {int, float} and megabytes >= 0 and (type(megabytes) is int or math.isfinite(megabytes))


def _is_status(value, permitted):
    return isinstance(value, str) and value in permitted


def _ci_evidence(ci):
    if not isinstance(ci, dict) or not isinstance(ci.get("jobs"), dict) or not ci["jobs"]:
        return False
    jobs, commit, runs = ci["jobs"], ci.get("commit"), ci.get("runs")
    if not all(isinstance(name, str) and name.strip() and _is_status(status, _STATUSES | _CI_CONCLUSIONS)
               for name, status in jobs.items()):
        return False
    if not isinstance(runs, list) or not all(_matches(_ACTIONS_RUN, run) for run in runs):
        return False
    if commit is None:
        return not runs and set(jobs.values()) <= _UNEXECUTED
    return _matches(_COMMIT, commit) and bool(runs)


def _completion(criteria):
    return isinstance(criteria, dict) and bool(criteria) and all(
        isinstance(key, str) and key.strip() and isinstance(result, dict)
        and _is_status(result.get("status"), _STATUSES) and "achieved" in result
        and (result["status"] != "PASS" or result["achieved"] is not None)
        and isinstance(result.get("reason"), str) and result["reason"].strip()
        for key, result in criteria.items()
    )


def validate_round_summary(document):
    """Return field diagnostics, without inferring results from execution or source availability."""
    if not isinstance(document, dict):
        return ["The round summary must be a JSON object."]
    errors = list(_cohort_counts(document))
    gates = document.get("gates")
    checks = (
        (document.get("schema") == SCHEMA, "schema must be round-summary-v1."),
        (_calendar_date(document.get("cutoff")), "cutoff must be an ISO calendar date."),
        (_matches(_COMMIT, document.get("base_commit")), "base_commit must be a full Git SHA."),
        (_matches(_DIGEST, document.get("candidate_id")), "candidate_id must be a candidate SHA-256."),
        (_integer_counts(document.get("coverage"), _COVERAGE), "coverage requires the six requested counts."),
        (_decision_counts(document.get("decisions")), "decisions require numeric IDs and in-scope/pass counts."),
        (_engineering_counts(document.get("engineering")), "engineering requires the measured counts and receipt_mb."),
        (isinstance(gates, dict) and gates.keys() == _GATES and all(_is_status(value, _STATUSES) for value in gates.values()),
         "gates requires explicit F0–F5 outcomes."),
        (_ci_evidence(document.get("ci")), "ci requires job conclusions and run links for observed outcomes."),
        (_completion(document.get("completion")), "completion requires each criterion's status, achieved result and reason."),
    )
    errors.extend(message for passed, message in checks if not passed)
    return errors


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Round summary JSON contains duplicate keys.")
    return obj


def round_summary_violations(base, candidate):
    """Validate changed Git blobs and require the governance-adoption round's receipt."""
    errors = {}
    paths = {path for path in candidate if SUMMARY_PATH.fullmatch(path) and candidate[path] != base.get(path)}
    for forecast in sorted(candidate):
        if match := FORECAST_PATH.fullmatch(forecast):
            summary = f"docs/research/round_summary_r{match[1]}.json"
            if summary not in candidate:
                errors[summary] = [f"{forecast} requires a round summary with the same round number."]
            elif candidate[forecast] != base.get(forecast):
                paths.add(summary)
    if GOVERNANCE_PATH in candidate and GOVERNANCE_PATH not in base and R83_SUMMARY not in candidate:
        errors[R83_SUMMARY] = ["The R83 governance adoption requires its research-round summary."]
    for path in sorted(paths):
        try:
            document = json.loads(candidate[path], object_pairs_hook=_unique_object)
        except ValueError as error:
            errors[path] = [str(error)]
            continue
        if violations := validate_round_summary(document):
            errors[path] = violations
    return errors
