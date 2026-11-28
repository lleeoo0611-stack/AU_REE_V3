import unittest
from collections import defaultdict

from tools.review_native_claim_positions import _CROSS_TABLE, _complete_row, _disposition, _same_row


class NativeClaimPositionReviewTest(unittest.TestCase):
    def setUp(self):
        self.identity = {"project_id": "P", "source_sha256": "a" * 64, "physical_page": 2}
        self.original = {
            "observed_caption": "Table 9-3: Demo Mineral Resource", "row_text": "Total 44 10.0 3.2",
            "printed_token": "10.0", "role": ("grade", "TREO"), "native_unit": "ppm", "denominator": None,
            "caption": {"locator": "caption"}, "row": {"locator": "row"},
            "readback": {"cell": {"locator": "printed_position", "box_pt": [1, 2, 3, 4]},
                         "anchors": {"column_label": {"text": "TREO"}, "unit_label": {"text": "(ppm)"}}},
        }
        self.edition = {"url": "https://example.com/doc.pdf", "edition_id": "edition", "receipt_sha256": "capture",
                        "temporal_decision": {"decision_id": "eligible"}}

    def test_numeric_equality_cannot_deduplicate_another_table_or_row(self):
        nearby = {"row_text": "Total 44 10.0 3.2", "token": "10.0", "caption": "Table 9-2: Demo Mineral Resource"}
        self.assertFalse(_same_row(nearby, self.original))
        parent_reference = {**self.original, "observed_caption": "Table 9"}
        self.assertFalse(_same_row(nearby, parent_reference))
        with_caption = {**nearby, "caption": self.original["observed_caption"], "row_text": "Total 44 10.0 8.2"}
        self.assertFalse(_same_row(with_caption, self.original))
        self.assertTrue(_same_row({**nearby, "caption": self.original["observed_caption"]}, self.original))

    def test_cross_table_markers_remain_navigation_even_with_valid_candidate_edition(self):
        decision, record = _disposition(self.identity, {"status": _CROSS_TABLE}, self.original, defaultdict(list),
                                        self.edition, {})
        self.assertEqual(decision["page_markers_usage"], "NAVIGATION_ONLY")
        self.assertEqual(decision["disposition"], "CROSS_TABLE_RELATIONSHIP_UNPROVEN")
        self.assertIsNone(record)

    def test_cross_table_marker_value_requires_the_independent_original_table_row(self):
        printed = _complete_row({"locator": "box", "physical_page": 2, "text": "Total 44 10.0"},
                                ["Table 9-3: Demo Mineral Resource", "Total 44   10.0  3.2"])
        original = {**self.original, "row": printed}
        proof = {"unrelated": {**self.identity, "scope": "Demo", "caption": "Table 9-2: Demo Mineral Resource",
                               "row_locator": printed["locator"], "row_text": printed["text"]}}
        decision, _ = _disposition(self.identity, {"status": _CROSS_TABLE}, original, defaultdict(list), self.edition,
                                   {}, statement_rows=proof)
        self.assertEqual(decision["disposition"], "CROSS_TABLE_RELATIONSHIP_UNPROVEN")
        proof["exact"] = {**proof["unrelated"], "caption": self.original["observed_caption"]}
        decision, raw = _disposition(self.identity, {"status": _CROSS_TABLE}, original, defaultdict(list), self.edition,
                                     {}, statement_rows=proof)
        self.assertEqual(decision["page_markers_usage"], "NAVIGATION_ONLY")
        self.assertEqual(raw["statement_relationship_id"], "exact")

    def test_candidate_keeps_original_precision_without_formal_approval(self):
        decision, record = _disposition(self.identity, {"status": "BOXED_CELL_FOUND_MARKERS_SPAN_TABLE_ZONES"},
                                        self.original, defaultdict(list), self.edition, {})
        self.assertEqual(decision["disposition"], "NEW_RAW_CANDIDATE")
        self.assertEqual(record["value_anchor"]["text"], "10.0")
        self.assertFalse(record["formal_admission"])
        held, record = _disposition(self.identity, {"status": "BOXED_CELL_FOUND_MARKERS_SPAN_TABLE_ZONES"},
                                     {**self.original, "denominator": "% of total HM"}, defaultdict(list), self.edition, {})
        self.assertEqual(held["disposition"], "DIFFERENT_OR_UNBOUND_MATERIAL_DENOMINATOR")
        self.assertIsNone(record)


if __name__ == "__main__":
    unittest.main()
