"""Only exact frozen event bytes can restore an acquisition receipt."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.contracts import canonical_json
from au_ree_v3.source_readback import restore_event_receipts, restore_source_readback
from au_ree_v3.sources import ContentStore


class SourceReadbackTests(unittest.TestCase):
    def test_event_bytes_match_pinned_receipt_and_repeat_is_idempotent(self):
        event = {"schema": "public-response-capture-v1", "sha256": "a" * 64, "acquired_at": "2026-10-03T08:00:00+00:00"}
        payload = canonical_json(event).encode()
        digest = sha256(payload).hexdigest()
        manifest = {"events": [{**event, "receipt_sha256": digest},
                               {**event, "receipt_sha256": "b" * 64},
                               {**event, "receipt_sha256": digest, "acquired_at": "2026-10-04T08:00:00+00:00"}]}
        with TemporaryDirectory() as temporary:
            content = ContentStore(Path(temporary))
            self.assertEqual(restore_event_receipts(manifest, content), [digest])
            self.assertEqual(content.read(digest), payload)
            self.assertFalse(content.path("b" * 64).exists())
            self.assertEqual(restore_event_receipts(manifest, content), [])

    def test_wrong_manifest_sha_is_rejected_before_reading_archive_or_writing_objects(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "manifest.json"
            manifest.write_text('{"schema":"fresh-source-manifest-v1"}\n')
            with self.assertRaisesRegex(ValueError, "exact frozen manifest SHA"):
                restore_source_readback(manifest, "a" * 64, root / "store", root / "report", root / "archive")
            self.assertFalse((root / "store").exists())
            self.assertFalse((root / "report").exists())
