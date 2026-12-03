"""Original cutoff statements must be read in their selected resource table context."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_statement_context import reviewed_cutoff_reference
from au_ree_v3.documents import PDFDocument


class CensusCutoffReferenceTests(unittest.TestCase):
    def lookup(self, page, quote, *, footer=False, timing="eligible", existing=False):
        sha, capture = "a" * 64, "b" * 64
        title = "Table 3: Example Global Mineral Resource estimate"
        project = SimpleNamespace(project_id="project")
        pin = {"project_id": project.project_id, "sha256": sha, "table_caption": title,
               "physical_page": 1, "quote": quote}
        if footer:
            pin["binding"] = "FIRST_TABLE_NOTE"
        key = "census_explicit_cutoff_references_v1"
        source = {"sha256": sha, "quote": title, "locator": "PDF page 1, line 1", "page": 1,
                  "metadata": {"temporal_decision_id": timing}}
        entries = {"mre_scope": [{"evidence": source, "scope": title, "statement_id": "verified-statement"}]}
        if existing:
            entries["mre_cutoff"] = ["existing"]
        edition = {"sha256": sha, "receipt_sha256": capture, "final_url": "https://example.org/resource.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="eligible", publication_date="2026-10-01")
        pdf = PDFDocument(sha, ("\n".join((title, *page)),), "native")
        return reviewed_cutoff_reference(entries, {key: {"schema": key.replace("_", "-"), "records": [pin]}},
                                         project, {sha: edition}, SimpleNamespace(document=lambda _: pdf), {capture: temporal})

    def test_numbered_reference_must_identify_the_bound_table(self):
        quote = "The Global Mineral Resource reported above a 325 ppm TREO-CeO2 cut-off grade is presented below in Table 3."
        value, proof, scope = self.lookup((quote,), quote)
        self.assertEqual(value, "> 325 ppm TREO-CeO2")
        self.assertEqual(proof["metadata"]["table_reference"]["locator"], "PDF page 1, line 1")
        self.assertEqual(scope["statement_id"], "verified-statement")
        wrong = quote.replace("Table 3", "Table 4")
        self.assertIsNone(self.lookup((wrong,), wrong))
        self.assertIsNone(self.lookup((quote,), quote, timing="other"))
        self.assertIsNone(self.lookup((quote,), quote, existing=True))

    def test_following_subset_cannot_replace_a_primary_table_note(self):
        base = "The Mineral Resource is reported above a 0.25% Nb2O5 cut-off grade."
        subset = "The resource reported above a 1% Nb2O5 cut-off grade is a subset of the 0.25% Nb2O5 cut-off grade."
        result = self.lookup(("Notes", base, subset), base, footer=True)
        self.assertEqual(result[0], "> 0.25 % Nb2O5")
        self.assertIsNone(self.lookup(("Notes", base, subset.replace("0.25%", "0.50%")), base, footer=True))
        self.assertIsNone(self.lookup(("Notes", base, base.replace("0.25%", "0.50%")), base, footer=True))
        self.assertIsNone(self.lookup(("Table 4: Ore Reserve", "Notes", base), base, footer=True))
