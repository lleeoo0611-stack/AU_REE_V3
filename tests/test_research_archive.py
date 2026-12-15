"""Hermetic authenticated-edition import, lineage isolation and inverse audit."""

import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from au_ree_v3.contracts import ContractViolation
from au_ree_v3.migration import research_archive as history
from au_ree_v3.store import Store


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ResearchArchiveTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.database = self.root / "research.sqlite"
        self.cas = self.root / "cas" / "objects"
        self.cas.mkdir(parents=True)
        self.source = self.put(b"%PDF-1.7\nfixture")
        self.formal = self.root / "lineage.csv"
        self.formal.write_text("project_id,legacy_column_id,result,formal_value,formal_lineage_id\n"
                               "p,x,MATCH,1.00,official-1\n")
        self.board = self.root / "archived.gz"
        evidence = dict(sha256=self.source, page=1, locator="table 9, row 3", quote="Total 1.00 Mt",
                        metadata={"row": "Total"}, published_at=None)
        original = dict(value="1.00", unit="Mt", raw_value="1000", raw_unit="kt", scope="whole",
                        statement_date="2022", statement_id="S", origin="FORMAL_SELECTION",
                        basis=None, category="Total", formal_key=["p", "x"], evidence=evidence,
                        lineage_id="official-1", badges=["VERIFIED"])
        other = dict(original, value="1.10", origin="DISPLAY_DERIVATION", evidence={"locator": ""},
                     lineage_id="second", input_observation_ids=["official-1", "unavailable"])
        del other["formal_key"]
        project = dict(name="Demo", project_id="p", legacy_review=[], review=[], mre_details=[],
                       cells={"mass": dict(status="PRESENT", status_reason="", entries=[original, other]),
                              "blank": dict(status="NO_SOURCE", status_reason="unknown", entries=[])})
        self.snapshot = dict(candidate_id="edition", cutoff="2023-01-01", projects=[project])
        self.entry = original

    def put(self, data):
        payload = data if isinstance(data, bytes) else json.dumps(data).encode()
        sha = digest(payload)
        (self.cas / sha).write_bytes(payload)
        return sha

    def signed_fixture(self):
        self.board.write_bytes(gzip.compress(json.dumps(self.snapshot).encode(), mtime=0))
        temporal = dict(source_sha256=self.source, publication_date=None, earliest_proven_public_date=None,
                        acquired_at=None, reacquired_at=None, decision_id="T1", cutoff=self.snapshot["cutoff"],
                        policy_version="1", reason="unknown", status="UNKNOWN")
        items = [dict(sha256=self.source, url="original", final_url="resolved", receipt_sha256=self.put(b"a"),
                      temporal_decision=temporal, project_ids=["p"])]
        corpus = self.put({"editions": self.put(items)})
        pages = gzip.compress(json.dumps({"documents": [{"sha256": self.source, "pages": 2}]}).encode())
        (self.root / "census_routing_r360.json.gz").write_bytes(pages)
        release = dict(candidate_id="edition", cutoff=self.snapshot["cutoff"],
                       replay={"outputs": {"census_candidate_r364.json.gz": digest(self.board.read_bytes())}},
                       evidence=dict(routing=digest(pages), archive=corpus, formal=digest(self.formal.read_bytes())))
        data = json.dumps(release).encode()
        (self.root / "round_summary_r364.json").write_bytes(data)
        return patch.object(history, "RECEIPT_SHA256", digest(data))

    def migrate(self, db):
        return history.import_archive(db, self.board, self.formal, self.root)

    def test_reversible_multi_value_reopen_and_partial_dependencies(self):
        with self.signed_fixture(), Store(self.database) as store:
            for _ in range(2):
                with store.transaction():
                    db = store.connection
                    result = self.migrate(db)
                    self.assertEqual((result["entries"], result["present"], result["formal"]), (2, 1, 1))
                    self.assertEqual(history.bind_operands(db, "edition")["resolved"], 1)
        with Store(self.database) as store:
            db = store.connection
            self.assertEqual(history.restore_archive(db, "edition"), self.snapshot)
            self.assertEqual(db.execute("SELECT value,status FROM fact ORDER BY value").fetchall(),
                             [("1.00", "formal"), ("1.10", "candidate")])
            self.assertEqual(db.execute("SELECT status,eligible FROM graph_edge WHERE relation='DERIVED_FROM'")
                             .fetchall(), [("candidate", 0), ("candidate", 0)])
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_invalid_late_entry_rolls_back_even_if_caller_catches(self):
        self.snapshot["projects"][0]["cells"]["mass"]["entries"][1]["evidence"] = {"sha256": self.source, "page": 3}
        with self.signed_fixture(), Store(self.database) as store, store.transaction():
            with self.assertRaises(ContractViolation):
                self.migrate(store.connection)
            for table in ("graph_node", "archive_batch", "fact"):
                self.assertEqual(store.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_formal_precision_and_version_are_exact(self):
        self.entry["value"] = "1.0"
        with self.signed_fixture(), Store(self.database) as store, store.transaction():
            with self.assertRaisesRegex(ContractViolation, "formal entry"):
                self.migrate(store.connection)

    def test_original_and_receipt_tampering_rejected(self):
        with self.signed_fixture(), Store(self.database) as store, store.transaction():
            (self.cas / self.source).write_bytes(b"changed")
            with self.assertRaisesRegex(ContractViolation, "object digest"):
                self.migrate(store.connection)
            self.formal.write_text("tampered ledger")
            with self.assertRaisesRegex(ContractViolation, "metadata digest"):
                self.migrate(store.connection)
