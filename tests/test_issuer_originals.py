"""Verify publisher index scope, exact edition capture and offline readback."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.issuer_originals import acquire_issuer_pack
from au_ree_v3.issuer_publication import archive_index_url, file_url, index_url, parse_archive_index, parse_weblink_archive, weblink_archive_feed
from au_ree_v3.census_public_disclosures import _weblink_document_locator
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.sources import ContentStore, HttpResult, SCHEMA


PROFILE = Path(__file__).resolve().parents[1] / "config/research_profiles/au_ree_census_evidence_fill_v7.json"
FETCHED_AT = "2026-11-30T13:55:59+00:00"
KEY = "2924-03156076-6A1352797"
ARCHIVE = b"""<span class="searchperiod">Released between 01/01/2026 and 31/12/2026</span>
<table summary="Most recent company announcements"><caption>Announcements released as AR3</caption>
<tr><td>22/10/2026<br><span class="dates-time">8:30 am</span></td><td></td><td>
<a href="/asx/v2/statistics/displayAnnouncement.do?display=pdf&amp;idsId=03156076">
Koppamurra Project Quarterly Activities Report<br><span class="page">14 pages</span></a></td></tr></table>"""


class IssuerOriginalsTest(unittest.TestCase):
    def test_weblink_archive_binds_owner_year_and_original_request(self):
        root = "https://wcsecure.weblink.com.au/Clients/acdcmetals"
        frame = root + "/headlineContents.aspx?"
        html = f'<iframe src="{frame}"></iframe>'.encode()
        feed, account = weblink_archive_feed(html, frame, 2024)
        self.assertEqual(feed, root + "/HeadlineJsonP.aspx?numberHdPerPage=20&pageNumber=1&hdGroup=0&year=2024&searchWord=")
        with self.assertRaises(ValueError):
            weblink_archive_feed(html + html, frame, 2024)
        link = root.lower() + "/headline.aspx?headlineid=3657278"
        record = {"Symbol": "ADC", "HeadlineText": "2024 resource estimate update", "pdfLink": link,
                  "datetime": "/Date(1733179766000)/", "fileSize": 122}
        extra = {**record, "Symbol": "AR3"}
        text = "wl_headlinesFunction(" + json.dumps({"headlines": [record, extra]}) + ',{"totalHeadlines":2});'
        timezone = ZoneInfo("Asia/Taipei")
        records = parse_weblink_archive(text.encode(), "ADC", account, 2024, timezone)
        self.assertEqual(records, [{"url": link, "headline": record["HeadlineText"], "archive_day": "2024-12-03", "bytes": 122}])
        self.assertEqual(parse_weblink_archive(text.encode(), "ADC", account, 2023, timezone), [])
        with self.assertRaises(ValueError):
            parse_weblink_archive((text + "extraCallback();").encode(), "ADC", account, 2024, timezone)
        self.assertEqual(_weblink_document_locator({"url": link, "bytes": 122}, records), records[0])
        for change in ({"bytes": 123}, {"url": link + "0"}, {"same_url_predecessor_sha256": ["a" * 64]}):
            with self.assertRaises(ValueError):
                _weblink_document_locator({"url": link, "bytes": 122, **change}, records)
        search_frame = frame.replace(".com.au/", ".com.au:443/")
        search_feed, _ = weblink_archive_feed(f'<iframe src="{search_frame}"></iframe>'.encode(),
                                             search_frame, 2024, search="A & B")
        self.assertTrue(search_feed.endswith("&year=2024&search=A%20%26%20B"))
        extended = text[:-2] + ',{"maxYear":2026},{"minYear":2000});'
        self.assertEqual(parse_weblink_archive(extended.encode(), "ADC", account, 2024, timezone), records)
        with self.assertRaises(ValueError):
            parse_weblink_archive(extended.replace('"minYear":2000', '"minYear":"2000"').encode(),
                                  "ADC", account, 2024, timezone)

    def test_archive_observed_rows_preserve_kind_and_report_date(self):
        self.assertEqual(archive_index_url("AR3", 2026),
                         "https://www.asx.com.au/asx/v2/statistics/announcements.do?by=asxCode&asxCode=AR3&timeframe=Y&year=2026")
        self.assertEqual(parse_archive_index(ARCHIVE, "AR3", 2026), [{
            "document_id": "03156076", "archive_day": "2026-10-22", "headline": "Koppamurra Project Quarterly Activities Report",
        }])
        with self.assertRaisesRegex(ValueError, "requested company and year"):
            parse_archive_index(ARCHIVE, "ARU", 2026)
        with self.assertRaisesRegex(ValueError, "requested company and year"):
            parse_archive_index(ARCHIVE, "AR3", 2025)

    def test_issuer_pack_replays_exact_pdf_and_incomplete_index_without_network(self):
        profile = load_profile(PROFILE)
        projects = load_registry(profile.registry_path).projects
        target = next(p.project_id for p in projects if p.listing_code == "AR3")
        index = {"data": {"symbol": "AR3", "displayName": "Australian Rare Earths Ltd", "xid": "test",
                          "items": [{"documentKey": KEY, "date": "2026-10-22T04:15:00+00:00",
                                     "headline": "Koppamurra Project Quarterly Activities Report"}]}}
        pdf = b"%PDF-1.4\nsynthetic tests\n%%EOF"

        def fetcher(url, _method, _timeout, _max_bytes):
            if url == index_url("AR3"):
                return HttpResult("FETCHED", url, FETCHED_AT, 200, "application/json", json.dumps(index).encode())
            if url == file_url(KEY):
                return HttpResult("FETCHED", url, FETCHED_AT, 200, "application/pdf", pdf)
            # An actual live run would skip the other URLs on this restricted host.
            if url.startswith(archive_index_url("ABX", 2026).split("?")[0]):
                return HttpResult("HTTP_403", url, FETCHED_AT, 403)
            return HttpResult("HTTP_404", url, FETCHED_AT, 404)

        with TemporaryDirectory() as work, patch(
            "au_ree_v3.documents.pdf_pages", return_value=("Australian Rare Earths Ltd (ASX: AR3)\n"
                                                           "Koppamurra Project quarterly activities.",),
        ), patch("au_ree_v3.documents.pdf_parser_version", return_value="fixture"):
            root = Path(work)
            manifest = root / "baseline.json"
            manifest.write_text(json.dumps({"schema": SCHEMA, "profile_id": profile.profile_id,
                                            "cutoff": profile.research_cutoff.isoformat(),
                                            "timezone": profile.timezone.key, "events": [], "editions": []}))
            pack = acquire_issuer_pack(PROFILE, manifest, root / "live", store=root / "cas", fetcher=fetcher)
            report = next(row for row in pack["projects"] if row["project_id"] == target)
            self.assertEqual(pack["counts"]["projects"], 93)
            self.assertEqual(report["status"], "HAS_ELIGIBLE_NAMED_ORIGINAL")
            self.assertEqual(report["additional_originals"][0]["public_on"], "2026-10-22")
            self.assertEqual(report["indexes"][0]["coverage"], "NOT_ATTESTED_FOR_ABSENCE")
            self.assertGreater(pack["counts"]["requests"]["HOST_RESTRICTED_AFTER_RESPONSE"], 1)
            self.assertEqual(ContentStore(root / "cas").read(sha256(pdf).hexdigest()), pdf)
            def unavailable(*_args):
                self.fail("Offline issuer pack attempted network")
            replay = acquire_issuer_pack(PROFILE, manifest, root / "replay", store=root / "cas",
                                         replay_pack=root / "live/issuer_current_pack_v1.json", fetcher=unavailable)
            self.assertEqual(pack, replay)
            self.assertEqual((root / "live/source_manifest.json").read_bytes(), (root / "replay/source_manifest.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
