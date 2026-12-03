"""Display mass aggregates preserve approved quantities and full operand lineage."""

import json
from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_statement_context import oxide_display_summaries


class CensusDisplayGroupMassTests(unittest.TestCase):
    def setUp(self):
        self.source = "a" * 64
        self.survey = SimpleNamespace(document=lambda sha: sha == self.source)
        self.entries = {}
        self.statuses = {}
        for id_, basis, token, bounds in (
            ("el_dy2o3", "Dy2O3", "0.0880", ["0.083475", "0.092575"]),
            ("el_tb4o7", "Tb4O7", "0.0165", ["0.015225", "0.017825"]),
        ):
            self.entries[id_] = [{
                "origin": "FORMAL_DERIVED", "badges": ["VERIFIED"], "formal_key": ["project", id_],
                "unit": "kt", "value": token, "basis": basis, "material": "WHOLE_ORE", "statement_id": "statement",
                "scope": "resource", "statement_date": "", "category": "INFERRED_ONLY", "lineage_id": id_,
                "input_observation_ids": ["ore", id_], "evidence": {"sha256": self.source, "metadata": {}},
            }]
            self.statuses["project", id_] = {
                "project_id": "project", "scope_id": "scope", "statement_id": "statement",
                "source_sha256": self.source, "category": "INFERRED_ONLY", "denominator_basis": "ABSOLUTE_RESOURCE_MASS",
                "formula_id": "approved-oxide", "precision": json.dumps({"unit": "kt", "rounding_interval": bounds}),
            }

    def dytb(self):
        return [row for row in oxide_display_summaries(self.entries, self.statuses, self.survey) if row[0] == "hree_dytb"]

    def test_sum_keeps_display_role_and_propagates_original_bounds(self):
        (_, result, proof, fields), = self.dytb()
        self.assertEqual(result, "0.1045")
        self.assertEqual(fields["badges"], ["CALCULATED"])
        self.assertEqual(fields["input_observation_ids"], ["el_dy2o3", "el_tb4o7", "ore"])
        self.assertEqual(proof["metadata"]["rounding_interval"], ["0.098700", "0.110400"])
        self.assertEqual([v["chemical_basis"] for v in proof["metadata"]["operands"]], ["Dy2O3", "Tb4O7"])

    def test_mismatched_source_quantity_role_and_existing_direct_value_disallow_sum(self):
        right = self.statuses["project", "el_tb4o7"]
        right["statement_id"] = "other"
        self.assertFalse(self.dytb())
        right["statement_id"] = "statement"
        right["denominator_basis"] = "WHOLE_ORE"
        self.assertFalse(self.dytb())
        right["denominator_basis"] = "ABSOLUTE_RESOURCE_MASS"
        self.entries["hree_dytb"] = [{"value": "0.13"}]
        self.assertFalse(self.dytb())

    def test_missing_original_and_historical_unbound_value_disallow_sum(self):
        self.survey.document = lambda _: None
        self.assertFalse(self.dytb())
        self.survey.document = lambda _: True
        self.entries["el_dy2o3"][0]["origin"] = "AS_REPORTED_RESOURCE"
        self.assertFalse(self.dytb())
