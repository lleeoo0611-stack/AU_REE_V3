"""Check the independent Census formula verifier against invalid evidence."""

from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
    from tools.verify_scientific_yield import verify_formula


def native_pair():
    measurements = [
        ("ore_mt", "7.3", "Mt", "TREO"),
        ("grade", "0.96", "%", "TREO"),
        ("nd2o3_ppm", "280", "ppm", "Nd2O3"),
        ("pr6o11_ppm", "60", "ppm", "Pr6O11"),
    ]
    observations, precise_inputs = [], []
    for variable, token, unit, chemical in measurements:
        number = Decimal(token)
        half = Decimal("0.5").scaleb(number.as_tuple().exponent)
        observations.append({
            "raw": {"variable": variable, "observation_id": variable, "raw_value": token, "raw_unit": unit,
                    "chemical_basis": chemical, "source_sha": "exact-source", "material_basis": "WHOLE_ORE",
                    "denominator_basis": "WHOLE_ORE", "statement_id": "a", "scope_id": "b", "project_id": "p"},
            "normalized": {"raw_record_id": variable, "value": token, "unit": unit},
        })
        precise_inputs.append({
            "variable": variable, "raw_token": token, "raw_unit": unit, "normalized_unit": unit,
            "normalized_value": token, "normalized_rounding_interval": [str(number - half), str(number + half)],
        })
    precise_inputs[1].update(normalized_unit="ppm", normalized_value="9600",
                             normalized_rounding_interval=["9550", "9650"])
    return {
        "project_id": "p", "variable": "ndpr_kt", "chemical_basis": "Nd2O3+Pr6O11", "value": "2.482",
        "input_observation_ids": [row[0] for row in measurements],
        "assessment": {
            "formula_id": "contained-native-ndpr-mt-ppm-v1", "status": "APPROVED",
            "source_sha256": "exact-source", "statement_id": "a", "scope_id": "b", "oxide_species": ["Nd2O3", "Pr6O11"],
            "rounding_interval": ["2.45775", "2.50635"], "inputs": precise_inputs,
        },
    }, observations


class ScientificFormulaOracleTests(unittest.TestCase):
    def test_native_component_and_pair_use_printed_precision(self):
        record, inputs = native_pair()
        self.assertEqual(Decimal(verify_formula(record, inputs)["value"]), Decimal("2.482"))
        component = deepcopy(record)
        component.update(variable="pr6o11_kt", chemical_basis="Pr6O11", value="0.438")
        component["input_observation_ids"].remove("nd2o3_ppm")
        displaced = component["assessment"]["inputs"].pop(2)
        self.assertEqual(displaced["variable"], "nd2o3_ppm")
        component["assessment"].update(
            formula_id="contained-native-oxide-mt-ppm-v1", oxide_species=["Pr6O11"],
            rounding_interval=["0.431375", "0.444675"],
        )
        self.assertEqual(Decimal(verify_formula(component, inputs)["value"]), Decimal("0.438"))

    def test_native_pair_rejects_another_mineralogical_species(self):
        record, inputs = native_pair()
        inputs[-1]["raw"]["chemical_basis"] = "Dy2O3"
        with self.assertRaisesRegex(ValueError, "another oxide species"):
            verify_formula(record, inputs)

    def test_native_pair_rejects_another_scope(self):
        record, inputs = native_pair()
        inputs[-1]["raw"]["scope_id"] = "unrelated"
        with self.assertRaisesRegex(ValueError, "mixes statement, scope"):
            verify_formula(record, inputs)

    def test_native_pair_rejects_clipped_reported_precision(self):
        record, inputs = native_pair()
        record["assessment"]["rounding_interval"][0] = "2.458"
        with self.assertRaisesRegex(ValueError, "formula value or interval differs"):
            verify_formula(record, inputs)
