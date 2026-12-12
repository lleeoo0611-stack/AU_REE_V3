from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_class_lanes import class_subtotals, partitions
from au_ree_v3.census_linked_inputs import paragraphs
from au_ree_v3.census_recalculation import resolved_calculation
from au_ree_v3.census_display_standard import entry
from au_ree_v3.evidence_learning import grouped_folds


class EvidenceLinks(unittest.TestCase):
    def setUp(self):
        self.pages=["Inferred Mineral Resource of 12 Mt at 300 ppm TREO", "Inferred 300 ppm TREO"]
        self.survey=SimpleNamespace(pages=lambda h:self.pages,
            witness=lambda h,p,q:q in self.pages[p-1])
        self.context=("P", {"h":dict(project_ids=["P"],receipt_sha256="r")},self.survey,{},"2026-12-12")
        for module in ("census_class_lanes","census_recalculation"):
            clock=patch("au_ree_v3."+module+".publication_bound",return_value={"temporal_decision_id":"t"})
            self.addCleanup(clock.stop)
            clock.start()

    def item(self, n, unit, page):
        proof=dict(sha256="h",page=page,locator="line 1",quote=self.pages[page-1])
        return entry(n,"AS_REPORTED_RESOURCE",proof,unit=unit,raw_unit=unit,basis="TREO",
                     category="INFERRED_ONLY",material="WHOLE_ORE",statement_id="a",scope="P")

    def test_cross_page_requires_one_full_restatement(self):
        ore, grade=self.item("12","Mt",1),self.item("300","ppm",2)
        result, proof, _=resolved_calculation("inf_treo_kt",[ore,grade],self.context)
        self.assertEqual(Fraction(result),Fraction(36,10))
        operands=proof["metadata"]["operands"]
        self.assertEqual([p["evidence"]["page"] for p in operands],[1,1])
        for change in ({"material":"CONCENTRATE"},{"category":"INDICATED_ONLY"},{"basis":"TREO-Ce"},
                       {"badges":["OCR_UNCHECKED"]},{"raw_unit":"%"}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                resolved_calculation("inf_treo_kt",[ore,grade|change],self.context)
        self.pages[0]="Inferred Mineral Resource of 12 Mt"
        with self.assertRaises(ValueError):
            resolved_calculation("inf_treo_kt",[ore,grade],self.context)

    def test_heavy_mineral_percentages_are_not_whole_ore(self):
        self.pages[0]=("Rare Earth Oxides Mineral Resource\nInferred 0.2 0.3 2.0\n"
                       "In-Situ TREO Grade is calculated by THM Grade (3%) multiplied by TREO Grade (2.00%)")
        items=[self.item(v,"%",1)|{"basis":species,"material":"材料未另註"}
               for v,species in (("0.2","Nd2O3"),("0.3","Pr6O11"))]
        for x in items:
            x["evidence"]["quote"]="Inferred 0.2 0.3 2.0"
        result,proof,extra=resolved_calculation("ndpr",items,self.context)
        self.assertEqual((result,extra["material"]),("0.5","HEAVY_MINERAL"))
        self.assertIn("THM Grade",proof["metadata"]["denominator_evidence"])
        self.pages[0]=self.pages[0].replace("2.00%","4.00%")
        with self.assertRaises(ValueError):
            resolved_calculation("ndpr",items,self.context)

    def test_repeated_values_do_not_override_conflicting_cutoffs(self):
        ore, grade=self.item("12","Mt",1),self.item("300","ppm",2)
        ore["evidence"]["metadata"]={"cutoff":"300 ppm"}
        grade["evidence"]["metadata"]={"cutoff":"200 ppm"}
        with self.assertRaises(ValueError):
            resolved_calculation("inf_treo_kt",[ore,grade],self.context)

    def test_only_balanced_ore_partition_enters_mi(self):
        self.pages[0]="Resource tonnes (Mt)\nMeasured 4\nIndicated 6\nInferred 2\nTotal 12"
        anchor=self.item("12","Mt",1)
        project=dict(project_id="P",cells=dict(mre_scope=dict(entries=[anchor]),
            inf_ore_mt=dict(entries=[self.item("2","Mt",1)]),mi_ore_mt=dict(entries=[]),mi_treo_kt=dict(entries=[])))
        results=lambda:list(class_subtotals(project,*self.context[1:]))
        self.assertEqual(results()[0][1]["entry"]["value"], "10")
        self.pages[0]=self.pages[0].replace("Total 12","Total 23")
        self.assertFalse(results())
        for label in ("Reserves", "Concentrate", "Sensitivity"):
            self.assertFalse(list(partitions(self.pages[0].replace("Resource", label).splitlines())))

    def test_paragraph_boundary(self):
        snippets=list(paragraphs("Previous sentence.\nThe company released its\nfeasibility study results.\nOther project.",
                                 ["latest_study"]))
        self.assertEqual(snippets[0][2],"The company released its feasibility study results.")

    def test_transitive_holdout(self):
        records=[dict(pid=i,sha=h,family=f) for i,h,f in
                 [("P","a","A"),("P","b","B"),("Q","c","B"),("R","d","D"),("S","e","E")]]
        folds=grouped_folds(records,dict(P={"I"},Q={"II"},R={"II"},S={"III"}))
        self.assertEqual(len({folds[k] for k in "abcd"}),1)
        self.assertNotEqual(folds["a"],folds["e"])


def audit_links(store, previous, output):
    """Independent rational arithmetic and exact PDF readback for a continuation."""
    def load(folder,name):
        body=(folder/name).read_bytes()
        assert sha256(body).hexdigest()==json.loads((folder/"manifest.json").read_bytes())["artifacts"][name]
        return body
    parent,child=[json.loads(load(path,"census.json")) for path in (previous,output)]
    assert load(previous,"formal_verification.csv")==load(output,"formal_verification.csv")
    assert parent["science"]==child["science"]
    ledger=json.loads(gzip.decompress(load(output,"census_field_binding_loop.json.gz")))
    old={p["project_id"]:p["cells"] for p in parent["projects"]}
    texts,writes={},Counter()

    def quote(e):
        h,page=e["sha256"],e["page"]
        if (h,page) not in texts:
            pdf=(store/"objects"/h).read_bytes()
            assert sha256(pdf).hexdigest()==h
            body=subprocess.check_output(["pdftotext","-layout","-f",str(page),"-l",str(page),"-","-"],input=pdf)
            texts[h,page]=" ".join(body.decode().split())
        assert e["quote"] and " ".join(e["quote"].split()) in texts[h,page],(h,page,e["quote"])

    number=lambda v:Fraction(v.replace(",",""))
    for project in child["projects"]:
        pid=project["project_id"]
        history=ledger["project_reviews"][pid]["calculation_history"]
        assert len(history)==len(ledger["iterations"]) and all(len(x)==6 for x in history)
        for f,cell in project["cells"].items():
            if old[pid][f]["status"] in ("PRESENT","NOT_APPLICABLE"):
                assert cell==old[pid][f]
                continue
            if cell["status"]=="NOT_APPLICABLE":
                quote(cell["applicability_evidence"])
            for item in cell["entries"]:
                e=item["evidence"]
                quote(e)
                writes[f]+=1
                if item["origin"]!="DISPLAY_DERIVATION":
                    continue
                meta=e["metadata"]
                parts=meta["operands"]
                for x in meta.get("partition",parts):
                    quote(x["evidence"])
                    assert x.get("printed_value",x["value"]) in x["evidence"]["quote"]
                values=[number(x["value"]) for x in parts]
                if meta.get("formula_id","").startswith("census-class-balance-"):
                    assert len(parts) in (2,4)
                    assert all(x["unit"]=="Mt" for x in parts[::2])
                    factor={"%":10,"ppm":Fraction(1,1000)}[parts[1]["unit"]]
                    assert all(x["unit"]==parts[1]["unit"] for x in parts[1::2])
                    weighted=sum(a*b for a,b in zip(values[::2],values[1::2],strict=True))
                    if f.endswith("_kt"):
                        n=weighted*factor
                    else:
                        exact=weighted/sum(values[::2])
                        precision=number(meta["quantum"])
                        n=round(exact/precision)*precision
                        lo,hi=map(number,meta["rounding_interval"])
                        assert lo<=exact<=hi
                    for row in meta["control_rows"].values():
                        quote(dict(e,quote=row[0]))
                elif meta.get("formula_id")=="class-hm-treo-contained-v1":
                    assert [x["unit"] for x in parts]==["Mt","%","%"]
                    n=values[0]*values[1]*values[2]/10
                elif "partition" in meta:
                    assert [x["species"] for x in parts]==["Measured","Indicated"]
                    n=sum(values)/(1000 if f.endswith("_kt") else 1)
                elif f.endswith("_kt"):
                    assert [x["unit"] for x in parts]==["Mt","ppm"]
                    n=values[0]*values[1]/1000
                else:
                    assert len(values)==(4 if f=="magnet_reo" else 2)
                    n=sum(values)
                low,high=map(number,meta["rounding_interval"])
                assert low<=n<=high and number(item["value"])==n,(pid,f,n)
    return dict(projects=len(old),pages=len(texts),sources=len({k for k,p in texts}),writes=writes)


if __name__=="__main__":
    import sys
    print(json.dumps(audit_links(*map(Path,sys.argv[1:])),sort_keys=True))
