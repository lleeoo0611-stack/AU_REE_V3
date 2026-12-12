"""Recover reported measurements across wrapped labels in an already selected estimate."""

from collections import defaultdict
from decimal import Decimal
import re

from .census_display_evidence import display_temporal
from .census_display_standard import entry
from .census_rule_trial import check_native_resource_triplet
from .normalization import reported_interval
from .researcher_resource_rules import LABEL, publication_bound

_N = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_ROW = re.compile(rf"(?P<m>{_N}) +(?P<g>{_N}) +(?P<t>{_N})(?= |$)")
_PAIR = re.compile(
    rf"\b(Indicated|Inferred) (?:Mineral )?Resource of ({_N}) *Mt (?:@|of|at) ({_N}) *ppm TREO\b", re.I
)
_TOTAL = re.compile(r"\bTOTAL +(INFERRED|INDICATED) +RESOURCES?$", re.I)
_MATERIAL = re.compile(
    rf"\b({_N}) *Mt at ({_N}) *ppm Total Rare Earth Oxides \(TREO\) of [^.;]{{1,80}}?"
    rf"\(using ({_N}) *ppm TREO cut-off\) within the ([−-][\d.]+[µμu]m size fraction)",
    re.I,
)
_UNITS = {"ore_mt": ("Mt", 0), "treo_grade": ("ppm", 0), "treo_kt": ("kt", 0)}


def _clean(value):
    return " ".join(value.split())


def _point(token):
    return reported_interval(token)[0]


def _compatible(parts, total):
    """Close both the mass and the contained intervals, including printed rounding."""
    if not parts or any(_point(token) <= 0 for row in [*parts, total] for token in row):
        return False
    intervals = [[reported_interval(v) for v in row] for row in [*parts, total]]
    for index in (0, 1):

        def bound(row, side):
            return row[0][side] * (row[1][side] if index else 1)

        for low, high in [(1, 2), (2, 1)]:
            delta = sum(bound(r, low) for r in intervals[:-1]) - bound(intervals[-1], high)
            if (low == 1 and delta > 0) or (low == 2 and delta < 0):
                return False
    return True


def _triplet(values, context, category):
    fields = {}
    for role, token, unit in zip(_UNITS, values, ("t", "ppm", "kg"), strict=True):
        fields[category + "_" + role] = {
            "fields": {
                "raw_value": token,
                "native_precision": token,
                "raw_unit": unit,
                "material": "ore",
                "basis": "ORE" if role == "ore_mt" else "TREO",
                "category": category,
                "scope": context,
                "statement_id": context,
            },
            "proof": {"locator": context},
        }
    return check_native_resource_triplet(
        {"scope": context, "statement_id": context, "category": category, "measurements": fields},
        category + "_ore_mt",
    )


def wrapped_totals(text, caption):
    """Follow the mass, weighted-average TREO and contained TREO columns, never a mineral mass."""
    lines = [_clean(line) for line in text.splitlines() if line.strip()]
    if lines.count(caption) != 1 or not re.search(r"\bResource Estimate\b", caption, re.I):
        return
    start = lines.index(caption) + 1
    header = " ".join(lines[start : start + 4])
    if not re.fullmatch(
        r"RESOURCE Mass Weighted (?:Contained )+Average TREO [A-Za-z ]+ TREO Tonnes ppm kg(?: kg)*", header, re.I
    ):
        return
    parts, previous = defaultdict(list), []
    for line in lines[start + 4 :]:
        if re.search(r"\b(?:target|table|reserves?|cut.off|measured|sensitivity)\b", line, re.I):
            break
        match = _ROW.search(line)
        if not match:
            previous.append(line)
            continue
        label = _clean(" ".join([*previous[-2:], line[: match.start()]]))
        previous.clear()
        category = re.search(r"\b(Inferred|Indicated) Resources?$", label, re.I)
        if not category:
            break
        prefix = "inf" if category[1].lower() == "inferred" else "mi"
        values = match.groups()
        if not _TOTAL.search(label):
            parts[prefix].append(values)
            continue
        check = _triplet(values, caption + " " + label, prefix)
        if check["status"] != "PASS" or not _compatible(parts[prefix], values):
            continue
        if sum(_point(row[2]) for row in parts[prefix]) != _point(values[2]):
            continue
        quote = label + line[match.start() - 1 :]
        for role, token, unit in zip(_UNITS, values, ("t", "ppm", "kg"), strict=True):
            yield prefix + "_" + role, token, unit, quote, {
                "header": header,
                "value_check": check,
                "components": parts[prefix],
                "binding": "wrapped_total",
                "material": "WHOLE_ORE",
            }


def indicated_component(text, caption):
    """Require a unique Indicated component, matching prose and a balanced mixed grand total."""
    page = _clean(text)
    if caption not in page or not re.search("Indicated and Inferred .*Resource", caption, re.I):
        return
    body = page.split(caption)[0]
    if re.search(r"\b(?:Measured|reserves?|exploration target)\b", body, re.I):
        return
    header = re.search(r"Tonnes TREO\*? [^;]{1,110}?Deposit Category \(Mt\) \(ppm\)", body)
    if not header:
        return
    table = body[header.end() :]
    rows = re.findall(rf"\b(Indicated|Inferred) ({_N}) ({_N})(?= )", table)
    totals = re.findall(rf"\bTOTAL ({_N}) ({_N}) ", table)
    indicated = [(m, g) for c, m, g in rows if c == "Indicated"]
    if len(indicated) != 1 or len(totals) != 1 or not _compatible([x[1:] for x in rows], totals[0]):
        return
    if len(list(_PAIR.finditer(body[: header.start()]))) != 1:
        return
    for pair in _PAIR.finditer(body[: header.start()]):
        if pair[1].lower() == "indicated" and pair.groups()[1:] == indicated[0]:
            for role, token, unit in zip(
                ("mi_ore_mt", "mi_treo_grade"), indicated[0], ("Mt", "ppm"), strict=True
            ):
                yield role, token, unit, pair[0], {
                    "binding": "unique_indicated",
                    "header": header[0],
                    "rows": rows,
                    "total": totals[0],
                    "material": "WHOLE_ORE",
                }


def _fraction(text, following, cutoff):
    matches = list(_MATERIAL.finditer(_clean(text)))
    if len(matches) != 1 or not re.search(r"Inferred .{0,23}Mineral Resource Estimate", _clean(text), re.I):
        return
    match = matches[0]
    mass, grade, threshold, fraction = match.groups()
    if not cutoff.startswith(threshold + " ppm TREO"):
        return
    table = re.split(r"\bTable \d+[.:]", _clean(following))
    if len(table) < 2 or not re.match(
        r"[^.;]{1,110}Inferred Mineral Resource Estimate of Rare Earth Oxides using a cut-off of "
        + re.escape(threshold)
        + r" *ppm TREO\b",
        table[1],
        re.I,
    ):
        return
    segment = table[1]
    if segment.count(fraction.split()[0]) != 2 or segment.count("TREO") != 3:
        return
    row = re.search(
        rf"\(m3\) \(t\) \(g/cm3\) % \(t\) \(ppm\) \(t\) (?:\(ppm\) )+(({_N}) ({_N}) ({_N}) ({_N}) ({_N}) ({_N}) ({_N})) ",
        segment,
    )
    if not row:
        return
    quote, volume, bulk, density, share, fine, ppm, contained = row.groups()

    def inside(value, token):
        _, lo, hi = reported_interval(token)
        return lo <= value <= hi

    if min(_point(t) for t in (volume, bulk, fine, ppm)) <= 0 or _point(fine) > _point(bulk):
        return
    if not (
        inside(_point(bulk).scaleb(-6), mass)
        and inside(_point(ppm), grade)
        and inside(_point(bulk) / _point(volume), density)
        and inside(100 * _point(fine) / _point(bulk), share)
    ):
        return
    info = {
        "binding": "sized_material",
        "header": segment[: row.start(1)],
        "witness": match[0],
        "bulk_t": bulk,
        "fraction_t": fine,
        "fraction": fraction,
        "reported_contained_t": contained,
        "whole_ore_conversion": False,
    }
    yield "inf_ore_mt", bulk, "t", quote, info | {"material": "BULK_ORE"}
    yield "inf_treo_grade", ppm, "ppm", quote, info | {"material": fraction}


def _paired_grades(cells, page, proof):
    quote = _clean(proof["quote"])
    if re.search(r"\b(?:target|reserves?|hypothetical|example|forecast)\b", quote, re.I):
        return
    if quote not in _clean(page) or not re.search("Mineral Resource Estimate", quote, re.I):
        return
    pairs = list(_PAIR.finditer(quote))
    if [x[1].lower() for x in pairs] != ["indicated", "inferred"] or re.search(r"\bMeasured\b", quote, re.I):
        return
    checked = []
    for prefix, pair in zip(("mi", "inf"), pairs, strict=True):
        ore = cells[prefix + "_ore_mt"]["entries"]
        if len(ore) != 1 or ore[0]["category"] != pair[1].upper() + "_ONLY" or ore[0]["unit"] != "Mt":
            return
        if not re.fullmatch(_N, ore[0]["value"]) or _point(ore[0]["value"]) != _point(pair[2]):
            return
        checked.append((prefix, pair))
    for prefix, pair in checked:
        yield prefix + "_treo_grade", pair[3], "ppm", quote, {
            "binding": "paired_resource_statement",
            "material": "WHOLE_ORE",
            "header": pair[1] + " Resource",
            "mass_mt": pair[2],
        }


def _read(cells, anchor, survey):
    proof = anchor["evidence"]
    h, n = proof["sha256"], proof["page"]
    pages = survey.pages(h)
    if not pages or not n or n > len(pages) or not proof.get("quote"):
        return
    text = pages[n - 1]
    caption = _clean(proof["quote"])
    for parser in (wrapped_totals, indicated_component):
        for result in parser(text, caption):
            yield h, n, result
    cut = cells["mre_cutoff"]["entries"]
    if caption in _clean(text) and n < len(pages) and len(cut) == 1 and cut[0]["evidence"]["sha256"] == h:
        for result in _fraction(text, pages[n], cut[0]["value"]):
            yield h, n + 1, result
    for parent in cells["inf_ore_mt"]["entries"]:
        ev = parent["evidence"]
        if not parent["statement_id"] or parent["scope"] != anchor["value"]:
            continue
        original = survey.pages(ev["sha256"])
        if original and ev.get("page") and ev.get("quote"):
            for result in _paired_grades(cells, original[ev["page"] - 1], ev):
                yield ev["sha256"], ev["page"], result


def _offer(anchor, edition, page, clock, result):
    f, raw, unit, quote, info = result
    prefix, role = f.split("_", 1)
    out = _UNITS[role][0]
    value = format(_point(raw).scaleb(-6 if unit in ("kg", "t") else 0), "f")
    if info["binding"] == "sized_material" and unit == "ppm":
        value += f" ppm ({info['fraction']})"
    source = anchor["evidence"]
    statement = anchor["statement_id"] or source["sha256"] + "#" + source["locator"]
    evidence = {
        "sha256": edition["sha256"],
        "url": edition["url"],
        "page": page,
        "quote": quote,
        "locator": f"PDF page {page}, {prefix}, {info['header']}, {raw} {unit}",
        **clock,
        "metadata": {**info, "selected_estimate": source, "temporal_decision_id": clock["temporal_decision_id"]},
    }
    item = entry(
        value,
        "AS_REPORTED_RESOURCE",
        evidence,
        raw_value=raw,
        raw_unit=unit,
        unit=out,
        basis="ORE" if role == "ore_mt" else "TREO",
        scope=anchor["value"],
        statement_id=statement,
        material=info["material"],
        category="INFERRED_ONLY" if prefix == "inf" else "INDICATED_ONLY",
        badges=["VERIFIED"],
    )
    return {
        **evidence,
        "entry": item,
        "candidate_value": value,
        "rule_id": LABEL,
        "blocking_reason": "",
        "read_method": ["text_layer", "table_structure"],
        "evidence_grade": "VERIFIED",
    }


def recover_section(project, fields, scope, survey, qualified, cutoff, marks, offers, review):
    """Submit only located missing fields to the existing conflict resolver."""
    cells = project["cells"]
    found = review["section_readback"] = []
    anchors = cells["mre_scope"]["entries"]
    if len(anchors) != 1:
        if anchors:
            review["section_blocker"] = "RESOURCE_STATEMENT_UNBOUND"
        return
    anchor = anchors[0]
    sha = anchor["evidence"]["sha256"]

    def clock(h):
        return h in scope and publication_bound(display_temporal(qualified, scope[h]), cutoff)

    if not clock(sha):
        review["section_blocker"] = "PUBLICATION_DATE_UNBOUND" if sha in scope else "PROJECT_SCOPE_UNBOUND"
        return
    for h, page, result in _read(cells, anchor, survey):
        field = result[0]
        if (
            field not in fields
            or not clock(h)
            or result[3] not in _clean(survey.pages(h)[page - 1])
            or _point(result[1]) <= 0
            or (result[2] == "ppm" and _point(result[1]) > Decimal(1_000_000))
        ):
            continue
        offer = _offer(anchor, scope[h], page, clock(h), result)
        key = project["project_id"], field
        marks[key]["binding_attempts"].append(offer)
        offers.setdefault(key, []).append(offer)
        found.append({"field": field, "page": page, "sha256": h, "binding": result[-1]["binding"]})
