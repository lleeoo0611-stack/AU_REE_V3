"""Locate directly labelled bulk percentages separately from mineral distributions."""
import re


def _positions(heading, preceding):
    if not re.search(r"\b(?:Category|Classification)\b.*\bTonnes\b",heading,re.I):
        return
    if not re.search(r"\b(?:HM|Mineral)\s*%",heading,re.I):
        return
    if not re.search("Slimes",preceding+heading,re.I) or "oversize" not in preceding.lower():
        return
    labels = list(re.finditer(r"\b(?:Ilmenite|Leucoxene|HITI?85|Rutile|Zircon|Monazite|Xenotime)\b",
                              heading,re.I))
    units = list(re.finditer("%",heading))
    if len(units)!=3 or not labels or len({m[0].lower() for m in labels})!=len(labels):
        return
    if units[0].start()<labels[0].start() and labels[-1].end()<=units[1].start():
        positions = (1,len(labels)+2,len(labels)+3)
    elif units[2].start()<labels[0].start():
        positions = (1,2,3)
    else:
        return
    return len(labels)+4, list(zip(positions,units,("heavy_mineral_grade","slimes","oversize"),strict=True))


def sand_tokens(pages):
    """Use header order only with complete numeric suffixes and a printed row classification."""
    for page,text in enumerate(pages,1):
        lines = text.splitlines()
        for top,heading in enumerate(lines[1:],1):
            layout = _positions(heading,lines[top-1])
            if not layout:
                continue
            width, mapping = layout
            for n,row in enumerate(lines[top+1:top+31],top+2):
                if not row.strip() or re.search(r"\b(?:Category|Classification|Notes?|Table)\b",row,re.I):
                    break
                cat = re.match(r"\s*(Measured|Indicated|Inferred|Total)\b",row,re.I)
                tail = re.search(r"(?:\s+\d[\d,]*(?:\.\d+)?){"+str(width)+r"}\s*$",row)
                if not cat or not tail or re.search(r"(?:[\d.%-]|n/a)\s*$",row[:tail.start()],re.I):
                    continue
                cells = list(re.finditer(r"\S+",row[tail.start():]))
                for pos,unit,role in mapping:
                    cell = cells[pos]
                    if "," in cell[0] or float(cell[0])>100:
                        continue
                    yield dict(page=page,line=n,column=tail.start()+cell.start()+1,printed_header="%",
                               raw=cell[0],unit="%",category_token=cat[1],header=[top+1,unit.start()+1,unit.end()],
                               method="ordered bulk percentages",role=role,projection_allowed=False)
