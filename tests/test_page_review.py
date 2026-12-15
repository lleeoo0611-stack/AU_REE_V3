"""No live service, credentials, project data or inference weights required."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.sources import ContentStore
from research.census_recovery import page_review as reader
from research.census_recovery.table_alignment import proposals
from test_table_alignment import fixture


def response(proposal, **overrides):
    content = [dict(type="output_text", text=json.dumps(proposal))]
    message = dict(type="message", role="assistant", status="completed", content=content)
    return as_json(dict(model=reader.MODEL, output=[message], status="completed") | overrides)


@unittest.skipUnless(find_spec("pydantic") and find_spec("httpx"), "optional page reader")
class PageReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ContentStore(Path(tmp.name))
        self.packet = fixture() | dict(png=digest(b"png"))
        self.ref = digest(as_json(self.packet))
        self.body = reader.request_body(self.packet, b"png")
        self.proposal = dict(packet=self.ref, pointers=list(proposals(self.packet)),
                             spans=[dict(role="treo_grade", start=6, end=6)])

    def test_no_grid_uses_native_words_only(self):
        packet = self.packet | dict(tables=[])
        proposal = self.proposal | dict(packet=digest(as_json(packet)), pointers=[])
        result = reader.decode(packet, response(proposal))
        self.assertFalse(result["projection_allowed"])
        self.assertEqual(result["locators"][0]["quote"], "1,200")
        self.assertEqual(result["rows"], [])
        with self.assertRaises(ValueError):
            reader.request_body(packet, b"other")

    def test_offline_by_default_and_pinned_replay(self):
        args = SimpleNamespace(send=None, replay=None, workspace=None, cache=self.store.root, packet=None,
                               bundle=Path(__file__), sha256="x")
        row = dict(source="a"*64, page=4, packet=self.ref)
        fake = [(row, self.packet, b"png", {}, {})]
        with patch.object(reader.alignment, "read_bundle", return_value=({}, {})), \
                patch.object(reader.alignment, "verified_pages", return_value=fake) as pages, \
                patch.object(reader, "post", return_value=response(self.proposal)) as send:
            offline, = reader.review(args)
            send.assert_not_called()
            self.assertTrue(pages.call_args.kwargs["cue_only"])
            args.packet, args.send = self.ref, offline["request"]
            first, = reader.review(args)
            self.assertEqual(first, next(reader.review(args)))
            args.send, args.replay = None, first["receipt"]
            self.assertEqual(first, next(reader.review(args)))
            send.assert_called_once_with(self.body)
        record = json.loads(self.store.read(first["shadow"]))
        self.assertFalse(record["projection_allowed"])
        self.assertEqual(record["rows"][0][0], "mass intervals intersect")
        self.assertEqual(record["rows"][0][1]["quantities"]["grade"]["raw"], "1,200")
        with self.assertRaises(ValueError):
            reader.review_capture(self.packet, self.body+b" ", self.store, args.replay)
        original = json.loads(self.store.read(args.replay))["response"]
        self.store.path(original).write_bytes(b"{}")
        with self.assertRaises(ValueError):
            reader.review_capture(self.packet, self.body, self.store, args.replay)

    def test_untrusted_output(self):
        span, = self.proposal["spans"]
        pointer, = self.proposal["pointers"]
        invalid = [dict(packet="1"*64), dict(pointers=[pointer | dict(grade=5)]),
                   dict(spans=[span, span]), dict(value=999), dict(spans=[span | dict(start=True)])]
        for changes in (dict(end=999), dict(start=-1), dict(end=4), dict(start=5),
                        dict(start=4,end=4), dict(quote="forgery"), dict(role="official")):
            invalid.append(dict(spans=[span | changes]))
        for change in invalid:
            with self.assertRaises(ValueError):
                reader.decode(self.packet, response(self.proposal | change))
        for env in (dict(model="other"), dict(status="incomplete"), dict(output=[]), dict(output=[{}])):
            with self.assertRaises(ValueError):
                reader.decode(self.packet, response(self.proposal, **env))

    def test_rejected_result_cached_for_diagnosis(self):
        with patch.object(reader, "post", return_value=response(self.proposal, status="incomplete")):
            ref = reader.capture(self.store, self.body, digest(self.body))
        self.assertTrue(reader.review_capture(self.packet, self.body, self.store, ref)["rejected"])

    def test_bound_request_no_redirect_no_retry(self):
        import httpx

        token = "fake-private-credential"
        data = json.loads(self.body)
        self.assertTrue(data["text"]["format"]["strict"])
        self.assertFalse(data["store"])
        self.assertEqual([p["type"] for p in data["input"][0]["content"]], ["input_text", "input_image"])
        failure = httpx.Response(429, json={"error":{"code":"insufficient_quota","message":token}})
        with patch.dict(os.environ, {"OPENAI_API_KEY":token}), patch.object(httpx, "post", return_value=failure) as post:
            with self.assertRaises(ValueError):
                reader.capture(self.store, self.body, "0"*64)
            post.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "^provider HTTP 429 insufficient_quota$"):
                reader.capture(self.store, self.body, digest(self.body))
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.args, ("https://api.openai.com/v1/responses",))
            self.assertFalse(post.call_args.kwargs["follow_redirects"])
            self.assertNotIn(token.encode(), post.call_args.kwargs["content"])
            self.assertFalse((self.store.root/"objects").exists())
