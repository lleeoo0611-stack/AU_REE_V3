"""Build the next-round evidence and method worklist from the current Census."""

from collections import defaultdict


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
                     "projects": len(projects), "project_ids": sorted(projects),
                     "decision_questions": _decision_questions(cases, group)})
    return {"schema": "census-blocker-forecast-v1", "release_id": ledger["after_release"],
            "blocked_cells": sum(len(group) for group in by_reason.values()), "blocking_reasons": rows}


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
