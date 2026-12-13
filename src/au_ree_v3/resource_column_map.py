"""Physical column intervals shared by native PDF and OCR resource tables."""

from bisect import bisect_right
import re

from .normalization import reported_interval
from .positioned_table_text import word_rails
from .researcher_resource_rules import cutoff_receipt

_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_HEADER = re.compile(
    r"category|classification|class|type|concentrate|tonnes?\d*|tonnage|ore|grade|contained|mass|mt|kt|t|%|ppm|"
    r"[a-z]{1,2}\d?o\d+|TREO|NdPr|DyTb|HREO|MREO|REO|CREO|LREO|density|SG|BD|(?:[TV]?HM|HMC)\d*(?:\((?:Mt|kt|t))?|Material|Zircon|Rutile|Leucoxene|Ilmenite|Monazite|Xenotime|cut[- ]?off",
    re.I,
)
_UNIT = re.compile(r"(?<!\w)(ppm|%|Mt|kt|t|tonnes?)(?!\w)", re.I)
_TOKEN = re.compile(r"(?:[<>≤≥]?\d+(?:,\d{3})*(?:\.\d+)?%?|[-–—]|n\.?a\.?|BDL)", re.I)
_CLASS = re.compile(
    r"\b(measured\s*(?:&|and|\+)\s*indicated|m\s*&\s*i|inferred|indicated|measured|total)\b", re.I
)
_EXCLUDE = re.compile(
    r"\b(?:hole\s*(?:id|no)|azimuth|dip|from\s+to|easting|northing|MGA\s*zone)\b|0\s+5\s+10\s*km", re.I
)
_NOTE = re.compile(r"^\s*(?:notes?\b|[¹²³⁴⁵⁶⁷⁸⁹]|\d[.)]\s+[A-Za-z])", re.I)
_ROLE = re.compile(r"\b(?:[a-z]{1,2}\d?o\d+|TREO|NdPr|DyTb|HREO|MREO)\b", re.I)


_OTHER_MASS = re.compile(r"\b(?:[TV]?HM|HMC|Zircon|Rutile|Leucoxene|Ilmenite|Monazite|Xenotime|concentrate)\d*\b", re.I)
_CONTINUED = re.compile(r"\(?\bcontinued\b\)?", re.I)
_CAPTION = re.compile(r"^\s*table\s+[a-z\d]|\b(?:resource estimate|ore reserve|exploration target)s?\b", re.I)


def _center(w):
    return (w[0] + w[2]) / 2


def _label(w):
    return w[4].translate(_SUB).strip("()[]:*, ")


def _header(words):
    hits = []
    for i, w in enumerate(words):
        label = _label(w)
        if not (_HEADER.fullmatch(label) or _ROLE.search(label)):
            continue
        # Preserve a detached operator even if its second analyte falls in the next lane.
        if _ROLE.search(label):
            if i + 1 < len(words) and re.fullmatch(r"[-+−–/]", words[i + 1][4]):
                w = (*w[:4], w[4] + " " + words[i + 1][4], *w[5:])
        hits.append(w)
    return hits


def _columns(levels):
    def anchors(level):
        return [w for w in level if not re.fullmatch("class(?:ification)?|category|type", _label(w), re.I)]

    # The lower unit row defines physical columns when a split species
    # name (TREO – CeO2) spans several words on the upper rail.
    seed = max(map(anchors, levels), key=len)
    units = [w for w in anchors(levels[-1]) if _label(w).lower() in {"ppm", "mt", "kt", "t", "%"}]
    if len(units) >= 2 and (
        len(units) == len(anchors(levels[-1]))
        or all(w[4].startswith("(") for w in units)
        and len(units) * 2 >= len(seed)
    ):
        seed = units
    centers = [_center(w) for w in seed]
    edges = [(l + r) / 2 for l, r in zip(centers, centers[1:])]
    labels = [[] for _ in centers]
    for level in levels:
        for w in anchors(level):
            labels[bisect_right(edges, _center(w))].append(_label(w))
    return centers, edges, [" ".join(v).replace("Tonnes Mt", "Mt").replace("Tonnes kt", "kt") for v in labels]


def _measurement(label, word):
    units = {u.lower() for u in _UNIT.findall(label)}
    units = {{"mt": "Mt", "tonne": "t", "tonnes": "t"}.get(u, u) for u in units}
    unit = next(iter(units)) if len(units) == 1 else ""
    if word.endswith("%") and unit and unit != "%":
        unit = ""
    if _OTHER_MASS.search(label) or re.search(r"\bTREO\s*[-+−–/]|[-+−–/]\s*TREO\b", label, re.I):
        return "", unit
    species = _ROLE.findall(label)
    role = ""
    if len(species) == 1:
        chem = species[0].lower()
        if chem == "treo":
            role = "treo_grade" if unit in {"%", "ppm"} else "treo_kt" if unit else ""
        elif chem in {"ndpr", "dytb", "mreo"}:
            role = {"ndpr": "ndpr", "dytb": "hree_dytb", "mreo": "magnet_reo"}[chem]
        elif chem[-1].isdigit():
            role = "el_" + chem
    elif not species and unit in {"Mt", "kt", "t"} and not re.search("contained|REO", label, re.I):
        role = "ore_mt"
    if len(species) > 1:
        role = ""
    if "cut" in label.lower():
        role = "mre_cutoff"
    return role, unit


def _row(table, words, page, line):
    centers, edges, labels = table["geometry"]
    tokens = [w for w in words if _TOKEN.fullmatch(w[4])]
    if not tokens or not centers:
        return
    prefix = " ".join(w[4] for w in words if _center(w) < _center(tokens[0]))
    match = _CLASS.search(prefix)
    kind = match[0].lower() if match else ""
    if kind and kind not in {"measured", "indicated", "inferred", "total"}:
        kind = "mi"
    used = set()
    for w in tokens:
        idx = bisect_right(edges, _center(w))
        if idx in used:
            table["ambiguous"] = True
        used.add(idx)
        role, unit = _measurement(labels[idx], w[4])
        item = {
            "table_id": table["table_id"],
            "page": page,
            "line": line,
            "bbox": list(w[:4]),
            "row_label": prefix,
            "classification": kind,
            "column_label": labels[idx],
            "role": role,
            "unit": unit,
            "value": w[4].rstrip("%"),
            "quote": " ".join(x[4] for x in words),
        }
        if len(w) > 5:
            item["confidence"] = w[5]
        if not item["value"].replace(",", "").replace(".", "", 1).isdigit():
            item["reported_as"] = w[4]
        table["cells"].append(item)


def _start(sha, page, line, method, levels, before):
    context = [" ".join(s.split()) for s in before if s.strip()]
    titles = [s for s in context if re.search(r"\b(?:table\s*\d|MRE|Mineral Resources?)\b", s, re.I)]
    return {
        "table_id": f"{sha}:{method}:{page}:{line}",
        "sha256": sha,
        "page": page,
        "method": method,
        "title": (titles or context or [""])[-1],
        "context": context,
        "geometry": _columns(levels),
        "cells": [],
        "ambiguous": False,
        "notes": [],
    }


def _continuation(active, lines):
    """Consume only a repeated, explicitly continued caption before a page-edge header or row."""
    if not active or not lines or not active["cells"] or active["ambiguous"]:
        return None, 0
    if any(c["classification"] == "total" for c in active["cells"]):
        return None, 0
    first = " ".join(lines[0].split())
    if _CONTINUED.search(first):
        title = " ".join(_CONTINUED.sub("", first).split()).replace(" :", ":")
        if re.match(r"table\s+[a-z]?\d", title, re.I) and title.casefold() == active["title"].casefold():
            return active, 1
        return None, 0
    # Keep an uncaptioned page-edge reconciliation as a diagnostic only.
    if not _CLASS.match(first) and not _header_like(first):
        return None, 0
    return active, 0


def _header_like(text):
    return not _CAPTION.search(text) and len([x for x in text.split() if _HEADER.fullmatch(x.strip("():"))]) >= 2


def _aligned_row(table, row):
    centers, edges, _ = table["geometry"]
    nums = [w for w in row if _TOKEN.fullmatch(w[4])]
    if len(nums) != len(centers) or not _CLASS.fullmatch(" ".join(w[4] for w in row[:row.index(nums[0])])):
        return False
    return all(abs(_center(w) - center) <= min(abs(bound - center) for bound in edges)
               for w, center in zip(nums, centers, strict=True))


def _page(sha, page, words, method, active, tables):
    lines, groups = word_rails(words, text=lambda w: w[4], box=lambda w: w[:4])
    active, i = _continuation(active, lines)
    diagnostic = bool(active and not i)
    empty = 0
    while i < len(lines):
        text, row = lines[i], groups[i]
        numeric = [w for w in row if _TOKEN.fullmatch(w[4])]
        if _EXCLUDE.search(text) or _NOTE.match(text) or _CAPTION.search(text):
            if active and _NOTE.match(text):
                active["notes"].append(" ".join(text.split()))
            active = None
        elif len(_header(row)) >= 2 and not any(re.search(r"\d", w[4]) for w in numeric):
            begin = i
            levels = [_header(row)]
            while (
                i + 1 < len(lines)
                and not _CAPTION.search(lines[i + 1])
                and _header(groups[i + 1])
                and not any(_TOKEN.fullmatch(w[4]) for w in groups[i + 1])
            ):
                i += 1
                levels.append(_header(groups[i]))
            new = _start(sha, page, begin + 1, method, levels, lines[max(0, begin - 6) : begin])
            if (active and begin <= 1 and active["page"] < page and new["geometry"][2] == active["geometry"][2]
                    and i + 1 < len(lines) and _aligned_row(new, groups[i + 1])
                    and _aligned_row(active, groups[i + 1])):
                active["geometry"] = new["geometry"]
                active["ambiguous"] |= diagnostic
            else:
                active = new if len(new["geometry"][0]) >= 2 else None
                if active:
                    tables.append(active)
            empty = 0
        elif active and numeric:
            if active["page"] < page and not _aligned_row(active, row):
                active = None
            else:
                active["ambiguous"] |= diagnostic and active["page"] < page
                _row(active, row, page, i + 1)
            empty = 0
        elif active:
            empty += 1
            if empty >= 2 or active["page"] < page:
                active = None
        i += 1
    return active


def category_check(cells):
    """Reconcile all printed additive totals by rounding interval, never add concentrations."""
    checks = []
    for role in ("ore_mt", "treo_kt"):
        rows = [c for c in cells if c["role"] == role and c["classification"] and not c.get("reported_as")]
        totals = [c for c in rows if c["classification"] == "total"]
        parts = [c for c in rows if c["classification"] != "total"]
        if not totals or not parts:
            continue
        labels = [c["classification"] for c in parts]
        if (
            len(totals) != 1
            or len(labels) != len(set(labels))
            or len({r["unit"] for r in rows}) > 1
            or ("mi" in labels and {"measured", "indicated"} & set(labels))
        ):
            return {"status": "BLOCKED", "checks": checks}
        try:
            _, low, high = reported_interval(totals[0]["value"])
            intervals = [reported_interval(c["value"]) for c in parts]
        except ValueError:
            return {"status": "BLOCKED", "checks": checks}
        a, b = (sum(interval[i] for interval in intervals) for i in (1, 2))
        checks.append(
            {"role": role, "sum": [str(a), str(b)], "total": [str(low), str(high)], "ok": a <= high and low <= b}
        )
    status = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"status": status if checks else "NOT_APPLICABLE", "checks": checks}


def resource_tables(sha, pages, method="native"):
    """Pages provide physical boxes and literals. No synthetic value replaces a qualifier."""
    tables, active, last = [], None, 0
    for page, words in pages:
        active = _page(sha, page, words, method, active if page == last + 1 else None, tables)
        last = page
    for t in tables:
        cells = t["cells"]
        if not cells or not any(c["role"] for c in cells):
            continue
        if not (
            any(c["classification"] for c in cells) or re.search(r"Mineral Resources?|MRE", t["title"], re.I)
        ):
            continue
        t["sensitivity"] = bool(
            re.search("sensitiv|scenario|varying cut", t["title"], re.I)
            or len({c["value"] for c in cells if c["role"] == "mre_cutoff"}) > 1
        )
        t["cutoff"] = cutoff_receipt([{"quote": s} for s in [t["title"], *t["notes"]]])
        t["reconciliation"] = category_check(cells)
        yield t


def _inline(column, role, unit, quote):
    # An inline unit may override geometry inherited from a preceding header,
    # but neither another measurement nor an adjacent digit in the same row.
    literal = r"(?<![\d.,])" + re.escape(column["value"]) + r"\s*" + re.escape(unit)
    if role == "ore_mt" and unit.casefold() in {"mt", "kt", "t", "tonnes"}:
        pattern = rf"\b{column['classification']} Mineral Resource of {literal}\b"
        label = "Mineral Resource"
    elif role == "treo_grade" and unit.casefold() in {"%", "ppm"}:
        pattern = literal + r"\s+TREO\b(?!\s*[-+–−/])"
        label = "TREO"
    else:
        return None
    if len(re.findall(pattern, quote, re.I)) == 1:
        return {**column, "column_label": label + " " + unit, "unit": unit, "role": role, "binding": "inline_label"}


def physical_column(field, attempt, candidates):
    """Bind a location diagnostic to one physical cell, never to a matching number elsewhere."""
    quote = " ".join((attempt.get("quote") or "").split())
    category = (attempt.get("classification") or "").casefold()
    if _CLASS.fullmatch(category) and category not in {"measured", "indicated", "inferred", "total"}:
        category = "mi"
    unit = attempt.get("unit")
    if not quote or not category or not unit:
        return None
    prefix, _, suffix = field.partition("_")
    if (prefix == "inf" and category != "inferred") or (prefix == "mi" and category not in {"indicated", "mi"}):
        return None
    role = suffix if prefix in {"inf", "mi"} else field
    method = "ocr" if "ocr" in attempt.get("read_method", ()) else "native"
    aligned = [
        c for table, c in candidates
        if table.get("method", method) == method
        and c["classification"] == category
        and " ".join(c["quote"].split()) == quote
    ]
    if len(aligned) != 1:
        return None
    column = aligned[0]
    if column["role"] == role and column["unit"].casefold() == unit.casefold():
        return column
    return _inline(column, role, unit, quote)


def positioned_inline(field, attempt, words):
    """Verify a literal measurement on one OCR rail without inferring a table header."""
    if "ocr" not in attempt.get("read_method", ()) or not words:
        return None
    quote = " ".join(attempt["quote"].split())
    category = (attempt.get("classification") or "").casefold()
    prefix, _, role = field.partition("_")
    if (prefix, category) not in {("inf", "inferred"), ("mi", "indicated")}:
        return None
    lines, groups = word_rails(words, text=lambda w: w[4], box=lambda w: w[:4])
    rows = [(i, group) for i, group in enumerate(groups) if " ".join(lines[i].split()) == quote]
    if len(rows) != 1 or not re.search(rf"\b{category} Mineral Resource of\b", quote, re.I):
        return None
    line, group = rows[0]
    values = [w for w in group if w[4] == str(attempt["candidate_value"])]
    if len(values) != 1 or len(values[0]) < 6 or not values[0][5] or not attempt.get("unit"):
        return None
    word = values[0]
    column = dict(page=attempt["page"], line=line+1, bbox=list(word[:4]), row_label=category,
                  classification=category, quote=quote, value=word[4], confidence=word[5],
                  sha256=attempt["sha256"], method="ocr")
    return _inline(column, role, attempt["unit"], quote)
