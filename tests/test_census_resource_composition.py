"""Read raw oxide shares of TREO independently from basket price shares."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_oxide_geometry import basket_oxide_facts
from au_ree_v3.documents import PDFDocument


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
