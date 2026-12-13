"""Read an anchored resource class block. Never infer grade from mixed statements."""
from collections import defaultdict
from decimal import Decimal, localcontext
import re
import unicodedata

from .census_class_lanes import NUMBER
from .census_display_evidence import display_temporal
from .census_resource_quantity_lanes import grade_weight_envelope, verify_printed_group
from .census_statement_link import checked_page, link_statement
from .normalization import reported_interval
from .observations import digest
from .researcher_resource_rules import publication_bound
from .resource_basis import replay_heavy_mineral_evidence

LABELS=("Measured","Indicated","Inferred","Total")
ROW=re.compile(r"^(Measured|Indicated|Inferred|Totals?)\s+("+NUMBER+r")\s",re.I)
INLINE=re.compile(r"\b(Measured|Indicated|Inferred) Mineral Resource of ("+NUMBER+r") Mt @ ("+NUMBER+r") ppm TREO\b",re.I)
FORMULAS={
    "grade": "sum(ore_Mt * TREO_grade) / sum(ore_Mt)",
    "kt": "sum(ore_Mt * TREO_grade * scale_to_kt)",
    "inverse": "TREO_kt / ore_Mt / scale_to_kt",
}
SCALE={"%":Decimal(10),"ppm":Decimal("0.001")}


def _lane(header):
    if re.search(r"\b(?:reserve[s]?|exploration target|concentrate|testwork)\b",header,re.I):
        return None
    if re.search(r"Tonnes (?:\(Mt\) )?TREO\*? (?:\(%\)|P2O5 .*?\(Mt\) \(%\))",header,re.I):
        return 2,"%"
    if re.search(r"Tonnes \(Mt\) TREO \(ppm\)",header,re.I):
        return 2,"ppm"
    if re.search(r"Tonnage TREO (?:\w+ )+Classification TREO Mt % (?:kg/t )+",header):
        return 2,"%"
    if re.search(r"Million TREO .*Category Tonnes .*\(m\) \(m\) \(m\) ppm ppm$",header):
        return 5,"ppm"
    return None


def _blocks(text):
    lines=[" ".join(x.split()) for x in text.splitlines() if x.strip() and x.strip()!="For personal use only"]
    for start in range(len(lines)-3):
        block=lines[start:start+4]
        matches=[ROW.match(x) for x in block]
        if not all(matches):
            continue
        labels=[m[1].title().rstrip("s") for m in matches]
        if sorted(labels)!=sorted(LABELS) or labels[-1]!="Total":
            continue
        header=" ".join(lines[max(0,start-7):start])
        lane=_lane(header)
        if not lane or not re.search(r"\b(Mt|Million)\b",header,re.I):
            continue
        col,unit=lane
        tokens=[s.split() for s in block]
        if len({len(x) for x in tokens})!=1 or not all(len(x)>col and re.fullmatch(NUMBER,x[col]) for x in tokens):
            continue
        yield header,unit,{name:(line,line.split()[1],line.split()[col]) for name,line in zip(labels,block,strict=True)}
    plain=" ".join(lines)
    group=list(INLINE.finditer(plain))
    totals=list(re.finditer(r"total Mineral Resource estimate of ("+NUMBER+r") Mt @ ("+NUMBER+r") ppm TREO\b",plain,re.I))
    if len(totals)==1 and [m[1].title() for m in group]==list(LABELS[:-1]) and 0<group[0].start()-totals[0].start()<650:
        total=totals[0]
        if group[-1].end()-group[0].start()<500:
            yield total[0],"ppm",{m[1].title():(m[0],m[2],m[3]) for m in group}|{"Total":(total[0],total[1],total[2])}


def _mass(row,unit):
    x,y=(reported_interval(v) for v in row[1:])
    if min(x+y)<=0 or y[-1]>1000/SCALE[unit]:
        raise ValueError("nonphysical quantity")
    return tuple(a*b*SCALE[unit] for a,b in zip(x,y,strict=True))


def _sum(rows):
    return tuple(map(sum,zip(*rows,strict=True)))


def inverse_grade(mass,ore,unit):
    if min(mass+ore)<=0:
        raise ValueError("undefined ratio")
    return tuple(a/b/SCALE[unit] for a,b in zip(mass,(ore[0],ore[2],ore[1]),strict=True))


def class_balance(rows,unit):
    """Check printed total and physical bounds, independently of any old display arithmetic."""
    ores=[rows[k][1] for k in LABELS]
    verify_printed_group(ores[-1],ores[:-1],ceiling=None)
    masses=[_mass(rows[k],unit) for k in LABELS]
    total=_sum(masses[:3])
    if total[1]>masses[3][2] or total[2]<masses[3][1]:
        raise ValueError("TREO total is inconsistent")
    pair=_sum(masses[:2])
    ore=_sum([reported_interval(x) for x in ores[:2]])
    limits=grade_weight_envelope(ores[:2],[rows[k][2] for k in LABELS[:2]])
    return {"mi_treo_grade":(inverse_grade(pair,ore,unit)[0],*limits),"mi_treo_kt":pair,
            "inf_treo_grade":reported_interval(rows["Inferred"][2]),"inf_treo_kt":masses[2]}


def _bind(project,scope,survey,qualified,cutoff):
    cells=project["cells"]
    context=project["project_id"],scope,survey,qualified,cutoff
    by_class={k:cells[k+"_ore_mt"]["entries"] for k in ("mi","inf")}
    if any(len(group)>1 for group in by_class.values()):
        return
    anchors={k:v[0] for k,v in by_class.items() if v}
    if not anchors or len({(v["evidence"]["sha256"],v["evidence"]["page"]) for v in anchors.values()})!=1:
        return
    checks=[checked_page(v,*context) for v in anchors.values()]
    if not all(checks):
        return
    page,clock=checks[0]
    blocks=list(_blocks(page))
    if len(blocks)!=1:
        return
    header,unit,rows=blocks[0]
    possible=[]
    for item in cells["mre_scope"]["entries"]:
        check=checked_page(item,*context)
        if check and (proof:=link_statement(item,anchors,page,check[0],header,rows)):
            proof["selected_clock"]=check[1]["temporal_decision_id"]
            ref=dict(anchors.get("mi") or anchors["inf"],scope=item["scope"],material="WHOLE_ORE",
                     statement_id=item.get("statement_id") or proof["source_id"],statement_link=proof,
                     statement_date=item.get("statement_date") or "")
            possible.append(ref)
    if len(possible)==1:
        yield possible[0],clock,header,unit,rows


def _consistent(cells,field,values,unit,ref,rows):
    prefix=field.split("_")[0]
    entries=cells[prefix+"_ore_mt"]["entries"]
    if len(entries)!=1:
        return False
    ore=entries[0]
    if prefix=="mi":
        if ore["category"]!="MEASURED_INDICATED_TOTAL" or ore["unit"]!="Mt":
            return False
        if any(ore["evidence"].get(k)!=ref["evidence"][k] for k in ("sha256","page")):
            return False
        low,high=_sum([reported_interval(rows[k][1]) for k in LABELS[:2]])[1:]
        if not low<=Decimal(ore["value"].replace(",","").lstrip("≈"))<=high:
            return False
    for name,bounds in values.items():
        if not name.startswith(prefix):
            continue
        for entry in cells[name]["entries"]:
            if entry["unit"]!=("kt" if name.endswith("kt") else unit) or entry["basis"]!="TREO":
                return False
            if not re.fullmatch(NUMBER,entry["value"]):
                return False
            if not bounds[1]<=Decimal(entry["value"].replace(",",""))<=bounds[2]:
                return False
    return True


def _result(field,ref,clock,header,rows,unit,bounds):
    names=LABELS[:2] if field.startswith("mi") else ("Inferred",)
    value,low,high=[format(x,"f") for x in bounds]
    if field=="mi_treo_grade":
        quantum=Decimal(1).scaleb((bounds[2]-bounds[1]).adjusted()-1)
        value=format(bounds[0].quantize(quantum),"f")
    source=ref["evidence"]
    direct=field=="inf_treo_grade"
    kind="kt" if field.endswith("_kt") else "grade"
    target="kt" if kind=="kt" else unit
    operands=[]
    for name in names:
        quote,mass,grade=rows[name]
        for species,v,u in (("Ore",mass,"Mt"),("TREO",grade,unit)):
            operands.append(dict(species=species,value=v,unit=u,category=name,
                                 evidence=dict(source,quote=quote,locator=f"PDF page {source['page']}, {name} {u}")))
    formula=dict(formula_id="census-class-balance-"+kind+"-v1",formula=FORMULAS[kind],scale_to_kt=str(SCALE[unit]))
    meta=dict(**formula,statement_link=ref["statement_link"],formula_sha256=digest(formula),operands=operands,header=header,control_rows=rows,
              temporal_decision_id=clock["temporal_decision_id"],rounding_interval=[low,high],
              source_anchor=source,cutoff=source.get("metadata",{}).get("cutoff"))
    if direct:
        meta={k:v for k,v in meta.items() if k not in formula and k!="formula_sha256"}
        meta.update(direct_quote=rows["Inferred"][0],formula_id="native-printed-grade-v1")
    elif kind=="grade":
        meta.update(unrounded=format(bounds[0],"f"),quantum=format(quantum,"f"))
    proof={**operands[0]["evidence"],**clock,"metadata":meta}
    extra={k:ref[k] for k in ("scope","statement_id","statement_date")}
    extra.update(material=ref["material"],basis="TREO",unit=target,raw_unit=target,raw_value=value,
                 category="MEASURED_INDICATED_TOTAL" if field.startswith("mi") else "INFERRED_ONLY",
                 badges=[] if direct else ["CALCULATED"])
    return field,value,proof,extra


def _species_index(review,survey):
    hits=defaultdict(list)
    for doc in review["documents"]:
        h=doc["sha256"]
        for pg,page in enumerate(survey.pages(h),1):
            text=unicodedata.normalize("NFKC",page).casefold()
            for match in re.finditer(r"(?<![a-z])(?:pr\s*6\s*o\s*11|tb\s*4\s*o\s*7|ce\s*o\s*2|(?:la|nd|sm|eu|gd|dy|ho|er|tm|yb|lu|y)\s*2\s*o\s*3)(?!\d)",text):
                token="el_"+re.sub(r"\s+","",match[0])
                if hits[token] and hits[token][-1][:2]==[h,pg]:
                    continue
                hits[token].append([h,pg," ".join(text[max(0,match.start()-70):match.end()+70].split())])
    return dict(hits)


def resolve_balances(project,scope,survey,qualified,cutoff,review):
    if "species_pages" not in review:
        review["species_pages"]=_species_index(review,survey)
    audit={}
    review.setdefault("balance_history",[]).append(audit)
    cells=project["cells"]
    yield from _hm_subtotal(project,scope,survey,qualified,cutoff)
    yield from _reprinted_grade(project,scope,survey,qualified,cutoff)
    for result in _hm_contained(project,scope,survey,qualified,cutoff):
        audit[result[0]]=dict(value=result[1],compatible=True)
        yield result
    for ref,clock,header,unit,rows in _bind(project,scope,survey,qualified,cutoff):
        try:
            with localcontext() as decimal:
                decimal.prec=28
                values=class_balance(rows,unit)
        except ValueError as exc:
            audit["rejected"]=str(exc)
            continue
        for field,v in values.items():
            ok=_consistent(cells,field,values,unit,ref,rows)
            audit[field]=dict(value=format(v[0],"f"),compatible=ok)
            if ok and not cells[field]["entries"]:
                yield _result(field,ref,clock,header,rows,unit,v)


def disposition(rows,reviews):
    """Distinguish unresolved leads from missing inputs, without changing any scientific gate."""
    groups=defaultdict(list)
    for row in rows:
        if row["state"] in {"PRESENT","NOT_APPLICABLE"}:
            continue
        pid,f=row["project_id"],row["column_id"]
        proof=row["evidence"]
        if row["state"]=="UNRESOLVED_ORIGINAL_MISSING":
            action="restore_bytes"
        elif proof.get("other_species_pages"):
            action="bind_statement"
        elif row["state"]=="NOT_IN_SOURCES":
            action="new_disclosure"
        elif proof.get("candidate_count"):
            action="verify_candidate"
        elif reviews[pid]["recalculation"].get(f,{}).get("missing"):
            action="recover_operands"
        else:
            action="locate_evidence"
        groups[action].append([pid,f])
    return dict(groups)


def _hm_contained(project,scope,survey,qualified,cutoff):
    """Reopen the certified HM source operands, never a rounded child or a second denominator."""
    for prefix in ("mi","inf"):
        fields=[project["cells"][prefix+"_"+f]["entries"] for f in ("ore_mt","treo_grade","treo_kt")]
        if list(map(len,fields))!=[1,1,0]:
            continue
        ore,grade=fields[0][0],fields[1][0]
        a,b=ore["evidence"],grade["evidence"]
        cert=b.get("metadata",{}).get("heavy_mineral_conversion")
        if not cert or not _same_hm_line(ore,grade,cert):
            continue
        h,pg=a["sha256"],a["page"]
        if h not in scope or project["project_id"] not in scope[h]["project_ids"]:
            continue
        clock=publication_bound(display_temporal(qualified,scope[h]),cutoff)
        if not clock or not survey.witness(h,pg,a["quote"]):
            continue
        if not any(x.get("statement_id")==ore["statement_id"] and x["scope"]==ore["scope"]
                   and checked_page(x,project["project_id"],scope,survey,qualified,cutoff)
                   for x in project["cells"]["mre_scope"]["entries"]):
            continue
        normalized=replay_heavy_mineral_evidence(cert)
        if Decimal(grade["value"])!=normalized[0]:
            continue
        ore_bounds=reported_interval(ore["raw_value"])
        value,lo,hi=[format(x*y*10,"f") for x,y in zip(ore_bounds,normalized,strict=True)]
        parts=[dict(species=name,value=v,unit=u,evidence=a) for name,v,u in (
            ("Ore",ore["raw_value"],"Mt"),("HM",cert["heavy_mineral_percent"],"%"),("TREO",cert["grade_token"],"%"))]
        formula=dict(formula_id="class-hm-treo-contained-v1",formula="ore_Mt * HM_pct * TREO_of_HM_pct / 10")
        proof=dict({**a,**clock},metadata=dict(**formula,formula_sha256=digest(formula),operands=parts,
                   certificate=cert,rounding_interval=[lo,hi],temporal_decision_id=clock["temporal_decision_id"]))
        extra={k:ore[k] for k in ("statement_id","statement_date","category","scope","material")}
        extra.update(statement_date=grade["statement_date"] or ore["statement_date"],unit="kt",raw_unit="kt",raw_value=value,badges=["CALCULATED"],basis="TREO")
        yield prefix+"_treo_kt",value,proof,extra


def _same_hm_line(ore,grade,cert):
    a,b=ore["evidence"],grade["evidence"]
    if any("OCR_UNCHECKED" in x.get("badges",()) or x.get("evidence_grade")=="OCR_UNCHECKED" for x in (ore,grade)):
        return False
    if (ore["origin"]!="AS_REPORTED_RESOURCE" or grade["origin"]!="DISPLAY_DERIVATION"
            or ore["unit"]!="Mt" or ore["raw_unit"]!="Mt" or cert["grade_unit"]!="%" or grade["basis"]!="TREO"
            or ore["material"]!="WHOLE_ORE" or not ore["statement_id"] or a["sha256"]!=cert["source_sha256"]):
        return False
    return (all(ore[k]==grade[k] for k in ("statement_id","scope","category","material"))
            and not (ore["statement_date"] and grade["statement_date"] and ore["statement_date"]!=grade["statement_date"])
            and all(a[k]==b[k] for k in ("sha256","page","quote"))
            and all(x in a["quote"].split() for x in (ore["raw_value"],cert["grade_token"],cert["heavy_mineral_percent"])))


def _reprinted_grade(project,scope,survey,qualified,cutoff):
    from .census_statement_link import verified_reprint
    cells=project["cells"]
    if cells["inf_treo_grade"]["entries"] or "mre_cutoff" not in cells:
        return
    primary=cells["mre_scope"]["entries"]
    inf=cells["inf_ore_mt"]["entries"]
    if len(primary)!=1 or len(inf)!=1:
        return
    anchor,ore=primary[0],inf[0]
    ctx=project["project_id"],scope,survey,qualified,cutoff
    first=checked_page(anchor,*ctx)
    other=checked_page(ore,*ctx)
    if not first or not other:
        return
    blocks=list(_blocks(other[0]))
    if len(blocks)!=1 or blocks[0][1]!="%":
        return
    header,unit,rows=blocks[0]
    signature=verified_reprint(anchor,ore,cells,rows,other[0],first[0])
    if not signature:
        return
    try:
        values=class_balance(rows,unit)
    except ValueError:
        return
    link=dict(selected=anchor["evidence"],match="reprinted_total_partition",signature=signature,
              selected_clock=first[1]["temporal_decision_id"],source_id=ore["statement_id"],
              selected_id=anchor["statement_id"],anchor_ids={"inf":ore["statement_id"]})
    ref=dict(ore,statement_id=anchor["statement_id"],scope=anchor["scope"],statement_link=link)
    if _consistent(cells,"inf_treo_grade",values,unit,ref,rows):
        yield _result("inf_treo_grade",ref,other[1],header,rows,unit,values["inf_treo_grade"])


def _hm_rows(document,page,cert):
    from .resource_table_binding import column_spans_overlap,layout_line_spans
    from .resource_table_layout import CellBinding,Span
    from .resource_basis import heavy_mineral_conversion
    lines=document.pages[page-1].splitlines()
    def lookup(name):
        src=cert[name]
        span=Span(**{k:src[k] for k in ("physical_page","line","start_column","end_column","text")})
        if (span.physical_page!=page or not 1<=span.line<=len(lines)
                or lines[span.line-1][span.start_column-1:span.end_column]!=span.text):
            raise ValueError("Unbound header")
        return span
    grade,hm,unit,denominator=map(lookup,("grade_header","hm_header","hm_unit_header","grade_denominator_header"))
    if cert["material_witness"]["quote"] not in " ".join(" ".join(lines).split()):
        return
    labels=[]
    for n,line in enumerate(lines,1):
        parts=layout_line_spans(line,page,n,disjoint=True)
        if n<=grade.line or not parts or parts[0].text.title() not in LABELS:
            continue
        label=parts[0].text.title()
        if len(parts)<4 or not re.fullmatch(NUMBER,parts[1].text):
            return
        def binding(title,parent):
            hits=[s for s in parts[2:] if column_spans_overlap(s,title) and re.fullmatch(NUMBER,s.text)]
            if len(hits)!=1:
                raise ValueError("Missing or ambiguous mineral lane")
            return CellBinding(None,"%",None,hits[0],(),title,None,"typed native lane",parent_header=parent)
        proof=heavy_mineral_conversion(document,cert["scope"],(binding(grade,denominator),grade,None),
                                      (binding(hm,None),hm,unit),cert["material_witness"])
        if label=="Inferred" and proof!=cert:
            return
        labels.append((label,parts[1].text," ".join(line.split()),proof))
    if [x[0] for x in labels]==list(LABELS):
        return labels


def hm_partition(rows):
    """Sum per-class whole-ore TREO, propagating both reported mineral percentages."""
    verify_printed_group(rows[-1][1],[r[1] for r in rows[:-1]],ceiling=None)
    masses=[]
    for _,token,_,conversion in rows:
        ore=reported_interval(token)
        grade=replay_heavy_mineral_evidence(conversion)
        masses.append(tuple(x*y*10 for x,y in zip(ore,grade,strict=True)))
    combined=_sum(masses[:3])
    if combined[2]<masses[3][1] or combined[1]>masses[3][2]:
        raise ValueError("Incompatible class and total HM endowment")
    ore=_sum([reported_interval(r[1]) for r in rows[:2]])
    mass=_sum(masses[:2])
    return ore,mass,inverse_grade(mass,ore,"%")


def _hm_subtotal(project,scope,survey,qualified,cutoff):
    cells=project["cells"]
    keys=["mre_scope","mi_ore_mt","inf_ore_mt","inf_treo_grade"]
    if any(len(cells[k]["entries"])!=1 for k in keys):
        return
    if cells["mi_treo_grade"]["entries"] or cells["mi_treo_kt"]["entries"]:
        return
    primary,ore,inf,grade=[cells[k]["entries"][0] for k in keys]
    cert=grade["evidence"].get("metadata",{}).get("heavy_mineral_conversion")
    if not cert or not _same_hm_line(inf,grade,cert):
        return
    if (ore.get("material")!="WHOLE_ORE" or ore["category"]!="MEASURED_INDICATED_TOTAL"
            or ore["unit"]!="Mt" or cert["scope"]!=primary["scope"]):
        return
    for item in (primary,ore,inf):
        if (item["statement_id"]!=grade["statement_id"] or item["scope"]!=grade["scope"]
                or any(item["evidence"][k]!=grade["evidence"][k] for k in ("sha256","page"))):
            return
        checked=checked_page(item,project["project_id"],scope,survey,qualified,cutoff)
        if not checked:
            return
    source=ore["evidence"]
    from .documents import DocumentError
    try:
        rows=_hm_rows(survey.document(source["sha256"]),source["page"],cert)
        if not rows or rows[0][2]!=source["quote"] or rows[2][2]!=inf["evidence"]["quote"]:
            return
        ores,mass,weighted=hm_partition(rows)
        if ores[0]!=Decimal(ore["value"]):
            return
    except (ValueError,DocumentError,KeyError,IndexError):
        return
    clock=checked[1]
    parts=[]
    for label,mt,quote,proof in rows[:2]:
        for species,v,u in (("Ore",mt,"Mt"),("HM",proof["heavy_mineral_percent"],"%"),("TREO",proof["grade_token"],"%")):
            parts.append(dict(species=species,value=v,unit=u,category=label,
                              evidence=dict(source,quote=quote,locator=proof["grade_value"]["locator"])))
    for field,bounds,unit in (("mi_treo_grade",weighted,"%"),("mi_treo_kt",mass,"kt")):
        expr="sum(ore_Mt * HM_pct * TREO_of_HM_pct / 10)"
        formula=dict(formula_id="census-hm-classes-"+field+"-v1",formula=expr+(" / sum(ore_Mt) / 10" if unit=="%" else ""))
        value,lo,hi=[format(x,"f") for x in bounds]
        if unit=="%":
            value=format(bounds[0].quantize(Decimal(1).scaleb((bounds[2]-bounds[1]).adjusted()-1)),"f")
        meta=dict(**formula,formula_sha256=digest(formula),operands=parts,rounding_interval=[lo,hi],
                  unrounded=format(bounds[0],"f"),class_proofs=rows,temporal_decision_id=clock["temporal_decision_id"])
        extra={k:ore[k] for k in ("statement_id","statement_date","category","scope","material")}
        extra.update(unit=unit,raw_unit=unit,raw_value=value,badges=["CALCULATED"],basis="TREO")
        yield field,value,dict({**source,**clock},metadata=meta),extra


# Public entry points for evidence-bound Census readback.
species_index = _species_index
