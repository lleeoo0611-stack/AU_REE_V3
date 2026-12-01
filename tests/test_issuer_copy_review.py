from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from au_ree_v3.issuer_copy_review import capture_issuer_targets, compare_issuer_copies
from au_ree_v3.sources import ContentStore, HttpResult


DOC = "https://issuer.example/announcements/resource.pdf"
ROBOTS = "https://issuer.example/robots.txt"
IDENTITY = ("resource estimate", "2024-07-04", "issuer")


def response(url, body=None, status=200, mime="text/plain"):
    return HttpResult("FETCHED" if status == 200 else f"HTTP_{status}",
                      url, datetime.now(timezone.utc).isoformat(), status, mime, body)


class IssuerCopyReviewTests(unittest.TestCase):
    def capture(self, fetcher, doc=DOC):
        with TemporaryDirectory() as temporary:
            return capture_issuer_targets([{"target_id":"doc","url":doc,"issuer_locator":DOC,
                                            "automated_access":"PUBLIC_PDF_SCOPE_REVIEWED"}],
                                          ContentStore(Path(temporary)), fetcher=fetcher)

    def test_robots_restriction_stops_document_request(self):
        fetch = Mock(return_value=response(ROBOTS, b"User-agent: *\nDisallow: /announcements/\n"))
        rows, _, _ = self.capture(fetch)
        self.assertEqual(rows[0]["status"], "PUBLISHER_ROBOTS_UNAVAILABLE_OR_DISALLOWED")
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [ROBOTS])

    def test_exchange_and_aggregators_are_not_requested(self):
        for host in ("announcements.asx.com.au", "www.listcorp.com", "asx.api.markitdigital.com"):
            fetch = Mock()
            with self.assertRaisesRegex(ValueError, "exchange or aggregator"):
                self.capture(fetch, f"https://{host}/sample.pdf")
            fetch.assert_not_called()

    def test_public_issuer_capture_is_an_exact_response_object(self):
        original = b"%PDF-1.7\ncontract fixture"
        fetch = Mock(side_effect=[response(ROBOTS, status=404),response(DOC, original, mime="application/pdf")])
        rows, requests, responses = self.capture(fetch)
        self.assertEqual(rows[0]["capture"]["sha256"], sha256(original).hexdigest())
        self.assertEqual([item["url"] for item in requests], [ROBOTS, DOC])
        self.assertEqual(responses[DOC].payload, original)
        self.assertFalse(fetch.call_args.kwargs["allow_redirects"])

    def test_copy_comparison_rejects_distinct_values_or_unreadable_page(self):
        variants = ((("Grade 5.0 ppm", "For personal use only\nTable 1"),
                     ("Grade    5.0 ppm", "Table 1"), "CONTENT_IDENTICAL"),
                    (("Grade 5.0 ppm",), ("Grade 5.1 ppm",), "PAGE_TEXT_DIFFERS_OR_UNAVAILABLE"),
                    (("",), ("",), "PAGE_TEXT_DIFFERS_OR_UNAVAILABLE"))
        for left, right, verdict in variants:
            cache = Mock()
            cache.pdf.side_effect = [SimpleNamespace(pages=left), SimpleNamespace(pages=right)]
            self.assertEqual(compare_issuer_copies(b"one", b"two", left_identity=IDENTITY,
                                                  right_identity=IDENTITY, cache=cache), verdict)

    def test_pinned_dossier_targets_are_unique(self):
        import json

        plan = Path(__file__).resolve().parents[1] / "config/research_profiles/issuer_copy_targets_v1.json"
        entries = json.loads(plan.read_bytes())
        self.assertEqual(len({row["target_id"] for row in entries}),len(entries))
        self.assertIn("kennedy-original",{row["target_id"] for row in entries})
