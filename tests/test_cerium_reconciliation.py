"""Evidence, stoichiometry and precision regressions for research decision 12."""

from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
import json
from types import SimpleNamespace
import unittest

from au_ree_v3.cerium_reconciliation import (
    CERIUM_FLAG, cerium_factor, reconcile_cerium_quantity, replay_cerium_quantity, verify_cerium_component,
    verify_cerium_statement,
)
from au_ree_v3.comparability import TOTAL_REO_15, normalize_input
from au_ree_v3.documents import DocumentError, PDFDocument
from au_ree_v3.normalization import reported_interval
from au_ree_v3.resource_measurements import ResourceCell, ResourceStatement


def _span(text, token, line, offset=0):
    column = text.index(token, offset) + 1
    return {"page": 1, "line": line, "start": column, "end": column + len(token) - 1}


def _anchor(span):
    return {"physical_page": span["page"], "line": span["line"],
            "start_column": span["start"], "end_column": span["end"]}


def _statement(oxide="Ce2O3"):
    caption = "Table 1: Scope A JORC Mineral Resource Estimate"
    header = "Category  TREO     Ce2O3"
    units = "          ppm      ppm"
    totals = "Total     889      168.7"
    definition = "TREO: the sum of " + ", ".join(oxide if member == "CeO2" else member for member in TOTAL_REO_15) + "."
    pdf = PDFDocument("a" * 64, ("\n".join((caption, header, units, totals, "", definition)),), "fixture-layout")
    grade = ResourceCell(
        "grade", "889", "ppm", 1, caption, "Total", "TREO", totals,
        chemical_basis="TREO", material_basis="WHOLE_ORE", denominator_basis="WHOLE_ORE",
        evidence_context={"native_table_binding": {
            "value_anchor": _anchor(_span(totals, "889", 4)),
            "header_anchor": _anchor(_span(header, "TREO", 2)),
            "unit_anchor": _anchor(_span(units, "ppm", 3)),
        }},
    )
    ore = ResourceCell("ore_mt", "1", "Mt", 1, caption, "Total", "Tonnage", totals, material_basis="WHOLE_ORE")
    statement = ResourceStatement("Scope A", "570", "2026-11-11", True, (ore, grade), ((1, definition),),
                                  cutoff_unit="ppm", cutoff_analyte="MREO", resource_class="MINERAL_RESOURCE")
    binding = {"grade": {"species": _span(header, "Ce2O3", 2), "unit": _span(units, "ppm", 3, offset=13),
                         "value": _span(totals, "168.7", 4)}}
    return pdf, statement, binding


class CeriumReconciliationTests(unittest.TestCase):
    def test_factor_uses_molecular_mass_and_conserves_cerium_on_round_trip(self):
        point, low, high = cerium_factor("Ce2O3", "CeO2")
        reverse, reverse_low, reverse_high = cerium_factor("CeO2", "Ce2O3")
        formula = Fraction(2 * (140116 + 2 * 15999), 2 * 140116 + 3 * 15999)
        with localcontext() as arithmetic:
            arithmetic.prec = 65
            oracle = Decimal(formula.numerator) / formula.denominator
            self.assertLess(abs(point - oracle), Decimal("1e-59"))
            self.assertLess(abs(Decimal("168.7") * point * reverse - Decimal("168.7")), Decimal("1e-57"))
            self.assertLess(low, point)
            self.assertLess(point, high)
            self.assertLess(reverse_low * low, 1)
            self.assertGreater(reverse_high * high, 1)

    def test_exact_row_correction_preserves_raw_ore_cutoff_and_printed_interval(self):
        pdf, raw, binding = _statement()
        got = verify_cerium_statement(pdf, binding, raw, TOTAL_REO_15)
        ore = got.measurements[0]
        self.assertEqual((ore.token, ore.value, ore.raw_unit), ("1", "1", "Mt"))
        self.assertEqual((got.cutoff, got.cutoff_unit, got.cutoff_analyte), ("570", "ppm", "MREO"))
        self.assertEqual(got.research_flags, (CERIUM_FLAG,))
        verified = got.measurements[1]
        self.assertEqual((verified.token, verified.raw_unit), ("889", "ppm"))
        self.assertGreater(Decimal(verified.value), Decimal(889))
        correction = got.chemical_reconciliation["quantities"]["grade"]
        self.assertEqual(correction["raw_cerium"]["token"], "168.7")
        self.assertEqual(correction["raw_cerium"]["anchors"]["value"]["line"], 4)
        self.assertIn("Ce2O3", got.chemical_reconciliation["source_treo_members"])
        self.assertIn("CeO2", got.chemical_reconciliation["normalized_treo_members"])
        expected = reconcile_cerium_quantity(reported_interval("168.7"), total=reported_interval("889"))
        original = SimpleNamespace(variable="grade", source_sha=pdf.source_sha256, category=raw.category,
                                   raw_value="889", raw_unit="ppm", material_basis="WHOLE_ORE")
        normalized = SimpleNamespace(value=verified.value, unit="ppm", material_basis="WHOLE_ORE")
        self.assertEqual(replay_cerium_quantity(original, normalized, raw.scope, got.chemical_reconciliation), expected)
        with self.assertRaisesRegex(ValueError, "independently recomputed value"):
            replay_cerium_quantity(original, SimpleNamespace(**{**vars(normalized), "value": "900"}),
                                   raw.scope, got.chemical_reconciliation)

    def test_existing_normalization_contract_preserves_original_chemistry(self):
        pdf, raw, binding = _statement()
        got = verify_cerium_statement(pdf, binding, raw, TOTAL_REO_15)
        payload = {"extraction_strategy": "native-resource-table-v1", "native_table_binding": {},
                   "chemical_reconciliation": got.chemical_reconciliation}
        original = SimpleNamespace(
            variable="grade", source_sha=pdf.source_sha256, category=raw.category, raw_record_id="obs",
            raw_value="889", raw_unit="ppm", material_basis="WHOLE_ORE", denominator_basis="WHOLE_ORE",
            chemical_basis="TREO", project_id="P", scope_id="S", deposit_id=None, statement_id="A",
            effective_date=raw.effective_date, observation_role="HISTORICAL_MEASUREMENT",
            original_payload=json.dumps(payload),
        )
        normalized = SimpleNamespace(value=got.measurements[1].value, unit="ppm", material_basis="WHOLE_ORE")
        item = SimpleNamespace(
            raw=original, candidate=normalized, scope=SimpleNamespace(name=raw.scope),
            anchor=SimpleNamespace(anchor_id="anchor"), source=SimpleNamespace(sha256=pdf.source_sha256),
            temporal_trace={"status": "ELIGIBLE", "decision_id": "b" * 64},
            validation=SimpleNamespace(cutoff="2026-11-28"),
        )
        receipt = normalize_input(item, "%")
        self.assertTrue(receipt.verify())
        self.assertEqual(receipt.status, "NORMALIZED")
        self.assertIn("Ce2O3", receipt.original_context["treo_members"])
        self.assertIn("CeO2", receipt.target_context["treo_members"])
        with localcontext() as arithmetic:
            arithmetic.prec = 80
            self.assertEqual(Decimal(receipt.value) * 10_000, Decimal(normalized.value))

    def test_ceo2_definition_conflict_is_never_relabelled_or_double_counted(self):
        pdf, original, binding = _statement("CeO2")
        with self.assertRaisesRegex(DocumentError, "PRINTED_CERIUM_SPECIES_CONFLICTS_WITH_TREO_DEFINITION"):
            verify_cerium_statement(pdf, binding, original, TOTAL_REO_15)
        self.assertEqual(original.measurements[1].value, "889")

    def test_independent_component_does_not_require_a_treo_sum_definition(self):
        pdf, original, binding = _statement("CeO2")
        proof = binding["grade"]
        component = replace(original.measurements[1], chemical_basis="Ce2O3", token="168.7", column="Ce2O3",
                            variable="ce2o3_ppm", evidence_context={"native_table_binding": {
                                "value_anchor": _anchor(proof["value"]), "header_anchor": _anchor(proof["species"]),
                                "unit_anchor": _anchor(proof["unit"]),
                            }})
        got = verify_cerium_component(pdf, component, "ppm")
        value, low, high = reconcile_cerium_quantity(reported_interval("168.7"))
        self.assertEqual((got["raw_token"], got["raw_unit"], got["target_species"]), ("168.7", "ppm", "CeO2"))
        self.assertEqual((got["normalized_decimal"], got["normalized_interval"]), (str(value), [str(low), str(high)]))
        with self.assertRaisesRegex(DocumentError, "CERIUM_COMPONENT_SCOPE_OR_SPECIES_UNBOUND"):
            verify_cerium_component(pdf, replace(component, denominator_basis="CONCENTRATE"), "ppm")

    def test_contained_mass_reconciliation_keeps_original_unit_and_target_interval(self):
        pdf, original, binding = _statement()
        header, units, row = "Category  TREO       Ce2O3", "          t          t", "Total     108954     20677"
        mass_pdf = replace(pdf, pages=(pdf.pages[0] + "\n\n" + "\n".join((header, units, row)),))
        contained = ResourceCell(
            "contained_treo_kt", "108954", "t", 1, "Table 2", "Total", "TREO", row,
            chemical_basis="TREO", material_basis="WHOLE_ORE", evidence_context={"native_table_binding": {
                "value_anchor": _anchor(_span(row, "108954", 10)),
                "header_anchor": _anchor(_span(header, "TREO", 8)),
                "unit_anchor": _anchor(_span(units, "t", 9)),
            }},
        )
        review = {**binding, "contained_treo_kt": {"value": _span(row, "20677", 10),
                  "species": _span(header, "Ce2O3", 8), "unit": _span(units, "t", 9, offset=13)}}
        transformed = verify_cerium_statement(
            mass_pdf, review, replace(original, measurements=(*original.measurements, contained)), TOTAL_REO_15,
        ).measurements[-1]
        self.assertEqual((transformed.token, transformed.raw_unit, transformed.normalized_unit),
                         ("108954", "t", "kt TREO"))
        self.assertEqual(transformed.chemical_correction["raw_cerium"]["token"], "20677")
        with localcontext() as arithmetic:
            arithmetic.prec = 80
            point, low, high = reconcile_cerium_quantity(reported_interval("20677"), total=reported_interval("108954"))
            self.assertEqual(Decimal(transformed.value), point / 1000)
            self.assertEqual(tuple(map(Decimal, transformed.chemical_correction["normalized_interval"])),
                             (low / 1000, high / 1000))

    def test_unbound_definition_wrong_row_and_missing_component_each_block(self):
        pdf, original, binding = _statement()
        with self.assertRaisesRegex(DocumentError, "CERIUM_TREO_INCLUSION_UNPROVEN"):
            verify_cerium_statement(pdf, binding, replace(original, context=()), TOTAL_REO_15)
        other_row = replace(pdf, pages=(pdf.pages[0] + "\nTotal     123      123.4",))
        with self.assertRaisesRegex(DocumentError, "CERIUM_SAME_ROW_SPECIES_AND_UNIT_UNBOUND"):
            verify_cerium_statement(other_row, {"grade": {**binding["grade"],
                                    "value": {**binding["grade"]["value"], "line": 7}}}, original, TOTAL_REO_15)
        with self.assertRaisesRegex(DocumentError, "CERIUM_COMPONENT_REQUIRED_FOR_EACH_TREO_QUANTITY"):
            verify_cerium_statement(pdf, {}, original, TOTAL_REO_15)
