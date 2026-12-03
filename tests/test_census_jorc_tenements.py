"""Require a literal issued tenement in the scoped native JORC commentary."""

from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_jorc_tenements import jorc_report_title_facts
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
