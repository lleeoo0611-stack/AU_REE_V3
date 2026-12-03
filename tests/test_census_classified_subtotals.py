import unittest
from types import SimpleNamespace

from au_ree_v3.census_display_recovery import classified_native_row
from au_ree_v3.documents import PDFDocument
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.resource_display_layout import reviewed_inferred_subtotal_records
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


class ReviewedInferredSubtotalTests(unittest.TestCase):
    def readings(self, *, subtotal="3.68", component="Fresh", parent_line=6):
        caption = Span(1, 1, 1, 52, "Table 1: Example Resources at 0.20% TREO Cut-off.")
        source = "a" * 64
        lines = (caption.text, "Class       Geology      Tonnes         TREO",
                 f"Inferred    Oxide        1.51           0.75",
                 f"Inferred    {component:13}2.17           0.75",
                 f"Inferred    Subtotal     {subtotal:15}0.75",
                 "TOTAL                    29.98          1.04")
        document = PDFDocument(source, ("\n".join(lines),), "native-layout")
        mass, grade = layout_line_spans(lines[1], 1, 2)[-2:]
        units = (Span(1, 2, 26, 29, "(Mt)"), Span(1, 2, 41, 43, "(%)"))
        rows = []
        for number in range(3, 7):
            tokens = layout_line_spans(lines[number - 1], 1, number)[-2:]
            cells = tuple(SimpleNamespace(variable=role, unit=unit, chemical_basis=basis, header=header,
                                          unit_label=label, value=value, caption=(caption,))
                          for role, unit, basis, header, label, value in zip(
                              ("ore_mt", "grade"), ("Mt", "%"), (None, "TREO"),
                              (mass, grade), units, tokens, strict=True))
            rows.append(SimpleNamespace(physical_page=1, row_line=number, cells=cells))
        record = {"physical_page": 1, "source_sha256": source, "variable": "ore_mt",
                  "row_anchor": {"locator": f"PDF page 1, line {parent_line}"},
                  "value_anchor": {"physical_page": 1, "locator": rows[-1].cells[0].value.locator, "text": "29.98"},
                  "display_context": {"material_basis": "WHOLE_ORE", "reported_cutoff": caption.text,
                                      "reported_cutoff_locator": "PDF page 1, line 1"}}
        return list(reviewed_inferred_subtotal_records(document, record, rows))

    def test_returns_only_printed_values_in_the_verified_class(self):
        readings = self.readings()
        self.assertEqual([(r["variable"], r["native_unit"], r["value_anchor"]["text"]) for r in readings],
                         [("ore_mt", "Mt", "3.68"), ("grade", "%", "0.75")])
        self.assertEqual(len(readings[0]["subtotal_scope"]["parts"]), 3)

    def test_rejects_wrong_mass_duplicate_component_and_different_parent(self):
        for case in ({"subtotal": "3.90"}, {"component": "Oxide"}, {"parent_line": 7}):
            with self.subTest(case=case):
                self.assertEqual(self.readings(**case), [])


class MeasuredIndicatedSubtotalTests(unittest.TestCase):
    def partition(self, *, subtotal="24.48", total="29.93", offset_header=False):
        title = "Table 2: Total Example Project JORC Code (2012) Mineral Resource"
        header = f"{'Category':20}{'M Tonnes':25}% TREO" if offset_header else f"{'Category':30}{'M Tonnes':15}% TREO"
        lines = [title, header]
        for label, mass, grade in (("Measured", "4.97", "0.96"), ("Indicated", "19.51", "0.88"),
                                   ("Sub-total", subtotal, "0.90"), ("Inferred", "5.45", "1.05"),
                                   ("Total", total, "0.93")):
            lines.append(f"{label:30}{mass:15}{grade}")
        document = PDFDocument("a" * 64, ("\n".join(lines),), "native-layout")
        heading = layout_line_spans(lines[1], 1, 2)[1]
        mass = layout_line_spans(lines[4], 1, 5)[1]
        row = SimpleNamespace(physical_page=1, row_line=5,
                              cells=(SimpleNamespace(variable="ore_mt", header=heading, value=mass, unit="Mt"),))
        caption = (Span(1, 1, 1, len(title), title),)
        classification = classified_native_row(lines[4], 1, 5)
        self.assertNotIn(5, [row.row_line for row in discover_page_rows(document, page=1)])
        return qualify_table_class(document, row, caption, classification)

    def test_classifies_only_a_complete_and_consistent_partition(self):
        category, proof = self.partition(offset_header=True)
        self.assertEqual(category, ("MEASURED_INDICATED_TOTAL", "mi"))
        witness = proof["measured_indicated_subtotal"]
        self.assertEqual([row["text"] for row in witness["rows"]], ["4.97", "19.51", "24.48", "5.45", "29.93"])

    def test_conflicting_subtotal_or_total_is_not_admitted(self):
        for case in ({"subtotal": "23.90"}, {"total": "29.40"}):
            with self.subTest(case=case):
                self.assertEqual(self.partition(**case), ((None, None), {}))
