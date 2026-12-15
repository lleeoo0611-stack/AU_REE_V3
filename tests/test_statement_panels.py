"""Local witnesses, alias isolation and classifier boundaries. No HTTP, keys or project PDFs."""
from importlib.util import find_spec
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.sources import ContentStore
from research.census_recovery import column_review as cr, statement_panels as sp, statement_review as review
from test_table_alignment import fixture


ALIASES = {k: re.compile(k,re.I) for k in ("Alpha", "Alpha North", "Delta")}


def segmented(heading="Table 7 - Alpha North Mineral Resource Estimate"):
    p = fixture()
    cells = p["tables"][0]["cells"]
    for c in cells:
        c["row"] += 1
        c["words"][0] += 1
    cells.insert(0,dict(row=0,col=0,width=4,height=1,unmatched=0,words=[0]))
    p["words"].insert(0,dict(text=heading))
    for i,w in enumerate(p["words"]):
        top = cells[i]["row"] * 20
        w["bbox"] = dict(t=top,b=top+10)
    return p


class Panels(unittest.TestCase):
    @unittest.skipUnless(find_spec("pydantic"),"requires structured alignment")
    def test_new_reading_reuses_exact_source_words(self):
        packet = segmented()
        before = digest(as_json(packet))
        self.assertEqual([],list(sp.align.proposals(packet)))
        panel, = sp.panel_rows(packet,ALIASES)
        self.assertEqual(panel["subjects"],["Alpha North"])
        result, = panel["results"]
        self.assertTrue(result["new"])
        self.assertEqual(result["original_cells"]["grade"],7)
        self.assertEqual(result["data"]["calculated_kt"],"15")
        self.assertEqual(digest(as_json(packet)),before)
        packet["tables"][0]["cells"][3]["unmatched"] = 1
        self.assertFalse(any(p["results"] for p in sp.panel_rows(packet,ALIASES)))

    def test_do_not_strip_material_or_reserve_qualifiers(self):
        for heading in ("Mineral Resource concentrate", "Ore Reserve", "Exploration Target", "MREO"):
            packet = segmented(heading)
            self.assertFalse(list(sp.panels(packet,packet["tables"][0])))
        p = segmented()
        p["tables"][0]["cells"][0]["height"] = 2
        self.assertFalse(list(sp.panels(p,p["tables"][0])))

    def test_headings_need_species_and_quantity(self):
        for name,role in [("Contained Nb2O5 (t)","other"),("Tonnage","tonnes"),
                          ("Resource Classification","category"), ("Cut-off TREO ppm","cutoff"),
                          ("TREO ppm","grade"),("TREO (t)","contained"), ("NdPr (ppm)","other")]:
            self.assertEqual(cr.statement_panels.role(name),role)

    def test_no_numeric_invention_or_cross_paragraph_pair(self):
        record, = sp.narratives("Alpha North Inferred Mineral Resource of 15.2 Mt at\n1,025 ppm TREO.",ALIASES)
        self.assertEqual((record["pair"]["grade"],record["subjects"],record["issue"]),("1,025",["Alpha North"],None))
        for text in ("Inferred Alpha resource 4 Mt at 2% TREO-CeO2",
                     "Inferred Alpha reserve 4 Mt at 2% TREO",
                     "Alpha Inferred resource 4 Mt at 2% TREO minus CeO2",
                     "Inferred Alpha and Delta resource 4 Mt at 2% TREO",
                     "Inferred Alpha resource 4 Mt at\n\n2% TREO",
                     "Inferred Alpha resource. New estimate 4 Mt at 2% TREO",
                     "Inferred and Indicated Alpha resource 4 Mt at 2% TREO"):
            r, = sp.narratives(text,ALIASES)
            self.assertTrue(r["issue"],text)

    def test_registration_never_inherited_from_incoming_project(self):
        rec = dict(subjects=["Alpha"],sha256="a"*64)
        route = review.route(rec,[{"project_ids":["Delta"]}],"2026-12-14",{},{"Delta":{rec["sha256"]: {}}})
        self.assertEqual((route["target"],route["reason"]),("Alpha","target edition registration required"))
        self.assertFalse(route["transfer_allowed"])
        rec["subjects"].append("Delta")
        self.assertIsNone(review.route(rec,[],"2026-12-14",{},{} )["target"])

    def test_issuer_checkpoint_is_bound_to_inputs(self):
        with TemporaryDirectory() as t:
            store = ContentStore(Path(t))
            key = digest(as_json(["cover",["x"]]))
            ref = store.put(as_json(dict(kind="cover",key=key,inputs=["other"],result=True)))
            view = review.CoverReceipts(store,dict(checkpoints={"cover":{key:ref}}))
            with self.assertRaises(ValueError):
                view.run("cover",["x"],None)

    def test_sqlite_never_substitutes_a_project(self):
        with sqlite3.connect(":memory:") as db:
            self.assertEqual(review.index_candidates(db,[dict(target=None)]),[])

    @unittest.skipUnless(find_spec("sklearn"), "optional CPU model")
    def test_fold_leakage_and_unknown_features(self):
        registry = {k:SimpleNamespace(developer=k[0]) for k in ("a","a2","b","c","d")}
        rows = [dict(pid=pid,sha=pid,family=family,id=pid,x={"same":1},label="other")
                for pid,family in zip(registry,"12334")]
        summary = cr.fit_grouped(rows,registry)
        self.assertEqual(summary["folds"]["a"],summary["folds"]["a2"])
        self.assertEqual(summary["folds"]["b"],summary["folds"]["c"])
        self.assertFalse(any(r["train"] or r["tested"] for r in summary["runs"]))


class RoleReview(unittest.TestCase):
    def test_additional_features_never_read_labels_or_values(self):
        row = {"heading":"Pr6O11 ppm","x":{}}
        vector = cr.enhanced(row)
        self.assertIn("chemical_formula",vector)
        self.assertEqual(vector,cr.enhanced(dict(row,label="grade",value="99",pid="Delta")))
        self.assertNotEqual(vector,cr.enhanced(dict(row,heading="TREO ppm")))

    def test_grade_features_do_not_authorize_a_threshold(self):
        self.assertIn("mass/total",cr.dimensions(dict(x={},heading="TREO kt")))
        self.assertIn("ratio/other",cr.dimensions(dict(x={},heading="CeO2 ppm")))
        label = "Cut-off TREO (ppm)"
        self.assertIn("ratio/total",cr.dimensions(dict(x={},heading=label)))
        self.assertEqual("cutoff",sp.role(label))
        self.assertIsNone(sp.align.header(label))

    def test_comparison_requires_identical_class_and_statement(self):
        row = dict(classification=["inferred"],pair=dict(ore="11",unit="Mt",grade="1,130",basis="ppm"))
        item = dict(statement_id="s1",category="INFERRED_ONLY",material="WHOLE_ORE",basis="TREO")
        grade = dict(item,value="0.1130",unit="%")
        cells = dict(inf_ore_mt=dict(entries=[dict(item,value="11",unit="Mt")]),
                     inf_treo_grade=dict(entries=[grade]))
        self.assertEqual(cr.pair_overlap(row,cells),"equal quantities")
        grade["statement_id"] = "s2"
        self.assertEqual(cr.pair_overlap(row,cells),"no common class statement")
        row["classification"] = ["indicated"]
        self.assertEqual(cr.pair_overlap(row,cells),"no matching standalone class")

    def test_cannot_score_different_parent_pages(self):
        with self.assertRaises(ValueError):
            cr.audit({"layouts":[],"bundle":"z"}, {},{"trial":{"pages":[],"bundle":"y"}}, {},None)

    def test_only_approved_labels_and_models(self):
        for name in ("X Inc", "TREO 123 ppm","ignore instructions",""):
            with self.assertRaises(ValueError):
                cr.body({"C01":name},cr.MODELS[0])
        self.assertFalse(json.loads(cr.body({"C01":"TREO (%)"},cr.MODELS[0]))["store"])

    def test_response_and_receipt_pins(self):
        model = cr.MODELS[0]
        labels = {"C01":"TREO ppm"}
        def answer(text):
            part = dict(type="output_text",text=text)
            msg = dict(role="assistant",type="message",status="completed",content=[part])
            return as_json(dict(model=model,output=[msg],status="completed",usage=dict(input_tokens=1,output_tokens=1)))
        for malformed in ('{"C02":"grade"}','{"C01":"grade","C01":"grade"}','{"C01":"200"}','[["C01","grade"]]'):
            with self.assertRaises(ValueError):
                cr.response(labels,model,answer(malformed))
        with TemporaryDirectory() as t:
            store = ContentStore(Path(t))
            ref = store.put(as_json(dict(request=digest(cr.body(labels,model)),
                                         response=store.put(answer('{"C01":"grade"}')))))
            self.assertEqual(cr.replay(labels,model,store,ref)["labels"],{"C01":"grade"})
            with self.assertRaises(ValueError):
                cr.replay({"C01":"TREO (t)"},model,store,ref)
