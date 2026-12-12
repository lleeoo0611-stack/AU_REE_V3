"""Prove a class partition belongs to the selected display statement, without relabelling an observation."""

from decimal import Decimal
import re

from .census_display_evidence import display_temporal
from .normalization import reported_interval
from .researcher_resource_rules import publication_bound

AS_PRINTED = "材料未另註 · 資源表原報"
DEPOSIT = re.compile(r"Mineral Resources? for the ([\w -]+?) (?:Rare Earth )?deposit\b",re.I)
DATE = re.compile(r"\b0?(\d{1,2}) ([A-Z][a-z]+ 20\d\d)\b")
LIMIT = re.compile(r"([\d.]+)\s*(%|ppm) TREO (?:lower )?cut[- ]off",re.I)


def compact(text):
    return " ".join(text.split())


def checked_page(item,pid,scope,survey,qualified,cutoff):
    source = item["evidence"]
    h, pg = source.get("sha256"), source.get("page")
    quote = compact(source.get("quote") or "")
    if not quote or h not in scope or pid not in scope[h]["project_ids"] or not pg:
        return None
    if "OCR_UNCHECKED" in item.get("badges",()) or item.get("evidence_grade")=="OCR_UNCHECKED":
        return None
    pages = survey.pages(h)
    if not 1 <= pg <= len(pages):
        return None
    clock = publication_bound(display_temporal(qualified,scope[h]),cutoff)
    page = pages[pg-1]
    if clock and quote in compact(page):
        return page,clock


def same_reprint(selected,original,other,rows):
    """Require date, named deposit, cutoff, units and all four printed rows, including companion quantities."""
    def signature(page):
        text = compact(page)
        mentions = list(DEPOSIT.finditer(text))
        if len(mentions)!=1:
            return None
        text = text[mentions[0].start():mentions[0].end()+110]
        names = {x.casefold() for x in DEPOSIT.findall(text)}
        dates = {d+" "+m for d,m in DATE.findall(text)}
        limits = set(LIMIT.findall(text))
        if len(names)==len(dates)==len(limits)==1:
            return [next(iter(names)),next(iter(dates)),list(next(iter(limits)))]
    sig = signature(original)
    if not sig or sig!=signature(other) or sig[0] not in selected["scope"].casefold():
        return None
    for page in (original,other):
        text = compact(page)
        if not re.search(r"\b(?:Mt|million)\b",text,re.I) or "TREO" not in text:
            return None
        lines = [compact(x).lower() for x in page.splitlines()]
        if any(lines.count(q.lower())!=1 for q,_,_ in rows.values()):
            return None
    return sig


def consistent_cutoff(items,header):
    values = [x["evidence"].get("metadata",{}).get("cutoff") for x in items]
    declared = [v for v in values if v]
    if not declared:
        return True
    first = declared[0]
    if any(item!=first for item in declared) or not isinstance(first,dict):
        return False
    if first.get("kind")=="ECONOMIC":
        return first.get("unit")=="USD/t" and "US$"+first["amount"]+"/t" in header
    if first.get("analyte")!="TREO" or first.get("unit") not in ("%","ppm"):
        return False
    literal = re.escape(first["amount"])+r"\s*"+re.escape(first["unit"])+r"\s*TREO\b(?!\s*[-+])"
    return bool(re.search(r"(?<![\d.])"+literal,header,re.I))


def ore_anchor(item,prefix,rows):
    if (not item.get("statement_id") or not item.get("scope") or item.get("unit")!="Mt"
            or item.get("basis") not in {"ORE","",None} or (item.get("raw_unit") or item["unit"])!="Mt"):
        return False
    quote = compact(item["evidence"]["quote"])
    raw = str(item["value"]).replace(",","").lstrip("≈")
    if not re.fullmatch(r"\d+(?:\.\d+)?",raw):
        return False
    if prefix=="inf":
        label,tonnes,_ = rows["Inferred"]
        return (item["category"]=="INFERRED_ONLY" and item["origin"]=="AS_REPORTED_RESOURCE"
                and item.get("material") in {AS_PRINTED,"WHOLE_ORE"} and label in quote
                and Decimal(raw)==reported_interval(tonnes)[0])
    if item.get("material")!="WHOLE_ORE" or item["category"]!="MEASURED_INDICATED_TOTAL":
        return False
    if item["origin"]=="AS_REPORTED_RESOURCE":
        if not re.search(r"Measured (?:and|&) Indicated .*?"+re.escape(raw)+r"\s*Mt\b",quote,re.I):
            return False
    elif item["origin"]=="DISPLAY_DERIVATION":
        panel = {x["quote"] for x in item["evidence"].get("metadata",{}).get("classified_panel",())}
        if rows["Measured"][0] not in quote and not {x[0] for x in rows.values()} <= panel:
            return False
    else:
        return False
    bounds = [reported_interval(rows[k][1]) for k in ("Measured","Indicated")]
    return sum(x[1] for x in bounds)<=Decimal(raw)<=sum(x[2] for x in bounds)


def link_statement(selection,anchors,page,selected_page,header,rows):
    """Return the documentary join or no result. The grouping key alone is insufficient."""
    primary = anchors.get("mi") or anchors["inf"]
    if not selection.get("scope") or not consistent_cutoff([selection,*anchors.values()],header):
        return None
    if not all(ore_anchor(item,prefix,rows) for prefix,item in anchors.items()):
        return None
    if "mi" not in anchors and primary.get("material")!="WHOLE_ORE":
        return None
    source = primary["evidence"]
    dates = {x["statement_date"] for x in [selection,*anchors.values()] if x.get("statement_date")}
    if len(dates)>1:
        return None
    source_id = primary["statement_id"]
    selected_id = selection.get("statement_id")
    literal = compact(page)
    quote = compact(selection["evidence"]["quote"])
    proof = dict(selected=selection["evidence"],anchor_ids={k:v["statement_id"] for k,v in anchors.items()},
                 selected_id=selected_id,source_id=source_id,material_anchor=source)
    if selection["evidence"]["sha256"]!=source["sha256"]:
        sig = same_reprint(selection,selected_page,page,rows)
        if not sig or not selected_id or any(x["statement_id"]!=source_id for x in anchors.values()):
            return None
        return dict(proof,match="documented_reprint",signature=sig)
    if selection["evidence"]["page"]!=source["page"] or selection["scope"]!=primary["scope"]:
        return None
    if selected_id and selected_id!=source_id:
        return None
    if not selected_id and (quote!=selection["scope"] or quote not in header):
        return None
    if not (rows["Total"][0] in quote or quote==selection["scope"] or
            (rows["Total"][1]+" million tonnes" in quote and "Mineral Resource" in quote)):
        return None
    for item in anchors.values():
        if item["scope"]!=primary["scope"] and (
                item["scope"] not in header or item["scope"] not in literal or not item["scope"].strip()):
            return None
    return dict(proof,match="bound_class_partition")


def verified_reprint(primary,alternate,cells,rows,page,selected_page):
    """Bind secondary class rows to the unique Total block, never a mine subtotal."""
    if not primary.get("statement_id") or not primary.get("statement_date"):
        return None
    if not ore_anchor(alternate,"inf",rows) or alternate["statement_date"]!=primary["statement_date"]:
        return None
    if alternate["evidence"]["sha256"]==primary["evidence"]["sha256"]:
        return None
    if primary["evidence"]["quote"]!=rows["Total"][0] or not primary["scope"]:
        return None
    cutoff=alternate["evidence"].get("metadata",{}).get("cutoff") or {}
    if cutoff.get("analyte")!="TREO" or cutoff.get("unit")!="%":
        return None
    if not any(v.get("statement_id")==primary["statement_id"] and v["value"]==cutoff["amount"]
               and v["unit"]==cutoff["unit"] for v in cells["mre_cutoff"]["entries"]):
        return None
    phrase=re.compile(r"Mineral Resource estimate for the ([\w -]+?) deposit as at (\d+ \w+ \d{4}) "
                      r"reported above a ([\d.]+)\s*% TREO cut-off grade",re.I)
    def capture(text):
        findings=phrase.findall(compact(text))
        if len(findings)!=1:
            return
        subject,day,threshold=findings[0]
        if not primary["scope"].lower().startswith(subject.lower()+" total ") or threshold!=cutoff["amount"]:
            return
        if not re.search(r"Tonnage TREO .*Classification TREO Mt % ",compact(text)):
            return
        clean=[compact(x) for x in text.splitlines() if x.strip()]
        block=[rows[k][0] for k in ("Measured","Indicated","Inferred","Total")]
        if sum(clean[j:j+4]==block for j in range(len(clean)))!=1:
            return
        return subject,day,threshold
    sig=capture(page)
    if sig and sig==capture(selected_page):
        from datetime import datetime
        if datetime.strptime(sig[1],"%d %B %Y").date().isoformat()==primary["statement_date"]:
            return list(sig)
