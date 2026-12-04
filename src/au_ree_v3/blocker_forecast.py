"""Build the next-round evidence and method worklist from the current Census."""

from collections import defaultdict


FORECAST_SCHEMA = "census-blocker-forecast-v1"
_FREEZE_CATEGORIES = ("DATA_GAP", "ACCESS_BLOCK")
_BLOCKER_CATEGORIES = _FREEZE_CATEGORIES + ("RULE_LIMIT", "ENGINEERING")


def build_blocker_forecast(ledger, reviews, codes):
    """Count every unfilled row and preserve estimates separately from admissions."""
    by_reason = defaultdict(list)
    for row in ledger["cells"]:
        if row["blocking_reason"]:
            by_reason[row["blocking_reason"]].append(row)
    reviewed = {review["project_id"]: review for review in reviews}
    rows = []
    for code, group in sorted(by_reason.items(), key=lambda item: (-len(item[1]), item[0])):
        projects = {row["project_id"] for row in group}
        cases = [reviewed[key] for key in sorted(projects & reviewed.keys())]
        cases = [case for case in cases if _current_issue(case)["reason"] == code]
        rows.append({"blocking_reason": code, "category": codes[code]["category"], "cells": len(group),
                     "unresolved_cells": sum(row.get("unresolved") is True for row in group),
                     "projects": len(projects), "project_ids": sorted(projects),
                     "decision_questions": _decision_questions(cases, group)})
    return {"schema": FORECAST_SCHEMA, "release_id": ledger["after_release"],
            "blocked_cells": sum(len(group) for group in by_reason.values()), "blocking_reasons": rows}


def census_v1_freeze_ready(forecast):
    """Determine the next-round transition from a complete blocker forecast."""
    if not isinstance(forecast, dict) or forecast.get("schema") != FORECAST_SCHEMA:
        raise ValueError("The Census freeze decision needs a versioned blocker forecast.")
    reasons = forecast.get("blocking_reasons")
    total = forecast.get("blocked_cells")
    if type(total) is not int or total < 0 or not isinstance(reasons, list):
        raise ValueError("The blocker forecast requires the count and breakdown of remaining cells.")
    if not all(_valid_blocker(row) for row in reasons) or sum(row["cells"] for row in reasons) != total:
        raise ValueError("The blocker forecast categories must account for every remaining cell.")
    if len({row["blocking_reason"] for row in reasons}) != len(reasons):
        raise ValueError("The blocker forecast repeats a reason category breakdown.")
    return all(row["category"] in _FREEZE_CATEGORIES and not row.get("unresolved_cells", 0) for row in reasons)


def _valid_blocker(row):
    return (isinstance(row, dict) and row.get("category") in _BLOCKER_CATEGORIES
            and isinstance(row.get("blocking_reason"), str) and bool(row["blocking_reason"].strip())
            and type(row.get("cells")) is int and row["cells"] > 0
            and type(row.get("unresolved_cells", 0)) is int and 0 <= row.get("unresolved_cells", 0) <= row["cells"])


def _current_issue(review):
    return review.get("remaining") or review["first"]


def _decision_questions(cases, group):
    questions = defaultdict(list)
    counts = defaultdict(int)
    for row in group:
        counts[row["project_id"]] += 1
    for case in cases:
        active = _current_issue(case)
        for issue in (active, case["next"]):
            key = (issue.get("policy_topic"), issue.get("relaxation"))
            if issue.get("category") == "RULE_LIMIT" and all(key) and case not in questions[key]:
                questions[key].append(case)
    result = []
    for (topic, relaxation), affected in sorted(questions.items()):
        examples = _examples(affected)
        upper_bound = sum(min(case["potential_unlock_cells"], counts[case["project_id"]]) for case in affected)
        result.append({"policy_topic": topic, "examples": examples, "example_count": len(examples),
                       "cells": sum(counts[case["project_id"]] for case in affected), "options": [
                           {"option": "MAINTAIN", "description": "維持現行已核准的證據與用途規則。",
                            "estimated_additional_cells": 0},
                           {"option": "RELAX", "description": relaxation, "potential_cell_ceiling": upper_bound,
                            "estimated_additional_cells": [0, upper_bound],
                            "estimate_basis": "現行逐案診斷的受影響格上限。其他關卡須另行驗證。"},
                       ]})
    return result


def _examples(cases):
    one_per_case = [case["witnesses"][0] for case in cases if case["witnesses"]]
    witnesses = [*one_per_case, *(w for case in cases for w in case["witnesses"][1:])]
    unique = {}
    for row in witnesses:
        key = (row["source_sha256"], row["physical_page"], row["quote"])
        unique[key] = {"source_sha256": key[0], "physical_page": key[1], "quote": key[2]}
    return list(unique.values())[:3]
