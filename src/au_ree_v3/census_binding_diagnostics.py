"""Account for each surveyed Census gap and its strongest remaining evidence."""

from collections import Counter, defaultdict

from .census_binding_loop import MISSING, UNSETTLED

PRIORITY_REASONS = ("EVIDENCE_UNBOUND", "NO_SELECTED_MRE")
_RESOLVED_LAYOUT = {"table_structure", "header_inheritance"}


def _strength(attempt):
    """Rank an anchored measurement above a keyword hit in the same field."""
    return (bool(attempt.get("checks") and attempt.get("value_check")),
            bool(_RESOLVED_LAYOUT.intersection(attempt.get("read_method", ()))),
            bool(attempt.get("candidate_value") and attempt.get("unit")),
            bool(attempt.get("scope_text")), bool(attempt.get("page")))


def _unresolved_disposition(mark, attempts):
    located = mark["binding_attempts"]
    refs = [attempts[h] for h in mark["attempts"]]
    if mark.get("selection_blocker"):
        return UNSETTLED, mark["selection_blocker"]
    exact = [row for row in refs if row.get("sha256")]
    if exact and all(row["attempt_result"] == "SOURCE_NOT_ACQUIRED" for row in exact) and not located and not mark.get("government_layer_requery"):
        return "UNRESOLVED_ORIGINAL_MISSING", "SOURCE_NOT_ACQUIRED"
    if found := max((r for r in located if r["blocking_reason"]), key=_strength, default=None):
        return UNSETTLED, found["blocking_reason"]
    proposed = {r.get("candidate_value") for r in located if r.get("entry")}
    return UNSETTLED, "VALUE_CONFLICT" if len(proposed) > 1 else mark["before"]


def settle_missing_originals(states, marks, objects, recovered):
    """Settle only fields whose available evidence cannot replace the needed objects."""
    for key, mark in marks.items():
        if states[key]["state"] != UNSETTLED:
            continue
        status, _ = _unresolved_disposition(mark, objects)
        if status == MISSING:
            found = sorted({objects[ref]["sha256"] for ref in mark["attempts"] if objects[ref].get("sha256")} - recovered)
            if found:
                states[key] = {"state": MISSING, "evidence": {"missing_sha256": found}, "numeric": False, "changed": True}


def explain_processed(rows, marks, attempts):
    """Attach evidence-led dispositions and preserve the fixed input partition."""
    totals = defaultdict(Counter)
    by_project = defaultdict(Counter)
    open_by_project = defaultdict(Counter)
    reasons = Counter()
    for row in rows:
        key = row["project_id"], row["column_id"]
        if key not in marks:
            continue
        mark = marks[key]
        status = row["state"]
        if status == MISSING:
            row["open_blocker"] = "SOURCE_NOT_ACQUIRED"
        if status == UNSETTLED:
            status, cause = _unresolved_disposition(mark, attempts)
            row["open_blocker"] = cause
            reasons[cause] += 1
            if mark["before"] in PRIORITY_REASONS:
                open_by_project[row["project_id"]][cause] += 1
        row["disposition"] = status
        summary = totals[mark["before"]]
        summary.update({"input": 1, status: 1, "numeric_written": int(row.get("numeric", False))})
        by_project[row["project_id"]][status] += 1
    return {"cohorts": dict(totals), "by_project": dict(by_project), "open_blockers": dict(reasons),
            "priority_open_blockers_by_project": dict(open_by_project)}
