import unittest
from types import SimpleNamespace

from au_ree_v3.census_display_recovery import classified_native_row
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_statement_qualifiers import qualify_table_class
from au_ree_v3.resource_table_binding import Span, layout_line_spans


def layout(category, cutoff, mass):
    return f"{category:24}{cutoff:12}{mass}"


class TrailingClassifiedSubtotalTests(unittest.TestCase):
    def proof(self, *, totals="94.9", cutoff="300.00", captions=None):
        heading = "Table 1: Example Mineral Resource Estimate"
        lines = (layout("Category", "Cut-off", "Tonnes"), layout("", "(ppm)", "(Mt)"),
                 layout("ALL Indicated", "300.00", "47.6"),
                 layout("ALL Inferred", cutoff, "47.4"),
                 layout("ALL Ind + Inf", "300.00", totals), heading)
        document = PDFDocument("a" * 64, ("\n".join(lines),), "native-layout")
        category = classified_native_row(lines[2], 1, 3)
        mass_header = layout_line_spans(lines[0], 1, 1)[-1]
        mass = layout_line_spans(lines[2], 1, 3)[-1]
        row = SimpleNamespace(strategy="RESOURCE_CAPTION_BELOW_GRID", physical_page=1, row_line=3,
                              cells=(SimpleNamespace(variable="ore_mt", header=mass_header, value=mass, unit="Mt"),))
        caption = (Span(1, 6, 1, len(heading), heading),) if captions is None else captions
        return qualify_table_class(document, row, caption, category)

    def test_trailing_indicated_aggregate_uses_verified_same_cutoff_partition(self):
        category, proof = self.proof()
        self.assertEqual(category, ("INDICATED_ONLY", "mi"))
        members = proof["indicated_partition"]["rows"]
        self.assertEqual([item["text"] for item in members], ["47.6", "47.4", "94.9"])
        self.assertEqual({item["cutoff_anchor"]["text"] for item in members}, {"300.00"})

    def test_unmatched_cutoff_or_incompatible_total_fails_closed(self):
        for case in ({"cutoff": "400.00"}, {"totals": "100.0"}, {"captions": ()}):
            with self.subTest(case=case):
                self.assertEqual(self.proof(**case), ((None, None), {}))
