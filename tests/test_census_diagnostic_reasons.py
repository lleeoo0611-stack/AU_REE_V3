from unittest import TestCase

from test_mre_diagnostics import fixture


class CensusBlockerForecastTest(TestCase):
    def test_a_nominal_data_gap_does_not_close_an_unresolved_evidence_review(self):
        from au_ree_v3.blocker_forecast import build_blocker_forecast, census_v1_freeze_ready

        cells = [{"project_id": "p", "blocking_reason": "EVIDENCE_UNBOUND", "unresolved": True}]
        codes = {"EVIDENCE_UNBOUND": {"category": "DATA_GAP"}}
        forecast = build_blocker_forecast({"cells": cells, "after_release": "candidate"}, [], codes)
        self.assertEqual(forecast["blocking_reasons"][0]["unresolved_cells"], 1)
        self.assertFalse(census_v1_freeze_ready(forecast))
        cells[0]["unresolved"] = False
        cleared = build_blocker_forecast({"cells": cells, "after_release": "candidate"}, [], codes)
        self.assertTrue(census_v1_freeze_ready(cleared))
        cleared["blocking_reasons"][0]["unresolved_cells"] = 2
        with self.assertRaisesRegex(ValueError, "every remaining cell"):
            census_v1_freeze_ready(cleared)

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

    def test_issuer_history_maps_to_a_registered_gate_not_an_outcome(self):
        from au_ree_v3.census_diagnostic_reasons import add_census_reasons

        after = {"reason": "CURRENT_LISTING_STATUS_NOT_ESTABLISHED", "value": "", "value_state": "UNKNOWN"}
        row = {"project_id": "p", "after": after, "r80_first_open_gate": "ISSUER_LISTING_PURPOSE",
               "reason": "ISSUER_IDENTITY_UNBOUND", "exact_historical_capture_refs": [], "project_capture_refs": []}
        codes = {key: {} for key in (after["reason"], "VALIDATION", "ISSUER_IDENTITY_UNBOUND")}
        value, = add_census_reasons({"cells": [row]}, [], codes, {})["cells"]
        self.assertEqual(value["blocking_gate"], "VALIDATION")
        self.assertEqual(value["blocking_reason"], "ISSUER_IDENTITY_UNBOUND")

    def test_stale_missing_estimate_does_not_explain_a_selected_resource_formula(self):
        from au_ree_v3.census_diagnostic_reasons import add_census_reasons

        after = {"reason": "NO_APPROVED_SELECTION", "value": "", "value_state": "UNKNOWN"}
        row = {"project_id": "p", "after": after, "r80_first_open_gate": "FORMULA_INPUTS",
               "reason": "NO_SELECTED_MRE", "exact_historical_capture_refs": [], "project_capture_refs": []}
        codes = {key: {} for key in (after["reason"], "FORMULA_INPUTS", "NO_SELECTED_MRE", "MISSING_REQUIRED_INPUT")}
        ledger = add_census_reasons({"cells": [row]}, [], codes, {}, selected_resources={"p"})
        self.assertEqual(ledger["cells"][0]["blocking_reason"], "MISSING_REQUIRED_INPUT")
        self.assertEqual(ledger["cells"][0]["final_reason"], "NO_APPROVED_SELECTION")
