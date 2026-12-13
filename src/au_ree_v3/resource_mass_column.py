"""Locate the whole-ore lane of a selected classified mineral resource statement."""

import re

from .census_resource_quantity_lanes import RESOURCE_MASS_CLASSES, unique_match
from .census_statement_link import compact
from .resource_table_binding import layout_line_spans, column_spans_overlap

_BOUNDARY = re.compile(r"^(?:table\s+[a-z0-9]|notes?\b|figure\b)|\b(?:reserves?|sensitivity|exploration target|"
                       r"mineral resources?|concentrate|tailings|feed|production)\b", re.I)
_NUMBER = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_MASS = re.compile(r"(?:tonnes?\d?|material|ore|tonnage|million|\(?Mt\)?)", re.I)


def _class_group(block, page):
    """The overall group may follow named subdomains only under an explicit Total heading."""
    for start, (_, text) in enumerate(block):
        if not text.lstrip().lower().startswith("measured "):
            continue
        rows = block[start:start + 4]
        spans = [layout_line_spans(line, page, i + 1) for i, line in rows]
        if any(len(row) < 2 or not _NUMBER.fullmatch(row[1].text) for row in spans):
            continue
        if [row[0].text.title() for row in spans] != list(RESOURCE_MASS_CLASSES):
            continue
        previous = block[:start]
        if any(re.match(r"\s*(?:Measured|Indicated|Inferred|Subtotal)\b", line, re.I) for _, line in previous):
            if not previous or compact(previous[-1][1]).lower() != "total":
                continue
        yield rows, [row[1] for row in spans]


def _column(header, values):
    """Use actual character positions. Adjacent in-situ mineral Mt must never supply the ore label."""
    aligned = [cell for cell in header if any(column_spans_overlap(cell, val) for val in values)]
    if any(not _MASS.fullmatch(cell.text) for cell in aligned):
        return
    unit = unique_match(c for c in aligned if c.text.strip("()").lower() in {"mt", "million"})
    if unit is None or not all(column_spans_overlap(unit, val) for val in values):
        return
    labels = [c for c in aligned if c != unit and column_spans_overlap(c, unit)]
    if not labels or (unit.text.lower() == "million" and not any(c.text.lower() == "tonnes" for c in labels)):
        return
    return dict(unit=unit.to_dict(), labels=[c.to_dict() for c in labels], values=[v.to_dict() for v in values])


def _block(lines, title):
    for i in range(title + 1, len(lines)):
        text = compact(lines[i])
        if _BOUNDARY.search(text):
            break
        if text and text.casefold() != "for personal use only":
            yield i, lines[i]


def classified_mass(page_text, anchor, inferred):
    """Return a complete proof or abstain. Do not borrow headers from adjacent estimates."""
    source = anchor["evidence"]
    page = source["page"]
    title = compact(source["quote"])
    lines = page_text.splitlines()
    index = unique_match(i for i, line in enumerate(lines) if compact(line) == title)
    if index is None or not re.search(r"\bmineral resources?\b", title, re.I):
        return
    if _BOUNDARY.search(re.sub(r"^Table\s+\S+|\bMineral Resources?\b", "", title, flags=re.I)):
        return
    if not _compatible(anchor, inferred, title):
        return
    block = list(_block(lines, index))
    group = unique_match(_class_group(block, page))
    if not group:
        return
    printed, values = group
    quote = compact(inferred["evidence"]["quote"])
    if quote != compact(printed[2][1]) or sum(compact(line) == quote for line in lines) != 1:
        return
    first = next(i for i, line in block if re.match(r"\s*Measured\b", line, re.I))
    header = [(i, line) for i, line in block if i < first]
    if any(re.match(r"^\s*(?:20\d{2}|[a-z]+ (?:domain|deposit|zone|area))\b", line, re.I)
           for _, line in header) and compact(lines[printed[0][0]-1]).lower() != "total":
        return
    spans = [c for i, line in header for c in layout_line_spans(line, page, i + 1)]
    lane = _column(spans, values)
    if lane:
        lane.update(caption=title, caption_line=index + 1, statement_id=anchor["statement_id"],
                    witness_statement_id=inferred["statement_id"], sha256=source["sha256"], page=page)
        rows = [(i, compact(line), value.text) for (i, line), value in zip(printed, values, strict=True)]
        return " ".join(compact(line) for _, line in header), rows, lane


def _compatible(anchor, inferred, title):
    if inferred.get("material") != "WHOLE_ORE" or inferred.get("basis") not in {"ORE", "", None}:
        return False
    if inferred.get("origin") != "AS_REPORTED_RESOURCE" or not inferred.get("statement_id"):
        return False
    if inferred.get("raw_unit") not in (None,"", "Mt") or inferred.get("unit") != "Mt":
        return False
    if any("OCR_UNCHECKED" in v.get("badges", ()) for v in (anchor, inferred)):
        return False
    limits = [v["evidence"].get("metadata", {}).get("cutoff") for v in (anchor, inferred)]
    limits = [({"operator": ""} | x) if isinstance(x, dict) and x else x for x in limits]
    if all(limits) and limits[0] != limits[1]:
        return False
    for k in ("statement_date", "cutoff"):
        if anchor.get(k) and inferred.get(k) and anchor[k] != inferred[k]:
            return False
    if any(anchor["evidence"].get(k) != inferred["evidence"].get(k) for k in ("sha256","page")):
        return False
    scope = compact(anchor.get("scope") or anchor["value"])
    named = scope and re.search(r"(?<!\w)" + re.escape(scope) + r"(?!\w)", title)
    return bool(named and (title == inferred.get("scope")
                or (inferred.get("scope") == scope and inferred["statement_id"] == anchor["statement_id"])))
