from importlib.util import find_spec
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from au_ree_v3.scrapling_http import fetch_scrapling, runtime


PAGE = "https://publisher.example/reports"


class FakeCurlError(OSError):
    def __init__(self, code):
        self.code = code


class ScraplingHTTPTests(unittest.TestCase):
    def fetch(self, status, headers, chunks, maximum=4096):
        abort = 0xFFFFFFFF

        def get(url, **options):
            self.assertEqual(url, PAGE)
            self.assertIsNone(options["impersonate"])
            self.assertFalse(options["stealthy_headers"])
            self.assertFalse(options["follow_redirects"])
            self.assertTrue(options["discard_cookies"])
            self.assertEqual(options["retries"], 1)
            for body in chunks:
                outcome = options["content_callback"](body)
                if outcome == abort:
                    raise FakeCurlError(23)
                self.assertEqual(outcome, len(body))
            return SimpleNamespace(url=url, status=status, headers=headers)

        with patch("au_ree_v3.scrapling_http.runtime", return_value=(
                SimpleNamespace(get=get), FakeCurlError, abort, {})):
            return fetch_scrapling(PAGE, "GET", 5, maximum)

    def test_body_and_validation(self):
        body = b"%PDF-1.7\noriginal"
        raw = self.fetch(200, {"content-type": "application/pdf", "content-length": str(len(body))}, [body])
        self.assertEqual((raw.status, raw.payload, raw.response_mime), ("FETCHED", body, "application/pdf"))
        self.assertEqual(self.fetch(200, {"content-length": "99"}, [body]).status, "INCOMPLETE_RESPONSE")
        self.assertEqual(self.fetch(200, {"content-encoding": "gzip"}, [body]).status, "UNSUPPORTED_CONTENT_ENCODING")
        self.assertEqual(self.fetch(200, {}, [b"a" * 25, b"b" * 10], maximum=30).status, "RESPONSE_TOO_LARGE")

    def test_restrictions_and_redirect_metadata(self):
        self.assertEqual(self.fetch(200, {}, [b"<!doctype html><html><title>CAPTCHA</title>"]).status, "ACCESS_CHALLENGE")
        limited = self.fetch(429, {"retry-after": "300"}, [])
        self.assertEqual((limited.status, limited.headers), ("HTTP_429", {"retry-after": "300"}))
        redirected = self.fetch(302, {"location": "/latest?token=example"}, [])
        self.assertEqual(redirected.status, "SOURCE_POLICY_RESTRICTED")
        self.assertEqual(redirected.headers["location"], "https://publisher.example/latest")

    @unittest.skipUnless(find_spec("patchright") and find_spec("curl_cffi"), "Scrapling HTTP extra")
    def test_pinned_optional_transport_imports(self):
        self.assertEqual(runtime()[-1], {"name": "scrapling-http", "scrapling": "0.5.2", "curl_cffi": "0.17.0"})
