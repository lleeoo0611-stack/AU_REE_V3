from unittest import TestCase

from tools.audit_census_derivation_routes import (
    COMPLETE, DENOMINATOR, INDIVIDUAL, _native_input_coverage, _on_route, _position_roles, recipe,
)


class CensusDerivationRouteInventoryTest(TestCase):
    def test_historical_share_label_does_not_require_generic_cerium_adjustment(self):
        group = recipe({"historical_method": DENOMINATOR, "column_id": "magnet_pct_of_treo",
                        "project_id": "AU-2262a37ca19531f08da3"})
        self.assertEqual(group["group"], "MAGNET_SHARE_MATCHED_TREO")
        self.assertNotIn("oxide:Ce2O3", group["roles"])

    def test_verified_disclosure_and_group_mass_require_different_evidence(self):
        disclosure = recipe({"historical_method": COMPLETE, "column_id": "has_four_magnet_oxides"})
        mass = recipe({"historical_method": COMPLETE, "column_id": "recalculated_magnet_oxide_kt"})
        self.assertEqual(disclosure["existing_use"], "GOVERNED_DESCRIPTIVE_DISCLOSURE")
        self.assertEqual(set(mass["roles"]) - set(disclosure["roles"]), {"ore_mt", "grade"})
        self.assertEqual(recipe({"historical_method": INDIVIDUAL, "column_id": "ceo2_kt"})["roles"],
                         ["ore_mt", "grade", "oxide:CeO2"])

    def test_oxide_role_requires_species_unit_and_quantity(self):
        position = {"variable": "nd2o3_ppm", "chemical_basis": "Nd2O3", "native_unit": "ppm"}
        self.assertEqual(_position_roles(position), ["oxide:Nd2O3", "any_disclosed_oxide"])
        self.assertEqual(_position_roles({**position, "native_unit": "kt"}), [])
        self.assertEqual(_position_roles({**position, "variable": "contained_treo_kt"}), [])
        self.assertEqual(_position_roles({"variable": "grade", "chemical_basis": "TREO-CeO2", "native_unit": "ppm"}), [])

    def test_distinct_native_rows_never_supply_one_complete_set(self):
        base = {"source_sha256": "sha A", "physical_page": 5, "row_locator": "PDF page 5, line 15", "qualifiers": {}}
        coverage = _native_input_coverage(
            {"row 1": base, "row 2": {**base, "row_locator": "PDF page 5, line 21"}},
            {"row 1": {"ore_mt": ["ore"]}, "row 2": {"grade": ["grade"]}}, ("ore_mt", "grade"))
        self.assertEqual([row["unbound_roles"] for row in coverage], [["grade"], ["ore_mt"]])

    def test_governed_shadow_join_checks_all_edition_scope_and_statement_fields(self):
        source = {"source_sha256": "sha A", "scope_id": "scope 1", "statement_id": "statement 1"}
        context = {"inputs": [{**source, "physical_page": 6, "table": "Table 5", "row": "Total"}],
                   "context": dict(source)}
        same_row = {"x": {**source, "physical_page": 6, "table": "Table 5: Wolverine Total", "row_label": "Total"}}
        self.assertTrue(_on_route(context, same_row, require_all_inputs=True))
        context["inputs"].append({**context["inputs"][0], "scope_id": "scope 2"})
        self.assertFalse(_on_route(context, same_row, require_all_inputs=True))
