"""Controls for an all-project replay, including ambiguity and material mismatches."""
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_balance import class_balance, disposition, inverse_grade, resolve_balances
from au_ree_v3.census_discovery import discover_for_gaps, eligible_discoveries
from au_ree_v3.sources import ContentStore, HttpResult, IntegrityError

HEADER="Mineral Resource\nClassification Tonnes (Mt) TREO (ppm)\n"
LINES=["Measured 25 200","Indicated 75 400","Inferred 100 150","Total 200 250"]
ROWS={s.split()[0]:(s,*s.split()[1:]) for s in LINES}


class ResourceBalances(unittest.TestCase):
    def test_weighted_not_arithmetic_mean_and_interval(self):
        result=class_balance(ROWS,"ppm")
        value,low,high=result["mi_treo_grade"]
        self.assertEqual(value,350)
        self.assertTrue(low < value < high)
        self.assertEqual(result["mi_treo_kt"][0],35)
        self.assertEqual(result["inf_treo_kt"][0],15)
        with self.assertRaises(ValueError):
            class_balance(ROWS|{"Total":("Total 200 100","200","100")},"ppm")
        with self.assertRaises(ValueError):
            class_balance(ROWS|{"Total":("Total 100 250","100","250")},"ppm")

    def test_inverse_and_zero_denominator(self):
        self.assertEqual(inverse_grade(tuple(map(Decimal,(20,19,21))),tuple(map(Decimal,(2,1,3))),"%")[0],1)
        with self.assertRaises(ValueError):
            inverse_grade((1,1,1),(1,0,2),"ppm")

    def options(self,text,*,omit=False,selected=None,**changes):
        anchor=dict(evidence=dict(sha256="h",page=1,quote=LINES[2]),origin="AS_REPORTED_RESOURCE",
                    badges=[],material="WHOLE_ORE",basis="ORE",statement_id="s",scope="A",statement_date="",value="100",category="INFERRED_ONLY",unit="Mt")
        cells={k:{"entries":[]} for k in class_balance(ROWS,"ppm")}
        cells["inf_ore_mt"]={"entries":[] if omit else [{**anchor,**changes}]}
        mi=dict(anchor,category="MEASURED_INDICATED_TOTAL",origin="DISPLAY_DERIVATION",
                evidence=dict(anchor["evidence"],quote=LINES[0]))
        cells["mi_ore_mt"]={"entries":[mi]}
        cells["mre_scope"]={"entries":[{**anchor,"evidence":dict(anchor["evidence"],quote=LINES[-1]),**(selected or {})}]}
        survey=SimpleNamespace(pages=lambda h:(text,))
        context={"h":dict(project_ids=["p"],receipt_sha256="r")}
        with patch("au_ree_v3.census_statement_link.publication_bound",return_value={"temporal_decision_id":"t"}):
            return list(resolve_balances(dict(project_id="p",cells=cells),context,survey,{},"2026-12-13",dict(documents=[])))

    def test_class_binding_rejects_conflicts(self):
        text=HEADER+"\n".join(LINES)
        self.assertEqual(len(self.options(text)),4)
        for bad in (text+"\n"+text,text.replace("TREO","TREO + Y"),text.replace("ppm","g/t"),"Ore Reserve\n"+text):
            with self.subTest(bad=bad):
                self.assertFalse(self.options(bad))
        for change in (dict(category="INDICATED_ONLY"),dict(value="101"),dict(badges=["OCR_UNCHECKED"])):
            self.assertFalse(self.options(text,**change))

    def test_provenance_cannot_be_repaired_by_matching_arithmetic(self):
        text=HEADER+"\n".join(LINES)
        for issue in (dict(material="CONCENTRATE"),dict(material="HEAVY_MINERAL"),dict(scope="UNRELATED",statement_id="OTHER"),
                      dict(evidence=dict(quote="another table, no numbers",sha256="h",page=1)),
                      dict(basis="TREO-CeO2"),dict(evidence_grade="OCR_UNCHECKED"),
                      dict(evidence=dict(quote=LINES[2],sha256="h",page=1,metadata=dict(cutoff={
                            "kind":"GRADE","amount":"300","analyte":"TREO","unit":"ppm"})))):
            with self.subTest(issue=issue):
                self.assertFalse(self.options(text,**issue))
        self.assertFalse(self.options(text,selected={"scope":"other"}))
        self.assertFalse(self.options(text,selected={"statement_id":"other"}))
        self.assertFalse(self.options(text.replace("Indicated","Measured")))
        self.assertFalse(self.options(text.replace(LINES[2],"")))
        self.assertFalse(self.options(text+"\n"+HEADER+"\n".join(LINES).replace("150","151")))
        self.assertEqual({r[0] for r in self.options(text,omit=True)},{"mi_treo_grade","mi_treo_kt"})

    def test_remaining_keys_are_disjoint(self):
        rows=[dict(project_id="p",column_id=f,state=state,evidence=ev) for f,state,ev in (
            ("a","PRESENT",{}),("b","NOT_IN_SOURCES",{}),("c","UNRESOLVED_ORIGINAL_MISSING",{}),
            ("d","NEEDS_RESEARCHER_DECISION",{"other_species_pages":2}))]
        self.assertEqual(disposition(rows,{}),dict(new_disclosure=[["p","b"]],restore_bytes=[["p","c"]],
                                                   bind_statement=[["p","d"]]))


class Discovery(unittest.TestCase):
    def test_only_missing_targets_and_no_redirect_admission(self):
        url="https://example.org/issuer"
        board=dict(candidate_id="prior",projects=[dict(project_id="p",cells={"mre_scope":{"status":"UNKNOWN"}})])
        with TemporaryDirectory() as folder:
            store=ContentStore(Path(folder))
            def fetch(u,*args):
                return HttpResult("HTTP_403",u,"2026-12-13T00:00:00+08:00")
            routes=[(url,["p"],"issuer",""),(url,["p"],"issuer",""),(url+"2",["x"],"issuer","")]
            with patch("au_ree_v3.census_discovery._routes",return_value=routes):
                receipt=discover_for_gaps(Path(folder),board,[],{"editions":[]},store,fetcher=fetch)
            self.assertEqual([r["status"] for r in receipt["routes"]],["HTTP_403"])
            self.assertEqual(receipt["editions"],[])
            pin=store.put(json.dumps(receipt).encode())
            with self.assertRaises(IntegrityError):
                list(eligible_discoveries(dict(discovery_sha256=pin,parent="other"),{},store,set(),"2026-12-13"))


class Reconciliation(unittest.TestCase):
    def test_previous_capture_and_subset_scope(self):
        from au_ree_v3.census_discovery import ZONE
        self.assertEqual(str(ZONE),"Asia/Taipei")
        with TemporaryDirectory() as temp:
            store=ContentStore(Path(temp))
            h=store.put(b"raw")
            def write(d):
                return store.put(json.dumps(dict(schema="census-discovery-v1",**d)).encode())
            def sample(name,ids):
                edition=dict(sha256=h,receipt_sha256=name,kind="pdf",url=name,project_ids=ids,source_key=name)
                return [dict(url=name,projects=ids,sha256=h)],[edition]
            r,e=sample("one",["p","unbound"])
            first=write(dict(parent="old",routes=r,editions=e))
            r,e=sample("two",["q"])
            second=write(dict(parent="new",routes=r,editions=e,previous=first,previous_parent="old"))
            completion=dict(parent="new",discovery_sha256=second,previous_discovery_sha256=first,previous_parent="old")
            reg={k:k for k in ("p","q","unbound")}
            def witness(doc,key,pid):
                if pid!="unbound":
                    yield pid
            with (patch("au_ree_v3.source_inventory.verify_source_edition",return_value={"decision_id":"ok"}),
                  patch("au_ree_v3.census_input_diagnosis.CensusSourceSurvey.document",return_value=True),
                  patch("au_ree_v3.issuer_status.discover_named_project_witnesses",side_effect=witness)):
                found=list(eligible_discoveries(completion,reg,store,{h},"2026-12-13"))
                self.assertEqual([e["project_ids"] for e in found],[["q"],["p","unbound"]])
                self.assertEqual([list(c["witnesses"]) for c in completion["catalogue_checks"]],[["q"],["p"]])
                with self.assertRaises(IntegrityError):
                    list(eligible_discoveries(dict(completion,previous_discovery_sha256="x"),reg,store,set(),"2026-12-13"))

    def test_public_links_are_not_executable_script(self):
        import re
        from au_ree_v3.census_discovery import _published_pdfs
        url="https://hermes-cdn.investorhub.com/a.pdf"
        def parse(link):
            html=json.dumps([dict(pdfUrl=link,header="Rare Earths",postedAt="2026")]).encode()
            return list(_published_pdfs(html,re.compile("Rare")))
        self.assertEqual(parse(url),[(url,"pdf","Rare Earths","2026")])
        self.assertFalse(parse(url.replace("investorhub.com","example.com")))

    def test_table_species_and_weak_labels(self):
        from au_ree_v3.census_species_match import inspect_line
        from au_ree_v3.evidence_learning import matching_markers,column_context
        def read(text):
            return next(inspect_line("el_nd2o3",text))["result"]
        self.assertEqual(read("REE = Nd₂O₃ + Pr6O11"),"no_numeric_row")
        self.assertEqual(read("Table 7 conversion factors\nNd2O3 1.166"),"other_quantity")
        self.assertEqual(read("Nd2O3 ppm\nTotal 172"),"inspect_statement")
        self.assertEqual(read("Ore Reserve\nNd2O3 ppm\nTotal 172"),"other_quantity")
        self.assertFalse(matching_markers("Total 4.2 135",["4.2","35"]))
        self.assertTrue(matching_markers("Total 4.2 35",["4.2","35"]))
        self.assertTrue(column_context("TREO ppm","grade",dict(unit="ppm")))
        self.assertFalse(column_context("TREO %","grade",dict(unit="ppm")))

    def test_stale_negatives_only_change_with_new_review(self):
        from au_ree_v3.census_settlement import reconcile_display
        from au_ree_v3.census_display_standard import cell
        cells=dict(grade=cell(status="NOT_REPORTED"),prior=cell(status="PRESENT"))
        board={"projects":[dict(project_id="p",cells=cells)]}
        rows=[dict(project_id="p",column_id="grade",state="NEEDS_RESEARCHER_DECISION")]
        self.assertEqual(len(reconcile_display(board,rows,{})),1)
        self.assertEqual(cells["grade"]["status"],"NEEDS_VERIFICATION")
        self.assertEqual(cells["prior"]["status"],"PRESENT")
        self.assertFalse(reconcile_display(board,rows,{}))

    def test_bundled_intake_does_not_bypass_edition_clock(self):
        from au_ree_v3.census_binding_publication import disclosure_clock
        row=dict(receipt_sha256="R",url="U",sha256="H",project_ids=["P"],acquired_at="time",
                 display_temporal_key="K",temporal_evidence=["proof"],final_url="U")
        pin={("R","U","H"):dict(project_ids=["P"])}
        previous=SimpleNamespace(publication_date="2026-01-01")
        with patch("au_ree_v3.census_public_disclosures.replay_public_disclosure",return_value=(row,previous)):
            check=lambda item:disclosure_clock(item,None,"2026-12-13",pin,previous)
            self.assertEqual(check(row)[2],"")
            for item in (dict(row,project_ids=["X"]),dict(row,sha256="Y"),dict(row,acquired_at="later")):
                self.assertTrue(check(item)[2])


class WorklistAudit(unittest.TestCase):
    def test_empty_round_and_conflated_stops_are_rejected(self):
        from au_ree_v3.contracts.round_summary import check_measured_work
        step=dict(workset=[["pid","field"]],rechecked=1,progress_numeric_present=0)
        first=dict(step,input_sha256="a"*64)
        second=dict(step,input_sha256="b"*64,confirmation=True)
        document=dict(numeric_history=[0,0],technical_queue_drained=True,governance_stop=False,
                      iterations=[first,second],terminal_states=dict(counts=dict(NEEDS_RESEARCHER_DECISION=1)),
                      disposition_counts=dict(ENGINEERING=1))
        self.assertTrue(check_measured_work(document))
        self.assertFalse(check_measured_work(dict(document,governance_stop=True)))
        for change in (dict(workset=[],rechecked=0),dict(workset=[["pid","other"]]),dict(input_sha256="a"*64)):
            self.assertFalse(check_measured_work(dict(document,iterations=[first,dict(second,**change)])))

    def test_project_scoped_reassessment_never_reopens_protected_cells(self):
        from au_ree_v3.census_recovery import reopen_writes
        from au_ree_v3.census_binding_loop import UNSETTLED
        receipt={"parent":"active"}
        before={"projects":[dict(project_id="P",cells=dict(old=dict(status="PRESENT"),added=dict(status="NOT_REPORTED")))]}
        after=dict(candidate_id="active",projects=[dict(project_id="P",cells={
            f:dict(status="PRESENT") for f in ("old","added")})])
        prior=dict(terminal_ledger=[dict(project_id="P",column_id=f,state="PRESENT") for f in ("added","old")],
                   attempts=[dict(project_id="P",column_id="added")])
        reopen_writes(after,before,prior,receipt)
        self.assertEqual(receipt["reassessed"],[["P","added"]])
        self.assertEqual(prior["terminal_ledger"][0]["state"],UNSETTLED)
        self.assertEqual(prior["terminal_ledger"][1]["state"],"PRESENT")


class FurtherControls(unittest.TestCase):
    def test_republished_class_rows_need_named_deposit_date_and_cutoff(self):
        from au_ree_v3.census_statement_link import same_reprint
        first="Mineral Resources for the Example deposit as at 04 May 2026 using a 1% TREO cut-off grade."
        second="Mineral Resources for the Example Rare Earth Deposit Announced 4 May 2026 – 1% TREO lower cut-off grade"
        context={"scope":"Example project total"}
        body="\nClassification Tonnes (Mt) TREO (%)\n"+"\n".join(LINES)
        self.assertTrue(same_reprint(context,first+body,second+body,ROWS))
        for term,wrong in (("Example","Another"),("4 May","3 May"),("1%","2%"),(LINES[0],"Measured 25 201")):
            self.assertFalse(same_reprint(context,first+body,(second+body).replace(term,wrong),ROWS))

    def test_hm_class_arithmetic_replays_distinct_mass_fractions(self):
        from au_ree_v3.census_balance import hm_partition
        from au_ree_v3.resource_basis import heavy_mineral_conversion
        from au_ree_v3.resource_table_layout import CellBinding,Span
        document=SimpleNamespace(source_sha256="a"*64)
        def proof(i,name,tonnes,hm,treo):
            header=Span(1,1,40,43,"TREO")
            heavy=Span(1,1,25,26,"HM")
            unit=Span(1,2,25,25,"%")
            parent=Span(1,1,27,37,"% of Total HM")
            a=CellBinding("grade","%","TREO",Span(1,i,40,42,treo),(),header,None,"native",parent_header=parent)
            b=CellBinding("HM","%",None,Span(1,i,25,28,hm),(),heavy,unit,"native")
            witness=dict(source_sha256=document.source_sha256,physical_page=1,quote="HM of total material",locator="p.1")
            return name,tonnes,name+" "+tonnes,heavy_mineral_conversion(
                document,"example",(a,header,None),(b,heavy,unit),witness)
        group=[proof(3,"Measured","30.0","4.0","1.5"),proof(4,"Indicated","70.0","3.0","2.0"),
               proof(5,"Inferred","100.0","2.0","3.0"),proof(6,"Total","200.0","2.65","2.26")]
        ore,mass,grade=hm_partition(group)
        self.assertEqual((ore[0],mass[0],grade[0]),(100,60,Decimal("0.06")))
        with self.assertRaises(ValueError):
            hm_partition([*group[:-1],proof(6,"Total","200.0","8.00","2.26")])
        group[0][3]["hm_value"]["line"]=1
        with self.assertRaises(ValueError):
            hm_partition(group)


class MilestoneScope(unittest.TestCase):
    def test_source_registration_does_not_override_positive_conflicts(self):
        from au_ree_v3.census_field_binding import descriptive_value,study_scope_conflict
        project=SimpleNamespace(name="Alpha REE Project")
        title="Scoping Study Results"
        self.assertEqual(study_scope_conflict(title,"The Beta Gold Heap Leach Project "+title,project),
                         "PROJECT_SCOPE_UNBOUND")
        self.assertEqual(study_scope_conflict("Bauxite market conditions. A pre-feasibility study completed in 2014.",
                                             "",project),"PROJECT_SCOPE_UNBOUND")
        self.assertEqual(study_scope_conflict(title,"The Alpha REE Project "+title,project),"")
        self.assertEqual(study_scope_conflict(title,title,project),"")
        for statement in ("once the final PFS has been completed","if a revised DFS is completed"):
            self.assertIsNone(descriptive_value("development_stage",statement))
            self.assertEqual(study_scope_conflict(statement,statement,project),"FIELD_BINDING_UNBOUND")
