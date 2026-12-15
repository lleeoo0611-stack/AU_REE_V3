"""SQL feature extraction, disjoint evaluation and isolation from research values."""
from importlib.util import find_spec
import json
import unittest

from au_ree_v3.research_features import fit_shadow, overlap, rebuild_features, record_cover
from au_ree_v3.research_graph import anchor, document, fact, key, node
from au_ree_v3.store import Store


class FeatureTests(unittest.TestCase):
    def setUp(self):
        store = self.enterContext(Store(":memory:"))
        self.enterContext(store.transaction())
        self.db = store.connection
        sha = document(self.db, key("source register"), integrity="EXACT_SHA")
        self.registry = anchor(self.db, sha, locator="issuer register")

    def project(self, project, issuer, edition, *, family=None, ticker=None, series=None, labels=False):
        db = self.db
        node(db, project, "Project")
        if issuer:
            fact(db, project, "developer", issuer, anchor_id=self.registry)
        if ticker:
            fact(db, project, "listing", ticker, anchor_id=self.registry)
        sha = document(db, key(edition), integrity="EXACT_SHA", document_id=series, media_type="application/pdf")
        record_cover(db, sha, edition if family is None else family)
        proof = anchor(db, sha, page=1, locator="row 3", quote="Measured 12 Mt at 1,400 ppm")
        status = dict(origin="FORMAL_SELECTION", status="formal") if labels else {}
        fact(db, project, "ore_mass", "12", unit="Mt", anchor_id=proof, **status)
        if labels:
            fact(db, project, "treo_grade", "1,400", unit="ppm", anchor_id=proof, **status)

    def test_transitive_issuer_document_and_family_keys(self):
        self.project("a", "One Ltd", "first", ticker="ONE")
        self.project("b", "One Pty Limited", "second", family="Annual   Report")
        self.project("c", "Two Ltd", "third", family="annual report")
        self.project("d", "Three Ltd", "third", family="annual report", ticker="THR")
        self.project("e", "Four Ltd", "fourth", ticker="ASX: THR", series="revisions")
        self.project("f", "Five Ltd", "fifth", series="revisions")
        self.project("g", "Separate Ltd", "other")
        result = rebuild_features(self.db)
        self.assertEqual(result, rebuild_features(self.db))
        self.assertEqual(result["rows"], 7)
        self.assertEqual(overlap(self.db, result["set_id"]), [])
        splits = dict(self.db.execute("SELECT project_id,split FROM feature_row JOIN fact ON id=fact_id"))
        self.assertEqual(len({splits[k] for k in "abcdef"}), 1)
        self.assertNotEqual(splits["a"], splits["g"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM feature_set").fetchone(), (1,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM feature_row").fetchone(), (7,))
        # A fault in persisted assignments must be detectable independently of fitting.
        self.db.execute("UPDATE feature_row SET split=? WHERE fact_id IN "
                        "(SELECT id FROM fact WHERE project_id='a')", (splits["g"],))
        self.assertIn(("issuer", "issuer:one"), overlap(self.db, result["set_id"]))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            fit_shadow(self.db, result["set_id"])

    def test_unknown_issuers_and_empty_covers_not_independent_groups(self):
        self.project("a", "unknown", "first", ticker="否")
        self.project("b", "Issuer Ltd", "second", family="")
        self.project("c", None, "third", ticker="LSE: COBR")
        self.project("d", "Independent", "fourth", ticker="ABC")
        result = rebuild_features(self.db)
        self.assertEqual((result["train"], result["holdout"], result["quarantine"]), (1, 1, 2))
        self.assertEqual(dict(self.db.execute("SELECT reason,count(*) FROM feature_row "
                                              "WHERE split='quarantine' GROUP BY reason")),
                         {"issuer unknown": 1, "cover unknown": 1})
        with self.assertRaises(ValueError):
            fit_shadow(self.db, result["set_id"])
        self.project("e", "Extra", "fifth")
        revised = rebuild_features(self.db)
        self.assertNotEqual(result["set_id"], revised["set_id"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM feature_row WHERE set_id=?",
                                         (result["set_id"],)).fetchone(), (4,))

    @unittest.skipUnless(find_spec("sklearn"), "optional table-role-model training dependencies")
    def test_predictions_are_isolated_and_replayable(self):
        for i in range(6):
            self.project(f"p{i}", f"Corporation {i}", f"doc{i}", labels=True)
        self.project("x", "One", "untrusted")
        before = list(self.db.execute("SELECT id,status FROM fact ORDER BY id"))
        result = rebuild_features(self.db)
        trained = fit_shadow(self.db, result["set_id"])
        self.assertEqual(trained, fit_shadow(self.db, result["set_id"]))
        self.assertGreater(trained["direct_support"], 0)
        self.assertEqual(trained["direct_support"] + trained["labels"], 12)
        self.assertEqual(self.db.execute("""SELECT count(*) FROM shadow_prediction p
            JOIN feature_row r USING(set_id,fact_id) WHERE r.split='holdout'""").fetchone(), (trained["predictions"],))
        self.assertEqual(before, list(self.db.execute("SELECT id,status FROM fact ORDER BY id")))
        self.assertEqual(result, rebuild_features(self.db))
        self.assertEqual(list(self.db.execute("PRAGMA foreign_key_check")), [])
        self.assertIn("scikit-learn", json.loads(self.db.execute("SELECT libraries FROM feature_model").fetchone()[0]))

    def test_shadow_review_is_missing_label_safe(self):
        from au_ree_v3.research_features import evaluate, review_metrics
        self.project("new", "Unknown company", "fresh")
        self.project("other", "Other company", "other")
        report = evaluate(self.db)
        self.assertEqual(report["trusted"], 0)
        self.assertEqual(report["tasks"]["role"]["status"], "BLOCKED")
        self.assertIsNone(review_metrics([])["coverage"])
        scores = review_metrics([("ore","ore"), ("grade", None), ("grade","ore")])
        self.assertEqual(scores["abstain"], 1)
        self.assertEqual(scores["false_positive"], 1)
        self.assertEqual(scores["precision"], .5)
        self.assertAlmostEqual(scores["recall"], 1/3, places=5)
        self.assertEqual(scores["f1"], .4)

    def test_shared_statement_ties_document_editions(self):
        self.project("a", "Alpha", "first")
        self.project("b", "Beta", "revision")
        self.project("c", "Gamma", "independent")
        node(self.db,"same-statement","ResourceStatement")
        self.db.execute("UPDATE fact SET statement_id='same-statement' WHERE project_id IN ('a','b')")
        result = rebuild_features(self.db)
        groups = dict(self.db.execute("SELECT project_id,split FROM feature_row JOIN fact ON id=fact_id"))
        self.assertEqual(groups["a"], groups["b"])
        self.assertNotEqual(groups["a"], groups["c"])
        self.db.execute("UPDATE feature_row SET split=? WHERE fact_id IN "
                        "(SELECT id FROM fact WHERE project_id='a')", (groups["c"],))
        self.assertIn(("statement", "same-statement"), overlap(self.db, result["set_id"]))

    def test_new_documents_cannot_move_frozen_groups_across_partitions(self):
        from au_ree_v3.research_features import pinned_folds
        rows = [dict(id=i, pid=i, sha=i, family=i) for i in ("a","b","c","new")]
        aliases = {"a":["first"],"b":["second"],"new":["second"],"c":["third"]}
        reference = {"a":(2,"train"),"b":(1,"holdout")}
        self.assertEqual(pinned_folds(rows,aliases,reference)["new"],(1,"holdout"))
        aliases["new"].append("first")
        joined = pinned_folds(rows,aliases,reference)
        self.assertEqual(set(joined), {"a","b","new"})
        self.assertEqual(set(joined.values()),{(None,"quarantine")})
