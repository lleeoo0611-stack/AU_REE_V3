"""Recover unambiguous class rails under the previously selected MRE, never reserve rows."""

import re
from functools import lru_cache
from au_ree_v3.table_geometry import open_table_geometry
from au_ree_v3.census_resource_quantity_lanes import unique_match
from au_ree_v3.observations import digest
from mass_sources import norm, sources, selected, row
import inputs as z

LABEL = {"measured": "Measured", "indicated": "Indicated", "inferred": "Inferred", "total": "Total"}
NUMBER = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
ORE_UNIT = {"Mt": "Mt", "000": "kt", "kt": "kt"}
MEASURE = re.compile(r"\bline (\d+)(?:, columns (\d+)-(\d+))?")
BOUNDARY = re.compile(r"^(?:Table \d+\b|Ore Reserves|Reserve Category|As at \d|Notes:)", re.I)


def x(w):
    return (w.bbox[0] + w.bbox[2]) / 2


def box(w):
    return dict(text=w.text, bbox=w.bbox)


def line(l):
    return norm(" ".join(w.text for w in l))


def num(a):
    return NUMBER.fullmatch(a.text)


@lru_cache(maxsize=64)
def coordinates(h, page):
    with open_table_geometry(z.store.read(h), "pymupdf") as doc:
        return tuple(doc.word_lines(page))


def unit(s):
    return re.sub(r"[¹²³⁴]|(?<=[a-zA-Z])\d$", "", s.strip("()‘’'"))


def along(words, guide, tol=9):
    return unique_match(w for w in words if abs(x(w) - x(guide)) <= tol)


def rails(rows, top):
    headers = rows[top]
    heading = next((w for w in headers if re.fullmatch("Tonnes[¹²³1-3]?", w.text, re.I)), None)
    if not heading:
        return
    unit_line = next(
        (
            n
            for n in range(top + 1, min(len(rows), top + 5))
            if (w := along(rows[n], heading)) and unit(w.text) in ORE_UNIT
        ),
        None,
    )
    if unit_line is None:
        return
    units = rows[unit_line]
    mass = along(units, heading)
    assays = [a for a in units if unit(a.text) in ("ppm", "%") and x(a) > x(mass)]
    role = []
    for g in assays:
        lane = [w for w in headers if min(units, key=lambda q: abs(x(q) - x(w))) is g]
        raw = line(lane)
        if re.fullmatch(r"TREO(?:\s*\+\s*Y(?:2O3)?|\*)?", raw, re.I):
            role.append((g, lane))
    plain = [a for a in role if "+" not in line(a[1])]
    assay = unique_match(plain or role)
    if role and not assay:
        return
    return dict(
        mass=mass,
        tonnage=heading,
        assay=assay,
        header=[line(l) for l in rows[top : unit_line + 1]],
        start=unit_line + 1,
        alternates=[line(a[1]) for a in role if a != assay],
    )


def class_at(rows, n, first):
    current = rows[n]
    prefix = [w for w in current if x(w) < x(first)]
    label = unique_match(w for w in prefix if re.sub("[0-9¹²³]", "", w.text).lower() in LABEL)
    if not label and n:
        before = rows[n - 1]
        if len(before) == 1 and before[0].text.lower() in LABEL and current[0].bbox[1] - before[0].bbox[3] < 6:
            label = before[0]
    if label:
        return LABEL[re.sub("[0-9¹²³]", "", label.text).lower()], label
    if (
        n > 0
        and n + 1 < len(rows)
        and line(rows[n - 1]).lower() == "indicated +"
        and line(rows[n + 1]).lower() == "inferred"
    ):
        return "Indicated+Inferred", rows[n - 1][0]
    return None, None


def class_rows(rows, head, doc, page):
    stop = head["start"]
    for n in range(stop, min(stop + 32, len(rows))):
        words = rows[n]
        if BOUNDARY.search(line(words)):
            break
        ore = along([w for w in words if num(w)], head["mass"])
        if not ore:
            continue
        category, mark = class_at(rows, n, ore)
        if not mark:
            continue
        g = head["assay"]
        grade = along([w for w in words if num(w)], g[0]) if g else None
        if g and not grade:
            continue
        quotes = doc.pages[page - 1].splitlines()
        core = " ".join(w.text for w in words if x(w) >= x(ore))
        place = unique_match((i, norm(s)) for i, s in enumerate(quotes, 1) if core in norm(s))
        if not place:
            continue
        detail = dict(
            physical_page=page,
            role=category,
            classification=box(mark),
            ore=box(ore),
            line=place[0],
            quote=place[1],
            band=n,
            subtotal=bool(re.search(r"\bsub-?total\b", line(words), re.I)),
        )
        if grade:
            detail["grade"] = box(grade)
        if re.match(r"^Total\s+(?:Oxide|Fresh)", line(words), re.I):
            continue
        if category == "Indicated+Inferred":
            detail["wrapped_class"] = [box(t) for k in (n - 1, n + 1) for t in rows[k]]
        yield detail
        if category == "Total":
            return


def stratified(rows, head, details, caption, limit):
    if [r["role"] for r in details] != ["Indicated", "Inferred", "Indicated+Inferred", "Inferred", "Total"]:
        return
    units = head["start"] - 1
    identity = next(
        (w for band in rows[max(0, units - 3) : units] for w in band if w.text.lower() == "deposit"), None
    )
    cutoff = next(
        (w for band in rows[max(0, units - 4) : units] for w in band if w.text.lower() == "cut-off"), None
    )
    if not identity or not cutoff:
        return
    bands = rows[head["start"] : details[-1]["band"] + 1]
    names = [w for band in bands for w in band if abs(x(w) - x(identity)) < 6 and w.text.lower() != "total"]
    common = unique_match(w for band in bands for w in band if abs(x(w) - x(cutoff)) < 6 and num(w))
    if not common or len(names) != 2 or len(set(w.text for w in names)) != 2:
        return
    if not all(w.text in caption for w in names) or "Deposits" not in caption:
        return
    group = rows[details[-2]["band"]]
    if (
        names[1] not in group
        or not rows[details[0]["band"]][0].bbox[1] < names[0].bbox[1] < rows[details[2]["band"]][0].bbox[1]
    ):
        return
    if not re.fullmatch(re.escape(common.text) + r" ppm TREO", limit, re.I):
        return
    if "TREO ppm" not in norm(
        " ".join(
            w.text.strip("()")
            for band in rows[max(0, units - 4) : units + 2]
            for w in band
            if abs(x(w) - x(cutoff)) < 6
        )
    ):
        return
    for n, r in enumerate(details[:-1]):
        r["deposit"] = box(names[0 if n < 3 else 1])
    return dict(cutoff=box(common), basis=limit, deposits=list(map(box, names)), heading=box(identity))


def panel(pid):
    sel = selected(pid)
    s = sel["mre_scope"]
    ev = s["evidence"]
    h, page = ev["sha256"], ev["page"]
    if h not in sources(pid) or "mre_cutoff" not in sel or "mre_date" not in sel:
        return
    doc = z.survey.document(h)
    raw = doc.pages[page - 1].splitlines()
    text = norm(" ".join(raw))
    if norm(ev["quote"]) not in text:
        return
    locator = MEASURE.search(ev.get("metadata", {}).get("measurement_locator", ""))
    target = int(locator[1]) if locator else None
    rows = coordinates(h, page)
    for top in range(len(rows)):
        rail = rails(rows, top)
        if not rail:
            continue
        detail = list(class_rows(rows, rail, doc, page))
        if not detail or detail[-1]["role"] != "Total":
            continue
        if target and detail[-1]["line"] != target:
            continue
        if (
            target
            and locator[2]
            and raw[target - 1][int(locator[2]) - 1 : int(locator[3])] != detail[-1]["ore"]["text"]
        ):
            continue
        if not target:
            ref = sel.get("inf_ore_mt", {}).get("evidence", {})
            if (
                ref.get("sha256") != h
                or ref.get("page") != page
                or not any(r["role"] == "Inferred" and r["quote"] in norm(ref["quote"]) for r in detail)
            ):
                continue
        if any(r["subtotal"] for r in detail):
            detail = [r for r in detail if r["subtotal"] or r["role"] == "Total"]
        multi = stratified(rows, rail, detail, s["scope"], sel["mre_cutoff"]["value"])
        if [r["role"] for r in detail] != list(LABEL.values()) and not multi:
            continue
        if rail["assay"]:
            grade, chem = rail["assay"]
            assay = dict(
                chemical_label=line(chem),
                header=list(map(box, chem)),
                unit=unit(grade.text),
                unit_witness=box(grade),
                excluded=rail["alternates"],
            )
        else:
            assay = None
        ore_unit = ORE_UNIT[unit(rail["mass"].text)]
        body = dict(
            rows=detail,
            headings=rail["header"],
            ore=dict(heading=box(rail["tonnage"]), unit=ore_unit, unit_witness=box(rail["mass"])),
            assay=assay,
            partition=multi,
        )
        for r in detail:
            for key in ("ore", "grade"):
                if key not in r:
                    continue
                r[key]["input_id"] = digest([h, page, r["role"], key, r[key]["text"], str(r[key]["bbox"])])
        last = detail[-1]
        body["total_contained_kt"] = None
        if assay and last["band"] + 1 < len(rows):
            after = rows[last["band"] + 1]
            if line(after).startswith("Contained (kt)") and (c := along(after, rail["assay"][0])):
                body["total_contained_kt"] = dict(value=box(c), quote=line(after))
        body["notes"] = [
            row(i, l)
            for i, l in enumerate(raw, 1)
            if re.search(r"round|\* TREO =|^\s*\+ Y2O3|^\s*1\. As the Company announced|cut-off grade", l, re.I)
        ]
        yield body
