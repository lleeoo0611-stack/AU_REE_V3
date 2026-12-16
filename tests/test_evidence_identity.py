"""The target is a physical observation, not a number somewhere on the page."""
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from au_ree_v3 import evidence_discovery as discovery
from au_ree_v3.table_geometry import GeometryRow, GeometryCell
from tools.verify_evidence_retrieval import matches, score_retrieval


class EvidenceIdentity(unittest.TestCase):
    target = dict(sha="a", page=1, role="grade", quote="Total 10 125", value="125",
                  unit="ppm", observation="id", kind="table", table="A", scope="North",
                  cutoff="100 ppm TREO", category="TOTAL_UNSPECIFIED",
                  locator="PDF page 1, top-left points [91, 70, 110, 81]", header="TREO",
                  row_box=[5,70,110,81], table_box=[5,12,120,24])

    def test_other_rows_and_partial_numbers_are_not_witnesses(self):
        for text in ("Subtotal 10 125", "125", "10 125", "East Total 10 125", "Total 10 1250"):
            with self.subTest(text=text):
                self.assertNotIn("row", matches(dict(self.target,quote=text), self.target))

    def test_same_printed_number_in_another_context(self):
        for change in (dict(locator="PDF page 1, top-left points [91, 90, 110, 101]"),
                       dict(locator="PDF page 1, top-left points [71, 70, 80, 81]"),
                       dict(table="B"),dict(table_box=[5,44,120,54]),dict(scope="West"),
                       dict(category="INFERRED_ONLY"),dict(cutoff="100 ppm MREO"),
                       dict(header="Nd2O3"),dict(locator=None),dict(sha="b"),dict(page=3)):
            with self.subTest(change=change):
                self.assertNotIn("cell", matches(dict(self.target,**change),self.target))

    def test_formatting_retains_the_same_row(self):
        for quote in ("Total   10\n125", "TOTAL\t10 125", "Total 10 １２５"):
            self.assertIn("evidence",matches(dict(self.target,quote=quote),self.target))

    def test_unchanged_store_does_not_certify_a_wrong_recommendation(self):
        key=("p","grade")
        cells=[dict(self.target,quote="Subtotal 10 125"),dict(self.target,quote="125")]
        pool=dict(documents=["a"],pages=[("a",1)],cells=cells)
        refs={key:self.target}
        row,=score_retrieval({key:{"ordered":pool}},{"p":("held_out","x")},refs,refs)
        self.assertNotIn("selected",row["levels"][5])
        self.assertNotIn("cell",row["levels"][5])


def resource_row(text,y,caption="Table 2. North Mineral Resource Estimate",page=1):
    box=(5,y,110,y+10)
    number=GeometryCell(page,"125",(91,y,110,y+10),"125","grade","ppm","TREO",
                        (91,30,110,42),"ppm",(91,43,110,53),"TREO")
    return GeometryRow(page,box,text+" 10 125",(number,),
                       "INFERRED_ONLY" if text=="Inferred" else "TOTAL_UNSPECIFIED",text,
                       caption,(5,12,120,24),"MINERAL_RESOURCE")


class CandidateBudget(unittest.TestCase):
    def search(self,rows):
        identity=dict(name="Cedar — North scope",limit="North",stem="Cedar",
                      names=[discovery.pattern("Cedar")],match=discovery.pattern("Cedar"))
        question="What is the TREO grade of whole ore in the reported mineral resource total for {scope}?"
        hit={("p","grade"):[(1,1,"a",page) for page in rows]}
        reader=SimpleNamespace(page=rows.get)
        with (patch.object(discovery,"registry",return_value={"p":identity}),
              patch.object(discovery,"editions",return_value={"a":{"routes":{"p":[]}}}),
              patch.object(discovery,"discover",return_value=[]),
              patch.object(discovery,"_question_pages",return_value=hit),
              patch.object(discovery,"layout_at",return_value=[]),
              patch("au_ree_v3.table_geometry.open_table_geometry",return_value=nullcontext(reader))):
            return discovery.question_search(None,None,SimpleNamespace(read=lambda h:b""),[question])["p","grade"]

    def test_total_after_five_inferred_rows_and_order_swap(self):
        for offset in (0,5):
            rows=[resource_row("Inferred",80+15*i) for i in range(5)]
            rows.insert(offset,resource_row("Total",60 if not offset else 160))
            for name,pool in self.search({1:rows}).items():
                with self.subTest(offset=offset,mode=name):
                    self.assertEqual(pool["cells"][0]["quote"],"Total 10 125")

    def test_two_undifferentiated_totals_are_not_a_project_aggregate(self):
        for labels in (("West Total","East Total"),("East Total","West Total")):
            rows=[resource_row(name,60+i*20) for i,name in enumerate(labels)]
            for pool in self.search({1:rows}).values():
                self.assertEqual(pool["cells"],[])
            for pool in self.search({1:rows+[resource_row("Grand Total",130)]}).values():
                self.assertEqual([c["row_label"] for c in pool["cells"]],["Grand Total"])

    def test_deposit_and_repeated_headers_are_not_interchangeable(self):
        elsewhere=resource_row("Total",60,"Table 1. South Mineral Resource Estimate")
        subtotal=resource_row("West Subtotal",80)
        target=resource_row("Total",120,page=2)
        for pool in self.search({1:[elsewhere,subtotal],2:[target,target]}).values():
            self.assertEqual([x["page"] for x in pool["cells"]],[2])


class TypedAnchors(unittest.TestCase):
    def test_same_block_requires_a_complete_statement_and_same_date(self):
        ref = dict(kind="event", block=4, sha="doc", page=6, original="In 2022, a DFS was completed.",
                   quote="a DFS was completed", unit="DFS", value="2022", role="study_maturity_ord")
        hit = dict(ref, locator=4, quote=ref["original"])
        self.assertIn("evidence", matches(hit,ref))
        for changes in ({"locator":5},{"unit":"PFS"},{"value":"2021"},{"quote":"DFS"},
                        {"quote":"a DFS was completed in 2021"},{"kind":"prose"}):
            self.assertNotIn("evidence",matches(dict(hit,**changes),ref))

    def test_prose_offset_and_unit_scale(self):
        ref=dict(kind="prose",sha="doc",page=4,block=2,quote="MRE contains 12 tonnes",
                 original="MRE contains 12 tonnes",role="contained_treo_kt",unit="t",value="12")
        hit=dict(ref,locator=[2,13],unit="tonnes")
        self.assertIn("cell",matches(hit,ref))
        for change in ({"locator":[2,5]},{"unit":"mg/t"},{"unit":"kt"},{"unit":"oz"}):
            self.assertNotIn("cell",matches(dict(hit,**change),ref))

    def test_absence_of_physical_proof_is_reported(self):
        ref=dict(EvidenceIdentity.target,locator=None)
        pool=dict(documents=["a"],pages=[["a",1]],cells=[ref])
        rows=score_retrieval({("p","grade"):{"structured":pool}},{"p":("held_out","x")},
                             {("p","grade"):ref},{("p","grade"):ref})
        self.assertTrue(rows[0]["unresolved"])
        self.assertEqual(rows[0]["levels"][1],["document","page"])
        self.assertTrue(rows[0]["unchanged_selection"])
        self.assertFalse(rows[0]["recommendation_submitted"])


class IndependentColumnAnchor(unittest.TestCase):
    def test_printed_offsets_distinguish_equal_cells_in_identical_rows(self):
        from au_ree_v3.documents import pdf_pages
        from au_ree_v3.evidence_scoring import locate_originals
        import importlib.util
        import shutil
        if not importlib.util.find_spec("pymupdf") or not shutil.which("pdftotext"):
            self.skipTest("original PDF integration requires PyMuPDF and Poppler")
        import pymupdf
        with pymupdf.open() as doc:
            page=doc.new_page()
            for i in (0,1):
                top=60+100*i
                page.insert_text((35,top),f"Table {i+1}. Mineral Resource Estimate")
                for x,label,number in ((35,"Class","Total"),(180,"TREO ppm","125"),(330,"Nd2O3 ppm","125")):
                    page.insert_text((x,top+20),label)
                    page.insert_text((x,top+40),number)
            raw=doc.tobytes()
            wrong=[w[:4] for w in page.get_text("words") if w[4]=="125"]
        lines=pdf_pages(raw,1)[0].splitlines()
        line=next(i for i,t in enumerate(lines) if "Total" in t)
        col=lines[line].index("125")
        ref=dict(kind="table",sha="h",page=1,role="grade",value="125",unit="ppm",
                 table="Table 1",quote=lines[line],
                 source_locator=f"PDF page 1, line {line+1}, columns {col+1}-{col+3}")
        refs=locate_originals({0:ref,1:dict(ref,table=None)},SimpleNamespace(read=lambda h:raw))
        self.assertIn("evidence",matches(refs[0],ref))
        self.assertIn("unresolved",refs[1])
        for box in wrong[1:]:
            candidate=dict(ref,locator=f"PDF page 1, top-left points {list(box)}")
            self.assertNotIn("cell",matches(candidate,ref))

    def test_chemical_denominator_and_signs(self):
        original=dict(EvidenceIdentity.target,cutoff="100 ppm TREO−CeO₂")
        self.assertIn("cell",matches(dict(original,cutoff="100 ppm TREO-CeO2"),original))
        for other in ("100 ppm TREO+CeO2","100 ppm TREO/CeO2","100 ppm TREO"):
            self.assertNotIn("cell",matches(dict(original,cutoff=other),original))

