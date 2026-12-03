"""Keep historical title acquisitions bound to their expressly named project."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_evidence import filed_report_title_cover, tenement_references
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

    def test_gemis_cover_proves_matching_historical_holder_and_complete_title_scope(self):
        url = "https://geoscience.nt.gov.au/gemis/server/api/core/bitstreams/081c4a79-20e1-475e-9c5a-53105d57aed9/content"
        project = SimpleNamespace(name="Example North Project — historical owner EL33004 and EL33005 exploration",
                                  developer="Example Pty Ltd")
        edition = {"final_url": url}

        def facts(text):
            document = PDFDocument("a" * 64, (text,), "synthetic")
            return tuple(filed_report_title_cover(document, project, edition))

        cover = "Example North Project\nPartial Relinquishment Report\nEL 33004 and EL33005\nTitle Holder: Example Pty Ltd"
        read = facts(cover)
        self.assertEqual([identity for identity, _, _, _ in read], ["EL33004", "EL33005"])
        self.assertEqual(read[0][-1].text, "Title Holder: Example Pty Ltd")
        self.assertFalse(facts(cover.replace("EL33005", "EL33006")))
        self.assertFalse(facts(cover.replace("Example North Project", "Example South Project")))
        self.assertFalse(facts(cover.replace("Title Holder: Example Pty Ltd", "Title Holder: Third Party Ltd")))
        edition["final_url"] = "https://issuer.example/report.pdf"
        self.assertFalse(facts(cover))
