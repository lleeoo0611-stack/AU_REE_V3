"""Follow oxide mentions to native rows and classify failure at the statement join."""
from collections import Counter,defaultdict
from functools import lru_cache
import re
from unicodedata import normalize

from .census_statement_link import AS_PRINTED, checked_page, compact
from .researcher_resource_rules import cutoff_receipt
from .resource_statement_qualifiers import resource_effective_by_cutoff, reviewed_resource_effective_date
from .census_table_selection import table_options

_NUMBER = re.compile(r"(?<![a-z0-9.])\d+(?:[,.]\d+)*(?![a-z0-9])",re.I)
_TABLE = re.compile(r"\btable\s+(\d+(?:[.-]\d+)*[a-z]?)\b",re.I)
_UNIT = re.compile(r"%|\b(?:ppm|g/t|kt|tonnes)\b",re.I)
_OTHER = re.compile(r"\b(?:ore reserves?|floatation|flotation|recovery|concentrates?|basket|testwork|"
                    r"conversion factors?|stoichiometric|prices?|price assumptions?|royalt(?:y|ies)|sales)\b",re.I)


@lru_cache(maxsize=32)
def _species(field):
    return re.compile(r"(?<![a-z])"+r"\s*".join(field[3:])+r"(?!\d)",re.I)


def inspect_line(field,page):
    """Distinguish chemical subscripts from measurements. Inspect nearby unit and Total rows."""
    lines=[" ".join(normalize("NFKC",s).split()) for s in page.splitlines() if s.strip()]
    token=_species(field)
    for index,line in enumerate(lines):
        if not token.search(line):
            continue
        context=" ".join(lines[max(0,index-6):index+2])
        other=_OTHER.search(context)
        direct=token.sub("",line)
        rows=[x for x in lines[index:index+10] if re.search(r"\btotal[s]?\b",x,re.I) and _NUMBER.search(x)]
        numeric=bool(_NUMBER.search(direct) or rows)
        unit=_UNIT.search(" ".join(lines[max(0,index-2):index+4]))
        if other:
            reason="other_quantity"
        elif not numeric:
            reason="no_numeric_row"
        elif not unit:
            reason="no_unit"
        elif not rows:
            reason="no_resource_total"
        else:
            reason="inspect_statement"
        yield dict(line=index+1,heading=line[:260],row=rows[0][:260] if rows else "",
                   numeric=numeric,unit=unit[0] if unit else "",result=reason)


_CONTINUED = re.compile(r"(?:\(\s*|\[\s*)?\bcont(?:inued|['’]d)\b\.?\s*[)\]]?",re.I)
_MATERIAL = re.compile(r"\b(?:concentrates?|reserves?|targets?|drill(?:ing)?|intersections?|"
                       r"heavy mineral|HM|basket|distribution|assays?|leach(?:ed)?|recovery)\b|%\s*(?:of|TREO\s*basis)",re.I)



def _caption(text):
    return re.sub(r"\s*[:–—-]\s*",":",compact(text)).strip(":").casefold()


def _partition(t):
    """Compare printed class membership, mass, units and precision, not just a rounded total."""
    rows=[(c["classification"],c["unit"],c["value"]) for c in t["cells"]
          if c["role"]=="ore_mt" and c["classification"] and not c.get("reported_as")]
    classes={row[0] for row in rows}
    if "total" in classes and len(rows)==len(classes)>1:
        return sorted(rows)
    return []


def _usable(t):
    return (t["method"]=="native" and not t["ambiguous"] and not t["sensitivity"]
            and t["reconciliation"]["status"]=="PASS"
            and all(c["page"]==t["page"] for c in t["cells"])
            and not _MATERIAL.search(" ".join([t["title"],*t["context"],*t["notes"]]))
            and not _OTHER.search(" ".join(t["context"])))


def _caption_link(anchor,t,tables,check):
    """An adjacent explicit continuation or a dated, fully reconciled reprint."""
    title=t["title"]
    origin=anchor["scope"]
    left,right=_TABLE.match(origin),_TABLE.match(title)
    if not left or not right or not re.search(r"\b(?:mre|mineral resources?)\b",origin,re.I):
        return "no_numbered_resource_caption"
    if _caption(origin[left.end():])!=_caption(_CONTINUED.sub("",title[right.end():])):
        return "different_caption"
    continued=bool(_CONTINUED.search(title))
    if continued and (left[1].casefold()!=right[1].casefold() or t["page"]!=check["anchor_page"]+1):
        return "wrong_table_or_discontinuous_pages"
    originals=[a for a in tables if a["sha256"]==check["sha256"] and a["page"]==check["anchor_page"]
               and _caption(a["title"])==_caption(origin)]
    if originals or not continued:
        parts=_partition(t)
        if len(originals)!=1 or not _usable(originals[0]) or not parts or _partition(originals[0])!=parts:
            return "different_or_unbound_class_partition"
        check.update(anchor_table=originals[0]["table_id"],class_partition=[list(row) for row in parts])
    if continued:
        return "numbered_continuation"
    if not check.get("estimate_date"):
        return "estimate_date_unbound"
    return "dated_reprint"


def _statement_check(anchor,original,page,t,tables,check,cutoff):
    proof=anchor["evidence"]
    scope=compact(anchor["scope"])
    check.update(sha256=proof["sha256"],anchor_page=proof["page"],anchor_caption=scope,
                 target_page=t["page"],target_caption=t["title"],target_table=t["table_id"])
    if not _usable(t):
        return "unreconciled_or_wrong_material"
    anchor_lines=[compact(line) for line in original.splitlines()]
    target_lines=[compact(line) for line in page.splitlines()]
    if not scope or anchor_lines.count(scope)!=1 or target_lines.count(compact(t["title"]))!=1:
        return "caption_not_unique_in_original"
    if compact(proof["quote"]) not in scope or anchor.get("material") not in {None,"","WHOLE_ORE",AS_PRINTED}:
        return "selected_scope_unbound"
    date=reviewed_resource_effective_date(scope)
    if date:
        selected=anchor.get("statement_date")
        if not resource_effective_by_cutoff(date,cutoff) or (selected and date["date"]!=selected):
            return "estimate_date_conflict"
        check["estimate_date"]=date
    reason=_caption_link(anchor,t,tables,check)
    if reason not in {"numbered_continuation","dated_reprint"}:
        return reason
    old=cutoff_receipt([dict(quote=scope)])
    threshold=t["cutoff"]
    if not old or not threshold or old["cutoff_basis"]=="NOT_STATED":
        return "cutoff_unbound"
    if any(old[k].casefold()!=threshold[k].casefold() for k in ("value","cutoff_basis","raw_unit")):
        return "different_cutoff"
    check.update(anchor_cutoff=old,target_cutoff=threshold)
    return reason


def _verified_header(field,table,page,offer):
    """The selected heading and exact total must lie on the same side of every table boundary."""
    lines=[compact(line) for line in page.splitlines()]
    row=compact(offer["quote"])
    if lines.count(row)!=1:
        return None
    start=lines.index(compact(table["title"]))
    end=lines.index(row)
    panel=lines[start+1:end]
    if any(_TABLE.match(line) for line in panel):
        return None
    headings=[line for line in panel if _species(field).search(normalize("NFKC",line))]
    if len(headings)!=1 or re.search(r"[+=]|%\s*of|distribution|basket",headings[0],re.I):
        return None
    return headings[0]


def _linked_offers(field,t,page,clock,edition,anchor,check):
    for name,offer in table_options(t,clock,edition,{field},None):
        column=offer["metadata"]["column_binding"]
        label=normalize("NFKC",column["column_label"]).lower()
        stripped=re.sub(r"ppm|%|[()\[\]\s]","",label)
        heading=_verified_header(field,t,page,offer)
        if name!=field or stripped!=field[3:] or column.get("reported_as") or not heading:
            continue
        check.update(heading=heading,unit=column["unit"],row=offer["quote"])
        offer["entry"].update(statement_id=anchor["statement_id"],scope=anchor["scope"],
                              statement_date=anchor.get("statement_date",""))
        offer["metadata"].update(statement_anchor=anchor["evidence"],statement_link=check)
        yield offer


def _page_candidates(field,anchor,h,pg,page,tables,edition,check,record,cutoff):
    positions=list(inspect_line(field,page))
    proof=anchor["evidence"]
    record.update(positions=positions,sha256=h,page=pg,anchor_page=proof.get("page"),
                  anchor_sha256=proof.get("sha256"),statement_checks=[])
    record["result"]=positions[0]["result"] if positions else "split_label"
    if any(x["result"]=="inspect_statement" for x in positions):
        record["result"]="no_confirmed_continuation"
    if h!=proof["sha256"]:
        record["link_failure"]="different_document"
        if record["result"]=="no_confirmed_continuation":
            record["result"]="different_document"
        return
    if not check or not anchor.get("statement_id"):
        record["link_failure"]="anchor_or_temporal_evidence_unbound"
        return
    offers=[]
    for t in tables:
        if t["page"]!=pg or t["sha256"]!=h or not any(c["role"]==field for c in t["cells"]):
            continue
        evidence={}
        record["statement_checks"].append(evidence)
        evidence["result"]=_statement_check(anchor,check[0],page,t,tables,evidence,cutoff)
        if evidence["result"] not in {"numbered_continuation","dated_reprint"}:
            record["result"]="no_confirmed_continuation"
            continue
        record["result"]="column_or_material_unbound"
        linked=list(_linked_offers(field,t,page,check[1],edition,anchor,evidence))
        if not linked:
            evidence["link_failure"]="column_or_material_unbound"
        offers.extend(linked)
    if offers:
        record["result"]="bound"
        yield from offers
    if not record["statement_checks"]:
        record["link_failure"]="no_positioned_species_column"


def match_species(project,fields,review,inventory,scope,survey,qualified,cutoff):
    """Enumerate every alternate page, including leads that do not authorize a value."""
    evidence=review.setdefault("species_review",{})
    anchors=project["cells"]["mre_scope"]["entries"]
    if not anchors:
        return
    anchor=anchors[0]
    e=anchor["evidence"]
    check=checked_page(anchor,project["project_id"],scope,survey,qualified,cutoff) if len(anchors)==1 else None
    for f in sorted(fields):
        pages=review["species_pages"].get(f,())
        other=sorted({(h,pg) for h,pg,_ in pages if (h,pg)!=(e.get("sha256"),e.get("page"))})
        if not other:
            continue
        hits, available=[],[]
        for h,pg in other:
            hit={}
            hits.append(hit)
            source=survey.pages(h)
            if not 1 <= pg <= len(source):
                hit.update(sha256=h,page=pg,anchor_sha256=e.get("sha256"),anchor_page=e.get("page"),
                           positions=[],result="missing_page",link_failure="missing_page")
                continue
            available.extend(_page_candidates(f,anchor,h,pg,source[pg-1],inventory.get(h,()),
                                              scope.get(h),check,hit,cutoff))
        evidence[f]=dict(pages=hits,outcomes=dict(Counter(x["result"] for x in hits)),
                         alternatives=len(available),conflict=len(available)>1)
        if len(available)==1:
            yield f,available[0]


def remaining_categories(rows,reviews):
    """Source absence, missing custody, unapproved method and unfinished binding are different outcomes."""
    groups=defaultdict(list)
    for row in rows:
        pid,field=row["project_id"],row["column_id"]
        if row["state"] in {"NOT_APPLICABLE","PRESENT"}:
            continue
        proof=row["evidence"]
        hits=reviews[pid].get("species_review",{}).get(field,{})
        outcomes=set(hits.get("outcomes",()))
        if row["state"]=="UNRESOLVED_ORIGINAL_MISSING":
            category="ACCESS_BLOCK"
        elif row["state"]=="NOT_IN_SOURCES":
            category="DATA_GAP"
        elif proof.get("failed_condition") in {"VALUE_CONFLICT","APPLICABILITY_UNPROVEN"}:
            category="RULE_LIMIT"
        elif outcomes and outcomes<={"other_quantity","no_numeric_row"} and not proof.get("candidate_count"):
            category="DATA_GAP"
        else:
            category="ENGINEERING"
        groups[category].append([pid,field])
    return dict(groups)
