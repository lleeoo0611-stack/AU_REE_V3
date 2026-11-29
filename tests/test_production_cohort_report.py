"""Exercise the pinned production denominators and independent conflict accounting."""

import json
from pathlib import Path
import unittest

from tools.audit_production_cohort import WOLVERINE_KEY, _keyed, _lane_keys, _row


RESEARCH = Path(__file__).resolve().parents[1] / "docs" / "research"


def _fixture(name):
    return json.loads((RESEARCH / name).read_bytes())


class ProductionCohortReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.production = _fixture("census_method_decisions_production_receipt_v1.json")

    def test_three_exact_lanes_cover_distinct_members_of_the_frozen_replay(self):
        issuer = _fixture("census_issuer_current_verification_v1.json")
        jorc = _fixture("census_r1_method_original_audit_v1.json")
        lanes, incumbents = _lane_keys(self.production, issuer, jorc)
        self.assertEqual({name: len(keys) for name, keys in lanes.items()}, {"issuer": 122, "jorc": 32, "milestone": 31})
        core = set.union(*lanes.values())
        self.assertEqual(len(core), 185)
        self.assertEqual(len(incumbents), 1)
        self.assertTrue(core.isdisjoint(incumbents))
        self.assertTrue(core | incumbents | {WOLVERINE_KEY} <= _keyed(self.production["rows"]).keys())
        issuer["current_issuer_targets"].pop()
        with self.assertRaisesRegex(ValueError, "denominators changed"):
            _lane_keys(self.production, issuer, jorc)

    def test_independent_conflict_does_not_rewrite_the_executed_route(self):
        previous = _keyed(self.production["rows"])[WOLVERINE_KEY]
        current = {**previous["after"], "checked_projection": previous["projection"], "routes": []}
        result = _row(WOLVERINE_KEY, previous, current, {}, conflict=True)
        self.assertEqual(result["raw_terminal"], {"before": "NOT_RUN", "after": "NOT_RUN"})
        self.assertEqual(result["terminal_with_independent_conflict"], {"before": "BLOCKED", "after": "BLOCKED"})
        result = _row(WOLVERINE_KEY, previous, current, {}, conflict=False)
        self.assertEqual(result["terminal_with_independent_conflict"], {"before": "BLOCKED", "after": "NOT_RUN"})


if __name__ == "__main__":
    unittest.main()
