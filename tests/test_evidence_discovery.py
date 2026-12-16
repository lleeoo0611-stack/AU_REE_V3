"""Evidence discovery is independent of preselected pages or milestone bindings."""
from importlib.util import find_spec
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from au_ree_v3 import candidate_search as indexer, evidence_discovery as discovery, study_admission
from au_ree_v3.contracts.milestone import calendar, milestone


def block(text):
    return [[20, 20, 270, 50], text, [1]]


class EventEvidence(unittest.TestCase):
    def test_study_subject_versus_activity(self):
        for text in ("DFS completed in August 2025.", "The DFS was completed in August 2025.",
                     "Definitive Feasibility Study on the Browns Range HRE Project completed in August 2025.",
                     "The DFS, completed in August 2025, confirmed the project.",
                     "A definitive feasibility study for the Willow Creek Deposit was completed in August 2025."):
            with self.subTest(text=text):
                self.assertEqual(milestone(text), ("DFS", "August 2025", "COMPLETED"))
        self.assertEqual(milestone("The DFS, completed in September 2025, confirmed the project.")[1],
                         "September 2025")
        for text in ("The DFS is expected to be completed in August 2025.",
                     "Drilling for the DFS was completed in August 2025.",
                     "The DFS review commenced in August 2025.",
                     "The DFS was announced in September 2025.",
                     "The project completed drilling in August 2025.",
                     "A review of the DFS was completed in August 2025.",
                     "Drilling to support the DFS completed in May 2024.",
                     "MRE completed in the Micromine 2025 software.",
                     "DFS completed in August 2025 and DFS completed in March 2026.",
                     "DFS on the project is scheduled to be completed in August 2025.",
                     "The DFS on the HRE Resources to be converted to Ore Project completed in August 2025.",
                     "The pilot plant commenced production in May 2025."):
            with self.subTest(text=text):
                self.assertIsNone(milestone(text))

    def test_precision_and_attainment(self):
        self.assertEqual(calendar("early 2023"), "2023")
        self.assertEqual(calendar("May 2024"), "2024-05")
        self.assertIsNone(calendar("29 February 2025"))
        self.assertEqual(milestone("2024 — Scoping Study completed"), ("Scoping", "2024", "COMPLETED"))
        self.assertEqual(milestone("Construction at Juniper commenced in May 2025.")[0], "Construction")
        self.assertEqual(milestone("Completed a Mineral Resource Estimate in 2024.")[0], "MRE")

    def test_publication_excludes_numbered_footnotes_and_possessive_citations(self):
        doc = dict(url=None,day=None)
        for citation in ("1 ASX announcement 6 May 2020",
                         "Other terms. 3 ASX Release: 6 May 2020",
                         "Scope (refer XYS’s ASX announcement: 6 May 2020)."):
            footer = [[20,650,400,680],citation,[1]]
            result = discovery.cover_date(doc,[block("8 May 2024"),footer])
            self.assertEqual(result[0],"2024-05-08",citation)
        cover = [block("ASX Media Release 8 May 2024"),block("Reporting period ended 31 March 2024")]
        self.assertEqual(discovery.cover_date(doc,cover)[0],"2024-05-08")

    def test_publication_contradiction_cannot_fall_back_to_url(self):
        doc = dict(url="https://announcements.asx.com.au/asxpdf/20240506/pdf/edition.pdf",day=None)
        self.assertIsNone(discovery.cover_date(doc,[block("ASX Release 7 May 2024")]))
        self.assertEqual(discovery.cover_date(doc,[block("See ASX Release 7 May 2023")])[0],"2024-05-06")

    def test_precedence_requires_cited_edition(self):
        title = "Definitive Feasibility Study for the Cedar Lake Project results"
        primary = [[block("Elm Minerals Limited"), block(title)]]
        annual = [[block("Elm Minerals Limited Annual Report")],
                  [block("See announcement 23rd July 2025 " + title)]]
        identity = dict(match=discovery.pattern("Cedar Lake"), issuer=["Elm Minerals Limited"])
        def decide(p, a, day="2025-07-23"):
            return discovery.cited_stage(p, a, identity, "DFS", day)
        self.assertEqual(decide(primary, annual)["page"], 2)
        self.assertIsNone(decide(primary, annual, "2024-07-23"))
        competing = annual+[[block("See announcement 26 July 2025 "+title)]]
        self.assertIsNone(decide(primary, competing))
        self.assertIsNone(decide(primary, [annual[0],*reversed(competing[1:])]))
        self.assertIsNone(decide(primary, primary))
        self.assertIsNone(decide(annual, primary))
        self.assertIsNone(decide(primary, [annual[0], [block("See correction 23 July 2025 " + title)]]))
        self.assertIsNone(decide(primary, [annual[0], [block("See announcement 23 July 2025 Cedar Lake DFS")]]))
        self.assertIsNone(decide(primary, [[block("Other Minerals Limited Annual Report")], annual[1]]))
        self.assertIsNone(decide(primary, [[block("Elm Minerals Limited amended annual report")], annual[1]]))

    def test_parallel_row_labels_are_not_prose_columns(self):
        raw="Indicated\n50 60\nInferred\n30 40"
        words={i:[(x,y,x+60,y+10)] for i,(x,y) in enumerate(((5,0),(130,0),(5,11),(130,11)))}
        box=[5,0,190,21]
        self.assertEqual(indexer.split_columns(box,raw,words),[(box,raw)])

    def test_local_statement_cannot_cross_table_boundary(self):
        blocks = list(map(block, ["Table 1 Mineral Resource as at 3 May 2023 TREO ≥ 500 ppm",
                                  "West Classification", "Inferred 6.3", "Table 2 Mineral Reserve",
                                  "East Classification", "Notes: cut-off grade of 100 ppm MREO"]))
        rows = list(discovery.table_clues(blocks, "West"))
        self.assertEqual(rows[0][3]["effective_date"][0], "2023-05-03")
        self.assertEqual(rows[0][3]["cutoff"][0]["analyte"], "TREO")
        self.assertNotIn("100 ppm", rows[0][2])
        self.assertFalse(list(discovery.table_clues(blocks, "East")))
        self.assertEqual(indexer.layout_text("Pr₆O₁₁ ﬁne-grained"), "Pr6O11 fine-grained")

    @unittest.skipUnless(find_spec("pymupdf"), "requires the native layout reader")
    def test_unseeded_project_fts_reopen_and_independent_recheck(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as tmp, pymupdf.open() as doc, sqlite3.connect(":memory:") as db:
            page = doc.new_page()
            for pos, text in [((10, 30), "Elm Minerals Limited"), ((10, 55), "3 May 2025"),
                              ((300, 90), "Cedar Lake Project DFS was completed"),
                              ((10, 100), "Resources to be converted to Ore"), ((300, 105), "in March 2025.")]:
                page.insert_text(pos, text)
            content = doc.tobytes()
            h = hashlib.sha256(content).hexdigest()
            home = Path(tmp)
            (home/"objects").mkdir()
            (home/"objects"/h).write_bytes(content)
            db.executescript("""
              CREATE TABLE document_version(sha256, url, published_at, pages, media_type,document_id,title);
              CREATE TABLE document_provenance(sha256,project_id,receipt_id,temporal_status);
              CREATE TABLE graph_node(id,name,kind);
              CREATE TABLE node_alias(id,label,kind);
              CREATE TABLE fact(project_id,value,quantity,id);
              INSERT INTO graph_node VALUES ('p','Cedar Lake Project','Project');
              INSERT INTO fact VALUES ('p','Elm Minerals Limited','developer',1);
            """)
            url = "https://announcements.asx.com.au/asxpdf/20250503/pdf/study.pdf"
            db.execute("INSERT INTO document_version VALUES(?,?,NULL,1,'application/pdf','d','report')", (h, url))
            db.execute("INSERT INTO document_provenance VALUES(?,'p','r','ELIGIBLE')", (h,))
            cache = home/"idx"
            self.assertEqual(indexer.build_layout_index(db, home, cache)["parsed"], 1)
            self.assertEqual(indexer.build_layout_index(db, home, cache)["parsed"], 0)
            with patch("au_ree_v3.study_admission.pinned", side_effect=AssertionError("No locator")):
                rows, ids, docs = discovery.event_candidates(db, cache)
            positive, = [r for r in rows if not r["reason"]]
            self.assertEqual(positive["completion"], "2025-03")
            self.assertNotIn("converted", positive["quote"])
            def recheck(item):
                return study_admission.read_binding(item, ids["p"], docs[h], content, "k",
                       dict(project_ids=["p"], requested_url=url, final_url=url), "r")
            self.assertEqual(recheck(positive)[2][0], "DFS")
            with self.assertRaises(ValueError):
                recheck(dict(positive, completion="2025-04"))
            db.execute("DELETE FROM document_version")
            self.assertEqual(indexer.build_layout_index(db, home, cache)["pages"], 0)
