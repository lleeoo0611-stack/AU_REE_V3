from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from au_ree_v3.census_legacy_exceptions import SCHEMA, SCOPE, apply_legacy_exceptions
from au_ree_v3.sources import ContentStore


PROJECT = "AU-" + "0" * 20
WEBSITE = "a" * 64
VALUE = "10 Mt"
REASON = "RESOURCE_STATEMENT_UNBOUND"
CUTOFF = "2026-12-01"


class CensusLegacyExceptionTests(TestCase):
    def check_one(self, *, website=WEBSITE, recovered=False, amount=VALUE, present=True):
        with TemporaryDirectory() as tmp:
            store = ContentStore(Path(tmp))
            sha = store.put(b"original") if recovered else "b" * 64
            policy = {"schema": SCHEMA, "approval": {"scope": SCOPE}, "legacy_website_sha256": WEBSITE,
                      "cutoff": CUTOFF, "entries": [{"project_id": PROJECT, "legacy_column": "ore_mt",
                          "legacy_value": VALUE, "reason": REASON, "source_sha256": sha}]}
            rows = [{"view": "WEBSITE", "legacy_id": "ore_mt", "value": amount,
                     "outcome": "NEEDS_VERIFICATION", "reason": REASON}] if present else []
            doc = {"cutoff": CUTOFF, "projects": [{"project_id": PROJECT, "legacy_review": rows}],
                   "legacy_website_replacement": {"values": 1, "readable_routes": 1, "unresolved": 1}}
            apply_legacy_exceptions(doc, [["WEBSITE", PROJECT, "ore_mt", amount, "mre_status",
                                           "NEEDS_VERIFICATION", REASON]], policy, website, store)
            return doc["legacy_website_replacement"], rows

    def test_exact_readable_pending_value_is_approved_at_display_gate(self):
        report, rows = self.check_one()
        self.assertEqual((report["status"], report["unapproved_unresolved"]), ("PASS", 0))
        self.assertEqual(rows[0]["outcome"], "NEEDS_VERIFICATION")
        self.assertEqual(rows[0]["missing_original_exception"]["source_sha256"], "b" * 64)

    def test_changed_source_input_or_value_or_recovered_original_is_not_waived(self):
        for parameters in ({"website": "c" * 64}, {"amount": "11 Mt"}, {"recovered": True}):
            with self.subTest(parameters=parameters):
                report, _ = self.check_one(**parameters)
                self.assertEqual((report["status"], report["unapproved_unresolved"]), ("BLOCKED", 1))

    def test_value_must_still_be_visible(self):
        with self.assertRaisesRegex(ValueError, "not uniquely readable"):
            self.check_one(present=False)
