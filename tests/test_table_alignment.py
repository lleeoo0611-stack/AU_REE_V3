"""Packet-level table hypotheses must never become measurements by themselves."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import re
import tempfile
import unittest

from au_ree_v3.census_display_exports import as_json, digest
from research.census_recovery.document_ranking import verify_files
from research.census_recovery.passage_relations import locate, regional_setting
from research.census_recovery.table_alignment import (
    check, column, header, measurement, proposals, references, totals,
)
from research.census_recovery.table_layout import match_cells, targets


def fixture():
    terms = ["Category","Million Tonnes","TREO (ppm)","Contained TREO kt",
             "Inferred","12.50","1,200","15.0"]
    cells = [dict(row=i//4, col=i%4, height=1, width=1, unmatched=0, words=[i]) for i in range(len(terms))]
    return dict(key=dict(source="a"*64,page=4),png="b"*64,words=[dict(text=v) for v in terms],
                tables=[dict(cells=cells)])


class TableAlignmentTest(unittest.TestCase):
    def test_intervals_use_published_precision(self):
        item = fixture()
        pointer, = proposals(item)
        status, row = measurement(item,pointer)
        self.assertEqual("mass intervals intersect",status)
        self.assertEqual("15",row["calculated_kt"])
        self.assertEqual(["14.9877525","15.0122525"],list(row["interval_kt"]))
        item["words"][-1]["text"] = "15.2"
        self.assertEqual("inconsistent mass",measurement(item,pointer)[0])

    def test_column_role_abstention(self):
        self.assertEqual(("grade","%"),header("%TREO"))
        self.assertEqual(("tonnes","Mt"),header("M Tonnes"))
        self.assertEqual(("tonnes","t"),header("Tonnes"))
        for term in ("TREO-CeO2 ppm","TREO (%) ppm","NdPr % of TREO","Cu grade ppm",
                     "cut-off grade TREO ppm","TREO ppm concentrate","% MREO","TREO ppm*"):
            item = fixture()
            item["words"][2]["text"] = term
            self.assertIsNone(column(item,item["tables"][0]["cells"],6),term)
            self.assertFalse(list(proposals(item)),term)
        for key in ("width","height","row","unmatched"):
            item = fixture()
            item["tables"][0]["cells"][6][key] = 2
            self.assertFalse(list(proposals(item)))

    @unittest.skipUnless(find_spec("pydantic"), "optional reader environment")
    def test_forged_links_and_reused_numbers_are_rejected(self):
        item = fixture()
        pointer, = proposals(item)
        ref = references(item)["packet"]
        obj = dict(packet=ref,pointers=[pointer])
        self.assertEqual("mass intervals intersect",check(item,as_json(obj))[0][0])
        for override in ({"grade":5},{"grade":-1},{"contained":None},{"value":500},
                         {"grade":"6"},{"table":1},{"grade":False},{"quote":"15.9"}):
            with self.assertRaises(ValueError):
                check(item,as_json(dict(obj,pointers=[pointer|override])))
        with self.assertRaises(ValueError):
            check(item,as_json(dict(obj,pointers=[pointer,pointer])))
        changed = deepcopy(item)
        changed["key"]["page"] = 5
        with self.assertRaises(ValueError):
            check(changed,as_json(obj))

    def test_known_class_partition_only(self):
        item = fixture()
        pointer, = proposals(item)
        findings = []
        for role,value in (("Measured","2.00"),("Indicated","1.00"),("Inferred","9.50"),("Total","12.50")):
            item["words"][4]["text"] = role
            item["words"][5]["text"] = value
            findings.append(measurement(item,pointer))
        self.assertEqual(["overlap","class conflict"],[r["status"] for r in totals(findings)])
        for incomplete in (findings[1:],findings+[findings[0]]):
            self.assertEqual(["class partition unproven"],[r["status"] for r in totals(incomplete)])

    def test_duplicate_words_have_no_unique_origin(self):
        box = dict(l=1,t=2,r=3,b=4)
        token = dict(text="11",id=0,bbox=box)
        cells = dict(tf_responses=[dict(text_cell_bboxes=[dict(box,token="11")],start_col_offset_idx=1,
                                        start_row_offset_idx=1,row_span=1,col_span=1)])
        c, = match_cells(cells,[token,dict(token,id=1)])
        self.assertEqual(([],1),(c["words"],c["unmatched"]))

    def test_route_overlap_is_not_subject_authority(self):
        ev = dict(trace={"gate":"page cue without bound value"},
                  scope_search=dict(cases=[dict(sha256="x",pages=[1,3])]))
        r = dict(project_id="A",column_id="mre_scope",recheck=dict(evidence=ev))
        found = targets([r],{"x":{"pages":3}},[dict(id="y",sha256="x",page=2)])
        self.assertEqual(3,len(found))
        self.assertEqual({"neighbor":["A"],"control":["y"]},found["x",2])
        with self.assertRaises(ValueError):
            targets([r],{"x":{"pages":2}},[])

    def test_corrupt_weight_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/"test").write_bytes(b"y")
            with self.assertRaises(ValueError):
                verify_files(Path(tmp), {"files":{"test":[1,digest(b"x")]}})


class ContextTest(unittest.TestCase):
    def test_product_study_intent_is_not_operating_output(self):
        name = re.compile(r"\bWest\b")
        text = "Test work to determine the amenability of the West ores to produce a monazite concentrate."
        entry, = locate(text,name,{"product"})
        self.assertEqual("PROPOSED_PRODUCT",entry["role"])
        intro = "Metallurgical tests conducted at the West Project. "
        outcome = "These results include a potential pathway to the production of a rare earth concentrate."
        hit, = locate(intro+outcome,name,{"product"})
        self.assertEqual(intro+outcome,hit["quote"])
        for wrong in (text.replace("West","West and South"),text.replace("produce","not produce"),
                      intro+"Another project was assessed. "+outcome, intro+outcome.replace("include","exclude")):
            self.assertFalse(list(locate(wrong,name,{"product"})))

    def test_regional_scope_is_part_of_display_text(self):
        name = re.compile("West",re.I)
        page = ("WEST PROJECT Exploration. Regionally, the basement rocks in the area are referred to as "
                "the Hills Granite. The West project is prospective for REE.")
        hit, = regional_setting(page,name,{"deposit_type"})
        self.assertTrue(hit["term"].startswith("Regionally,"))
        for wrong in (page.replace("WEST","EAST"),page.replace("West","East"),page.replace("REE","gold")):
            self.assertFalse(list(regional_setting(wrong,name,{"deposit_type"})))
