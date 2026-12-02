from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3 import component_derivations as components
from au_ree_v3.census_derivations import CONTAINED_COLUMN, REPORTED_MREO_COLUMN
from au_ree_v3.numeric_routes import Quantity, _component_reason, _derived, _formal_same_row, _formula_path


def quantity(variable, unit, token, locator, basis="TREO", header="Heading"):
    return Quantity(locator, variable, unit, token, locator, header, basis, "CANDIDATE_SQLITE")


class NumericRouteTest(TestCase):
    def test_component_path_requires_pinned_build_and_exact_original_statement(self):
        review = components.REVIEW
        target = {"column": components.COLUMNS["ndpr_kt"]}
        row = {"project_id": review["project_id"], "source_sha256": review["source_sha256"], "physical_page": 6,
               "caption": review["composition_caption"], "row_label": "Total", "row_text": review["composition_row"]}
        official = {key: review[key] for key in ("source_sha256", "scope_id", "statement_id", "effective_date")}
        official.update(origin="FORMAL_DERIVED", formula_registry_sha256=components.REGISTRY_SHA256)
        build = SimpleNamespace(receipt={components.RECEIPT_PIN: components.REGISTRY_SHA256})
        self.assertIsNone(_component_reason(target, official, [row], SimpleNamespace(receipt={})))
        self.assertEqual(_component_reason(target, official, [row], build), "EXISTING_REVIEWED_STATEMENT_FORMAL_DERIVATION")
        self.assertEqual(_component_reason(target, None, [row], build), "REGISTERED_FORMULA_LACKS_GOVERNED_COMPONENT_INPUTS")
        self.assertEqual(_component_reason(target, official, [{**row, "source_sha256": "wrong"}], build),
                         "REGISTERED_FORMULA_FOR_OTHER_ORIGINAL_SCOPE")

    def test_formula_roles_require_normalizable_units_and_exact_chemistry(self):
        ore = quantity("ore_mt", "Mt", "56", "cell 1", None)
        ce_excluded = quantity("grade", "ppm", "1,700", "cell 2", "TREO-CeO2")
        invalid_unit = quantity("grade", "g", "1,700", "cell 2")
        for invalid in (ce_excluded, invalid_unit):
            result = _formula_path(CONTAINED_COLUMN, {}, [ore, invalid])
            self.assertEqual(result["missing_roles"], ["grade"])
        grade = quantity("grade", "%", "2.6", "cell 2")
        path = _formula_path(CONTAINED_COLUMN, {}, [ore, grade])
        self.assertEqual(path["missing_roles"], [])
        self.assertEqual(set(path["registered_formulas"]), {"contained-treo-from-mt-pct-v1"})
        self.assertNotIn("value", path)

    def test_two_different_physical_cells_are_not_one_input_even_with_equal_values(self):
        grade1 = quantity("grade", "ppm", "751", "cell 1")
        grade2 = quantity("grade", "ppm", "751", "cell 2")
        tonnage = quantity("ore_mt", "Mt", "243", "cell 3", None)
        path = _formula_path(CONTAINED_COLUMN, {}, [grade1, grade2, tonnage])
        self.assertEqual(path["ambiguous_roles"], ["grade"])
        self.assertEqual(_derived({"column": CONTAINED_COLUMN}, None, {"row": path}, {}),
                         "AMBIGUOUS_SAME_ROW_FORMULA_INPUTS")

    def test_quantities_in_different_rows_cannot_form_one_pair(self):
        ore = quantity("ore_mt", "Mt", "243", "cell 1", None)
        grade = quantity("grade", "ppm", "751", "cell 2")
        paths = {name: _formula_path(CONTAINED_COLUMN, {}, [value])
                 for name, value in (("row 9", ore), ("row 10", grade))}
        self.assertEqual(_derived({"column": CONTAINED_COLUMN}, None, paths, {}), "MISSING_SAME_ROW_FORMULA_INPUTS")

    def test_wudinna_registered_formula_is_not_shared_with_different_editions(self):
        data = {"project_id": "test", "source_sha256": "different", "physical_page": 3,
                "caption": "Resource Table", "row_label": "Total"}
        self.assertIsNone(_formula_path(REPORTED_MREO_COLUMN, data, []))
        self.assertEqual(_derived({"column": REPORTED_MREO_COLUMN}, None, {}, {}),
                         "REGISTERED_FORMULA_FOR_OTHER_ORIGINAL_SCOPE")

    def test_same_numeric_value_in_different_edition_or_different_scope_does_not_join(self):
        anchor = {"project_id": "P", "source_sha256": "edition A", "physical_page": 2,
                  "caption": "Table 1", "row_label": "Total"}
        selected = {"project_id": "P", "source_sha256": "edition B", "page": 2, "table": "Table 1",
                    "row": "Total", "variable": "grade", "column": "TREO", "raw_unit": "ppm", "raw_value": "751"}
        candidates = [quantity("grade", "ppm", "751", "cell 1", header="TREO")]
        build = SimpleNamespace(observations={"grade": selected})
        self.assertEqual(list(_formal_same_row("P", anchor, candidates, build)), [])
        selected["source_sha256"] = "edition A"
        self.assertEqual(list(_formal_same_row("P", anchor, candidates, build)), [selected])
        official = {"origin": "FORMAL_DERIVED", "source_sha256": "edition A", "scope_id": "scope A",
                    "statement_id": "statement 1", "effective_date": "2025-03-01",
                    "input_observation_ids": ["grade", "ore"], "same_original_row_ids": ["row"]}
        selected.update(scope_id="scope A", statement_id="statement 1", effective_date="2025-03-01",
                        observation_id="grade")
        ore = {**selected, "scope_id": "scope B", "observation_id": "ore"}
        path = {"missing_roles": [], "ambiguous_roles": []}
        paths = {"row": path}
        self.assertEqual(_derived({"column": CONTAINED_COLUMN}, official, paths, {"row": [selected, ore]}),
                         "COMPLETE_ORIGINAL_ROLES_WITHOUT_FORMAL_INPUTS")
        ore["scope_id"] = "scope A"
        self.assertEqual(_derived({"column": CONTAINED_COLUMN}, official, paths, {"row": [selected, ore]}),
                         "EXISTING_EXACT_ROW_FORMAL_DERIVATION")
