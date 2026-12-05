import unittest

from au_ree_v3.documents import PDFDocument
from tools.survey_census_oxide_panels import panel_positions


class ReportedPairSurveyTests(unittest.TestCase):
    def test_explicit_pair_search_keeps_compact_symbols_and_oxide_formula(self):
        pages = (
            "JORC Resource Estimate\nDy₂O₃ + Tb₄O₇ (ppm)\nIndicated 19.0\n",
            "Mineral Resource\nDyTb (ppm)\nTotal 23\n",
            "Mineral Resource\nTbDy (%)\nTotal 0.01\n",
            "Mineral Resource\nDy₂O₃     Tb₄O₇\n(ppm)     (ppm)\nTotal 19       4\n",
        )
        original = PDFDocument("a" * 64, pages, "native")
        matched, blank = panel_positions(original, "hree_dytb", reported_pair_only=True)
        self.assertEqual([row["physical_page"] for row in matched], [1, 2, 3])
        self.assertEqual(matched[0]["heading"], "Dy₂O₃ + Tb₄O₇ (ppm)")
        self.assertEqual(matched[0]["header_line"], 2)
        self.assertTrue(all(row["kind"] == "reported paired label lead" for row in matched))
        self.assertEqual(blank, [])
        broad, _ = panel_positions(original, "hree_dytb")
        self.assertTrue(any(row["physical_page"] == 4 for row in broad))


class MagnetPanelSurveyTests(unittest.TestCase):
    def test_caption_classifies_unlabeled_resource_row_under_stacked_oxide_headers(self):
        headers = "Pr₆O₁₁\nNd₂O₃\nOther\n\n\n\n\n\nDy₂O₃\nTb₄O₇\n"
        quantities = "(ppm) (ppm) (ppm) (ppm)\n62.5 204.2 11.7 2.6\n"
        caption = "Table 1. Project Inferred Mineral Resource Estimate of Rare Earth Oxides\n"
        pages = (
            caption + headers + quantities,
            caption + headers + "Table 2. Price assumptions\n" + quantities,
            "Table 1. Project Rare Earth Exploration Results\n" + headers + quantities,
            caption + headers + quantities.replace("(ppm) (ppm)", "(%) (%)"),
            "No numbered caption\n" + headers + quantities,
        )
        original = PDFDocument("b" * 64, pages, "native")
        matches, empty = panel_positions(original, "magnet_reo")
        self.assertEqual(empty, [])
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["physical_page"], 1)
        self.assertEqual(matches[0]["witness_lines"], [1, 13])
        self.assertEqual(matches[0]["classification_rows"], [13])
        self.assertEqual(matches[0]["kind"], "stacked oxide headers with caption classification")


if __name__ == "__main__":
    unittest.main()
