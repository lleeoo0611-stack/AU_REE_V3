"""Bind a measured/indicated partition or find a second, independently legible class row."""

from decimal import Decimal
import re

from .census_display_evidence import display_temporal
from .census_display_standard import entry
from .census_estimate_editions import ORE_PARTITION_SUM
from .census_resource_quantity_lanes import (CLASSIFIED_TREO_SUM, RESOURCE_MASS_CLASSES, classified_treo_subtotal,
                                             verify_printed_group)
from .normalization import reported_interval
from .observations import digest
from .resource_mass_column import classified_mass
from .researcher_resource_rules import LABEL, SCOPE, publication_bound

NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_ROW = re.compile(rf"^(Measured|Indicated|Inferred|Total)(?:\(\d\))? ({NUMBER})(?= |$)",re.I)
_INLINE = re.compile(rf"\b(Measured|Indicated|Inferred) (?:Mineral )?Resource of ({NUMBER}) *Mt (?:@|of|at) ({NUMBER}) *ppm TREO\b", re.I)
_UNSAFE = re.compile(r"\b(?:concentrate|reserve[s]?|equivalent|sensitivity|tailings|yield|feed)\b", re.I)


def partitions(lines):
    """Require exactly one contiguous, balanced class block under an ore mass header."""
    rows = [(i,x) for i,x in enumerate(lines) if x]
    for start in range(len(rows)-3):
        group = rows[start:start+4]
        matches = [_ROW.match(x) for _,x in group]
        if not all(matches):
            continue
        if [m[1].title() for m in matches] != list(RESOURCE_MASS_CLASSES):
            continue
        header = " ".join(x for _,x in rows[max(0,start-5):start])
        if not (re.search(r"\btonnes\b",header,re.I) and re.search(r"\b(Mt|million)\b",header,re.I)):
            continue
        if _UNSAFE.search(header) or re.search(r"\b(?:density|BD|depth)\b.*\btonnes\b",header,re.I):
            continue
        yield header, [(i,x,m[2]) for (i,x),m in zip(group,matches,strict=True)]
    text = " ".join(" ".join(lines).split())
    matches = list(_INLINE.finditer(text))
    if [m[1].title() for m in matches] == list(RESOURCE_MASS_CLASSES[:-1]):
        totals = list(re.finditer(rf"total Mineral Resource estimate of ({NUMBER}) *Mt\b",text,re.I))
        if len(totals)==1 and 0 < matches[0].start()-totals[0].start()<650 and matches[-1].end()-matches[0].start()<500:
            yield totals[0][0], [(None,m[0],m[2]) for m in matches]+[(None,totals[0][0],totals[0][1])]


def _combined(rows, header, mass):
    if mass:
        if not re.search(r"TREO\*? .{0,12}000 tonnes",header,re.I):
            return None
        if any(len(x.split())!=4 or not re.fullmatch(r"[0-9,]+",x.split()[-1]) for _,x,_ in rows):
            return None
        tokens = [x.split()[-1] for _,x,_ in rows]
        bounds = [tuple(v*1000 for v in reported_interval(n)) for n in tokens]
        return CLASSIFIED_TREO_SUM, classified_treo_subtotal(bounds), tokens
    tokens = [n for _,_,n in rows]
    verify_printed_group(tokens[-1],tokens[:-1],ceiling=None)
    values = tuple(format(x+y,"f") for x,y in zip(*(reported_interval(t) for t in tokens[:2]),strict=True))
    return ORE_PARTITION_SUM,values,tokens


def _selected_group(page, anchor, inferred):
    selected = anchor["evidence"]["quote"]
    if re.search(r"\bMineral Resources?\b", selected, re.I) and "\n" not in selected:
        return classified_mass(page, anchor, inferred)
    if anchor["statement_id"] != inferred.get("statement_id") or anchor.get("scope") != inferred.get("scope"):
        return
    groups = list(partitions([" ".join(line.split()) for line in page.splitlines()]))
    if len(groups)!=1:
        return
    header, rows = groups[0]
    if rows[2][1] in " ".join(inferred["evidence"]["quote"].split()) and " ".join(selected.split()) in " ".join(page.split()):
        return header, rows, None


def _indicated_offer(anchor, inferred, page, clock, survey):
    """Only retain a reported Indicated row. Do not subtract Inferred from Total."""
    source, witness = anchor["evidence"], inferred["evidence"]
    meta = witness.get("metadata", {})
    if (inferred.get("origin") != "AS_REPORTED_RESOURCE" or inferred.get("material") != "WHOLE_ORE"
            or inferred.get("unit") != "Mt" or inferred.get("raw_unit") != "Mt"
            or inferred.get("category") != "INFERRED_ONLY" or inferred.get("basis") not in ("", "ORE")
            or not anchor.get("scope") or "OCR_UNCHECKED" in inferred["badges"]
            or (anchor.get("statement_date") and inferred.get("statement_date")
                and anchor["statement_date"] != inferred["statement_date"])):
        return
    from .resource_display_layout import corroborated_indicated_mass, reviewed_indicated_predecessor
    lines = page.splitlines()
    try:
        if "classification_group" in meta:
            proof = reviewed_indicated_predecessor(lines, source["page"], witness, source)
            companion = proof["companion"]["subtotal"]
        elif ("class_label" in meta and anchor["scope"] == inferred["scope"]
              and anchor.get("statement_id") == inferred["statement_id"]):
            document = survey.document(source["sha256"])
            if not document or document.source_sha256 != source["sha256"]:
                return
            proof = corroborated_indicated_mass(document, witness, source, inferred["statement_date"])
            companion = proof["companion"]
        else:
            return
        raw = proof["subtotal"]
        value = raw["text"]
        point, low, high = reported_interval(value)
        if point <= 0 or companion["text"] != inferred["raw_value"] or companion["text"] != inferred["value"]:
            return
    except (ValueError, KeyError, IndexError):
        return
    details = dict(parent_scope=source, indicated_class=proof, inferred_witness=witness,
                   temporal_decision_id=clock["temporal_decision_id"], display_only=True)
    evidence = dict({**source, **clock}, metadata=details, locator=raw["locator"],
                    quote=" ".join(lines[raw["line"]-1].split()))
    item = entry(value, "AS_REPORTED_RESOURCE", evidence, unit="Mt", raw_unit="Mt", basis="ORE",
                 category="INDICATED_ONLY", material="WHOLE_ORE", scope=anchor["scope"],
                 statement_id=anchor["statement_id"], statement_date=inferred["statement_date"] or anchor["statement_date"],
                 native_precision=[str(low), str(high)])
    return dict(evidence, entry=item, candidate_value=value, rule_id=SCOPE, eligible_rule_set=[LABEL],
                blocking_reason="", read_method=["text_layer","table_structure"], source_role="ORIGINAL", attempt_result="LOCATED")


def class_subtotals(project,scope,survey,qualified,cutoff):
    cells = project["cells"]
    anchors = cells["mre_scope"]["entries"]
    inf = cells["inf_ore_mt"]["entries"]
    if len(inf)!=1 or inf[0].get("evidence_grade")=="OCR_UNCHECKED":
        return
    witness=inf[0]["evidence"]
    local=[a for a in anchors if all(a["evidence"].get(k)==witness.get(k) for k in ("sha256","page"))]
    if len(anchors)!=1 or not local:
        return
    anchor=local[0]
    if anchor.get("evidence_grade")=="OCR_UNCHECKED" or "OCR_UNCHECKED" in anchor.get("badges",()):
        return
    source = anchor["evidence"]
    h, pg = source.get("sha256"),source.get("page")
    if not pg or h not in scope or project["project_id"] not in scope[h]["project_ids"]:
        return
    clock = publication_bound(display_temporal(qualified,scope[h]),cutoff)
    if not clock or not anchor.get("statement_id") or not 1<=pg<=len(survey.pages(h)):
        return
    page = survey.pages(h)[pg-1]
    if not cells["mi_ore_mt"]["entries"]:
        if offer := _indicated_offer(anchor, inf[0], page, clock, survey):
            yield "mi_ore_mt", offer
            return
    bound = _selected_group(page, anchor, inf[0])
    if not bound:
        return
    header,rows,lane = bound
    if (inf[0]["unit"]!="Mt" or inf[0]["evidence"]["sha256"]!=h
            or inf[0]["evidence"]["page"]!=pg or inf[0]["category"]!="INFERRED_ONLY"
            or inf[0]["value"].replace(",","")!=rows[2][2].replace(",","")):
        return
    for field,mass in (("mi_ore_mt",False),("mi_treo_kt",True)):
        if cells[field]["entries"] or (lane and mass):
            continue
        try:
            result = _combined(rows,header,mass)
        except ValueError:
            return
        if result:
            offer = _subtotal(result,source,clock,anchor,rows,header,mass)
            if lane:
                offer["entry"]["evidence"]["metadata"]["mass_column"] = lane
            yield field, offer


def _subtotal(result,source,clock,anchor,rows,header,mass):
    formula,(value,low,high),tokens = result
    page=source["page"]
    operands=[]
    for label,(line,quote,_),raw in zip(RESOURCE_MASS_CLASSES,rows,tokens,strict=True):
        locator=f"PDF page {page}, "+(f"line {line+1}" if line is not None else label)
        proof={**source,**clock,"quote":quote,"locator":locator}
        operands.append(dict(species=label,evidence=proof,value=str(int(raw.replace(",",""))*1000) if mass else raw,printed_value=raw,unit="t" if mass else formula["unit"]))
    proof=dict(operands[0]["evidence"],metadata=dict(formula=formula["expression"],formula_id=formula["id"],
        formula_sha256=digest(formula),operands=operands[:2],partition=operands,rounding_interval=[low,high],
        header=header,temporal_decision_id=clock["temporal_decision_id"]))
    item=entry(value,"DISPLAY_DERIVATION",proof,unit=formula["unit"],raw_unit=formula["unit"],
               statement_id=anchor["statement_id"],statement_date=anchor["statement_date"],scope=anchor["scope"] or anchor["value"],
               material="WHOLE_ORE",category="MEASURED_INDICATED_TOTAL",basis="TREO" if mass else "ORE",badges=["CALCULATED"])
    return dict(proof, entry=item, candidate_value=value,rule_id=SCOPE,eligible_rule_set=[LABEL],blocking_reason="",
                read_method=["text_layer","table_structure"],source_role="ORIGINAL",attempt_result="LOCATED")


def joint_row(ore,grade,survey):
    """Both quantities must be printed together. Cross-page joins never multiply disjoint sightings."""
    if (ore["unit"],ore["raw_unit"],grade["unit"],grade["basis"]) != ("Mt","Mt","ppm","TREO"):
        return
    if ore["category"]!=grade["category"] or ore["category"] not in {"INDICATED_ONLY","INFERRED_ONLY"}:
        return
    if any(x["origin"]!="AS_REPORTED_RESOURCE" for x in (ore,grade)):
        return
    label = ore["category"].split("_")[0].title()
    a,b = (x["evidence"] for x in (ore,grade))
    same_statement = ore["statement_id"] and ore["statement_id"]==grade["statement_id"]
    cutoffs={str(e.get("metadata",{}).get("cutoff")) for e in (a,b) if e.get("metadata",{}).get("cutoff")}
    if len(cutoffs)>1 or (not same_statement and a["sha256"]!=b["sha256"]):
        return
    for source in (a,b):
        h,page = source["sha256"],source["page"]
        if not h or not page or page < 1 or page > len(survey.pages(h)):
            continue
        lines = [" ".join(x.split()) for x in survey.pages(h)[page-1].splitlines()]
        matches = _joint_candidates(lines,label,ore["raw_value"],grade["raw_value"])
        if len(matches)==1:
            quote,header=matches[0]
            yield source,quote,header


def _additional_lanes(line, header, label, ore, grade):
    fields=line.split()
    if (line.startswith("ALL "+label+" ") and len(fields)>=7 and fields[4].endswith("%")
            and "Resource Density Tonnes" in header and "TREO1- Total" in header
            and "(Mt) (ppm) (ppm)" in header and "Ce-O2" in header):
        return fields[3]==ore and fields[6]==grade
    if ("Resource Million TREO " in header and "Category Tonnes ppm" in header
            and "depth base thickness" in header and len(fields)>6):
        return fields[1]==ore and fields[5]==grade
    return False


def _joint_candidates(lines,label,ore,grade):
    text=" ".join(" ".join(lines).split())
    rows=[(m[0],m[0]) for m in _INLINE.finditer(text) if (m[1].title(),m[2],m[3])==(label,ore,grade)]
    for i,line in enumerate(lines):
        if not (line.startswith(label+" "+ore+" ") or line.startswith("ALL "+label+" ")):
            continue
        preceding=[x for x in lines[:i] if x][-15:]
        start=max((j for j,x in enumerate(preceding) if re.match(r"Table [0-9]",x,re.I)),default=0)
        header=" ".join(preceding[start:])
        if _UNSAFE.search(header):
            continue
        if _additional_lanes(line, header, label, ore, grade):
            rows.append((line,header))
            continue
        if not re.search(r"\b(?:JORC|Classification)\b",header,re.I):
            continue
        if not re.search(r"\bMt\b",header) or "ppm" not in header:
            continue
        parts=line.split()
        first = (parts[2]==grade and re.search(r"Tonnes (?:\(Mt\) )?TREO (?![-+])",header))
        last = "In-Situ Grades" in header and parts[-1]==grade and re.search(r"TREO Category Mt .*% TREO ppm\b",header)
        if first or last:
            rows.append((line,header))
    return rows


def bind_pair(items,context):
    pid,scope,survey,qualified,cutoff=context
    ore,grade=items
    if any(x.get("evidence_grade")=="OCR_UNCHECKED" or "OCR_UNCHECKED" in x["badges"] for x in items):
        return
    if any(not (v.get("material")=="WHOLE_ORE" or v.get("material","").startswith("材料未另註")) for v in items):
        return
    for source,quote,header in joint_row(ore,grade,survey):
        h=source["sha256"]
        if h not in scope or pid not in scope[h]["project_ids"]:
            continue
        clock=publication_bound(display_temporal(qualified,scope[h]),cutoff)
        if not clock or not survey.witness(h,source["page"],quote):
            continue
        primary=ore if source is ore["evidence"] else grade
        if not primary["scope"] or not primary["statement_id"]:
            continue
        meta=dict(source.get("metadata",{}),column_header=header,original_inputs=[x["evidence"] for x in items],
                  temporal_decision_id=clock["temporal_decision_id"])
        evidence=dict(source,**clock,quote=quote,metadata=meta,locator=f"PDF page {source['page']}, {ore['category']} Mt / ppm")
        return [dict(v,statement_id=primary["statement_id"],scope=primary["scope"],statement_date=primary["statement_date"],
                     material="WHOLE_ORE",evidence=evidence) for v in items]


def oxide_panel(items, survey):
    """Identify the denominator from an explicit panel heading or a linked THM footnote."""
    first=items[0]
    proof=first["evidence"]
    if any(x["evidence"].get("sha256")!=proof["sha256"] or x["evidence"].get("page")!=proof["page"] for x in items):
        return
    if not proof.get("sha256") or len({v["material"] for v in items})!=1:
        return
    pages=survey.pages(proof["sha256"])
    if not proof.get("page") or not 1<=proof["page"]<=len(pages):
        return
    text=" ".join(pages[proof["page"]-1].split())
    if first["unit"]=="%（組成）":
        anchor=re.search(r"Ratio of rare earth oxide elements contained in the monazite and xenotime\.",text,re.I)
        if anchor and "Total 100%" in text and all(v["basis"] in v["evidence"]["quote"] for v in items):
            return "MINERAL_DISTRIBUTION",anchor[0]
    if not first["material"].startswith("材料未另註"):
        return
    if first["unit"]=="%" and "In-Situ TREO Grade" in text:
        m=re.search(r"In-Situ TREO Grade is calculated by THM Grade \([\d.]+%\) multiplied by TREO Grade \(([\d.]+)%\)",text,re.I)
        if (m and re.fullmatch(NUMBER,proof["quote"].split()[-1]) and
                Decimal(proof["quote"].split()[-1])==Decimal(m[1]) and "Rare Earth Oxides Mineral Resource" in text):
            return "HEAVY_MINERAL",m[0]
    if first["unit"]=="ppm" and "Mineral Resource" in text:
        linked=re.search(r"Mt g/cm3 ppm ppm %TREO (?:ppm ){5}ppm",text)
        if (linked and proof["quote"].startswith("Total ") and "Mineral Material BD TREO" in text
                and all(x["evidence"]["quote"]==proof["quote"] for x in items)):
            return "WHOLE_ORE",linked[0]
        series=re.search(r"REOs in weathered saprolitic regolith\..{1,450}class \(ppm\) \(ppm\) \(ppm\)",text)
        if series and proof["quote"].startswith("All Inferred "):
            return "WHOLE_ORE",series[0]
    if first["unit"]=="ppm" and re.search(r"Tonnes TREO\*? Pr6O11 Nd2O3 Dy2O3 Tb4O7",text):
        m=re.search(r"\(Mt\) \(ppm\) ppm ppm ppm ppm",text)
        if m and proof["quote"].startswith("TOTAL ") and "Mineral Resource" in text and not re.search(r"concentrate|% of HM",text[max(0,text.index(m[0])-100):m.end()+120],re.I):
            return "WHOLE_ORE",m[0]
