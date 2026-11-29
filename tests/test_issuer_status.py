import json
import unittest
from datetime import date
from hashlib import sha256
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.documents import PDFDocument
from au_ree_v3.issuer_publication import PUBLICATION_SCHEMA, file_url, index_url, parse_index, select_latest, verify_publisher_edition
from au_ree_v3.issuer_status import current_claims


SHA = "a" * 64
ZONE = ZoneInfo("Asia/Taipei")


def claim(text):
    doc = PDFDocument(SHA, (text,), "synthetic")
    return current_claims(doc, {"source_key": "issuer-test"}, SimpleNamespace(name="Beacon Project"), "Acacia Metals Ltd", "ACA")


class IssuerStatusTest(unittest.TestCase):
    def test_three_explicit_issuer_operator_or_holder_witnesses_each_yield_typed_fields(self):
        for link, expected in (
            ("The company is the operator of Beacon Project.", "CURRENT_PROJECT_OPERATOR"),
            ("Acacia Metals operates the Beacon Project.", "CURRENT_PROJECT_OPERATOR"),
            ("The company holds 100% of Beacon Project.", "CURRENT_PROJECT_HOLDER"),
        ):
            with self.subTest(link=link):
                rows, reason = claim("Acacia Metals Ltd (ASX: ACA)\n\n" + link)
                self.assertIsNone(reason)
                self.assertEqual(rows["ASX_CODE"].controlled, "ACA")
                self.assertEqual(rows["UNLISTED_COMPANY"].controlled, "ASX_LISTED")
                self.assertEqual(rows["DEVELOPER"].role, expected)

    def test_listing_proof_does_not_imply_the_ticker_or_operator(self):
        rows, reason = claim("Acacia Metals Ltd (ASX: DEF)\n\nOur Beacon Project covers two deposits.")
        self.assertIsNone(reason)
        self.assertEqual(set(rows), {"UNLISTED_COMPANY"})
        self.assertEqual(claim("Acacia Metals Ltd\n\nAurora Metals operates the Beacon Project.")[1], "SUBJECT_AMBIGUOUS")

    def test_future_transfer_and_unbound_corporate_notice_leave_all_fields_open(self):
        for text in ("Acacia Metals Ltd - ASX Code: ACA\n\nThe company will own Beacon Project.",
                     "Acacia Metals Ltd - ASX Code: ACA\n\nThe company announces the AGM votes."):
            self.assertEqual(claim(text), ({}, "SUBJECT_AMBIGUOUS"))

    def test_two_operator_names_conflict_without_erasing_issuer_evidence(self):
        heading = "Acacia Metals Ltd (Acacia or the Company) (ASX: ACA)\n\n"
        scope = "Acacia is assessing opportunities for its Beacon and Quartz projects.\n\n"
        operated = "The Beacon Project is operated by Garnet Limited."
        rows, reason = claim(heading + scope + operated)
        self.assertIsNone(reason)
        self.assertEqual(rows["DEVELOPER"].controlled, "Garnet Limited")
        rows, reason = claim(heading + scope + operated + "\n\nThe Beacon Project is operated by Zircon Limited.")
        self.assertNotIn("DEVELOPER", rows)
        self.assertEqual(reason["DEVELOPER"], "CONFLICTING_CURRENT_OPERATOR_EVIDENCE")
        self.assertIn("ASX_CODE", rows)

    def test_latest_uses_public_timestamp_in_research_timezone(self):
        dates = ["2025-11-28T16:00:00Z", "2026-11-28T15:59:59Z", "2026-11-28T16:00:00Z"]
        raw = {"data": {"displayName": "Acacia Metals", "symbol": "ACA", "xid": "x", "items": [
            {"date": instant, "documentKey": f"2924-0310000{index}-3A9999{index}"} for index, instant in enumerate(dates)
        ]}}
        source = parse_index(json.dumps(raw), "ACA")
        selected, error = select_latest(source, date(2026, 11, 28), ZONE)
        self.assertIsNone(error)
        self.assertEqual(selected["date"], dates[1])
        subset = {"items": [{"date": "2024-09-20T08:00:00Z", "documentKey": "2924-03100009-3A99999"}]}
        self.assertEqual(select_latest(subset, date(2026, 11, 28), ZONE), (None, "NO_ANNOUNCEMENT_IN_WINDOW"))
        tied = {"items": [selected, {**selected, "documentKey": "2924-03100009-3A99999"}]}
        self.assertEqual(select_latest(tied, date(2026, 11, 28), ZONE), (None, "ANNOUNCEMENT_ORDER_AMBIGUOUS"))

    def test_official_index_proof_binds_exact_sha_after_cutoff_capture(self):
        key = "2924-03100001-3A99991"
        url = file_url(key)
        raw = json.dumps({"data": {"displayName": "Acacia Metals", "symbol": "ACA", "xid": "x", "items": [
            {"date": "2026-11-25T00:00:00Z", "documentKey": key}]}})
        receipt = {"requested_url": url, "final_url": url}
        edition = {"sha256": SHA, "receipt_sha256": "b" * 64, "url": url, "final_url": url}
        record = {"schema": PUBLICATION_SCHEMA, "source_sha256": SHA, "capture_sha256": "b" * 64,
                  "kind": "ASX_OFFICIAL_INDEX", "code": "ACA", "document_key": key, "index": {
                      "body": raw, "sha256": sha256(raw.encode()).hexdigest(), "http_status": 200,
                      "url": index_url("ACA"), "final_url": index_url("ACA")}}
        proof = verify_publisher_edition(record, receipt=receipt, edition=edition, timezone=ZONE, reference_sha="c" * 64)
        result = evaluate_temporal(source_sha256=SHA, cutoff="2026-11-28", observation_role="DOCUMENT",
                                   acquired_at="2026-11-29T00:00:00+00:00", evidence=(proof,))
        self.assertEqual(result.reason, "EXACT_EDITION_PUBLIC_BY_CUTOFF")
        with self.assertRaises(ValueError):
            verify_publisher_edition(record, receipt=receipt, edition={**edition, "same_url_predecessor_sha256": ["d" * 64]},
                                     timezone=ZONE, reference_sha="c" * 64)


if __name__ == "__main__":
    unittest.main()
