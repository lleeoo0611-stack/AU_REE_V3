"""Check experimental hints cannot replace exact native and governed evidence."""

from types import SimpleNamespace
import unittest

from au_ree_v3.resource_table_layout import Span
from au_ree_v3.table_role_trials import _formal_cell_matches, _matches_cell, _position


class TableRoleTrialTests(unittest.TestCase):
    def setUp(self):
        self.instance = {
            "task": "COLUMN", "physical_page": 1, "literal": "1,700",
            "caption": "Table 4: Mineral Resource Estimate",
            "source_sha256": "a" * 64,
            "provenance": {"source_locator": "PDF page 1, line 3, columns 28-32"},
        }
        self.native = SimpleNamespace(value=Span(1, 3, 28, 32, "1,700"), unit="ppm")

    def test_exact_physical_address_and_duplicate_numeric_occurrence(self):
        lines = ["Table 4: Mineral Resource Estimate", "Category   Tonnes       TREO",
                 "Total      1,700            1,700"]
        self.assertEqual(_position(lines, self.instance), (3, 1))
        self.assertTrue(_matches_cell(self.instance, self.native))
        different_column = SimpleNamespace(value=Span(1, 3, 12, 16, "1,700"))
        self.assertFalse(_matches_cell(self.instance, different_column))
        self.assertIsNone(_position(lines, {**self.instance, "caption": "Table 1: Different estimate"}))

    def test_model_hint_cannot_match_different_edition_or_shadow_value(self):
        evidence = {"value_state": "PRESENT", "evidence_state": "FORMAL_DIRECT",
                    "source_sha256": "a" * 64, "physical_page": "1", "raw_value": "1,700", "raw_unit": "ppm",
                    "locator": "PDF page 1, line 3, columns 28-32; Table 4; Total; TREO"}
        self.assertTrue(_formal_cell_matches(evidence, self.instance, self.native))
        self.assertFalse(_formal_cell_matches({**evidence, "source_sha256": "b" * 64}, self.instance, self.native))
        self.assertFalse(_formal_cell_matches({**evidence, "evidence_state": "SHADOW"}, self.instance, self.native))
        self.assertFalse(_formal_cell_matches({**evidence, "locator": "PDF page 1, line 3, columns 12-16"},
                                              self.instance, self.native))
