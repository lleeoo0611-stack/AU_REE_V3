"""Supply a publication day from a frozen exact official PDF capture."""

import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.census_public_disclosures import dated_frozen_asx_disclosure
from au_ree_v3.contracts.temporal import TemporalEvidence


class FrozenDisclosureTests(unittest.TestCase):
    def setUp(self):
        self.digest, self.receipt = "a" * 64, "b" * 64
        url = "https://announcements.asx.com.au/asxpdf/20250916/pdf/06p94znwqvhxry.pdf"
        self.edition = {"sha256": self.digest, "receipt_sha256": self.receipt, "kind": "pdf", "source_key": "official",
                        "url": url, "final_url": url, "publication_date": None,
                        "acquired_at": "2026-11-28T09:51:12+00:00", "reacquired_at": None}
        cas = SimpleNamespace(read=lambda _: json.dumps({"requested_url": url, "final_url": url}).encode())
        self.survey = SimpleNamespace(cas=cas, document=lambda _: object())
        self.project = SimpleNamespace(name="Example Rare Earth Project")
        self.capture = TemporalEvidence(self.digest, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28",
                                        f"sha256:{self.receipt}", self.receipt)

    def resolve(self, cutoff="2026-12-01"):
        return dated_frozen_asx_disclosure(self.edition, self.project, self.survey, ZoneInfo("Asia/Taipei"), cutoff)

    def test_dated_official_capture_keeps_acquisition_date_and_scoped_witness(self):
        witness = {"page": 1, "quote": "Example Rare Earth Project", "scope": self.project.name}
        with patch("au_ree_v3.census_public_disclosures.validate_edition_proofs", return_value=(self.capture,)), \
                patch("au_ree_v3.census_public_disclosures.discover_named_project_witnesses", return_value=iter([witness])):
            edition = self.resolve()
        self.assertEqual(edition["display_announcement_day"], "2025-09-16")
        self.assertEqual(edition["display_announcement_temporal_decision"]["acquired_at"], self.edition["acquired_at"])
        self.assertEqual(edition["display_announcement_scope"], witness)
        self.assertIsNone(self.edition["publication_date"])

    def test_ignores_unscoped_invalid_edition_or_publication_after_cutoff(self):
        with patch("au_ree_v3.census_public_disclosures.validate_edition_proofs", return_value=(self.capture,)), \
                patch("au_ree_v3.census_public_disclosures.discover_named_project_witnesses", return_value=iter(())) as scope:
            self.assertIsNone(self.resolve("2025-09-15"))
            self.assertIsNone(self.resolve())
            self.edition["same_url_predecessor_sha256"] = ["c" * 64]
            self.assertIsNone(self.resolve())
            scope.assert_called_once()
