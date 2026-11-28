import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.evaluate_resource_relationships import (
    DEFAULT_ORACLE, _category_status, _cutoff_status, _date_status, _same_position, verify_sources,
)


class ResourceRelationshipEvaluatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oracle = json.loads(DEFAULT_ORACLE.read_text(encoding="utf-8"))

    def test_original_annotation_counts_and_numerical_context(self):
        query = self.oracle["cards"]
        rows = self.oracle["statements"]
        self.assertEqual(len(query), 55)
        self.assertEqual(len({card["candidate_ids"][0] for card in query}), 55)
        self.assertEqual(len(rows), 12)
        self.assertEqual(len({card["source_sha256"] for card in query}), 11)
        brockman = next(card for card in query if card["source_sha256"].startswith("a861c5"))
        self.assertEqual((brockman["variable"], brockman["native_unit"], brockman["printed_value"]),
                         ("y2o3_ppm", "%", "0.11"))
        captured = {**brockman}
        for name, field in (("header", "header_text"), ("unit", "unit_text"), ("value", "printed_value")):
            captured[f"{name}_anchor"] = {"locator": brockman[f"{name}_locator"], "text": brockman[field]}
        self.assertTrue(_same_position(brockman, captured))
        captured["native_unit"] = "ppm"
        self.assertFalse(_same_position(brockman, captured))

    def test_companion_cutoff_needs_original_page_and_analyte(self):
        koppamurra = next(row for row in self.oracle["statements"].values()
                         if row["source_sha256"].startswith("7595d0"))
        printed = {"amount": "325", "unit": "ppm", "analyte": "TREO-CeO₂", "operator": ">"}
        result = {"status": "BOUND", "value": printed, "witnesses": [{"locator": "PDF page 28, lines 24-25"}]}
        self.assertEqual(_cutoff_status(koppamurra["cutoff"], result, 8), "MATCH")
        self.assertEqual(_cutoff_status(koppamurra["cutoff"], {**result, "witnesses": [
            {"locator": "PDF page 8, lines 44-45"}]}, 8), "MISMATCH")
        printed["analyte"] = "TREO"
        self.assertEqual(_cutoff_status(koppamurra["cutoff"], result, 8), "MISMATCH")

    def test_operator_conflict_and_categories_preserve_anchor_identity(self):
        cummins = next(row for row in self.oracle["statements"].values()
                      if row["source_sha256"].startswith("5c0fe3"))
        proper = [{"locator": "PDF page 2, line 1"}, {"locator": "PDF page 2, line 31"}]
        values = [{"value": {"amount": "2.5", "unit": "%", "analyte": "P2O5", "operator": op},
                   "witnesses": [proof]} for op, proof in zip(("≥", ">"), proper, strict=True)]
        case = {"status": "CONFLICT", "value": None, "witnesses": proper, "alternatives": values}
        self.assertEqual(_cutoff_status(cummins["cutoff"], case, 2), "CONFLICT_PRESERVED")
        self.assertEqual(_cutoff_status(cummins["cutoff"], {**case, "alternatives": values[:1]}, 2), "MISMATCH")
        self.assertEqual(_category_status(cummins, "Indicated + Inferred", "PDF page 2, line 24"), "MATCH")
        self.assertEqual(_category_status(cummins, "Indicated + Inferred", "PDF page 1, line 24"), "CATEGORY_VALUE_ONLY")

    def test_republication_and_neighboring_reserve_dates_do_not_count(self):
        rows = self.oracle["statements"]
        for source, printed_date, page in (("7595d0", "2026-06-25", 8), ("63bc03", "2017-06-07", 36)):
            row = next(row for row in rows.values() if row["source_sha256"].startswith(source))
            wrong_role = {"status": "BOUND", "value": {"date": printed_date, "precision": "DAY"},
                          "witnesses": [{"locator": f"PDF page {page}, line 1"}]}
            self.assertEqual(_date_status(row["estimate_date"], wrong_role, page), "MISMATCH")

    def test_missing_objects_remain_blocked_and_a_wrong_digest_fails(self):
        with TemporaryDirectory() as directory:
            objects = Path(directory)
            self.assertEqual(set(verify_sources(self.oracle, objects).values()), {"BLOCKED"})
            first = self.oracle["cards"][0]["source_sha256"]
            (objects / first).write_bytes(b"a different source")
            with self.assertRaisesRegex(ValueError, "CAS SHA differs"):
                verify_sources(self.oracle, objects)
