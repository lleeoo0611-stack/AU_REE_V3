"""Persistent view identity, duplicate derivation protection and raw provenance checks."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from importlib.util import find_spec
import os
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from au_ree_v3.documents import DocumentCache, DocumentError, pdf_pages
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.pdf_parse_cache import PDFParseCache, PDFViewKey, using_pdf_parse_cache
from au_ree_v3.sources import IntegrityError
from au_ree_v3.table_geometry import METHODS, open_table_geometry

from test_document_views import _example_pdf
import test_table_geometry


class PDFParseCacheTests(TestCase):
    @skipUnless(which("pdftotext"), "Poppler native renderer unavailable")
    def test_same_source_shares_one_parse_across_readers_and_replica(self):
        body = _example_pdf()
        digest = sha256(body).hexdigest()
        expected = DocumentCache().pdf(body, digest)
        with TemporaryDirectory() as base, patch("au_ree_v3.documents.pdf_pages", wraps=pdf_pages) as parser:
            primary, replica = Path(base) / "primary", Path(base) / "replica"
            with using_pdf_parse_cache(primary) as cache:
                first = DocumentCache().pdf(body, digest, 1)
                self.assertEqual(first.pages, expected.pages[:1])
                self.assertEqual(first.blocks(1), expected.blocks(1))
                self.assertEqual(DocumentCache().pdf(body, digest), expected)
                self.assertEqual(parser.call_count, 1)
                proof = cache.replicate(PDFParseCache(replica))
                self.assertEqual(len(proof), 2)
            with using_pdf_parse_cache(replica) as readback:
                self.assertEqual(DocumentCache().pdf(body, digest).blocks(1), expected.blocks(1))
                self.assertEqual(readback.statistics(), {"hits": 2, "misses": 0, "unavailable": 0})
                self.assertEqual(parser.call_count, 1)
                with self.assertRaisesRegex(DocumentError, "WRONG_SHA"):
                    DocumentCache().pdf(body + b" ", digest, 1)
                with self.assertRaisesRegex(DocumentError, "PHYSICAL_PAGE_MISSING"):
                    DocumentCache().pdf(body, digest, 3)

    def test_key_version_fingerprint_parameters_and_integrity(self):
        key = PDFViewKey("a" * 64, "pdftotext", "test", "b" * 64, {"view": "test", "page": 1})
        with TemporaryDirectory() as base:
            cache = PDFParseCache(Path(base))
            compute = Mock(return_value=["original"])
            keys = (key, replace(key, version="next"), replace(key, fingerprint="c" * 64),
                    replace(key, parameters={"view": "test", "page": 2}))
            for item in (*keys, *keys):
                self.assertEqual(cache.get_or_build(item, compute, list, list), ["original"])
            self.assertEqual(compute.call_count, 4)
            corrupted = next(v["object_sha256"] for v in cache.inventory().values() if v["version"] == "next")
            cache.objects.path(corrupted).write_bytes(b"damaged")
            with self.assertRaises(IntegrityError):
                cache.inventory()
            self.assertEqual(cache.get_or_build(keys[1], compute, list, list), ["original"])
            self.assertEqual(compute.call_count, 5)
            self.assertEqual(cache.statistics(), {"hits": 4, "misses": 5, "unavailable": 1})

    @skipUnless(os.name == "posix", "Uses OS-local concurrent lock")
    def test_concurrent_exact_key_computes_once(self):
        key = PDFViewKey("a" * 64, "pdftotext", "test", "b" * 64)
        with TemporaryDirectory() as base:
            cache = PDFParseCache(Path(base))
            compute = Mock(return_value=["original"])
            with ThreadPoolExecutor(max_workers=6) as executor:
                results = list(executor.map(
                    lambda _: cache.get_or_build(key, compute, list, list), range(12),
                ))
            self.assertEqual(results, [["original"]] * 12)
            self.assertEqual(compute.call_count, 1)
            self.assertEqual(len(cache.inventory()), 1)

    @skipUnless(find_spec("pymupdf"), "PDF geometry backend unavailable")
    def test_geometry_warm_replica_does_not_open_the_parser(self):
        body = test_table_geometry.TableGeometryTest._example()
        with TemporaryDirectory() as base:
            for method in METHODS:
                if not find_spec(method):
                    continue
                with self.subTest(method=method), open_table_geometry(body, method) as direct:
                    expected = direct.page(1)
                    labels = direct.vertical_labels(1)
                with using_pdf_parse_cache(Path(base) / method):
                    with open_table_geometry(body, method) as cold:
                        self.assertEqual(cold.page(1), expected)
                        self.assertEqual(cold.vertical_labels(1), labels)
                with using_pdf_parse_cache(Path(base) / method) as warm, patch(
                    "au_ree_v3.table_geometry._open_original_geometry",
                    side_effect=AssertionError("Already cached geometry must not open PDF"),
                ):
                    with open_table_geometry(body, method) as geometry:
                        self.assertEqual(geometry.page(1), expected)
                        self.assertEqual(geometry.vertical_labels(1), labels)
                    self.assertEqual(warm.statistics(), {"hits": 3, "misses": 0, "unavailable": 0})

    @skipUnless(os.environ.get("AU_REE_COHORT_REVIEW_ASSETS") and which("pdftotext"), "Original Narraburra CAS required")
    def test_retained_pdf_layout_and_table_are_equal(self):
        digest = "716da939dba80b7c057a71e1190a3fa96f6d8b0342029910b3fce8b597925707"
        body = (Path(os.environ["AU_REE_COHORT_REVIEW_ASSETS"]) / "objects" / digest).read_bytes()
        expected = DocumentCache().pdf(body, digest, 94)
        expected_rows = discover_page_rows(expected, page=94)
        self.assertTrue(expected_rows)
        with TemporaryDirectory() as base:
            primary, replica = Path(base) / "a", Path(base) / "b"
            with using_pdf_parse_cache(primary) as cold:
                document = DocumentCache().pdf(body, digest, 94)
                self.assertEqual(document, expected)
                self.assertEqual(document.blocks(94), expected.blocks(94))
                self.assertEqual(discover_page_rows(document, page=94), expected_rows)
                cold.replicate(PDFParseCache(replica))
            with using_pdf_parse_cache(replica) as warm, patch(
                "au_ree_v3.documents.pdf_pages", side_effect=AssertionError("Unexpected PDF reparse"),
            ), patch(
                "au_ree_v3.native_table_discovery._discover_rows", side_effect=AssertionError("Unexpected table reparse"),
            ):
                document = DocumentCache().pdf(body, digest, 94)
                rows = discover_page_rows(document, page=94)
                self.assertEqual(rows, expected_rows)
                self.assertEqual(document.blocks(94), expected.blocks(94))
                self.assertEqual(warm.statistics(), {"hits": 3, "misses": 0, "unavailable": 0})
