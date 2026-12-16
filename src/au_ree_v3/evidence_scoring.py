"""Measure retrieval against independent, physical PDF witnesses. Never issue a selection."""
from collections import defaultdict
import re

from .candidate_search import layout_pages, layout_text
from .documents import pdf_pages
from .sources import IntegrityError
from .resource_table_binding import incompatible_total_header

EVENT = "study_maturity_ord"
LEVELS = ("document", "page", "table", "scope", "row", "column", "unit", "cell", "evidence")
WORD = re.compile(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?|[^\W\d_]+|[%~±+−/\-]", re.UNICODE)
BOX = re.compile(r"PDF page (\d+), top-left points \[([0-9., -]+)\]")
TITLE = re.compile(r"^(table|figure)\s+(\d+)\b", re.I)


def tokens(text):
    """Ignore layout and grouping separators, preserving boundaries, signs and precision."""
    return tuple(t.replace(",", "") for t in WORD.findall(layout_text(text or "").casefold().replace("−","-")))


def _positions(needle, text):
    if needle:
        for i, token in enumerate(text):
            if token == needle[0] and text[i:i+len(needle)] == needle:
                yield i


def _box(c):
    locator = c.get("locator")
    match = BOX.fullmatch(locator) if isinstance(locator, str) else None
    if match and int(match[1]) == c["page"]:
        try:
            x, y, end, bottom = map(float, match[2].split(","))
        except ValueError:
            return None
        if x < end and y < bottom:
            return x, y, end, bottom


def _close(a, b):
    return len(a) == len(b) == 4 and all(abs(x-y) < 1.5 for x, y in zip(a,b))


def _number_index(target):
    # Store lines are 1-based Poppler offsets. A value may appear in several columns.
    quote = target.get("printed_line",target["quote"])
    pos = re.search(r"\bcolumns (\d+)-(\d+)", target.get("source_locator") or "")
    if pos:
        start, stop = int(pos[1])-1, int(pos[2])
        if tokens(quote[start:stop]) == tokens(target["value"]):
            return len(tokens(quote[:start]))
        return None
    positions = list(_positions(tokens(target["value"]), tokens(quote)))
    return positions[0] if len(positions) == 1 else None


def _envelope(parts):
    return [min(p[0] for p in parts), min(p[1] for p in parts),
            max(p[2] for p in parts), max(p[3] for p in parts)]


def _lanes(words):
    # Read raw PDF words independently from the candidate geometry and its header assignment.
    lanes = []
    for w in sorted(words, key=lambda t:t[1]+t[3]):
        y = (w[1]+w[3])/2
        if not lanes or y-lanes[-1][0] > 3.5:
            lanes.append((y, []))
        lanes[-1][1].append(w)
    return [(sorted(lane), " ".join(w[4] for w in sorted(lane))) for _,lane in lanes]


def _anchor_table(target, lanes):
    i = _number_index(target)
    if i is None:
        return "column occurrence unresolved"
    lines = [(j, lane) for j, (lane, text) in enumerate(lanes) if tokens(text)==tokens(target["quote"])]
    title = TITLE.match(target.get("table") or "")
    if title:
        captions = {j:m.groups() for j,(_,text) in enumerate(lanes) if (m:=TITLE.match(text.lower()))}
        expected = (title[1].lower(), title[2])
        # When captions are above the rows they can disambiguate multiple equal lines.
        bound = [(j,lane) for j,lane in lines if captions.get(max((k for k in captions if k<j),default=-1))==expected]
        if bound:
            lines = bound
    if len(lines) != 1:
        return "no unique printed row in original"
    j, lane = lines[0]
    parts = [w for w in lane for _ in tokens(w[4])]
    if i >= len(parts) or tokens(target["value"]) != tokens(parts[i][4])[:1]:
        return "source column offset ambiguous"
    target.update(row_box=_envelope(lane), locator=f"PDF page {target['page']}, top-left points {list(parts[i][:4])}")
    if title:
        positions = [k for k in captions if captions[k] == expected]
        if positions:
            target["table_box"] = _envelope(lanes[min(positions,key=lambda k:abs(j-k))][0])


def _anchor_text(target, blocks):
    quote = tokens(target["quote"])
    matches = [(i, raw) for i,(box,raw,_) in enumerate(blocks)
               if not target.get("bbox") or _close(box,target["bbox"])
               for _ in _positions(quote, tokens(raw))]
    if not matches and target["kind"]=="prose":
        for i,((a,left,_),(b,right,_)) in enumerate(zip(blocks,blocks[1:])):
            if abs(a[0]-b[0])<4 and -2<=b[1]-a[3]<=6 and not left.strip().endswith((".","?","!")):
                raw=left+" "+right
                matches.extend((i,raw) for _ in _positions(quote,tokens(raw)))
    if len(matches)!=1:
        return "no unique original text span"
    block, original = matches[0]
    target.update(block=block, original=layout_text(original))
    if target["kind"] == "prose" and len(list(_positions(tokens(target["value"]),quote))) != 1:
        return "quantity repeated in narrative"


def locate_originals(references, assets):
    """Input comes only from the pinned Store and hash-verified originals, never a ranked cell."""
    import pymupdf
    from .table_geometry import mupdf_words
    grouped = defaultdict(lambda:defaultdict(list))
    for ref in references.values():
        grouped[ref["sha"]][ref["page"]].append(ref)
    for h, pages in grouped.items():
        try:
            content = assets.read(h)
        except (IntegrityError, OSError):
            for group in pages.values():
                for t in group:
                    t["unresolved"]="original unavailable"
            continue
        printed = [p for p, ts in pages.items() if any(", line " in (t.get("source_locator") or "") for t in ts)]
        layout = pdf_pages(content,max(printed)) if printed else ()
        with pymupdf.open(stream=content,filetype="pdf") as doc:
            for p, blocks in zip(pages,layout_pages(content,list(pages)),strict=True):
                # Keep vertical marginalia out of horizontal lanes. Only unassigned
                # words are shared with the ranker, never its rows, roles or labels.
                lanes = _lanes((*w.bbox,w.text) for w in mupdf_words(doc[p-1]))
                for t in pages[p]:
                    if locator := re.search(r", line (\d+), columns ",t.get("source_locator") or ""):
                        lines=layout[p-1].splitlines()
                        pos=int(locator[1])-1
                        if not 0<=pos<len(lines) or tokens(lines[pos])!=tokens(t["quote"]):
                            t["unresolved"]="printed source line mismatch"
                            continue
                        t["printed_line"]=lines[pos]
                    failure = _anchor_table(t,lanes) if t["kind"]=="table" else _anchor_text(t,blocks)
                    if failure:
                        t["unresolved"]=failure
    return references


def _conflicts(a,b,key):
    return a.get(key) is not None and b.get(key) is not None and tokens(a[key])!=tokens(b[key])


def _column_conflict(a,b):
    if not a.get("header"):
        return False
    if b.get("header") and _conflicts(a,b,"header"):
        return True
    if b["role"] in {"grade","contained_treo_kt"} and incompatible_total_header(a["header"]):
        return True
    label="".join(tokens(a["header"]))
    species=set(re.findall(r"nd2o3|pr6o11|dy2o3|tb4o7|treo|mreo",label))
    if not species:
        return False
    role=b["role"]
    return species!={role.removesuffix("_ppm") if role.endswith("_ppm") else "treo"} or role=="ore_mt"


def _table_levels(a,b):
    ca, cb = _box(a), _box(b)
    if not ca or not cb or not b.get("row_box"):
        return set()
    if a.get("table_box") and b.get("table_box") and not _close(a["table_box"],b["table_box"]):
        return set()
    if _conflicts(a,b,"table"):
        return set()
    # A frozen candidate without caption metadata must fall on the exact anchored row.
    if not (cb[1] <= (ca[1]+ca[3])/2 <= cb[3]):
        return set()
    out={"table"}
    if any(_conflicts(a,b,k) for k in ("scope","material","cutoff","version")):
        return out
    out.add("scope")
    if _conflicts(a,b,"category") or tokens(a["quote"])!=tokens(b["quote"]):
        return out
    if a.get("row_box") and b.get("row_box") and not _close(a["row_box"],b["row_box"]):
        return out
    out.add("row")
    if _close(ca,cb) and not _column_conflict(a,b):
        out.add("column")
    return out


def _text_levels(a,b):
    if b.get("block") is None or not b.get("original"):
        return set()
    locator=a.get("locator")
    event=b["kind"]=="event"
    if event:
        if type(locator) is not int or locator!=b.get("block"):
            return set()
    elif not isinstance(locator,(tuple,list)) or len(locator)!=2 or locator[0]!=b.get("block"):
        return set()
    quote,span,body=tokens(b["quote"]),tokens(a["quote"]),tokens(b["original"])
    if not list(_positions(span,body)) or len(list(_positions(quote,span)))!=1:
        return set()
    if not event:
        start=locator[1]
        if not isinstance(start,int) or start<0 or tokens(a["quote"][start:])[:1]!=tokens(b["value"]):
            return set()
        if len(list(_positions(tokens(b["value"]),span)))!=1:
            return set()
    return {"scope","row","column"}


def _unit(unit):
    return {"million tonnes":"Mt","billion tonnes":"Bt","thousand tonnes":"kt","‘000 tonnes":"kt",
            "'000 tonnes":"kt","tonnes":"t"}.get(layout_text(unit),unit)


def levels(candidate,target):
    if (candidate["sha"],candidate["page"])!=(target["sha"],target["page"]) or target.get("unresolved"):
        return set()
    kind=target.get("kind","table")
    if candidate.get("kind",kind)!=kind or not tokens(target["quote"]):
        return set()
    out=_table_levels(candidate,target) if kind=="table" else _text_levels(candidate,target)
    if candidate["role"]!=target["role"]:
        out.discard("column")
    if "column" not in out:
        return out
    unit, expected = candidate.get("unit"),target.get("unit")
    if not unit or not expected:
        return out
    if unit!=expected and (kind=="event" or _unit(unit)!=_unit(expected)):
        return out
    out.add("unit")
    if tokens(candidate["value"]) and tokens(candidate["value"])==tokens(target["value"]):
        out.update(("cell","evidence"))
    return out


def matches(candidate,target):
    """Compatibility projection for the three evidence milestones."""
    hits=levels(candidate,target)
    return tuple(key for key in ("row","cell","evidence") if key in hits)


def same_position(candidate, target):
    """Compare an independently reviewed table position even when the role was misread."""
    if (candidate["sha"],candidate["page"])!=(target["sha"],target["page"]):
        return False
    a,b=_box(candidate),_box(target)
    return bool(a and b and _close(a,b))


def attrition(pool, target):
    """Follow a single witness through the same extraction pool, without intersecting top-k lists."""
    pages=list(map(tuple,pool["pages"]))
    key=(target["sha"],target["page"])
    page=pages.index(key)+1 if key in pages else None
    kind=target.get("kind","table")
    trace=pool.get("trace",pool["cells"])
    if kind=="event":
        # Event extraction has its own ordered list, not a ten-page resource pool.
        hit=next((i for i,c in enumerate(trace,1) if "evidence" in levels(c,target)),None)
        return dict(page_in_ten=page,event_position=hit,stage="event hit" if hit else "event miss")
    diagnostic=dict(page_in_ten=page,row_parsed=False,column=False,unit=False,
                    raw_rank=None,compatible_rank=None,returned_rank=None,reason=None)
    if not page or target.get("unresolved"):
        return dict(diagnostic,stage="unresolved" if target.get("unresolved") else "outside ten pages")
    if kind=="table" and "printed" in pool:
        diagnostic["row_parsed"]=any(
            tokens(t["quote"])==tokens(target["quote"]) and _close(t["row_box"],target["row_box"])
            for t in pool["printed"][page-1])
    for i,c in enumerate(trace,1):
        hits=levels(c,target)
        for level,field in (("row","row_parsed"),("column","column"),("unit","unit")):
            diagnostic[field] |= level in hits
        if "evidence" in hits:
            rank=c.get("rank") if "trace" in pool else i
            diagnostic.update(raw_rank=i,compatible_rank=rank,reason=c.get("reason"),
                              returned_rank=rank if rank and rank<=5 else None)
            if rank:
                break
    for field,stage in (("row_parsed","no parsed row or passage"),("column","unbound role or column"),
                        ("unit","unit mismatch"),("raw_rank","different value"),
                        ("compatible_rank","filtered"),("returned_rank","below five")):
        if not diagnostic[field]:
            return dict(diagnostic,stage=stage)
    return dict(diagnostic,stage="hit")
