"""Read original oxide grades from mixed heavy-mineral resource tables."""

from types import SimpleNamespace
import unittest

from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_attribute_geometry import heavy_mineral_oxide_facts

SHA = "a" * 64
EDITION = {"sha256": SHA, "final_url": "https://example.org/original.pdf", "source_key": "original"}
TEMPORAL = SimpleNamespace(publication_date="2026-03-02", decision_id="eligible")


class HeavyMineralPanelTests(unittest.TestCase):
    def test_mixed_heavy_mineral_panel_requires_the_primary_resource_and_denominator(self):
        def rail(label, *items):
            return f"{label:<14}" + "".join(f"{item:>11}" for item in items)

        title = "Table 6: Example Mineral Resource for AB123 at 31 Dec 2025 (2025 MRE)"
        tier = "Tonnes                 % of Total HM"
        header = rail("", "Mt", "%", "Zircon", "CeO2", "Y2 O 3", "Nd2O3", "Dy2O3")
        material = "Estimates of the oxide components (presented as percentages of the total HM component) are contained within the minerals."
        standard = "The deposit Mineral Resource has been reported in accordance with the guidelines of the JORC code 2012."
        text = "\n".join((title, tier, header, "",
                          rail("Measured", "400", "4.2", "16", "0.70", "0.21", "0.33", "0.042"), "",
                          rail("Indicated", "100", "3.7", "15", "0.65", "0.19", "0.29", "0.038"), "",
                          rail("Inferred", "20", "2.3", "12", "0.60", "0.17", "0.26", "0.032"), "",
                          rail("Total", "520", "4.0", "16", "0.68", "0.20", "0.32", "0.041"),
                          "Mineral Resource reported above a cut-off grade of 1.0% total HM.", material, standard))

        def facts(candidate, *, project="Example — AB123 resource scope", cutoff="2026-12-01"):
            document = PDFDocument(SHA, (candidate,), "synthetic")
            time = SimpleNamespace(**vars(TEMPORAL), cutoff=cutoff)
            needed = {"el_ceo2", "el_y2o3", "el_nd2o3", "el_dy2o3"}
            return {field: (value, proof, fields) for field, value, proof, fields in heavy_mineral_oxide_facts(
                SimpleNamespace(name=project), EDITION, time, document, needed)}

        values = facts(text)
        self.assertEqual(len(values), 4)
        scalar, proof, fields = values["el_y2o3"]
        self.assertEqual((scalar, fields["material"], fields["statement_date"], fields["unit"]),
                         ("0.20", "HEAVY_MINERAL", "2025-12-31", "%"))
        self.assertEqual(proof["metadata"]["header"]["text"], "Y2 O 3")
        self.assertEqual(proof["metadata"]["cutoff"]["analyte"], "total HM")
        for wrong in (text.replace(tier, "Tonnes                 % of concentrate"), text.replace(material, ""),
                      text.replace("JORC code 2012", "CIM guidelines"), text.replace("(2025 MRE)", "Grade Control"),
                      text.replace("0.041", "n/a"), text.replace("above a cut-off grade of", "sensitivity at")):
            with self.subTest(candidate=wrong):
                self.assertFalse(facts(wrong))
        self.assertFalse(facts(text, project="Example — AB124 resource scope"))
        self.assertFalse(facts(text, cutoff="2025-12-30"))
