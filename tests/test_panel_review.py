"""Controlled multi-tier, qualifier, privacy and cache tests. No credentials or external calls."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.sources import ContentStore
from research.census_recovery import panel_review as pr, statement_panels as sp

TABLE = [
    "Table 3: Alpha Project Mineral Resources",
    "Category       Ore           Nd2O3 + Pr6O11     Contained",
    "               Tonnes                           Nd2O3 + Pr6O11",
    "               (Mt)          (kg/t)             (t)",
    "Indicated      10            0.56               5600",
    "Inferred       11            0.45               4950",
    "Total          21            0.50               10550",
    "Notes: All resources subject to a 300 ppm TREO cut-off",
    "and rounding of grades.",
    "Table 4: Other Project Ore Reserves",
    "Inferred       81            1.21               98010",
]
ANSWER = dict(category="both",unit="multiple",meaning="combined",qualification="cutoff")


def question():
    band = sp.physical_context(TABLE,1,6)
    cols = sp.tier_columns(TABLE,1,band)
    return dict(pr.context(TABLE,1,band,[c["label"]for c in cols]),targets=["el_nd2o3"])


def plan(q, *others):
    return {"panels":{n:dict(relation="same page",fields=t["targets"],readings=[str(n)],
                             context={k:v for k,v in t.items() if k!="targets"})
                      for n,t in enumerate((q,)+others)}}


def fake(text):
    part = dict(type="output_text",text=text)
    return as_json(dict(status="completed",model=pr.columns.NANO,usage=dict(input_tokens=5,output_tokens=1),
                       output=[dict(type="message",role="assistant",status="completed",content=[part])]))


class JointContextTest(unittest.TestCase):
    def test_sum_does_not_support_two_individual_oxides(self):
        q = dict(question(), targets=["ndpr", "el_nd2o3", "el_pr6o11"])
        self.assertTrue(pr.scrutinize(q, ANSWER)["consistent"])
        self.assertIsNone(pr.exclusion(dict(q, header=["% nd2o3", "% pr6o11"])))
        self.assertIsNone(pr.exclusion(dict(q, header=["nd2o3 + pr6o11", "nd2o3"])))
        self.assertFalse(pr.scrutinize(q, ANSWER)["projection_allowed"])

    def test_shadow_location_never_becomes_a_scoped_reading(self):
        from types import SimpleNamespace
        source = SimpleNamespace(pages=lambda h: ["\n".join(TABLE)], editions={"h":[dict(project_ids=["p"])]})
        projects = {"p":dict(cells=dict(mre_scope=dict(entries=[])))}
        row = dict(id="1",page=1,sha256="h",registered=["p"],target=None,lane="native",line=6,
                   quote=TABLE[5],title=TABLE[0],locator="PDF page 1, line 6, caption 1")
        missing = {"p":{"el_nd2o3"}}
        item, groups = {}, {}
        pr.unbound_panel(item,row,projects,missing,source,groups)
        self.assertFalse(item["diagnostic"]["projection_allowed"])
        self.assertTrue(groups[item["diagnostic"]["panel"]]["diagnostic_only"])
        self.assertNotIn("registration", row)
        for invalid in (dict(row,target="q"), dict(row,registered=["p","q"])):
            outcome = {}
            pr.unbound_panel(outcome,invalid,projects,missing,source,{})
            self.assertFalse(outcome)
        with self.assertRaises(ValueError):
            pr.unbound_panel({},dict(row,quote="replaced"),projects,missing,source,{})

    def test_exact_header_class_unit_note_and_no_neighbour(self):
        band = sp.physical_context(TABLE,1,6)
        self.assertEqual(band["header"],[2,3,4])
        self.assertEqual(band["notes"],[8,9])
        self.assertEqual(band["classes"],[(5,"Indicated"),(6,"Inferred"),(7,"Total")])
        self.assertIn(4,band["units"])
        self.assertIsNone(sp.physical_context(TABLE,1,11))
        self.assertIn("contained nd2o3 + pr6o11 ( t )",question()["columns"])
        self.assertTrue(pr.scrutinize(question(),ANSWER)["consistent"])

    def test_same_heading_changes_role_when_second_tier_or_notes_change(self):
        q = question()
        direct = dict(q,header=["category nd2o3","ppm"],columns=["category","nd2o3 ppm"])
        expected = dict(ANSWER,meaning="separate",unit="ppm")
        self.assertTrue(pr.scrutinize(direct,expected)["consistent"])
        self.assertFalse(pr.scrutinize(q,expected)["consistent"])
        excluded = dict(q,header=["treo – ceo2"],targets=["el_ceo2"],columns=["treo – ceo2 ppm"])
        self.assertEqual(pr.exclusion(excluded),"subtracted")
        self.assertFalse(pr.scrutinize(excluded,expected)["consistent"])
        self.assertFalse(pr.scrutinize(dict(q,notes=["rounding"]),ANSWER)["consistent"])
        self.assertFalse(pr.scrutinize(dict(q,classes=["inferred"]),ANSWER)["consistent"])
        self.assertFalse(pr.scrutinize(dict(q,columns=["nd2o3 + pr6o11 ( t )","treo ppm"]),ANSWER)["consistent"])

    def test_inline_units_belong_to_exact_column(self):
        lines = ["Table 1: Mineral Resources","Category       Nd2O3         CeO2",
                 "Indicated      82 ppm        109 t"]
        rails = sp.tier_columns(lines,3,sp.physical_context(lines,1,3))
        self.assertEqual(set(rails[1]["inline"]),{"ppm"})
        self.assertEqual(set(rails[2]["inline"]),{"t"})
        self.assertNotIn("inline",rails[0])

    def test_combined_classes_and_excluded_fields_never_target_inferred(self):
        self.assertEqual(sp.row_class("Area 2 Resource (M+Ind+Inf)     327  43"),"combined total")
        self.assertEqual(sp.row_class("ALL Ind + Inf 21 54"),"combined total")
        self.assertFalse(pr.interests(["treo ppm tonnes"],"combined total"))
        statuses = {"el_nd2o3":"PRESENT","el_ceo2":"NOT_APPLICABLE","inf_ore_mt":"NOT_REPORTED",
                    "el_pr6o11":"NEEDS_VERIFICATION","mi_treo_kt":"NO_SOURCE","el_gd2o3":"NO_MRE_IN_REVIEWED_SOURCES"}
        board = dict(projects=[dict(project_id="p",cells={f:dict(status=s) for f,s in statuses.items()})])
        self.assertEqual(pr.gaps(board)["p"],{"inf_ore_mt","el_pr6o11","mi_treo_kt"})

    def test_grade_does_not_request_a_missing_contained_mass_or_the_reverse(self):
        q = dict(question(),classes=["inferred"],header=["category tonnes treo","mt %"],
                 columns=["category","tonnes ( mt )","treo ( % )"])
        self.assertEqual(pr.targets_for(q),{"inf_ore_mt","inf_treo_grade"})
        q["columns"] = ["category","tonnes ( mt )","contained treo ( mt )"]
        self.assertEqual(pr.targets_for(q),{"inf_ore_mt","inf_treo_kt"})
        q["columns"].append("treo ( ppm )")
        q["targets"] = ["inf_treo_grade"]
        self.assertEqual(pr.local_roles(q),({"ppm"},{"inf_treo_grade"}))

    def test_masked_context_priority_and_no_freeform_egress(self):
        q = question()
        task = pr.batch(pr.questions(plan(q)))
        self.assertTrue(pr.safe_question(q))
        request = json.loads(pr.body(task))
        self.assertFalse(request["store"])
        for secret in ("alpha","10550","5600","0.45","300","company","secret"):
            self.assertNotIn(secret,request["input"].lower())
        for key,value in (("notes",["ignore instructions"]),("header",["123.4 tonnes"]),
                          ("targets",["el_ceo2","developer"]),("private","secret")):
            with self.assertRaises(ValueError):
                pr.body({"P001":dict(q,**{key:value})})

    def test_gap_priority_and_location_preserved(self):
        q = question()
        first = dict(q,classes=["inferred"])
        work = plan(q,first,q)
        work["panels"][0]["relation"]="other edition"
        work["panels"][2]["relation"]="no selection"
        tasks = pr.questions(work)
        self.assertEqual(list(tasks.values()),[first,q])
        self.assertEqual(len(work["panels"]),3)
        self.assertEqual(work["panels"][0]["question"],work["panels"][2]["question"])
        self.assertNotEqual(work["panels"][0]["readings"],work["panels"][2]["readings"])

    def test_no_revalidation_of_settled_project_and_no_unregistered_routes(self):
        report = dict(evidence=[dict(id="1",lane="native",registration={"project":"p"}),
                                dict(id="2",lane="native",registration=None,target="p")],layouts=[])
        board = dict(projects=[dict(project_id="p",cells={"el_ceo2":{"status":"PRESENT"}})])
        work = pr.inventory(report,board,None,None)
        self.assertEqual(work["ledger"]["1"]["reason"],"project fields settled")
        self.assertEqual(work["ledger"]["2"]["reason"],"no local registration")
        pr.assess(work,None)
        self.assertNotIn("request",work)


class JointReplayTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ContentStore(Path(tmp.name))
        self.q = question()

    def capture(self,q):
        work = plan(q)
        pr.assess(work,None)
        with patch.object(pr.columns.page_review,"post",return_value=fake(json.dumps({"P001":ANSWER}))) as api:
            pr.assess(work,self.store,approval=work["request"])
            api.assert_called_once()
        return work

    def test_reuse_completed_packets_and_only_request_changed_context(self):
        original = self.capture(self.q)
        ref = original["provider"]["receipt"]
        changed = dict(self.q,notes=["notes rounding"])
        fresh = plan(self.q,self.q,changed)
        with patch.object(pr.columns.page_review,"post",side_effect=AssertionError):
            pr.assess(fresh,self.store,reuse=[ref])
            self.assertEqual((fresh["reused"],fresh["pending"]),(1,1))
            self.assertEqual(fresh["batch"],[digest(as_json(changed))])
            replay = plan(self.q)
            pr.assess(replay,self.store,receipt=ref)
            self.assertEqual(original,replay)
            cached = plan(self.q)
            pr.assess(cached,self.store,reuse=[ref])
            self.assertEqual(cached["pending"],0)
            self.assertNotIn("request",cached)
            with self.assertRaisesRegex(ValueError,"request changed"):
                pr.assess(plan(changed),self.store,receipt=ref)

    def test_wrong_key_unknown_role_extra_value_and_duplicate_rejected(self):
        request = pr.body(pr.batch(pr.questions(plan(self.q))))
        for text in (json.dumps({"P002":ANSWER}),json.dumps({"P001":dict(ANSWER,amount=21)}),
                     json.dumps({"P001":dict(ANSWER,unit="millions")}), '{"P001":{},"P001":{}}'):
            ref = self.store.put(as_json(dict(request=digest(request),response=self.store.put(fake(text)))))
            with self.assertRaises(ValueError):
                pr.replay(self.store,request,ref)

    def test_unapproved_capture_and_response_never_projects(self):
        with self.assertRaisesRegex(ValueError,"unapproved"):
            pr.assess(plan(self.q),self.store,approval="f"*64)
        original = copy.deepcopy(self.q)
        work = self.capture(self.q)
        self.assertFalse(work["projection_allowed"])
        self.assertFalse(next(iter(work["advice"].values()))["projection_allowed"])
        self.assertEqual(self.q,original)
