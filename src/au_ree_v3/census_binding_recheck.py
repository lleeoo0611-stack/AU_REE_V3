"""Revalidate pinned locations and resource proposals with current rules."""

from collections import defaultdict

from .census_display_evidence import display_temporal
from .census_display_recovery import native_resource_facts
from .census_display_standard import entry
from .census_raster_resources import raster_resource_facts
from .census_restatement_review import compare_restatements
from .census_rule_trial import is_resource_field, native_proposals
from .census_rule_trial_run import candidate_attempt, screen_literal_location
from .issuer_status import index_scope_aliases
from .researcher_resource_rules import LABEL, SCREENS, SCOPE, publication_bound


def screen_current_location(field, literal, project, scope, survey, qualified, cutoff):
    """Retry a literal under current context; old candidate verdicts are not inputs."""
    sha = literal["sha256"]
    edition = scope.get(sha)
    temporal = display_temporal(qualified, edition) if edition else None
    first = survey.pages(sha)
    clock = publication_bound(temporal, cutoff)
    locator = {key: value for key, value in literal.items() if key not in {
        "passed", "required", "applicable", "blocking_reason", "binding_detail", "value_check", "control",
    }}
    screened = screen_literal_location({**locator, "published_at": clock.get("publication_sort_day")}, field,
                                       first[0] if first else "", cutoff, index_scope_aliases(project))
    screened.update(clock)
    return [{**screened, "rule_id": rule, "checks": {key: {
        "status": "PASS" if key in screened["passed"] else "FAIL",
        "detail": screened["passed"].get(key) or screened["blocking_reason"],
    } for key in screened["required"]},
             "blocking_reason": "" if rule in screened["passed"] else screened["blocking_reason"]}
            for rule in screened["required"]]


def _resource_option(proposal):
    attempt = candidate_attempt(proposal)
    required = tuple(attempt["required"])
    passed = attempt["passed"]
    failure = attempt["blocking_reason"]
    if not failure:
        failure = next((SCREENS[rule][0] for rule in required if rule not in passed), "")
    checks = {rule: {"status": "PASS" if rule in passed else "FAIL",
                     "detail": passed.get(rule) or failure} for rule in required}
    proof = proposal["entry"]["evidence"]
    simulated = (failure == "PROJECT_SCOPE_UNBOUND" and SCOPE in required and SCOPE not in passed
                 and set(required) - {SCOPE} <= passed.keys() and bool(proposal["entry"]["scope"]))
    return {**attempt, **{k: proof.get(k) for k in ("temporal_check", "published_at_upper_bound")},
            "illustrative_entry": simulated, "scoped_statement_explicit": simulated,
            "candidate_value": proposal["entry"]["value"], "rule_id": next(iter(required), SCOPE),
            "blocking_reason": failure, "eligible_rule_set": list(required), "checks": checks,
            "entry": proposal["entry"] if not failure else None}


def replay_resource_options(board, project, wanted, scope, survey, qualified, cutoff, inputs):
    """Use the production resource mapper and its independent raster checks."""
    found = defaultdict(list)
    fields = {field for field in wanted if is_resource_field(field)}
    if not fields:
        return found
    rows = []
    for edition in scope.values():
        stamp = display_temporal(qualified, edition)
        if publication_bound(stamp, cutoff) and edition["kind"] == "pdf":
            first = len(rows)
            for _ in native_resource_facts(project, edition, survey, stamp, rebinding_rows=rows):
                pass
            _bind_publication(rows[first:], stamp, cutoff)
    conflicts = compare_restatements(inputs["comparisons"], survey, project.project_id)
    conflict_fields = {field for field, record in conflicts if record["comparison"] == "CONFLICT"}
    for field, proposal in native_proposals(board, fields, rows, cutoff, conflict_fields, entry):
        found[field].append(_resource_option(proposal))
    current = {column: value["entries"] for column, value in board["cells"].items()}
    marks = {}
    for field, value, proof, detail in raster_resource_facts(current, project, scope, survey, qualified, inputs,
                                                             cutoff=cutoff, label_reviews=marks):
        if field in fields and field in marks and field not in conflict_fields:
            control = next((review for review in marks[field] if review["evidence"]["locator"] == proof["locator"]), None)
            if control:
                found[field].append({**control["evidence"], "attempt_result": "LOCATED", "rule_id": LABEL,
                                     "blocking_reason": "", "candidate_value": value,
                                     "value_check": control["passed"][LABEL]["value_check"],
                                     "entry": entry(value, "AS_REPORTED_RESOURCE", proof, **detail)})
    return found


def _bind_publication(rows, stamp, cutoff):
    clock = publication_bound(stamp, cutoff)
    for row in rows:
        row["evidence"].update(clock)
        for measurement in row["measurements"].values():
            measurement["proof"].update(clock)
