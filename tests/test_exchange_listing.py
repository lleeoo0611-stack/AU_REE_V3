"""Exchange snapshot native clocks and issuer identity are independent evidence."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zoneinfo import ZoneInfo

from au_ree_v3.contracts import ContractViolation, canonical_json
from au_ree_v3.exchange_listing import ASX_DIRECTORY, asx_directory_date, load_asx_directory
from au_ree_v3.sources import CAPTURE_SCHEMA, ContentStore


class ASXDirectoryTests(TestCase):
    def test_native_edition_can_cross_one_timezone_midnight(self):
        native = asx_directory_date("ASX listed companies as at Tue Dec 01 00:24:39 AEDT 2026")
        self.assertEqual(native.isoformat(), "2026-12-01T00:24:39+11:00")
        self.assertEqual(native.astimezone(ZoneInfo("Asia/Taipei")).date(), date(2026, 11, 30))
        for false in ("Mon Dec 01 00:24:39 AEDT 2026", "Tue Dec 01 00:24:39 AEST 2026"):
            with self.assertRaises(ContractViolation):
                asx_directory_date(f"ASX listed companies as at {false}")

    def test_exact_company_identity_and_cutoff_eligibility(self):
        raw = (
            'ASX listed companies as at Tue Dec 01 00:24:39 AEDT 2026\n\n'
            'Company name,ASX code,GICS industry group\n'
            '"TEST EXPLORATION LIMITED","TST","Materials"\n'
        ).encode()
        clock = "2026-11-30T13:49:14+00:00"
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ContentStore(root)
            source = store.put(raw)
            receipt = store.put(canonical_json({
                "schema": CAPTURE_SCHEMA, "status": "PUBLIC_CAPTURED", "http_status": 200,
                "method": "ANONYMOUS_HTTPS_GET", "requested_url": ASX_DIRECTORY, "final_url": ASX_DIRECTORY,
                "sha256": source, "bytes": len(raw), "kind": "csv", "response_mime": "text/csv",
                "acquired_at": clock, "acquired_at_utc": clock,
            }).encode())
            path = root / "holders.json"
            path.write_text(canonical_json({"exchange_directory": {
                "edition_date": "2026-11-30", "source_sha256": source, "receipt_sha256": receipt,
            }}))
            timezone = ZoneInfo("Asia/Taipei")
            current = load_asx_directory(path, SimpleNamespace(research_cutoff=date(2026, 11, 30), timezone=timezone), store)
            proof = current.find("TST", "Test Exploration Ltd")
            self.assertEqual(proof["quote"], '"TEST EXPLORATION LIMITED","TST","Materials"')
            self.assertEqual(proof["csv_row"], 4)
            self.assertIsNone(current.find("TST", "Test Exploration Pty Ltd"))
            self.assertEqual(current.status("OLD"), "EXACT_CUTOFF_DIRECTORY_HAS_NO_CODE_DELISTING_NEEDS_AFFIRMATIVE_EVIDENCE")
            previous = load_asx_directory(path, SimpleNamespace(research_cutoff=date(2026, 11, 28), timezone=timezone), store)
            self.assertIsNone(previous.find("TST", "Test Exploration Ltd"))
            self.assertEqual(previous.status("TST"), "EXACT_EXCHANGE_DIRECTORY_AFTER_RESEARCH_CUTOFF")
