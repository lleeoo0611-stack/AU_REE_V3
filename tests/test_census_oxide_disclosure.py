from types import SimpleNamespace
import unittest

from au_ree_v3.census_class_disclosure import unpopulated_display_status
from au_ree_v3.census_oxide_disclosure import scoped_oxide_disclosure
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_table_binding import candidate_numeric_spans


class ScopedOxideDisclosureTests(unittest.TestCase):
    def disclosure(self, column, *, separator="", claimed_heading=None, display_oxide=False):
        heading = "Mineral Resources as at Aug-22 (economic cut-off of A$5/t mine gate value):"
        lines = (heading, "Resource Category   Tonnes    Zircon    Total HM    " + column,
                 "                    (Mt)      (%)       (%)         (%)",
                 "Indicated           100       0.95      3.20        0.2", separator,
                 "Total               240       0.80      4.30        0.1")
        sha = "a" * 64
        original = PDFDocument(sha, ("\n".join(lines),), "native")
        value = candidate_numeric_spans(lines[-1], 1, 6)[0]
        metadata = {"rule": "reviewed-resource-statement-context-v1", "temporal_decision_id": "b" * 64,
                    "measurement_locator": value.locator,
                    "scope_anchors": [{"physical_page": 1, "locator": "PDF page 1, line 1",
                                       "text": claimed_heading or heading}]}
        entry = {"scope": heading, "statement_id": "selected", "evidence": {
            "sha256": sha, "page": 1, "url": "https://example.com/resource.pdf", "metadata": metadata}}
        entries = {"mre_scope": [entry]}
        if display_oxide:
            entries["el_tb4o7"] = [{"value": "0.23"}]
        return scoped_oxide_disclosure(entries, SimpleNamespace(document=lambda _: original))

    def test_named_table_with_mineral_and_combined_grade_can_explain_a_missing_value(self):
        proof = self.disclosure("TREO + Y2O3")
        self.assertEqual(proof["statement_id"], "selected")
        self.assertEqual(proof["locator"], "PDF page 1, lines 2-3")
        self.assertIn("TREO + Y2O3", proof["quote"])
        field = {"id": "el_y2o3", "applicability": "RESOURCE_ESTIMATE"}
        self.assertEqual(unpopulated_display_status(field, {}, (), True, False, False, None, proof),
                         ("NOT_REPORTED", "SOURCE_NOT_DISCLOSED", ()))
        self.assertEqual(unpopulated_display_status(field, {}, (), True, False, True, None, proof),
                         ("NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", ()))

    def test_individual_part_or_scope_conflict_remains_open(self):
        for oxide in ("Y2 O 3", "Nd₂O₃", "Dy2O3 + Tb4O7"):
            with self.subTest(oxide=oxide):
                self.assertIsNone(self.disclosure(oxide))
        self.assertIsNone(self.disclosure("TREO + Y2O3", separator="Table 2: Updated Mineral Resources"))
        self.assertIsNone(self.disclosure("TREO + Y2O3", claimed_heading="Unrelated Mineral Resource"))
        self.assertIsNone(self.disclosure("TREO + Y2O3", display_oxide=True))
