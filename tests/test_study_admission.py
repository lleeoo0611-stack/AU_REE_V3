"""Evidence-bound milestone, isolation, receipt integrity and independent layout controls."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as Item
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from au_ree_v3.contracts import ContractViolation
from au_ree_v3.contracts.milestone import STAGES, calendar, milestone
from au_ree_v3.research_graph import node
from au_ree_v3.research_runtime import rebuild,fingerprint
from au_ree_v3.research_support import diagnose,frontier
from au_ree_v3.sand_layout import sand_tokens
from au_ree_v3.study_admission import select_event,trusted_receipt
from au_ree_v3.store import Store


class StudyControls(unittest.TestCase):
    def test_six_attained_events_keep_reported_precision(self):
        for stage in STAGES:
            verb = "started" if stage in STAGES[-2:] else "was completed"
            noun = "Scoping Study" if stage=="Scoping" else stage
            actual = milestone(f"The {noun} {verb} in March 2021")
            self.assertEqual(actual[:2],(stage,"March 2021"))
        self.assertEqual(calendar("March 2021"),"2021-03")
        self.assertEqual(calendar("2020"),"2020")
        self.assertIsNone(calendar("31 June 2021"))
        for text in ("A DFS was not completed in 2021","DFS is planned in 2025",
                     "PFS commenced in 2021","Construction will commence in 2021",
                     "Pilot production started in 2020","DFS completed in Micromine 2025",
                     "DFS drilling was completed in 2022","Completed DFS and PFS in 2021",
                     "PFS expected to be completed on 1 January 2027","DFS completed in software 2021"):
            self.assertIsNone(milestone(text),text)

    def test_incompatible_dates_do_not_imply_latest(self):
        def event(date,claim="DFS"):
            return Item(measurement=Item(raw=Item(event_date=date),candidate=Item(value="4"),anchor=Item(quote=claim)))
        original = event("2024-02")
        self.assertIsNone(select_event([original,event("2024-03")]))
        self.assertIs(select_event([original,original]),original)
        updated = event("2025","updated DFS")
        self.assertIsNone(select_event([original,updated]))  # a label cannot prove lineage

    def test_receipt_must_be_independent_and_exact(self):
        path = Path(self.enterContext(TemporaryDirectory()))/"issued.json"
        path.write_text(json.dumps({"release":"x","evidence_ids":["p"]}))
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(trusted_receipt(path,sha,"x"),("p",))
        with self.assertRaises(ContractViolation):
            trusted_receipt(path,sha,"y")
        path.write_text("{}")
        with self.assertRaises(ContractViolation):
            trusted_receipt(path,sha,"x")

    def test_unseen_tail_order_and_ambiguous_rails(self):
        body = ("Bulk           Slimes Oversize\nCategory Tonnes HM % Ilmenite Zircon % %\n"
                "Measured 230 7.8 50 20 5.1 2.1\nInferred 15 3 22 - 10 5\nTotal 20 10 30 25 24 2 4")
        matches = list(sand_tokens([body]))
        self.assertEqual([r["raw"] for r in matches],["7.8","5.1","2.1"])
        self.assertTrue(all(not r["projection_allowed"] for r in matches))
        self.assertFalse(list(sand_tokens([body.replace("HM %","HM")])))
        self.assertFalse(list(sand_tokens([body.replace("Zircon","Ilmenite")])))

    def test_empty_and_explicit_release_do_not_mix(self):
        with Store(":memory:") as s:
            with s.transaction():
                node(s.connection,"p","Project","Example")
            rebuild(s)
            old = fingerprint(s.connection)
            for invalid in ("","unknown"):
                with self.assertRaises(ContractViolation):
                    rebuild(s,release_id=invalid)
                self.assertEqual(fingerprint(s.connection),old)
            report = diagnose(s.connection)
            self.assertEqual(len(report["cells"]),9)
            self.assertEqual(len(report["combinations"]),511)
            self.assertTrue(all(c["diagnosis"] and not c["comparable"] for c in report["cells"]))
            self.assertFalse(report["pareto"])

    def test_schema_rolls_back_as_a_unit(self):
        import sqlite3
        from au_ree_v3 import store
        path = Path(self.enterContext(TemporaryDirectory()))/"study.sqlite"
        with patch.object(store,"SCHEMA_VERSION",5),Store(path) as s:
            before = fingerprint(s.connection)
        with patch.dict(store._MIGRATIONS,{6:(*store._MIGRATIONS[6],"CREATE TABLE invalid broken")}):
            with self.assertRaises(sqlite3.OperationalError):
                Store(path)
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],5)
            self.assertEqual(fingerprint(conn),before)
        with Store(path) as upgraded:
            self.assertEqual(upgraded.connection.execute("PRAGMA user_version").fetchone()[0],6)

    def test_frontier_penalizes_double_counting(self):
        row = dict(codes="a+b",n=3,dimensions=2,complete=["p","q","s"],shared=[],rank_range=0)
        other = dict(row,codes="a+c",shared=["p"])
        self.assertEqual(frontier([row,other,dict(row,rank_range=None)]),["a+b"])
