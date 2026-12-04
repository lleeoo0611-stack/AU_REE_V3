"""Oxide lead review is evidence attribution, without observation admission."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_oxide_label_roles import SCHEMA, oxide_label_reviews, oxide_label_role, read_oxide_label_panel
from au_ree_v3.documents import PDFDocument


class OxideLabelTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 64
        self.project = SimpleNamespace(project_id="example-project")
        self.pin = {"sha256": self.sha, "project_id": self.project.project_id, "page": 1,
                    "lines": [1, 3], "leads": [["Sample_ID  CeO2", ["el_ceo2"]]]}
        self.layout = "Table 1. Rock Sample Results\nSample_ID    CeO2\nROCK01       75"

    def document(self, layout=None, sha=None):
        return PDFDocument(sha or self.sha, (layout or self.layout,), "positioned-text")

    def test_quantity_in_sample_panel_stays_diagnostic(self):
        result = read_oxide_label_panel(self.document(), self.pin)["el_ceo2"]
        self.assertEqual(result["role"], "EXPLORATION_ASSAY")
        self.assertEqual(result["locator"], "PDF page 1, line 2")
        self.assertNotIn("value", result)
        self.assertEqual(result["quote"], "Sample_ID CeO2")

    def test_true_resource_panel_and_ambiguous_or_moved_leads_are_not_classified(self):
        for doc, pin in (
            (self.document("Table 1. Mineral Resource Estimate\nCeO2    ppm\nTotal   75"),
             {**self.pin, "leads": [["CeO2 ppm", ["el_ceo2"]]]}),
            (self.document(self.layout.replace("ROCK01       75", "Sample_ID  CeO2")), self.pin),
            (self.document("Table 1. Rock Sample Results\nTable 2. Later Resource Estimate\nSample_ID CeO2"), self.pin),
            (self.document(sha="b" * 64), self.pin),
        ):
            with self.subTest(doc=doc):
                self.assertEqual(read_oxide_label_panel(doc, pin), {})

    def test_roles_distinguish_non_resource_evidence(self):
        cases = [
            ("Cerium Ce2O3 1.1713", "Element Oxide Factor Cerium Ce2O3 1.1713", "OXIDE_CONVERSION_FACTOR"),
            ("TREO = La2O3 + CeO2", "Note. TREO = La2O3 + CeO2", "OXIDE_DEFINITION"),
            ("Yb2O3", "Composite Head Grade Characterisation Yb2O3", "PROCESS_COMPOSITE"),
            ("430ppm TREO minus CeO2 cut-off", "Mineral Resource is reported at 430ppm TREO minus CeO2 cut-off",
             "ESTIMATE_CUTOFF"),
            ("JORC Tonnes TREO TREO – CeO2", "Mineral Resource Summary JORC Tonnes TREO TREO – CeO2",
             "COMBINED_GRADE"),
        ]
        for label, context, role in cases:
            with self.subTest(role=role):
                self.assertEqual(oxide_label_role(label, context)[0], role)

    def test_top_cut_requires_a_local_table_caption_and_an_oxide_limit_row(self):
        layout = ("Table 2:Top cuts applied to the mineral resource model\n"
                  "Rare Earth oxide   Domain A   Domain B\nHo2O3   8 ppm   8 ppm\nLu2O3   2.6 ppm   2.6 ppm")
        pin = {**self.pin, "lines": [1, 4], "leads": [
            ["Ho2O3 8 ppm 8 ppm", ["el_ho2o3"]], ["Lu2O3 2.6 ppm 2.6 ppm", ["el_lu2o3"]],
        ]}
        results = read_oxide_label_panel(self.document(layout), pin)
        self.assertEqual({k: v["role"] for k, v in results.items()}, {
            "el_ho2o3": "ESTIMATION_TOP_CUT", "el_lu2o3": "ESTIMATION_TOP_CUT",
        })
        for incomplete in (
            layout.replace("Table 2:Top cuts applied to the mineral resource model", "Table 2:Mineral Resource Estimate"),
            layout.replace("Rare Earth oxide   Domain A   Domain B", "Table 3:Mineral Resource Estimate"),
            layout.replace(" ppm", " grade"),
            layout.replace("Ho2O3   8 ppm   8 ppm", "Ho2O3   8 ppm   8 ppm   9 ppm")
                  .replace("Lu2O3   2.6 ppm   2.6 ppm", "Lu2O3   2.6 ppm   2.6 ppm   3 ppm"),
        ):
            with self.subTest(layout=incomplete):
                self.assertEqual(read_oxide_label_panel(self.document(incomplete), pin), {})

    def test_missing_pdf_unbound_project_and_populated_field_do_not_publish_a_lead(self):
        edition = {"final_url": "https://example.org/resource.pdf", "project_ids": [self.project.project_id]}
        survey = SimpleNamespace(editions={self.sha: [edition]}, document=lambda _: self.document())
        profile = {"schema": SCHEMA, "panels": [self.pin]}
        self.assertIn("el_ceo2", oxide_label_reviews(profile, self.project, survey, {}))
        self.assertEqual(oxide_label_reviews(profile, self.project, survey, {"el_ceo2": ["existing"]}), {})
        edition["project_ids"] = ["another-project"]
        self.assertEqual(oxide_label_reviews(profile, self.project, survey, {}), {})
        edition["project_ids"] = [self.project.project_id]
        survey.document = lambda _: None
        self.assertEqual(oxide_label_reviews(profile, self.project, survey, {}), {})
