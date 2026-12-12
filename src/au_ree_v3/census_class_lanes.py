"""Bind a measured/indicated partition or find a second, independently legible class row."""

import re

from .census_display_evidence import display_temporal
from .census_display_standard import entry
from .census_estimate_editions import ORE_PARTITION_SUM
from .census_resource_quantity_lanes import (CLASSIFIED_TREO_SUM, RESOURCE_MASS_CLASSES, classified_treo_subtotal,
                                             verify_printed_group)
from .normalization import reported_interval
from .observations import digest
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
    text = " ".join(lines)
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


def class_subtotals(project,scope,survey,qualified,cutoff):
    cells = project["cells"]
    anchors = cells["mre_scope"]["entries"]
    if len(anchors)!=1:
        return
    anchor = anchors[0]
    source = anchor["evidence"]
    h, pg = source.get("sha256"),source.get("page")
    if not pg or h not in scope or project["project_id"] not in scope[h]["project_ids"]:
        return
    clock = publication_bound(display_temporal(qualified,scope[h]),cutoff)
    if not clock or not anchor.get("statement_id") or not 1<=pg<=len(survey.pages(h)):
        return
    lines = [" ".join(line.split()) for line in survey.pages(h)[pg-1].splitlines()]
    groups = list(partitions(lines))
    if len(groups)!=1:
        return
    header,rows = groups[0]
    inf = cells["inf_ore_mt"]["entries"]
    if (len(inf)!=1 or inf[0]["unit"]!="Mt" or inf[0]["evidence"]["sha256"]!=h
            or inf[0]["evidence"]["page"]!=pg or inf[0]["category"]!="INFERRED_ONLY"
            or inf[0]["value"].replace(",","")!=rows[2][2].replace(",","")):
        return
    for field,mass in (("mi_ore_mt",False),("mi_treo_kt",True)):
        if cells[field]["entries"]:
            continue
        try:
            result = _combined(rows,header,mass)
        except ValueError:
            return
        if result:
            yield field, _subtotal(result,source,clock,anchor,rows,header,mass)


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
    if not same_statement and a["sha256"]!=b["sha256"]:
        return
    for source in (a,b):
        h,page = source["sha256"],source["page"]
        if not page or page < 1 or page > len(survey.pages(h)):
            continue
        lines = [" ".join(x.split()) for x in survey.pages(h)[page-1].splitlines()]
        matches = _joint_candidates(lines,label,ore["raw_value"],grade["raw_value"])
        if len(matches)==1:
            quote,header=matches[0]
            yield source,quote,header


def _joint_candidates(lines,label,ore,grade):
    text=" ".join(" ".join(lines).split())
    rows=[(m[0],m[0]) for m in _INLINE.finditer(text) if (m[1].title(),m[2],m[3])==(label,ore,grade)]
    for i,line in enumerate(lines):
        if not line.startswith(label+" "+ore+" "):
            continue
        header=" ".join(" ".join(lines[max(0,i-9):i]).split())
        if _UNSAFE.search(header) or not re.search(r"\b(?:JORC|Classification)\b",header,re.I):
            continue
        if not re.search(r"\bMt\b",header) or "ppm" not in header:
            continue
        parts=line.split()
        first = (parts[2]==grade and re.search(r"Tonnes (?:\(Mt\) )?TREO (?![-+])",header))
        last = parts[-1]==grade and re.search(r"TREO Category Mt .*% TREO ppm\b",header)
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
        if m and proof["quote"].endswith(" "+m[1]) and "Rare Earth Oxides Mineral Resource" in text:
            return "HEAVY_MINERAL",m[0]
    if first["unit"]=="ppm" and re.search(r"Tonnes TREO\*? Pr6O11 Nd2O3 Dy2O3 Tb4O7",text):
        m=re.search(r"\(Mt\) \(ppm\) ppm ppm ppm ppm",text)
        if m and proof["quote"].startswith("TOTAL ") and "Mineral Resource" in text and not re.search(r"concentrate|% of HM",text,re.I):
            return "WHOLE_ORE",m[0]
