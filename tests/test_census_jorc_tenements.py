"""Require a literal issued tenement in the scoped native JORC commentary."""

from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_display_recovery import display_issuer_title_references, select_readback_items
from au_ree_v3.census_jorc_tenements import jorc_report_title_facts, reviewed_issuer_title_anchors
from au_ree_v3.documents import PDFDocument


def _row(criterion, explanation, commentary=""):
    return f"{criterion:18}{explanation:52}{commentary}".rstrip()


class CensusJorcTenements(TestCase):
    def setUp(self):
        self.project = SimpleNamespace(name="Example Creek REE Project", project_id="AU-00000000000000000000")
        self.edition = {"project_ids": [self.project.project_id], "source_key": "synthetic"}
        self.notice = "Discovery at the Example Creek REE Project"
        self.row = _row("Mineral", "Type, reference name/number,", "Results are reported from solely within EPM12345. Further results are expected.")
        self.section = "\n".join([
            "Section 2 Reporting of Exploration Results",
            _row("Criteria", "JORC Code explanation", "Commentary"),
            self.row,
            _row("tenement and", "location and ownership"),
            _row("", "agreements with third parties"),
            _row("land tenure", "native title interests"),
            _row("status", "other relevant matters"),
            _row("", "location information"),
        ])

    def read(self, section=None, notice=None, edition=None):
        document = PDFDocument("a" * 64, (notice or self.notice, section or self.section), "native-pdf-layout")
        return list(jorc_report_title_facts(document, edition or self.edition, self.project))

    def test_result_commentary_supplies_the_literal_title(self):
        (title, proof, scope, section, heading), = self.read()
        self.assertEqual((title, proof.text), ("EPM12345", "Results are reported from solely within EPM12345."))
        self.assertEqual((proof.physical_page, scope.page, section.physical_page), (2, 1, 2))
        self.assertEqual(heading.text, "Commentary")

    def test_requires_single_scope_one_jorc_section_and_actual_commentary(self):
        self.assertEqual(self.read(notice="Discovery at Another Creek REE Project"), [])
        self.assertEqual(self.read(edition={**self.edition, "project_ids": [self.project.project_id, "other"]}), [])
        self.assertEqual(self.read(section=self.section + "\n" + self.section), [])
        for changed in (
            self.section.replace(self.row, _row("Mineral", "Results are reported from solely within EPM12345.")),
            self.section.replace("reported from solely within EPM12345.", "planned within EPM12345."),
            self.section.replace("EPM12345.", "EPM12345 and EPM12346."),
            self.section.replace("land tenure", "Geology"),
        ):
            self.assertEqual(self.read(section=changed), [])

    def test_reviewed_title_needs_eligible_original_and_exact_scoped_quote(self):
        sha = "a" * 64
        quote = "Example Creek REE Project E70/1234 Granted"
        pdf = PDFDocument(sha, (quote,), "native-pdf-layout")
        edition = {**self.edition, "sha256": sha}
        time = SimpleNamespace(status="ELIGIBLE", source_sha256=sha)
        pin = {"project_id": self.project.project_id, "source_sha256": sha,
               "physical_page": 1, "quote": quote, "original_project_name": self.project.name,
               "name": "E70/1234", "role": "ISSUER_TITLE_REFERENCE"}
        survey = SimpleNamespace(document=lambda digest: pdf, pages=lambda digest: pdf.pages)
        def read(side=time, binding=pin, source=edition):
            return list(reviewed_issuer_title_anchors(self.project, [(source, side)], survey, [binding]))
        (title, anchor, _, _), = read()
        self.assertEqual((title, anchor.quote), ("E70/1234", quote))
        self.assertEqual(read(side=SimpleNamespace(status="CANDIDATE", source_sha256=sha)), [])
        self.assertEqual(read(side=SimpleNamespace(status="ELIGIBLE", source_sha256="b" * 64)), [])
        self.assertEqual(read(binding={**pin, "name": "E70/1111"}), [])
        self.assertEqual(read(binding={**pin, "original_project_name": "Other Creek"}), [])
        self.assertEqual(read(source={**edition, "project_ids": ["different-project"]}), [])
        source = {**edition, "receipt_sha256": "r", "final_url": "https://issuer.example/annual.pdf"}
        decision = SimpleNamespace(**vars(time), publication_date="", cutoff="2026-12-01",
                                   earliest_proven_public_date="2026-11-28", decision_id="fixed")
        (value, evidence), = display_issuer_title_references(self.project, {sha: source}, survey, {"r": decision}, (), [pin])
        self.assertEqual(evidence["metadata"]["native_title"], "E701234")
        entry = {"value": value, "evidence": evidence}
        self.assertEqual(select_readback_items("tenements", [entry, entry]), (entry,))
