from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from au_ree_v3.public_catalogue_walk import walk_public_catalogues
from au_ree_v3.public_source_intake import PLAN_SCHEMA
from au_ree_v3.sources import ContentStore, HttpResult


INDEX = "https://publisher.example/news/index"
NEXT = "https://publisher.example/news/next"
DENIED = "https://publisher.example/news/no"
PDF = "https://publisher.example/news/estimate.pdf"
OUTSIDE = "https://other.example/news/extra"
ROBOTS = "https://publisher.example/robots.txt"
AT = "2026-12-01T00:00:00+00:00"


@unittest.skipUnless(find_spec("scrapling"), "Scrapling source-discovery extra")
class PublicWalkTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ContentStore(self.root / "cas")
        self.plan = self.root / "plan.json"

    def seed(self, *urls):
        self.plan.write_text(json.dumps({"schema": PLAN_SCHEMA, "entries": [
            {"url": url, "publisher_reference": url, "transport": "http",
             "catalogue": {"adapter": "html", "selector": "a",
                           "destinations": {"publisher.example": ["/news/"], "other.example": ["/news/"]}}}
            for url in urls]}))

    @staticmethod
    def fetch(url, *_args, **_kwargs):
        if url == ROBOTS:
            return HttpResult("HTTP_404", url, AT, 404)
        if url == DENIED:
            return HttpResult("HTTP_403", url, AT, 403)
        links = [NEXT, PDF, OUTSIDE] if url == INDEX else [INDEX]
        body = "<html>" + "".join(f'<a href="{link}">Report</a>' for link in links) + "</html>"
        return HttpResult("FETCHED", url, AT, 200, "text/html", body.encode())

    def test_bounded_crawl_and_replay(self):
        self.seed(INDEX)
        out = self.root / "out"
        fetch = Mock(side_effect=self.fetch)
        result = walk_public_catalogues(self.plan, self.store.root, out, max_depth=3, min_interval=0, fetcher=fetch)
        urls = [call.args[0] for call in fetch.call_args_list]
        self.assertEqual(urls, [ROBOTS, INDEX, ROBOTS, NEXT])
        self.assertNotIn(OUTSIDE, urls)
        self.assertNotIn(PDF, urls)
        self.assertEqual(result["pages"], 2)
        offline = Mock(side_effect=AssertionError("Verified walk must replay offline"))
        self.assertEqual(result, walk_public_catalogues(self.plan, self.store.root, self.root / "replay",
                         max_depth=3, min_interval=0, replay=result["receipt_sha256"], fetcher=offline))
        self.assertEqual(result, walk_public_catalogues(self.plan, self.store.root, out, max_depth=3,
                         min_interval=0, resume=True, fetcher=offline))
        offline.assert_not_called()

    def test_later_refusal_stops_discovered_pages(self):
        self.seed(INDEX, DENIED)
        fetch = Mock(side_effect=self.fetch)
        result = walk_public_catalogues(self.plan, self.store.root, self.root / "out", min_interval=0, fetcher=fetch)
        self.assertEqual(result["pages"], 2)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [ROBOTS, INDEX, DENIED])
