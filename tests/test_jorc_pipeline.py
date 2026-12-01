import csv
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from au_ree_v3.asx_jorc import load_tickers, run_jorc_pipeline
from au_ree_v3.issuer_publication import file_url, recent_index_url
from au_ree_v3.jorc_reports import parse_jorc_report
from au_ree_v3.sources import ContentStore, HttpResult


PROFILE = Path("config/research_profiles/au_ree_census_evidence_fill_v14.json")
PROJECT = "AU-1345edd8165c10930e94"
AT = "2026-12-01T00:00:00+00:00"
DAY = "2026-12-01"


def text(x, y, value, size=9):
    escaped = value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({escaped}) Tj ET"


def grid(xs, y, rows, step=28):
    lower = y - len(rows) * step
    lines = [f"{x} {lower} m {x} {y} l S" for x in xs]
    lines.extend(f"{xs[0]} {top} m {xs[-1]} {top} l S" for top in range(y, lower - 1, -step))
    lines.extend(text(x + 5, y - i*step - 16, cell, 8) for i, row in enumerate(rows) for x, cell in zip(xs, row))
    return lines


def write_pdf(pages):
    ids = [4 + 2*i for i in range(len(pages))]
    listing = " ".join(f"{i} 0 R" for i in ids)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {len(ids)} /Kids [{listing}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for page_id, lines in zip(ids, pages, strict=True):
        body = "\n".join(lines).encode("ascii") + b"\n"
        objects.extend([f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R >>".encode(),
                        f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"endstream"])
    result = bytearray(b"%PDF-1.4\n")
    positions = []
    for n, body in enumerate(objects, 1):
        positions.append(len(result))
        result.extend(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    result.extend(b"".join(f"{line:010d} 00000 n \n".encode() for line in positions))
    result.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(result)


RESOURCE = [
    text(45, 765, "Nolans has 12.50 Mt @ 2.10% TREO"),
    text(45, 747, "Competent Person: Dr Jane Example"),
    text(45, 680, "Table 1: Mineral Resource Estimate"),
    *grid((45, 160, 280, 400, 550), 650, [
        ("Class", "Tonnage (Mt)", "TREO (%)", "NdPr (%)"),
        ("Measured", "12.50", "2.10", "0.40"),
        ("Indicated", "8.50", "1.90", "0.35"),
        ("Inferred", "6.25", "1.30", "0.30"),
    ]),
    text(45, 425, "Table 2: Ore Reserve"),
    *grid((45, 160, 280, 400, 550), 395, [
        ("Class", "Tonnage (Mt)", "TREO (%)", "NdPr (%)"),
        ("Proved", "9.10", "1.91", "0.35"),
        ("Probable", "3.05", "1.55", "0.31"),
    ]),
]
SAMPLING = [
    text(45, 765, "JORC Code 2012 Edition - Table 1"),
    text(45, 746, "Section 1 Sampling Techniques and Data"),
    *grid((45, 195, 365, 595), 710, [
        ("Criteria", "JORC Code explanation", "Commentary"),
        ("Sampling techniques", "Code asks about representativity", "Test samples weighed in the field."),
        ("Drilling techniques", "Code asks how holes were drilled", "Diamond core was logged."),
    ]),
]
METALLURGY = [
    text(45, 765, "Section 3 Estimation and Reporting of Mineral Resources"),
    *grid((45, 195, 365, 595), 730, [
        ("Criteria", "JORC Code explanation", "Commentary"),
        ("Cut-off parameters", "Code says discuss cutoff", "The cutoff used was 500 ppm TREO."),
        ("Metallurgical factors or assumptions", "Code example says 99% recovery", "Leach recovery was 81%; acid consumption 22 kg/t."),
    ]),
]
PDF = write_pdf((RESOURCE, SAMPLING, METALLURGY))


def response(url, mime, data):
    return HttpResult("FETCHED", url, AT, 200, mime, data)


def index(code, items):
    return json.dumps({"data": {"symbol": code, "displayName": code, "xid": "fixture", "items": items}}).encode()


class JorcPipelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = ContentStore(self.root / "cas")

    def test_multi_page_jorc_sections_and_resources_remain_distinct(self):
        result = parse_jorc_report(PDF, sha256(PDF).hexdigest())
        self.assertEqual(result["physical_pages"], 3)
        self.assertEqual(result["headline_metrics"][0]["treo_grade"], "2.10")
        self.assertEqual(result["competent_person_candidates"][0]["name"], "Dr Jane Example")
        classes = {(row["table_kind"], row["category"]) for row in result["resource_rows"]}
        self.assertIn(("MINERAL_RESOURCE", "MEASURED_ONLY"), classes)
        self.assertIn(("ORE_RESERVE", "PROVED"), classes)
        notes = {(row["criterion"], row["physical_page"]): row for row in result["table_1_sections"]}
        self.assertIn(("sampling_techniques", 2), notes)
        self.assertIn(("drilling_techniques", 2), notes)
        metallurgy = notes["metallurgical_factors", 3]
        self.assertEqual(metallurgy["section"], 3)
        self.assertIn("81%", metallurgy["commentary"])
        self.assertNotIn("99%", metallurgy["commentary"])
        self.assertEqual(metallurgy["technical_mentions"]["acid_consumption"], ["acid consumption 22 kg/t"])

    def test_mineral_assemblage_preserves_original_units_without_treo_roles(self):
        rows = [
            text(45, 765, "Table 1: Mineral Resource Estimate"),
            text(300, 730, "Mineral Assemblage in HM2"),
            text(150, 710, "Resource"), text(225, 710, "HM"), text(300, 710, "Monazite"),
            text(375, 710, "Xenotime"),
            text(150, 690, "Mt"), text(225, 690, "%"), text(300, 690, "%"), text(375, 690, "%"),
            text(45, 670, "Total3"), text(150, 670, "440"), text(225, 670, "4.7"),
            text(300, 670, "2.2"), text(375, 670, "0.5"),
            text(45, 640, "Notes:"),
            text(45, 625, "1. Reported at a cut-off grade of 1.0% HM"),
            text(45, 600, "Total3"), text(150, 600, "999"), text(225, 600, "99"),
            text(300, 600, "99"), text(375, 600, "99"),
        ]
        reserve = [text(45, 765, "Table 1: Ore Reserve"), *rows[1:]]
        content = write_pdf((rows, reserve))
        original = parse_jorc_report(content, sha256(content).hexdigest())
        mineral, = original["resource_rows"]
        self.assertEqual(mineral["physical_page"], 1)
        self.assertEqual(mineral["category"], "TOTAL")
        self.assertEqual(mineral["material_context"], "HEAVY_MINERAL_ASSEMBLAGE")
        self.assertEqual([(cell["text"], cell["unit"], cell["role"]) for cell in mineral["cells"]],
                         [("440", "Mt", None), ("4.7", "%", None), ("2.2", "%", None), ("0.5", "%", None)])
        self.assertIn("1.0% HM", mineral["material_and_cutoff_notes"][0]["text"])
        self.assertEqual(original["headline_metrics"], [])

    def test_native_continuation_uses_the_issuer_column(self):
        original = write_pdf(([
            text(45, 765, "JORC Code 2012 Edition - Table 1"),
            text(45, 746, "Section 1 Sampling Techniques and Data"),
            text(45, 710, "Criteria"), text(350, 710, "Commentary"),
            text(45, 690, "Sampling"), text(170, 690, "Code instruction"),
            text(350, 690, "Representative sample A."),
            text(45, 676, "techniques"), text(170, 676, "More code"),
            text(350, 676, "It was collected in the field."),
            text(45, 660, "Drilling techniques"), text(170, 660, "Code information"),
            text(350, 660, "Diamond methods."),
        ],))
        report = parse_jorc_report(original, sha256(original).hexdigest())
        sample = next(row for row in report["table_1_sections"] if row["criterion"] == "sampling_techniques")
        self.assertEqual(sample["commentary"], "Representative sample A. It was collected in the field.")
        self.assertIn("native commentary lines", sample["locator"])

    def test_frozen_cas_export_is_repeatable_and_never_fetches(self):
        original = self.store.put(PDF)
        manifest = self.root / "source_manifest.json"
        manifest.write_text(json.dumps({"schema": "fresh-source-manifest-v1", "editions": [
            {"sha256": original, "kind": "pdf", "url": "https://issuer.example/report.pdf", "project_ids": [PROJECT],
             "publication_date": "2026-11-27", "title": "=HYPERLINK(\"unsafe\")"},
            {"sha256": "a"*64, "kind": "pdf", "url": "https://issuer.example/missing.pdf", "project_ids": [PROJECT]},
        ]}))
        def no_fetch(*args, **kwargs):
            self.fail("Offline source replay attempted a request")
        first, second = self.root / "first", self.root / "second"
        calls = [run_jorc_pipeline(PROFILE, self.store.root, dest, codes=["ARU"], limit=2, as_of=DAY,
                                   source_manifest=manifest, fetcher=no_fetch) for dest in (first, second)]
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0]["captured_entries"], 1)
        for file in ("ree_jorc_manifest.json", "ree_jorc_tables.csv", "ree_table1_metallurgy.csv"):
            self.assertEqual((first/file).read_bytes(), (second/file).read_bytes())
        report = json.loads((first/"ree_jorc_manifest.json").read_bytes())
        self.assertEqual({item["screen"] for item in report["documents"]}, {"parsed", "missing-or-invalid-original"})
        with (first/"ree_table1_metallurgy.csv").open(newline="") as stream:
            self.assertTrue(next(csv.DictReader(stream))["title"].startswith("'="))

    def test_anonymous_json_uses_direct_urls_or_document_keys(self):
        official = recent_index_url("ARU")
        empty = recent_index_url("LYC")
        key = "2924-123456-6A1234567"
        from_key = file_url(key)
        direct = "https://announcements.asx.com.au/asxpdf/20261130/pdf/example.pdf"
        urls = []

        def fetch(url, *_args, **_options):
            urls.append(url)
            if url.endswith("/robots.txt"):
                return HttpResult("HTTP_404", url, AT, 404)
            if url == official:
                return response(url, "application/json", index("ARU", [
                    {"documentKey": key, "date": AT, "headline": "Nolans Mineral Resource"},
                    {"url": direct, "documentReleaseDate": "2026-11-30T00:00:00+00:00", "headline": "Nolans PFS"},
                    {"documentKey": "2924-222222-6A7654321", "date": "2027-01-01T00:00:00+00:00",
                     "headline": "Future Ore Reserve"},
                    {"url": "https://publisher.example/invalid.pdf", "date": AT, "headline": "JORC"},
                    {"documentKey": "2924-333333-6A0000000", "date": AT, "headline": "Appendix 3Y"},
                ]))
            if url == empty:
                return response(url, "application/json", index("LYC", []))
            if url in {from_key, direct}:
                return response(url, "application/pdf", PDF)
            self.fail(url)

        result = run_jorc_pipeline(PROFILE, self.store.root, self.root/"online", codes=["ARU", "LYC"],
                                   limit=2, as_of=DAY, fetcher=fetch, request_interval=0)
        self.assertEqual(result["captured_entries"], 2)
        self.assertEqual([url for url in urls if not url.endswith("/robots.txt")], [official, empty, from_key, direct])
        manifest = json.loads((self.root/"online/ree_jorc_manifest.json").read_bytes())
        self.assertEqual(manifest["ticker_coverage"]["LYC"]["official_json_leads"], 0)
        self.assertEqual({row["published_on"] for row in manifest["documents"]}, {"2026-12-01", "2026-11-30"})

    def test_html_skips_pdf_and_other_public_documents_continue(self):
        official = recent_index_url("ARU")
        key = "2924-123456-6A1234567"
        pdf_url = file_url(key)
        html_url = file_url("2924-222222-6A7654321")
        html = b"<html><form><button>Agree and proceed</button></form></html>"
        attempts = []

        def fetch(url, method, *_args, **_options):
            attempts.append((method, url))
            if url.endswith("/robots.txt"):
                return HttpResult("HTTP_404", url, AT, 404)
            if url == official:
                return response(url, "application/json", index("ARU", [
                    {"url": html_url, "date": AT, "headline": "JORC Update"},
                    {"documentKey": key, "date": AT, "headline": "Nolans Mineral Resource"},
                ]))
            if url == html_url:
                return response(url, "text/html", html)
            if url == pdf_url:
                return response(url, "application/pdf", PDF)
            self.fail(url)

        out = self.root / "mixed-content"
        with self.assertLogs("au_ree_v3.asx_jorc", "WARNING") as warnings:
            result = run_jorc_pipeline(PROFILE, self.store.root, out, codes=["ARU"], limit=2, as_of=DAY,
                                       fetcher=fetch, request_interval=0)
        self.assertEqual(result["captured_entries"], 1)
        self.assertIn("non-PDF announcement", warnings.output[0])
        self.assertEqual(set(method for method, _ in attempts), {"GET"})
        self.assertEqual([url for _, url in attempts if not url.endswith("/robots.txt")], [official, html_url, pdf_url])
        manifest = json.loads((out/"ree_jorc_manifest.json").read_bytes())
        rejected, accepted = manifest["documents"]
        self.assertEqual((rejected["download_status"], rejected["source_sha256"]), ("MIME_MISMATCH", None))
        self.assertEqual(self.store.read(accepted["source_sha256"]), PDF)
        self.assertFalse(self.store.path(sha256(html).hexdigest()).exists())

    @unittest.skipUnless(all(find_spec(name) for name in ("httpx", "patchright", "curl_cffi")), "Live JORC extras")
    def test_configured_async_clients_read_json_and_pdf_without_session_cookies(self):
        import httpx
        from scrapling.fetchers import AsyncFetcher

        key = "2924-123456-6A1234567"
        other_key = "2924-222222-6A7654321"
        requests = []

        async def catalogue(url, **options):
            self.assertFalse(options["stealthy_headers"])
            self.assertIsNone(options["impersonate"])
            self.assertTrue(options["discard_cookies"])
            if url.endswith("/robots.txt"):
                return SimpleNamespace(status=404, headers={}, url=url)
            self.assertEqual(url, recent_index_url("ARU"))
            body = index("ARU", [{"headline": title, "documentKey": document_key, "date": AT}
                                 for title, document_key in (("Nolans DFS", key), ("Metallurgical results", other_key))])
            self.assertEqual(options["content_callback"](body), len(body))
            return SimpleNamespace(status=200, url=url, headers={"content-type": "application/json"})

        def document(request):
            self.assertEqual(request.method, "GET")
            self.assertNotIn("cookie", request.headers)
            requests.append(str(request.url))
            return httpx.Response(200, headers={"content-type": "application/pdf", "set-cookie": "test=ignored; Path=/"},
                                  stream=httpx.ByteStream(PDF))

        client = httpx.AsyncClient(transport=httpx.MockTransport(document))
        output = self.root / "real-adapters"
        with (patch.object(AsyncFetcher, "get", new_callable=AsyncMock, side_effect=catalogue) as capture,
              patch("httpx.AsyncClient", return_value=client)):
            result = run_jorc_pipeline(PROFILE, self.store.root, output, codes=["ARU"], limit=2, as_of=DAY, request_interval=0)
        self.assertEqual(result["captured_entries"], 2)
        self.assertEqual(capture.await_count, 3)  # robots for each stage and one catalogue
        self.assertEqual(requests, [file_url(other_key), file_url(key)])
        self.assertTrue(client.is_closed)

    def test_restricted_publisher_stays_blocked(self):
        from unittest.mock import Mock

        robots = "https://asx.api.markitdigital.com/robots.txt"
        fetch = Mock(return_value=HttpResult("HTTP_403", robots, AT, 403))
        result = run_jorc_pipeline(PROFILE, self.store.root, self.root/"online", codes=["ARU", "LYC"],
                                   as_of=DAY, fetcher=fetch, request_interval=0)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual([c.args[0] for c in fetch.call_args_list], [robots])

    def test_successful_locator_survives_a_later_publisher_restriction(self):
        accepted, denied, untouched = (recent_index_url(code) for code in ("ARU", "LYC", "ILU"))
        key = "2924-123456-6A1234567"
        requests = []

        def fetch(url, *_args, **_options):
            requests.append(url)
            if url.endswith("/robots.txt"):
                return HttpResult("HTTP_404", url, AT, 404)
            if url == accepted:
                return response(url, "application/json", index("ARU", [
                    {"documentKey": key, "date": AT, "headline": "Nolans Mineral Resource"},
                ]))
            if url == denied:
                return HttpResult("HTTP_403", url, AT, 403)
            self.fail(url)

        out = self.root / "mixed"
        result = run_jorc_pipeline(PROFILE, self.store.root, out, codes=["ARU", "LYC", "ILU"],
                                   as_of=DAY, fetcher=fetch, request_interval=0)
        manifest = json.loads((out / "ree_jorc_manifest.json").read_bytes())
        retained, = manifest["ticker_coverage"]["ARU"]["official_public_locators"]
        self.assertEqual((retained["url"], retained["state"]), (file_url(key), "locator-only"))
        self.store.read(retained["catalogue"]["source_sha256"])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertNotIn(untouched, requests)
        self.assertNotIn(file_url(key), requests)

    def test_ticker_file_and_invalid_limit(self):
        self.assertEqual(load_tickers("aru,LYC,ARU", Path("missing")), ["ARU", "LYC"])
        self.assertEqual(len(load_tickers(None, Path("config/ree_tickers.txt"))), 13)
        with self.assertRaises(ValueError):
            run_jorc_pipeline(PROFILE, self.store.root, self.root, codes=["ARU"], limit=21)
