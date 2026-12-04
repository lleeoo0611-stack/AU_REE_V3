import unittest

from au_ree_v3.census_scoped_restatements import read_scoped_subrow
from au_ree_v3.documents import PDFDocument


class ScopedRestatementTest(unittest.TestCase):
    def test_table_binds_only_the_registered_subrow_and_reads_the_native_rails(self):
        lines = [
            "Table 8: Inferred Mineral Resources at Example above 0.3% TREO (12 November 2013)",
            "             Tonnes        TREO     TREO",
            "    Area",
            "              (Mt)          (%)      (t)",
            "    Example",
            "              12.3          0.4    49,200",
            "    8&9",
            "",
            "    Example 1  3.0         0.7    21,000",
            "Tonnages are dry metric tonnes. Minor discrepancies may occur due to rounding.",
        ]

        def read(current, scope="Example — 8&9 resource scope"):
            document = PDFDocument("a" * 64, ("\n".join(current),), "fixture")
            return read_scoped_subrow(document, {"page": 1, "caption_line": 1}, scope)

        quote, day, (cutoff, quantities), caption = read(lines)
        self.assertEqual(caption, lines[0])
        self.assertEqual(day, "2013-11-12")
        self.assertEqual(cutoff, "0.3")
        self.assertNotIn("21,000", quote.text)
        self.assertEqual(quantities, (("tonnes", "(mt)", "12.3"), ("treo", "(%)", "0.4"), ("treo", "(t)", "49,200")))
        self.assertIsNone(read(lines, "Example — 1 resource scope"))
        for index, replacement in ((3, "              (Mt)                   (t)"),
                                   (5, "       12.3                  0.4   49,200"), (6, "                 8&9"),
                                   (9, "Tonnages are dry metric tonnes. Resource estimate effective date: 13 October 2013.")):
            with self.subTest(line=index):
                edited = lines.copy()
                edited[index] = replacement
                self.assertIsNone(read(edited))
