import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from au_ree_v3.public_source_intake import intake_public_sources
from au_ree_v3.source_link_discovery import discover_pdf_links
from au_ree_v3.sources import ContentStore, HttpResult, IntegrityError


PAGE = "https://publisher.example/news/"
PROJECT = "AU-12345678901234567890"
HTML = b"""<!doctype html><html><head><base href="https://other.example/"></head><body><article>
<a href="/reports/report.pdf#page=2">Kennedy <span>resource</span></a>
<a href="/reports/report.pdf">Kennedy duplicate</a>
<a href="/reports/other.pdf">Unrelated Project</a>
<a href="//other.example/reports/external.pdf">Kennedy external</a>
<a href="/elsewhere/other.pdf">Kennedy outside</a>
<a href="/reports/%2e%2e/private/private.pdf">Kennedy traversal</a>
<a href="/reports/report.pdf?session=secret">Kennedy query</a>
</article></body></html>"""


@unittest.skipUnless(importlib.util.find_spec("scrapling"), "Scrapling source-discovery extra")
class SourceLinkDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = self.root / "plan.json"
        self.store = ContentStore(self.root / "cas")
        self.entry = {"url": PAGE, "publisher_reference": PAGE, "transport": "http",
                      "link_discovery": {"project_id": PROJECT, "selector": "article a[href]",
                                         "destinations": {"publisher.example": ["/reports/"]},
                                         "anchor_pattern": "Kennedy"}}
        self.write_plan()

    def write_plan(self):
        self.plan.write_text(json.dumps({"schema": "public-source-intake-plan-v1", "entries": [self.entry]}))

    def capture(self, response, **options):
        fetch = Mock(return_value=response)
        result = intake_public_sources(self.plan, self.store.root, self.root / "capture", fetcher=fetch, **options)
        fetch.assert_called_once()
        return result["receipt_sha256"]

    def parse(self, digest, output="first"):
        result = discover_pdf_links(self.plan, self.store.root, self.root / output, intake_sha256=digest)
        return result, json.loads(self.store.read(result["receipt_sha256"]))

    def test_scope_url_filters_deduplication_and_offline_reproducibility(self):
        digest = self.capture(HttpResult("FETCHED", PAGE, "2026-12-01T00:00:00+00:00", 200, "text/html", HTML))
        result, receipt = self.parse(digest)
        self.assertEqual(result["pdf_leads"], 1)
        self.assertEqual(receipt["use"], "SOURCE_DISCOVERY_ONLY")
        self.assertEqual(receipt["pages"][0]["leads"], [{"url": "https://publisher.example/reports/report.pdf",
                                                        "anchor_text": "Kennedy resource", "project_id": PROJECT}])
        self.assertEqual(self.store.read(receipt["pages"][0]["html_sha256"]), HTML)
        self.assertEqual(self.parse(digest, output="second"), (result, receipt))
        self.entry["link_discovery"]["limit"] = 1
        self.write_plan()
        with self.assertRaisesRegex(ValueError, "pinned plan"):
            self.parse(digest)

    def test_rendered_html_retains_a_separate_raw_response_hash(self):
        self.entry.update(transport="playwright", ready_selector="article a")
        self.write_plan()
        shell = b"<!doctype html><html><body><article></article></body></html>"
        digest = self.capture(HttpResult("FETCHED", PAGE, "2026-12-01T00:00:00+00:00", 200, "text/html", shell),
                              renderer=lambda *_: ("RENDERED", HTML, {"chromium": "fixture"}))
        result, receipt = self.parse(digest)
        self.assertEqual(result["pdf_leads"], 1)
        page, = receipt["pages"]
        self.assertEqual(self.store.read(page["html_sha256"]), HTML)
        self.assertEqual(self.store.read(page["raw_response_sha256"]), shell)

    def test_access_gate_is_preserved(self):
        digest = self.capture(HttpResult("HTTP_403", PAGE, "2026-12-01T00:00:00+00:00", 403))
        result, receipt = self.parse(digest)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(receipt["pages"][0]["status"], "HTTP_403")
        self.assertEqual(result["pdf_leads"], 0)

    def test_tampered_cas_html_cannot_be_parsed(self):
        digest = self.capture(HttpResult("FETCHED", PAGE, "2026-12-01T00:00:00+00:00", 200, "text/html", HTML))
        source = json.loads(self.store.read(digest))["entries"][0]["response"]["sha256"]
        self.store.path(source).write_bytes(b"tampered")
        with self.assertRaises(IntegrityError):
            self.parse(digest)
