"""Dry-run specific rule alternatives for witnessed Census conflicts."""

from collections import defaultdict

from .census_binding_loop import CHECKS, UNSETTLED, snapshot_hash, validate_terminal
from .researcher_resource_rules import SCREENS


def _exact_day_tiebreak(mark):
    positive = [row for row in mark["binding_attempts"] if row.get("entry") and row.get("clause") and row.get("temporal_check")]
    if len(positive) < 2:
        return None
    latest = max(row.get("published_at") or row.get("published_at_upper_bound") or "" for row in positive)
    tied = [row for row in positive if (row.get("published_at") or row.get("published_at_upper_bound")) == latest]
    if len({row["candidate_value"] for row in tied}) < 2:
        return None
    exact = [row for row in tied if row.get("published_at") == latest]
    if len({row["candidate_value"] for row in exact}) == 1 and any(row.get("published_at_upper_bound") for row in tied):
        return min(exact, key=lambda r: (r["sha256"], r["page"], r["locator"]))
    return None


def _single_table_control(mark):
    candidates = [item for item in mark["binding_attempts"] if item.get("illustrative_entry") and item.get("candidate_value")
                  and item["blocking_reason"] == "PROJECT_SCOPE_UNBOUND" and item.get("scoped_statement_explicit")
                  and (item.get("value_check") or {}).get("status") == "PASS"
                  and (item.get("temporal_check") or {}).get("status") == "ELIGIBLE"]
    if not candidates or len({i["candidate_value"] for i in candidates}) != 1:
        return None
    return min(candidates, key=lambda r: (r["sha256"], r["page"], r["locator"]))


_ALTERNATIVES = (
    ("VALUE_CONFLICT", "同一日若精確公告及公開日上界值衝突，取具有精確公告日且其數值一致的來源。", _exact_day_tiebreak),
    ("PROJECT_SCOPE_UNBOUND", "在沒有既選 MRE 時，對已明確點名本案且同列算術通過的 JORC 表，允許展示該表聲明範圍的數值。", _single_table_control),
)


def assess_rule_drafts(states, marks):
    """Record distinct counterfactual selections, keeping original display values untouched."""
    candidates = defaultdict(dict)
    for key, mark in marks.items():
        if states[key]["state"] != UNSETTLED:
            continue
        for failed, proposal, evaluate in _ALTERNATIVES:
            if evidence := evaluate(mark):
                candidates[failed, proposal][key] = evidence
                break
    for (failed, proposal), rows in candidates.items():
        output = [[p, f, e["sha256"], e["page"], e["candidate_value"]] for (p, f), e in sorted(rows.items())]
        draft = {"failure_condition": failed, "proposal": proposal, "simulation_sha256": snapshot_hash(output),
                 "changes_approved_rule": False, "unlocks": sorted(rows), "dry_run": output}
        for key, evidence in rows.items():
            checks = dict(evidence.get("checks", {}))
            checks[failed] = {"status": "FAIL", "detail": failed}
            for rule in set(SCREENS) | CHECKS:
                checks.setdefault(rule, {"status": "NOT_APPLICABLE", "detail": "Not a changed gate in this simulation"})
            proof = {k: evidence[k] for k in ("sha256", "page", "locator", "quote", "candidate_value")}
            proof.update(checks=checks, draft=draft, blocking_reason=failed)
            if validate_terminal("NEEDS_RESEARCHER_DECISION", proof):
                states[key] = {"state": "NEEDS_RESEARCHER_DECISION", "evidence": proof, "changed": True, "numeric": False}
