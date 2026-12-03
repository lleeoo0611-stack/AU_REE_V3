"""Bind exact issuer holdings within an isolated original project section."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_evidence import _issuer_section_titles
from au_ree_v3.census_public_disclosures import _qualified_issuer_verified, _qualified_project_heading
from au_ree_v3.documents import PDFDocument
from au_ree_v3.registry import Project


class CensusIssuerSectionTitleTests(unittest.TestCase):
    project = Project("project", "Example Basin REE–Nb Exploration Project — Issuer", "state", "Issuer Limited", "EXM", ())
    sha = "a" * 64
    text = ("Issuer Limited (ASX: EXM)\nOther Copper Project\nParent's 55%-owned EL 12345.\n"
            "Example Basin Heavy Rare Earths Project\nReported conductor within the 100%-owned EL 34147.\n"
            "Second REE Project\nReported conductor within the 90%-owned EL 99999.\n")

    def test_title_requires_source_publisher_and_exclusive_project_section(self):
        document = PDFDocument(self.sha, (self.text,), "synthetic")
        registry = {"project": self.project}
        witness = _qualified_project_heading(document, "source", self.project, registry)
        edition = {"sha256": self.sha, "source_key": "source", "final_url": "https://example.org/issuer.pdf",
                   "display_announcement_scope": witness}
        self.assertTrue(_qualified_issuer_verified(document, edition, self.project))
        temporal = SimpleNamespace(publication_date="2026-10-27", decision_id="b" * 64)
        (title, proof), = _issuer_section_titles(document, edition, temporal)
        self.assertEqual(title, "EL 34147")
        self.assertEqual(proof["metadata"]["issuer_interest"], "100%")
        self.assertEqual([a["quote"] for a in proof["metadata"]["section_anchors"]],
                         ["Example Basin Heavy Rare Earths Project", "100%-owned EL 34147", "Second REE Project"])
        other = PDFDocument(self.sha, (self.text.replace("ASX: EXM", "ASX: XXX"),), "synthetic")
        self.assertFalse(_qualified_issuer_verified(other, edition, self.project))

    def test_prefix_collision_leaves_project_unbound(self):
        document = PDFDocument(self.sha, (self.text,), "synthetic")
        possible = Project("other", "Example Basin Central REE Project", "state", "Issuer Limited", "EXM", ())
        self.assertIsNone(_qualified_project_heading(document, "source", self.project,
                                                     {"project": self.project, "other": possible}))
