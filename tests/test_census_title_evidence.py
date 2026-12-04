"""Keep historical title acquisitions bound to their expressly named project."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_evidence import _granted_project_titles, filed_report_title_cover, nested_deposit_facts, tenement_references
from au_ree_v3.documents import PDFDocument


class CensusTitleEvidenceTests(unittest.TestCase):
    def test_nested_study_uses_exclusive_asset_identity_and_date(self):
        sha, rec = "a" * 64, "b" * 64
        cover = "12 October 2026 | ASX: EXM"
        scope = ("Example Limited (ASX: EXM) announces an estimate for the Target Rare Earths Project, "
                 "located within the Company’s 100%-owned Parent Project.")
        title = "The Target deposit is located entirely within E59/2463."
        geology = ("Target is a clay-hosted REE deposit that has developed over an alkaline intrusion, "
                   "referred to as the Target intrusion.")
        binding = {"project_id": "study", "source_sha256": sha, **{
            key: {"page": page, "quote": quote} for page, (key, quote) in enumerate((
                ("cover", cover), ("scope", scope), ("tenure", title), ("geology", geology)), 1)}}
        case = {"name": "Target development study within Parent", "project_id": "study",
                "listing_code": "EXM", "developer": "Example Limited"}
        edition = {"sha256": sha, "project_ids": ["study"], "receipt_sha256": rec, "final_url": "https://issuer.example/report.pdf"}
        temporal = {"status": "ELIGIBLE", "source_sha256": sha, "publication_date": "2026-10-12", "decision_id": "c" * 64}

        def read(project=case, source=edition, decision=temporal, claims=binding):
            pages = tuple(claims[key]["quote"] for key in ("cover", "scope", "tenure", "geology"))
            document = PDFDocument(sha, pages, "synthetic")
            return tuple(nested_deposit_facts(SimpleNamespace(**project), {sha: source},
                SimpleNamespace(document=lambda _: document), {rec: SimpleNamespace(**decision)},
                {"nested_deposit_records": [claims]}))

        facts = read()
        self.assertEqual([row[:2] for row in facts], [("tenements", "E59/2463"),
                                                   ("deposit_type", "黏土賦存型（離子吸附未確認）")])
        self.assertTrue(all(row[3]["metadata"]["parent_scope"] == "Parent" for row in facts))
        self.assertEqual(read(project={**case, "name": "Target development study within Other"}), ())
        self.assertEqual(read(source={**edition, "project_ids": ["study", "parent"]}), ())
        self.assertEqual(read(decision={**temporal, "publication_date": "2026-10-13"}), ())
        altered = {**binding, "tenure": {"page": 3, "quote": title.replace("Target", "Parent")}}
        self.assertEqual([row[0] for row in read(claims=altered)], ["deposit_type"])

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

    def test_issuer_schedule_keeps_only_scoped_granted_titles(self):
        native = "\n".join((
            "          TENEMENT",
            "Project           Holder           Status           Granted    Ownership",
            "           NUMBER",
            "Example    E 63/2185    Example Pty Ltd    Granted    1 Mar 22    100%",
            "Example    E 63/2153    Example Pty Ltd    Withdrawn    8 Aug 24    100%",
            "Another    E 63/2154    Example Pty Ltd    Granted    3 Dec 21    100%",
        ))
        document = PDFDocument("a" * 64, (native,), "synthetic")
        project = SimpleNamespace(name="Example REE Project — Issuer", listing_code="EXM")
        edition = {"sha256": document.source_sha256, "final_url": "https://issuer.example/report.pdf"}
        temporal = SimpleNamespace(publication_date="2024-09-10", decision_id="d" * 64)
        (title, anchor), = _granted_project_titles(document, project, edition, temporal)
        self.assertEqual(title, "E 63/2185")
        self.assertEqual(anchor["metadata"]["raw_grant_date"], "1 Mar 22")
        self.assertEqual(anchor["metadata"]["binding_publisher_scope"], "Example")
        temporal.publication_date = None
        self.assertFalse(tuple(_granted_project_titles(document, project, edition, temporal)))
