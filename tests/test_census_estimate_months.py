"""Display a verified estimate-month label at the precision printed in the source."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_statement_context import reviewed_statement_context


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
