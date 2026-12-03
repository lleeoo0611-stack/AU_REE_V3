"""Read raw oxide shares of TREO independently from basket price shares."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_oxide_geometry import basket_oxide_facts
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_attribute_geometry import _printed_total_magnet


class ResourceCompositionTests(unittest.TestCase):
    header = "Element    Price US$/kg    % of TREO    Basket Price US$/Kg    % of Basket Price"
    before = ("Table 1. Example Project Mineral Resource Estimate, P2O5≥2.5%\n"
              "The contents of the resource are reported in the table.\n"
              "The oxide content at Example Project is consistent with the selection for the Project as shown below:\n"
              "Table 2. Mineral Resource-Based Basket Price\n")

    def recover(self, *pages):
        source = "a" * 64
        project = SimpleNamespace(name="Example Project")
        edition = {"sha256": source, "final_url": "https://issuer.example/resource.pdf"}
        temporal = SimpleNamespace(decision_id="b" * 64, publication_date="2026-06-01")
        document = PDFDocument(source, pages, "synthetic")
        return tuple(basket_oxide_facts(project, edition, temporal, document, {"el_la2o3", "el_y2o3"}))

    def test_number_is_read_from_treo_share_column_on_both_pages(self):
        first = self.before + self.header + "\nLa2O3    1.1    24.1%    0.3    0.8%"
        following = self.header + "\nY2O3    10.0    2.7%    0.3    0.8%\nTotal Basket Price"
        readings = self.recover(first, following)
        self.assertEqual([(field, value, proof["page"], extra["unit"]) for field, value, proof, extra in readings],
                         [("el_la2o3", "24.1", 1, "% of TREO"), ("el_y2o3", "2.7", 2, "% of TREO")])
        self.assertTrue(all(extra["material"] == "REPORTED_TREO" for _, _, _, extra in readings))

    def test_unbound_or_ambiguous_percentage_is_not_used(self):
        row = "La2O3    1.1    24.1%    0.3    0.8%"
        wrong_scope = self.before.replace("Example Project is consistent", "Another Project is consistent")
        for native in (
            wrong_scope + self.header + "\n" + row + "\nTotal Basket Price",
            self.before + self.header.replace("% of TREO", "% of Basket Price") + "\n" + row + "\nTotal Basket Price",
            self.before + self.header + "\n" + row + "\n" + row.replace("24.1", "24.2") + "\nTotal Basket Price",
            self.before + self.header + "\n" + row,
        ):
            self.assertEqual(self.recover(native), ())

    def test_printed_combined_magnet_grade_keeps_the_ratio_and_other_tiers_separate(self):
        caption = "Table 1: Example Project Mineral Resource Estimate at 1,000ppm TREO"
        reference = {"page": 1, "quote": "Total 682 1,338 307 22.9%"}
        pad = lambda *cells: "".join(cell.ljust(14) for cell in cells).rstrip()
        lines = [
            "MagREO (Magnetic Rare Earth Oxide) = Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3",
            caption, "",
            pad("", "", "Tonnes", "TREO", "MREO", "MREO/TREO"),
            pad("Prospect", "Category"),
            pad("", "", "(Mt)", "(ppm)", "(ppm)", "(%)"),
            pad("", "Indicated"),
            pad("Total", "", "682", "1,338", "307", "22.9%"),
            pad("", "& Inferred"),
        ]
        witness = {"physical_page": 1, "line": 2, "text": caption, "locator": "PDF page 1, line 2"}
        project = SimpleNamespace(name="Example Project", aliases=())

        def readback(native=lines, proof=reference, scope=project):
            return _printed_total_magnet(PDFDocument("a" * 64, ("\n".join(native),), "synthetic"),
                                         scope, proof, [witness])

        lanes, definition, _, row = readback()
        self.assertEqual(tuple(span.text for span in lanes[:3]), ("MREO", "(ppm)", "307"))
        self.assertEqual(tuple(span.text for span in lanes[3]), ("Indicated", "& Inferred"))
        self.assertIn("Tb4O7", definition.text)
        self.assertIn("22.9%", row.text)
        for old, new in (("Tb4O7", "Gd2O3"), ("Indicated", "Measured"), ("(ppm)", "(%)"),
                         ("307", "          307")):
            with self.subTest(old=old, new=new):
                self.assertIsNone(readback([line.replace(old, new) for line in lines]))
        self.assertIsNone(readback(proof={**reference, "quote": "Total 682 1,338 308 22.9%"}))
        self.assertIsNone(readback(scope=SimpleNamespace(name="Other Project", aliases=())))
