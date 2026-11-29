"""Check independent Decimal and exact source witnesses for scoped R1 challenges."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest

from au_ree_v3.cohort_resource_review import replay_total_category
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.documents import DocumentCache, DocumentError, PDFDocument
from au_ree_v3.resource_extraction import _chemical_species, native_resource_table, reported_table_cutoff
from au_ree_v3.resource_selection import _statement_issue, primary_treo_cutoff_issue, resource_category_issue
from au_ree_v3.resource_table_binding import Span, reviewed_table_rows
from au_ree_v3.sources import ContentStore


ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "config/research_profiles"
SCRIPT = ROOT / "tools/audit_resource_statement_holds.py"
CHALLENGE = PROFILES / "resource_comparability_challenge_v1.json"
COHORT = ROOT / "tests/fixtures/historical_resource_statement_review_v1.json"


def _reviewed_grade_column():
    return {"variable": "grade", "header": "TREO", "header_line": 1,
            "unit": "ppm", "unit_label": "ppm", "unit_line": 2}


class ResourceComparisonMathTest(unittest.TestCase):
    def test_new_resource_admission_keeps_cutoff_chemistry_distinct(self):
        self.assertIsNotNone(resource_category_issue("INFERRED_ONLY"))
        self.assertIsNone(resource_category_issue("INFERRED_ONLY", r1_v2=True))
        self.assertIsNotNone(resource_category_issue("EXPLORATION_TARGET", r1_v2=True))
        self.assertIsNotNone(primary_treo_cutoff_issue("TREO-CeO2", "ppm", "400"))
        self.assertIsNone(primary_treo_cutoff_issue("TREO-CeO2", "ppm", "400", r1_v2=True))
        for basis, unit, token in (("NdPr", "ppm", "430"), ("Nb2O5", "%", "0.25"), ("TREO-CeO2", "ppm", "0")):
            self.assertIsNotNone(primary_treo_cutoff_issue(basis, unit, token, r1_v2=True))

    def test_total_category_requires_distinct_preceding_classes_within_own_table(self):
        first = "Table 1 Another Resource"
        caption = "Table 2 Test Mineral Resource"
        text = (first, "Measured  1", "Indicated  2", "Inferred  3", "Total  6",
                caption, "Meas  10", "Ind  20", "For personal use only", "Inf  30", "Total  60")
        row = SimpleNamespace(physical_page=1, row_line=11)
        anchors = (Span(1, 6, 1, len(caption), caption),)
        document = PDFDocument("a" * 64, ("\n".join(text),), "test")
        result = replay_total_category(document, row, anchors)
        self.assertEqual(result["category"], "MEASURED_INDICATED_INFERRED_TOTAL")
        self.assertEqual(result["status"], "PASS")
        self.assertEqual([item["locator"] for item in result["proof"]],
                         [f"PDF page 1, line {line}" for line in (7, 8, 10, 11)])

        inferred_only = (*text[:6], "", "", "", text[9], "Total  30")
        missing = PDFDocument("b" * 64, ("\n".join(inferred_only),), "test")
        self.assertEqual(replay_total_category(missing, row, anchors)["reason"],
                         "INFERRED_ONLY_NOT_APPROVED_FOR_FORMAL_RESOURCE")
        duplicate = PDFDocument("c" * 64, ("\n".join((*text[:8], "Ind  20", *text[9:])),), "test")
        self.assertEqual(replay_total_category(duplicate, row, anchors)["status"], "BLOCKED")

    def test_numbered_notes_keep_table_and_row_scope(self):
        title = "Table 1 Sample Mineral Resource Summary"
        page = "\n".join((title, "Notes:", "(1) Above 100 ppm TREO-CeO2 cut-off.",
                          "(2) Above 200 ppm TREO cut-off.", "", "Table 2 A different resource",
                          "Notes:", "(1) Above 300 ppm TREO cut-off."))
        anchors = (Span(1, 1, 1, len(title), title),)
        self.assertIsNone(reported_table_cutoff((page,), anchors))
        self.assertEqual(reported_table_cutoff((page,), anchors, "Total(1)"),
                         ("100 ppm TREO-CeO2", "PDF page 1, line 3"))
        self.assertEqual(reported_table_cutoff((page,), anchors, "Total(2)"),
                         ("200 ppm TREO", "PDF page 1, line 4"))
        self.assertIsNone(reported_table_cutoff((page,), anchors, "Total(3)"))

    def test_treo_definition_requires_exact_species_in_original_print_formats(self):
        terms = " + ".join(TOTAL_REO_15)
        parenthetical = f"TREO (Total Rare Earth Oxide) = {terms}"
        dash_label = f"TREO = Total Rare Earth Oxides – {terms}"
        self.assertEqual(set(_chemical_species((parenthetical, dash_label))), set(TOTAL_REO_15))
        wrong = parenthetical.replace("CeO2", "Ce2O3")
        self.assertNotEqual(set(_chemical_species((wrong,))), set(TOTAL_REO_15))
        self.assertEqual(_chemical_species((parenthetical, wrong)), ())
        self.assertEqual(_chemical_species((parenthetical.replace("CeO2", "CeO2 excluded"),)), ())

    def test_frozen_statement_joins_require_original_row_and_table(self):
        join = runpy.run_path(str(SCRIPT))["_same_printed_row"]
        original = {"row_anchor": {"text": " Total   98    890"}, "caption_anchors": [{"text": "Table 1 Resource"}]}
        self.assertTrue(join({"row": "total", "table": "Table 1"}, original))
        self.assertFalse(join({"row": "Inferred", "table": "Table 1"}, original))
        self.assertFalse(join({"row": "total", "table": "Table 2"}, original))
        original["caption_anchors"][0]["text"] = "Table 10 Resource"
        self.assertFalse(join({"row": "total", "table": "Table 1"}, original))

    def test_reviewed_treo_does_not_treat_modified_analyte_as_duplicate_lane(self):
        caption = "Table 1 Hill Mineral Resource"
        heading = "Classification    Tonnes    TREO    TREO-CeO2"
        unit_line = "                    (Mt)   (ppm)     (ppm)"
        text = "\n".join((caption, heading, unit_line,
                          "Inferred              98     890       660",
                          "Total                 98     890       660"))
        spec = {"page": 1, "table": {
            "caption": caption, "header_lines": [heading, unit_line],
            "columns": [_reviewed_grade_column()],
            "rows": [{"label": "Total"}],
        }}
        recovered, = reviewed_table_rows(PDFDocument("a" * 64, (text,), "test"), spec)
        grade, _, _ = recovered[3][0]
        self.assertEqual((grade.value.text, grade.unit), ("890", "ppm"))
        ambiguous = text.replace("TREO-CeO2", "TREO")
        spec["table"]["header_lines"][0] = heading.replace("TREO-CeO2", "TREO")
        with self.assertRaisesRegex(DocumentError, "REVIEWED_COLUMN_OR_UNIT_NOT_UNIQUE"):
            tuple(reviewed_table_rows(PDFDocument("a" * 64, (ambiguous,), "test"), spec))

    def test_reports_can_disagree_when_both_masses_fit_the_same_rounded_ore_and_grade(self):
        arithmetic = runpy.run_path(str(SCRIPT))["_arithmetic"]
        yin = json.loads(CHALLENGE.read_bytes())["cases"][0]
        quotes = {row["id"]: row["quote"] for edition in yin["editions"] for row in edition["witnesses"]}
        verdicts = arithmetic(yin, quotes)
        self.assertEqual([item["intersects"] for item in verdicts], [False, True, True, True])
        self.assertEqual(verdicts[0]["left_bounds_kt"], ["311.750", "311.850"])
        self.assertEqual(verdicts[0]["right_bounds_kt"], ["312.250", "312.350"])
        self.assertEqual(verdicts[2]["left_bounds_kt"], ["310.241250", "313.343250"])
        bad_quote = dict(quotes, **{"yin-detail-units": "Contained TREO (%)"})
        with self.assertRaisesRegex(ValueError, "unit is absent"):
            arithmetic(yin, bad_quote)
        changed_scope = deepcopy(yin)
        changed_scope["decimal_checks"][0]["inputs"][0]["token"] = "311,799"
        with self.assertRaisesRegex(ValueError, "token is absent"):
            arithmetic(changed_scope, quotes)


@unittest.skipUnless(all(os.environ.get(name) for name in (
    "AU_REE_R1_CHALLENGE_BUILD", "AU_REE_R1_CHALLENGE_FIXED", "AU_REE_R1_CHALLENGE_ASSETS", "AU_REE_R1_CHALLENGE_ANNEX",
)), "separately captured original resources and fixed exact release required")
class ExactResourceComparabilityChallengeTest(unittest.TestCase):
    def test_independent_source_readback_and_formal_lineage_refusal(self):
        audit = runpy.run_path(str(SCRIPT))["audit_comparability"]
        profile = PROFILES / "au_ree_2026-11-28.json"
        fixed, assets, build, root = (Path(os.environ[name]) for name in (
            "AU_REE_R1_CHALLENGE_FIXED", "AU_REE_R1_CHALLENGE_ASSETS", "AU_REE_R1_CHALLENGE_BUILD", "AU_REE_R1_CHALLENGE_ANNEX",
        ))
        annexes = [(key, root / f"{key}-expansion/source_manifest.json", root / f"{key}-cas")
                   for key in ("yin", "yangibana")]
        receipt = audit(profile, fixed, assets, build, CHALLENGE, annexes)
        self.assertEqual(receipt["status"], "PASS")
        self.assertEqual(receipt["known_scope_negative_count"], 3)
        self.assertEqual((receipt["pdf_decodes"], receipt["pdf_pages_decoded"]), (6, 233))
        self.assertEqual(receipt["generalized_admission_precision_recall"], "UNMEASURED")
        north = receipt["cases"][-1]
        self.assertEqual(north["state"], "EVIDENCE_INSUFFICIENT")
        self.assertTrue(north["decimal_checks"][0]["intersects"])
        with tempfile.TemporaryDirectory() as folder:
            altered = Path(folder)
            (altered / "decision").mkdir()
            inputs = json.loads((build / "decision/mcda_inputs.json").read_bytes())
            record = inputs["criteria_by_project"][north["project_id"]]["R1"]
            record["lineage"] = [{"source_sha256": north["editions"][0]["source_sha256"]}]
            payload = json.dumps(inputs).encode()
            (altered / "decision/mcda_inputs.json").write_bytes(payload)
            report = json.loads((build / "build_receipt.json").read_bytes())
            report["mcda_inputs_hash"] = sha256(payload).hexdigest()
            (altered / "build_receipt.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "held original edition has entered formal R1 lineage"):
                audit(profile, fixed, assets, altered, CHALLENGE, annexes)


_COHORT_INPUTS = (
    "AU_REE_COHORT_REVIEW_MANIFEST", "AU_REE_COHORT_REVIEW_ASSETS", "AU_REE_COHORT_REVIEW_BUILD",
    "AU_REE_COHORT_REVIEW_RECOVERY", "AU_REE_COHORT_REVIEW_SQLITE",
)


class ExactRecoveredResourceStatementTest(unittest.TestCase):
    def test_cowalinya_exact_scope_native_values_and_distinct_cutoff(self):
        environment = os.environ.get("AU_REE_COWALINYA_ASSETS")
        if not environment:
            self.skipTest("Exact Cowalinya original CAS is required")
        binding = json.loads((PROFILES / "resource_bindings_v7.json").read_bytes())["bindings"][-1]
        source = binding["source_sha256"]
        document = DocumentCache().pdf(ContentStore(Path(environment)).read(source), source, 58)
        statement, = native_resource_table(document.pages, binding, "2023-10-03")
        self.assertEqual((statement.effective_date, statement.category, statement.cutoff, statement.cutoff_analyte),
                         ("2023-09-30", "INFERRED_ONLY", "400.0", "TREO-CeO2"))
        self.assertEqual([(cell.variable, cell.token, cell.raw_unit) for cell in statement.measurements],
                         [("ore_mt", "158.9", "Mt"), ("grade", "870.3", "ppm"), ("contained_treo_kt", "138,290", "t")])
        self.assertTrue(all(cell.chemical_basis == "TREO" for cell in statement.measurements))
        self.assertIsNotNone(_statement_issue(statement))
        self.assertIsNone(_statement_issue(statement, r1_v2=True))
        for index, token in ((0, "138,290"), (15, "870.3"), (16, "12.4"), (57, "Tonnage was calculated")):
            with self.subTest(page=index+1):
                changed = list(document.pages)
                changed[index] = changed[index].replace(token, "corrupted")
                with self.assertRaises(DocumentError):
                    native_resource_table(tuple(changed), binding, "2023-10-03")

    @unittest.skipUnless(os.environ.get("AU_REE_COHORT_REVIEW_ASSETS"), "original Tower report required")
    def test_tower_reports_its_numbered_modified_treo_cutoff(self):
        sha = "0ae98cfd93d554b8d948267a50f9c821761fee97c5a230440055c06029fc9d63"
        document = DocumentCache().pdf(ContentStore(Path(os.environ["AU_REE_COHORT_REVIEW_ASSETS"])).read(sha), sha, 7)
        title = "Tower Mineral Resource Summary"
        line = document.pages[6].splitlines()[5]
        self.assertEqual(line.strip(), title)
        anchors = (Span(7, 6, len(line) - len(line.lstrip()) + 1, len(line.rstrip()), title),)
        self.assertEqual(reported_table_cutoff(document.pages, anchors, "Total(1)"),
                         ("300 ppm TREO-CeO2", "PDF page 7, lines 13-17"))
        self.assertIsNone(reported_table_cutoff(document.pages, anchors, "Total(2)"))

    @unittest.skipUnless(all(os.environ.get(name) for name in _COHORT_INPUTS), "original fixed cohort bytes required")
    def test_eleven_sources_original_statement_roles_and_conflicts(self):
        audit = runpy.run_path(str(SCRIPT))["audit_recovered_statements"]
        profiles = PROFILES / "au_ree_census_evidence_fill_v1.json"
        inputs = tuple(Path(os.environ[name]) for name in _COHORT_INPUTS)
        receipt = audit(profiles, *inputs, COHORT)
        self.assertEqual((receipt["reviewed_statement_rows"], receipt["observation_count"]), (12, 70))
        by_id = {row["case_id"]: row for row in receipt["records"]}
        splinter = by_id["splinter-rock-2024-table-one-total"]["checks"]
        self.assertEqual(splinter["CONFLICT"]["reason"], "SAME_DOCUMENT_PROSPECT_CLASSIFICATION_CONFLICT")
        self.assertEqual(splinter["ESTIMATE_DATE"]["status"], "BLOCKED")
        self.assertEqual(set(splinter["CHEMICAL_BASIS"]["members"]), set(TOTAL_REO_15))
        circle = by_id["circle-valley-primary-inferred-resource"]["checks"]
        self.assertEqual(circle["CUTOFF"]["reason"], "CERIUM_EXCLUDED_TREO_CUTOFF_NOT_TREO")
        wolverine = by_id["wolverine-table-five-total-oxide-grades"]
        yttrium, = [item for item in wolverine["observations"] if item["variable"] == "y2o3_ppm"]
        self.assertEqual(yttrium["governed_matches"][0]["outcome"], "SCIENTIFIC_CONFLICT")
        self.assertIs(yttrium["governed_matches"][0]["selected_for_census"], False)

    @unittest.skipUnless(all(os.environ.get(name) for name in _COHORT_INPUTS), "original fixed cohort bytes required")
    def test_replays_missing_category_and_effective_date_gates_on_exact_editions(self):
        audit = runpy.run_path(str(SCRIPT))["audit_recovered_statements"]
        profile = PROFILES / "au_ree_census_evidence_fill_v1.json"
        inputs = tuple(Path(os.environ[name]) for name in _COHORT_INPUTS)
        relationship_spec = PROFILES / "resource_statement_review_v1.json"
        receipt = audit(profile, *inputs, COHORT, relationship_spec=relationship_spec)
        self.assertEqual((receipt["qualifier_relationship_rows"], receipt["observation_count"]), (12, 70))
        cases = {row["case_id"]: row for row in receipt["records"]}
        nolans = cases["nolans-bore-2019-dfs-repeated-2017-resource"]
        self.assertEqual(nolans["checks"]["JORC_CATEGORY"]["status"], "PASS")
        self.assertEqual(nolans["checks"]["ESTIMATE_DATE"]["reason"], "REPUBLISHED_PRIOR_STATEMENT_NOT_A_NEW_EFFECTIVE_DATE")
        self.assertNotIn(nolans["source_sha256"], {item["source_sha256"] for item in nolans["incumbent_resource_observations"]})
        self.assertEqual({item["variable"] for item in nolans["incumbent_resource_observations"]}, {"ore_mt", "grade"})

        koppamurra = cases["koppamurra-2026-pfs-global-resource-total"]["checks"]
        self.assertEqual(koppamurra["JORC_CATEGORY"]["status"], "PASS")
        self.assertEqual(koppamurra["ESTIMATE_DATE"]["status"], "BLOCKED")
        self.assertEqual(koppamurra["CUTOFF"]["cutoff"],
                         {"kind": "GRADE", "amount": "325", "unit": "ppm", "analyte": "TREO-CeO2", "operator": ">"})
        self.assertEqual(koppamurra["CUTOFF"]["reason"], "EXACT_PRIMARY_TREO_CUTOFF_REQUIRED")
        self.assertEqual(koppamurra["CUTOFF"]["proof"][0]["physical_page"], 28)

        wolverine = cases["wolverine-table-five-total-oxide-grades"]
        self.assertEqual(wolverine["checks"]["JORC_CATEGORY"]["status"], "PASS")
        self.assertEqual(wolverine["checks"]["ESTIMATE_DATE"]["estimate_date"], "2025-01-15")
        wolverine_conflicts = {item["variable"]: item["checks"]["CONFLICT"] for item in wolverine["observations"]}
        self.assertEqual(wolverine_conflicts["dy2o3_ppm"]["status"], "PASS")
        self.assertEqual(wolverine_conflicts["y2o3_ppm"]["governed_reasons"], ["COMPOSITION_SOURCE_PRECISION_CONFLICT"])
        self.assertEqual(wolverine_conflicts["ore_mt"]["reason"], "NO_EXACT_GOVERNED_VALUE_ASSESSMENT")
        cummins = cases["cummins-range-phosphate-cutoff-combined"]["checks"]
        self.assertEqual(cummins["ESTIMATE_DATE"]["reason"], "NO_LINKED_ESTIMATE_EFFECTIVE_DATE")
        self.assertEqual({entry["value"]["operator"] for entry in cummins["CUTOFF"]["conflicting_cutoffs"]}, {"≥", ">"})
        splinter = cases["splinter-rock-2024-table-one-total"]["checks"]
        self.assertEqual(splinter["JORC_CATEGORY"]["status"], "FAIL")
        self.assertEqual({entry["physical_page"] for entry in splinter["CONFLICT"]["proof"]}, {1, 20})

    @unittest.skipUnless(os.environ.get("AU_REE_COHORT_REVIEW_ASSETS") or os.environ.get("AU_REE_COHORT_CIRCLE_VALLEY_PDF"),
                         "original Circle Valley PDF required")
    def test_circle_valley_exact_rebind_keeps_its_inferred_only_category(self):
        case = next(row for row in json.loads(COHORT.read_bytes())["records"]
                    if row["case_id"] == "circle-valley-primary-inferred-resource")
        digest = case["source_sha256"]
        if original := os.environ.get("AU_REE_COHORT_CIRCLE_VALLEY_PDF"):
            body = Path(original).read_bytes()
        else:
            body = ContentStore(Path(os.environ["AU_REE_COHORT_REVIEW_ASSETS"])).read(digest)
        pdf = DocumentCache().pdf(body, digest, 2)
        heading = "Classification Tonnes TREO TREO-CeO2 NdPr Sc2O3"
        witnesses = case["witnesses"]
        binding = {
            "source_sha256": digest, "scope_name": "Circle Valley Rare Earth Mineral Resource",
            "page": 2, "publication_date": "2023-06-14",
            "cutoff": {"value": "430", "unit": "ppm", "analyte": "TREO-CeO2", "reported": "430ppm TREO-CeO2"},
            "table": {
                "caption": witnesses["scope"][1], "header_lines": [heading, "(Mt) (ppm) (ppm) (ppm) (g/t)"],
                "columns": [_reviewed_grade_column(), {
                    "variable": "ore_mt", "header": "Tonnes", "header_line": 1,
                    "unit": "Mt", "unit_label": "Mt", "unit_line": 2,
                }],
                "rows": [{"label": "Total", "category": "INFERRED_ONLY", "primary": True}],
            },
            "context": [
                {"role": "PUBLICATION_DATE", "page": 1, "quote": "14 June 2023"},
                {"role": "JORC", "page": 2, "quote": "Mineral Resources are classified in accordance with JORC code (2012)."},
                {"role": "CHEMICAL_DEFINITION", "page": 2, "quote": witnesses["definition"][1]},
                {"role": "CUTOFF", "page": 2, "quote": witnesses["cutoff"][1]},
            ],
        }
        statement, = native_resource_table(pdf.pages, binding, "2023-06-14")
        self.assertEqual({item.variable: (item.token, item.raw_unit) for item in statement.measurements},
                         {"grade": ("890", "ppm"), "ore_mt": ("98", "Mt")})
        self.assertEqual((statement.cutoff, statement.cutoff_unit, statement.cutoff_analyte),
                         ("430", "ppm", "TREO-CeO2"))
        layout, = tuple(reviewed_table_rows(pdf, binding))
        self.assertEqual(reported_table_cutoff(pdf.pages, layout[2]), ("430 ppm TREO-CeO2", "PDF page 2, lines 38-39"))
        self.assertEqual(set(statement.treo_members), set(TOTAL_REO_15))
        self.assertEqual(_statement_issue(statement), ("REJECTED", "APPROVED_PROJECT_RESOURCE_CATEGORY_REQUIRED"))
