"""Display readback must preserve the original row, purpose, and scope."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import os
import unittest

from au_ree_v3.census_display_evidence import open_inputs
from au_ree_v3.census_display_recovery import (
    alternative_study_facts, classified_native_row, government_title_readback, issuer_websites, planned_production_dates,
)
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.documents import PDFDocument
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.registry import load_profile, load_registry


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/research_profiles"
SHA = "a" * 64
CAPTURE = "b" * 64
EDITION = {"sha256": SHA, "receipt_sha256": CAPTURE, "final_url": "https://issuer.example/original.pdf",
           "project_ids": ["AU-00000000000000000000"]}
TEMPORAL = SimpleNamespace(publication_date="2025-02-01", decision_id="f" * 64)


class CensusDisplayReadbackTests(unittest.TestCase):
    def test_total_does_not_hide_classified_rows_in_the_display_scan(self):
        text = "\n".join((
            "Table 1 Example Mineral Resource Estimate", "",
            "Classification        Tonnage (Mt)       TREO (ppm)",
            "Inferred              10                 900",
            "Total                 28                 975",
        ))
        doc = PDFDocument(SHA, (text,), "synthetic")
        narrow = discover_page_rows(doc, page=1)
        expanded = discover_page_rows(doc, page=1, include_classified=True)
        self.assertEqual([row.row_line for row in narrow], [5])
        self.assertEqual([row.row_line for row in expanded], [4, 5])
        self.assertEqual([cell.value.text for cell in expanded[0].cells], ["10", "900"])

    def test_explicit_m_and_i_is_a_classified_display_row(self):
        text = "\n".join((
            "Table 1 Example Mineral Resource Estimate", "",
            "Classification        Tonnage (Mt)       TREO (ppm)",
            "Measured & Indicated  18                 1000",
            "Indicated & Inferred  22                 925",
            "Total                 28                 975",
        ))
        doc = PDFDocument(SHA, (text,), "synthetic")
        narrow = discover_page_rows(doc, page=1)
        classified = discover_page_rows(doc, page=1, include_classified=True)
        self.assertEqual([row.row_line for row in narrow], [6])
        self.assertEqual([row.row_line for row in classified], [4, 6])
        self.assertEqual(classified_native_row(text.splitlines()[3], 1, 4), ("MEASURED_INDICATED_TOTAL", "mi"))
        self.assertIsNone(classified_native_row(text.splitlines()[4], 1, 5))
        self.assertEqual(classified_native_row("Total Inferred   28   975", 1, 6), ("INFERRED_ONLY", "inf"))

    def test_issuer_site_requires_the_named_issuer_on_the_same_page(self):
        entity = SimpleNamespace(developer="Example Metals Limited")
        def facts(*pages):
            return list(issuer_websites(entity, EDITION, SimpleNamespace(pages=lambda _: pages), TEMPORAL))
        self.assertFalse(facts("Example Metals Ltd", "www.examplemetals.com.au"))
        self.assertFalse(facts("Example Metals Ltd\nwww.asx.com.au"))
        url, proof = facts("Example Metals Ltd\nWebsite: www.examplemetals.com.au")[0]
        self.assertEqual(url, "https://www.examplemetals.com.au")
        self.assertEqual(proof["quote"], "Website: www.examplemetals.com.au")

    def test_only_one_explicit_start_window_within_a_scoped_study(self):
        annual = {"evidence": {"sha256": SHA}, "scope": "Example DFS", "statement_date": "2025-02-01"}
        def facts(text, edition=EDITION):
            survey = SimpleNamespace(pages=lambda _: (text,))
            return list(planned_production_dates([annual], {SHA: edition}, survey, {CAPTURE: TEMPORAL}))
        self.assertFalse(facts("First production shipped in Q4 2028"))
        self.assertFalse(facts("First production expected in Q4 2028\nFirst production expected in 2029"))
        self.assertFalse(facts("First production expected in Q4 2028", {**EDITION, "project_ids": ["one", "two"]}))
        token, scope, day, proof = facts("First production expected in Q4 2028")[0]
        self.assertEqual((token, scope, day, proof["metadata"]["role"]),
                         ("Q4 2028", "Example DFS", "2025-02-01", "ENGINEERING_PLAN"))

    @unittest.skipUnless(os.environ.get("AU_REE_R109_CAS"), "Exact government recapture CAS unavailable")
    def test_partial_government_recapture_keeps_the_batch_running(self):
        inputs, _ = open_inputs(CONFIG, ROOT / "docs/research")
        pin = inputs["census_government_title_readback_v1"]
        source = CensusSourceSurvey([], Path(os.environ["AU_REE_R109_CAS"]))
        with TemporaryDirectory() as path:
            partial = CensusSourceSurvey([], Path(path))
            partial.cas.put(source.cas.read(pin["intake_sha256"]))
            self.assertEqual(list(government_title_readback(inputs, {}, {}, partial, "2026-12-01")), [])

    @unittest.skipUnless(os.environ.get("AU_REE_R109_CAS"), "Separate exact ASX source CAS unavailable")
    def test_actual_asx_edition_preserves_two_independent_scenarios(self):
        profile = load_profile(CONFIG / "au_ree_census_evidence_fill_v16.json")
        pin, = json.loads((CONFIG / "census_alternative_study_editions_v1.json").read_bytes())["records"]
        project = next(p for p in load_registry(profile.registry_path).projects if p.project_id == pin["project_id"])
        survey = CensusSourceSurvey([], Path(os.environ["AU_REE_R109_CAS"]))
        cases = json.loads((CONFIG / "production_forecast_bindings_v12.json").read_bytes())["cases"]
        facts = list(alternative_study_facts(pin, cases, project, survey, profile.timezone, "2026-12-01"))
        rates = {(role, fields["raw_value"], proof["page"]) for field, _, role, proof, fields in facts
                 if field == "forecast_annual_output"}
        self.assertEqual(rates, {("FORECAST", "8,300", 8), ("ENGINEERING_PLAN", "9,300", 8)})
        self.assertEqual({proof["sha256"] for _, _, _, proof, _ in facts}, {pin["source_sha256"]})
        self.assertFalse(list(alternative_study_facts(pin, cases, project, survey, profile.timezone, "2026-10-19")))
