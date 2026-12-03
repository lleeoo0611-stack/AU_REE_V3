"""Keep historical title acquisitions bound to their expressly named project."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_evidence import tenement_references
from au_ree_v3.documents import PDFDocument


class CensusTitleEvidenceTests(unittest.TestCase):
    def test_title_acquisition_requires_completed_action_and_exact_project(self):
        def facts(text):
            digest, receipt = "a" * 64, "b" * 64
            document = PDFDocument(digest, (text,), "synthetic")
            survey = SimpleNamespace(document=lambda _: document, pages=lambda _: document.pages)
            project = SimpleNamespace(name="Example REE Project — Issuer")
            temporal = SimpleNamespace(status="ELIGIBLE", publication_date="2023-09-26", decision_id="c" * 64, cutoff="2026-12-01")
            edition = {"sha256": digest, "receipt_sha256": receipt, "final_url": "https://issuer.example/report.pdf"}
            return tuple(tenement_references(project, {digest: edition}, survey, {receipt: temporal}))

        completed = ("On 26 May the Company announced that it had acquired two granted exploration licences E74/900\n"
                     "and E74/901 that cover 183km2 and are located near the town (the Example Project).")
        acquired = facts(completed)
        self.assertEqual([name for name, _ in acquired], ["E74/900", "E74/901"])
        self.assertTrue(acquired[0][1]["quote"].startswith("the Company announced"))
        self.assertFalse(facts(completed.replace("had acquired", "may acquire")))
        self.assertFalse(facts(completed.replace("the Example Project", "the Other Project")))
