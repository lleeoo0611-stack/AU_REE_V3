"""The corpus keeps independent source labels and isolates connected editions."""

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from au_ree_v3.ocr_corpus import _check_leakage, _packed_store, _page_lines, connected_source_partitions


def source(project, issuer, family, links=()):
    return {
        "project_ids": [project], "issuer_ids": [issuer],
        "family_ids": [family], "edition_links": links,
    }


class SourceVisibleCorpusTests(unittest.TestCase):
    def test_same_issuer_alias_family_and_predecessor_cannot_enter_training(self):
        inventory = {
            "fixed": source("first", "issuer", "archive"),
            "same_issuer": source("second", "issuer", "study"),
            "same_report": source("third", "other", "study", links=("prior",)),
            "prior": source("third", "old-issuer", "prior-edition"),
            "unrelated": source("another", "new", "new"),
        }
        groups = connected_source_partitions(inventory, {"fixed"})
        for key in ("same_issuer", "same_report", "prior"):
            self.assertEqual(groups[key], groups["fixed"])
        self.assertEqual(groups["fixed"][1], "fixed_family_excluded")
        self.assertNotEqual(groups["unrelated"][0], groups["fixed"][0])
        self.assertEqual(groups, connected_source_partitions(dict(reversed(list(inventory.items()))), {"fixed"}))

    def test_leakage_rejects_exact_image_shared_between_partitions(self):
        first = {"partition": "train", "source_sha256": "a", "component_sha256": "c",
                 "image_sha256": "same", "text_sha256": "txt1", **source("A", "AA", "AAA")}
        second = {"partition": "fixed_holdout", "source_sha256": "b", "component_sha256": "d",
                  "image_sha256": "same", "text_sha256": "txt2", **source("B", "BB", "BBB")}
        with self.assertRaisesRegex(ValueError, "image_sha256"):
            _check_leakage([first, second])

    def test_original_hidden_overlay_does_not_label_an_image(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("PyMuPDF is optional for non-OCR builds")
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=400, height=200)
            page.insert_text((25, 25), "Mineral Resource Table")
            page.insert_text((25, 55), "Measured 18.3 522")
            page.insert_text((25, 80), "Inferred 95.0 407", render_mode=3)
            lines = {row.text: row.resource_table for row in _page_lines(page)}
        self.assertTrue(lines["Measured 18.3 522"])
        self.assertNotIn("Inferred 95.0 407", lines)

    def test_pack_is_byte_stable_and_content_addressed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            first, second = root / "first.zip", root / "second.zip"
            for path in (first, second):
                with _packed_store(path) as put:
                    digest = put(b"immutable")
                    self.assertEqual(digest, put(b"immutable"))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with ZipFile(first) as archive:
                self.assertEqual(archive.namelist(), [f"objects/{digest}"])
                self.assertEqual(digest, sha256(archive.read(f"objects/{digest}")).hexdigest())
