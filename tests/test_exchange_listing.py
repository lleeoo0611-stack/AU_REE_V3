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

    def test_approved_content_pin_uses_frozen_ledger_without_forging_capture(self):
        from hashlib import sha256
        from au_ree_v3.exchange_listing import APPROVED_CONTENT_PROOF, directory_reference_matches
        from au_ree_v3.project_holders import project_holder_source_shas
        from au_ree_v3.study_freeze import seal_acquisition

        raw = (b"ASX listed companies as at Tue Dec 01 00:24:39 AEDT 2026\n\n"
               b"Company name,ASX code,GICS industry group\n"
               b'"TEST EXPLORATION LIMITED","TST","Materials"\n')
        timezone = ZoneInfo("Asia/Taipei")
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ContentStore(root)
            source = store.put(raw)
            lost = "a" * 64
            clock = "2026-11-30T13:49:14+00:00"
            ledger = root / "ledger.json"
            record = {"label": "ASX_LISTED_COMPANIES", "sha256": source, "receipt_sha256": lost,
                      "url": ASX_DIRECTORY, "kind": "csv", "status": "PUBLIC_CAPTURED", "http_status": 200,
                      "started_at": clock, "completed_at": clock, "bytes": len(raw)}
            ledger.write_text(canonical_json(seal_acquisition([record], timezone=timezone, sealed_at=clock)))
            pins = {"edition_date": "2026-11-30", "source_sha256": source, "lost_receipt_sha256": lost,
                    "evidence_mode": APPROVED_CONTENT_PROOF, "acquisition_ledger_sha256": sha256(ledger.read_bytes()).hexdigest()}
            path = root / "holders.json"
            path.write_text(canonical_json({"exchange_directory": pins}))
            settings = SimpleNamespace(research_cutoff=date(2026, 11, 30), timezone=timezone,
                                       acquisition_freeze_path=ledger)
            directory = load_asx_directory(path, settings, store)
            self.assertTrue(directory_reference_matches(directory.edition))
            self.assertEqual(project_holder_source_shas(path), {source})
            self.assertEqual(directory.edition["lost_receipt_sha256"], lost)
            self.assertIsNone(directory.edition["source_capture_sha256"])
            self.assertIsNotNone(directory.find("TST", "Test Exploration Limited"))
            with self.assertRaises(FileNotFoundError) as raised:
                store.path(source).unlink()
                load_asx_directory(path, settings, store)
            self.assertIn(source, str(raised.exception))

    def test_v17_historical_profile_requires_the_csv_instead_of_the_lost_receipt(self):
        from au_ree_v3.project_holders import project_holder_source_shas
        from au_ree_v3.registry import load_profile

        profiles = Path(__file__).resolve().parents[1] / "config" / "research_profiles"
        profile = load_profile(profiles / "au_ree_census_evidence_fill_v17.json")
        holders = profiles / "project_holders_v5.json"
        raw = "6ccc704a4923a69e3791c6c55ce34ca023d383ce309bd01ff77248fd942e9be1"
        lost = "03a60bc45d96ebc2aff8d4eb103ec1ac4082b1d6ef65d1740838909d5aa17384"
        self.assertEqual(profile.project_holders_path, holders)
        self.assertIn(raw, project_holder_source_shas(holders))
        self.assertNotIn(lost, project_holder_source_shas(holders))
        with TemporaryDirectory() as temporary, self.assertRaises(FileNotFoundError) as raised:
            load_asx_directory(holders, profile, ContentStore(Path(temporary)))
        self.assertIn(raw, str(raised.exception))
