from decimal import Decimal
from types import SimpleNamespace
import unittest

from au_ree_v3.census_estimate_editions import read_scoped_indicated_total
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_statement_text import original_resource_quote
from au_ree_v3.table_geometry import PositionedText


class EstimateEditionTest(unittest.TestCase):
    def test_scoped_total_requires_native_component_and_unit_alignment(self):
        headers = ("", "Mass", "Average", "Contained", "Contained", "Contained", "Contained")
        chemistry = ("", "", "Grade", "TREO", "XENOTIME*", "MONAZITE*", "ZIRCON")
        amounts = ("RESOURCES", "300", "140", "42,000", "72", "190", "315")
        unit_labels = ("", "Tonnes", "PPM", "Kg", "Tonnes", "Tonnes", "Tonnes")
        caption = "Table 1 - Example Resource estimate"
        source = [headers, chemistry, ("", "", "TREO"), ("",), unit_labels, ("TOTAL INDICATED",), amounts, (caption,)]

        def read(printed, misplaced=None):
            page = "\n".join(" ".join(filter(None, line)) for line in printed)
            pdf = PDFDocument("a" * 64, (page,), "fixture")
            witness = original_resource_quote(pdf, 1, caption)
            lines = tuple(tuple(PositionedText(word, (x * 20, y * 15, x * 20 + 12, y * 15 + 10))
                                for x, word in enumerate(row) if word)
                          for y, row in enumerate(printed))
            if misplaced:
                band, index, item = misplaced
                changed = list(lines)
                changed[band] = tuple(item if i == index else word for i, word in enumerate(lines[band]))
                lines = tuple(changed)
            return read_scoped_indicated_total(SimpleNamespace(word_lines=lambda _: lines), pdf, witness,
                                               {"unit_labels": "Tonnes PPM Kg Tonnes Tonnes Tonnes"})

        numbers, evidence = read(source)
        self.assertEqual(numbers, tuple(map(Decimal, (300, 140, 42000, 72000, 190000, 315000))))
        self.assertEqual(evidence["native_units"], ("t", "ppm", "kg", "t", "t", "t"))
        self.assertIsNone(read(source, (6, 5, PositionedText("190", (80, 91, 92, 99)))))
        modified = source.copy()
        modified[1] = tuple("RUTILE" if word == "ZIRCON" else word for word in chemistry)
        self.assertIsNone(read(modified))
