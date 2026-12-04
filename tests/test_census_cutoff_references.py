"""Original cutoff statements must be read in their selected resource table context."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_statement_context import reviewed_cutoff_reference
from au_ree_v3.documents import PDFDocument


class CensusCutoffReferenceTests(unittest.TestCase):
    def lookup(self, page, quote, *, binding=None, timing="eligible", existing=False, preceding=(),
               title="Table 3: Example Global Mineral Resource estimate"):
        sha, capture = "a" * 64, "b" * 64
        project = SimpleNamespace(project_id="project")
        pin = {"project_id": project.project_id, "sha256": sha, "table_caption": title,
               "physical_page": 1, "quote": quote}
        if binding:
            pin["binding"] = binding
        key = ("census_reported_cutoff_table_context_v1" if binding in {"CAPTION_THRESHOLD", "PRECEDING_RESOURCE_TEXT"}
               else "census_explicit_cutoff_references_v1")
        source = {"sha256": sha, "quote": title, "locator": f"PDF page 1, line {len(preceding) + 1}", "page": 1,
                  "metadata": {"temporal_decision_id": timing}}
        entries = {"mre_scope": [{"evidence": source, "scope": title, "statement_id": "verified-statement"}]}
        if existing:
            entries["mre_cutoff"] = ["existing"]
        edition = {"sha256": sha, "receipt_sha256": capture, "final_url": "https://example.org/resource.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="eligible", publication_date="2026-10-01")
        pdf = PDFDocument(sha, ("\n".join((*preceding, title, *page)),), "native")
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
        options = {"binding": "FIRST_TABLE_NOTE"}
        result = self.lookup(("Notes", base, subset), base, **options)
        self.assertEqual(result[0], "> 0.25 % Nb2O5")
        self.assertIsNone(self.lookup(("Notes", base, subset.replace("0.25%", "0.50%")), base, **options))
        self.assertIsNone(self.lookup(("Notes", base, base.replace("0.25%", "0.50%")), base, **options))
        self.assertIsNone(self.lookup(("Table 4: Ore Reserve", "Notes", base), base, **options))

    def test_caption_threshold_retains_its_comparator_and_resource_scope(self):
        title = "Table 7-1: Example Mineral Resource Estimate – Global (P2O5 ≥ 2.5%)"
        result = self.lookup((), title, title=title, binding="CAPTION_THRESHOLD")
        self.assertEqual(result[0], "≥ 2.5 % P2O5")
        self.assertEqual(result[1]["quote"], title)
        for unrelated in (title.replace("Mineral Resource Estimate", "Ore Reserve Estimate"),
                          title.replace("(P2O5 ≥ 2.5%)", "(P2O5 2.5%)")):
            self.assertIsNone(self.lookup((), unrelated, title=unrelated, binding="CAPTION_THRESHOLD"))

    def test_unnumbered_resource_intro_requires_adjacent_named_table(self):
        text = ("The mineral resource is in the 20 µm to 75 µm size fraction reported above a 1% total heavy mineral cut off. "
                "Example’s Mineral Resources are tabulated below.")
        options = {"binding": "PRECEDING_RESOURCE_TEXT", "title": "Example Mineral Resources"}
        result = self.lookup((), text, preceding=(text, ""), **options)
        self.assertEqual(result[0], "> 1 % total heavy mineral")
        self.assertIn("20 µm to 75 µm", result[1]["quote"])
        self.assertIsNone(self.lookup((), text, preceding=(text, "Ore Reserves"), **options))
        self.assertIsNone(self.lookup((), text, preceding=(text,), **{**options, "title": "Other Mineral Resources"}))
        conflicting = text.replace(" Example’s", " A second cut-off grade is 0.3% THM. Example’s")
        self.assertIsNone(self.lookup((), conflicting, preceding=(conflicting,), **options))

    def test_numbered_intro_keeps_gallium_unit_and_does_not_transfer_it_to_other_tables(self):
        text = ("The estimates are based on a Ga2O3 cut-off grade of 70g/t. The Mineral Resource "
                "estimates for the deposit are present in Table 3 below.")
        options = {"binding": "PRECEDING_RESOURCE_TEXT", "preceding": (text, "", "")}
        result = self.lookup((), text, **options)
        self.assertEqual(result[0], "70 g/t Ga2O3")
        self.assertEqual(result[1]["metadata"]["cutoff"]["operator"], "")
        self.assertIsNone(self.lookup((), text, title="Table 4: Example Ore Reserves", **options))

    def test_dated_summary_cutoff_requires_matching_subject_date_and_footnote(self):
        sha, capture = "a" * 64, "b" * 64
        quote = ('On 22 September 2026 the Company announced an updated JORC (2012) Mineral Resource Estimate '
                 'for Example of 379.4 Mt at 5,430 ppm Monazite Equivalent (“MzEq”), reported at a 1,957 ppm '
                 'MzEq lower cut-off grade.')
        title, heading = "MINERAL RESOURCE STATEMENT – EXAMPLE", "As at 22 September 2026 1"
        footnote = ("1. As the Company announced a mineral resource upgrade on 22 September 2026, "
                    "the Mineral Resource Statement has been presented as at this date.")
        day = "2026-09-22"
        project = SimpleNamespace(project_id="example")
        edition = {"sha256": sha, "receipt_sha256": capture, "final_url": "https://example.org/resource.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="verified-date", publication_date="2026-09-30")
        meta = {"rule": "census-dated-resource-panel-v1", "scope_witness": title, "scope_locator": "PDF page 2, line 1",
                "temporal_decision_id": temporal.decision_id}
        source = {"sha256": sha, "quote": heading, "locator": "PDF page 2, line 2", "page": 2, "metadata": meta}
        entries = {"mre_scope": [{"evidence": source, "scope": title, "statement_id": "", "statement_date": day}]}
        key = "census_reported_cutoff_table_context_v1"

        def lookup(words=quote, panel_footnote=footnote):
            pdf = PDFDocument(sha, (words, "\n".join((title, heading, panel_footnote))), "native")
            pin = {"project_id": project.project_id, "sha256": sha, "table_caption": heading, "physical_page": 1,
                   "quote": words, "panel_footnote": panel_footnote, "binding": "DATED_ESTIMATE_SUMMARY"}
            return reviewed_cutoff_reference(entries, {key: {"schema": key.replace("_", "-"), "records": [pin]}},
                                             project, {sha: edition}, SimpleNamespace(document=lambda _: pdf), {capture: temporal})

        value, proof, _ = lookup()
        self.assertEqual(value, "1,957 ppm MzEq")
        self.assertEqual(proof["metadata"]["dated_panel_footnote"]["locator"], "PDF page 2, line 3")
        self.assertIsNone(lookup(quote.replace("September", "August")))
        self.assertIsNone(lookup(quote.replace("for Example", "for Other")))
        self.assertIsNone(lookup(quote.replace("ppm MzEq lower", "ppm TREO lower")))
        self.assertIsNone(lookup(panel_footnote=footnote.replace("1.", "2.", 1)))
