"""Run counterexamples through PDF indexing, capture checks, and D1 selection."""
from contextlib import closing
from importlib.util import find_spec
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from au_ree_v3 import candidate_search, evidence_discovery, study_admission
from au_ree_v3.sources import CAPTURE_SCHEMA, ContentStore

TITLE = "Cedar Lake Rare Earths Project DFS results and detailed schedule"
EARLY = "The Cedar Lake Project DFS was completed in February 2025."
LATE = "The Cedar Lake Project DFS was completed in March 2025."


@unittest.skipUnless(find_spec("pymupdf"), "native layout support required")
class SelectionFlow(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assets = ContentStore(self.root)
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.executescript("""
            CREATE TABLE document_version(sha256,url,published_at,pages,media_type);
            CREATE TABLE document_provenance(sha256,project_id,receipt_id,temporal_status);
            CREATE TABLE graph_node(id,name,kind);
            CREATE TABLE node_alias(id,label,kind);
            CREATE TABLE fact(project_id,value,quantity,id);
            INSERT INTO graph_node VALUES ('p','Cedar Lake Project','Project');
            INSERT INTO fact VALUES ('p','Elm Minerals Limited','developer',1);
        """)

    def add(self, claim, title=TITLE, citation="", issuer="Elm Minerals Limited", date="3 April 2025", published=None):
        import pymupdf
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=950)
            lines = (issuer, "ASX Release " + date if date else "", title, claim, citation)
            for i,text in enumerate(lines):
                if text:
                    page.insert_text((25, 35+i*85), text, fontsize=10)
            raw = pdf.tobytes()
        h = self.assets.put(raw)
        url = f"https://wcsecure.weblink.com.au/{h}.pdf"
        if published:
            url = "https://announcements.asx.com.au/asxpdf/"+published.replace("-","")+"/pdf/test.pdf"
        clock = "2025-12-01T12:00:00+00:00"
        capture = dict(schema=CAPTURE_SCHEMA, project_ids=["p"], status="PUBLIC_CAPTURED",
                       http_status=200, method="ANONYMOUS_HTTPS_GET", kind="pdf", bytes=len(raw),
                       sha256=h, requested_url=url, final_url=url, acquired_at=clock,
                       acquired_at_utc=clock, response_mime="application/pdf")
        r = self.assets.put(json.dumps(capture).encode())
        self.db.execute("INSERT INTO document_version VALUES(?,?,?,1,'application/pdf')",(h,url,published))
        self.db.execute("INSERT INTO document_provenance VALUES(?,'p',?,'ELIGIBLE')",(h,r))
        return h

    def check(self, expected, *, precedence=False):
        path = self.root/"idx"
        candidate_search.build_layout_index(self.db,self.root,path)
        rows,ids,docs = evidence_discovery.event_candidates(self.db,path)
        for order in (rows, rows[::-1]):
            selected, cases = study_admission._events([],{"p":"Cedar Lake Project"},self.assets,
                            "2026-12-15","a"*64,(order,ids,docs))
            qualified = [c for c in cases if c["detail"].get("oid")]
            self.assertGreaterEqual(len(qualified),2,[(c["page"],c["outcome"])for c in cases])
            self.assertEqual([e.source.sha256 for e in selected], [expected] if expected else [])
            if not expected:
                self.assertEqual({c["outcome"] for c in qualified},{"date conflict"})
            if precedence:
                chosen, = [c for c in qualified if c["outcome"]=="selected"]
                self.assertEqual(chosen["detail"]["precedence"][0]["secondary_token"],"March 2025")

    def test_keywords_cannot_select_competing_originals(self):
        for word in ("enhanced","updated","revised"):
            with self.subTest(word=word):
                self.db.execute("DELETE FROM document_version")
                self.db.execute("DELETE FROM document_provenance")
                self.add(EARLY)
                self.add(LATE[:-1] + f" with {word} equipment.")
                self.check(None)

    def test_annual_with_later_word_cannot_override_source(self):
        primary = self.add(EARLY)
        self.add(LATE[:-1]+" with updated equipment.", "Annual Report",
                 "See announcement 3 April 2025 "+TITLE, date="1 June 2025")
        self.check(primary,precedence=True)

    def test_correction_needs_review(self):
        self.add(EARLY)
        self.add(LATE.replace("DFS","revised DFS"),"Formal correction to "+TITLE)
        self.check(None)

    def test_only_an_identified_annual_restatement_can_yield(self):
        primary = self.add(EARLY)
        self.add(LATE, "Annual Report", "See announcement 3 April 2025 "+TITLE,date="1 June 2025")
        self.check(primary,precedence=True)
        self.add(LATE, "Annual Report", "See announcement 2 April 2025 "+TITLE,date="1 June 2025")
        self.check(None)

    def test_different_scope_is_not_the_same_study(self):
        self.add(EARLY)
        self.add(LATE, "Annual Report", "See announcement 3 April 2025 "+TITLE.replace("Cedar Lake","Elm Ridge"))
        self.check(None)

    def test_compatible_year_does_not_bridge_two_months(self):
        self.add(EARLY.replace("February ",""))
        month = self.add(EARLY)
        self.check(month)
        self.add(LATE)
        self.check(None)

    def test_revised_word_does_not_prove_a_new_edition(self):
        self.add(EARLY)
        self.add(LATE.replace("DFS","updated DFS"))
        self.check(None)

    def test_independent_history_is_required_for_two_discrete_studies(self):
        first = "A Scoping Study was completed in February 2025 (ASX release: 3 February 2025)."
        later = "An enhanced Scoping Study was completed in March 2025 (ASX release: 5 March 2025)."
        self.add("Cedar Lake Project. "+first)
        chosen = self.add("Cedar Lake Project. "+later)
        self.check(None)
        def history(day):
            self.add("The enhanced Scoping Study builds upon recommendations from the February 2025 Scoping Study1.",
                     "Completion of an enhanced Scoping Study for the Cedar Lake Project",
                     f"1 ASX Announcement {day} February 2025: Scoping Study for Cedar Lake Project",
                     date="5 March 2025", published="2025-03-05")
        history(4)
        self.check(None)
        history(3)
        self.check(chosen)

    def test_correction_and_competing_primary_stay_blocked_even_with_annual_reference(self):
        self.add(EARLY)
        self.add(LATE,"Annual Report","See announcement 3 April 2025 "+TITLE,date="1 June 2025")
        self.add(LATE,"Reissued "+TITLE)
        self.check(None)
