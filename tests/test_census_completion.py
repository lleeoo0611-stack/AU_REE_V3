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

    def options(self,text,**changes):
        anchor=dict(evidence=dict(sha256="h",page=1,quote=LINES[2]),origin="AS_REPORTED_RESOURCE",
                    badges=[],statement_id="s",scope="A",statement_date="",value="100",category="INFERRED_ONLY",unit="Mt")
        cells={k:{"entries":[]} for k in class_balance(ROWS,"ppm")}
        cells["inf_ore_mt"]={"entries":[{**anchor,**changes}]}
        cells["mi_ore_mt"]={"entries":[dict(anchor,category="MEASURED_INDICATED_TOTAL")]}
        cells["mre_scope"]={"entries":[anchor]}
        survey=SimpleNamespace(pages=lambda h:(text,))
        context={"h":dict(project_ids=["p"],receipt_sha256="r")}
        with patch("au_ree_v3.census_balance.publication_bound",return_value={"temporal_decision_id":"t"}):
            return list(resolve_balances(dict(project_id="p",cells=cells),context,survey,{},"2026-12-13",dict(documents=[])))

    def test_class_binding_rejects_conflicts(self):
        text=HEADER+"\n".join(LINES)
        self.assertEqual(len(self.options(text)),4)
        for bad in (text+"\n"+text,text.replace("TREO","TREO + Y"),text.replace("ppm","g/t"),"Ore Reserve\n"+text):
            with self.subTest(bad=bad):
                self.assertFalse(self.options(bad))
        for change in (dict(category="INDICATED_ONLY"),dict(value="101"),dict(badges=["OCR_UNCHECKED"])):
            self.assertFalse(self.options(text,**change))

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
