"""Check archived text cannot borrow unrelated current or forecast evidence."""

import unittest

from au_ree_v3.attribute_recovery import _indicated_roles, _typed_link


class AttributeRecoveryTests(unittest.TestCase):
    def test_language_indicators_preserve_roles(self):
        self.assertEqual(_indicated_roles("ASX代碼", [{"quote": "The company traded as ASX: ABC"}]),
                         ["HISTORICAL_LISTING_REFERENCE"])
        self.assertEqual(_indicated_roles("未上市公司", [{"quote": "Geoscience Pty Ltd was incorporated in 2024."}]),
                         ["CORPORATE_FORM_REFERENCE"])
        self.assertEqual(_indicated_roles("開發商", [{"quote": "The area was operated by the company before it sold it."}]),
                         ["FORMER_INTEREST_REFERENCE", "OPERATOR_REFERENCE"])
        self.assertEqual(_indicated_roles("礦床型態", [{"quote": "A possible clay hosted exploration target."}]),
                         ["EXPLORATION_MODEL", "HOST_DESCRIPTION"])
        self.assertEqual(_indicated_roles("產品/產出", [{"quote": "The company forecasts an average annual concentrate rate."}]),
                         ["FORECAST_INDICATOR", "PRODUCT_REFERENCE"])
        self.assertEqual(_indicated_roles("開發階段", [{"quote": "The company expects to complete the scoping study."}]),
                         ["PLANNED"])

    def test_exact_typed_link_requires_original_text_location(self):
        project, digest = "fixture", "a" * 64
        column = "開發階段"
        clause = {"page": 2, "quote": "The company completed the Pre-Feasibility Study in July 2026."}
        candidate = {"selection": {"selection_id": "selection"}, "evidence": [clause]}
        assessed = {(project, digest, "DEVELOPMENT_STAGE"): [candidate]}
        census = {(project, column): {"selection_id": "selection"}}

        def linked(*anchors):
            return _typed_link(column, project, digest, anchors, assessed, census)

        self.assertEqual(linked({"page": 2, "quote": "Pre-Feasibility Study in July 2026"}), (candidate, None))
        for evidence in ({**clause, "page": 1}, {"page": 2, "quote": "company"},
                         {"page": 2, "quote": "The company planned the Pre-Feasibility Study in July 2026."}):
            with self.subTest(evidence=evidence):
                self.assertEqual(linked(evidence), (None, "QUALIFIED_ASSERTION_IS_AT_A_DIFFERENT_ORIGINAL_LOCATION"))
