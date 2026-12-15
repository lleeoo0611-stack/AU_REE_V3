"""Structural and accounting checks for versioned research-round receipts."""

from datetime import date
from hashlib import sha256
import json
import math
import re

from au_ree_v3.blocker_forecast import census_v1_freeze_ready
from au_ree_v3.researcher_resource_rules import DECISION_SCREENS as CENSUS_RESEARCHER_DECISIONS

SCHEMA = "round-summary-v1"
SUMMARY_PATH = re.compile(r"docs/research/round_summary_r([1-9][0-9]*[a-z]?)\.json")
FORECAST_PATH = re.compile(r"docs/research/blocker_forecast_r([1-9][0-9]*[a-z]?)\.json")
R83_SUMMARY = "docs/research/round_summary_r83.json"
R84A_SUMMARY = "docs/research/round_summary_r84a.json"
_GOVERNANCE_R33 = "docs/development/au_ree_development_governance_v3.3.txt"
_GOVERNANCE_R34 = "docs/development/au_ree_development_governance_v3.4.txt"
GOVERNANCE_ADOPTION_SUMMARIES = {_GOVERNANCE_R33: R83_SUMMARY, _GOVERNANCE_R34: R84A_SUMMARY}
_PHASES = frozenset({"fetch", "parse", "development", "quick", "full", "reporting"})
_DIAGNOSTIC_PHASES = frozenset({"parse", "comparison", "reporting"})
_MODEL_EXPERIMENT_PHASES = _PHASES | {"training", "evaluation"}
_PHASE_FIELDS = {"84b": _DIAGNOSTIC_PHASES, "86": _MODEL_EXPERIMENT_PHASES}
_COMMIT = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_DECISION_ID = re.compile(r"(?:[A-H]-)?[1-9][0-9]*")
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
        (_matches(_DECISION_ID, decision) or decision in CENSUS_RESEARCHER_DECISIONS)
        and _integer_counts(row, {"in_scope", "passed"})
        and row["passed"] <= row["in_scope"] for decision, row in decisions.items()
    )


def _engineering_counts(engineering):
    if not isinstance(engineering, dict) or not _integer_counts({key: engineering.get(key) for key in _ENGINEERING}, _ENGINEERING):
        return False
    return _nonnegative_number(engineering.get("receipt_mb"))


def _nonnegative_number(value):
    return type(value) in {int, float} and value >= 0 and (type(value) is int or math.isfinite(value))


def _phase_timing(timing, required):
    if not isinstance(timing, dict):
        return False
    allowed = (required,) if required is not None else (_PHASES, _DIAGNOSTIC_PHASES, _MODEL_EXPERIMENT_PHASES)
    return timing.keys() in allowed and all(_nonnegative_number(seconds) for seconds in timing.values())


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


def _study_errors(document):
    """Validate an evidence-ledger receipt independently of any historical display shape."""
    if "binding_contract" in document or "terminal_states" in document:
        yield "Do not mix study and presentation contracts."
    try:
        replay = document["replay"]
        tables = replay["fingerprint"]["tables"]
        canonical = json.dumps(tables, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        digest = sha256(canonical).hexdigest()
        if (digest != document["candidate_id"] or digest != replay["fingerprint"]["sha256"]
                or digest != replay["resume"] or not replay["same_logical_data"]
                or len(replay["runs"]) < 2 or any(r["resume"] != digest for r in replay["runs"])):
            yield "Study fingerprint or independent replay mismatch."
        if not all(type(v["rows"]) is int and v["rows"] >= 0
                   and _matches(_DIGEST, v["sha256"]) for v in tables.values()):
            yield "Malformed table fingerprint."
        required = {"graph_node","graph_edge","fact","fact_validation","feature_row","document_version",
                    "flow_result","research_task","evidence_anchor","indicator_result","decision_matrix"}
        if not required <= tables.keys() or not replay["guard"] or not replay["with_duplicate_import"]:
            yield "Missing independent SQL build, duplicate check or table evidence."
        graph = document["graph"]
        operations = {"history","deposit","evidence","upstream","projects","versions","conflicts",
                      "downstream","missing","eligibility"}
        if (not operations <= graph["queries"].keys()
                or sum(graph["edges"].values()) != tables["graph_edge"]["rows"]):
            yield "Incomplete graph audit."
        study = document["study"]
        comparison = study["decision"]
        if (study["integrity_check"] != "ok" or study["foreign_key_check"] != 0
                or sum(study["indicators"].values()) != tables["indicator_result"]["rows"]
                or study["features"]["rows"] != sum(study["features"][k] for k in ("train","holdout","quarantine"))
                or study["features"]["overlaps"] != 0):
            yield "Study integrity, indicator or learning cohort accounting failed."
        if (sum(comparison["criteria"].values()) != comparison["comparable"]
                or comparison["rankings"] != tables["ranking_result"]["rows"]
                or comparison["sensitivities"] != tables["sensitivity_result"]["rows"]):
            yield "Decision counts differ from the SQL evidence."
        if document["verification"]["browser"]["snapshot"] != replay["site"]["snapshot_sha256"]:
            yield "Browser tested a different study."
        if not all(f"Gate{i}" in document["completion"] for i in range(1,8)):
            yield "Each study gate requires an explicit outcome."
        if "transfer" in document:
            transfer = document["transfer"]
            archive = transfer["archive"]
            if (not _matches(_DIGEST, archive["original_sha256"])
                    or archive["original_sha256"] != archive["reconstructed_sha256"]
                    or archive["entries"] + archive["details"] != tables["archive_entry"]["rows"]
                    or archive["projects"] != tables["archive_project"]["rows"]
                    or transfer["relations"] != tables["edition_relation"]["rows"]
                    or transfer["operands"]["resolved"] + transfer["operands"]["unresolved"]
                    != tables["archive_operand"]["rows"]):
                yield "Archived study transfer did not reconcile."
    except (TypeError, ValueError, KeyError, AttributeError):
        yield "Incomplete or malformed SQLite study evidence."


def validate_round_summary(document, *, phase_fields=None):
    """Return field diagnostics, without inferring results from execution or source availability."""
    if not isinstance(document, dict):
        return ["The round summary must be a JSON object."]
    study = document.get("research_contract") == "sqlite-study-v1"
    errors = list(_study_errors(document) if study else _cohort_counts(document))
    if study and "worklist_1180" in document:
        errors.extend(_cohort_counts(document))
    gates = document.get("gates")
    checks = (
        (document.get("schema") == SCHEMA, "schema must be round-summary-v1."),
        (_calendar_date(document.get("cutoff")), "cutoff must be an ISO calendar date."),
        (_matches(_COMMIT, document.get("base_commit")), "base_commit must be a full Git SHA."),
        (_matches(_DIGEST, document.get("candidate_id")), "candidate_id must be a candidate SHA-256."),
        ((study and "coverage" not in document) or _integer_counts(document.get("coverage"), _COVERAGE), "coverage requires the six requested counts."),
        (_decision_counts(document.get("decisions")), "decisions require historical IDs or policy subrule IDs and in-scope/pass counts."),
        (_engineering_counts(document.get("engineering")), "engineering requires the measured counts and receipt_mb."),
        (isinstance(gates, dict) and gates.keys() == _GATES and all(_is_status(value, _STATUSES) for value in gates.values()),
         "gates requires explicit F0–F5 outcomes."),
        (_ci_evidence(document.get("ci")), "ci requires job conclusions and run links for observed outcomes."),
        (_completion(document.get("completion")), "completion requires each criterion's status, achieved result and reason."),
    )
    errors.extend(message for passed, message in checks if not passed)
    if (phase_fields is not None or "phase_timing" in document) and not _phase_timing(document.get("phase_timing"), phase_fields):
        errors.append("phase_timing requires finite, nonnegative wall-clock seconds for each required phase.")
    return errors


def binding_audit_can_merge(audit):
    """A real audit sample must be complete and at most five percent missed."""
    if audit.get("status") == "NOT_RUN":
        return audit.get("sample_size") == audit.get("completed") == audit.get("missed") == 0
    count = audit.get("sample_size")
    misses = audit.get("missed")
    fraction = audit.get("miss_rate")
    return (audit.get("status") == "PASS" and type(count) is int and count > 0
            and audit.get("completed") == count and type(misses) is int and 0 <= misses <= count
            and _nonnegative_number(fraction) and fraction == misses / count and fraction <= .05)


def _binding_stop_matches_receipts(document, counts, governed_evidence):
    audit = document.get("audit", {})
    final = document.get("final_audit", {})
    history = document.get("numeric_history")
    if (not isinstance(history, list) or not history or any(type(count) is not int or count < 0 for count in history)
            or history[-1] != document.get("progress_numeric_present") or not isinstance(final, dict)):
        return False
    expected = {"all_cells_settled": counts.get("UNRESOLVED") == 0,
                "last_two_rounds_zero_numeric": history[-2:] == [0, 0]}
    if not governed_evidence:
        expected |= {"last_audit_at_most_five_percent": audit.get("status") == "PASS" and binding_audit_can_merge(audit),
                     "final_audit_at_most_five_percent": final.get("status") == "PASS" and binding_audit_can_merge(final)}
    return document["stop_check"] == expected


def _binding_loop_violations(document):
    labels = {"PRESENT", "NOT_IN_SOURCES", "NOT_APPLICABLE", "NEEDS_RESEARCHER_DECISION", "UNRESOLVED"}
    settlement = document.get("binding_contract") == "census-field-binding-loop-v3"
    governed_evidence = settlement or document.get("binding_contract") == "census-field-binding-loop-v2"
    optional = {"UNRESOLVED_ORIGINAL_MISSING"} if governed_evidence else set()
    if governed_evidence and not _matches(_DIGEST, document.get("government_requery", {}).get("receipt_sha256")):
        yield "The current binding contract requires the exact government requery receipt."
    terminal = document.get("terminal_states", {})
    counts = terminal.get("counts", {})
    columns = terminal.get("by_column", {})
    if (terminal.get("total") != 4185 or not _integer_counts(counts, labels, optional)
            or sum(counts.values()) != 4185 or len(columns) != 45
            or any(not _integer_counts(values, labels, optional) or sum(values.values()) != 93 for values in columns.values())
            or any(sum(v.get(key, 0) for v in columns.values()) != counts.get(key, 0) for key in labels | optional)):
        yield "Binding rounds require an accounted 93×45 terminal ledger."
    if type(document.get("progress_numeric_present")) is not int or document["progress_numeric_present"] < 0:
        yield "Binding rounds require a nonnegative numeric PRESENT increment."
    queue = document.get("decision_queue")
    if not isinstance(queue, list) or any(
        not isinstance(draft, dict) or type(draft.get("unlock_count")) is not int or draft["unlock_count"] < (0 if settlement else 1 if governed_evidence else 2)
        or not draft.get("proposal") or not draft.get("simulation_sha256") for draft in queue
    ):
        yield "Each queued rule proposal needs a dry run with an allowed count of unlocked cells."
    if settlement:
        yield from _settlement_errors(document, counts, queue)
    audit = document.get("audit", {})
    if (not isinstance(audit, dict) or not {"sample_size", "seed", "missed", "missed_cells", "status"} <= audit.keys()
            or type(audit["seed"]) is not int or not _integer_counts(
                {k: audit[k] for k in ("sample_size", "missed")}, {"sample_size", "missed"})
            or not isinstance(audit["missed_cells"], list) or audit["missed"] != len(audit["missed_cells"])):
        yield "Binding rounds require a reproducible audit and its missed cells."
    elif not binding_audit_can_merge(audit):
        yield "A binding round with sampled terminal cells cannot merge before its independent audit passes."
    stop = document.get("stop_check", {})
    expected = {"all_cells_settled", "last_two_rounds_zero_numeric"}
    if not governed_evidence:
        expected |= {"last_audit_at_most_five_percent", "final_audit_at_most_five_percent"}
    if set(stop) != expected or any(type(value) is not bool for value in stop.values()):
        yield "Binding rounds require the explicit stopping conditions of their recorded contract."
    elif isinstance(audit, dict) and isinstance(counts, dict) and not _binding_stop_matches_receipts(document, counts, governed_evidence):
        yield "Binding stopping conditions must agree with measured terminal, audit and numeric outcomes."


def _settlement_errors(document, counts, queue):
    """Require closure, a real final audit and explicit zero-yield policy simulations."""
    for section in ("audit", "final_audit"):
        audit = document.get(section)
        if not isinstance(audit, dict) or audit.get("status") != "PASS" or not binding_audit_can_merge(audit):
            yield f"Settlement requires a successful independent {section}."
    if not all(document.get("stop_check", {}).values()):
        yield "Settlement requires both numeric stability and zero unresolved cells."
    if not isinstance(queue, list):
        return
    keys = set()
    for draft in queue:
        if (not isinstance(draft, dict) or not draft.get("cells") or not draft.get("failure_condition")
                or draft.get("changes_approved_rule") is not False or not isinstance(draft.get("dry_run"), list)
                or draft.get("unlock_count") != len(draft["dry_run"])):
            yield "A settlement draft must identify affected keys and actual simulated outcomes."
            continue
        for key in draft["cells"]:
            if not isinstance(key, list) or len(key)!=2 or not all(isinstance(x,str) for x in key) or tuple(key) in keys:
                yield "Settlement policy keys must be distinct project and column pairs."
            else:
                keys.add(tuple(key))
    if len(keys) != counts.get("NEEDS_RESEARCHER_DECISION"):
        yield "Every pending policy cell needs exactly one draft."


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Research receipt JSON contains duplicate keys.")
    return obj


def round_summary_violations(base, candidate):
    """Validate changed Git blobs and require the governance-adoption round's receipt."""
    errors = {}
    timelines = {}
    governed_timing = _GOVERNANCE_R34 in candidate
    paths = {path for path in candidate if SUMMARY_PATH.fullmatch(path) and candidate[path] != base.get(path)}
    for forecast in sorted(candidate):
        if match := FORECAST_PATH.fullmatch(forecast):
            summary = f"docs/research/round_summary_r{match[1]}.json"
            if summary not in candidate:
                errors[summary] = [f"{forecast} requires a round summary with the same round number."]
            elif candidate[forecast] != base.get(forecast) or summary in paths:
                paths.add(summary)
                if governed_timing and summary != R83_SUMMARY:
                    timelines[summary] = candidate[forecast]
    for governance, summary in GOVERNANCE_ADOPTION_SUMMARIES.items():
        if governance in candidate and governance not in base:
            if summary in candidate:
                paths.add(summary)
            else:
                errors[summary] = ["Governance adoption requires its research-round summary."]
    for path in sorted(paths):
        try:
            document = json.loads(candidate[path], object_pairs_hook=_unique_object)
        except ValueError as error:
            errors[path] = [str(error)]
            continue
        round_id = SUMMARY_PATH.fullmatch(path)[1]
        phase_fields = _PHASE_FIELDS.get(round_id, _PHASES) if governed_timing and path != R83_SUMMARY else None
        violations = validate_round_summary(document, phase_fields=phase_fields)
        if int(re.match(r"\d+", round_id)[0]) >= 320 and isinstance(document, dict):
            if document.get("research_contract") == "sqlite-study-v1":
                if int(re.match(r"\d+", round_id)[0]) < 365:
                    violations.append("The SQL study contract cannot replace an older receipt.")
            else:
                violations.extend(_binding_loop_violations(document))
            if (document.get("binding_contract")=="census-field-binding-loop-v3"
                    and int(re.match(r"\d+",round_id)[0])>=339 and not check_measured_work(document)):
                violations.append("Settlement worksets must be nonempty, distinct, and account for every residual blocker.")
        if path in timelines and isinstance(document, dict):
            violations.extend(_freeze_violations(document, timelines[path]))
        if violations:
            errors[path] = violations
    return errors


def _freeze_violations(document, payload):
    try:
        forecast = json.loads(payload, object_pairs_hook=_unique_object)
        expected = census_v1_freeze_ready(forecast)
    except ValueError as error:
        return [str(error)]
    if forecast.get("release_id") != document.get("candidate_id"):
        return ["The blocker forecast must describe the candidate recorded in its round summary."]
    if document.get("census_v1_freeze_ready") is not expected:
        return ["census_v1_freeze_ready must match the categories of the remaining blocked cells."]
    return []


def check_measured_work(document):
    """Verify worklist conservation and distinguish a drained queue from governance §8.3."""
    iterations = document.get("iterations")
    numeric = document.get("numeric_history")
    if not iterations or not isinstance(iterations,list) or not isinstance(numeric,list) or len(iterations)!=len(numeric):
        return False
    previous = None
    fingerprints = set()
    for record,count in zip(iterations,numeric,strict=True):
        if not isinstance(record,dict) or not isinstance(record.get("workset"),list):
            return False
        keys = record["workset"]
        if not keys or len(keys)!=record.get("rechecked") or count!=record.get("progress_numeric_present"):
            return False
        if any(not isinstance(k,list) or len(k)!=2 or not all(isinstance(x,str) for x in k) for k in keys):
            return False
        current = set(map(tuple,keys))
        fingerprint = record.get("input_sha256")
        if len(current)!=len(keys) or (previous is not None and not current<=previous):
            return False
        if not _matches(_DIGEST,fingerprint) or fingerprint in fingerprints:
            return False
        fingerprints.add(fingerprint)
        previous = current
    return (iterations[-1].get("confirmation") is True and document.get("technical_queue_drained") is True
            and remaining_categories_match(document))


def remaining_categories_match(document):
    counts = document.get("terminal_states",{}).get("counts",{})
    by_cause = document.get("disposition_counts",{})
    if not isinstance(by_cause,dict) or not set(by_cause)<={"ACCESS_BLOCK","DATA_GAP","ENGINEERING","RULE_LIMIT"}:
        return False
    if not all(type(v) is int and v>=0 for v in by_cause.values()):
        return False
    if not isinstance(counts,dict) or not all(type(v) is int for v in counts.values()):
        return False
    blocked = sum(v for k,v in counts.items() if k not in {"NOT_APPLICABLE","PRESENT"})
    eligible = not (by_cause.get("RULE_LIMIT",0) or by_cause.get("ENGINEERING",0))
    return blocked==sum(by_cause.values()) and document.get("governance_stop") is eligible
