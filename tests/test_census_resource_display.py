"""Original issuer documents and counterexamples for Census-only resource display."""

from copy import deepcopy
import csv
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from au_ree_v3.census_resource_display import (
    _Phrase, _cohort_table_context, _cutoff, _effective_date, _linked_effective_date, _scope_phrase,
    historical_cohort_display, reported_resource_facts,
)
from au_ree_v3.derivations import registered_formula
from au_ree_v3.derived_resource_display import _amounts, _joined_inputs
from au_ree_v3.display_package import compile_display_package
from au_ree_v3.documents import DocumentCache, PDFDocument
from au_ree_v3.publication import _extract_code, load_release
from au_ree_v3.registry import load_profile
from au_ree_v3.resource_extraction import ResourceStatement
from au_ree_v3.resource_table_binding import Span
from au_ree_v3.sources import ContentStore


ROOT = Path(__file__).resolve().parents[1]
BINDINGS = ROOT / "config/research_profiles/resource_bindings_v4.json"
DATE = "resource_estimate_effective_date"
CUTOFF = "resource_cutoff_as_reported"
CATEGORY = "resource_jorc_class_as_reported"
SCOPE = "resource_scope_or_deposit_name"
CHEMISTRY = "ree_grade_or_chemistry_basis"
WUDINNA = "AU-0098e17a63e7c05c213f"
NORTH = "AU-216d0983f6892f9b58f9"
GOSCHEN = "AU-6d807eb7caec9db0f35e"
WOLVERINE = "AU-9bd8e5ed8408cd84d876"
JUPITER = "AU-dac3c8e40326b8244cdb"
MT_WELD = "AU-efff91a06cf344122d88"


def _linked_date_fixture():
    link = json.loads((ROOT / "tests/fixtures/mt_weld_linked_estimate_date_v1.json").read_bytes())
    statement = ResourceStatement("Mt Weld Mineral Resource", "2.5", "2024-06-30", True, (),
                                  cutoff_unit="%", cutoff_analyte="TREO")
    measured = {
        name: SimpleNamespace(anchor=SimpleNamespace(page=2), raw=SimpleNamespace(raw_value=token, raw_unit=unit))
        for name, token, unit in (("ore_mt", "106.6", "million tonnes"), ("grade", "4.12", "%"))
    }
    return link, statement, measured


def _phrase(text):
    return _Phrase(1, "PDF page 1, line 1", text)


def _archived_profile(test, candidate, release):
    archive = load_release(candidate / "archive", release)
    store = ContentStore(candidate / "cas")
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    code = Path(directory.name) / "code"
    _extract_code(store.read(archive["code_archive_sha256"]), code)
    return code / "config/research_profiles"


class ResourceDisplayContextTests(unittest.TestCase):
    def test_derived_preview_quantizes_trailing_integer_zero_cautiously(self):
        mass = {"value_anchor": {"text": "98"}}
        grade = {"value_anchor": {"text": "890"}}
        formula = registered_formula("contained-treo-from-mt-ppm-v1")
        self.assertEqual(_amounts(mass, grade, formula), ("87.220", "87"))

    def test_derived_preview_refuses_a_grade_on_a_different_statement(self):
        spec = {"input_candidate_ids": ["mass", "grade"], "formula_id": "contained-treo-from-mt-ppm-v1"}
        inputs = {
            "mass": {"statement_id": "primary", "variable": "ore_mt", "native_unit": "Mt"},
            "grade": {"statement_id": "secondary", "variable": "grade", "native_unit": "ppm", "chemical_basis": "TREO"},
        }
        with self.assertRaisesRegex(ValueError, "same resource statement"):
            _joined_inputs(spec, SimpleNamespace(positions=inputs), {}, ())
        inputs["grade"].update(statement_id="primary", chemical_basis="TREO-CeO2")
        with self.assertRaisesRegex(ValueError, "same resource statement"):
            _joined_inputs(spec, SimpleNamespace(positions=inputs), {}, ())

    def test_publication_date_is_not_an_estimate_date(self):
        self.assertIsNone(_effective_date((_phrase("ASX Announcement 19 June 2026"),), "2026-06-19"))
        result = _effective_date((_phrase("The June 2026 Mineral Resource Estimate is reported herein"),), "2026-06")
        self.assertEqual((result.value, result.token), ("2026-06", "June 2026"))

    def test_linked_estimate_day_requires_both_quantities_cutoff_and_edition(self):
        link, statement, measured = _linked_date_fixture()
        pages = (link["cover"]["quote"] + "\n" + link["cutoff_footnote"]["quote"], link["statement"]["quote"])
        pdf = PDFDocument(link["source_sha256"], pages, "native-test")
        fact, lineage = _linked_effective_date(pdf, statement, measured, link)
        self.assertEqual((fact.value, fact.token, fact.phrase.page), ("2024-06-30", "30 June 2024", 1))
        self.assertEqual(lineage["effective_date_role"], "SAME_EDITION_LINKED_ESTIMATE_DATE")
        for subject in (replace(pdf, source_sha256="b" * 64), replace(pdf, pages=(pages[1], pages[0])),
                        replace(pdf, pages=(pages[0].replace("106.6 Mt", "32.0 Mt"), pages[1])),
                        replace(pdf, pages=(pages[0].replace("2.5% TREO", "2.8% TREO"), pages[1])),
                        replace(pdf, pages=(pages[0] + " " + link["cover"]["quote"], pages[1]))):
            self.assertIsNone(_linked_effective_date(subject, statement, measured, link))
        self.assertIsNone(_linked_effective_date(pdf, replace(statement, effective_date="2018-06-30"), measured, link))

    def test_cutoff_analyte_must_not_be_truncated(self):
        estimate = ResourceStatement("Synthetic Project", "250", "2026-06", True, (), cutoff_unit="ppm")
        for token in ("250 ppm TREO+Sc2O3", "250 ppm TREO-CeO2", "250 ppm TREO excluding CeO2", "250 ppm P2O5"):
            self.assertIsNone(_cutoff((_phrase(f"Mineral Resource cutoff {token}."),), estimate, {}))
        adjusted = replace(estimate, cutoff_analyte="TREO-CeO2")
        matched = _cutoff((_phrase("Mineral Resource cutoff 250 ppm TREO-CeO2."),), adjusted, {})
        self.assertEqual((matched.value, matched.token, matched.unit), ("250 ppm TREO-CeO2", "250", "ppm"))

    def test_named_table_scope_requires_local_exact_name_and_preserves_reported_date_role(self):
        title = "Table 5: Wolverine Inferred Mineral Resource estimate at 15 January 2025"
        caption = (Span(6, 16, 1, len(title), title),)
        raw = "Total Inferred       40      4.1"
        cell = {"caption_anchors": [caption[0].to_dict()], "physical_page": 6,
                "row_anchor": {"text": raw, "locator": "PDF page 6, line 29"}}
        document = PDFDocument("a" * 64, (*("",) * 5, "\n".join((*("",) * 15, title, *("",) * 12, raw))), "test")
        project = SimpleNamespace(name="Browns Range Project — Wolverine scope")
        phrase = _scope_phrase(cell, project)
        self.assertEqual(phrase.locator, caption[0].locator)
        self.assertIsNone(_scope_phrase(cell, SimpleNamespace(name="Browns Range Project — Wolverine South scope")))
        self.assertIsNone(_scope_phrase(cell, SimpleNamespace(name="Browns Range Project")))
        context = _cohort_table_context(cell, {"publication_date": "2025-01-15"}, phrase, document, caption, 29)
        self.assertEqual(context["reported_resource_category"], "Inferred")
        self.assertEqual(context["estimate_effective_date"], "2025-01-15")
        self.assertNotIn("estimate_effective_date", _cohort_table_context(
            cell, {"publication_date": "2025-01-14"}, phrase, document, caption, 29,
        ))
        self.assertNotIn("reported_resource_category", _cohort_table_context(
            {**cell, "row_anchor": {**cell["row_anchor"], "text": "Total Measured     40     4.1"}},
            {"publication_date": "2025-01-15"}, phrase, document, caption, 29))
        mixed = deepcopy(cell)
        mixed["caption_anchors"][0]["text"] += " and Exploration Target"
        self.assertIsNone(_scope_phrase(mixed, project))

    def test_cohort_display_refuses_substituted_sqlite_before_reopening(self):
        profile = load_profile(ROOT / "config/research_profiles/au_ree_census_evidence_fill_v1.json")
        receipt = {"schema": "historical-resource-cohort-recovery-v1", "status": "PASS", "profile_sha256": profile.sha256,
                   "cutoff": "2026-11-28", "timezone": "Asia/Taipei", "source_manifest_sha256": "a" * 64,
                   "database_sha256": sha256(b"original sqlite bytes").hexdigest()}
        with self.assertRaisesRegex(ValueError, "exact recovery receipt, database"):
            historical_cohort_display(receipt, b"substituted sqlite bytes", settings=profile, registry=None, editions=None,
                                      manifest_sha="a" * 64, content=None, cache=None, archived=[])


@unittest.skipUnless(os.environ.get("AU_REE_REPORTED_RESOURCE_WORKSPACE"), "sealed Census Fill candidate required")
class AsReportedResourceTests(unittest.TestCase):
    def test_raw_candidate_and_conflicting_originals_keep_their_roles(self):
        workspace = Path(os.environ["AU_REE_REPORTED_RESOURCE_WORKSPACE"])
        candidate = workspace / "work/census-fill/verified"
        release = json.loads((candidate / "archive.json").read_text())["release_id"]
        profile = _archived_profile(self, candidate, release)
        package = compile_display_package(
            profile=profile / "au_ree_census_evidence_fill_v1.json",
            columns_path=profile / "census_display_columns_v2.json",
            build_directory=candidate / "build", release_root=candidate / "archive",
            release_id=release, assets=candidate / "cas", bindings=profile / "resource_bindings_v6.json",
            sources=workspace / "work/census-stage6/additional-sources/combined/source_manifest.json",
            include_reported_resources=True,
        )
        records = [record for record in json.loads(package.public_view)["review_only"]
                   if record["context"].get("display_rule") == "as-reported-resource-review-v1"]
        self.assertEqual(len(records), 21)
        self.assertEqual(len({record["context"]["observation_id"] for record in records}), 21)
        for record in records:
            self.assertIn(record["context"]["raw_token"], record["quote"])
        yangibana = [record for record in records if record["project_id"] == "AU-908fd6f4461622e89548"]
        self.assertEqual({record["context"]["display_value"] for record in yangibana}, {"29.93 Mt", "0.93 %", "276,955 t"})
        self.assertTrue(all(record["state"] == "CANDIDATE" and record["publication_date"] == ""
                            and record["context"]["first_proven_public_date"] == "2026-11-28" for record in yangibana))
        yin = [record for record in records if record["project_id"] == "AU-8f3fe174a998d20ee4cf"
               and record["state"] == "SCIENTIFIC_CONFLICT" and record["context"]["reported_cutoff"] == "0.20 % TREO"]
        self.assertEqual({(record["context"]["raw_token"], record["context"]["physical_page"]) for record in yin},
                         {("311,800", "1"), ("312,300", "11")})


@unittest.skipUnless(os.environ.get("AU_REE_HISTORICAL_V2_ROOT") and os.environ.get("AU_REE_REPORTED_RESOURCE_WORKSPACE"),
                     "sealed candidate and frozen V2 source locators required")
class HistoricalResourceReviewTests(unittest.TestCase):
    def test_reread_adds_review_evidence_for_previously_unbound_table_positions(self):
        workspace = Path(os.environ["AU_REE_REPORTED_RESOURCE_WORKSPACE"])
        candidate = workspace / "work/census-as-reported/verified"
        release = json.loads((candidate / "archive.json").read_bytes())["release_id"]
        profile = _archived_profile(self, candidate, release)
        package = compile_display_package(
            profile=profile / "au_ree_census_evidence_fill_v1.json",
            columns_path=profile / "census_display_columns_v2.json",
            build_directory=candidate / "build", release_root=candidate / "archive",
            release_id=release, assets=candidate / "cas", bindings=profile / "resource_bindings_v6.json",
            sources=workspace / "work/census-stage6/additional-sources/combined/source_manifest.json",
            historical_tables=Path(os.environ["AU_REE_HISTORICAL_V2_ROOT"]),
        )
        records = [record for record in json.loads(package.public_view)["review_only"]
                   if record["context"].get("recovery_rule") == "legacy-resource-source-lane-replay-v1"]
        self.assertEqual(len(records), 44)
        self.assertEqual(sum("census_column_id" in record["context"] for record in records), 13)
        self.assertTrue(all(record["state"] == "CANDIDATE" and record["scope"] == "UNKNOWN_CONTEXT"
                            and record["context"]["raw_token"] in record["quote"] for record in records))
        oxide = [record for record in records if record["context"]["quantity_role"].endswith("_ppm")]
        self.assertEqual(len(oxide), 31)
        self.assertTrue(all("census_column_id" not in record["context"] for record in oxide))


@unittest.skipUnless(os.environ.get("AU_REE_HISTORICAL_COHORT_FIXTURE") and os.environ.get("AU_REE_REPORTED_RESOURCE_WORKSPACE"),
                     "sealed historical cohort SQLite and evidence-fill candidate required")
class HistoricalCohortDisplayTests(unittest.TestCase):
    def test_exact_native_values_fill_three_review_only_core_cells(self):
        workspace = Path(os.environ["AU_REE_REPORTED_RESOURCE_WORKSPACE"])
        fixture = Path(os.environ["AU_REE_HISTORICAL_COHORT_FIXTURE"])
        candidate = workspace / "work/census-source-paths/cohort-science-final"
        release = json.loads((candidate / "archive.json").read_bytes())["release_id"]
        profile = _archived_profile(self, candidate, release)
        package = compile_display_package(
            profile=profile / "au_ree_census_evidence_fill_v1.json",
            columns_path=profile / "census_display_columns_v2.json",
            build_directory=candidate / "build", release_root=candidate / "archive",
            release_id=release, assets=candidate / "cas", bindings=profile / "resource_bindings_v6.json",
            sources=workspace / "work/census-stage6/additional-sources/combined/source_manifest.json",
            include_reported_resources=True, historical_cohort=(fixture / "recovery-a.json", fixture / "candidates-a.sqlite"),
            resource_statement_review=ROOT / "config/research_profiles/resource_statement_review_v2.json",
        )
        records = [record for record in json.loads(package.public_view)["review_only"]
                   if record["context"].get("recovery_rule") == "historical-resource-cohort-recovery-v1"]
        expected = {
            ("AU-ad64122c217f0dbfabc8", "ore_mt", "40 Mt"): ("189", "Barkly", "d77611858d"),
            ("AU-2a3a86a4d971e9f9838d", "ore_mt", "41.6 Mt"): ("14", "Brockman", "a861c5b108"),
            ("AU-2a3a86a4d971e9f9838d", "treo_grade_pct", "0.20 %"): ("14", "Brockman", "a861c5b108"),
        }
        with (candidate / "build/census/cell_status.csv").open() as stream:
            archived = {(row["project_id"], row["column_id"]): row["value_state"] for row in csv.DictReader(stream)}
        for identity, (page, native_scope, original_sha) in expected.items():
            project, column, literal = identity
            matches = [row for row in records if row["project_id"] == project and row["context"].get("census_column_id") == column
                       and row["context"]["display_value"] == literal]
            self.assertEqual(archived[project, column], "UNKNOWN")
            self.assertTrue(matches)
            for row in matches:
                context = row["context"]
                self.assertEqual((row["state"], context["scope_status"]), ("CANDIDATE", "NAMED_REPORTED_TABLE"))
                self.assertIn(native_scope, row["scope"])
                self.assertIn(context["raw_token"], row["quote"])
                self.assertTrue(row["locator"].startswith(f"PDF page {page}, line "))
                self.assertTrue(row["source_sha256"].startswith(original_sha))
                self.assertRegex(context["candidate_id"], "^[a-f0-9]{64}$")
        circle = [row["context"] for row in records if row["project_id"] == "AU-785536db5ff12c25350d"
                  and row["context"].get("census_column_id") in {"ore_mt", "treo_grade_pct"}]
        self.assertEqual(len(circle), 2)
        for context in circle:
            self.assertEqual(context["reported_cutoff"], ">430 ppm TREO-CeO2")
            self.assertEqual(context["reported_cutoff_locator"], "PDF page 2, lines 38-39")
            self.assertEqual(context["reported_resource_category"], "Inferred")
            self.assertEqual(context["reported_category_locator"], "PDF page 2, lines 24-25")
        derived, = [row for row in json.loads(package.public_view)["review_only"] if row["data_role"] == "DERIVED_RESOURCE"]
        self.assertEqual(archived[derived["project_id"], "contained_treo_kt"], "UNKNOWN")
        self.assertEqual((derived["state"], derived["label"]), ("SHADOW", "≈87 kt TREO"))
        self.assertEqual(derived["source_sha256"], "259ebe012c6b6e2048ca2f50f5b47e4c91d9a56e520c97f6deee554d069a54ad")
        self.assertEqual(derived["publication_date"], "2023-06-14")
        proof = derived["context"]
        self.assertEqual(proof["nominal_arithmetic"], "87.220")
        self.assertEqual((proof["ore_input_token"], proof["ore_input_unit"]), ("98", "Mt"))
        self.assertEqual((proof["grade_input_token"], proof["grade_input_unit"]), ("890", "ppm"))
        self.assertEqual((proof["reported_resource_category"], proof["reported_cutoff"]), ("Inferred", ">430 ppm TREO-CeO2"))
        self.assertEqual(proof["tonnage_basis_quote"], "Tonnages are estimated on a dry basis.")
        self.assertEqual((proof["estimate_effective_date"], proof["formal_admission"]), ("UNKNOWN_CONTEXT", "NO"))


@unittest.skipUnless(all(os.environ.get(key) for key in (
    "AU_REE_RESOURCE_DISPLAY_BUILD", "AU_REE_CENSUS_SOURCE_MANIFEST", "AU_REE_CENSUS_CAS",
)), "original governed research artifacts and exact locked CAS are required")
class ExactResourceDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = Path(os.environ["AU_REE_RESOURCE_DISPLAY_BUILD"])
        assets = Path(os.environ["AU_REE_CENSUS_CAS"])
        manifest = Path(os.environ["AU_REE_CENSUS_SOURCE_MANIFEST"]).read_bytes()
        cls.receipt = json.loads((build / "census/census_receipt.json").read_bytes())
        cls.observations = [json.loads(line) for line in (build / "observations/observations.jsonl").read_text().splitlines()]
        cls.manifest = json.loads(manifest)
        cls.kwargs = {"assets": assets, "bindings": json.loads(BINDINGS.read_bytes()), "manifest_sha": sha256(manifest).hexdigest()}
        cls.diagnostics = []
        cls.facts = reported_resource_facts(cls.receipt, cls.observations, cls.manifest, **cls.kwargs, diagnostics=cls.diagnostics)
        cls.cells = {(fact.project_id, fact.field_id): fact for fact in cls.facts}

    def test_independent_issuer_readbacks_preserve_scope_role_and_printed_precision(self):
        # Expected values were transcribed from issuer PDFs independently of the adapter.
        expected = {
            (WUDINNA, DATE): ("2026-10-22", "22 October, 2026", "", 3),
            (WUDINNA, CUTOFF): ("200 ppm TREO-Ce", "200", "ppm", 3),
            (WUDINNA, CATEGORY): ("Indicated and Inferred", "Indicated and Inferred", "", 3),
            (NORTH, DATE): ("2026-08", "August 2026", "", 97),
            (NORTH, CUTOFF): ("300 ppm TREO", "300", "ppm", 97),
            (GOSCHEN, CUTOFF): ("1% THM", "1", "%", 12),
            (GOSCHEN, CHEMISTRY): ("In-Situ TREO + Y2O3", "In-Situ TREO + Y2O3", "", 12),
            (WOLVERINE, CUTOFF): ("0.15 % TREO", "0.15", "%", 5),
            (JUPITER, DATE): ("2026-09", "September 2026", "", 19),
            (JUPITER, CUTOFF): ("1,000 ppm TREO", "1,000", "ppm", 4),
            (MT_WELD, CUTOFF): ("2.5% TREO", "2.5", "%", 2),
        }
        self.assertEqual(len(self.facts), 28)
        self.assertTrue(all(len(fact.context) <= 40 and fact.context["source_kind"] == "pdf" for fact in self.facts))
        for identity, values in expected.items():
            with self.subTest(identity=identity):
                fact = self.cells[identity]
                self.assertEqual((fact.value, fact.raw_token, fact.raw_unit, int(fact.context["physical_page"])), values)
                self.assertIn(fact.raw_token, fact.quote)
                edition, = [row for row in self.manifest["editions"] if row["receipt_sha256"] == fact.source_capture_sha256]
                self.assertEqual(edition["sha256"], fact.source_sha256)
                self.assertIn(fact.project_id, edition["project_ids"])
        jupiter = self.cells[JUPITER, SCOPE]
        self.assertIn("September 2026", jupiter.value)
        self.assertEqual(jupiter.context["native_parent_header"], "MRE - 2026")
        self.assertEqual((jupiter.context["reported_ore_mt_token"], jupiter.context["reported_ore_mt_unit"]), ("1.7", "Bt"))
        north = self.cells[NORTH, SCOPE]
        self.assertEqual((north.context["reported_ore_mt_token"], north.context["reported_grade_token"]), ("278.80", "482.64"))
        self.assertNotIn("reported_contained_treo_kt_token", north.context)
        weld = self.cells[MT_WELD, CHEMISTRY]
        self.assertEqual((weld.context["reported_grade_token"], weld.context["reported_contained_treo_kt_token"]), ("4.12", "4,389"))

    def test_scope_and_direct_category_negatives_remain_visible_as_holds(self):
        self.assertNotIn((GOSCHEN, CATEGORY), self.cells)
        self.assertNotIn((MT_WELD, DATE), self.cells)
        self.assertEqual(len({fact.subject_id for fact in self.facts if fact.project_id == WOLVERINE}), 1)
        conflict, = [row for row in self.diagnostics if row["status"] == "SCIENTIFIC_CONFLICT"]
        self.assertEqual(conflict["reason"], "SOURCE_ROW_AND_GOVERNED_CATEGORY_DIFFER")
        self.assertIn("M+Ind+Inf", conflict["review_evidence"]["quote"])
        self.assertEqual(self.cells[GOSCHEN, CUTOFF].context["jorc_category"], "UNKNOWN_CONTEXT")
        self.assertEqual(self.cells[MT_WELD, CUTOFF].context["effective_date"], "UNKNOWN_CONTEXT")

    def test_mt_weld_original_cover_day_joins_the_exact_table_and_cutoff(self):
        link, statement, measured = _linked_date_fixture()
        source = self.kwargs["assets"] / "objects" / link["source_sha256"]
        original = source.read_bytes()
        self.assertEqual(sha256(original).hexdigest(), link["source_sha256"])
        pdf = DocumentCache().pdf(original, link["source_sha256"], 2)
        fact, context = _linked_effective_date(pdf, statement, measured, link)
        self.assertEqual((fact.value, fact.token, fact.phrase.page), ("2024-06-30", "30 June 2024", 1))
        self.assertIn("PDF page 2", context["date_link_statement_locator"])
        self.assertIn("PDF page 1", context["date_link_cutoff_locator"])

    def test_altered_lineage_cannot_claim_display(self):
        changed = deepcopy(self.receipt)
        claim = changed["science_views"]["verified_resource_presence"][GOSCHEN]["inputs"][0]
        claim["selection_id"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "exact selected observations"):
            reported_resource_facts(changed, self.observations, self.manifest, **self.kwargs)

    def test_missing_exact_pdf_only_withdraws_one_statement(self):
        excluded = self.cells[WUDINNA, CUTOFF].source_sha256
        required = {item.source_sha256 for item in self.facts} | {item.source_capture_sha256 for item in self.facts}
        required.update(proof["reference_sha256"] for entry in self.manifest["editions"] if entry["sha256"] in required
                        for proof in entry["temporal_evidence"])
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory)
            (store / "objects").mkdir()
            for digest in required - {excluded}:
                shutil.copyfile(self.kwargs["assets"] / "objects" / digest, store / "objects" / digest)
            reasons = []
            remaining = reported_resource_facts(self.receipt, self.observations, self.manifest,
                                                **{**self.kwargs, "assets": store}, diagnostics=reasons)
        self.assertEqual(remaining, tuple(fact for fact in self.facts if fact.project_id != WUDINNA))
        missing, = [row for row in reasons if row["project_id"] == WUDINNA]
        self.assertEqual((missing["status"], missing["reason"]), ("SOURCE_UNAVAILABLE", "SOURCE_OBJECT_MISSING"))
