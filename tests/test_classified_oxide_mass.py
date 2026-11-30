"""Independent oracle and rejection tests for same-cutoff JORC category sums."""

from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import unittest

from au_ree_v3.census_composition_formulas import (
    CLASSIFIED_FORMULA, Quantity, REGISTRY_SHA256, REGISTRY_V2_SHA256, evaluate_formula, load_policy, registered_formula,
)
from au_ree_v3.classified_oxide_mass import CLASSIFIED_OXIDE_EVIDENCE, GROUP, JUPITER_REVIEW, read_original, selected_operand_evidence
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
