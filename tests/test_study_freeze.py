"""Exercise acquisition phase closure at the research timezone boundary."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zoneinfo import ZoneInfo

from au_ree_v3.contracts import ContractViolation, canonical_json
from au_ree_v3.study_freeze import read_acquisition_freeze, require_acquisition_open, seal_acquisition, verify_acquisition_closure


class StudyAcquisitionFreezeTests(TestCase):
    def test_last_request_freezes_the_research_timezone_even_when_capture_fails(self):
        requests = [
            {"url": "https://example.com/older", "started_at": "2025-07-04T15:58:00+00:00",
             "completed_at": "2025-07-04T15:59:00+00:00", "status": "PUBLIC_CAPTURED"},
            {"url": "https://example.com/later", "started_at": "2025-07-04T16:00:00+00:00",
             "completed_at": "2025-07-04T16:01:00+00:00", "status": "HTTP_404"},
        ]
        zone = ZoneInfo("Asia/Taipei")
        with TemporaryDirectory() as root:
            path = Path(root) / "freeze.json"
            receipt = seal_acquisition(requests, timezone=zone, sealed_at="2025-07-04T16:01:30+00:00")
            path.write_text(canonical_json(receipt))
            profile = SimpleNamespace(acquisition_freeze_path=path, timezone=zone, research_cutoff=date(2025, 7, 5))
            freeze = read_acquisition_freeze(profile)
            self.assertEqual(freeze["cutoff"], "2025-07-05")
            with self.assertRaisesRegex(ValueError, "sealed"):
                require_acquisition_open(profile)
            manifest = {"acquisition_freeze_sha256": freeze["sha256"],
                        "events": [{"acquired_at": "2025-07-04T16:01:00+00:00"}]}
            self.assertEqual(verify_acquisition_closure(profile, manifest), freeze["sha256"])
            manifest["events"][0]["acquired_at"] = "2025-07-04T16:01:01+00:00"
            with self.assertRaisesRegex(ContractViolation, "after the frozen"):
                verify_acquisition_closure(profile, manifest)

    def test_rejects_a_fabricated_cutoff_in_a_pinned_ledger(self):
        zone = ZoneInfo("Asia/Taipei")
        when = "2025-07-04T16:01:00+00:00"
        with TemporaryDirectory() as root:
            path = Path(root) / "freeze.json"
            receipt = seal_acquisition([{"url": "https://example.com/", "started_at": when, "completed_at": when}],
                                       timezone=zone, sealed_at=when)
            receipt["cutoff"] = "2025-07-06"
            path.write_text(canonical_json(receipt))
            profile = SimpleNamespace(acquisition_freeze_path=path, timezone=zone, research_cutoff=date(2025, 7, 6))
            with self.assertRaisesRegex(ContractViolation, "disagrees"):
                read_acquisition_freeze(profile)
