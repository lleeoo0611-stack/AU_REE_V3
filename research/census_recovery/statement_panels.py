"""Read local resource panels while retaining the original word IDs and enclosing context."""
from collections import defaultdict
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.resource_table_binding import (
    candidate_header_role, candidate_header_unit, has_non_resource_material_header,
    column_spans_overlap, layout_line_spans,
)
from research.census_recovery import table_alignment as align
from research.census_recovery.binding_review import named_subject
from research.census_recovery.page_review import line_ranges


CLASS_HEADER = re.compile(r"(?i)(?:JORC(?: 2012)? )?(?:Class(?:ification)?|Category|Resource (?:category|classification))")
CAPTION = re.compile(r"(?i)^(?:table\s*\d+[a-z]?\b.*(?:mineral resources?|\bMRE\b)|.{1,75} mineral resource estimate\b)")
CUTOFF = re.compile(r"(?i)\bcut[ –-]?off\b")
CLASS = re.compile(r"(?i)\b(?:measured|indicated|inferred|M\s*&\s*I)\b")
MASS = re.compile(r"(?i)\d\s*(?:Mt\b|million tonnes?\b)")
VALUE = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
PAIR = re.compile(
    rf"(?<![\w.,+<~>\-])(?P<ore>{VALUE})\s*(?P<unit>Mt|million tonnes?)\s*"
    rf"(?:@|at|of|(?:at )?(?:an )?averag(?:ing|e(?: grade of)?)|grading|containing)\s*"
    rf"(?P<grade>{VALUE})\s*(?P<basis>ppm|%)\s*TREO\b(?!\s*(?:[-–−/+]|minus|less|equivalent|excl|cut[ -]?off))", re.I)
UNSAFE = re.compile(r"(?i)\b(?:exploration target|reserves?|concentrate|tailings|historical|conceptual|"
                    r"potential resource|non[- ]JORC|analogue|equivalent|drilling intercept|no resource)\b")


def role(label):
    """Read the header as a whole. A threshold is never an assay."""
    label = " ".join(label.split())
    if CLASS_HEADER.fullmatch(label):
        return "category"
    if CUTOFF.search(label):
        return "cutoff"
    if re.fullmatch(r"(?i)tonnage", label):
        return "tonnes"
    if (align.REJECT.search(label) or has_non_resource_material_header(label)
            or re.search(r"(?i)\bcontained\b",label) and not re.search(r"(?i)\bTREO\b",label)):
        return "other"
    standard = align.header(" ".join(re.sub(r"[()\[\]]", " ", label).split()))
    if standard:
        return standard[0]
    unit = candidate_header_unit(label)
    cell = candidate_header_role(label, unit) if unit else None
    if not cell:
        return "other"
    return {"ore_mt": "tonnes", "grade": "grade", "contained_treo_kt": "contained"}.get(cell[0], "other")


def header_columns(packet, cells, start, stop):
    stacks = defaultdict(list)
    for i, c in enumerate(cells):
        if c["row"] < start or c["row"] >= stop:
            continue
        for j in range(c["col"], c["col"] + c["width"]):
            stacks[j].append(i)
    for col, indices in sorted(stacks.items()):
        indices.sort(key=lambda i: cells[i]["row"])
        label = " ".join(align.text(packet, cells[i]) for i in indices).strip()
        valid = all(not cells[i]["unmatched"] and cells[i]["row"] + cells[i]["height"] <= stop for i in indices)
        yield dict(col=col, cells=indices, label=label, role=role(label) if valid else "other")


def panels(packet, table):
    """Bound the header at a printed category column. Never drop an intervening tier."""
    cells = table["cells"]
    rows = defaultdict(list)
    for c in cells:
        rows[c["row"]].append(c)
    data = {n for n, row in rows.items() if any(align.CATEGORY.fullmatch(align.text(packet,c)) for c in row)}
    for first in sorted(data):
        if first-1 in data:
            continue
        start = next((n for n in range(first-1, max(-1, first-5), -1)
                      if any(CLASS_HEADER.fullmatch(align.text(packet,c)) for c in rows.get(n, ()))), None)
        if start is None or not all(i in rows for i in range(start,first)):
            continue
        end = first+1
        while end in data:
            end += 1
        if any(c["row"] < start < c["row"] + c["height"] for c in cells):
            continue
        # Retain column-specific superheaders. A merged introduction is recorded separately.
        while start > 0 and start-1 in rows and start-1 not in data and len(rows[start-1]) > 1:
            start -= 1
        if start > 0 and len(rows[start-1]) == 1:
            introduction = rows[start-1][0]
            if (introduction["unmatched"] or UNSAFE.search(align.text(packet,introduction))
                    or re.search(r"(?i)\b(?:MREO|NdPr|HREO|LREO|magnet|recovery|waste)\b",
                                 align.text(packet,introduction))):
                continue
        if any(align.VALUE.fullmatch(align.text(packet,c)) for j in range(start,first)
               for c in rows[j] if c["width"] == 1):
            continue
        columns = list(header_columns(packet,cells,start,first))
        yield start, first, end, columns


def nearby_caption(packet, cells, aliases):
    """Check both sides of the grid. An unrelated paragraph cannot name the table."""
    ids = [j for c in cells for j in c["words"]]
    if not ids:
        return [], []
    words = packet["words"]
    before, after = [], []
    for a,b in line_ranges(words):
        if b <= min(ids):
            before.append((a,b))
        elif a > max(ids):
            after.append((a,b))
    titles, subjects = [], set()
    for a,b in before[-2:] + after[:2]:
        text = " ".join(w["text"] for w in words[a:b])
        if CAPTION.search(text):
            titles.append(dict(start=a, end=b-1, quote=text))
            subjects.update(named_subject(text, aliases))
    return titles, sorted(subjects)


def signature(packet, pointer):
    cells = packet["tables"][pointer["table"]]["cells"]
    return tuple(tuple(cells[pointer[k]]["words"]) if pointer[k] is not None else ()
                 for k in ("category","tonnes","grade","contained"))


def panel_rows(packet, aliases):
    """Only a contiguous slice of the sealed cells is passed back to the existing checker."""
    known = {signature(packet,r) for r in align.proposals(packet)}
    for number, table in enumerate(packet["tables"]):
        for start, first, end, cols in panels(packet, table):
            indices = [i for i,c in enumerate(table["cells"]) if start <= c["row"] < end]
            cells = [table["cells"][i] for i in indices]
            bounded = dict(packet, tables=[dict(table, cells=cells)])
            titles, subjects = nearby_caption(packet, cells, aliases)
            pointers = list(align.proposals(bounded))
            ref = digest(as_json(bounded))
            findings = align.check(bounded, as_json(dict(packet=ref, pointers=pointers)))
            results = []
            for pointer, (status, data) in zip(pointers,findings,strict=True):
                key = signature(bounded, pointer)
                row = cells[pointer["category"]]["row"]
                limits = [c for c in cols if c["role"]=="cutoff"]
                cutoff = [indices[i] for i,c in enumerate(cells) if c["row"]==row
                          and len(limits)==1 and c["col"]==limits[0]["col"] and c["width"]==c["height"]==1
                          and not c["unmatched"] and align.VALUE.fullmatch(align.text(packet,c))]
                origin = {k:indices[i] for k,i in pointer.items() if k!="table" and i is not None}
                results.append(dict(row=row, original_cells=origin, status=status, data=data, new=key not in known,
                                    cutoffs=cutoff, tokens=key))
                known.add(key)
            yield dict(table=number, start=start, first=first, stop=end, columns=cols, titles=titles,
                       subjects=subjects, panel=ref, indices=indices, results=results)


def nearby_subject(lines, start, end, patterns):
    """Never borrow a name from the following paragraph or a distant page heading."""
    local = named_subject(" ".join(lines[start:end+1]), patterns)
    if local:
        return local, (start,end)
    for i in range(start-1, max(-1,start-4), -1):
        if not lines[i] or CAPTION.search(lines[i]):
            break
        found = named_subject(lines[i], patterns)
        if found:
            return found, (i,end)
    return [], (start,end)


def narratives(text, patterns):
    """Extract contiguous class, ore and grade witnesses. Never invent a category or apply a cut-off."""
    if not (re.search("TREO",text,re.I) and MASS.search(text) and CLASS.search(text)):
        return
    lines = [" ".join(s.split()) for s in text.splitlines()]
    for pos, line in enumerate(lines):
        if not MASS.search(line):
            continue
        left = max(0,pos-2)
        right = min(len(lines)-1,pos+2)
        window = " ".join(lines[left:right+1])
        if not CLASS.search(window) or not re.search("TREO",window,re.I):
            continue
        context = " ".join(lines[pos:right+1])
        matches = [m for m in PAIR.finditer(context) if m.start()<len(line)]
        for m in matches or [None]:
            yield narrative_record(lines,pos,m,patterns)


def narrative_record(lines, pos, match, patterns):
    start, end = pos, pos
    pair = None
    if match:
        while end < len(lines)-1 and len(" ".join(lines[pos:end+1])) < match.end():
            end += 1
        pair = match.groupdict()
    if not CLASS.search(lines[pos]) and pos and lines[pos-1] and not lines[pos-1].endswith((".", ";")):
        start -= 1
    quote = " ".join(lines[start:end+1])
    subjects, region = nearby_subject(lines,start,end,patterns)
    tags = list(dict.fromkeys(m[0].casefold() for m in CLASS.finditer(quote)))
    if not pair:
        issue = "no exact ore and TREO pair"
    elif any(not x for x in lines[start:end+1]) or re.search(r"[.;!?]\s", quote[:quote.index(match[0])]):
        issue = "separate statements"
    elif UNSAFE.search(quote) or not re.search(r"(?i)\b(?:resources?|MRE)\b",quote):
        issue = "unconfirmed resource context"
    elif len(tags)!=1 or len(list(MASS.finditer(quote))) != 1 or len(list(PAIR.finditer(quote)))!=1:
        issue = "ambiguous class or multiple amounts"
    elif not subjects or len(subjects)>1:
        issue = "missing or conflicting local subject"
    else:
        issue = None
    return dict(line=start+1, end=end+1, quote=quote, subjects=subjects, subject_lines=[i+1 for i in region],
                pair=pair, classification=tags, issue=issue, offset=match.start() if match else None)


# Physical text lines and table-local row indices are different coordinate systems.
NEXT_BLOCK = re.compile(r"(?i)^(?:table\s*\d|figure\s*\d|appendix\b|section\b|references\b|source\s*:)")
AGGREGATE_LINE = re.compile(r"(?i)\b(?:m(?:easured)?\s*\+\s*)?ind(?:icated)?\s*\+\s*inf(?:erred)?\b")
CLASS_LINE = re.compile(r"(?i)\b(?:M\s*&\s*I|measured(?:\s+(?:and|&)\s+indicated)?|indicated|inferred|sub[ -]?total|total)\b")
NOTE_START = re.compile(r"(?i)^(?:notes?\b|[⁰¹²³⁴⁵⁶⁷⁸⁹*†‡•]|\(\d+\)|\d+[.)]\s|(?:all |figures |totals? |numbers? ).*(?:cut.off|round|expressed|reported|exclude|include))")
UNIT_TERM = re.compile(r"(?i)(?<!\w)(?:kg/t|ppm|g/t|kt|mt|tonnes?|t)\b|%")
HEADING_TERM = re.compile(r"(?i)\b(?:classification|grade|category|resource|tonnage|domain|geology|prospect|layer|deposit|treo|[a-z]{1,2}\d*o\d+)\b")


def row_class(text):
    """Only the label before the first number can identify a category."""
    combined = AGGREGATE_LINE.search(text)
    if combined and re.search(r"\d",text[combined.end():]):
        return "combined total"
    text = re.sub(r"\(\d+\)", "", text.strip())
    prefix = re.split(r"(?<!\w)\d", text, maxsplit=1)[0]
    match = CLASS_LINE.search(prefix)
    if match and (len(prefix)<len(text) or re.search(r"-\s+-",text)) and not HEADING_TERM.search(prefix):
        return match[0]
    return None


def header_band(lines, row, low):
    """Locate the contiguous header/units above this row, stopping at a previous data band."""
    seen = False
    start = row
    for n in range(row-1, low-1, -1):
        text = lines[n-1].strip()
        if not text:
            continue
        if NEXT_BLOCK.match(text) or NOTE_START.match(text):
            break
        if row_class(text) or (not HEADING_TERM.search(text) and len(re.findall(r"(?<!\w)\d[\d.,]*\b", text)) >= 2):
            if seen:
                break
            continue
        if HEADING_TERM.search(text) or UNIT_TERM.search(text):
            if len(text.split()) > 32 or re.search(r"(?i)\b(?:reported|calculated|announced|constrained)\b",text):
                break
            start,seen = n,True
        elif seen:
            break
    return start


def physical_context(lines, caption, row):
    """Return one printed panel, with explicit physical line numbers. Do not borrow adjacent notes."""
    if not (0 < caption <= len(lines) and 0 < row <= len(lines)) or caption == row:
        return None
    low = caption+1 if caption < row else max(1,row-30)
    start = header_band(lines,row,low)
    if start >= row:
        return None
    header, classes, notes = [], [], []
    in_body = False
    for n in range(start, len(lines)+1):
        text = lines[n-1].strip()
        if not text or n == caption:
            continue
        if NEXT_BLOCK.match(text):
            break
        category = row_class(text)
        if notes and n>notes[-1]+1 and not NOTE_START.match(text):
            break
        if notes or (in_body and NOTE_START.match(text)):
            if category or (not NOTE_START.match(text) and
                    (re.match(r"(?i)^(?:category|classification|deposit|prospect|tonnes?)\b",text)
                     or re.search(r"(?i)\b(?:project|deposit)\s*(?:[–—-]|$)",text))):
                break
            notes.append(n)
        elif category:
            label = re.split(r"(?<!\w)\d|\s+-\s+",text,maxsplit=1)[0]
            classes.append((n,category if category=="combined total" else label.strip() or category))
            in_body = True
        elif not in_body and n < row:
            if HEADING_TERM.search(text) or UNIT_TERM.search(text) or not re.search(r"\d",text):
                header.append(n)
        elif n < row and HEADING_TERM.search(text) and UNIT_TERM.search(text):
            return None
        elif n >= row and not in_body:
            return None
        elif n > row and (HEADING_TERM.search(text) or len(text.split())>14):
            break
    if not header or row not in {n for n,_ in classes}:
        return None
    return dict(header=header,units=[n for n in header if UNIT_TERM.search(lines[n-1])],
                classes=classes,notes=notes)


def tier_columns(lines, pg, band):
    """Join only unambiguous overlapping column rails. Keep the full source tiers separately."""
    rails = []
    for n in band["header"]:
        tier = layout_line_spans(lines[n-1],pg,n,disjoint=True)
        for cell in tier:
            matches = [rail for rail in rails if column_spans_overlap(rail[0],cell)]
            if len(matches)==1 and sum(column_spans_overlap(matches[0][0],c) for c in tier)==1:
                matches[0].append(cell)
            else:
                rails.append([cell])
    result = []
    for rail in sorted(rails,key=lambda r:r[0].start_column):
        header = " ".join(c.text for c in rail)
        result.append(dict(label=header,spans=[[c.line,c.start_column,c.end_column] for c in rail]))
    # Some headers omit the mass scale and print 't' beside each quantity instead.
    for n,_ in band["classes"]:
        for value in layout_line_spans(lines[n-1],pg,n,disjoint=True):
            m = re.fullmatch(r"(?i)[\d.,]+\s*(t|kg/t|ppm|mt|kt|%)",value.text)
            if not m:
                continue
            columns = [c for c in result if any(a<=value.end_column and value.start_column<=b
                                                 for _,a,b in c["spans"])]
            if len(columns)==1:
                col = columns[0]
                col.setdefault("inline",{}).setdefault(m[1].lower(),[]).append(
                    [n,value.start_column+m.start(1),value.end_column])
    return result
