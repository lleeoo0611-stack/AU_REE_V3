from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_composition_formulas import (
    BY_GROUP, FORMULAS, MAGNET, SPECIES, Quantity, evaluate_formula, load_policy, valid_input_variables,
)
from au_ree_v3.comparability import resource_context


def q(point, low=None, high=None):
    return Quantity(Decimal(str(point)), Decimal(str(point if low is None else low)),
                    Decimal(str(point if high is None else high)))


class CensusCompositionFormulaTest(TestCase):
    def test_resource_context_keeps_exact_dates_complete_and_public_bounds_distinct(self):
        def context(effective_date, temporal_trace):
            raw = SimpleNamespace(
                statement_id="statement", effective_date=effective_date, category="INFERRED_ONLY",
                original_payload='{"cutoff_grade":"430","cutoff_unit":"ppm","cutoff_analyte":"TREO"}',
            )
            return resource_context(SimpleNamespace(
                raw=raw, scope=SimpleNamespace(scope_id="scope"), temporal_trace=temporal_trace,
                source=SimpleNamespace(sha256="source-sha", source_key="source-key"),
            ))

        day = "2023-06-14"
        exact = context(day, {})
        bound = context(None, {"historical_date_upper_bound": day})
        self.assertNotIn(None, exact)
        self.assertNotIn(None, bound)
        self.assertNotEqual(exact, bound)
        self.assertIn(None, context(None, {}))

    def test_policy_covers_each_frozen_group(self):
        import json
        root = Path(__file__).resolve().parents[1]
        targets = json.loads((root / "docs/research/census_derivation_route_inventory_v1.json").read_bytes())
        self.assertEqual({formula.group for formula in FORMULAS}, set(targets["group_inventory"]))
        self.assertEqual(sum(group["cells"] for group in targets["group_inventory"].values()), 120)
        self.assertTrue(load_policy(root / "config/research_profiles/census_composition_formulas_v1.json"))

    def test_component_and_three_complete_groups_use_decimal_source_bounds(self):
        base = [q(7.3, 7.25, 7.35), q(9600, 9550, 9650)]
        oxide = evaluate_formula("INDIVIDUAL_OXIDE_MASS", [*base, q(170, 169.5, 170.5)],
                                 context={"included_members": ["La2O3"]})
        self.assertEqual(oxide, q("1.241", "1.228875", "1.253175"))
        for group in ("COMPLETE_NdPr_MASS", "COMPLETE_HREE8_MASS", "COMPLETE_MAGNET4_MASS"):
            members = BY_GROUP[group].spec["required_members"]
            measured = [q(100) for _ in members]
            result = evaluate_formula(group, [q(10), q(1500), *measured], context={"included_members": members})
            self.assertEqual(result, q(len(measured)))
            with self.assertRaisesRegex(ValueError, "COMPLETE"):
                evaluate_formula(group, [q(10), q(1500), *measured[:-1]], context={"included_members": members[:-1]})

    def test_disclosure_and_count_use_unique_oxide_species(self):
        self.assertIs(evaluate_formula("FOUR_MAGNET_OXIDE_DISCLOSURE", (), context={"included_members": MAGNET}), True)
        args = {"included_members": ["Nd2O3", "Pr6O11"], "exhaustive_original_table_inventory": True}
        self.assertEqual(evaluate_formula("DISCLOSED_CANONICAL_MEMBER_COUNT", [], context=args), q(2))
        with self.assertRaisesRegex(ValueError, "DUPLICATE"):
            evaluate_formula("DISCLOSED_CANONICAL_MEMBER_COUNT", [],
                             context={**args, "included_members": ["Dy2O3", "Dy2O3"]})

    def test_partial_mass_and_ratio_keep_unknown_members_and_positive_denominator(self):
        members = ["La2O3", "Nd2O3"]
        args = {"included_members": members, "missing_members": sorted(set(SPECIES) - set(members)),
                "exhaustive_original_table_inventory": True, "formal_positive_treo_mass": True}
        base = (q(10), q(1000))
        values = (q(200), q(150))
        self.assertEqual(evaluate_formula("PARTIAL_DISCLOSED_OXIDE_MASS", (*base, *values), context=args), q("3.5"))
        self.assertEqual(evaluate_formula("PARTIAL_DISCLOSED_OXIDE_SHARE", (*base, q(10), *values), context=args), q(".35"))
        with self.assertRaisesRegex(ValueError, "LEDGER"):
            evaluate_formula("PARTIAL_DISCLOSED_OXIDE_MASS", (*base, *values),
                             context={**args, "missing_members": []})
        with self.assertRaisesRegex(ValueError, "NONPOSITIVE"):
            evaluate_formula("PARTIAL_DISCLOSED_OXIDE_SHARE", (*base, q(0), *values), context=args)
        with self.assertRaisesRegex(ValueError, "POSITIVE_TREO"):
            evaluate_formula("PARTIAL_DISCLOSED_OXIDE_SHARE", (*base, q(10), *values),
                             context={**args, "formal_positive_treo_mass": False})

    def test_magnet_ratio_reuses_the_same_statement_treo_denominator(self):
        args = {"included_members": MAGNET, "formal_positive_treo_mass": True}
        actual = evaluate_formula("MAGNET_SHARE_MATCHED_TREO", (q(10), q(1000), q(10), *[q(100)] * 4), context=args)
        self.assertEqual(actual, q(40))

    def test_reconciliation_requires_original_identity_and_exact_block_membership(self):
        aggregate = {"included_members": ["CeO2"], "same_named_group_population": True,
                     "exact_printed_component_species": True}
        inputs = [q(4), q(9), q(5)]
        self.assertEqual(evaluate_formula("AGGREGATE_OXIDE_MASS_RECONCILIATION", inputs, context=aggregate), q(4))
        with self.assertRaisesRegex(ValueError, "RECONCILIATION"):
            evaluate_formula("AGGREGATE_OXIDE_MASS_RECONCILIATION", [q(4), q(8), q(5)], context=aggregate)
        cases = {"included_members": ["Y2O3"], "blocks": ["Block 1", "Block 2"],
                 "exhaustive_mutually_exclusive_block_scope": True}
        block = [q(10), q(2), q(4), q(200), q(".8"), q(6), q(200), q("1.2")]
        self.assertEqual(evaluate_formula("DISJOINT_BLOCK_OXIDE_MASS_SUM", block, context=cases), q(2))
        with self.assertRaisesRegex(ValueError, "DISJOINT"):
            evaluate_formula("DISJOINT_BLOCK_OXIDE_MASS_SUM", block, context={**cases, "blocks": ["Block 1"] * 2})

    def test_source_defined_cerium_difference_rejects_unproven_denominator(self):
        keys = {"included_members": ["CeO2"], "sole_source_definition_difference_is_ceo2": True}
        inputs = (q(100), q(890, 889.5, 890.5), q(660, 659.5, 660.5))
        actual = evaluate_formula("CERIUM_MASS_FROM_PAIRED_TREO_GRADES", inputs, context=keys)
        self.assertEqual(actual, q(23, "22.9", "23.1"))
        with self.assertRaisesRegex(ValueError, "DEFINITIONS"):
            evaluate_formula("CERIUM_MASS_FROM_PAIRED_TREO_GRADES", inputs, context={"included_members": ["CeO2"]})

    def test_ndpr_aggregate_requires_publisher_group_chemistry(self):
        context = {"included_members": ["Nd2O3", "Pr6O11"], "exact_reported_ndpr_oxide_definition": {"quote": "NdPr = Nd2O3 + Pr6O11"}}
        actual = evaluate_formula("REPORTED_NDPR_AGGREGATE_MASS", (q(98), q(890), q(220)), context=context)
        self.assertEqual(actual, q("21.56"))
        rule = BY_GROUP["REPORTED_NDPR_AGGREGATE_MASS"]
        self.assertTrue(valid_input_variables(rule.id, "ndpr_kt", ("ore_mt", "grade", "ndpr_ppm")))
        self.assertFalse(valid_input_variables(rule.id, "ndpr_kt", ("grade", "ore_mt", "ndpr_ppm")))
