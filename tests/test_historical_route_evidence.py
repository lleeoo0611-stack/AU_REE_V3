"""Check that same-edition public access, historical time and Project scope stay independent."""

from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zoneinfo import ZoneInfo

from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.historical_route_evidence import _geographic_review, _text_review, _verified_editions
from au_ree_v3.sources import ContentStore, validate_capture_proof

CUTOFF = "2026-11-28"
ZONE = ZoneInfo("Asia/Taipei")
URL = "https://reports.example.org/asxpdf/20230808/release.pdf"
PROJECT = "AU-source"
OTHER = "AU-other"
PDF = b"%PDF-1.4\nexact bytes\n"
PROOF_FIELDS = {"schema": "public-response-capture-v1", "status": "PUBLIC_CAPTURED",
                "http_status": 200, "method": "ANONYMOUS_HTTPS_GET",
                "kind": "pdf", "response_mime": "application/pdf",
                "requested_url": URL, "final_url": URL, "bytes": len(PDF), "project_ids": [OTHER]}


def edition(store, time):
    digest = store.put(PDF)
    receipt = store.register_capture({**PROOF_FIELDS, "sha256": digest, "acquired_at": time, "acquired_at_utc": time})
    proof = validate_capture_proof(store, receipt, digest, ZONE)
    decision = evaluate_temporal(source_sha256=digest, cutoff=CUTOFF, observation_role="DOCUMENT",
                                 acquired_at=time, evidence=(proof,))
    return ({
        "sha256": digest, "receipt_sha256": receipt, "edition_id": receipt, "url": URL, "final_url": URL,
        "kind": "pdf", "bytes": len(PDF), "project_ids": [OTHER], "publication_date": None,
        "event_acquired_at": time, "acquired_at": time, "reacquired_at": None,
        "temporal_evidence": [asdict(proof)], "temporal_decision": decision.to_dict(),
    }, proof)


def text_cell(digest):
    previous = evaluate_temporal(source_sha256=digest, cutoff=CUTOFF, observation_role="DOCUMENT").to_dict()
    return {"project_id": PROJECT, "column": "開發商", "candidate_text_evidence": {
        "source_sha256": digest, "anchors": [{"locator": "PDF page 1, line 4"}],
        "temporal_decision": previous,
    }}


class HistoricalRouteEvidenceTests(unittest.TestCase):
    def test_matching_public_capture_proves_edition_but_not_project_scope(self):
        with TemporaryDirectory() as path:
            store = ContentStore(Path(path))
            proof_entry, _ = edition(store, "2026-11-28T15:59:59+00:00")
            digest = proof_entry["sha256"]
            entries = [({"editions": [proof_entry]}, "m" * 64, store)]
            valid, issues = _verified_editions({digest}, entries, CUTOFF, ZONE)
            row = _text_review(text_cell(digest), valid[digest], issues[digest], CUTOFF)
        self.assertEqual(row["checks"]["CUTOFF"]["status"], "PASS")
        self.assertEqual(row["checks"]["CUTOFF"]["reason"], "EXACT_EDITION_PUBLIC_BY_CUTOFF")
        self.assertEqual(row["checks"]["CUTOFF"]["proof_editions"][0]["project_ids"], [OTHER])
        self.assertNotIn("SCOPE", row["checks"])

    def test_url_date_never_backdates_capture_after_local_cutoff(self):
        with TemporaryDirectory() as path:
            store = ContentStore(Path(path))
            proof_entry, _ = edition(store, "2026-11-28T16:00:00+00:00")
            digest = proof_entry["sha256"]
            entries = [({"editions": [proof_entry]}, "m" * 64, store)]
            valid, issues = _verified_editions({digest}, entries, CUTOFF, ZONE)
            cutoff = _text_review(text_cell(digest), valid[digest], issues[digest], CUTOFF)["checks"]["CUTOFF"]
        self.assertEqual(cutoff["status"], "BLOCKED")
        self.assertEqual(cutoff["reason"], "PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING")
        self.assertEqual(cutoff["earliest_proven_public_date"], "2026-11-29")

    def test_tampered_source_or_different_edition_cannot_transfer_proof(self):
        with TemporaryDirectory() as path:
            store = ContentStore(Path(path))
            proof_entry, _ = edition(store, "2026-11-28T15:59:59+00:00")
            digest = proof_entry["sha256"]
            store.path(digest).write_bytes(PDF + b"different bytes")
            entries = [({"editions": [proof_entry]}, "m" * 64, store)]
            valid, issues = _verified_editions({digest, "d" * 64}, entries, CUTOFF, ZONE)
            cutoff = _text_review(text_cell(digest), valid[digest], issues[digest], CUTOFF)["checks"]["CUTOFF"]
        self.assertFalse(valid["d" * 64])
        self.assertEqual(cutoff["status"], "BLOCKED")
        self.assertEqual(cutoff["unverified_editions"][0]["reason"], "UNVERIFIED_SOURCE_EDITION_PROOF")

    def test_alternate_government_snapshot_remains_separate_from_exact_historical_capture(self):
        with TemporaryDirectory() as path:
            store = ContentStore(Path(path))
            original, _ = edition(store, "2026-11-28T16:00:00+00:00")
            before, _ = edition(store, "2026-11-28T15:59:59+00:00")
        now = original["sha256"]
        alternate_sha = "d" * 64
        point = {
            "source_sha256": now, "location_role": "OFFICIAL_DEPOSIT_POINT", "geometry": {"coordinates": [1, 2]},
            "native_id": "1", "native_id_field": "objectid", "capture_crs": "EPSG:4283",
            "feature_effective_date": None, "comparison": "MATCH_AT_HISTORICAL_PRECISION",
            "historical_locator": "GA feature 1",
        }
        capture = {"source_sha256": now, "dataset": "GA", "receipt_sha256": original["receipt_sha256"],
                   "acquired_at": original["acquired_at"], "temporal_decision": original["temporal_decision"]}
        alternate = {
            "dataset": "GA", "location_role": point["location_role"], "geometry": point["geometry"],
            "source_sha256": alternate_sha, "case_id": "same-native-id", "source_url": URL, "receipt_sha256": "f" * 64,
            "native_locator": {"native_id": "1"}, "crs": point["capture_crs"], "project_link": None,
            "feature_effective_date": None, "open_issues": ["FEATURE_SURVEY_OR_APPLICABILITY_DATE_UNBOUND"],
            "document_temporality": {**before["temporal_decision"], "source_sha256": alternate_sha},
        }
        row = _geographic_review({"project_id": PROJECT, "column": "緯度", "candidate_government_point": point},
                                 point, capture, [alternate], ())
        self.assertEqual(row["checks"]["CUTOFF"]["reason"], "PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING")
        self.assertEqual(row["checks"]["SCOPE"]["reason"], "APPROVED_CURRENT_PROJECT_FEATURE_BINDING_MISSING")
        self.assertEqual(row["alternate_official_evidence"][0]["document_cutoff"]["status"], "PASS")
        self.assertTrue(row["alternate_official_evidence"][0]["same_coordinates"])
        self.assertIsNone(row["native_feature"]["feature_effective_date"])
        json.dumps(row, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
