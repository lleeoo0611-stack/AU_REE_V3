from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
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

    def test_extended_download_timeout_is_bounded_and_recorded_for_replay(self):
        self.write_plan(self.http(PAGE))
        fetch = Mock(return_value=response(PAGE, body=HTML))
        captured = self.capture(timeout=120, fetcher=fetch)
        raw = json.loads(self.store.read(captured["receipt_sha256"]))
        self.assertEqual(raw["execution"]["timeout_seconds"], 120)
        self.assertEqual(fetch.call_args.args[2], 120)
        self.assertEqual(self.store.read(raw["entries"][0]["response"]["sha256"]), HTML)
        offline = Mock(side_effect=AssertionError("Replay must be offline"))
        self.assertEqual(self.capture("replay", replay=captured["receipt_sha256"], fetcher=offline), captured)
        for invalid in (0, 181):
            with self.assertRaisesRegex(ValueError, "Source intake timeout"):
                self.capture("invalid", timeout=invalid, fetcher=offline)
        offline.assert_not_called()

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

    def test_scheduler_stops_each_host_and_checkpoint_resumes_without_refetching(self):
        blocked, pending = PAGE + "/blocked", PAGE + "/later"
        self.write_plan(self.http(pending), {**self.http(blocked), "priority": 0}, self.http(OTHER))
        simultaneous = Barrier(2)

        def fetch(url, *_args, **_kwargs):
            if url == pending:
                self.fail("Must stop the host after a rate-limit response")
            simultaneous.wait(timeout=3)
            if url == blocked:
                return response(url, "HTTP_429", 429)
            return response(url, body=b"independent")

        first = self.capture(workers=2, checkpoint=True, fetcher=fetch)
        rows = self.read(first)
        self.assertEqual([r["status"] for r in rows], ["HOST_RESTRICTED_AFTER_RESPONSE", "HTTP_429", "FETCHED"])
        marker = json.loads((self.root / "capture/public_source_intake_checkpoint.json").read_bytes())
        offline = Mock(side_effect=AssertionError("Completed rows must be read back offline"))
        continued = self.capture("resumed", workers=2, resume=marker["checkpoint_sha256"], fetcher=offline)
        self.assertEqual(first, continued)
        offline.assert_not_called()
        with self.assertRaisesRegex(ValueError, "execution policy changed"):
            self.capture("changed", workers=1, resume=marker["checkpoint_sha256"], fetcher=offline)

    def test_interrupted_batch_preserves_completed_original(self):
        after = PAGE + "/next"
        self.write_plan(self.http(PAGE), self.http(after))
        captured = Mock(side_effect=[response(PAGE, body=b"first"), RuntimeError("interrupted")])
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.capture(checkpoint=True, fetcher=captured)
        marker = json.loads((self.root / "capture/public_source_intake_checkpoint.json").read_bytes())
        self.assertEqual(marker["entries"], 1)
        fetch = Mock(return_value=response(after, body=b"next"))
        rows = self.read(self.capture("resume", resume=marker["checkpoint_sha256"], fetcher=fetch))
        self.assertEqual([r["url"] for r in rows], [PAGE, after])
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [after])
        self.assertEqual(self.store.read(rows[0]["response"]["sha256"]), b"first")

    @unittest.skipUnless(find_spec("scrapling"), "Scrapling source-discovery extra")
    def test_only_missing_public_dom_uses_declared_browser(self):
        self.write_plan({**self.browser(), "render_if_missing": True})
        renderer = Mock(return_value=("RENDERED", b'<html><a id="report"></a></html>', {"chromium": "test"}))
        static = response(PAGE, body=b'<html><a id="report" href="/report.pdf"></a></html>')
        direct = self.capture(fetcher=Mock(return_value=static), renderer=renderer)
        self.assertEqual(self.read(direct)[0]["routing"], "ready-in-http")
        renderer.assert_not_called()
        late = self.capture(fetcher=Mock(return_value=response(PAGE, body=HTML)), renderer=renderer)
        self.assertEqual(self.read(late)[0]["routing"], "declared-browser-fallback")
        renderer.assert_called_once()

    def test_transient_retry_backoff_stops_on_permanent_failure(self):
        self.write_plan(self.http(PAGE))
        pause = Mock()
        fetch = Mock(side_effect=[response(PAGE, "TIMEOUT", None), response(PAGE, "HTTP_503", 503),
                                  response(PAGE, "HTTP_404", 404)])
        rows = self.read(self.capture(fetcher=fetch, pause=pause, retry_attempts=4))
        self.assertEqual([c.args[0] for c in pause.call_args_list], [1, 2])
        self.assertEqual(rows[0]["status"], "HTTP_404")

    @unittest.skipUnless(os.environ.get("AU_REE_PUBLIC_BROWSER"), "Chromium integration entry point")
    def test_declared_load_more_is_bounded_and_offline(self):
        page = (b'<!doctype html><html><body><button id="more" type="button" onclick="'
                b"document.body.append(Object.assign(document.createElement('a'), {className: 'report', href: '/pdf'}))"
                b'">More</button></body></html>')
        self.write_plan({**self.browser(), "ready_selector": ".report",
                         "load_more": {"button_selector": "#more", "max_clicks": 2}})
        executable = None if os.environ["AU_REE_PUBLIC_BROWSER"] == "1" else os.environ["AU_REE_PUBLIC_BROWSER"]
        fetch = Mock(return_value=response(PAGE, body=page))
        result = self.capture(fetcher=fetch, chromium=executable)
        row, = self.read(result)
        self.assertEqual(self.store.read(row["browser"]["dom_sha256"]).count(b'class="report"'), 2)
        fetch.assert_called_once()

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
