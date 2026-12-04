from decimal import Decimal
from types import SimpleNamespace
import unittest

from au_ree_v3.census_estimate_editions import (
    read_classified_restatement, read_outline_cutoff, read_reordered_panel, read_scoped_indicated_total,
)
from au_ree_v3.census_resource_quantity_lanes import read_ore_mass_partition
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_statement_text import original_resource_quote
from au_ree_v3.table_geometry import PositionedText


class EstimateEditionTest(unittest.TestCase):
    def test_ore_partition_aligns_million_tonnes_and_validates_the_printed_total(self):
        title = "Table 1: Example Mineral Resource"
        lines = [title, f"{'Resource':14}{'Million':14}TREO", f"{'Category':14}{'Tonnes':14}ppm",
                 f"{'Inferred':15}{'41.4':13}811", f"{'Indicated':15}{'41.6':13}856",
                 f"{'Measured':16}{'5.6':12}998", f"{'Totals':18}{'89':10}844", "Block cut-off grade (cog) = US$30/t"]
        caption = {"page": 1, "locator": "PDF page 1, line 1", "quote": title}
        panel = {"header": [2, 3], "rows": [4, 7], "cutoff_line": 8}

        def read(text):
            document = PDFDocument("a" * 64, ("\n".join(text),), "fixture")
            return read_ore_mass_partition(document, caption, panel)

        rows, headers = read(lines)
        self.assertEqual([rows[key]["text"] for key in ("Measured", "Indicated", "Inferred", "Total")],
                         ["5.6", "41.6", "41.4", "89"])
        self.assertEqual([rail["text"] for rail in headers], ["Million", "Tonnes", "TREO"])
        for index, bad in ((1, lines[1].replace("Million", "Billion")), (4, "Indicated                  856"),
                           (5, lines[5].replace("Measured", "Inferred")), (6, lines[6].replace("89", "85"))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                read([*lines[:index], bad, *lines[index + 1:]])

    def test_outline_cutoff_requires_applied_monetary_model_and_exact_locator(self):
        quote = ('A cut-off “reference value” of US$4.30/ Tonnes was used as a boundary between '
                 'mineralised and non-mineralised mineable alluvium.')

        def read(text, locator="PDF page 1, line 1"):
            pdf = PDFDocument("a" * 64, (text,), "fixture")
            return read_outline_cutoff(pdf, {"page": 1, "locator": locator, "quote": text})

        cutoff, witness = read(quote)
        self.assertEqual(cutoff, {"kind": "ECONOMIC", "amount": "4.30", "unit": "USD/t", "analyte": None, "operator": ""})
        self.assertEqual(witness["economic_model_label"], "reference value")
        self.assertIsNone(read(quote, "PDF page 1, line 2"))
        self.assertIsNone(read(quote.replace("was used", "was proposed for use")))
        self.assertIsNone(read(quote.replace("US$4.30/ Tonnes", "420 ppm TREO")))

    def test_reordered_panel_compares_named_rails_and_distinguishes_missing_from_zero(self):
        names = ("Measured", "Indicated", "Inferred", "Total")
        values = (("--", "--"), ("12.0", "4.40"), ("9.0", "3.10"), ("21.0", "3.84"))

        def read(reverse=False, changed=values, fraction="-75+20"):
            columns = ("Zircon", "Slimes") if reverse else ("Slimes", "Zircon")
            rows = [f"{name:<16}{a:<10}{b}" for name, (a, b) in zip(names, changed, strict=True)]
            body = (f"Particle classification % within {fraction} µm THM", f"{'':16}{columns[0]:10}{columns[1]}",
                    "Global", *rows)
            pdf = PDFDocument("a" * 64, ("\n".join(body),), "fixture")
            table = {"page": 1, "basis_line": 1, "group_lines": [("Global", 3)],
                     "columns": {column: (2, column) for column in columns}, "row_lines": [4, 5, 6, 7],
                     "row_labels": [(name,) for name in names]}
            return read_reordered_panel(pdf, table)

        original, _ = read()
        reversed_values = tuple((b, a) for a, b in values)
        self.assertEqual(read(True, reversed_values)[0], original)
        self.assertNotEqual(read(True, values)[0], original)
        self.assertNotEqual(read(changed=(("0", "0"), *values[1:]))[0], original)
        self.assertNotEqual(read(fraction="-80+20")[0], original)

    def test_restatement_matches_two_classified_panels_and_keeps_exact_reported_values(self):
        caption = "Table 1: Mineral resources (US$30/t cut-off grade)"
        text = (caption, "Resource   Million Tonnes   TREO ppm", "Inferred   41.4   811",
                "Totals   89   844", "Other Rare Earth oxides", "Resource   Y2O3 ppm",
                "Inferred   180", "Totals   183", "Notes: model cutoff US$30/t")

        def read(lines):
            document = PDFDocument("a" * 64, ("\n".join(lines),), "fixture")
            return read_classified_restatement(document, original_resource_quote(document, 1, caption),
                                               {"last_row_line": 8, "last_note_line": 9})

        original, rows = read(text)
        modified = (*text[:5], "Resource   Y 2 O3 ppm", *text[6:])
        self.assertEqual(read(modified)[0], original)
        self.assertEqual(rows[-1], {"locator": "PDF page 1, line 8", "quote": "Totals 183"})
        self.assertNotEqual(read((*modified[:6], "Inferred 181", *modified[7:]))[0], original)
        self.assertIsNone(read((*text[:8], "Effective date of the Mineral Resource Estimate: 12 May 2024")))
        self.assertIsNone(read((*text[:4], "Table 2: A different estimate", *text[5:])))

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
