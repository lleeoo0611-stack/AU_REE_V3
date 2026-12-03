"""Preserve the source distinction between an oxide grade and a share of TREO."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_oxide_geometry import reported_ndpr_total
from au_ree_v3.documents import PDFDocument


class CensusNdPrReadbackTests(unittest.TestCase):
    sha = "a" * 64
    caption = "Table 1: Example Project Mineral Resource Estimate as at 31 October 2023."
    definition = "“NdPr enrichment” is the proportion of TREO comprising Nd2O3 and Pr6O11."

    @staticmethod
    def row(label, ore, treo, ndpr):
        return f"{label:<22}{ore:<15}{treo:<16}{ndpr}"

    def facts(self, heading, unit="", note="", category="TOTAL", status="ELIGIBLE", *, cutoff="2026-12-01",
              caption=None, intervening=""):
        caption = caption or self.caption
        lines = (caption, self.row("Classification", "Ore (Mt)", "TREO", heading),
                 self.row("", "", "", unit), self.row(category, "56", "2.6", "26.4"), intervening, note)
        document = PDFDocument(self.sha, ("\n".join(lines),), "synthetic")
        survey = SimpleNamespace(document=lambda _: document)
        edition = {"sha256": self.sha, "receipt_sha256": "receipt", "final_url": "https://example.org/original.pdf"}
        temporal = SimpleNamespace(source_sha256=self.sha, status=status, decision_id="decision",
                                   publication_date="2023-10-31", cutoff=cutoff)
        scope = {"evidence": {"sha256": self.sha, "page": 1, "quote": caption}, "scope": "Example Project",
                 "category": "", "statement_date": "", "statement_id": "statement"}
        return list(reported_ndpr_total({"mre_scope": [scope]}, SimpleNamespace(name="Example Project"),
                                        {self.sha: edition}, survey, {"receipt": temporal}))

    def test_grade_and_share_preserve_different_basis_and_unit(self):
        for heading, unit, note, expected in (
            ("NdPr enrichment %", "", self.definition, "% of TREO"),
            ("NdPr", "(ppm)", "NdPr = Nd2O3 + Pr6O11", "ppm"),
            ("% Nd2O3+Pr6O11", "", "", "%"),
        ):
            with self.subTest(heading=heading):
                (field, number, source, fields), = self.facts(heading, unit, note)
                self.assertEqual((field, number, fields["unit"]), ("ndpr", "26.4", expected))
                self.assertEqual(fields["basis"], "Nd2O3+Pr6O11")
                self.assertEqual(fields["statement_date"], "2023-10-31")
                self.assertTrue(source["metadata"]["display_only"])
                self.assertEqual(source["metadata"]["header"]["text"], heading)

    def test_ambiguous_role_and_scope_are_not_projected(self):
        self.assertEqual(self.facts("NdPr enrichment %"), [])
        self.assertEqual(self.facts("NdPr", "(ppm)", "NdPr = Nd + Pr"), [])
        self.assertEqual(self.facts("NdPr enrichment %", "as % of TREO", self.definition), [])
        self.assertEqual(self.facts("% Nd2O3+Pr6O11", category="Sub-total"), [])
        self.assertEqual(self.facts("% Nd2O3+Pr6O11", status="CANDIDATE"), [])
        self.assertEqual(self.facts("% Nd2O3+Pr6O11", cutoff="2023-10-15"), [])
        self.assertEqual(self.facts("% Nd2O3+Pr6O11", caption="Table 1: Other Mineral Resources."), [])
        self.assertEqual(self.facts("% Nd2O3+Pr6O11", caption="Table 1: Example Project Ore Reserves."), [])
        self.assertEqual(self.facts("NdPr enrichment %", note=self.definition,
                                    intervening="Table 2: Metallurgical Concentrate."), [])
