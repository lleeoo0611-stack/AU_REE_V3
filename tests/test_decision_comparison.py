"""Round 84A comparison presentation keeps the archived current panels."""

import copy
import unittest

from au_ree_v3.decision_comparison import check_comparison_annex, consolidate_decision_comparison, json_numeric_values
from au_ree_v3.fresh_decision import POLICY_V4, load_policy, r1_policy_comparison
from au_ree_v3.observations import digest


class DecisionComparisonTests(unittest.TestCase):
    def test_current_panels_and_all_original_exclusion_numbers_are_exact(self):
        policy = load_policy(POLICY_V4)
        rows = {}
        for index in range(2):
            cells = {code: {"state": "UNKNOWN", "reason": "FIXTURE_MISSING"} for code in policy["criteria"]}
            cells["R1"] = {"state": "COMPARABLE", "utility": (index + 1) / 3, "scientific_context": {
                "research_flags": ["CUTOFF_TREO_EXCL_CE"] if index == 0 else [],
            }}
            cells["S1"] = {"state": "COMPARABLE", "utility": (2 - index) / 3}
            rows[f"project-{index}"] = cells
        archived = r1_policy_comparison(rows, policy)
        current = {name: {key: item for key, item in panel.items() if key != "eligible_projects"}
                   for name, panel in archived["all_eligible"]["panels"].items()}
        payload = consolidate_decision_comparison(
            {"policy": policy, "criteria_by_project": rows}, {"r1_policy_comparison": archived, "panels": current},
        )
        self.assertEqual(payload["current_panel_sha256"], digest(current))
        self.assertEqual(payload["modes"]["all_eligible"], archived["all_eligible"])
        strict = payload["modes"]["strict"]["panels"]["issuer_resource_composition"]
        self.assertEqual((strict["eligible_projects"], strict["point_rankings"], strict["leave_one_out"]),
                         (["project-1"], {}, {}))
        annex = payload["annex"]
        check_comparison_annex(annex, policy)
        for key in archived.keys() - {"all_eligible"}:
            column = next(index for index, entry in enumerate(annex["columns"]) if entry["id"] == key)
            observed = {row["metric"]: row["values"][column] for row in annex["rows"] if row["values"][column] is not None}
            expected = dict(json_numeric_values(archived[key]))
            self.assertEqual({pointer: observed[pointer] for pointer in expected}, expected)

        tampered = copy.deepcopy(annex)
        row = next(item for item in tampered["rows"] if "/score" in item["metric"])
        row["values"][0] = "1.0000"
        with self.assertRaises(ValueError):
            check_comparison_annex(tampered, policy)

    def test_reliance_only_on_archived_publication_is_excluded(self):
        policy = load_policy(POLICY_V4)
        cells = {code: {"state": "UNKNOWN", "reason": "FIXTURE_MISSING"} for code in policy["criteria"]}
        cells["R1"] = {"state": "COMPARABLE", "utility": 1.0, "scientific_context": {},
                       "lineage": [{"temporal_decision": {"relies_on_archived_publication": True}}]}
        results = r1_policy_comparison({"project": cells}, policy)
        current = {name: {key: item for key, item in panel.items() if key != "eligible_projects"}
                   for name, panel in results["all_eligible"]["panels"].items()}
        presentation = consolidate_decision_comparison(
            {"policy": policy, "criteria_by_project": {"project": cells}}, {"r1_policy_comparison": results, "panels": current},
        )
        self.assertEqual(presentation["modes"]["strict"]["excluded_criteria"],
                         {"project": {"R1": ["V2_ARCHIVED_PRECUTOFF_CAPTURE"]}})
        self.assertEqual(presentation["modes"]["all_eligible"]["r1_comparable_projects"], ["project"])
