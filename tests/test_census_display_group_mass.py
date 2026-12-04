"""Display mass aggregates preserve approved quantities and full operand lineage."""

import json
from types import SimpleNamespace
import unittest

from au_ree_v3.census_composition_formulas import registered_formula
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

    def magnet(self):
        return [row for row in oxide_display_summaries(self.entries, self.statuses, self.survey) if row[0] == "magnet_reo"]

    def add_frozen_magnet_derivation(self):
        exemplar = self.entries["el_dy2o3"][0]
        status = self.statuses["project", "el_dy2o3"]
        for species, value, bounds in (("Nd2O3", "1.650", ["1.56975", "1.73075"]),
                                       ("Pr6O11", "0.561", ["0.53025", "0.59225"])):
            field = "el_" + species.lower()
            self.entries[field] = [{**exemplar, "formal_key": ["project", field], "basis": species, "value": value,
                                    "lineage_id": field, "input_observation_ids": ["ore", field]}]
            self.statuses["project", field] = {**status, "precision": json.dumps({"unit": "kt", "rounding_interval": bounds})}
        column = "磁性元素重算值_NdPrTbDy_kt"
        formula = registered_formula(column, "census-complete-magnet4-mass-v1")
        target = self.statuses["project", "recalculated_magnet_oxide_kt"] = {
            **status, "column": column, "value_origin": "FORMAL_DERIVED", "lineage_id": "frozen-magnet", "unit": "kt",
            "value": "2.3155", "chemical_basis": "Dy2O3+Nd2O3+Pr6O11+Tb4O7", "formula_id": formula["id"],
            "formula_sha256": formula["sha256"], "input_observation_ids": json.dumps(["ore", *self.entries]),
            "precision": json.dumps({"unit": "kt", "rounding_interval": ["2.198700", "2.433400"]}),
        }
        return target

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

    def test_magnet_mass_replays_the_frozen_registered_formula_and_operands(self):
        self.assertFalse(self.magnet())
        self.add_frozen_magnet_derivation()
        (_, value, proof, fields), = self.magnet()
        self.assertEqual((value, fields["unit"], fields["badges"]), ("2.3155", "kt", ["CALCULATED"]))
        self.assertEqual(proof["metadata"]["rounding_interval"], ["2.198700", "2.433400"])
        self.assertEqual(proof["metadata"]["derived_lineage_id"], "frozen-magnet")
        self.assertEqual([part["chemical_basis"] for part in proof["metadata"]["operands"]],
                         ["Dy2O3", "Nd2O3", "Pr6O11", "Tb4O7"])

    def test_magnet_mass_rejects_changed_scope_formula_amount_or_input(self):
        target = self.add_frozen_magnet_derivation()
        for key, wrong in (("scope_id", "another-scope"), ("formula_sha256", "unexpected-formula"),
                           ("value", "2.316"), ("input_observation_ids", '["ore"]'),
                           ("precision", '{"unit":"kt","rounding_interval":["0","3"]}')):
            with self.subTest(key=key):
                original = target[key]
                target[key] = wrong
                self.assertFalse(self.magnet())
                target[key] = original
        self.entries["magnet_reo"] = [{"value": "211", "unit": "ppm"}]
        self.assertFalse(self.magnet())
