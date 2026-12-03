"""Display a verified estimate-month label at the precision printed in the source."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_statement_context import reviewed_statement_context
from au_ree_v3.census_estimate_dates import (
    reported_estimate_year, reviewed_original_estimate_year, reviewed_resource_note_date, reviewed_resource_panel_date,
)
from au_ree_v3.documents import PDFDocument


SHA = "a" * 64
CAPTURE = "b" * 64
EDITION = {"sha256": SHA, "receipt_sha256": CAPTURE, "kind": "pdf",
           "final_url": "https://example.org/estimate.pdf", "project_ids": ["AU-00000000000000000000"]}
TEMPORAL = SimpleNamespace(decision_id="eligible", publication_date=None)


class CensusEstimateMonthTests(unittest.TestCase):
    def test_reported_resource_month_retains_an_abbreviated_year(self):
        project = SimpleNamespace(project_id=EDITION["project_ids"][0])
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")
        entries = {field: [] for field in ("mre_scope", "mre_status", "mre_cutoff", "mre_date")}

        def date_records(*headings):
            anchors = [{"physical_page": 4, "locator": f"PDF page 4, line {i}", "text": heading}
                       for i, heading in enumerate(headings, 1)]
            record = {"physical_page": 4, "display_scope": "Example Project", "caption_anchors": anchors,
                      "variable": "other_reported_quantity", "value_anchor": {"locator": "PDF page 4, line 10"},
                      "display_context": {"material_basis": "WHOLE_ORE"}}
            with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                       return_value=[(EDITION, record)]):
                return [(value, proof, fields) for field, value, proof, fields in reviewed_statement_context(
                    entries, {}, project, {SHA: EDITION}, None, {CAPTURE: temporal}) if field == "mre_date"]

        heading = "Mineral Resources as at Dec-17 (1% THM cut-off):"
        (value, proof, fields), = date_records("Example", heading, "Ore Reserves as at Jun-18:")
        self.assertEqual((value, proof["quote"], fields["statement_date"]), ("Dec-17", heading, ""))
        self.assertEqual(fields["date_basis"], "REPORTED_ESTIMATE_MONTH_ABBREVIATED")
        self.assertEqual(proof["metadata"]["date"], {
            "as_reported": "Dec-17", "precision": "MONTH", "calendar_year_resolved": False,
        })
        self.assertEqual(date_records("Ore Reserves as at Jun-18:"), [])
        self.assertEqual(date_records("Mineral Resources published Dec-17:"), [])
        self.assertEqual(date_records("Mineral Resources as at Foo-17:"), [])
        self.assertEqual(date_records(heading, "Mineral Resources as at Aug-22:"), [])

    def test_year_binding_requires_original_scope_and_eligible_exact_edition(self):
        heading = "2026 Example Deposit Mineral Resource estimate"
        project = SimpleNamespace(name="Example Deposit Project", project_id=EDITION["project_ids"][0])
        case = {"project_id": project.project_id, "source_sha256": SHA, "page": 1,
                "scope_name": "Example Deposit", "scope_quotes": [heading]}
        profile = {"schema": "census-estimate-year-bindings-v1", "bindings": [case]}
        survey = SimpleNamespace(document=lambda _: PDFDocument(SHA, (heading,), "native-pdf-layout"))
        temporal = SimpleNamespace(**vars(TEMPORAL), status="ELIGIBLE", cutoff="2026-12-01")

        def replay(edition, decision=temporal):
            return reviewed_original_estimate_year({"census_estimate_year_bindings_v1": profile}, project,
                                                   edition, survey, {CAPTURE: decision})

        value, proof, fields = replay({SHA: EDITION})
        self.assertEqual((value, proof["quote"], fields["date_basis"]), ("2026", heading, "REPORTED_ESTIMATE_YEAR"))
        self.assertEqual(proof["metadata"]["date"], {"as_reported": "2026", "precision": "YEAR"})
        self.assertNotIn("statement_date", fields)
        self.assertIsNone(replay({"0" * 64: EDITION}))
        self.assertIsNone(replay({SHA: EDITION}, SimpleNamespace(status="CANDIDATE")))
        case["scope_quotes"] = [heading.replace("2026", "2025")]
        self.assertIsNone(replay({SHA: EDITION}))

    def test_explicit_year_is_distinct_from_forecast_and_publication(self):
        cutoff = "2026-12-01"
        table = "Table 3 Global Mineral Resource estimate for the Example Project 2026"
        self.assertEqual(reported_estimate_year(table, cutoff), "2026")
        self.assertIsNone(reported_estimate_year(table.replace("2026", "2027"), cutoff))
        self.assertIsNone(reported_estimate_year("2026 Planned Example Mineral Resource estimate", cutoff))
        self.assertIsNone(reported_estimate_year("2026 Example Ore Reserve estimate", cutoff))
        self.assertIsNone(reported_estimate_year(f"{table} published 2026", cutoff))

    def test_wrapped_panel_date_requires_the_same_statement_page_and_edition(self):
        title = "MINERAL RESOURCE STATEMENT – EXAMPLE"
        proof = {"sha256": SHA, "page": 4, "quote": "As at 22 September 2026 1", "metadata": {
            "rule": "census-dated-resource-panel-v1", "scope_witness": title,
        }}
        date = {"statement_date": "2026-09-22", "date_basis": "ESTIMATE_EFFECTIVE_DATE", "evidence": proof}
        record = {"source_sha256": SHA, "physical_page": 4, "display_scope": f"{title} As at 22 September 2026"}
        self.assertEqual(reviewed_resource_panel_date([date], record, "2026-12-01"), ("2026-09-22", proof))
        for altered in ({"source_sha256": CAPTURE}, {"physical_page": 5},
                        {"display_scope": f"{title} As at 30 June 2025"}):
            self.assertIsNone(reviewed_resource_panel_date([date], {**record, **altered}, "2026-12-01"))
        self.assertIsNone(reviewed_resource_panel_date([date, date], record, "2026-12-01"))
        self.assertIsNone(reviewed_resource_panel_date([date], record, "2026-09-21"))

    def test_table_note_effective_date_uses_original_resource_scope_only(self):
        heading = "Table 3-1: 2026 Mineral Resource estimate"
        total = "Total  220  1.0  2,200"
        date_line = "2. The effective date of the Mineral Resource estimate is 13 May 2026."
        record = {"physical_page": 1, "caption_anchors": [
            {"physical_page": 1, "locator": "PDF page 1, line 1", "text": heading}],
            "row_anchor": {"physical_page": 1, "locator": "PDF page 1, line 3", "text": total}}

        def lookup(note=date_line, *, between="", next_table="", cutoff="2026-12-01"):
            document = PDFDocument(SHA, ("\n".join((heading, between, total, "Notes:", next_table, note)),), "native")
            return reviewed_resource_note_date(document, record, cutoff)

        date, evidence, metadata = lookup()
        self.assertEqual((date, evidence["locator"], evidence["text"]), ("2026-05-13", "PDF page 1, line 6", date_line))
        self.assertEqual(metadata["table_total_locator"], "PDF page 1, line 3")
        self.assertIsNone(lookup(date_line.replace("Mineral Resource estimate", "Ore Reserve")))
        self.assertIsNone(lookup(between="Table 3-2: MRE high-grade subset"))
        self.assertIsNone(lookup(next_table="Table 3-2: MRE high-grade subset"))
        self.assertIsNone(lookup(next_table=date_line.replace("13 May", "14 May")))
        self.assertIsNone(lookup(cutoff="2026-05-12"))
