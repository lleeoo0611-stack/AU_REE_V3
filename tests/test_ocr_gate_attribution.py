import json
from pathlib import Path
import unittest

from au_ree_v3.ocr_deletion_audit import deletion_cause
from au_ree_v3.ocr_evidence_census import _page_class, _row_citations, _text_disposition
from au_ree_v3.ocr_model_benchmark import DEFAULT_PROFILE, load_profile, paired_ocr_adoption
from au_ree_v3.ocr_training_audit import _failure_events
from au_ree_v3.region_ocr import OCRWord


class OCRGateAttributionTests(unittest.TestCase):
    def test_frozen_model_reassessment_reproduces_paired_points(self):
        profile = load_profile(DEFAULT_PROFILE)[0]
        result = paired_ocr_adoption(Path("docs/research/ocr_finetune_r87_v1.tar.gz"), profile)
        numeric = {role: scores["numeric"] for role, scores in result["frozen_points"].items()}
        self.assertEqual(numeric, {"stock_fast": 43 / 2973, "stock_best": 52 / 2973, "tuned": 31 / 2973})
        tune, best, reference = result["comparisons"]
        self.assertEqual([row["status"] for row in (tune, best, reference)], ["FAIL", "FAIL", "REFERENCE_ONLY"])
        self.assertEqual(tune["intervals"]["issuer_family_clusters"], 8)
        self.assertAlmostEqual(tune["intervals"]["numeric"][1], 0.0004116920543433512)
        self.assertAlmostEqual(best["intervals"]["numeric"][1], 0.009765625)
        self.assertLess(tune["intervals"]["text"][1], 0)

    def test_rejection_reports_first_unencodable_codepoint(self):
        suffix = "₂ µ"
        lines = ["Encoding of string failed! Failure bytes: " + suffix.encode().hex(" "),
                 "Can't encode transcription: 'Ce" + suffix + "' in language ''"]
        self.assertEqual(list(_failure_events(lines)), [(1, "Ce" + suffix, "₂")])

    def test_safe_distinction_between_filter_and_missing_box(self):
        token = (0, 2, "42", (5, 5, 9, 9))
        word = OCRWord(text="42", bbox=(5, 5, 9, 9), confidence="79", low_confidence=True,
                       hierarchy=(1, 1, 1, 1), raster_bbox=(5, 5, 9, 9))
        clip = (0, 0, 10, 10)
        self.assertEqual(deletion_cause(token, 1, (), clip)[0], "no_detected_word_box")
        self.assertEqual(deletion_cause(token, 1, (word,), clip)[0], "other")
        self.assertEqual(deletion_cause(token, 1, (word,), clip, minimum=80)[0], "confidence_filter")

    def test_page_address_does_not_substitute_different_pdf(self):
        old = "a" * 64
        new = "b" * 64
        refs = _row_citations({"v2_source_sha256": json.dumps([old]), "v2_page": "5"},
                              {"after": {"source_sha256": new, "locator": "PDF page 2, line 5"}})
        self.assertEqual(set(refs), {(old, 5), (new, 2)})
        page = {key: {"status": "EXACT_PDF_NOT_PINNED"} for key in refs}
        self.assertEqual(_page_class(refs, page, {}), "CITATION_UNVERIFIED")
        self.assertEqual(_text_disposition("product", refs, page, {})["failure_type"], "TEXT_EVIDENCE_UNVERIFIED")

    def test_raster_confirmation_requires_a_table_review(self):
        key = "a" * 64, 1
        refs = {key: [{"origin": "R85_EXACT_READBACK"}]}
        pages = {key: {"status": "READ", "reviewed_raster_table_clips": [], "visible_vector_chars": 100,
                       "raster_images": [{"visible_vector_chars": 0, "pixel_digest": "ab"}]}}
        self.assertEqual(_page_class(refs, pages, {}), "CITED_RASTER_AREA_TABLE_UNCONFIRMED")
        self.assertEqual(_page_class(refs, pages, {"ab": "NON_TABLE"}), "CITED_VECTOR_TEXT_NO_RASTER_ONLY_AREA")
        self.assertEqual(_page_class(refs, pages, {"ab": "RASTER_TABLE"}), "CITED_RASTER_TABLE_CONFIRMED")


if __name__ == "__main__":
    unittest.main()
