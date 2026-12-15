"""Observation intake integration, independent of archived research projections."""
from decimal import Decimal
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from au_ree_v3.document_intake import ingest_document, linked_pdf_proof
from au_ree_v3.documents import DocumentCache, OCRPage, PDFDocument
from au_ree_v3.knowledge import index_facts, query
from au_ree_v3.research_features import rebuild_features
from au_ree_v3.research_graph import anchor, document, fact, node
from au_ree_v3.sources import ContentStore, IntegrityError
from au_ree_v3.store import Store


CUTOFF = "2026-12-15"


class DocumentIntakeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.cas = ContentStore(root)
        self.store = self.enterContext(Store(":memory:"))
        self.db = self.store.connection
        with self.store.transaction():
            node(self.db, "p", "Project", "West Deposit")
            node(self.db, "q", "Project", "East Deposit")

    def ingest(self, sha, cutoff=CUTOFF, **options):
        with self.store.transaction():
            return ingest_document(self.db, self.cas.root, sha, "p", cutoff=cutoff, **options)

    def read_pdf(self, *pages, selected=None, ocr=()):
        # Poppler is exercised on real bytes in the separate external controls.
        sha = self.cas.put(b"%PDF-" + repr(pages).encode())
        doc = PDFDocument(sha, pages, "synthetic fixture", ocr)
        with patch.object(DocumentCache, "pdf", return_value=doc):
            return self.ingest(sha, pages=selected)

    def test_same_evidence_after_reader_upgrade_does_not_wake_jobs(self):
        from au_ree_v3 import indicators, fact_semantics

        def jobs():
            with self.store.transaction():
                fact_semantics.refresh(self.db)
                indicators.refresh(self.db)
            return list(self.db.execute("SELECT id,fingerprint FROM research_task ORDER BY id"))

        sha = self.cas.put(b"Project,Porosity (%)\nWest Deposit,12.3\n")
        original = self.ingest(sha,dataset="csv",published_at="2026-12-16")
        before = jobs()
        self.assertTrue(before)
        with patch("au_ree_v3.document_intake._parser_key",return_value="a"*64):
            reread = self.ingest(sha,dataset="csv",published_at="2026-12-16")
        self.assertNotEqual(original["read_id"],reread["read_id"])
        self.assertEqual(before,jobs())
        self.db.execute("""UPDATE document_provenance SET metadata=json_set(metadata,'$.panel_request',?)
                           WHERE receipt_id=?""", ("different-parser",reread["read_id"]))
        self.assertEqual(before,jobs())
        self.db.execute("""UPDATE document_provenance SET metadata=json_set(metadata,'$.evidence',?)
                           WHERE receipt_id=?""", ("different-evidence",reread["read_id"]))
        self.assertNotEqual(before,jobs())
        before = jobs()
        self.ingest(sha,dataset="csv",published_at="2026-12-16",cutoff="2026-12-18")
        self.assertNotEqual(before,jobs())

    def test_arbitrary_new_quantity_anchor_duplicate_and_changed_cutoff(self):
        sha = self.cas.put(b"Project,Magnetic susceptibility (SI),unknown\nWest Deposit,1.230,\n")
        first = self.ingest(sha, dataset="csv", published_at="2026-12-16")
        self.assertEqual(first, self.ingest(sha, dataset="csv", published_at="2026-12-16"))
        later = self.ingest(sha, dataset="csv", cutoff="2026-12-17", published_at="2026-12-16")
        self.assertNotEqual(first["read_id"], later["read_id"])
        self.assertEqual(first["fact_sha256"], later["fact_sha256"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM fact").fetchone(), (2,))
        self.assertEqual(self.db.execute(
            "SELECT value,unit,numeric_value,quote,locator,status FROM observation_evidence "
            "WHERE quantity='Magnetic susceptibility'").fetchone(),
            ("1.230", "SI", "1.230", "1.230", "CSV record 2, column 2, lines 2-2", "candidate"))
        self.cas.path(sha).write_bytes(b"changed")
        with self.assertRaises(IntegrityError):
            self.ingest(sha, dataset="csv")
        self.assertEqual(self.db.execute("SELECT count(*) FROM document_read").fetchone(), (2,))

    def test_rollback_and_no_project_guess(self):
        sha = self.cas.put(b"X\n7")
        with self.assertRaisesRegex(ValueError, "interrupt"), self.store.transaction():
            ingest_document(self.db, self.cas.root, sha, "p", cutoff=CUTOFF, dataset="csv")
            raise ValueError("interrupt")
        self.assertEqual(self.db.execute("SELECT count(*) FROM document_version").fetchone(), (0,))
        with self.assertRaises(ValueError):
            self.ingest(self.cas.put(b"X,X\n2,3"), dataset="csv")
        self.read_pdf("West Deposit: recovery of 92% by flotation\n"
                      "East Deposit: 93 °C and 5 kWh/t\n"
                      "West Deposit and East Deposit: CAPEX A$84 million in the PFS")
        rows = dict(self.db.execute("SELECT quantity, scope_match FROM fact JOIN read_fact ON id=fact_id"))
        self.assertEqual(rows["process_recovery_pct"], 1)
        self.assertEqual(rows["specific_energy"], 0)
        self.assertEqual(rows["reported_currency_amount"], 0)
        with self.store.transaction():
            proof = document(self.db, "1" * 64, integrity="EXACT_SHA")
            fact(self.db, "p", "developer", "Alpha", anchor_id=anchor(self.db, proof, locator="issuer"))
            receipt = rebuild_features(self.db)
            self.assertEqual(receipt["train"], 2)
            self.assertEqual(receipt["quarantine"], 4)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM fact WHERE status!='candidate'").fetchone(), (0,))

    def test_failed_ocr_never_becomes_an_absence_claim(self):
        result = self.read_pdf("", "", ocr=(
            OCRPage(1, "BLOCKED", reason="unavailable"),
            OCRPage(2, "CANDIDATE", text="Carbonatite and monazite. Leaching at 93 °C.")))
        self.assertEqual(result["unreadable_pages"], [1])
        self.assertEqual(self.db.execute(
            "SELECT value,unit,status,page,json_extract(metadata,'$.method') FROM observation_evidence "
            "WHERE quantity='process_temperature'").fetchone(), ("93", "°C", "candidate", 2, "ocr"))
        self.assertEqual(result["candidates"], 4)

    def test_publisher_path_requires_exact_batch_member(self):
        pdf = b"%PDF-1.7 test"
        sha = self.cas.put(pdf)
        url = "https://announcements.asx.com.au/asxpdf/20241129/pdf/a01.pdf"
        at = "2026-12-02T18:07:42+00:00"
        response = dict(status="FETCHED",final_url=url,http_status=200,response_mime="application/pdf",
                        sha256=sha,bytes=len(pdf),at=at)
        row = dict(url=url,transport="http",status="FETCHED",resources={},browser=None,response=response)

        def receipt(*entries):
            return self.cas.put(json.dumps({"schema":"public-source-intake-receipt-v1","entries":entries}).encode())

        ref = receipt(dict(row,url="https://example.org/another.pdf"),row)
        proof = linked_pdf_proof(self.cas,ref,sha,url,at)
        self.assertEqual((proof.public_on,proof.reference_sha256),("2024-11-29",ref))
        with self.assertRaises(ValueError):
            linked_pdf_proof(self.cas,receipt(row,row),sha,url,at)
        with self.assertRaises(IntegrityError):
            linked_pdf_proof(self.cas,ref,"a"*64,url,at)
        with self.assertRaises(IntegrityError):
            linked_pdf_proof(self.cas,ref,sha,url,"2026-12-03T12:00:00+00:00")
        with self.assertRaises(ValueError):
            linked_pdf_proof(self.cas,receipt(dict(row,response=dict(response,bytes=1))),sha,url,at)

    def test_only_numbered_continuation_carries_previous_header(self):
        first = ("Table 1: West Deposit Mineral Resource Estimate\n"
                 "Classification         Tonnage (Mt)        TREO (ppm)        Contained TREO (t)\n"
                 "Measured               30                   1,200                36,000")
        line = "Global Total*          45                   1,100                49,500"
        self.read_pdf(first, "Table 1 Continued\n" + line, selected=[2])
        self.assertEqual(self.db.execute(
            "SELECT value,unit,quote,page,json_extract(metadata,'$.binding.header_anchor.physical_page') "
            "FROM observation_evidence WHERE quantity='treo_grade'").fetchone(), ("1,100", "ppm", line, 2, 1))
        self.assertEqual(self.read_pdf(first, "Table 2 Continued\n" + line, selected=[2])["candidates"], 0)
        with self.assertRaises(ValueError):
            self.read_pdf(first, selected=[2])

    def test_state_feature_retains_both_coordinate_bases(self):
        item = {"type": "Feature", "id": "minsite.17",
                "properties": {"siteid": 11, "mine_name": "West Deposit", "datum": "GDA94",
                               "longitude": 142.30918, "latitude": -36.63692, "feat_type": "Centre of resource"},
                "geometry": {"type": "Point", "coordinates": [142.30919, -36.636911]}}
        sha = self.cas.put(json.dumps({"type": "FeatureCollection", "numberMatched": 1, "numberReturned": 1,
                                      "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::7844"}},
                                      "features": [item]}).encode())
        self.ingest(sha, dataset="VIC_MINSITE", identity="11")
        row, = self.db.execute("SELECT metadata FROM fact WHERE quantity='coordinates'").fetchone()
        fields = json.loads(row)
        self.assertEqual([axes["crs"] for axes in fields["axes"]], ["EPSG:4283", "EPSG:7844"])
        self.assertEqual(fields["geometry_role"], "OFFICIAL_DEPOSIT_POINT")


# Independent, pre-existing ASX PDF controls; no fallback to derived extracts.
ORIGINALS = (
    ("5c0fe372d968048482b4c5a1faf80fb8927fa377882ae3b745588d9d5b43bfd9", "AU-9b667066e6eb66753005",
     "Cummins Range Rare Earths-Phosphate Project", 2, "Indicated", "Nd2O3", "880", "ppm", "880"),
    ("e29ab1305c8edb5bd1074806d5cf31c323c82cfd68c5c5b2e9b545137f09ccb0", "AU-9bd8e5ed8408cd84d876",
     "Browns Range Project — Wolverine scope", 7, "Measured", "Y2O3", "5.4", "kg/t", "5400"),
)


@unittest.skipUnless(os.environ.get("AU_REE_INTAKE_CAS"), "Independent native PDFs require AU_REE_INTAKE_CAS")
class OriginalIntakeTests(unittest.TestCase):
    def replay(self, path):
        receipts = []
        with Store(path) as store, store.transaction():
            db = store.connection
            for sha, pid, name, page, *expected in ORIGINALS:
                node(db, pid, "Project", name)
                receipts.append(ingest_document(db, os.environ["AU_REE_INTAKE_CAS"], sha, pid,
                                                cutoff=CUTOFF, pages=(page,)))
        with Store(path) as store:
            db = store.connection
            for sha, pid, _, page, category, species, value, unit, ppm in ORIGINALS:
                row = db.execute("""
                    SELECT normalized_value, normalized_unit,quote FROM observation_evidence
                    WHERE sha256=? AND page=? AND project_id=? AND category=? AND species=?
                    AND value=? AND unit=? AND status='candidate' ORDER BY locator""",
                                 (sha, page, pid, category, species, value, unit)).fetchone()
                self.assertIsNotNone(row)
                self.assertEqual((Decimal(row[0]), row[1]), (Decimal(ppm), "ppm"))
                self.assertIn(value, row[2])
            # A mixed-label column outside the approved vocabulary is still
            # recoverable, but must not masquerade as a standard grade.
            self.assertTrue(db.execute(
                "SELECT 1 FROM fact WHERE quantity='printed:TREO + Y2O3' AND unit='ppm' AND value='5560' "
                "AND normalized_value IS NULL").fetchone())
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(list(db.execute("PRAGMA foreign_key_check")), [])
            self.assertEqual(db.execute("SELECT count(*) FROM fact").fetchone(),
                             (sum(r["candidates"] for r in receipts),))
            self.assertEqual(db.execute("SELECT count(*) FROM graph_edge WHERE eligible").fetchone(), (0,))
        return receipts

    def test_two_projects_on_one_page_do_not_merge(self):
        sha = "a861c5b1088895ecd45210d6d7d3e3a319deee81dd85853ebdc184fd4c1b8acb"
        pid = "AU-2a3a86a4d971e9f9838d"
        with Store(":memory:") as store, store.transaction():
            db = store.connection
            node(db, pid, "Project", "Brockman Project")
            ingest_document(db, os.environ["AU_REE_INTAKE_CAS"], sha, pid, cutoff=CUTOFF, pages=[14])
            index_facts(db)
            self.assertEqual(len(query(db, "history", pid)), 1)
            subjects = dict(db.execute("""
                SELECT value,subject_id FROM fact WHERE quantity='ore_mass' AND unit='Mt'"""))
            self.assertEqual(subjects["41.6"], pid)
            self.assertEqual(subjects["29.93"], sha)
            self.assertEqual(list(db.execute("""
                SELECT f.value FROM fact f JOIN graph_edge e ON f.id=e.object_id
                JOIN graph_node n ON n.id=e.subject_id
                WHERE n.kind='ResourceStatement' AND e.relation='HAS_OBSERVATION'
                AND f.quantity='ore_mass'""")), [("41.6",)])

    def test_two_cold_databases_and_idempotent_resume(self):
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            first = self.replay(Path(a) / "one.sqlite")
            self.assertEqual(first, self.replay(Path(a) / "one.sqlite"))
            self.assertEqual(first, self.replay(Path(b) / "two.sqlite"))

class BulkAxis(unittest.TestCase):
    def test_classified_ore_axis_cannot_bind_a_mineral_subfraction(self):
        from types import SimpleNamespace
        from au_ree_v3.document_intake import _bulk_panel
        header = "Classification         Tonnage (Mt)        TREO (ppm)"
        line = "Measured               30                   1,200"
        cell = SimpleNamespace(variable="ore_mt", unit="Mt", caption=["title"], to_dict=lambda: {
            "header_anchor":{"text":"Tonnage (Mt)"}, "caption_anchors":[{"physical_page":1,"line":1}],
            "value_anchor":{"physical_page":1,"line":3,"text":"30"}})
        row = SimpleNamespace(cells=[cell], row_line=3)
        for basis in ("whole ore", "HM", "concentrate", "heavy minerals", "tailings", "leachable", "reserve"):
            doc = SimpleNamespace(pages=[f"Table 1 Mineral Resource Estimate {basis}\n{header}\n{line}"])
            self.assertEqual(bool(_bulk_panel(doc,1,row,line)),basis=="whole ore")
        self.assertIsNone(_bulk_panel(doc,1,row,""))
