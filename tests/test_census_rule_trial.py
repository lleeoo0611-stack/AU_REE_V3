from hashlib import sha256
import json
from pathlib import Path
import unittest

from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_rule_trial import (
    SCENARIOS, baseline_reference, check_native_resource_triplet, choices_by_scenario, scenario_summary, validate_stacks,
)
from au_ree_v3.census_rule_trial_run import _picture_evidence, _set_baseline_result
from au_ree_v3.researcher_resource_rules import CUTOFF, DATES, LABEL, SCOPE


def _metadata(value):
    return entry(value, "AS_REPORTED_RESOURCE", {"metadata": {}, "page": 3, "sha256": "a" * 64})


def _input(item, rules=(), failed=""):
    return {"entry": item, "required": list(rules), "passed": {rule: {} for rule in rules}, "blocking_reason": failed}


class CensusRuleTrialTests(unittest.TestCase):
    def test_ablations_use_same_choices_and_baseline(self):
        cells = {
            ("p", "mre_cutoff"): [_input(_metadata("500 ppm"), [CUTOFF])],
            ("p", "mre_date"): [_input(_metadata("NOT_DISCLOSED"), [DATES, SCOPE])],
            ("p", "mre_status"): [_input(_metadata("MRE"))],
            ("q", "mre_scope"): [_input(_metadata("Unverified"), (), "PROJECT_SCOPE_UNBOUND")],
        }
        result = choices_by_scenario(cells)
        self.assertEqual(set(result), set(SCENARIOS))
        self.assertEqual(set(result["B0"]), {("p", "mre_status")})
        self.assertEqual(result["B0"], baseline_reference(cells))
        summary = scenario_summary(result)
        self.assertEqual(summary["A_minus_B0"], 2)
        self.assertEqual(summary["independent"][CUTOFF]["difference_A_minus_disabled"], 1)
        self.assertEqual(summary["independent"][DATES]["difference_A_minus_disabled"], 1)
        self.assertEqual(summary["overlaps"], [{"rules": [SCOPE, DATES], "cells": 1}])

    def test_a_rule_cannot_pass_the_common_scientific_gates(self):
        blocked = _input(_metadata("NOT_DISCLOSED"), [DATES], "PUBLICATION_DATE_UNBOUND")
        result = choices_by_scenario({("p", "mre_date"): [blocked]})
        self.assertTrue(all(not decision for decision in result.values()))

    def test_triplet_uses_original_interval_and_declared_basis(self):
        def measure(token, unit, basis):
            return {"proof": {"locator": "PDF page 15"}, "fields": {
                "raw_value": token, "raw_unit": unit, "native_precision": [], "statement_id": "same",
                "material": "WHOLE_ORE", "category": "INDICATED_ONLY", "scope": "same", "basis": basis,
            }}
        fields = {"mi_ore_mt": measure("10.0", "Mt", "ORE"),
                  "mi_treo_grade": measure("0.100", "%", "TREO"),
                  "mi_treo_kt": measure("10.0", "kt", "TREO")}
        row = {"statement_id": "same", "category": "INDICATED_ONLY", "scope": "same", "measurements": fields}
        self.assertEqual(check_native_resource_triplet(row, "mi_treo_kt")["status"], "PASS")
        fields["mi_treo_kt"]["fields"]["raw_value"] = "8.8"
        self.assertEqual(check_native_resource_triplet(row, "mi_treo_kt")["status"], "FAIL")
        fields.pop("mi_treo_kt")
        self.assertEqual(check_native_resource_triplet(row, "mi_treo_kt")["status"], "BLOCKED")

    def test_distinct_table_rows_cannot_fill_one_triplet(self):
        a, b = _metadata("1"), _metadata("2")
        a["statement_id"], b["statement_id"] = "same-cutoff-row-a", "same-cutoff-row-b"
        result = {"A": {("p", "mi_ore_mt"): (a,), ("p", "mi_treo_grade"): (b,)}}
        validate_stacks(result)
        self.assertEqual(result["A"], {})

    def test_wudinna_original_control_from_frozen_cas_rebinding_receipt(self):
        import gzip

        root = Path(__file__).resolve().parents[1]
        payload = (root / "docs/research/census_researcher_rebinding_r318.json.gz").read_bytes()
        summary = json.loads((root / "docs/research/round_summary_r318.json").read_bytes())
        recorded = summary["verification"]["dual_cold_replays"]["artifacts"]["researcher_rebinding.json.gz"]
        self.assertEqual(sha256(payload).hexdigest(), recorded)
        original = json.loads(gzip.decompress(payload))
        case = next(p for p in original["projects"] if "Wudinna" in p["name"])
        image = [_picture_evidence(a) for row in case["cells"] for a in row["attempts"]
                 if a.get("passed", {}).get(LABEL, {}).get("value_check")]
        self.assertGreaterEqual(len(image), 3)
        self.assertTrue(all(a["page"] == 15 and a["value_check"]["status"] == "PASS" for a in image))
        self.assertTrue(all(len(a["value_check"]["inputs"]) == 3 and "ocr" in a["read_method"] for a in image))

    def test_empty_locators_do_not_relabel_a_data_gap_as_checked(self):
        self.assertEqual(_set_baseline_result("EVIDENCE_UNBOUND", [{"attempt_result": "NOT_IN_SOURCE"}], ()),
                         "EVIDENCE_UNBOUND")


if __name__ == "__main__":
    unittest.main()
