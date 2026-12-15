"""Read local resource panels while retaining the original word IDs and enclosing context."""
from collections import defaultdict
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.resource_table_layout import Span
from au_ree_v3.resource_table_binding import (
    candidate_header_role, candidate_header_unit, has_non_resource_material_header,
    column_spans_overlap, layout_line_spans,
)
from research.census_recovery import evidence_links as evidence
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


# A table date identifies a reporting period, never an effective day inferred from a cover.
_ESTIMATE = re.compile(r"\b(?:mineral resources?(?: estimat(?:ion|e))?|MRE)\b", re.I)
_CHEMISTRY = re.compile(r"\b(?:TREO|REO|MREO|NdPr|rare earth oxides?)\b", re.I)
_BOUNDARY = re.compile(r"^(?:table\s+\d+|figure\s+\d+|appendix\b|ore reserves?\b)", re.I)
_PERIOD = re.compile(rf"\b({evidence.MONTH}) (20\d\d)\b", re.I)
_NOTE = re.compile(r"\b(?:as of|as at|effective(?: date)?(?: is| of)?)\s*:?\s*$", re.I)
_AMBIGUOUS = re.compile(r"\b(?:previous|compar(?:is|ed)|historical|prior|forecast|planned|superseded)\b", re.I)


def _period_on_title(title):
    """A bare year, publication date or comparative caption is not a dated estimate."""
    if _AMBIGUOUS.search(title) or re.search(
        r"(?i)\b(?:published|announced|reporting|ended|released)\b", title
    ):
        return None
    months = list(_PERIOD.finditer(title))
    if len(months) != 1 or len(re.findall(r"\b20\d\d\b", title)) != 1:
        return None
    days = evidence.DAY.findall(title)
    try:
        return evidence.explicit_day(days[0] if days else "1 " + months[0][0])[:7]
    except ValueError:
        return None


def continuation_line(text, number):
    """Require the whole printed identifier and a continuation word, not 'content' or 'contained'."""
    key = re.escape(number)
    ref = re.compile(
        rf"^(?:notes? (?:for|to) table {key}(?![.\-]\d)\b|"
        rf"table {key}[ .:–()-]+cont(?:inued|['’]d)\b)",
        re.I,
    )
    for line, raw in enumerate(text.splitlines()[:10], 1):
        label = evidence.folded(raw)
        if ref.search(label):
            return line
        if _BOUNDARY.search(label):
            break
    return None


def page_links(pages):
    """Report adjacency only, not permission to inherit numbers, substance, or units."""
    for page, (first, following) in enumerate(zip(pages, pages[1:]), 1):
        candidates = [(n, m[1]) for n, t in enumerate(first.splitlines(), 1) if (m := evidence.TABLE.match(t))]
        if candidates:
            n, number = candidates[-1]
            next_line = continuation_line(following, number)
            if next_line:
                yield dict(page=page, line=n, next_line=next_line, number=number)


def _numbered_panel(pages, page, line, number):
    lines = pages[page - 1].splitlines()
    for n, text in enumerate(lines[line:], line + 1):
        text = evidence.folded(text)
        if _BOUNDARY.search(text):
            return
        if text:
            yield page, n, text
    if page >= len(pages):
        return
    # Carry notes only when the following page explicitly identifies this same table.
    linked = continuation_line(pages[page], number)
    if not linked:
        return
    for n, raw in enumerate(pages[page].splitlines()[linked - 1 :], linked):
        text = evidence.folded(raw)
        if n != linked and _BOUNDARY.search(text):
            break
        if text:
            yield page + 1, n, text


def _note_date(text, patterns, pid):
    if not _ESTIMATE.search(text) or _AMBIGUOUS.search(text):
        return None
    days = list(evidence.DAY.finditer(text))
    if len(days) != 1 or not _NOTE.search(text[: days[0].start()]):
        return None
    if named_subject(text, patterns) != [pid] or evidence.EXCLUDE.search(text):
        return None
    try:
        return evidence.explicit_day(days[0][0])
    except ValueError:
        return None


def _dated_panel(title, panel, patterns, pid, cutoff):
    classes = [
        i
        for i, (_, _, t) in enumerate(panel)
        if evidence.CLASS.search(t) and len(evidence.NUMBER.findall(t)) >= 2
    ]
    if not classes:
        return
    heading = " ".join(t for _, _, t in panel[: classes[0]])
    if (
        not re.search(r"(?i)\b(?:tonnes?|Mt|kt)\b", heading)
        or not re.search(r"(?i)\bTREO\b", heading)
        or evidence.EXCLUDE.search(heading)
    ):
        return
    days = []
    for pg, line, text in panel[classes[-1] + 1 :]:
        if day := _note_date(text, patterns, pid):
            days.append(dict(page=pg, line=line, quote=text, day=day))
    period = _period_on_title(title)
    if len({v["day"] for v in days}) > 1:
        return
    title_days = evidence.DAY.findall(title)
    if title_days:
        if not period or len(title_days) != 1:
            return
        printed = evidence.explicit_day(title_days[0])
        if printed > cutoff or (days and printed != days[0]["day"]):
            return
    if days:
        day = days[0]["day"]
        years = set(re.findall(r"\b20\d\d\b", title))
        if years and years != {day[:4]}:
            return
        if (period and period != day[:7]) or day > cutoff:
            return
        period = day[:7]
    from au_ree_v3.resource_statement_qualifiers import resource_effective_by_cutoff

    if period and (
        days or title_days or resource_effective_by_cutoff({"date": period, "precision": "MONTH"}, cutoff)
    ):
        return dict(period=period, notes=days, class_rows=len(classes))


def period_anchors(pages, page, patterns, pid, cutoff):
    """Return local, sourced month witnesses, without inferring same edition or projecting cells."""
    if not 1 <= page <= len(pages):
        raise ValueError("table page outside document")
    for line, raw in enumerate(pages[page - 1].splitlines(), 1):
        title = evidence.folded(raw)
        match = evidence.TABLE.match(title)
        if (
            not match
            or not _ESTIMATE.search(title)
            or evidence.EXCLUDE.search(title)
            or _AMBIGUOUS.search(title)
        ):
            continue
        if named_subject(title, patterns) != [pid]:
            continue
        panel = list(_numbered_panel(pages, page, line, match[1]))
        anchor = _dated_panel(title, panel, patterns, pid, cutoff)
        if anchor:
            yield dict(project=pid, page=page, line=line, caption=title, **anchor)


def passage_issue(text, patterns, pid):
    """Route a page-level coincidence back to its printed caption or section. No inference of ownership."""
    for n, line in enumerate(text.splitlines(), 1):
        label = evidence.folded(line)
        if re.search(r"(?i)\b(?:vesting upon|performance rights?|fair value|performance milestones)\b", label):
            return dict(line=n, quote=label, reason="financial context")
        table = evidence.TABLE.search(label) and _ESTIMATE.search(label)
        if not table and not re.match(r"(?i)^.{1,40}(?:rare earths? |REE )project\b", label):
            continue
        owners = named_subject(label, patterns)
        if owners and pid not in owners:
            return dict(
                line=n,
                quote=label,
                projects=owners,
                reason="another table subject" if table else "another project section",
            )
    return None


_ISSUER = re.compile(r"\bASX(?:\s*:\s*|\s+)([A-Z][A-Z0-9]{2})\b")


def _peer_day(lines, n):
    cited = []
    for j in range(max(1, n - 1), n + 1):
        text = lines[j - 1]
        cited.extend((j, t) for t in evidence.DAY.findall(text))
        for d, m, y in re.findall(r"\b(\d\d?)/(\d\d?)/(20\d\d)\b", text):
            if int(d) <= 12:  # Ambiguous numeric date without declared convention.
                return
            cited.append((j, f"{y}-{m.zfill(2)}-{d.zfill(2)}"))
    if len(cited) == 1:
        line, token = cited[0]
        try:
            return line, evidence.explicit_day(token)
        except ValueError:
            return


def peer_references(lines, pattern, ticker):
    """A peer's release date can direct a search. It cannot certify a deposit identity."""
    if not ticker:
        return
    for n, raw in enumerate(lines, 1):
        issuers = _ISSUER.findall(raw)
        if len(issuers) != 1 or issuers[0] == ticker:
            continue
        window = " ".join(lines[max(0, n - 5) : n + 2])
        if len(_ISSUER.findall(window)) != 1 or not re.search(r"\bJORC\b", window, re.I):
            continue
        hits = [j for j in range(max(1, n - 4), min(len(lines), n + 2) + 1) if pattern.search(lines[j - 1])]
        dated = _peer_day(lines, n)
        if not hits or not dated:
            continue
        line, day = dated
        yield dict(
            issuer=issuers[0],
            day=day,
            line=n,
            quote=evidence.folded(raw),
            mentions=hits,
            date_line=line,
            date_quote=evidence.folded(lines[line - 1]),
        )


def _section(lines, start, patterns):
    # Record context for rechecking the original. Even a unique name is not a scope assertion.
    for n in range(start - 1, max(0, start - 11), -1):
        title = evidence.folded(lines[n - 1])
        if not title:
            continue
        if _BOUNDARY.match(title) or _ESTIMATE.search(title):
            return dict(
                line=n,
                quote=title,
                subjects=named_subject(title, patterns),
                non_resource=bool(evidence.EXCLUDE.search(title)),
            )
        if NOTE_START.match(title) or len(evidence.NUMBER.findall(title)) >= 2:
            break
    return {}


def page_context(body, patterns, pid, ticker):
    """Resolve the next search separately from the page-wide alias and chemistry hits."""
    if not (_CHEMISTRY.search(body) and _ESTIMATE.search(body)):
        return
    lines = body.splitlines()
    tokens = list(classified_tokens([body]))
    headers = sorted({t["header"][0] for t in tokens})
    titles = [s for start in headers if (s := _section(lines, start, patterns))]
    peers = list(peer_references(lines, patterns[pid], ticker))
    reason = next(
        key
        for flag, key in (
            (not tokens, "seek printed class and unit"),
            (peers, "check issuer and tenure against peer citation"),
            (any(t["non_resource"] for t in titles), "exclude non-resource context"),
            (any(t["subjects"] and pid not in t["subjects"] for t in titles), "another project section"),
            (
                not titles or len(titles) != len(headers) or any(t["subjects"] != [pid] for t in titles),
                "seek uniquely titled classified table",
            ),
            (True, "check scope, period and chemistry in named section"),
        )
        if flag
    )
    return dict(
        reason=reason,
        tokens=len(tokens),
        token_sha256=digest(as_json(tokens)),
        headers=headers,
        titles=titles,
        peer_dates=peers,
        mentions=[n for n, s in enumerate(lines, 1) if patterns[pid].search(s)],
        projection_allowed=False,
    )


def inspect_original(pages, patterns, pid, cutoff):
    """Locate the missing evidence in an entire PDF, even when no numeric row was parsed."""
    titles, periods = [], []
    chemistry, classification, subject = [], [], []
    for pg, text in enumerate(pages, 1):
        if _CHEMISTRY.search(text):
            chemistry.append(pg)
        if patterns[pid].search(text):
            subject.append(pg)
        for line, raw in enumerate(text.splitlines(), 1):
            if evidence.CLASS.match(raw) and len(evidence.NUMBER.findall(raw)) >= 2:
                if not classification or classification[-1] != pg:
                    classification.append(pg)
            if not evidence.TABLE.match(raw) or not _ESTIMATE.search(raw):
                continue
            caption = evidence.folded(raw)
            titles.append(
                dict(page=pg, line=line, title=caption, assigned=named_subject(caption, patterns) == [pid])
            )
        if titles and titles[-1]["page"] == pg:
            periods.extend(period_anchors(pages, pg, patterns, pid, cutoff))
    tokens = list(classified_tokens(pages))
    classification = sorted(set(classification) | {r["page"] for r in tokens})
    joined = sorted(set(chemistry).intersection(classification, subject))
    joined = [pg for pg in joined if _ESTIMATE.search(pages[pg - 1])]
    cautions = [
        dict(page=pg, **issue) for pg in joined if (issue := passage_issue(pages[pg - 1], patterns, pid))
    ]
    route = next(
        label
        for ok, label in (
            (not pages, "unreadable"),
            (not chemistry, "seek REE oxide basis"),
            (not classification, "seek classified quantities"),
            (not joined, "seek co-located name, estimate, oxide and class"),
            (len(cautions) == len(joined), "check other sections or sources"),
            (not any(t["assigned"] for t in titles), "resolve table subject"),
            (not periods, "resolve table period"),
            (True, "recheck original basis and scope"),
        )
        if ok
    )
    return dict(
        pages=len(pages),
        continuations=list(page_links(pages)),
        chemistry=chemistry,
        classifications=classification,
        subject=subject,
        joined=joined,
        cautions=cautions,
        titles=titles,
        periods=periods,
        physical_units=tokens,
        next_search=route,
        projection_allowed=False,
    )


# Physical labels only. An Mt or % occurrence carries no ore/grade interpretation.
_ROW_NAME = re.compile(r"\b(?:inferred|indicated|measured|total)\b", re.I)
# Rectangular tables can print a heading with its unit or rotate headings,
# producing many blank text lines. Do not read through a second panel.
_RAIL_UNIT = re.compile(r"\(?(Mt|[Kk]t|ppm|%|t)\)?|\((M t|k t)\)")
_EMBEDDED = re.compile(r"([A-Za-z][\w +/.-]{0,24}?)(?:\s*\((Mt|kt|ppm|%|t)\)|\s+(Mt|kt|ppm|%))")
_CLASS_COLUMN = re.compile(r"(?i)^(?:classification|category)\b")
_OXIDE = re.compile(r"\b[A-Z][a-z]?\d*O\d+\b")
_MASS_TITLE = re.compile(r"(?i)^(?:ore )?(?:tonnes|tonnage|millions? of tonnes)\b")


def _printed_unit(span):
    if m := _RAIL_UNIT.fullmatch(span.text):
        return span, (m[1] or m[2]).replace(" ", "").replace("Kt", "kt")
    if re.fullmatch(r"\(0+(?:,0{3})+[’']?s?\)\s+\(t\)", span.text):
        return span, "t"
    if m := _EMBEDDED.fullmatch(span.text):
        if not re.search(r"(?i)cut[ -]?off|\b(?:per|to|from|below|above)\b", m[1]):
            return span, m[2] or m[3]


def _compact_cells(line, page, n):
    # Split a single space only between explicit units or a run of decimal numbers.
    # In particular, never split thousands groups ("1 234") into two cells.
    for cell in layout_line_spans(line, page, n, disjoint=True):
        pieces = list(re.finditer(r"\S+", cell.text))
        if len(pieces) > 1 and (
            all(re.fullmatch(r"\(\w+\)|\(%\)", m[0]) for m in pieces)
            or all(
                (align.VALUE.fullmatch(m[0]) and "." in m[0]) or re.fullmatch(r"\d+%", m[0]) for m in pieces
            )
        ):
            for m in pieces:
                yield Span(page, n, cell.start_column + m.start(), cell.start_column + m.end() - 1, m[0])
        else:
            yield cell


def _ordered_units(lines, row, values, rail):
    """Order applies only to complete rows and a single contiguous unit strip."""
    if len(rail) < 3 or len({s.line for s, _ in rail}) != 1:
        return
    text = lines[rail[0][0].line - 1]
    stripe = re.search(r"(?:\([\w%/³]+\)\s+){2,}\([\w%/³]+\)\s*$", text)
    if not stripe or row[values[0].start_column - 1 :].split() != [v.text for v in values]:
        return
    headers = list(re.compile(r"\([\w%/³]+\)").finditer(text, stripe.start()))
    if len(headers) != len(values):
        return
    units = {h.start_column: (h, unit) for h, unit in rail}
    ordered = [(v, *units[m.start() + 1]) for v, m in zip(values, headers) if m.start() + 1 in units]
    if len(ordered) != len(rail):
        return
    # For equal adjacent units, precise column centring is immaterial to the
    # unit alone. Each change of unit must lie between the two numeric centres.
    centers = [v.start_column + v.end_column for v in values]
    for i, (left, right) in enumerate(zip(headers, headers[1:])):
        if left[0] != right[0]:
            midpoint = (left.start() + left.end() + right.start() + right.end() + 2) / 2
            if not centers[i] < midpoint < centers[i + 1]:
                return
    if any(
        centers[j] < headers[j].start() * 2 - 8 or centers[j] > headers[j].end() * 2 + 10 for j in (0, -1)
    ):
        return
    if not any(abs(c - m.start() - m.end() - 1) <= 8 for c, m in zip(centers, headers)):
        return
    return ordered


def _header_lines(lines, page, n):
    """Stop at captions, narrative and a change of column schema within one caption."""
    labels = 0
    header = False
    crossed_row = False
    for k in range(n - 1, max(0, n - 81), -1):
        line = lines[k - 1]
        if not line.strip():
            continue
        if _BOUNDARY.search(line.strip()):
            return
        spans = list(_compact_cells(line, page, k))
        if sum(1 for s in spans if align.VALUE.fullmatch(s.text)) >= 2:
            if header:
                return
            crossed_row = True
            continue
        units = [u for s in spans if (u := _printed_unit(s))]
        if not units and (
            NOTE_START.match(line.strip())
            or (crossed_row and _CLASS_COLUMN.match(line.strip()))
            or sum(bool(_OXIDE.fullmatch(s.text)) for s in spans) >= 2
            or re.match(r"(?i)^\s*%\s+of\b", line)
        ):
            return
        if len(line.split()) > 10 and line.rstrip().endswith("."):
            return
        labels += 1
        if labels > 24:
            return
        if units:
            header = True
            yield from units
        elif header and (len(spans) != 1 or len(line.split()) > 2):
            return
        if _CLASS_COLUMN.match(line.strip()):
            return


def _leading_mass(lines, values, rail):
    # A wide, skewed header may not centre over the numbers in a text rendering.
    # Require an explicit adjacent class and mass field with no intervening placeholder.
    left, right = values[:2]
    if not rail:
        return
    heading, unit = min(rail, key=lambda item: item[0].start_column)
    if unit not in ("Mt", "kt", "t") or not _MASS_TITLE.match(heading.text):
        return
    line = lines[heading.line - 1]
    prefix = line[: heading.start_column - 1].strip()
    if not prefix and heading.line > 1:
        prefix = lines[heading.line - 2][: heading.start_column - 1].strip()
    if not CLASS_HEADER.fullmatch(prefix):
        return
    tail = line[heading.end_column :]
    limit = heading.end_column + len(tail) - len(tail.lstrip())
    if not tail.strip():
        limit = heading.end_column
    lead = lines[left.line - 1][: left.start_column - 1].strip()
    if not _ROW_NAME.fullmatch(lead) or right.start_column <= heading.end_column:
        return
    if heading.start_column <= left.end_column and left.start_column <= limit:
        if all(s == heading or s.start_column > left.end_column for s, _ in rail):
            return left, heading, unit


def _aligned_units(values, rail):
    # Two centred fields can differ by a few print columns in a proportional font.
    # Require a unique mutual nearest neighbour, even if an adjacent value is missing.
    def centers(span):
        yield span.start_column + span.end_column
        # A right-aligned number may align with the parenthesised suffix of
        # its heading. Preserve the complete label including any scale.
        suffix = re.search(r"\((?:Mt|[Kk]t|t|ppm|%)\)$", span.text)
        if suffix:
            yield span.start_column + suffix.start() + span.end_column

    headers = [s for s, _ in rail]
    positions = {v: tuple(centers(v)) for v in headers + values}

    def nearest(span, others):
        scores = [(min(abs(a - b) for a in positions[span] for b in positions[s]), s) for s in others]
        best = min((delta for delta, _ in scores), default=9)
        choices = [s for delta, s in scores if delta == best and delta <= 8]
        return choices[0] if len(choices) == 1 else None

    aligned = {h: nearest(h, values) for h in headers}
    for header, unit in rail:
        value = aligned[header]
        if (
            value
            and nearest(value, headers) == header
            and not any(
                other != header
                and other_unit != unit
                and other.line != header.line
                and aligned[other] == value
                for other, other_unit in rail
            )
        ):
            yield value, header, unit


def classified_tokens(pages):
    """Search without page hints. Return page-local unit witnesses, never approved observations."""
    for page, body in enumerate(pages, 1):
        if not (_CHEMISTRY.search(body) or evidence.RESOURCE.search(body)):
            continue
        lines = body.splitlines()
        for n, row in enumerate(lines, 1):
            category = _ROW_NAME.search(row)
            if not category or len(category.string[: category.start()].split()) > 4:
                continue
            values = [
                v
                for v in _compact_cells(row, page, n)
                if v.start_column > category.end() and align.VALUE.fullmatch(v.text)
            ]
            if len(values) < 2:
                continue
            prefix = row[category.end() : values[0].start_column - 1].strip()
            if len(prefix.split()) > 1 or re.search(r"\d", prefix):
                # A fused leading quantity makes all remaining offsets suspect.
                continue
            rail = list(_header_lines(lines, page, n))
            ordered = _ordered_units(lines, row, values, rail)
            matches = ordered or list(_aligned_units(values, rail))
            first = _leading_mass(lines, values, rail)
            if first and not any(v == first[0] or s == first[1] for v, s, _ in matches):
                matches.insert(0, first)
            for value, header, unit in matches:
                yield dict(
                    page=page,
                    line=n,
                    column=value.start_column,
                    printed_header=header.text,
                    raw=value.text,
                    unit=unit,
                    header=[header.line, header.start_column, header.end_column],
                    category_token=category[0],
                    method="complete unit sequence" if ordered else "aligned unit only",
                    projection_allowed=False,
                )


def supplement_values(pages, rows):
    known = {(v["page"], v["line"], v["column"]) for v in rows}
    from itertools import chain
    from au_ree_v3.sand_layout import sand_tokens
    for v in chain(classified_tokens(pages),sand_tokens(pages)):
        if (v["page"], v["line"], v["column"]) not in known:
            known.add((v["page"],v["line"],v["column"]))
            yield v
