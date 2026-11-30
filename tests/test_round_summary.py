"""Verify the archived round-summary contract and its Git-blob gate."""

import json
import unittest

from au_ree_v3.contracts.round_summary import R83_SUMMARY, round_summary_violations, validate_round_summary


def round_summary():
    return {
        "schema": "round-summary-v1",
        "cutoff": "2026-11-30",
        "base_commit": "a" * 40,
        "candidate_id": "b" * 64,
        "coverage": {"census_present": 1397, "website_present": 1434, "validated_descriptive": 56,
                     "formal_scientific": 49, "comparable_project_criteria": 8, "complete_r1_s1": 2},
        "worklist_1180": {"PASS": 1140, "BLOCKED": 40, "FAIL": 0, "NOT_RUN": 0,
                          "blocking_reason_counts": {"SOURCE_UNAVAILABLE": 40}},
        "decisions": {"29": {"in_scope": 19, "passed": 4}, "30": {"in_scope": 3, "passed": 1}},
        "listing_status": {"LISTED": 30, "DELISTED": 2, "UNKNOWN": 61},
        "gaps_67": {"A": 1, "B": 43, "C": 3, "D": 0, "E": 13, "F": 0, "RESOLVED": 7, "UNRESOLVED": 0},
        "engineering": {"cycles": 0, "private_references": 0, "max_ast_branch_score": 49,
                        "duplicate_function_groups": 4, "src_python_loc": 49421, "tools_python_loc": 10500,
                        "tests_python_loc": 14221, "receipt_mb": 3.4},
        "gates": {"F0": "PASS", "F1": "PASS", "F2": "PASS", "F3": "PASS", "F4": "PASS", "F5": "BLOCKED"},
        "ci": {"jobs": {"Development governance": "NOT_RUN"}, "commit": None, "runs": []},
        "completion": {"1": {"status": "PASS", "achieved": 1180, "reason": "Every fixed work item was executed."}},
    }


class RoundSummaryTests(unittest.TestCase):
    def test_pending_ci_is_valid_and_observed_results_need_an_exact_run_reference(self):
        summary = round_summary()
        self.assertEqual(validate_round_summary(summary), [])
        summary["ci"]["jobs"]["Development governance"] = "success"
        self.assertTrue(any(error.startswith("ci requires") for error in validate_round_summary(summary)))
        summary["ci"].update(commit="c" * 40, runs=["https://github.com/org/repo/actions/runs/123/job/456"])
        self.assertEqual(validate_round_summary(summary), [])
        summary["ci"]["runs"] = ["https://example.org/copied-markdown"]
        self.assertTrue(any(error.startswith("ci requires") for error in validate_round_summary(summary)))

    def test_fixed_cohorts_are_reconciled_and_boolean_counters_are_rejected(self):
        summary = round_summary()
        summary["worklist_1180"]["NOT_RUN"] = 1
        summary["gaps_67"]["RESOLVED"] = 6
        summary["listing_status"]["DELISTED"] = True
        summary["coverage"]["census_present"] = False
        issues = validate_round_summary(summary)
        self.assertEqual({line.split()[0] for line in issues}, {"worklist_1180", "gaps_67", "listing_status", "coverage"})

    def test_gate_and_completion_conclusions_must_be_explicit(self):
        summary = round_summary()
        del summary["gates"]["F5"]
        summary["completion"]["1"].update(achieved=None, reason="")
        summary["decisions"]["29"]["passed"] = 20
        summary["cutoff"] = "2026-11-31"
        self.assertEqual({line.split()[0] for line in validate_round_summary(summary)},
                         {"cutoff", "completion", "decisions", "gates"})

    def test_each_forecast_requires_its_matching_summary(self):
        forecast = "docs/research/blocker_forecast_r84.json"
        summary = "docs/research/round_summary_r84.json"
        existing = {R83_SUMMARY: json.dumps(round_summary()).encode()}
        candidate = {**existing, forecast: b"{}"}
        self.assertIn(summary, round_summary_violations(existing, candidate))
        candidate[summary] = b"{}"
        self.assertIn(summary, round_summary_violations({**existing, summary: b"{}"}, candidate))
        candidate[summary] = existing[R83_SUMMARY]
        self.assertEqual(round_summary_violations(existing, candidate), {})
        self.assertIn(summary, round_summary_violations(candidate, {**existing, forecast: b"{}"}))

    def test_governance_adoption_requires_round_summary_and_rejects_duplicate_json(self):
        adoption = {"docs/development/au_ree_development_governance_v3.3.txt": b"adopted"}
        self.assertIn(R83_SUMMARY, round_summary_violations({}, adoption))
        adoption[R83_SUMMARY] = json.dumps(round_summary()).encode()
        self.assertEqual(round_summary_violations({}, adoption), {})
        current = {**adoption, "docs/research/round_summary_r84.json": b'{"schema":0,"schema":1}'}
        result = round_summary_violations(adoption, current)
        self.assertIn("duplicate keys", result["docs/research/round_summary_r84.json"][0])
