import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from au_ree_v3.public_source_intake import PLAN_SCHEMA, intake_public_sources
from au_ree_v3.sources import ContentStore, HttpResult, IntegrityError, public_access_restriction


PAGE = "https://publisher.example/catalogue"
SCRIPT = "https://publisher.example/catalogue.js"
OTHER = "https://government.example/public/report"
AT = "2026-12-01T01:02:03+00:00"
HTML = b"<!doctype html><html><body><script src='/catalogue.js'></script></body></html>"
JS = b"document.body.append(Object.assign(document.createElement('a'), {id: 'report', href: '/public.pdf'}))"


def response(url, status="FETCHED", http_status=200, mime="text/html", body=None):
    return HttpResult(status, url, AT, http_status, mime, body)


class PublicIntakeTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = self.root / "plan.json"
        self.store = ContentStore(self.root / "cas")

    def write_plan(self, *entries):
        self.plan.write_text(json.dumps({"schema": PLAN_SCHEMA, "entries": entries}))

    def http(self, url):
        return {"url": url, "publisher_reference": url, "transport": "http"}

    def browser(self, url=PAGE, resources=()):
        return {**self.http(url), "transport": "playwright", "ready_selector": "#report",
                "browser_resources": list(resources)}

    def capture(self, name="capture", **kwargs):
        return intake_public_sources(self.plan, self.store.root, self.root / name, **kwargs)

    def read(self, result):
        return json.loads(self.store.read(result["receipt_sha256"]))["entries"]

    def test_refusal_stops_host_before_renderer_or_additional_fetch(self):
        self.write_plan(self.browser(), self.http(PAGE + "/alt"), self.http(OTHER))
        renderer = Mock(side_effect=AssertionError("Access gate must be processed before rendering"))
        for status, code in (("HTTP_401", 401), ("HTTP_403", 403), ("HTTP_429", 429),
                             ("ACCESS_CHALLENGE", 200), ("TERMS_CONFIRMATION_REQUIRED", 200)):
            with self.subTest(status=status):
                fetch = Mock(side_effect=[response(PAGE, status, code), response(OTHER, body=b"public")])
                rows = self.read(self.capture(fetcher=fetch, renderer=renderer, pause=Mock()))
                self.assertEqual([row["status"] for row in rows],
                                 [status, "HOST_RESTRICTED_AFTER_RESPONSE", "FETCHED"])
                self.assertEqual([call.args[0] for call in fetch.call_args_list], [PAGE, OTHER])
                self.assertIsNone(rows[0]["response"]["sha256"])
        renderer.assert_not_called()

    def test_transient_retry_is_bounded_and_refused_redirect_is_never_followed(self):
        self.write_plan(self.http(PAGE))
        pause = Mock()
        fetch = Mock(side_effect=[response(PAGE, "HTTP_503", 503), response(PAGE, "HTTP_503", 503)])
        result = self.capture(fetcher=fetch, pause=pause)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(len(self.read(result)[0]["response"]["attempts"]), 2)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.kwargs, {"allow_redirects": False})
        pause.assert_called_once_with(1)

    def test_replay_validates_source_bytes_and_keeps_browser_output_separate(self):
        self.write_plan(self.browser(resources=[SCRIPT]))
        fetch = Mock(side_effect=[response(PAGE, body=HTML),
                                  response(SCRIPT, mime="application/javascript", body=JS)])
        rendered = b'<html><body><a id="report"></a></body></html>'

        def render(entry, raw, get_asset, timeout, limit):
            self.assertIsNone(get_asset(OTHER))
            self.assertEqual(get_asset(SCRIPT).payload, JS)
            self.assertEqual(get_asset(SCRIPT).payload, JS)
            return "RENDERED", rendered, {"chromium": "fixture"}

        result = self.capture(fetcher=fetch, renderer=render)
        row, = self.read(result)
        self.assertEqual(self.store.read(row["response"]["sha256"]), HTML)
        self.assertEqual(self.store.read(row["browser"]["dom_sha256"]), rendered)
        self.assertEqual(fetch.call_count, 2)
        offline = Mock(side_effect=AssertionError("Replay must be offline"))
        self.assertEqual(result, self.capture("replay", replay=result["receipt_sha256"], fetcher=offline,
                                              renderer=offline))
        self.store.path(row["resources"][SCRIPT]["sha256"]).write_bytes(b"changed")
        with self.assertRaises(IntegrityError):
            self.capture("corrupt", replay=result["receipt_sha256"], fetcher=offline)

    def test_blocks_non_publisher_browser_resources(self):
        self.write_plan(self.browser(resources=[OTHER]))
        with self.assertRaisesRegex(ValueError, "publisher host"):
            self.capture(fetcher=Mock(side_effect=AssertionError("Validation must precede network")))

    def test_multiple_challenge_titles(self):
        for title in ("Access Denied", "CAPTCHA", "Verify you are human", "Single Sign-On"):
            with self.subTest(title=title):
                page = f"<!doctype html><html><title>{title}</title></html>".encode()
                self.assertIsNotNone(public_access_restriction(page))

    @unittest.skipUnless(os.environ.get("AU_REE_PUBLIC_BROWSER"), "Chromium integration entry point")
    def test_chromium_executes_declared_javascript_without_browser_network(self):
        self.write_plan(self.browser(resources=[SCRIPT]))
        page = HTML.replace(b"</body>", b"<img src='https://government.example/undeclared'></body>")
        fetch = Mock(side_effect=[response(PAGE, body=page),
                                  response(SCRIPT, mime="application/javascript", body=JS)])
        result = self.capture(fetcher=fetch, chromium=(None if os.environ["AU_REE_PUBLIC_BROWSER"] == "1" else os.environ["AU_REE_PUBLIC_BROWSER"]))
        row, = self.read(result)
        self.assertEqual(row["status"], "RENDERED")
        dom = self.store.read(row["browser"]["dom_sha256"])
        self.assertIn(b'<a id="report" href="/public.pdf">', dom)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [PAGE, SCRIPT])
