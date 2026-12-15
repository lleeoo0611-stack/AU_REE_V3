"""Exercise the historical adapter separately from live SQLite traversal."""

import json
import sqlite3
from pathlib import Path
import tempfile
import unittest

from au_ree_v3.knowledge import QUERIES, edges, index_facts, query
from au_ree_v3.migration.research_links import import_links, rebuild_links
from au_ree_v3.research_graph import anchor, edge, fact, insert, node
from au_ree_v3.store import Store


class EditionAudit(unittest.TestCase):
    def test_original_receipt_after_reopen(self):
        source = Path(__file__).resolve().parents[1] / "docs/research/round_summary_r363.json"
        evidence = json.loads(source.read_bytes())["evidence"]
        links = evidence["links"]
        conflict = next(r for r in links if r["link"]["relation"] == "incompatible classification")
        confirmed = next(r for r in links if r["link"]["relation"] == "restatement")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "graph.sqlite"
            with Store(path) as store, store.transaction():
                db = store.connection
                for r in links:
                    node(db, r["project"], "Project", r["project_name"])
                self.assertEqual(import_links(db, evidence), len(links))
                writes = db.total_changes
                self.assertEqual(import_links(db, evidence), len(links))
                self.assertEqual(db.total_changes, writes)
                altered = [*links[:-1], dict(links[-1], projection_allowed=True)]
                with self.assertRaises(ValueError):
                    import_links(db, dict(evidence, links=altered))
            with Store(path) as store:
                db = store.connection
                self.assertEqual(rebuild_links(db), links)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                records = db.execute("""SELECT relation,status,eligible,count(*) FROM graph_relation
                    WHERE relationship_id IS NOT NULL GROUP BY 1,2,3 ORDER BY 1""").fetchall()
                self.assertEqual(records, [
                    ("CONFLICTS_WITH", "conflict", 0, 6), ("PART_OF", "candidate", 0, 32),
                    ("REFERENCES", "candidate", 0, 114), ("RESTATES", "verified", 0, 1)])
                controls = query(db, "conflicts", conflict["project"])
                row, = [r for r in controls if r["id"] == conflict["link"]["relationship_id"]]
                hashes = {row["sha256"], row["witness_sha"]}
                self.assertEqual(hashes, {conflict["report"], conflict["original"]})
                history = query(db, "versions", confirmed["estimate"])
                self.assertIn(confirmed["link"]["relationship_id"], {r["id"] for r in history})
                self.assertIn(confirmed["project"], {r["project_id"] for r in query(db, "projects", confirmed["original"])})
                self.assertFalse(any(r["eligible"] for r in history))

    def test_unregistered_project_rolls_back_edition_batch(self):
        source = Path(__file__).resolve().parents[1] / "docs/research/round_summary_r363.json"
        with Store(":memory:") as store, store.transaction():
            with self.assertRaises(sqlite3.IntegrityError):
                import_links(store.connection, json.loads(source.read_bytes()))
            self.assertEqual(store.connection.execute("SELECT count(*) FROM graph_node").fetchone(), (0,))


class KnowledgeQueries(unittest.TestCase):
    def test_native_graph(self):
        sha = "3" * 64
        with Store(":memory:") as store, store.transaction():
            db = store.connection
            p = node(db, "test", "Project")
            named = node(db, "vein", "Deposit", "First vein")
            proof = anchor(db, sha, 4, "row 7", "new analyte 11")
            ore = fact(db, p, "new analyte", 11, subject_id=named, anchor_id=proof)
            s = node(db, "estimate-1", "ResourceStatement")
            grade = fact(db, p, "grade", 90, statement_id=s, scope="Group", anchor_id=proof)
            derived = fact(db, p, "converted", 50, status="experimental")
            second = fact(db, p, "scaled", 25, status="experimental")
            other = fact(db, p, "incompatible", 8, status="conflict")
            for output, input_id in ((derived, ore), (derived, grade), (second, derived)):
                edge(db, output, "DERIVED_FROM", input_id, rule="test-dependency")
            edge(db, derived, "DERIVED_FROM", other, rule="rejected", status="conflict")
            edge(db, second, "CONFLICTS_WITH", other, rule="incompatible", status="conflict")
            self.assertGreater(index_facts(db), 0)
            self.assertEqual(index_facts(db), 0)
            self.assertEqual([r["statement_id"] for r in query(db, "history", p)], [s])
            self.assertEqual([r["id"] for r in query(db, "deposit", named)], [ore])
            self.assertEqual({r["id"] for r in query(db, "upstream", second)}, {ore, grade, derived})
            self.assertEqual({r["fact_id"] for r in query(db, "evidence", second) if r["page"] == 4}, {ore, grade})
            fwd = edges(db, derived)
            rev = edges(db, ore, reverse=True)
            self.assertTrue({e["id"] for e in fwd} & {e["id"] for e in rev})
            with self.assertRaises(ValueError):
                query(db, "arbitrary", p)
            for name in QUERIES:
                with self.subTest(name=name):
                    self.assertEqual(query(db, name, "' OR 1=1 --"), [])

    def test_native_caption_scope_does_not_link_ambiguous_rows_or_reserves(self):
        with Store(":memory:") as store, store.transaction():
            db = store.connection
            p = node(db, "p", "Project")
            sha = "e" * 64
            proof = anchor(db, sha, 3, "line 7", "Total 12")
            insert(db, "document_read", id="native", sha256=sha, project_id=p, cutoff="2025-06-01",
                   reader="PDF", parser_sha256="a" * 64, temporal_decision="{}", fingerprint="b" * 64)
            for index, (title, bound) in enumerate((
                ("First Mineral Resources", True), ("West Mineral Resources", False),
                ("First Mineral Resource and Ore Reserve", True), ("First Exploration Target", True),
            )):
                caption = dict(text=title, physical_page=3, locator=f"line {index + 1}")
                fid = fact(db, p, "ore_mass", 12, anchor_id=proof,
                           metadata={"binding": {"caption_anchors": [caption]}})
                insert(db, "read_fact", read_id="native", fact_id=fid, scope_match=bound)
            index_facts(db)
            history = query(db, "history", p)
            self.assertEqual(len(history), 1)
            self.assertEqual((history[0]["status"], history[0]["eligible"]), ("candidate", 0))

    def test_dependency_impact_and_decisions_reopen(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "research.sqlite"
            with Store(path) as store, store.transaction():
                db = store.connection
                p = node(db, "project", "Project")
                direct = fact(db, p, "input", 1)
                result = fact(db, p, "output", 2, status="experimental")
                edge(db, result, "DERIVED_FROM", direct, rule="experimental")
                insert(db, "indicator_definition", code="output", version="1", definition="output", routes=[])
                insert(db, "indicator_result", id="indicator", project_id=p, indicator="output",
                       fact_id=result, status="experimental", reason="method not approved")
                for state in (0, 1):
                    insert(db, "research_task", id=f"task-{state}", project_id=p, indicator="output",
                           required=["grade", "recovery"], available=["grade"], transformation="balance",
                           downstream=[], priority=1, state="missing", source_status="partial",
                           stop_rule="new evidence required", active=state)
                insert(db, "decision_criterion", code="test", version="1", unit="t", definition={})
                insert(db, "decision_matrix", project_id=p, code="test", state="UNKNOWN", reason="conflict",
                       version="1", context={})
            with Store(path) as store:
                db = store.connection
                self.assertEqual([r["indicator"] for r in query(db, "downstream", direct)], ["output"])
                self.assertEqual([r["missing"] for r in query(db, "missing", "output")], ["recovery"])
                self.assertEqual([r["state"] for r in query(db, "eligibility", p)], ["UNKNOWN"])
                for op in QUERIES:
                    self.assertIsInstance(query(db, op, p), list)
