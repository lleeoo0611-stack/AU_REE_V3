"""Do not grant research credit for finding a document, or a column on another row."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
import unittest

from au_ree_v3.evidence_discovery import research_intent
from tools.verify_evidence_retrieval import evaluate, matches, project_groups, score_retrieval, summarize

FIXTURES = Path(__file__).parent/"fixtures"


class RetrievalProtocol(unittest.TestCase):
    def test_frozen_capacity_is_per_distinct_query(self):
        labels = json.loads((FIXTURES/"geometry_general_v1.json").read_bytes())["expected"]
        result = evaluate(labels,{})
        self.assertEqual(result["n"],25)
        self.assertEqual(result["group_sizes"],[7,6,6,2,2,2])
        self.assertEqual(result["capacities"],{1:6,3:15,5:21,10:25})
        duplicate = next(iter(labels.values()))
        with self.assertRaises(ValueError):
            evaluate(dict(labels,extra=duplicate),{})

    def test_physical_intent_before_any_reference_is_available(self):
        raw=(FIXTURES/"issuer_questions_v1.json").read_bytes()
        self.assertEqual(sha256(raw).hexdigest(),"326defbb2153f5b4c6e6986f204734debf5a4b75516c51a2125b2cdb656c09c9")
        identity=dict(name="Cedar Lake — North scope")
        questions=[q.format(scope=identity["name"]) for q in json.loads(raw)["questions"]]
        self.assertEqual([research_intent(q,identity) for q in questions],
                         ["ore_mt","grade","contained_treo_kt","nd2o3_ppm","pr6o11_ppm","dy2o3_ppm",
                          "tb4o7_ppm","study_maturity_ord"])
        for other in ("concentrate","reserves","South","NdPr"):
            with self.assertRaises(ValueError):
                research_intent(questions[3].replace({"concentrate":"whole ore","reserves":"mineral resource",
                                                     "South":"North","NdPr":"Nd2O3"}[other],other),identity)

    def test_document_family_and_issuer_are_indivisible(self):
        db=self.enterContext(closing(sqlite3.connect(":memory:")))
        db.executescript("""
            CREATE TABLE fact(project_id,quantity,value);
            CREATE TABLE graph_node(id,kind);
            CREATE TABLE document_version(sha256,media_type,document_id);
            CREATE TABLE document_provenance(sha256,project_id);
            CREATE TABLE edition_relation(project_id,report,original);
            CREATE TABLE report_family(sha256,family);
            CREATE TABLE page_map(id,sha,page);
            CREATE TABLE passages(body);
            INSERT INTO fact VALUES('a','developer','Oak Limited'),('b','developer','Oak Ltd');
            INSERT INTO report_family VALUES('b','family'),('c','family');
            INSERT INTO edition_relation VALUES('d','d','c');
            INSERT INTO document_provenance VALUES('e','d');
        """)
        for pid in "abcdef":
            db.execute("INSERT INTO graph_node VALUES(?,'Project')",(pid,))
            db.execute("INSERT INTO document_version VALUES(?,'application/pdf',NULL)",(pid,))
            db.execute("INSERT INTO document_provenance VALUES(?,?)",(pid,pid))
        groups=project_groups(db,db)
        self.assertEqual(len(set(groups[k] for k in "abcde")),1)
        self.assertNotEqual(groups["a"][1],groups["f"][1])

    def test_value_alone_or_in_another_edition_never_counts(self):
        ref=dict(sha="a",page=1,role="grade",quote="Total 10 125",value="125",unit="ppm",observation="id",
                 row_box=[20,40,100,55],locator="PDF page 1, top-left points [80, 40, 100, 55]")
        self.assertFalse(matches(dict(ref,quote="East 10 125"),ref))
        self.assertEqual(matches(dict(ref,unit="%"),ref),("row",))
        self.assertNotIn("evidence",matches(dict(ref,quote="10 125"),ref))
        pool=dict(documents=["a"],pages=[("a",1)],cells=[dict(ref,sha="x"),ref])
        key=("p","grade")
        rows=score_retrieval({key:{"ordered":pool}},{"p":("held_out","set")},{key:ref},{})
        result=summarize(rows)["held_out/ordered"]
        self.assertEqual(result["hits"][1]["page"],1)
        self.assertEqual(result["hits"][1]["cell"],0)
        self.assertEqual(result["hits"][5]["evidence"],1)
        self.assertEqual(result["hits"][5]["retained_reference"],0)
        self.assertEqual(result["selection_changed"],1)
        self.assertEqual(result["new_admissions"],0)
