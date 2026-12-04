"""Independent oracle and rejection tests for same-cutoff JORC category sums."""

from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from au_ree_v3.census_composition_formulas import (
    CLASSIFIED_FORMULA, Quantity, REGISTRY_SHA256, REGISTRY_V2_SHA256, evaluate_formula, load_policy, registered_formula,
)
from au_ree_v3.classified_oxide_mass import CLASSIFIED_OXIDE_EVIDENCE, GROUP, JUPITER_REVIEW, read_original, selected_operand_evidence
from au_ree_v3.census_display_statement_context import oxide_display_summaries
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_measurements import ResourceCell, ResourceStatement

# The printed data on physical page 19 are transcribed independently of the reader.
_HEAD = "Cut- Million TREO MREO La2O3 CeO2 Pr6O11 Nd2O3 Sm2O3 Eu2O3 Gd2O3 Tb4O7 Dy2O3 Ho2O3 Er2O3 Tm2O3 Yb2O3 Lu2O3 Y2O3 Sc2O3 Ga2O3 Fe"
_UNIT = "off Tonnes ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm ppm %"
_INDICATED = "1000 160 1,700 420 320 750 84 310 49 10 31 4 18 3 8 1 6 1 89 45 40 11"
_INFERRED = "1000 1500 1,700 380 350 770 82 280 41 8 25 3 14 2 6 1 5 1 72 36 40 7.5"
_CAPTION = "Table 8 | Jupiter Mineral Resource tonnages and key element grades by TREO cut-offs September 2026."
_PRECISION = "Grades and tonnages are rounded to 2 significant figures in accordance with the JORC Code (2012 Edition)"
_SCOPE = "Indicated Resources comprise 160 million tonnes at 1,700 ppm TREO and Inferred Resources comprise 1.5 billion tonnes at 1,700 ppm TREO, for a combined Mineral Resource of 1.7 billion tonnes at 1,700 ppm TREO."
_DRY = "The resource estimates are expressed on a dry tonnage basis."


def _fixture(inferred=_INFERRED, scope=_SCOPE, dry=_DRY):
    pages = [""] * 35
    pages[17], pages[34] = scope, dry
    pages[18] = "\n".join((_CAPTION, _HEAD, _UNIT, "Indicated Resources", _INDICATED, "Inferred Resources", inferred, _PRECISION))
    return PDFDocument(JUPITER_REVIEW["source_sha256"], tuple(pages), "fixed-source-layout-fixture")


def _q(*args):
    return Quantity(*(Decimal(value) for value in args))


class ClassifiedOxideMassTests(unittest.TestCase):
    def test_ndpr_display_replays_both_formal_components_and_the_exact_original(self):
        review = JUPITER_REVIEW
        project, source = review["project_id"], review["source_sha256"]
        base = {"project_id": project, "source_sha256": source, "scope": review["scope"], "scope_id": "scope",
                "statement_id": "statement", "category": review["category"], "effective_date": review["effective_date"],
                "material_basis": "WHOLE_ORE", "release_id": "frozen", "temporal_decision_id": "gate",
                "temporal_status": "ELIGIBLE"}
        statuses, entries = {}, {}
        for key, token, unit, target, value in (("ore_mt", "1.7", "Bt", "Mt", "1700"),
                                                ("treo_grade_pct", "1,700", "ppm", "%", "0.17")):
            statuses[project, key] = {**base, "value_origin": "FORMAL_SELECTION", "observation_id": key, "value": value,
                                       "unit": target, "raw_value": token, "raw_unit": unit, "chemical_basis": "TREO",
                                       "precision": json.dumps({"significant_figures": 2})}
        for species, column, value, low, high in (("Nd2O3", "Nd2O3_氧化釹_kt", "469.600", "446.025", "493.725"),
                                                 ("Pr6O11", "Pr6O11_氧化鐠_kt", "136.440", "131.1175", "141.8175")):
            field = "el_" + species.lower()
            formula = registered_formula(column, CLASSIFIED_FORMULA.id, REGISTRY_V2_SHA256)
            statuses[project, field] = {**base, "column": column, "denominator_basis": "ABSOLUTE_RESOURCE_MASS",
                                        "formula_id": formula["id"], "formula_sha256": formula["sha256"],
                                        "precision": json.dumps({"unit": "kt", "rounding_interval": [low, high]})}
            entries[field] = [{"origin": "FORMAL_DERIVED", "badges": ["VERIFIED"], "formal_key": [project, field],
                               "lineage_id": field, "basis": species, "value": value, "unit": "kt", "material": "WHOLE_ORE",
                               "statement_id": "statement", "scope": review["scope"], "category": review["category"],
                               "statement_date": review["effective_date"], "input_observation_ids": ["ore_mt", "treo_grade_pct"],
                               "evidence": {"sha256": source, "metadata": {}}}]

        def displayed(document):
            survey = SimpleNamespace(document=lambda sha: document if sha == source else None)
            return [row for row in oxide_display_summaries(entries, statuses, survey) if row[0] == "ndpr"]

        (_, value, proof, fields), = displayed(_fixture())
        self.assertEqual((value, fields["unit"], fields["badges"]), ("606.040", "kt", ["CALCULATED"]))
        self.assertEqual(proof["metadata"]["rounding_interval"], ["577.1425", "635.5425"])
        self.assertEqual(proof["metadata"]["classified_source_rows"]["physical_page"], 19)
        self.assertFalse(displayed(None))
        self.assertFalse(displayed(_fixture(inferred=_INFERRED.replace("82 280", "82 281"))))
        statuses[project, "treo_grade_pct"]["temporal_status"] = "CANDIDATE"
        self.assertFalse(displayed(_fixture()))
        statuses[project, "treo_grade_pct"]["temporal_status"] = "ELIGIBLE"
        entries["ndpr"] = [{"value": "22", "unit": "% of TREO"}]
        self.assertFalse(displayed(_fixture()))

    def test_published_rows_round_to_the_selected_total_and_can_be_evaluated(self):
        evidence = read_original(_fixture(), JUPITER_REVIEW)
        ore = _q(1700, 1650, 1750)
        treo = _q(1700, 1699, 1701)
        expected = {
            "CeO2": ("1275.000", "1224.725", "1325.825"),
            "Nd2O3": ("469.600", "446.025", "493.725"),
            "Pr6O11": ("136.440", "131.1175", "141.8175"),
            "Y2O3": ("122.240", "117.3925", "127.1425"),
        }
        for species, bounds in expected.items():
            with self.subTest(species=species):
                actual = evaluate_formula(GROUP, (ore, treo), context={"included_members": [species],
                    CLASSIFIED_OXIDE_EVIDENCE: evidence})
                self.assertEqual(actual, _q(*bounds))

    def test_requires_original_cutoff_each_category_and_scoped_dry_basis(self):
        for document in (_fixture(inferred=_INFERRED.replace("1000", "800")),
                         _fixture(inferred=f"{_INFERRED}\n{_INFERRED}"),
                         _fixture(scope="Indicated Resources only"), _fixture(dry="Tonnage moisture is unknown")):
            with self.assertRaises(ValueError):
                read_original(document, JUPITER_REVIEW)

    def test_rejects_incompatible_ore_chemistry_and_material(self):
        evidence = read_original(_fixture(), JUPITER_REVIEW)
        context = {"included_members": ["CeO2"], CLASSIFIED_OXIDE_EVIDENCE: evidence}
        with self.assertRaisesRegex(ValueError, "does not reconcile"):
            evaluate_formula(GROUP, (_q(1200, 1150, 1250), _q(1700, 1699, 1701)), context=context)
        wrong_material = {**evidence, "material_basis": "HEAVY_MINERAL"}
        with self.assertRaises(ValueError):
            evaluate_formula(GROUP, (_q(1700, 1650, 1750), _q(1700, 1699, 1701)),
                             context={**context, CLASSIFIED_OXIDE_EVIDENCE: wrong_material})
        wrong_chemistry = deepcopy(evidence)
        wrong_chemistry["rows"][1]["tokens"][5] = "1770"
        wrong_chemistry["rows"][1]["quote"] = " ".join(wrong_chemistry["rows"][1]["tokens"])
        with self.assertRaisesRegex(ValueError, "oxides do not reconcile"):
            evaluate_formula(GROUP, (_q(1700, 1650, 1750), _q(1700, 1699, 1701)),
                             context={**context, CLASSIFIED_OXIDE_EVIDENCE: wrong_chemistry})

    def test_only_the_exact_capture_attaches_readings_and_v1_is_unchanged(self):
        review = JUPITER_REVIEW
        args = {"cutoff": "1000", "cutoff_unit": "ppm", "cutoff_analyte": "TREO", "scope": review["scope"],
                "category": review["category"], "effective_date": review["effective_date"], "primary": True,
                "resource_class": "MINERAL_RESOURCE", "reporting_standard": "JORC 2012", "treo_members": tuple(_HEAD.split()[4:19]),
                "measurements": (ResourceCell("grade", "1700", "ppm", 4, "Table 2", "Total", "TREO", "Total 1.7 1700"),)}
        statement = ResourceStatement(**args)
        self.assertIs(selected_operand_evidence(statement, review["project_id"], _fixture(), "f" * 64), statement)
        bound = selected_operand_evidence(statement, review["project_id"], _fixture(), review["source_capture_sha256"])
        self.assertIn(CLASSIFIED_OXIDE_EVIDENCE, bound.measurements[0].evidence_context)
        root = Path(__file__).resolve().parents[1] / "config/research_profiles"
        self.assertEqual(load_policy(root / "census_composition_formulas_v1.json")["registry_sha256"], REGISTRY_SHA256)
        self.assertEqual(load_policy(root / "census_composition_formulas_v2.json")["registry_sha256"], REGISTRY_V2_SHA256)
        self.assertIsNone(registered_formula("CeO2_氧化鈰_kt", CLASSIFIED_FORMULA.id, REGISTRY_SHA256))
        self.assertEqual(registered_formula("CeO2_氧化鈰_kt", CLASSIFIED_FORMULA.id, REGISTRY_V2_SHA256)["output_unit"], "kt")
