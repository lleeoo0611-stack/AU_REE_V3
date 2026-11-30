"""Check cutoff replay and value-only comparisons for the fixed Census audit."""

from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from tools.audit_rolling_census import (
    ORDER_ONLY, change_reason, checked_typed_decision, json_bytes, pinned_inputs, recheck, reported_value_member,
)


PROFILE = SimpleNamespace(research_cutoff=date(2026, 2, 18), issuer_announcement_window_months=12)
NEW_PROFILE = SimpleNamespace(research_cutoff=date(2026, 2, 20), issuer_announcement_window_months=36)
SOURCE = "7" * 64
REFERENCE = "1" * 64
PROOF = TemporalEvidence(SOURCE, "PUBLISHER_EDITION_RECORD", "2026-02-19", "https://example.com/report", REFERENCE)
VALUE = {"website_value": "3", "value": "3", "source_sha256": SOURCE, "value_origin": "SOURCE_EVIDENCE",
         "rules_sha256": "unchanged", "reason": "EXACT", "temporal_decision_id": "prior"}


class RollingCensusAuditTest(unittest.TestCase):
    def test_replay_changes_time_qualification_and_holds_precision(self):
        newer = evaluate_temporal(source_sha256=SOURCE, cutoff="2026-02-20",
                                  publication_date="2026-02-19", observation_role="DOCUMENT", evidence=(PROOF,))
        prior = recheck(newer.to_dict(), "2026-02-18", (PROOF,))
        self.assertEqual((newer.status, prior["status"]), ("ELIGIBLE", "INELIGIBLE"))
        self.assertEqual(prior["reason"], "PUBLICATION_AFTER_CUTOFF")
        stored = json.loads(json_bytes(newer.to_dict()))
        checked_typed_decision(stored, {PROOF.evidence_id: PROOF}, "2026-02-20", "RESOURCE_ADMISSION")
        with self.assertRaisesRegex(ValueError, "differs"):
            checked_typed_decision({**stored, "status": "CONFLICT"}, {PROOF.evidence_id: PROOF},
                                   "2026-02-20", "RESOURCE_ADMISSION")

    def test_cutoff_only_is_not_a_value_change_but_window_promotion_is(self):
        updated = {**VALUE, "temporal_decision_id": "new"}
        self.assertIsNone(change_reason(VALUE, updated, (), PROFILE, PROFILE, {}))
        updated["value"] = "4"
        updated["website_value"] = "4"
        announcement = {"verified_announcement": {"public_on": "2024-12-15"}, "source_sha256": SOURCE}
        self.assertEqual(change_reason(VALUE, updated, (), PROFILE, NEW_PROFILE, announcement), "ISSUER_WINDOW_EXPANDED")

    def test_display_order_with_same_raw_facts_is_not_a_scientific_value_change(self):
        old_fact = {"value": "NdPr", "source_sha256": SOURCE, "context": {"temporal_decision_id": "before"}}
        new_fact = {**old_fact, "context": {"temporal_decision_id": "after"}}
        self.assertEqual(reported_value_member(old_fact), reported_value_member(new_fact))
        projection = {**VALUE, "value": "", "website_reported_members": ["same-a", "same-b"]}
        before = {**projection, "website_value": "NdPr | TREO"}
        after = {**projection, "website_value": "TREO | NdPr"}
        self.assertEqual(change_reason(before, after, (), PROFILE, NEW_PROFILE, {}), ORDER_ONLY)
        altered = {**after, "website_reported_members": ["same-a", "different-b"]}
        self.assertEqual(change_reason(before, altered, (), PROFILE, NEW_PROFILE, {}), "UNEXPLAINED_VALUE_CHANGE")

    def test_frozen_holdout_and_work_keys_remain_pinned(self):
        history = Path(__file__).resolve().parents[1] / "docs/research"
        _, cohort, dispositions, holdout = pinned_inputs(history)
        self.assertEqual((len(cohort), len(dispositions), len(holdout)), (1180, 1180, 475))
