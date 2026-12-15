"""Recover operands on the local source panel of an unmasked anchor.

The resolver sees a document reader and visible sibling facts only. No target
fact ID, answer, selected evidence page or derived operand list is an input.
Returned rows are experimental witnesses, never new selections.
"""
import re
from functools import lru_cache
from pathlib import Path

from .documents import pdf_pages
from .normalization import MAGNET_OXIDES, reported_interval
from .sources import ContentStore
from .resource_table_binding import normalize_table_label as compact


class PageReader:
    def __init__(self, root):
        store = ContentStore(Path(root))
        self.pages = lru_cache(maxsize=12)(lambda sha: pdf_pages(store.read(sha), None))
        self.opened = set()

    def __call__(self, sha, page):
        pages = self.pages(sha)
        if not page or not 1 <= page <= len(pages):
            raise ValueError("physical page unavailable")
        self.opened.add((sha, page))
        return pages[page-1].splitlines()


def check(condition):
    if not condition:
        raise ValueError("unconfirmed local panel")


def number(raw):
    return reported_interval(raw)[0]


def single(values):
    value, = values
    return value


def line_index(lines, quote):
    return single(i for i, s in enumerate(lines) if compact(s) == compact(quote))


def witness(row, page, lines, method, fields, basis):
    return dict(page=page, lines=lines, method=method, operands=fields, basis=basis, anchor=row["id"])


_DIGITS = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_PAIR = re.compile(
    r"\b(?P<label>Indicated|Inferred)\s+(?:Mineral\s+)?Resource\s+of\s+"
    rf"(?P<mass>{_DIGITS})\s*(?P<mu>Mt|kt)\s*(?:@|at)\s*"
    rf"(?P<grade>{_DIGITS})\s*(?P<gu>ppm|%)\s+TREO\b"
    r"(?!\s*(?:[-−–+]|excluding\b|minus\b|including\b|of\s+(?:HM|THM)\b))"
)


def classified_pairs(text):
    """Resolve a single explicit classification within a two-line resource clause."""
    for match in _PAIR.finditer(text):
        left = text[max(0,match.start()-48):match.start()]
        if re.search(r"\bmeasured\s*(?:and|\+|&)\s*$",left,re.I):
            continue
        if match[0].count("\n") <= 1:
            yield match


def paired_text(row, page):
    """Pair a printed class, mass and grade, excluding partial TREO grades."""
    quote = compact(row["quote"])
    check(quote in compact(" ".join(page)))
    label = {"INDICATED_ONLY": "Indicated", "INFERRED_ONLY": "Inferred"}[row["category"]]
    match = single(m for m in classified_pairs("\n".join(page)) if m["label"]==label and compact(m[0]) in quote)
    mass, mu, grade, gu = match.group("mass", "mu", "grade", "gu")
    bound = (mass, mu) if row["quantity"].endswith("_ore_mt") else (grade, gu)
    check(row["unit"] == bound[1] and number(row["value"]) == number(bound[0]))
    pos = match.string.count("\n",0,match.start()) + 1
    positions = [pos,pos+1] if "\n" in match[0] else [pos]
    return witness(row,row["page"],positions,"classified resource sentence",[(mass,mu,grade,gu)],"TREO")


def combined_grade(row, lines):
    """A reprinted tonnage may have displaced its source counterpart."""
    pos = line_index(lines, row["quote"])
    label = {"INDICATED_ONLY": "Indicated", "INFERRED_ONLY": "Inferred"}[row["category"]]
    native = row["metadata"]["native_chemical_label"]
    check(native in {"TREO", "TREO + Y2O3"})
    i = single(j for j in range(max(pos-5,0), pos)
               if compact(lines[j]).startswith("COMBINED Tonnes "))
    names = compact(lines[i]).replace(native, "assay").split()
    units = compact(lines[i+1]).split()
    values = compact(lines[pos]).split()
    check(not re.search(r"assay[+−-]", " ".join(names)))
    check(names.count("assay")==1 and len(values)==len(units)==len(names))
    col = names.index("assay")
    check(units[:2] == ["Classification","(Mt)"] and units[col] == "(ppm)")
    check(values[0] == label and row["unit"] == "ppm" and number(row["value"]) == number(values[col]))
    return witness(row, row["page"], [i+1,pos+1], "combined resource row", [(values[1],"Mt",values[col],"ppm")], native)


def split_class(rows, lines):
    """Match standalone labels against the printed whole-ore column, not TREO + Y."""
    pos = line_index(lines, rows["quote"])
    start = single(i for i in range(max(0,pos-9),pos) if "Tonnes" in lines[i] and "TREO" in lines[i])
    header = compact(lines[start])
    units = single(l.split() for l in lines[start+1:pos] if l.strip().startswith("(000)"))
    check(header.startswith("Tonnes ") and "TREO TREO + " in header)
    check(len(re.sub(r"TREO \+ \w+", "combined", header).split()) == len(units))
    col = header.split().index("TREO")
    check(units[col] == "(ppm)" and compact(lines[pos-1]) == "Measured")
    j = single(i for i in range(pos+1,min(len(lines),pos+10)) if compact(lines[i]) == "Indicated")+1
    parts = [lines[n].split() for n in (pos,j)]
    check(all(len(part)==len(units) for part in parts))
    records = [(p[0],"kt",p[col],"ppm") for p in parts]
    mass = sum(number(t) for t,_,_,_ in records)
    check(mass>0)
    average = sum(number(t)*number(g) for t,_,g,_ in records)/mass
    _, lo, hi = reported_interval(rows["value"])
    check(rows["unit"] == "ppm" and lo <= average <= hi)
    return witness(rows, rows["page"], [start+1,pos+1,j+1], "separate classification bands", records, "TREO")


def printed_subtotals(group, lines):
    """Constrain both M+I subtotals to the caption with the selected cutoff."""
    row, other, scope = (single(group[k]) for k in ("mi_ore_mt","inf_ore_mt","mre_scope"))
    check(row["category"] == "MEASURED_INDICATED_TOTAL" and row["unit"] == "Mt")
    check(scope["page"] == other["page"])
    start = line_index(lines, scope["quote"])
    stop = next((i for i in range(start+1,len(lines)) if lines[i].strip().startswith("Table ")), len(lines))
    check(start < line_index(lines,other["quote"]) < stop)
    check("Tonnes TREO" in compact(lines[start+1]) and "Contained" in lines[start+1])
    units = single(compact(s) for s in lines[start+1:start+6] if "Classification" in s)
    check(units.startswith("Classification (Mt) (%) ") and "TREO (t)" in units)
    fields = re.findall(r"([^ ]+) \(t\)", units)
    check(fields.count("TREO")==1)
    col = fields.index("TREO")-len(fields)
    positions = [single(i for i in range(start,stop) if compact(lines[i]).startswith(k+" Subtotal "))
                 for k in ("Measured","Indicated")]
    parts = [lines[p].split() for p in positions]
    check(all(len(part)==4+int("Ratio (%)" in units)+len(fields) for part in parts))
    _,lo,hi = reported_interval(row["value"])
    check(lo <= sum(number(part[2]) for part in parts) <= hi)
    return witness(other, other["page"], [start+1,*(p+1 for p in positions)], "subtotal contained tonnes",
                   [(p[col],"t") for p in parts], "TREO")


def paired_share(row, lines):
    pos = line_index(lines,row["quote"])
    header = single(i for i in range(max(0,pos-10),pos)
                    if set(MAGNET_OXIDES) <= set(compact(lines[i]).split()))
    labels = compact(lines[header]).split()
    units = compact(lines[header+1])
    values = lines[pos].split()
    check(header>0 and "In-Situ Grades" in lines[header-1] and values[0]=="Total")
    check(labels[-1] == "TREO" and units.endswith(("ppm % TREO "*4)+"ppm"))
    check(set(labels[-5:-1]) == set(MAGNET_OXIDES))
    prefix = len(values)-9
    check(prefix>=1 and len(re.sub(r"% (?:of HM|TREO)", "%", units).split()) == len(values))
    data = {}
    for i, name in enumerate(labels[-5:-1]):
        value, share = values[prefix+i*2:prefix+2+i*2]
        check(share.endswith("%"))
        _,g0,g1 = reported_interval(value)
        _,lo,hi = reported_interval(share[:-1])
        _,t0,t1 = reported_interval(values[-1])
        check(t0 > 0 and g0*100 <= hi*t1 and g1*100 >= lo*t0)
        data[name] = value
    check(row["unit"] == "ppm" and number(data[row["basis"]]) == number(row["value"]))
    return witness(row,row["page"],[header+1,pos+1],"paired absolute and relative columns",data,None)


def basket(row, lines):
    """Use TREO fraction, not price or fraction of basket price."""
    start = single(i for i,l in enumerate(lines) if re.fullmatch(
        r"Element Price US\$/kg % of TREO Basket Price US\$/Kg % of Basket Price",compact(l),re.I))
    check(start>0 and "Resource-Based" in lines[start-1])
    end = next((i for i in range(start+1,len(lines)) if not lines[i].strip()),len(lines))
    data, pos = {}, [start+1]
    for name in MAGNET_OXIDES:
        idx = single(i for i in range(start+1,end) if compact(lines[i]).startswith(name+" "))
        tokens = lines[idx].split()
        check(len(tokens)==5 and tokens[2].endswith("%") and tokens[4].endswith("%"))
        data[name] = tokens[2][:-1]
        pos.append(idx+1)
    check(start < line_index(lines,row["quote"]) < end)
    check(row["unit"] == "% of TREO" and number(data[row["basis"]]) == number(row["value"]))
    return witness(row,row["page"],pos,"basket TREO fraction",data,None)


def direct_panel(row, lines):
    """Primary panel and repeated column band must reconcile to printed MREO."""
    pos = line_index(lines, row["quote"])
    top = single(i for i in range(max(0,pos-12),pos) if "MREO" in lines[i] and "TREO" in lines[i])
    header = compact(lines[top]).split()
    units = single(compact(l).split() for l in lines[top+1:pos] if "%TREO" in compact(l))
    values = lines[pos].split()
    check(values[:2] == ["Grand","Total"] and row["unit"] == "% of TREO")
    check(header[0]=="Mineral" and len(values)-2==len(units)==len(header)-1)
    data = aligned(header[1:],units,values[2:])
    check(data["MREO"][1] == "%TREO" and number(data["MREO"][0]) == number(row["value"]))
    check(data["TREO"][1] == "ppm")
    end = min(pos+18,len(lines))
    cont = single(j for j in range(pos+1,end) if "resources continued" in compact(lines[j]).lower())
    total = single(j for j in range(cont+1,end) if compact(lines[j]).startswith("Grand Total "))
    check(not any(compact(l).startswith("Table ") for l in lines[pos+1:total]))
    extra = compact(lines[cont+1]).split()[1:]
    extra_units = single(l.split()[1:] for l in lines[cont+1:total] if l.strip().startswith("Category "))
    check(set(extra).isdisjoint(data))
    data.update(aligned(extra,extra_units,lines[total].split()[2:]))
    check(all(data[k][1]=="ppm" for k in MAGNET_OXIDES))
    _,lo,hi = reported_interval(data["MREO"][0])
    treo = number(data["TREO"][0])
    check(treo>0 and lo*treo <= sum(number(data[k][0]) for k in MAGNET_OXIDES)*100 <= hi*treo)
    compounds = {k:data[k][0] for k in MAGNET_OXIDES}
    return witness(row,row["page"],[top+1,pos+1,total+1],"continued magnet panel",compounds,None)


def aligned(keys, units, values):
    check(len(set(keys))==len(keys))
    return {k:(v,u) for k,u,v in zip(keys,units,values,strict=True)}


def adjoining_panel(group, lines, following):
    """Require resource name, layer, cutoff, TREO and the independent MREO control."""
    row, grade = (single(group[k]) for k in ("magnet_reo","inf_treo_grade"))
    check(grade["quote"] == row["quote"] and row["unit"] == "ppm" and grade["unit"]=="%")
    check(set(row["metadata"]["group_definition"]["members"])==set(MAGNET_OXIDES))
    check(row["category"] == "INFERRED_ONLY" and row["material"]=="WHOLE_ORE")
    line_index(lines, row["quote"])
    caption = r"Estimate of Mineral Resources for (.+?) Project\b"
    scope = single(re.findall(caption,lines[0]))
    check(scope == single(re.findall(caption,following[0])))
    check("MREO" in compact(" ".join(lines[:10])))
    check(row["page"]==grade["page"] and number(row["quote"].split()[-1])==number(row["value"]))
    material = single(compact(s) for s in lines[:5] if "TREO - CeO2" in s)
    check(material in map(compact,following[:5]))
    labels = single(l.split()[2:] for l in following if compact(l).startswith("(domain) Total "))
    start = single(i for i,l in enumerate(following) if compact(l).startswith("All Inferred "))
    vals = following[start].split()[2:]
    units = single(l.split()[1:] for l in following[:start] if compact(l).startswith("class (ppm)"))
    check(units == ["(ppm)"]*len(vals) and vals[0]==row["quote"].split()[3])
    check(number(vals[1]) == number(grade["value"])*10000 and len(vals)>2)
    check(len(labels)==len(set(labels)))
    compounds = dict(zip(labels,vals[2:],strict=True))
    check(sum(number(compounds[k]) for k in MAGNET_OXIDES) == number(row["value"]))
    return witness(row,row["page"]+1,[1,start+1],"adjacent classified oxide panel",compounds,None)


def recover(group, role, pages):
    """Iterate anchored supplements using physical locations in a single version."""
    def read(row):
        return pages(row["sha256"],row["page"])

    if role.endswith("_kt"):
        ore, grade = (role.split("_")[0]+s for s in ("_ore_mt","_treo_grade"))
        for name in (grade,ore):
            for row in group.get(name,()):
                if row["metadata"].get("usable_as_parent_operand") is False:
                    continue
                yield row, lambda row=row: paired_text(row, read(row))
                if name == grade:
                    yield row, lambda row=row: combined_grade(row, read(row))
                    if role.startswith("mi_") and row["category"]=="MEASURED_INDICATED_TOTAL":
                        yield row, lambda row=row: split_class(row,read(row))
        if role.startswith("mi_") and group.get("mi_ore_mt") and group.get("inf_ore_mt"):
            row = group["inf_ore_mt"][0]
            yield row, lambda row=row: printed_subtotals(group,read(row))
    elif role == "magnet_reo":
        for row in group.get("el_dy2o3",()):
            if row["unit"] == "% of TREO":
                yield row, lambda row=row: basket(row,read(row))
    elif role in ("ndpr","hree_dytb"):
        for row in group.get("el_pr6o11" if role=="ndpr" else "el_tb4o7",()):
            if row["unit"] == "ppm":
                yield row, lambda row=row: paired_share(row,read(row))
        if group.get("mre_scope"):
            for row in group.get("magnet_reo",()):
                if row["unit"] == "% of TREO":
                    yield row, lambda row=row: direct_panel(row,read(row))
                if row["unit"] == "ppm" and group.get("inf_treo_grade"):
                    yield row, lambda row=row: adjoining_panel(group,read(row),pages(row["sha256"],row["page"]+1))
