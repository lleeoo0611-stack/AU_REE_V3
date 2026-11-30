"""Verify OCR coordinates, confidence holds, arithmetic and exact cache replay."""

from dataclasses import replace
from hashlib import sha256
from importlib.util import find_spec
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from au_ree_v3.documents import DocumentError
from au_ree_v3.ocr_table_review import review_ocr_tables
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.region_ocr import OCRWord, load_region_ocr_policy, open_region_ocr

from test_document_views import _example_pdf


_ROOT = Path(__file__).resolve().parents[1]
_POLICY = _ROOT / "config" / "research_profiles" / "region_ocr_v1.json"
_MODEL = os.environ.get("AU_REE_REGION_OCR_MODEL")


def _fixture(total=("60.00", "1020", "61,200", "160", "70"), low_value=None):
    coordinates = (12, 134, 222, 295, 405, 503)
    rows = (
        ("Table 1 - Example Mineral Resource",),
        ("JORC Class", "Tonnes", "TREO", "Contained TREO", "Nd2O3", "Pr6O11"),
        ("", "(Mt)", "(ppm)", "(t)", "(ppm)", "(ppm)"),
        ("Indicated", "24.00", "900", "21,600", "120", "50"),
        ("Inferred", "36.00", "1100", "39,600", "200", "60"),
        ("Total", *total),
    )
    words = []
    for y_index, row in enumerate(rows, 1):
        for x, text in zip(coordinates, row):
            if not text:
                continue
            y = 25 * y_index
            bbox = (float(x), float(y), float(x + 6 * len(text)), float(y + 10))
            low = text == low_value
            words.append(OCRWord(text, "40" if low else "95", low,
                                 (1, 1, y_index, len(words) + 1), bbox, tuple(map(int, bbox))))
    return SimpleNamespace(source_sha256="a" * 64, physical_page=3, image_sha256="b" * 64,
                           policy_sha256="c" * 64, words=tuple(words))


def _total(result):
    total, = (row for row in review_ocr_tables(result)["rows"] if row["row_label"] == "Total")
    return total


class OCRRegionTests(TestCase):
    def test_ocr_words_reuse_table_roles_and_report_all_arithmetic(self):
        total = _total(_fixture())
        self.assertEqual([row["status"] for row in total["arithmetic"].values()], ["PASS", "PASS", "PASS"])
        self.assertEqual(total["checks"]["SELECTION"]["status"], "BLOCKED")
        self.assertFalse(total["formal_admission"])
        self.assertEqual({cell["variable"] for cell in total["cells"]},
                         {"ore_mt", "grade", "contained_treo_kt", "nd2o3_ppm", "pr6o11_ppm"})
        self.assertTrue(all(cell["confidence_status"] == "PASS" for cell in total["cells"]))

    def test_reject_precision_conflicts_in_all_three_checks(self):
        total = _total(_fixture(total=("65.00", "1020", "70,000", "1100", "70")))
        self.assertEqual([row["status"] for row in total["arithmetic"].values()], ["FAIL", "FAIL", "FAIL"])
        self.assertTrue(all(row["reason"] == "ROUNDING_CONFLICT" for row in total["arithmetic"].values()))

    def test_low_confidence_holds_located_values_without_substitution(self):
        total = _total(_fixture(low_value="1020"))
        grade, = (cell for cell in total["cells"] if cell["variable"] == "grade")
        self.assertEqual((grade["raw_token"], grade["confidence_status"], grade["low_confidence_words"]),
                         ("1020", "BLOCKED", ["1020"]))
        self.assertEqual(grade["anchors"]["value"][0]["confidence"], "40")
        self.assertEqual(total["arithmetic"]["row_tonnes_grade_content"]["status"], "BLOCKED")

    @skipUnless(_MODEL and find_spec("pymupdf"), "Pinned OCR runtime and language file are required")
    def test_exact_raster_engine_model_coordinates_and_warm_cache(self):
        policy = load_region_ocr_policy(_POLICY)
        body = _example_pdf()
        digest = sha256(body).hexdigest()
        with TemporaryDirectory() as directory:
            with using_pdf_parse_cache(directory) as cold, open_region_ocr(body, digest, model_path=_MODEL, policy=policy) as reader:
                image = reader.render(1, (29, 55, 240, 110))
                result = reader.recognize(1, (29, 55, 240, 110))
                self.assertEqual(result.image_sha256, image.sha256)
                self.assertEqual(result.point_coordinate_space, "PAGE_DISPLAY_POINTS")
                self.assertEqual((result.runtime.tesseract, result.runtime.model_sha256), (policy.engine, policy.model_sha256))
                self.assertIn("Grade", [word.text for word in result.words])
                self.assertTrue(all(29 <= word.bbox[0] < word.bbox[2] <= 241 for word in result.words))
                self.assertEqual(cold.statistics()["misses"], 1)
                with self.assertRaisesRegex(ValueError, "outside the physical page"):
                    reader.render(1, (-10, 1, 1, 8))
            with using_pdf_parse_cache(directory) as warm, open_region_ocr(body, digest, model_path=_MODEL, policy=policy) as reader:
                with patch("au_ree_v3.region_ocr.run_tesseract", side_effect=AssertionError("Cached crop reparsed")):
                    self.assertEqual(reader.recognize(1, (29, 55, 240, 110)), result)
                self.assertEqual(warm.statistics()["hits"], 1)
            with self.assertRaisesRegex(ValueError, "differs from the pinned policy"):
                with open_region_ocr(body, digest, model_path=_MODEL, policy=replace(policy, model_sha256="f" * 64)):
                    pass
            with self.assertRaisesRegex(DocumentError, "WRONG_SHA"):
                with open_region_ocr(body + b" ", digest, model_path=_MODEL, policy=policy):
                    pass
