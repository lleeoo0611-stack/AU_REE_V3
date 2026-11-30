"""Counterfactual combinations preserve independently governed gates."""

from unittest import TestCase

from au_ree_v3.v2_policy_joint_replay import DATE, THRESHOLD, dependent_gate, resource_remaining_gate


class JointPolicyReplayTests(TestCase):
    def test_alternative_estimate_date_only_advances_to_independent_chemistry_gate(self):
        checks = {"same_scope_restatement_trials": [{"status": "ELIGIBLE", "historical_date_upper_bound": "2024-03-31"}],
                  "native_cutoffs": [], "printed_treo_members": []}
        for enabled, reason in (((), "ESTIMATE_DATE_UNBOUND"), ((DATE,), "CHEMICAL_BASIS_UNBOUND")):
            with self.subTest(enabled=enabled):
                result = resource_remaining_gate({}, {}, enabled, "EFFECTIVE_DATE", "ESTIMATE_DATE_UNBOUND", checks)
                self.assertEqual(result["reason"], reason)
                self.assertFalse(result["unlocked"])

    def test_relaxing_tvhm_does_not_admit_different_analyte(self):
        checks = {"native_cutoffs": [{"kind": "GRADE", "amount": "70", "unit": "g/t", "analyte": "Ga2O3"}],
                  "printed_treo_members": []}
        result = resource_remaining_gate({}, {}, {THRESHOLD}, "RESOURCE_CUTOFF", "UNSUPPORTED_CUTOFF_BASIS", checks)
        self.assertEqual(result["status"], "DECISIVE_NO_UNLOCK")
        self.assertFalse(result["unlocked"])

    def test_dependency_never_copies_other_project_or_unqualified_inputs(self):
        rows = {"mine-a:contained_treo_kt": {"upstream_cells": '["ore_mt","treo_grade_pct"]'},
                "mine-a:ore_mt": {"result": "ACCEPT_UNDER_CURRENT_RULES"}}
        tentative = {"mine-b:treo_grade_pct": {"unlocked": True}}
        blocked = dependent_gate("mine-a:contained_treo_kt", rows, tentative)
        self.assertEqual(blocked["status"], "UPSTREAM_REJECTED")
        self.assertEqual(blocked["blocking_inputs"], ["mine-a:treo_grade_pct"])
