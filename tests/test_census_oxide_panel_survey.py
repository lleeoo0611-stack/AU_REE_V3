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


if __name__ == "__main__":
    unittest.main()
