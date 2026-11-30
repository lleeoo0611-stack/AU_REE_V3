from unittest import TestCase

from test_mre_diagnostics import fixture


class CensusBlockerForecastTest(TestCase):
    def test_projection_and_actual_blocker_are_independent(self):
        from au_ree_v3.blocker_forecast import build_blocker_forecast
        from au_ree_v3.census_diagnostic_reasons import add_census_reasons, blocker_counts

        review, baseline, _ = fixture()
        review["first"].update(policy_topic="Different thresholds", relaxation="Separate threshold alternatives.")
        raw = {**baseline["cells"][0], "after": {"reason": "NO_SELECTED_MRE", "value": "", "value_state": "UNKNOWN"}}
        catalog = {"NO_SELECTED_MRE": {}, "RESOURCE_CUTOFF": {}, "CUTOFF_CONFLICT": {"category": "RULE_LIMIT"}}
        ledger = add_census_reasons({"after_release": "candidate", "cells": [raw]}, [review], catalog, {})
        self.assertEqual(ledger["cells"][0]["final_reason"], "NO_SELECTED_MRE")
        self.assertEqual(ledger["cells"][0]["blocking_gate"], "RESOURCE_CUTOFF")
        self.assertEqual(blocker_counts(ledger["cells"]), {"CUTOFF_CONFLICT": 1})
        forecast = build_blocker_forecast(ledger, [review], catalog)
        options = forecast["blocking_reasons"][0]["decision_questions"][0]["options"]
        self.assertEqual(options[0]["estimated_additional_cells"], 0)
        self.assertEqual(options[1]["estimated_additional_cells"], [0, 1])
