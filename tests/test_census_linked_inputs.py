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

    def test_multi_project_mining_schedule_preserves_physical_rows(self):
        from au_ree_v3.census_field_binding import resolve_binding
        body = "E10/1001 Peer Granted\nE10/1002   Summit  Granted\nE10/1003 Peer Pending"
        project = SimpleNamespace(name="Summit REE Project", project_id="P")
        bound = []
        for field, line, quote, prior in paragraphs(body, ["tenements"]):
            match, _ = resolve_binding(field, quote, prior + " " + quote, project,
                                       {"project_ids":["P"]}, "2026-01-01")
            if match:
                bound.append((line, match["tenement_codes"], quote))
        self.assertEqual(bound, [(2, ["E10/1002"], "E10/1002 Summit Granted")])

    def test_transitive_holdout(self):
        records=[dict(pid=i,sha=h,family=f) for i,h,f in
                 [("P","a","A"),("P","b","B"),("Q","c","B"),("R","d","D"),("S","e","E")]]
        folds=grouped_folds(records,dict(P={"I"},Q={"II"},R={"II"},S={"III"}))
        self.assertEqual(len({folds[k] for k in "abcd"}),1)
        self.assertNotEqual(folds["a"],folds["e"])


def _semantic_check(item, quote):
    """Independent publication, reproduced class rows and explicit denominator checks."""
    evidence=item["evidence"]
    meta=evidence.get("metadata",{})
    link=meta.get("statement_link")
    if not link:
        return
    if "target_caption" in link:
        anchor=meta["statement_anchor"]
        assert anchor["sha256"] == link["sha256"] == evidence["sha256"]
        assert link["target_page"] == evidence["page"] and link["anchor_page"] == anchor["page"]
        assert link["target_page"] != link["anchor_page"]
        quote(anchor)
        for value in ("heading", "row", "target_caption"):
            quote(dict(evidence, quote=link[value]))
        assert meta["column_binding"]["value"] == item["raw_value"]
        return
    selected=link["selected"]
    quote(selected)
    assert link["selected_clock"] and item["statement_id"]==(link["selected_id"] or link["source_id"])
    assert meta["temporal_decision_id"] and evidence["temporal_check"]["status"]=="ELIGIBLE"
    assert item["basis"]=="TREO" and item.get("evidence_grade")!="OCR_UNCHECKED"
    rows=meta["control_rows"]
    assert set(rows)=={"Measured","Indicated","Inferred","Total"}
    assert "TREO" in meta["header"] and ("Mt" in meta["header"] or "Million" in meta["header"])
    for name,(line,mass,grade) in rows.items():
        assert line.lower().startswith(name.lower())
        assert mass in line.split() and grade in line.split()
        quote(dict(evidence,quote=line))
    if link["match"]=="bound_class_partition":
        assert (selected["sha256"],selected["page"])==(evidence["sha256"],evidence["page"])
        quote(link["material_anchor"])
    else:
        assert selected["sha256"]!=evidence["sha256"] and len(link["signature"])==3
        for line,_,_ in rows.values():
            quote(dict(selected,quote=line),fold=True)
    if meta.get("direct_quote"):
        assert item["category"]=="INFERRED_ONLY" and item["value"]==rows["Inferred"][2]
    else:
        assert item["material"]=="WHOLE_ORE"
        assert [v["category"] for v in meta["operands"]]==["Measured","Measured","Indicated","Indicated"]
        assert [v["value"] for v in meta["operands"]]==list(rows["Measured"][1:])+list(rows["Indicated"][1:])


def _check_hm_classes(item,meta,quote,number):
    e=item["evidence"]
    assert item["category"]=="MEASURED_INDICATED_TOTAL" and item["material"]=="WHOLE_ORE" and item["basis"]=="TREO"
    assert [x[0] for x in meta["class_proofs"]]==["Measured","Indicated","Inferred","Total"]
    masses,tonnes=[],[]
    for label,mt,line,cert in meta["class_proofs"]:
        assert cert["source_sha256"]==e["sha256"] and cert["scope"]==item["scope"]
        quote(dict(e,quote=line))
        quote(dict(e,quote=cert["material_witness"]["quote"]))
        assert line.split()[:2]==[label,mt] and cert["grade_unit"]=="%"
        assert cert["grade_header"]["text"]=="TREO" and "HM" in cert["grade_denominator_header"]["text"]
        assert cert["grade_value"]["line"]==cert["hm_value"]["line"]
        assert cert["grade_value"]["start_column"]>cert["hm_value"]["end_column"]
        hm,treo=cert["heavy_mineral_percent"],cert["grade_token"]
        assert hm in line.split() and treo in line.split()
        tonnes.append(number(mt))
        masses.append(number(mt)*number(hm)*number(treo)/10)
    assert sum(tonnes[:3])==tonnes[3]
    mass=sum(masses[:2])
    if item["unit"]=="kt":
        return mass
    assert item["unit"]=="%"
    exact=mass/(sum(tonnes[:2])*10)
    places=len(item["value"].partition(".")[2])
    return Fraction(round(exact*10**places),10**places)


def _verify_pdf_rails(pdf, lane):
    """Second reader, independent of layout offsets. Ignore vertical margin watermarks."""
    import pymupdf

    assert sha256(pdf).hexdigest() == lane["sha256"]
    with pymupdf.open(stream=pdf, filetype="pdf") as original:
        sheet = original[lane["page"] - 1].get_textpage()
        horizontal = {(block["number"], j) for block in sheet.extractDICT()["blocks"]
                      for j, line in enumerate(block.get("lines", [])) if tuple(line["dir"]) == (1., 0.)}
        words = [w for w in sheet.extractWORDS() if tuple(w[5:7]) in horizontal]
    sequences = [[]]
    for label, token in zip(("Measured", "Indicated", "Inferred", "Total"), lane["values"], strict=True):
        matches = []
        for word in words:
            if word[4] != token["text"]:
                continue
            y = (word[1]+word[3])/2
            row = sorted(w for w in words if w[1] < y < w[3])
            if len(row) >= 2 and row[0][4].casefold() == label.casefold() and row[1] == word:
                matches.append(word[:4])
        sequences = [seq + [box] for seq in sequences for box in matches
                     if not seq or (seq[-1][1] < box[1] and box[1] - seq[0][1] <= 100
                                    and min(x[2] for x in seq+[box]) > max(x[0] for x in seq+[box]))]
    assert len(sequences) == 1, (lane["sha256"], lane["page"], "ambiguous or missing class alignment")


def _check_mass_column(project, item, lines):
    """Verify original PDF character offsets and rounded totals without the binder or Decimal."""
    evidence = item["evidence"]
    meta = evidence["metadata"]
    lane = meta["mass_column"]
    cells = project["cells"]
    [caption] = cells["mre_scope"]["entries"]
    [inferred] = cells["inf_ore_mt"]["entries"]
    assert lane["statement_id"] == item["statement_id"] == caption["statement_id"]
    assert lane["witness_statement_id"] == inferred["statement_id"]
    assert item["category"] == "MEASURED_INDICATED_TOTAL" and item["material"] == "WHOLE_ORE"
    assert item["unit"] == "Mt" and item["basis"] == "ORE"
    assert evidence["temporal_check"]["status"] == "ELIGIBLE"
    h, page = lane["sha256"], lane["page"]
    for source in [evidence, caption["evidence"], inferred["evidence"]]:
        assert (h, page) == (source["sha256"], source["page"])
    rows = lines[h, page]
    normalized = [" ".join(line.split()) for line in rows]
    assert normalized.count(lane["caption"]) == 1
    assert normalized[lane["caption_line"]-1] == lane["caption"] == " ".join(caption["evidence"]["quote"].split())
    unit = lane["unit"]
    for span in [unit, *lane["labels"], *lane["values"]]:
        assert span["physical_page"] == page and span["line"] > lane["caption_line"]
        assert rows[span["line"]-1][span["start_column"]-1:span["end_column"]] == span["text"]
        assert span["start_column"] <= unit["end_column"] and unit["start_column"] <= span["end_column"]
    assert unit["text"].lower().strip("()") in ("mt","million")
    assert [l["text"].lower() for l in lane["labels"]] and all(
        l["text"].lower().rstrip("0123456789") in {"tonnes","tonne","material","ore","tonnage"} for l in lane["labels"])
    numbers, errors = [], []
    for label, span, operand in zip(["Measured","Indicated","Inferred","Total"],
                                    lane["values"],meta["partition"],strict=True):
        row = normalized[span["line"]-1]
        assert row == operand["evidence"]["quote"]
        assert row.split()[:2] == [label, span["text"]] and span["text"] == operand["printed_value"]
        numbers.append(Fraction(span["text"].replace(",","")))
        errors.append(Fraction(1,2*10**len(span["text"].partition(".")[2])))
    assert " ".join(inferred["evidence"]["quote"].split()) == normalized[lane["values"][2]["line"]-1]
    assert Fraction(inferred["value"].replace(",","")) == numbers[2]
    assert abs(sum(numbers[:3])-numbers[3]) <= sum(errors)
    assert Fraction(item["value"]) == sum(numbers[:2])
    assert list(map(Fraction,meta["rounding_interval"])) == [
        sum(numbers[:2])+sign*sum(errors[:2]) for sign in (-1,1)]


def _check_government_feature(store, project, item):
    """Locate a single physical feature and reproject independently with GDAL."""
    evidence = item["evidence"]
    body = (store/"objects"/evidence["sha256"]).read_bytes()
    assert sha256(body).hexdigest() == evidence["sha256"]
    key = evidence["locator"].removeprefix("feature=")
    feature, = (x for x in json.loads(body)["features"]
                if str(x["attributes"].get("site_code") or x["attributes"]["objectid"]) == key)
    reported = json.loads(evidence["quote"])
    assert reported["native_geometry"] == feature["geometry"] == item["native_coordinates"]
    assert reported["role"] in {"OFFICIAL_DEPOSIT_POINT", "OFFICIAL_MINE_POINT"}
    if site := item.get("statement_site"):
        anchor, = project["cells"]["mre_scope"]["entries"]
        assert site["scope"] == anchor["value"] and site["sha256"] == anchor["evidence"]["sha256"]
        assert site["name"] in project["name"].casefold() and site["name"] in anchor["value"].casefold()
        attrs = feature["attributes"]
        assert site["state"] == attrs.get("state","WA")
        assert site["name"] in [(attrs.get(k) or "").casefold() for k in ("projectname","site_title","short_name")]
    pt = feature["geometry"]
    result = subprocess.check_output(["gdaltransform", "-s_srs", reported["native_crs"], "-t_srs", "EPSG:4326"],
                                     text=True, input=f"{pt['x']} {pt['y']}\n").split()
    lat, lon = map(float, item["value"].split(","))
    assert abs(float(result[0])-lon)<1e-6 and abs(float(result[1])-lat)<1e-6


def _check_indicated(item, quote, layout):
    proof = item["evidence"]
    meta = proof["metadata"]
    group = meta["indicated_class"]
    assert item["category"] == "INDICATED_ONLY" and item["unit"] == "Mt" and meta["display_only"]
    assert proof["temporal_check"]["status"] == "ELIGIBLE"
    rows = layout[proof["sha256"], proof["page"]]
    def check(span):
        assert rows[span["line"]-1][span["start_column"]-1:span["end_column"]] == span["text"]
    check(group["classification"])
    assert group["classification"]["text"].casefold() == "indicated"
    check(group["subtotal"])
    assert group["subtotal"]["text"] == item["value"]
    if "restatement" in group:
        quote(dict(proof, **group["restatement"]))
        assert item["value"] + " Mt Indicated" in group["restatement"]["quote"]
        assert group["selected_cutoff"]["metadata"]["cutoff"]["analyte"] in group["restatement"]["quote"]
    else:
        for part in group["components"]:
            check(part)
        values = [Fraction(x["text"]) for x in group["components"]]
        assert abs(sum(values) - Fraction(item["value"])) <= Fraction(len(values)+1, 2)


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
    texts,writes,lines,layout={},Counter(),{},{}

    def quote(e,fold=False):
        h,page=e["sha256"],e["page"]
        if (h,page) not in texts:
            pdf=(store/"objects"/h).read_bytes()
            assert sha256(pdf).hexdigest()==h
            body=subprocess.check_output(["pdftotext","-layout","-f",str(page),"-l",str(page),"-","-"],input=pdf)
            layout[h,page]=body.decode().splitlines()
            lines[h,page]=[" ".join(line.split()) for line in body.decode().splitlines()]
            texts[h,page]=" ".join(body.decode().split())
        literal,body=" ".join(e["quote"].split()),texts[h,page]
        if e.get("locator", "").startswith(f"PDF page {page}, bounding box "):
            x,y,x2,y2 = map(float,e["locator"].split("bounding box ")[1].split(", "))
            box = ["-x", str(int(x)-1), "-y", str(int(y)-1), "-W", str(int(x2-x)+2), "-H", str(int(y2-y)+2)]
            body = " ".join(subprocess.check_output(["pdftotext","-layout","-f",str(page),"-l",str(page),
                                                     *box,str(store/"objects"/h),"-"]).decode().split())
        if fold:
            literal,body=literal.lower(),body.lower()
        assert literal and literal in body,(h,page,e["quote"])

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
                if f=="coordinates" and e.get("metadata",{}).get("availability_basis") == "GOV_LAYER_REQUERY":
                    _check_government_feature(store, project, item)
                    writes[f] += 1
                    continue
                quote(e)
                if f=="mi_ore_mt" and e.get("metadata", {}).get("indicated_class"):
                    _check_indicated(item, quote, layout)
                if f=="tenements" and item.get("title_witnesses"):
                    assert sorted(item["title_witnesses"])==item["tenement_codes"]
                    for number_id,witnesses in item["title_witnesses"].items():
                        assert witnesses
                        for witness in witnesses:
                            quote(dict(e,**witness))
                            physical=lines[e["sha256"],witness["page"]]
                            literal=" ".join(witness["quote"].split())
                            assert literal in physical and number_id in literal.replace(" ","").upper()
                if f == "mi_ore_mt" and item["origin"] == "DISPLAY_DERIVATION":
                    _check_mass_column(project, item, layout)
                    _verify_pdf_rails((store/"objects"/e["sha256"]).read_bytes(), e["metadata"]["mass_column"])
                _semantic_check(item,quote)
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
                elif meta.get("formula_id","").startswith("census-hm-classes-"):
                    n=_check_hm_classes(item,meta,quote,number)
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
