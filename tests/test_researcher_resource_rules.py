from pathlib import Path
import unittest

from au_ree_v3.census_resource_rebinding import load_rebinding, rebind_project, summarize_rebinding
from au_ree_v3.researcher_resource_rules import (
    CUTOFF, DATES, LABEL, RESTATEMENT, SCOPE, cutoff_receipt, date_receipt, label_receipt, scope_receipt,
)


CUTOFF_DAY = "2026-12-01"
ROOT = Path(__file__).resolve().parents[1]


def witness(quote):
    return {"physical_page": 3, "quote": quote, "locator": "PDF page 3, line 8"}


def source(sha="a" * 64, day="2026-11-30"):
    return {"sha256": sha, "page": 3, "quote": "JORC Mineral Resource Estimate", "url": "",
            "locator": "PDF page 3, line 8", "published_at": day, "metadata": {"temporal_decision_id": "time-gate"}}


class ResearcherResourceRulesTests(unittest.TestCase):
    def test_policy_has_all_governed_rules_and_a_unique_fixed_cohort(self):
        cohort, _ = load_rebinding(ROOT / "config/researcher_rule_decisions.json",
                                   ROOT / "docs/research/census_remaining_cells_r317.json.gz", CUTOFF_DAY, "Asia/Taipei")
        self.assertEqual((len(cohort), sum(map(len, cohort.values()))), (93, 2721))

    def test_cutoff_preserves_currency_and_unit_and_never_combines_different_thresholds(self):
        detail = cutoff_receipt([witness("Mineral resources reported at a cut-off value of US$30/t NSR")])
        self.assertEqual((detail["value"], detail["cutoff_basis"], detail["raw_unit"]),
                         ("US$30/t", "NSR US$/t", "US$/t"))
        self.assertEqual(cutoff_receipt([witness("cut-off 10 ppm")])["cutoff_basis"], "NOT_STATED")
        self.assertIsNone(cutoff_receipt([witness("cut-off 10 ppm"), witness("cut-off 20 ppm")]))
        self.assertIsNone(cutoff_receipt([witness("Ore reserves at a cut-off 1% THM")]))

    def test_estimate_effective_date_never_copied_from_publication_or_capture(self):
        result, error = date_receipt(source(), {}, [], CUTOFF_DAY)
        self.assertEqual((result["date_basis"], result["value"], error),
                         ("UPPER_BOUND_BY_PUBLICATION", "NOT_DISCLOSED", ""))
        self.assertEqual(date_receipt(source(day=""), {}, [], CUTOFF_DAY),
                         (None, "PUBLICATION_DATE_UNBOUND"))
        self.assertEqual(date_receipt(source(day="2026-12-02"), {}, [], CUTOFF_DAY),
                         (None, "PUBLICATION_DATE_UNBOUND"))
        roles = {"ESTIMATE_EFFECTIVE_DATE": {"value": {"date": "2026-12"}}}
        self.assertEqual(date_receipt(source(), roles, [], CUTOFF_DAY), (None, "DATE_CONFLICT"))
        roles["ESTIMATE_EFFECTIVE_DATE"]["value"]["date"] = "2024-09-16"
        self.assertEqual(date_receipt(source(), roles, [], CUTOFF_DAY)[0]["value"], "2024-09-16")

    def test_project_total_requires_positive_evidence(self):
        self.assertIsNone(scope_receipt([witness("Mineral Resource — Example Deposit")]))
        self.assertIsNone(scope_receipt([witness("Global MRE excluding the western deposit")]))
        self.assertEqual(scope_receipt([witness("Global MRE")])["scope_basis"], "PROJECT_TOTAL")
        self.assertEqual(scope_receipt([witness("The only deposit is called New")])["scope_basis"], "SINGLE_DEPOSIT")

    def test_image_numbers_need_independent_verification(self):
        self.assertIsNone(label_receipt("Indicated", "TREO (t)", ocr_check={"method": "OCR_ONLY"}))
        result = label_receipt("Indicated", "TREO (t)", inherited=["Contained"], bbox=[23, 40, 90, 70],
                               ocr_check={"method": "SAME_TABLE_ARITHMETIC", "status": "PASS"})
        self.assertEqual(result["read_method"], ["ocr", "table_structure", "header_inheritance"])
        self.assertEqual(result["label_text_as_read"], {"column": ["Contained", "TREO (t)"], "row": "Indicated"})

    def test_combined_gates_must_pass_and_receipt_preserves_originals(self):
        class CAS:
            def path(self, sha):
                return ROOT / "AGENTS.md"

        def entry(value, origin, proof, **fields):
            return {"value": value, "origin": origin, "evidence": proof, **fields}

        def cell(items):
            return {"entries": items}

        sha = "a" * 64
        editions = {sha: {"sha256": sha, "final_url": ""}}
        pending = ("NEEDS_VERIFICATION", "EVIDENCE_UNBOUND", "UNRESOLVED", {})
        cohort = {"mre_cutoff": pending, "mre_scope": pending, "mi_treo_kt": pending}
        project = {"cells": {key: cell([]) for key in cohort}}
        row = {"scope": "Some Property Global MRE", "evidence": source(sha, day="2026-12-02"),
               "statement_id": "original", "category": "INDICATED_ONLY", "page": 3, "cover": "",
               "row_label": "Indicated", "roles": {},
               "witnesses": [witness("Some Property Global MRE"), witness("cut-off of 30 ppm TREO")], "measurements": {}}
        results = list(rebind_project(project, cohort, [row], editions, CAS(), CUTOFF_DAY,
                                     entry=entry, cell=cell, original_shas={sha}))
        self.assertFalse(project["cells"]["mre_cutoff"]["entries"])
        self.assertEqual(results[0]["attempts"][0]["first_blocking_reason"], "PUBLICATION_DATE_UNBOUND")
        row["evidence"] = source(sha)
        results = list(rebind_project(project, cohort, [row], editions, CAS(), CUTOFF_DAY,
                                     entry=entry, cell=cell, original_shas={sha}))
        self.assertEqual(project["cells"]["mre_cutoff"]["entries"][0]["value"], "30 ppm")
        self.assertEqual(results[0]["disposition"], "WRITTEN")
        summary = summarize_rebinding([{"project_id": "p", "name": "example", "cells": results}])
        self.assertEqual(summary["funnel"][CUTOFF], {"candidate": 1, "passed": 1, "written": 1})
        self.assertGreater(summary["funnel"][SCOPE]["written"], 0)
        self.assertEqual(summary["funnel"][RESTATEMENT]["candidate"], 0)
        self.assertEqual(summary["funnel"][LABEL]["written"], 0)
        self.assertEqual(summary["funnel"][DATES]["written"], 2)


if __name__ == "__main__":
    unittest.main()
