"""Follow oxide mentions to native rows and classify failure at the statement join."""
from collections import Counter,defaultdict
from functools import lru_cache
import re
from unicodedata import normalize

from .census_statement_link import checked_page
from .census_table_selection import table_options

_NUMBER = re.compile(r"(?<![a-z0-9.])\d+(?:[,.]\d+)*(?![a-z0-9])",re.I)
_TABLE = re.compile(r"\btable\s+(\d+[a-z]?)\b",re.I)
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


def _continuation(anchor,table):
    """The continued caption must identify the same table, deposit, reporting date and cutoff."""
    title=table["title"]
    original=anchor["scope"]
    reference=_TABLE.search(original)
    caption=re.sub(r"\s*[(\[]?\s*cont(?:inued|'d)\.?\s*[)\]]?\s*$","",title,flags=re.I)
    if not reference or caption==title or caption.casefold()!=original.casefold():
        return False
    if table["method"]!="native" or table["ambiguous"] or table["sensitivity"]:
        return False
    if not table["cutoff"] or table["reconciliation"]["status"]!="PASS":
        return False
    return (re.search(r"\b(?:mineral resources?|mre)\b",title,re.I) and not _OTHER.search(title)
            and table["cutoff"]["cutoff_witness"]["quote"] in original)


def _page_candidates(field,anchor,h,pg,page,tables,edition,clock,record):
    positions=list(inspect_line(field,page))
    record.update(positions=positions,sha256=h,page=pg)
    if not any(x["result"]=="inspect_statement" for x in positions):
        record["result"]=positions[0]["result"] if positions else "split_label"
        return
    proof=anchor["evidence"]
    if h!=proof["sha256"]:
        record["result"]="different_document"
        return
    record["result"]="no_confirmed_continuation"
    if not clock or pg!=proof["page"]+1 or not anchor.get("statement_id"):
        return
    for t in tables:
        if t["page"]!=pg or not _continuation(anchor,t):
            continue
        record["result"]="column_or_material_unbound"
        for name,offer in table_options(t,clock,edition,{field},None):
            if (name!=field or offer["quote"] not in " ".join(page.split()) or
                    not _species(field).search(offer["metadata"]["column_binding"]["column_label"])):
                continue
            offer["entry"].update(statement_id=anchor["statement_id"],scope=anchor["scope"])
            offer["metadata"]["statement_anchor"]=proof
            record["result"]="bound"
            yield offer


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
        other=[x for x in pages if x[:2]!=[e.get("sha256"),e.get("page")]]
        if not other:
            continue
        hits, available=[],[]
        for h,pg,_ in other:
            hit={}
            hits.append(hit)
            available.extend(_page_candidates(f,anchor,h,pg,survey.pages(h)[pg-1],inventory.get(h,()),
                                              scope.get(h),check[1] if check else None,hit))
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
