"""Check source-local precision rescue without changing the estimate identity."""

from copy import deepcopy
import unittest

from au_ree_v3.documents import DocumentError, PDFDocument
from au_ree_v3.resource_measurements import ResourceCell, ResourceStatement
from au_ree_v3.resource_statement_binding import reconcile_reported_precision_row


class SupplementaryPrecisionTest(unittest.TestCase):
    def setUp(self):
        self.primary = "Table 1: Example Inferred Mineral Resource"
        self.caption = "Table 5: Sensitivity of the Inferred Mineral Resource inside the pit shell to the MREO cut-off"
        self.original_scope = "The Mineral Resource (Table 1) is reported within optimised pit shells (revenue factor 1.00)."
        self.detail_scope = "Inferred blocks inside the optimised pit shell (revenue factor 1.00); whole blocks."
        self.note = "Values in this table are not rounded, to show the sensitivity to the cut-off grade; the reported Mineral Resource is shown, rounded, in Table 1."
        self.lines = [
            self.caption,
            "Cut-Off (ppm" + " " * 12 + "Tonnage    TREO (ppm)    Contained",
            "MREO)" + " " * 20 + "(Mt)" + " " * 22 + "TREO (kt)",
            "570 (reported)" + " " * 12 + "13" + " " * 12 + "2,610" + " " * 10 + "34",
            self.note, self.detail_scope,
        ]
        self.document = PDFDocument("a" * 64, (self.primary + "\n" + self.original_scope, "\n".join(self.lines)), "test")
        original = {"value_anchor": {"physical_page": 1}, "native_unit": "t", "header_tier_anchors": [{"physical_page": 1}]}
        readings = (("ore_mt", "13", "Mt"), ("grade", "3,000", "ppm"), ("contained_treo_kt", "34,000", "t"))
        cells = tuple(ResourceCell(variable, token, unit, 1, self.primary, "Total Inferred", variable, "Rounded native row",
                                   conflict="TONNAGE_GRADE_CONTAINED_MISMATCH", material_basis="WHOLE_ORE",
                                   chemical_basis="TREO", evidence_context={"native_table_binding": original})
                      for variable, token, unit in readings)
        self.statement = ResourceStatement("Example mineral resource", "570", None, True, cells,
                                           category="INFERRED_ONLY", cutoff_unit="ppm", cutoff_analyte="MREO")
        cut, caption = (self.position(4, "570 (reported)"), self.position(1, self.caption))
        self.binding = {"page": 1, "table": {"caption": self.primary}, "supplementary_printed_precision": {
            "caption": caption, "cutoff": cut, "cutoff_header": [
                self.position(2, "Cut-Off (ppm"), self.position(3, "MREO)")],
            "precision_note": {"page": 2, "quote": self.note},
            "primary_scope": {"page": 1, "quote": self.original_scope}, "detail_scope": {"page": 2, "quote": self.detail_scope},
            "observations": {
                "ore_mt": {"header": self.position(2, "Tonnage"), "unit": self.position(3, "(Mt)"), "value": self.position(4, "13")},
                "grade": {"header": self.position(2, "TREO (ppm)"), "unit": self.position(2, "(ppm)"), "value": self.position(4, "2,610")},
                "contained_treo_kt": {"header": self.position(2, "Contained"), "unit": self.position(3, "TREO (kt)"),
                                      "value": self.position(4, "34")},
            },
        }}

    def position(self, line, text):
        start = self.lines[line - 1].index(text)
        return {"page": 2, "line": line, "start": start + 1, "end": start + len(text), "text": text}

    def test_issuer_linked_row_clears_only_rounding_conflict(self):
        reviewed = reconcile_reported_precision_row(self.statement, self.document, self.binding)
        self.assertEqual((reviewed.scope, reviewed.cutoff, reviewed.category),
                         (self.statement.scope, self.statement.cutoff, self.statement.category))
        self.assertEqual([(row.value, row.raw_unit, row.page, row.conflict) for row in reviewed.measurements],
                         [("13", "Mt", 2, None), ("2610", "ppm", 2, None), ("34", "kt", 2, None)])
        old = reviewed.measurements[2].evidence_context["native_table_binding"]
        self.assertEqual(old["native_unit"], "kt")
        self.assertNotIn("header_tier_anchors", old)
        proof = old["supplementary_printed_precision"]
        self.assertEqual(proof["source_sha256"], self.document.source_sha256)
        self.assertEqual(proof["original_rounded_reading"]["value"], "34,000")

    def test_multiple_reported_rows_do_not_pick_a_cutoff(self):
        lines = [*self.lines[:4], self.lines[3].replace("570", "590"), *self.lines[4:]]
        ambiguous = PDFDocument(self.document.source_sha256, (self.document.pages[0], "\n".join(lines)), "test")
        with self.assertRaisesRegex(DocumentError, "RESOURCE_STATEMENT_CONFLICT"):
            reconcile_reported_precision_row(self.statement, ambiguous, self.binding)

    def test_different_issuer_table_reference_cannot_override(self):
        changed = deepcopy(self.binding)
        alternate = self.note.replace("Table 1.", "Table 2.")
        changed["supplementary_printed_precision"]["precision_note"]["quote"] = alternate
        replaced = PDFDocument(self.document.source_sha256, (self.document.pages[0],
                               self.document.pages[1].replace(self.note, alternate)), "test")
        with self.assertRaisesRegex(DocumentError, "RESOURCE_STATEMENT_CONFLICT"):
            reconcile_reported_precision_row(self.statement, replaced, changed)
