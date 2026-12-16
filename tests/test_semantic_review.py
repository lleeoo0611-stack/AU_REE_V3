"""Offline tests. No credentials, publisher files or network needed."""
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from au_ree_v3 import semantic_review as reader
from au_ree_v3.contracts.milestone import dated_claim, milestone
from au_ree_v3.study_admission import cover_publication
from au_ree_v3.sources import ContentStore


def reply(*rows):
    part = dict(type="output_text",text=json.dumps(dict(rows=rows)))
    message = dict(type="message",status="completed",role="assistant",content=[part])
    return json.dumps(dict(model=reader.MODEL,status="completed",output=[message])).encode()


class EvidenceReview(unittest.TestCase):
    def setUp(self):
        self.store = ContentStore(Path(self.enterContext(TemporaryDirectory())))
        self.evidence = [dict(text="A DFS on the Northern Coast project was completed in May 2024.",
                              project_id="internal",expected="private")]
        self.row = dict(id=0,stage="DFS",date="May 2024",role="completion")

    def test_grammar(self):
        samples = json.loads((Path(__file__).parent/"fixtures/semantic_events.json").read_text())
        for item in samples:
            with self.subTest(text=item["text"]):
                value = milestone(item["text"])
                self.assertEqual(list(value[:2]) if value else None,item["expected"])

    def test_claim_and_date_must_belong_together(self):
        for quote in ("Campaign for the DFS completed in May 2024.",
                      "The DFS may be completed in May 2024.",
                      "An MRE was completed in 2022-23.",
                      "The study supporting the Scoping Study was completed in 2020.",
                      "The DFS on the West Project drilling was completed in August 2024.",
                      "Drilling and the DFS were completed in July 2024.",
                      "The Programme for the Phase Two DFS was completed in 2024."):
            self.assertIsNone(milestone(quote),quote)
        self.assertEqual(milestone("2021 — Scoping Study completed, followed by a PFS.")[:2],("Scoping","2021"))
        self.assertEqual(milestone("Mining operations commenced at Mt Weld in 2011")[:2],("Production","2011"))

    def test_event_and_notice_are_independent(self):
        text = "The DFS for the Delta Project was completed on 3 May 2024. Announced in July 2024."
        self.assertEqual(dated_claim(text),(text.split(".")[0],"3 May 2024"))
        prefix = "Delta Minerals " + "heading "*50
        notice = "ASX Announcement 15 July 2024"
        self.assertEqual(cover_publication(prefix+notice,"Delta Minerals")["quote"],notice)
        for cover in (prefix+"15 July 2024",prefix+"Refer to "+notice,prefix+notice+" "+notice):
            with self.assertRaises(ValueError):
                cover_publication(cover,"Delta Minerals")

    def test_receipt_binding_cache_and_privacy(self):
        evidence = self.evidence
        with patch.object(reader,"post",return_value=reply(self.row)) as api:
            plan = reader.review(evidence,self.store)
            with self.assertRaises(ValueError):
                reader.review(evidence,self.store,approve="0"*64)
            api.assert_not_called()
            result = reader.review(evidence,self.store,approve=plan["request"])
            self.assertEqual(result,reader.review(evidence,self.store,approve=plan["request"]))
            self.assertEqual(result,reader.review(evidence,self.store,receipt=result["receipt"]))
            api.assert_called_once()
            body = json.loads(api.call_args.args[0])
            self.assertFalse(body["store"])
            self.assertEqual(json.loads(body["input"]),[dict(id=0,text=evidence[0]["text"])])
            with self.assertRaises(ValueError):
                reader.review([dict(text="Other")],self.store,receipt=result["receipt"])
        item = result["rows"][0]
        self.assertTrue(item["corroborated"])
        self.assertFalse(item["admission_allowed"])

    def test_abstain_conflicts_and_untrusted_replies(self):
        for row in [dict(self.row,date="June 2025"),dict(self.row,stage="PFS"),
                    dict(self.row,role="release"),dict(self.row,stage="",date="")]:
            review = reader.compare(self.evidence[0]["text"],row)
            self.assertFalse(review["admission_allowed"])
            self.assertTrue(review["needs_review"])
            self.assertIsNone(review["candidate"])
        for rows in ([],[self.row,self.row],[dict(self.row,id=True)],[dict(self.row,id=2)],
                     [dict(self.row,stage="Project")],[dict(self.row,score=1)]):
            with self.assertRaises(ValueError):
                reader.decode(reply(*rows),["DFS"])
        for invalid in [[], [" "], ["a"*1501], ["DFS"]*65]:
            with self.assertRaises(ValueError):
                reader.request(invalid)

    def test_quantities_separate(self):
        item = [dict(text="Cut-off: 0.5% TREO")]
        plan = reader.review(item,self.store,focus="quantities")
        with patch.object(reader,"post",return_value=reply(dict(id=0,quantity="cutoff"))):
            result = reader.review(item,self.store,focus="quantities",approve=plan["request"])["rows"][0]
        self.assertFalse(result["admission_allowed"])
        self.assertEqual(result["advice"]["quantity"],"cutoff")
        self.assertNotIn("candidate",result)

    @unittest.skipUnless(find_spec("pymupdf"),"optional resource-tables")
    def test_multicolumn_discovery_without_page_hints(self):
        import pymupdf
        with pymupdf.open() as pdf:
            pdf.new_page()
            page = pdf.new_page()
            page.insert_textbox((40,50,255,120),"Resources to be converted to Ore Reserves.")
            page.insert_textbox((310,50,480,150),"Definitive Feasibility Study on the Northern Coast Project completed in August 2025.")
            content = pdf.tobytes()
        h = self.store.put(content)
        self.assertEqual(hashlib.sha256(content).hexdigest(),h)
        with self.assertRaises(ValueError):
            list(reader.passages(content,"0"*64))
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table document_version(sha256 text)")
        args = dict(offset=0,limit=8,focus="events")
        with self.assertRaises(ValueError):
            reader.scan(db,self.store.root,[h],**args)
        db.execute("insert into document_version values (?)",(h,))
        with patch.object(reader,"post",side_effect=AssertionError):
            output = reader.scan(db,self.store.root,[h,h],**args)
        self.assertEqual(output["eligible"],1)
        item, = output["evidence"]
        self.assertEqual(item["page"],2)
        self.assertEqual(item["local"][:2],("DFS","August 2025"))
        self.assertNotIn("converted",item["text"])
