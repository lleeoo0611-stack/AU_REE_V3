from datetime import date
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.sources import (
    ContentStore, HttpResult, IntegrityError, acquire_sources, add_publisher_edition_proof, combine_acquisition,
    discover_sources, fetch_public, validate_capture_proof, validate_edition_proofs,
)


PDF_A = b"%PDF-1.4\nsynthetic source one\n%%EOF"
PDF_B = b"%PDF-1.4\nsynthetic source two\n%%EOF"
BEFORE = "2026-11-27T18:00:00+00:00"
AFTER = "2026-11-28T16:00:01+00:00"
PROFILE = SimpleNamespace(profile_id="synthetic-test", research_cutoff=date(2026, 11, 28), timezone=ZoneInfo("Asia/Taipei"))


def seed(project, url, expected="pdf"):
    return {"project_ids": [project], "source_key": project, "url": url, "kind": expected,
            "priority_by_project": {project: 1}, "historical_sha256": [], "reference": "synthetic"}


def fetched(url, body=PDF_A, at=BEFORE, mime="application/pdf"):
    return HttpResult("FETCHED", url, at, 200, mime, body)


class SourceCaptureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = ContentStore(self.root / "store")

    def acquire(self, name, seeds, results):
        ids = tuple(dict.fromkeys(project for entry in seeds for project in entry["project_ids"]))
        with patch("au_ree_v3.sources._profile_inputs", return_value=(PROFILE, ids, seeds)):
            return acquire_sources(Path("fake-profile"), self.root / name, store=self.store.root,
                                   fetcher=lambda url, method, timeout, max_bytes: results[url])

    def test_sealed_pdf_batch_rolls_forward_only_from_bound_captures(self):
        import os
        import runpy
        import sys

        # The archive CLI normally mounts the private display at import time.
        reader = Path(__file__).resolve().parents[1] / "research/census_recovery/archive_inventory.py"
        with patch.dict(sys.modules, inputs=SimpleNamespace()), patch.dict(os.environ, U=str(self.root)):
            advance = runpy.run_path(str(reader))["advance_capture"]
        url = "https://publisher.test/report.pdf"
        item = self.acquire("late", [seed("P1", url)], {url: fetched(url, at=AFTER)})["editions"][0]
        self.assertEqual("CANDIDATE", item["temporal_decision"]["status"])
        bad = [dict(item, project_ids=["P2"]), dict(item, sha256=self.store.put(PDF_B)),
               dict(item, acquired_at="2027-01-01T09:00:00+00:00")]
        pin = self.store.put(json.dumps([*bad, item, item]).encode())
        parent = dict(cutoff="2026-11-28", candidate_id="a" * 64)
        receipt, rows, errors = advance(self.store, parent, pin)
        self.assertEqual(("2026-11-29", 1, 1, 4),
                         (receipt["cutoff"], receipt["request_count"], len(rows), len(errors)))
        self.assertEqual("ELIGIBLE", rows[0]["temporal_decision"]["status"])
        self.assertIsNone(rows[0]["publication_date"])
        self.assertEqual("CANDIDATE", item["temporal_decision"]["status"])
        self.assertEqual((receipt, rows, errors), advance(self.store, parent, pin))
        with self.assertRaises(ValueError):
            advance(self.store, dict(parent, cutoff=receipt["cutoff"]), pin)
        with self.assertRaises(ValueError):
            advance(self.store, parent, self.store.put(json.dumps(bad).encode()))

    def test_same_url_changed_bytes_adds_immutable_edition(self):
        url = "https://publisher.test/report.pdf"
        first = self.acquire("first", [seed("P1", url)], {url: fetched(url)})
        second = self.acquire("second", [seed("P1", url)], {url: fetched(url, PDF_B, AFTER)})
        old, new = first["editions"][0], second["editions"][0]
        self.assertNotEqual(old["edition_id"], new["edition_id"])
        self.assertEqual(new["same_url_predecessor_sha256"], [old["sha256"]])
        self.assertEqual(new["version_status"], "NEW_SHA")
        self.assertTrue(new["source_changed"])
        self.assertEqual(new["temporal_decision"]["status"], "CANDIDATE")
        self.assertEqual(self.store.read(old["sha256"]), PDF_A)
        self.assertEqual(self.store.read(new["sha256"]), PDF_B)
        self.assertEqual(len(list((self.store.root / "captures").iterdir())), 2)

    def test_alternate_url_same_sha_reuses_one_object_and_earlier_exact_public_capture(self):
        original = "https://publisher.test/report.pdf"
        alternate = "https://archive.test/report.pdf"
        first = self.acquire("first", [seed("P1", original)], {original: fetched(original)})
        second = self.acquire("second", [seed("P1", alternate)], {alternate: fetched(alternate, at=AFTER)})
        old, new = first["editions"][0], second["editions"][0]
        self.assertEqual(new["sha256"], old["sha256"])
        self.assertEqual(new["version_status"], "EXACT_SHA_REUSED")
        self.assertEqual(new["reacquired_at"], AFTER)
        self.assertEqual(new["temporal_decision"]["earliest_proven_public_date"], "2026-11-28")
        self.assertEqual(new["temporal_decision"]["status"], "ELIGIBLE")
        self.assertEqual(len(new["temporal_evidence"]), 2)
        proofs = validate_edition_proofs(self.store, new, PROFILE.timezone)
        self.assertEqual({proof.public_on for proof in proofs}, {"2026-11-28", "2026-11-29"})
        wrong_metadata = {
            "url": original, "project_ids": ["P2"], "bytes": new["bytes"] + 1, "event_acquired_at": BEFORE,
        }
        for field, value in wrong_metadata.items():
            with self.subTest(field=field), self.assertRaisesRegex(IntegrityError, "current capture event"):
                validate_edition_proofs(self.store, {**new, field: value}, PROFILE.timezone)
        self.assertEqual(self.store.read(new["sha256"]), PDF_A)
        first_integrity = json.loads((self.root / "first/source_manifest_integrity.json").read_bytes())
        self.assertEqual(self.store.read(first_integrity["manifest_sha256"]),
                         (self.root / "first/source_manifest.json").read_bytes())

    def test_taipei_date_and_both_explicit_offsets_survive(self):
        url = "https://publisher.test/report.pdf"
        original = "2026-11-28T02:00:00+08:00"
        observed = self.acquire("fresh", [seed("P1", url)], {url: fetched(url, at=original)})
        edition = observed["editions"][0]
        self.assertEqual(edition["temporal_evidence"][0]["public_on"], "2026-11-28")
        self.assertEqual(observed["events"][0]["acquired_at"], original)
        self.assertEqual(observed["events"][0]["acquired_at_utc"], BEFORE)
        self.assertEqual(observed["events"][0]["acquired_at_research_timezone"], original)
        self.assertIsNone(edition["temporal_decision"]["available_date"])
        self.assertEqual(observed["replica_inventory"]["status"], "REPLICA_UNAVAILABLE")

    def test_ga_point_pretty_json_media_type_keeps_exact_replayable_capture(self):
        url = ("https://services.ga.gov.au/gis/rest/services/AustralianCriticalMineralsOperatingMinesAndDeposits/"
               "MapServer/7/query?where=1%3D1&outSR=4283&f=pjson")
        body = b'{"geometryType":"esriGeometryPoint","spatialReference":{"wkid":4283},"fields":[],"features":[]}'
        manifest = self.acquire("ga-native", [seed("P1", url, "json")],
                                {url: fetched(url, body, AFTER, "text/plain")})
        edition, = manifest["editions"]
        self.assertEqual(self.store.read(edition["sha256"]), body)
        self.assertEqual(edition["temporal_decision"]["status"], "CANDIDATE")
        proof, = validate_edition_proofs(self.store, edition, PROFILE.timezone)
        self.assertEqual(proof.public_on, "2026-11-29")

        other_host = url.replace("services.ga.gov.au", "unsigned.example")
        wrong_format = url.replace("f=pjson", "f=json")
        cases = ((other_host, other_host, body), (url, other_host, body), (wrong_format, wrong_format, body),
                 (url, url, b'{"error":{"message":"Layer unavailable"},"features":[]}'))
        for index, (requested, final, raw) in enumerate(cases):
            with self.subTest(requested=requested, final=final, raw=raw):
                blocked = self.acquire(f"ga-rejected-{index}", [seed("P1", requested, "json")],
                                       {requested: fetched(final, raw, AFTER, "text/plain")})
                self.assertEqual(blocked["editions"], [])
                self.assertEqual(blocked["events"][0]["status"], "MIME_MISMATCH")

    def test_error_rows_are_per_project_and_invalid_html_is_not_an_edition(self):
        letter_codes = ["ok", "notfound", "forbidden", "timeout", "badmime", "interrupted"]
        outcomes = {
            "notfound": "HTTP_404", "forbidden": "HTTP_403", "timeout": "TIMEOUT",
            "interrupted": "DOWNLOAD_INTERRUPTED",
        }
        urls = {key: f"https://{key}.test/report.pdf" for key in letter_codes}
        results = {urls[key]: HttpResult(status, urls[key], BEFORE) for key, status in outcomes.items()}
        results[urls["badmime"]] = fetched(urls["badmime"], b"<!doctype html><html><title>Unauthorized</title>", mime="text/html")
        results[urls["ok"]] = fetched(urls["ok"])
        result = self.acquire("mixed", [seed(key, urls[key]) for key in letter_codes], results)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["counts"]["projects_searched"], len(letter_codes))
        self.assertEqual(result["counts"]["projects_with_source"], 1)
        self.assertEqual(result["counts"]["event_statuses"], {
            "PUBLIC_CAPTURED": 1, "HTTP_404": 1, "HTTP_403": 1, "TIMEOUT": 1,
            "MIME_MISMATCH": 1, "DOWNLOAD_INTERRUPTED": 1,
        })

    def test_discovery_receipt_distinguishes_unchecked_project(self):
        url = "https://publisher.test/report.pdf"
        attempted = []

        def fetch(url, method, timeout, max_bytes):
            attempted.append(method)
            return HttpResult("SOURCE_LOCATOR_REACHABLE", url, BEFORE, 200, "application/pdf")

        with patch("au_ree_v3.sources._profile_inputs", return_value=(PROFILE, ("P1", "P2"), [seed("P1", url)])):
            report = discover_sources(Path("profile"), self.root / "discover", fetcher=fetch)
        self.assertEqual(attempted, ["HEAD"])
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual([item["status"] for item in report["projects"]], ["SOURCE_LOCATOR_REACHABLE", "NOT_SEARCHED"])

    def test_http_200_terms_page_is_an_attempt_without_a_source_object(self):
        url = "https://www.asx.com.au/asx/v2/statistics/displayAnnouncement.do?display=pdf&idsId=123"
        with BytesIO(b'<!doctype html><html><form action="/asx/v2/statistics/announcementTerms.do">'
                     b'<input value="Agree and proceed" type="submit"></form>') as response:
            response.url, response.status, response.headers = url, 200, Message()
            response.headers["Content-Type"] = "text/html"
            with patch("au_ree_v3.sources.build_opener") as opener:
                opener.return_value.open.return_value = response
                original = fetch_public(url, "GET", 1, 4096)
            opener.return_value.open.assert_called_once()
        result = self.acquire("terms", [seed("P1", url)], {url: original})
        self.assertEqual(result["counts"]["event_statuses"], {"TERMS_CONFIRMATION_REQUIRED": 1})
        self.assertEqual(result["events"][0]["http_status"], 200)
        self.assertEqual(result["editions"], [])

    def test_dated_publisher_edition_attaches_immutable_pre_cutoff_proof(self):
        url = "https://announcements.asx.com.au/asxpdf/20240315/pdf/example.pdf"
        result = self.acquire("dated", [seed("P1", url)], {url: fetched(url, at=AFTER)})
        original = result["editions"][0]
        self.assertEqual(original["temporal_decision"]["status"], "CANDIDATE")
        record = {"kind": "ASX_DATED_EDITION_PATH"}
        edition = add_publisher_edition_proof(self.store, original, record, PROFILE)
        self.assertEqual(edition["temporal_decision"]["status"], "ELIGIBLE")
        self.assertEqual(edition["temporal_decision"]["earliest_proven_public_date"], "2024-03-15")
        self.assertEqual(len(original["temporal_evidence"]), 1)
        self.assertEqual(len(validate_edition_proofs(self.store, edition, PROFILE.timezone)), 2)
        with self.assertRaisesRegex(ValueError, "exact captured edition"):
            add_publisher_edition_proof(self.store, {**original, "same_url_predecessor_sha256": [sha256(PDF_B).hexdigest()]},
                                        record, PROFILE)

    def test_access_restriction_stops_only_its_host_and_preserves_attempts(self):
        blocked = "https://publisher.test/restricted.pdf"
        suppressed = "https://publisher.test/second.pdf"
        separate = "https://public.test/report.pdf"
        ids = ("P1", "P2", "P3")
        seeds = [seed(project, url) for project, url in zip(ids, (blocked, suppressed, separate), strict=True)]
        requested = []

        def fetch(url, method, timeout, max_bytes):
            requested.append(url)
            if url == blocked:
                return HttpResult("HTTP_403", url, BEFORE, 403)
            return fetched(url)

        with patch("au_ree_v3.sources._profile_inputs", return_value=(PROFILE, ids, seeds)):
            report = acquire_sources(Path("profile"), self.root / "restricted", store=self.store.root,
                                     workers=1, fetcher=fetch)
        self.assertEqual(requested, [blocked, separate])
        self.assertEqual([event["status"] for event in report["events"]],
                         ["HTTP_403", "HOST_RESTRICTED_AFTER_RESPONSE", "PUBLIC_CAPTURED"])
        self.assertEqual(report["events"][1]["reason"], "HTTP_403")
        self.assertIsNone(report["events"][1]["http_status"])

    def test_sign_on_redirect_is_not_retained_with_session_parameters(self):
        url = "https://publisher.test/report.pdf"
        login = "https://identity.test/login"
        with BytesIO(b'<!doctype html><html><title>Single Sign On</title></html>') as response:
            response.url, response.status, response.headers = login + "?session=test#login", 200, Message()
            response.headers["Content-Type"] = "text/html"
            with patch("au_ree_v3.sources.build_opener") as opener:
                opener.return_value.open.return_value = response
                result = fetch_public(url, "GET", 1, 4096)
        self.assertEqual((result.status, result.final_url, result.payload), ("AUTHENTICATION_REQUIRED", login, None))

    def test_capture_proof_requires_exact_primary_object_read_back(self):
        url = "https://publisher.test/report.pdf"
        result = self.acquire("good", [seed("P1", url)], {url: fetched(url)})
        edition = result["editions"][0]
        digest = sha256(PDF_A).hexdigest()
        self.assertEqual(validate_capture_proof(self.store, edition["receipt_sha256"], digest, PROFILE.timezone).source_sha256, digest)
        self.store.path(digest).write_bytes(PDF_B)
        with self.assertRaisesRegex(IntegrityError, "SHA-256 mismatch"):
            validate_capture_proof(self.store, edition["receipt_sha256"], digest, PROFILE.timezone)

    def test_combiner_revalidates_captures_and_preserves_every_attempt(self):
        first_url = "https://publisher-one.test/report.pdf"
        second_url = "https://publisher-two.test/report.pdf"
        self.acquire("first", [seed("P1", first_url)], {first_url: fetched(first_url)})
        self.acquire("second", [seed("P2", second_url)], {
            second_url: HttpResult("HTTP_403", second_url, BEFORE, 403),
        })
        first = self.root / "first/source_manifest.json"
        second = self.root / "second/source_manifest.json"
        with patch("au_ree_v3.sources._profile_inputs", return_value=(PROFILE, ("P1", "P2"), [])):
            combined = combine_acquisition(Path("profile"), [first, second, first], self.root / "combined",
                                           store=self.store.root)
            self.assertEqual(combined["counts"]["projects_searched"], 2)
            self.assertEqual(combined["counts"]["event_statuses"], {"PUBLIC_CAPTURED": 1, "HTTP_403": 1})
            self.assertEqual(combined["primary_readback"]["verified_objects"], 2)
            tampered = json.loads(first.read_bytes())
            tampered["editions"][0]["temporal_decision"]["status"] = "CANDIDATE"
            first.write_text(json.dumps(tampered))
            with self.assertRaisesRegex(IntegrityError, "Temporal decision cannot be reproduced"):
                combine_acquisition(Path("profile"), [first, second], self.root / "invalid", store=self.store.root)
