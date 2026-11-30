"""Evidence boundaries and frozen-cohort checks for issuer gap classification."""

import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.issuer_gap_classification import classify_issuer_gaps
from au_ree_v3.sources import ContentStore, IntegrityError


DOCS = Path(__file__).resolve().parents[1] / "docs/research"
BASELINE = "4deb8bd7ce2e6ffa46eabeffc07b07b83d758d90325d3f252b447625f70354ad"
PACK = "780ad46df0da573c07f211c109a183eb868cfa13656edc5d8073d133800a0cd2"
APPLICABILITY = "fa9e54d914f405f64a5cc52aad79ab1dbc0d7312f2c4b9811bd93da96644c498"
CLASSIFICATION = "issuer_gap_classification_v1.csv"
RECEIPT = "issuer_gap_classification_receipt_v1.json"


def _frozen_args(directory, *stores):
    return {
        "issuer_pack": DOCS / "issuer_current_pack_v1.json",
        "applicability_receipt": DOCS / "census_applicability_receipt_v3.json",
        "release_manifest": DOCS / "census_original_reread_release_manifest_v1.json",
        "out": directory, "pack_sha256": PACK, "applicability_sha256": APPLICABILITY,
        "release_id": BASELINE, "stores": stores,
    }


def _rows(path):
    return list(csv.DictReader(StringIO(path.read_text(encoding="utf-8"), newline="")))


class IssuerGapClassificationTests(unittest.TestCase):
    def test_frozen_project_cohort_replays_without_archived_bytes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            left = classify_issuer_gaps(**_frozen_args(root / "a"))
            right = classify_issuer_gaps(**_frozen_args(root / "b"))
            self.assertEqual(left, right)
            self.assertEqual((root / "a" / CLASSIFICATION).read_bytes(), (root / "b" / CLASSIFICATION).read_bytes())
            self.assertEqual((root / "a" / RECEIPT).read_bytes(), (root / "b" / RECEIPT).read_bytes())
            self.assertEqual((left["scope_projects"], left["classified_projects"]), (93, 67))
            self.assertEqual(left["index_records"], 174)
            self.assertEqual(left["index_coverage_counts"], {
                "COVERAGE_NOT_ATTESTED_FOR_ABSENCE": 58, "NO_INDEX_RECORD": 9,
            })
            self.assertEqual(left["decision16_baseline_status_counts"], {"UNKNOWN": 63, "RETAINED_RESOURCE": 4})
            self.assertEqual(left["census_cell_evidence_readback"], "UNAVAILABLE")
            self.assertEqual(left["verified_issuer_projects"], 0)
            self.assertEqual(left["new_research_acquisitions"], 0)

    def test_archived_body_checks_distinguish_mentions_from_service_errors(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pack = json.loads((DOCS / "issuer_current_pack_v1.json").read_bytes())
            project = next(row for row in pack["projects"] if row["project_name"].startswith("Goschen — Area 1"))
            original = project["baseline_originals"][0]
            source = ContentStore(root / "cas").path(original["sha256"])
            source.parent.mkdir(parents=True)
            source.write_bytes(b"Different bytes with the stored source filename")
            classify_issuer_gaps(**_frozen_args(root / "out", root / "cas"))
            rows = _rows(root / "out" / CLASSIFICATION)
            goschen = next(row for row in rows if row["project_id"] == project["project_id"])
            mentions = json.loads(goschen["original_evidence"])
            self.assertIn("READ_FAILED", {row["archive_status"] for row in mentions})
            self.assertEqual(goschen["scope_gap"], "MENTION_WITHOUT_EXACT_SCOPE")
            self.assertNotEqual(goschen["primary_gap"], "SOURCE_SCOPE_NOT_ATTESTED")
            server_gap = next(row for row in rows if row["primary_gap"] == "SOURCE_SERVICE_UNAVAILABLE")
            self.assertEqual(json.loads(server_gap["acquisition_results"]), {"HTTP_503": 1})
            self.assertEqual(server_gap["listing_status"], "NO_GOVERNED_LISTING_STATUS")
            self.assertEqual(server_gap["decision16_status_from_baseline"], "UNKNOWN")

    def test_changed_receipt_fails_before_export(self):
        with TemporaryDirectory() as directory:
            out = Path(directory) / "out"
            with self.assertRaisesRegex(IntegrityError, "Frozen issuer gap input SHA-256 mismatch"):
                classify_issuer_gaps(**{**_frozen_args(out), "pack_sha256": "0" * 64})
            self.assertFalse(out.exists())

    def test_scientific_release_artifacts_bind_the_checked_in_classification(self):
        pack = json.loads((DOCS / "issuer_current_pack_v1.json").read_bytes())
        projects = {row["project_id"] for row in pack["projects"] if row["status"] == "NO_ELIGIBLE_NAMED_ORIGINAL"}
        receipt = json.loads((DOCS / RECEIPT).read_bytes())
        rows = _rows(DOCS / CLASSIFICATION)
        self.assertEqual(len(rows), len(projects))
        self.assertEqual({row["project_id"] for row in rows}, projects)
        self.assertEqual(receipt["classification_sha256"], sha256((DOCS / CLASSIFICATION).read_bytes()).hexdigest())
        self.assertEqual(receipt["baseline_release_id"], BASELINE)
        self.assertTrue(all(row["primary_gap"] and row["decision16_next_evidence"]
                            for row in rows if row["decision16_status_from_baseline"] == "UNKNOWN"))
        self.assertEqual(sorted(row["verified_issuer"] for row in rows if row["verified_issuer"]),
                         ["VHM LIMITED", "iTech Minerals Ltd"])
        self.assertFalse(any(row["verified_holder"] for row in rows))


if __name__ == "__main__":
    unittest.main()


class RollingGapClassificationTests(unittest.TestCase):
    def test_current_no_index_evidence_does_not_prove_c(self):
        from au_ree_v3.issuer_gap_classification import _verified_rolling_gap

        baseline = {"r79_primary_gap": "NO_SCOPED_WITNESS_IN_REVIEWED_ORIGINALS"}
        holder = {"issuer": {"listing_status": "UNKNOWN", "reason": "EXCHANGE_BINDING_MISSING"}}
        record = {"verification": "EXACT_OFFICIAL_INDEX", "url": "https://example.test", "rows": 25,
                  "observed_days": ["2025-01-01"], "requested_record_limit": 200}
        result = _verified_rolling_gap(baseline, holder, {}, [record], "2023-12-01", "2026-11-30")
        self.assertEqual(result[:2], ("UNRESOLVED", "LOW"))
        capped = [{**record, "rows": 200}]
        result = _verified_rolling_gap(baseline, holder, {}, capped, "2023-12-01", "2026-11-30")
        self.assertEqual(result[:2], ("UNRESOLVED", "LOW"))
        holder["issuer"]["reason"] = "EXACT_CUTOFF_DIRECTORY_HAS_NO_CODE_DELISTING_NEEDS_AFFIRMATIVE_EVIDENCE"
        result = _verified_rolling_gap(baseline, holder, {}, capped, "2023-12-01", "2026-11-30")
        self.assertEqual(result[:2], ("C", "HIGH"))
        self.assertEqual(result[4]["uncovered_years"], [2023, 2024, 2025])

    def test_verified_archives_close_the_capped_live_index_gap(self):
        from au_ree_v3.issuer_gap_classification import _native_index_coverage_gap

        record = {"verification": "EXACT_OFFICIAL_INDEX", "url": "https://example.test", "rows": 200,
                  "observed_days": ["2025-01-01"], "requested_record_limit": 200}
        archives = [{"verification": "EXACT_OFFICIAL_ARCHIVE_YEAR", "year": year,
                     "url": f"https://example.test/{year}"} for year in (2023, 2024, 2025)]
        self.assertIsNone(_native_index_coverage_gap([record, *archives], "2023-12-01", "2026-11-30"))

    def test_provisional_route_assigns_a_class_without_claiming_issuer_absence(self):
        from au_ree_v3.issuer_gap_classification import _provisional_gap

        issuer = {"listing_status": "UNKNOWN", "exchange_code_lead": "EXM"}
        holder = {"issuer": issuer}
        basis = {"previous_reason": "NO_SCOPED_WITNESS_IN_REVIEWED_ORIGINALS",
                 "listing_reason": "EXACT_CUTOFF_DIRECTORY_MATCH_NEEDS_PROJECT_ISSUER_LINK"}
        self.assertEqual(_provisional_gap(holder, {}, [], basis)[:3],
                         ("E", "LOW", "PROVISIONAL_PROJECT_ISSUER_SCOPE_UNVERIFIED"))
        issuer.clear()
        issuer["listing_status"] = "UNKNOWN"
        result = _provisional_gap(holder, {}, [], basis)
        self.assertEqual(result[:3], ("B", "LOW", "PROVISIONAL_SCOPED_DISCLOSURE_SEARCH_UNVERIFIED"))
        self.assertEqual(result[-1]["evidence_use"], "FOLLOWUP_HYPOTHESIS_ONLY")
        self.assertEqual(_provisional_gap(holder, {"primary_gap": "SOURCE_SERVICE_UNAVAILABLE"}, [], basis)[:2],
                         ("D", "LOW"))
        holder["registered_holders"] = [{"legal_name": "Specific Title Holder Pty Ltd"}]
        self.assertEqual(_provisional_gap(holder, {}, [], basis)[:2], ("A", "LOW"))
        self.assertEqual(holder["issuer"]["listing_status"], "UNKNOWN")
