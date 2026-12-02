import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from au_ree_v3.issuer_publication import file_url, index_url
from au_ree_v3.public_source_intake import intake_public_sources
from au_ree_v3.source_link_discovery import discover_public_catalogues
from au_ree_v3.sources import CAPTURE_SCHEMA, ContentStore, HttpResult


PUBLISHER = "https://issuer.example/catalogue/"
PORTAL = "https://geo.example/data/"
CKAN = "https://geo.example/api/3/action/package_show?id=mines"
ARCGIS = "https://geo.example/rest/MapServer/layers?f=pjson"
LAYER = "https://geo.example/rest/MapServer/4?f=pjson"
GPKG = "https://geo.example/data/File%20Geodatabase"
PDF = "https://issuer.example/reports/estimate.pdf?v=42"
AT = "2026-12-01T00:00:00+00:00"


class PublicCatalogueTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cas = ContentStore(self.root / "cas")
        self.plan = self.root / "plan.json"

    def capture(self, entries, responses):
        plan = {"schema": "public-source-intake-plan-v1", "entries": entries}
        self.plan.write_text(json.dumps(plan))
        fetch = Mock(side_effect=lambda url, *_args, **_options: responses[url])
        captured = intake_public_sources(self.plan, self.cas.root, self.root / "intake", fetcher=fetch)
        return captured["receipt_sha256"]

    def parse(self, sha, name, selections=()):
        result = discover_public_catalogues(self.plan, self.cas.root, self.root / name,
                                            intake_sha256=sha, selected=selections)
        return result, json.loads(self.cas.read(result["receipt_sha256"]))

    @staticmethod
    def entry(url, adapter, paths, **options):
        return {"url": url, "publisher_reference": PORTAL if adapter == "ckan" else url, "transport": "http",
                "catalogue": {"adapter": adapter, "destinations": paths, **options}}

    @staticmethod
    def response(url, mime, payload):
        return HttpResult("FETCHED", url, AT, 200, mime, payload)

    def test_native_adapters_and_cold_reviewed_download(self):
        ckan = {"success": True, "result": {"resources": [
            {"id": "fgdb", "name": "Download", "format": "FGDB", "url": PORTAL + "File Geodatabase"},
            {"id": "out-of-scope", "format": "CSV", "url": "https://other.example/data/table.csv"},
            {"id": "untrusted-query", "format": "CSV", "url": PORTAL + "table.csv?token=example"},
        ]}}
        arcgis = {"layers": [{"id": 4, "name": "Mines"}, {"id": "../unsafe"}, {"id": True}]}
        sha = self.capture([self.entry(CKAN, "ckan", {"geo.example": ["/data/"]}),
                            self.entry(ARCGIS, "arcgis", {"geo.example": ["/rest/MapServer/"]})],
                           {CKAN: self.response(CKAN, "application/json", json.dumps(ckan).encode()),
                            ARCGIS: self.response(ARCGIS, "text/plain", json.dumps(arcgis).encode())})
        result, receipt = self.parse(sha, "first", (GPKG, LAYER))
        self.assertEqual(result["catalogue_leads"], 2)
        self.assertIsNone(receipt["html_parser"])
        self.assertEqual([entry["leads"][0]["url"] for entry in receipt["entries"]], [GPKG, LAYER])
        self.assertEqual(self.parse(sha, "second", (GPKG, LAYER)), (result, receipt))
        with self.assertRaisesRegex(ValueError, "exactly match"):
            self.parse(sha, "invalid", (GPKG + "?session=other",))
        ready = self.root / "first/reviewed_public_intake_plan.json"
        robots = "https://geo.example/robots.txt"
        content = b'{"id":4,"type":"Feature Layer"}'
        replies = {robots: self.response(robots, "text/plain", b"User-agent: *\nDisallow: /data/\n"),
                   LAYER: self.response(LAYER, "text/plain", content)}
        fetch = Mock(side_effect=lambda url, *_args, **_options: replies[url])
        acquired = intake_public_sources(ready, self.cas.root, self.root / "readback", fetcher=fetch)
        stored = json.loads(self.cas.read(acquired["receipt_sha256"]))
        self.assertEqual([row["status"] for row in stored["entries"]], ["PUBLISHER_ROBOTS_UNAVAILABLE_OR_DISALLOWED", "FETCHED"])
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [robots, LAYER])
        self.assertEqual(self.cas.read(stored["entries"][1]["response"]["sha256"]), content)
        fetch.reset_mock()
        self.assertEqual(intake_public_sources(ready, self.cas.root, self.root / "offline",
                                               replay=acquired["receipt_sha256"], fetcher=fetch), acquired)
        fetch.assert_not_called()
        unpinned = json.loads(ready.read_bytes())
        unpinned["entries"][0]["url"] = PORTAL + "not-reviewed.csv"
        ready.write_text(json.dumps(unpinned))
        with self.assertRaisesRegex(ValueError, "pinned witnesses"):
            intake_public_sources(ready, self.cas.root, self.root / "mismatch", fetcher=fetch)
        fetch.assert_not_called()

    def test_reuse_exact_native_and_issuer_captures_without_http(self):
        listing = {"success": True, "result": {"resources": [
            {"id": "csv", "format": "CSV", "url": PORTAL + "sites.csv"},
        ]}}
        ckan_data = json.dumps(listing).encode()
        ckan_sha = self.cas.put(ckan_data)
        ckan_capture = self.cas.put(json.dumps({
            "schema": CAPTURE_SCHEMA, "method": "ANONYMOUS_HTTPS_GET", "status": "PUBLIC_CAPTURED",
            "sha256": ckan_sha, "bytes": len(ckan_data), "kind": "json", "response_mime": "application/json",
            "requested_url": CKAN, "final_url": CKAN, "http_status": 200, "acquired_at": AT, "acquired_at_utc": AT,
        }).encode())
        arcgis_data = b'{"layers":[{"id":4,"name":"Mines"}]}'
        pack = self.root / "issuer-pack.json"
        pack.write_text(json.dumps({
            "schema": "issuer-current-originals-pack-v1",
            "requests": {ARCGIS: {"sha256": self.cas.put(arcgis_data), "status": "FETCHED",
                                  "http_status": 200, "response_mime": "application/json",
                                  "bytes": len(arcgis_data), "final_url": ARCGIS}},
        }))
        self.plan.write_text(json.dumps({"schema": "public-source-intake-plan-v1", "entries": [
            self.entry(CKAN, "ckan", {"geo.example": ["/data/"]}),
            self.entry(ARCGIS, "arcgis", {"geo.example": ["/rest/MapServer/"]}),
        ]}))
        fetch = Mock(side_effect=AssertionError("archive reuse must be offline"))
        capture = intake_public_sources(self.plan, self.cas.root, self.root / "archive", capture_shas=(ckan_capture,),
                                        issuer_pack=pack, fetcher=fetch)
        self.assertEqual(capture["captured_entries"], 2)
        result, receipt = self.parse(capture["receipt_sha256"], "legacy")
        self.assertEqual(result["catalogue_leads"], 2)
        self.assertEqual(receipt["entries"][0]["raw_response_sha256"], ckan_sha)
        fetch.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("scrapling"), "Scrapling source-discovery extra")
    def test_scrapling_candidate_and_restricted_route_are_separate(self):
        html = b"""<html><body><a href='/reports/estimate.pdf?v=42#page=2'>JORC estimate</a>
        <a href='/reports/estimate.pdf?v=42'>duplicate</a>
        <a href='/reports/private.pdf?token=x'>tokenized link</a>
        <a href='/reports/%252e%252e/private.pdf'>double encoded traversal</a>
        <a href='//other.example/reports/unknown.pdf'>external link</a></body></html>"""
        sha = self.capture([self.entry(PUBLISHER, "html", {"issuer.example": ["/reports/"]}, selector="a",
                                       numeric_version_query=True),
                            self.entry(CKAN, "ckan", {"geo.example": ["/data/"]})],
                           {PUBLISHER: self.response(PUBLISHER, "text/html", html),
                            CKAN: HttpResult("HTTP_403", CKAN, AT, 403)})
        result, receipt = self.parse(sha, "first", (PDF,))
        self.assertEqual(result["parsed_pages"], 1)
        self.assertEqual(receipt["entries"][0]["leads"], [{"url": PDF, "kind": "pdf", "label": "JORC estimate"}])
        self.assertEqual(receipt["entries"][1]["status"], "HTTP_403")
        self.assertFalse(receipt["entries"][1]["leads"])

    @unittest.skipUnless(importlib.util.find_spec("scrapling"), "Scrapling source-discovery extra")
    def test_adaptive_xpath_uses_a_pinned_earlier_page_and_rechecks_scope(self):
        old = b'<html><body><section><a class="old" id="mre" href="/reports/a.pdf">JORC MRE</a></section></body></html>'
        new = old.replace(b'class="old"', b'class="redesign"').replace(b'a.pdf', b'b.pdf')
        entry = self.entry(PUBLISHER, "html", {"issuer.example": ["/reports/"]},
                           selector='//a[@class="old"]', selector_engine="xpath", anchor_pattern="JORC MRE")
        previous = self.capture([entry], {PUBLISHER: self.response(PUBLISHER, "text/html", old)})
        entry["catalogue"]["adaptive_witness"] = previous
        latest = self.capture([entry], {PUBLISHER: self.response(PUBLISHER, "text/html", new)})
        report, receipt = self.parse(latest, "redirected-selector")
        row, = receipt["entries"]
        self.assertEqual(report["catalogue_leads"], 1)
        self.assertEqual(row["leads"][0]["url"], "https://issuer.example/reports/b.pdf")
        self.assertEqual(row["adaptive_selection"]["witness_html_sha256"], self.cas.put(old))
        self.assertEqual(row["adaptive_selection"]["current_html_sha256"], self.cas.put(new))
        self.assertEqual(self.parse(latest, "offline"), (report, receipt))
        offsite = new.replace(b'"/reports/b.pdf"', b'"https://other.example/reports/b.pdf"')
        unsafe = self.capture([entry], {PUBLISHER: self.response(PUBLISHER, "text/html", offsite)})
        self.assertEqual(self.parse(unsafe, "offsite")[0]["catalogue_leads"], 0)

    def test_xml_and_csv_feeds_keep_only_declared_public_locators(self):
        xml, csv = PORTAL + "sitemap.xml", PORTAL + "feed.csv"
        feeds = [
            self.entry(xml, "xml-feed", {"geo.example": ["/data/"]}),
            self.entry(csv, "csv-feed", {"geo.example": ["/data/"]},
                       columns={"url": "href", "title": "description", "publication": "released"}),
        ]
        sha = self.capture(feeds, {
            xml: self.response(xml, "application/xml",
                               b"<urlset><url><loc>https://geo.example/data/a.pdf</loc></url>"
                               b"<url><loc>https://other.example/data/a.pdf</loc></url></urlset>"),
            csv: self.response(csv, "text/csv", b"href,description,released\n/data/a.csv,Dataset,2026-11-30\n"),
        })
        report, evidence = self.parse(sha, "feeds")
        self.assertEqual(report["catalogue_leads"], 2)
        self.assertEqual(evidence["entries"][1]["leads"][0]["as_reported_publication"], "2026-11-30")

    def test_native_issuer_index_reuses_exact_document_keys(self):
        index = index_url("AR3")
        scope = {"asx.api.markitdigital.com": ["/asx-research/1.0/file/"]}
        payload = {"data": {"symbol": "AR3", "displayName": "Australian Rare Earths Ltd",
                            "xid": "issuer-identifier", "items": [
                                {"documentKey": "2924-1234-ABCD", "date": AT, "headline": "Census test"},
                            ]}}
        sha = self.capture([self.entry(index, "issuer-index", scope, issuer_code="AR3")],
                           {index: self.response(index, "application/json", json.dumps(payload).encode())})
        _, r = self.parse(sha, "issuer")
        self.assertEqual(r["entries"][0]["leads"][0]["url"], file_url("2924-1234-ABCD"))
        payload["data"]["symbol"] = "ABC"
        sha = self.capture([self.entry(index, "issuer-index", scope, issuer_code="AR3")],
                           {index: self.response(index, "application/json", json.dumps(payload).encode())})
        self.assertEqual(self.parse(sha, "wrong-issuer")[1]["entries"][0]["status"], "CATALOGUE_INVALID")

    def test_native_non_catalogue_body_cannot_produce_leads(self):
        sha = self.capture([self.entry(CKAN, "ckan", {"geo.example": ["/data/"]})],
                           {CKAN: self.response(CKAN, "application/json", b'{"success":false}')})
        result, receipt = self.parse(sha, "invalid")
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(receipt["entries"][0]["status"], "CATALOGUE_INVALID")
        self.assertFalse(receipt["entries"][0]["leads"])
