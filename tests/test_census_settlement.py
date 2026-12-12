"""Controls for physical roles, conflict handling and terminal receipts."""

import gzip
import json
from pathlib import Path
import unittest

from au_ree_v3.census_field_binding import latest_title_list, reported_coordinate_pair, descriptive_value
from au_ree_v3.census_table_selection import table_facts
from au_ree_v3.resource_column_map import resource_tables
from au_ree_v3.researcher_resource_rules import TENEMENT


def lines(*rows):
    return [
        (x * 80, y * 14, x * 80 + 30, y * 14 + 8, text)
        for y, row in enumerate(rows)
        for x, text in enumerate(row)
    ]


def title(day, text, sha="edition"):
    return dict(
        rule_id=TENEMENT,
        clause={"value": text},
        quote=text,
        locator="row",
        page=1,
        published_at=day,
        sha256=sha,
        candidate_value=text,
    )


class Columns(unittest.TestCase):
    def test_layered_units_and_intervals(self):
        page = lines(
            ["Classification", "Tonnes", "TREO", "TREO", "La2O3", "Nd2O3"],
            ["Type", "Mt", "ppm", "t", "%", "ppm"],
            ["Inferred", "90.23", "402", "36,274", "<0.01", "-"],
            ["Indicated", "10", "100", "1,000", "BDL", "n.a."],
            ["Total", "100.23", "372", "37,274", "0.2", "35"],
        )
        (t,) = resource_tables("abc", [(15, page)])
        self.assertEqual(t["reconciliation"]["status"], "PASS")
        self.assertEqual([c["unit"] for c in t["cells"][:5]], ["Mt", "ppm", "t", "%", "ppm"])
        self.assertEqual(
            [c["reported_as"] for c in t["cells"] if "reported_as" in c], ["<0.01", "-", "BDL", "n.a."]
        )
        self.assertTrue(
            all(c["bbox"] and c["page"] == 15 and c["row_label"] and c["column_label"] for c in t["cells"])
        )
        self.assertIn("inf_treo_kt", {f for f, _, _ in table_facts(t)})

    def test_continuation_and_wrong_sum(self):
        a = lines(["Category", "Mt", "ppm"], ["Inferred", "90", "400"])
        b = lines(["Indicated", "10", "500"], ["Total", "140", "410"], ["Note:", "1", "2"])
        for second in (b, lines(["Category", "Mt", "ppm"], ["Indicated", "10", "500"], ["Total", "140", "410"])):
            (t,) = resource_tables("abc", [(1, a), (2, second)])
            self.assertEqual(t["reconciliation"]["status"], "FAIL")
            self.assertEqual({c["page"] for c in t["cells"]}, {1, 2})
            self.assertEqual(len(t["cells"]), 6)

    def test_reject_drill_and_legend(self):
        for line in (
            "0 5 10 km",
            "GDA94 / MGA zone 53",
            "EASTING NORTHING Azimuth",
            "Hole ID Azimuth Dip -22.23, 128.40",
        ):
            self.assertIsNone(reported_coordinate_pair(line))
        page = lines(["Hole ID", "Mt", "ppm", "Dip"], ["Total", "7", "14", "1"])
        self.assertFalse(list(resource_tables("abc", [(1, page)])))

    def test_dms_and_angular(self):
        for text in ("-22.23, 128.40", "22°13′48″S 128°24′00″E"):
            pair = reported_coordinate_pair(text)
            self.assertAlmostEqual(float(pair["coordinates"][0]), -22.23)
            self.assertAlmostEqual(float(pair["coordinates"][1]), 128.4)
        self.assertIsNone(reported_coordinate_pair("22°90′48″S 128°24′00″E"))

    def test_title_list(self):
        from types import SimpleNamespace
        project = SimpleNamespace(name="Example Project")
        mixed = [title("2024-01-01", x) for x in ("Example E37/1310", "Peer E37/1111")]
        self.assertEqual(latest_title_list(mixed, project)["candidate_value"], "E37/1310")
        old = title("2023-01-01", "E37/0011", "other")
        newest = [title("2024-01-01", t) for t in ("E37/1311", "E 37/1311", "E37/1310")]
        self.assertEqual(latest_title_list([old, *newest])["candidate_value"], "E37/1310 · E37/1311")
        self.assertIsNone(latest_title_list([*newest, title("2024-01-01", "EL4438", "different")]))
        self.assertIsNone(
            latest_title_list([title("2024-01-01", "E37/1311 Dead"), title("2024-01-01", "E37/1311 Live")])
        )

    def test_history_and_host_type(self):
        self.assertIsNone(descriptive_value("deposit_type", "Experience with alluvial deposits"))
        self.assertEqual(
            descriptive_value("deposit_type", "Clay-hosted REE mineralisation occurs within clay")["code"], "iac"
        )


class SignedCohort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path("docs/research")
        cls.summary = json.loads((folder / "round_summary_r332.json").read_bytes())
        cls.cells = json.loads(gzip.decompress((folder / "census_missing_cells_r332.json.gz").read_bytes()))
        prior = json.loads(gzip.decompress((folder / "census_missing_cells_r331.json.gz").read_bytes()))
        cls.keys = {(r["project_id"], r["column_id"]) for r in prior if r["state"] == "UNRESOLVED"}

    def test_only_open_keys_and_exhaustive_decisions(self):
        self.assertEqual(len(self.keys), 1289)
        self.assertEqual(len(self.cells), len(self.keys))
        ledger = {(r["project_id"], r["column_id"]): r["state"] for r in self.cells}
        self.assertEqual(set(ledger), self.keys)
        self.assertNotIn("UNRESOLVED", ledger.values())
        queued = self.summary["decision_queue"]
        self.assertCountEqual([tuple(k) for draft in queued for k in draft["cells"]],
                              [k for k, state in ledger.items() if state == "NEEDS_RESEARCHER_DECISION"])
        for draft in queued:
            self.assertTrue(draft["proposal"] and draft["failure_condition"])
            self.assertEqual(draft["unlock_count"], len(draft["dry_run"]))

    def test_loop_and_funnel(self):
        summary = self.summary
        self.assertEqual(summary["numeric_history"][-2:], [0, 0])
        self.assertEqual(summary["final_audit"]["status"], "PASS")
        self.assertGreater(summary["final_audit"]["completed"], 0)
        self.assertEqual(summary["verification"]["protected_cells"], 2896)
        for row in summary["rule_funnel"].values():
            self.assertEqual(row["passed"], row["written"] + len(row["passed_not_written"]))
            self.assertTrue(all(x["reason"] for x in row["passed_not_written"]))
        for group in summary["positioned_label_rates"].values():
            self.assertGreater(group["ratio"], 0)
        control = summary["verification"]["wudinna"]
        self.assertEqual(control["status"], "PASS")
        self.assertEqual(len(control["bindings"]), 3)
        for item in control["bindings"]:
            self.assertTrue(item["row_label"] and item["column_label"] and item["unit"])
            self.assertEqual(item["page"], 15)

    def test_scope_invariants_and_alternate_reads(self):
        from collections import defaultdict
        touched = defaultdict(set)
        failures = self.summary["table_reconcile_failures"]
        rejected = {row["table_id"] for row in failures}
        for row in failures:
            self.assertEqual(row["check"]["status"], "FAIL")
            self.assertIn(row["retry"], ("native", "ocr"))
        for row in self.cells:
            evidence = row["evidence"]
            if row["previous_blocker"] == "SOURCE_NOT_DISCLOSED" and row["state"] == "NOT_IN_SOURCES":
                self.assertEqual(evidence["table_id"], evidence["selected_anchor"]["table_id"])
            if row["state"] != "PRESENT":
                continue
            metadata = evidence.get("metadata", {})
            if row["column_id"].startswith(("mi_", "inf_", "el_", "mre_")):
                self.assertEqual(metadata["category_check"]["status"], "PASS")
                self.assertNotIn(metadata["table_id"], rejected)
                touched[row["project_id"]].add(metadata["table_id"])
        self.assertTrue(all(len(ids) == 1 for ids in touched.values()))
        self.assertTrue(all(len(draft["examples"]) == 3 for draft in self.summary["decision_queue"][:20]))

    def test_receipts_match_archived_artifacts(self):
        from hashlib import sha256
        docs = Path("docs/research")
        artifacts = self.summary["verification"]["dual_cold_replays"]["artifacts"]
        for name in ("decision_queue.json", "final_report.md"):
            self.assertEqual(sha256((docs / name).read_bytes()).hexdigest(), artifacts[name])
        plan = json.loads(gzip.decompress((docs / "positioned_ocr_plan_r332.json.gz").read_bytes()))
        self.assertEqual(self.summary["snapshot"]["positioned_ocr_sha256"], plan["packet_sha256"])
        self.assertEqual(len(set(map(tuple, plan["pages"]))), self.summary["actual_positioned_pages"])
        self.assertEqual(len(self.summary["mre_diagnosis"]), 13)
        self.assertEqual(sum(x["affected"] for x in self.summary["mre_diagnosis"].values()), 247)


class NativeLocationConflicts(unittest.TestCase):
    def test_two_feature_ids_are_not_missing_pdf_evidence(self):
        from au_ree_v3.census_terminal_review import review_gap

        features = [
            {"sha256": "a" * 64, "locator": f"feature={i}", "quote": "native geometry",
             "candidate_value": f"-20.0, {i}.0", "blocking_reason": "", "page": None}
            for i in (120, 121)
        ]
        mark = {"binding_attempts": [*features, features[0]], "attempts": [],
                "selection_blocker": "VALUE_CONFLICT"}
        review = {"selection": {"tied": []}, "documents": []}
        state, proof = review_gap(("p", "coordinates"), mark, {"open_blocker": "EVIDENCE_UNBOUND"},
                                  None, review, None, {}, ["unrelated_missing_pdf"])
        self.assertEqual(state, "NEEDS_RESEARCHER_DECISION")
        self.assertEqual(proof["failed_condition"], "VALUE_CONFLICT")
        self.assertEqual(len(proof["alternatives"]), 2)
        self.assertEqual(proof["policy_group"][1], "p")
