"""The live command path must work in an interpreter with the archived pipeline disabled."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3 import indicators
from au_ree_v3.cli import main
from au_ree_v3.contracts import ContractViolation
from au_ree_v3.research_graph import fact, node
from au_ree_v3.research_runtime import fingerprint, rebuild
from au_ree_v3.sources import ContentStore
from au_ree_v3.store import Store


class NativeStudy(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "study.sqlite"

    def call(self, op, *args):
        with redirect_stdout(StringIO()) as buf:
            self.assertEqual(main(["research",op,"--database",str(self.path),*args]), 0)
        return json.loads(buf.getvalue())

    def test_isolation(self):
        self.call("init")
        self.call("project", "p", "North Deposit")
        cas = ContentStore(self.root)
        digest = cas.put(b"site,dissolved_Si (mg/L)\nNorth Deposit,7.50\n")
        self.call("ingest","--cas",str(self.root),"--sha256",digest,"--project-id","p",
                  "--cutoff","2026-12-15","--dataset","csv")
        code = """
import sys
sys.path.insert(0,'tools')
from verify_sqlite_study import protected, ExcludeLegacy
sys.meta_path.insert(0,ExcludeLegacy())
sys.addaudithook(protected)
from au_ree_v3.cli import main
main(['research','build','--database',sys.argv[1]])
main(['research','site','--database',sys.argv[1],'--out',sys.argv[2]])
"""
        subprocess.run([sys.executable,"-B","-c",code,str(self.path),str(self.root/"site")],
                       check=True,stdout=subprocess.PIPE)
        with Store(self.path) as s:
            c=s.connection
            self.assertEqual(c.execute("SELECT value,unit,status FROM fact WHERE quantity='dissolved_Si'").fetchone(),
                             ("7.50","mg/L","candidate"))
            self.assertEqual(c.execute("SELECT count(*) FROM decision_lineage").fetchone(),(0,))
            before=fingerprint(c)
            with self.assertRaises(ContractViolation), s.transaction():
                fact(c,"p","heating","100",id="one")
                fact(c,"p","heating","200",id="one")
            self.assertEqual(fingerprint(c),before)

    def test_tasks_and_recovery(self):
        with Store(self.path) as s, s.transaction():
            node(s.connection,"p","Project")
        with Store(self.path) as s:
            c=s.connection
            rebuild(s)
            first=list(indicators.ready(c,"read","1"))
            self.assertEqual(len(first),12)
            row=next(i for i in first if i[2]=="contained_treo")
            with s.transaction():
                self.assertTrue(indicators.attempt(c,row[0],row[5],"read","1",22,"no inputs"))
                self.assertFalse(indicators.attempt(c,row[0],row[5],"read","1",22,"no inputs"))
                stmt=node(c,"study","ResourceStatement")
                second=node(c,"revision","ResourceStatement")
                fact(c,"p","ore_mass","4.1",statement_id=stmt,unit="Mt")
                fact(c,"p","treo_grade","1.3",statement_id=second,unit="%")
            self.assertEqual(len(list(indicators.ready(c,"read","1"))),11)
            self.assertEqual(len(list(indicators.ready(c,"read","2"))),12)
            rebuild(s)
            self.assertEqual(len(list(indicators.ready(c,"read","1"))),12)
            self.assertEqual(len(self.call("query","missing",row[0])),1)
            with self.assertRaises(ValueError),s.transaction():
                indicators.attempt(c,row[0],row[5],"read","1",1,"stale")
            before=fingerprint(c)
            rebuild(s)
            self.assertEqual(before,fingerprint(c))

    def test_upgrade_rollback(self):
        from au_ree_v3.store import APPLICATION_ID
        from unittest.mock import patch
        # Simulate the last released migration boundary. Deliberately add
        # an incompatible existing table after v3 and check DDL rollback.
        with patch("au_ree_v3.store.SCHEMA_VERSION",3),Store(self.path) as previous:
            c=previous.connection
            self.assertEqual(c.execute("PRAGMA application_id").fetchone()[0],APPLICATION_ID)
            c.execute("CREATE TABLE evidence_anchor(wrong TEXT)")
        with self.assertRaises(ContractViolation):
            Store(self.path)
        db=sqlite3.connect(self.path)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],3)
        self.assertFalse(db.execute("SELECT 1 FROM sqlite_schema WHERE name='graph_node'").fetchall())
        db.execute("DROP TABLE evidence_anchor")
        db.close()
        with Store(self.path) as upgraded:
            self.assertEqual(upgraded.connection.execute("PRAGMA user_version").fetchone()[0],6)

    def test_sqlite_receipt_rejects_drift(self):
        from au_ree_v3.contracts.round_summary import validate_round_summary, round_summary_violations
        path = Path("docs/research/round_summary_r365.json")
        data = json.loads(path.read_bytes())
        self.assertEqual(round_summary_violations({}, {str(path):path.read_bytes()}), {})
        for group,field,value in (("study","foreign_key_check",1),("replay","guard",False),
                                  ("replay","runs",[]),("graph","queries",{})):
            bad = {**data,group:{**data[group],field:value}}
            self.assertTrue(validate_round_summary(bad))
        data["replay"]["fingerprint"]["tables"]["fact"]["rows"] += 1
        self.assertTrue(validate_round_summary(data))
        self.assertTrue(round_summary_violations({},{"docs/research/round_summary_r364.json":path.read_bytes()}))

class MeasurementMigration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.reference = self.root / "old.db"

    def test_v4_collision_rolls_back_all_ddl(self):
        from unittest.mock import patch
        with patch("au_ree_v3.store.SCHEMA_VERSION",4), Store(self.reference) as store:
            store.connection.execute("CREATE TABLE reference_work(unexpected TEXT)")
        with self.assertRaisesRegex(ContractViolation,"schema collision"):
            Store(self.reference)
        from contextlib import closing
        with closing(sqlite3.connect(self.reference)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(4,))
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='fact_semantic'").fetchone())
            db.execute("DROP TABLE reference_work")
        with Store(self.reference) as store:
            self.assertEqual(store.connection.execute("PRAGMA user_version").fetchone(),(6,))

    def test_reference_mismatch_and_distinct_membership(self):
        from au_ree_v3.research_coverage import report
        with Store(self.reference) as store:
            with store.transaction():
                node(store.connection,"p","Project")
                fact(store.connection,"p","research_material","ore",id="stable")
            rebuild(store)
            digest = fingerprint(store.connection)["sha256"]
        with Store(":memory:") as store:
            db = store.connection
            with store.transaction():
                node(db,"p","Project")
                node(db,"q","Project")
            before = fingerprint(db)
            for checksum in ("0"*64,digest):
                with self.assertRaises(ContractViolation):
                    rebuild(store,reference=self.reference,reference_sha256=checksum)
                self.assertEqual(before,fingerprint(db))
            with store.transaction():
                fact(db,"p","research_material","ore",id="stable")
            rebuild(store,reference=self.reference,reference_sha256=digest)
            fixed = report(db,cohort="fixed")
            self.assertEqual(fixed["population"],["p"])
            self.assertEqual(sum(fixed["tasks"].values()),12)
            self.assertEqual(report(db,cohort="additional")["population"],["q"])
            self.assertTrue(all(m["rate"] is None for m in
                                report(db,dimension="carrier",label="unobserved")["metrics"]))
            with self.assertRaises(ValueError):
                report(db,dimension="carrier")
            before = fingerprint(db)
            rebuild(store,reference=self.reference,reference_sha256=digest)
            self.assertEqual(before,fingerprint(db))
