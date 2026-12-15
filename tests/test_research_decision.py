"""Check the SQLite replay path against independent, manually specified JORC observations."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.contracts import ContractViolation
from au_ree_v3.research_decision import rebuild_decisions
from au_ree_v3.research_graph import fact, node
from au_ree_v3.resource_policy import RELEASE_PIN, RESOURCE_POLICY_V4_SHA256
from au_ree_v3.store import Store

from test_fresh_decision import PROJECT_IDS, _seed, _source


class DecisionProjection(unittest.TestCase):
    def setUp(self):
        self.sources = {pid: _source(pid) for pid in PROJECT_IDS[:2]}
        self.proofs = [proof.evidence_id for _, _, proof in self.sources.values()]

    def prepare(self, store, **kwargs):
        release = _seed(store, self.sources, **kwargs)
        approved = replace(release, release_id="pinned",
                           result_fingerprints={RELEASE_PIN: RESOURCE_POLICY_V4_SHA256})
        with store.transaction():
            store.add(approved)
            for acceptance in store.accepted_for_release(release.release_id):
                store.add(replace(acceptance, acceptance_id=acceptance.acceptance_id+"-new",
                                  release_id=approved.release_id))
        return approved.release_id

    def test_live_admission_reopens_without_archive_or_web(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.sqlite"
            with Store(path, trusted_temporal_evidence_ids=self.proofs) as store:
                release_id = self.prepare(store)
                db = store.connection
                with store.transaction():
                    result = rebuild_decisions(db, store=store, release_id=release_id)
                self.assertEqual(result["criteria"], {"R1": 2, "S1": 2})
                self.assertEqual((result["rankings"], result["sensitivities"]), (18, 24))
                ranks = db.execute("SELECT * FROM ranking_result ORDER BY 1,2,3,4").fetchall()
                self.assertEqual({rank for _,_,_,pid,_,rank in ranks if pid == PROJECT_IDS[0]}, {1})
                self.assertEqual(db.execute("SELECT count(*) FROM decision_snapshot").fetchone(), (0,))
            with Store(path, trusted_temporal_evidence_ids=self.proofs) as reopened:
                db = reopened.connection
                with reopened.transaction():
                    self.assertEqual(rebuild_decisions(db, store=reopened, release_id=release_id), result)
                self.assertEqual(ranks, db.execute("SELECT * FROM ranking_result ORDER BY 1,2,3,4").fetchall())
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertTrue(db.execute("""SELECT 1 FROM decision_lineage l
                    JOIN fact f ON f.id=l.fact_id JOIN evidence_anchor a ON a.id=f.anchor_id
                    WHERE a.page=2 AND l.code='R1'""").fetchone())

    def test_conflicting_context_cannot_be_ranked(self):
        with Store(":memory:", trusted_temporal_evidence_ids=self.proofs) as store:
            release = self.prepare(store, different_cutoff=True)
            with store.transaction():
                result = rebuild_decisions(store.connection, store=store, release_id=release)
            self.assertEqual(result["criteria"], {"R1": 2, "S1": 1})
            self.assertEqual(result["rankings"], 0)
            self.assertTrue(store.connection.execute(
                "SELECT reason FROM decision_matrix WHERE code='S1' AND state='UNKNOWN'").fetchone())

    def test_unpinned_and_graph_only_inputs_do_not_enter_decision(self):
        with Store(":memory:", trusted_temporal_evidence_ids=self.proofs) as store:
            release = _seed(store, self.sources)
            db = store.connection
            with self.assertRaises(ContractViolation), store.transaction():
                rebuild_decisions(db, store=store, release_id=release.release_id)
            with store.transaction():
                project = node(db, "p", "Project")
                fact(db, project, "contained_treo_kt", "123", status="verified")
                self.assertEqual(rebuild_decisions(db)["comparable"], 0)
