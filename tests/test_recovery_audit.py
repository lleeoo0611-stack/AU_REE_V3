"""The binding audit need not load a private archive to check its invariants."""

import unittest
from research.census_recovery import cue_review as cues
from research.census_recovery.recovery_audit import keyed, verify_science


class RecoveryAuditTest(unittest.TestCase):
    def test_scalar_is_not_page_and_a_mark_includes_its_page_only(self):
        def row(marks):
            return dict(recheck=dict(evidence=dict(signals=[["sha", marks]])))
        result = cues.requests({("one", "product"): row(2), ("two", "grade"): row([[4, "unit"]])}, {"sha": 5})
        self.assertEqual(list(result["sha"]), [1, 2, 3, 4, 5])
        self.assertEqual(result["sha"][2], {"product"})
        self.assertEqual(result["sha"][4], {"grade", "product"})
        with self.assertRaises(ValueError):
            cues.requests({("a", "g"): row([0])}, {"sha": 5})

    def test_repeated_sha_unions_pages_without_inflating_the_hit_count(self):
        page = dict(hits={"product": [1, "concentrate", 0]}, native=1)
        docs = {"sha": dict(direct=[1, 2, 3], pages=dict.fromkeys("123", page))}
        signals = [("sha", [[2, "unit"], [1, "product"]]), ("sha", [2, 3])]
        result = cues.reading_summary("product", signals, docs)
        self.assertEqual(result["checked"], {"sha": [1, 2, 3]})
        self.assertEqual(result["matching_bands"], 3)
        full = cues.reading_summary("product", [("sha", 3), *signals], docs)
        self.assertEqual(full["checked"], {"sha": "all"})
        self.assertEqual(full["matching_bands"], 3)

    def test_subscripts_and_hits_do_not_establish_a_measurement(self):
        self.assertEqual(cues.nums("Y₂O₃ CeO2 Pr6O11"), [])
        self.assertEqual(cues.nums("Y₂O₃ 1,680"), ["1680"])
        lines = ["Total 17.49 Mt", "Y₂O₃"]
        self.assertEqual(cues.find_line("el_y2o3", lines, ["total17.49mt", "y2o3"]), [2, "Y₂O₃", 0])
        self.assertEqual(cues.cause(dict(gate="no field cue", historical_gaps=[]), {}), "J")

    def test_failed_access_requires_proof_and_does_not_imply_absence(self):
        route = dict(gate="access restricted", historical_gaps=[])
        self.assertEqual(cues.cause(route, {}), "J")
        self.assertEqual(cues.cause(route, {"blocked_refs": ["ref"]}), "F")
        route["historical_gaps"] = ["sha"]
        self.assertEqual(cues.cause(route, {}), "E")
        self.assertEqual(cues.cause(route, {}, conflict=dict(primary="I")), "I")
        self.assertEqual(cues.cause(route, {}, gain=dict(method="descriptive")), "A")

    def test_numerals_on_an_adjacent_page_are_not_evidence_for_this_key(self):
        pages = {"sha": dict(direct=[2], pages={"1": dict(hits={"f": [1,"9",1]}), "2": dict(hits={})})}
        self.assertIsNone(cues.reading_summary("f", [["sha", [2]]], pages)["best_cue"])
        with self.assertRaises(ValueError):
            cues.reading_summary("f", [["sha", [1]]], pages)

    def test_formal_values_need_exact_project_key_and_lineage(self):
        reference = [dict(project_id="p", legacy_column_id="x", formal_value="1.00", formal_lineage_id="id")]
        entry = dict(formal_key=["p","x"], badges=["VERIFIED"], value="1.00", lineage_id="id")
        project = dict(project_id="p", cells={}, mre_details=[entry], review=[dict(badges=["VERIFIED"])])
        doc = dict(verified_formal_entries=1, projects=[project])
        self.assertEqual(verify_science(doc, reference)["other_verified_badges"], 1)
        entry["value"] = "1"
        with self.assertRaises(ValueError):
            verify_science(doc, reference)
        entry.update(value="1.00", lineage_id="wrong")
        with self.assertRaises(ValueError):
            verify_science(doc, reference)
        with self.assertRaises(ValueError):
            keyed([dict(project_id="p", column_id="x")] * 2)
