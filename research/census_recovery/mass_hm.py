"""Join a repeated single-category declaration to its company summary by class, material, assay and scope."""

import re
from decimal import Decimal as D
from au_ree_v3.resource_basis import (
    HEAVY_MINERAL_RULE,
    HEAVY_MINERAL_FORMULA,
    concentration_interval,
    explicit_heavy_mineral_grade,
    explicit_heavy_mineral_percent,
)
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from mass_sources import selected, sources, norm, row
from mass_panels import coordinates, unique_match, x, box, line, along, num, unit
from mass_measurements import fixed_formula, contained, registered
import inputs as z


def assay_headers(bands, j, r):
    """Locate the mass unit and both percentage columns in the same table."""
    start = next((n for n in range(j - 2, -1, -1) if line(bands[n]).startswith("Table ")), None)
    if start is None:
        return None
    header = bands[start : j - 1]
    units = unique_match(l for l in header if line(l).startswith("(Mt)") and line(l).count("(%)") >= 2)
    if not units:
        return None
    tokens = [w for l in header for w in l]
    material = unique_match(w for w in tokens if w.text == "Material" and abs(x(w) - x(r[1])) < 5)
    hm = unique_match(w for w in tokens if w.text == "(THM)")
    treo = unique_match(w for w in tokens if w.text == "TREO")
    if not material or not hm or not treo:
        return None
    yttria = unique_match(w for w in tokens if w.text == "Y2O3" and abs(x(w) - x(treo)) < 8)
    plus = unique_match(w for w in tokens if w.text == "+" and abs(x(w) - x(treo)) < 12)
    if not yttria or not plus:
        return None
    return material, units, hm, treo, plus, yttria


def repeated_class(doc, page, project, ore, fraction, oxide):
    scope = norm(project)
    for i, body in enumerate(doc.pages, 1):
        if i == page or scope not in body or "TREO" not in body or "THM" not in body:
            continue
        bands = coordinates(doc.source_sha256, i)
        for j in range(1, len(bands) - 1):
            if line(bands[j]) != scope or not re.match(r"^Total\b", line(bands[j + 1])):
                continue
            r = bands[j - 1]
            if not line(r).startswith("Inferred ") or r[1].text != ore:
                continue
            headers = assay_headers(bands, j, r)
            if headers is None:
                continue
            material, units, hm, treo, plus, yttria = headers
            assay = along(r, treo)
            prop = along(r, hm)
            if not assay or not prop or (prop.text, assay.text) != (fraction, oxide):
                continue
            if [t.text for t in r[1:]] != [t.text for t in bands[j + 1][1:]]:
                continue
            if not all((u := along(units, p)) and unit(u.text) == "%" for p in (hm, treo)):
                continue
            if not explicit_heavy_mineral_percent(hm.text.strip("()") + " " + along(units, hm).text):
                continue
            loc = unique_match(n for n, s in enumerate(body.splitlines(), 1) if norm(s) == line(r))
            if not loc:
                continue
            yield dict(
                physical_page=i,
                line=loc,
                quote=line(r),
                group=box(bands[j][0]),
                total=line(bands[j + 1]),
                category=box(r[0]),
                ore=box(r[1]),
                fraction=box(prop),
                grade=box(assay),
                headers=list(
                    map(box, [material, units[0], hm, along(units, hm), treo, plus, yttria, along(units, treo)])
                ),
            )


def hm(pid):
    sel = selected(pid)
    ev = sel["mre_scope"]["evidence"]
    anchor = sel.get("inf_ore_mt", {})
    if anchor.get("category") != "INFERRED_ONLY" or anchor.get("unit") != "Mt":
        return
    h, pg = ev["sha256"], ev["page"]
    if h not in sources(pid) or anchor["evidence"]["sha256"] != h or anchor["evidence"]["page"] != pg:
        return
    doc = z.survey.document(h)
    lines = doc.pages[pg - 1].splitlines()
    note = unique_match((i, norm(l)) for i, l in enumerate(lines, 1) if "oxide percentage based on THM" in l)
    if not note:
        return
    rule = re.search(
        r"The (.+?) Mineral Resource has been calculated.*oxide percentage (based on THM) percentages", note[1]
    )
    if not rule or rule[1] not in ev["quote"]:
        return
    subject = rule[1]
    rows = coordinates(h, pg)
    anchor_lines = [l for l in rows if line(l).startswith(subject + " Inferred ")]
    ore = unique_match(l for l in anchor_lines if l[2].text == anchor["raw_value"])
    assay = unique_match(l for l in anchor_lines if l[2].text.endswith("%"))
    if not assay or not ore or assay == ore:
        return
    thm = unique_match(
        w
        for l in rows
        if "Material" in line(l)
        for w in l
        if w.text == "THM" and any(t.text.endswith("%") and abs(x(t) - x(w)) < 4 for t in ore)
    )
    thm_column = unique_match(w for w in ore if thm and abs(x(thm) - x(w)) < 4 and w.text.endswith("%"))
    treo = unique_match(w for l in rows for w in l if w.text == "TREO")
    y = unique_match(w for l in rows for w in l if w.text == "+Y2O3")
    if not thm_column or not y or not treo or abs(x(treo) - x(y)) > 3:
        return
    grade = along(assay, treo)
    label = treo.text + " " + y.text
    if not grade or not grade.text.endswith("%") or not explicit_heavy_mineral_grade(label + " " + rule[2]):
        return
    fraction, oxide = thm_column.text[:-1], grade.text[:-1]
    parent = unique_match(repeated_class(doc, pg, subject, ore[2].text, fraction, oxide))
    if not parent:
        return
    for k in ["ore", "fraction", "grade"]:
        parent[k]["input_id"] = digest([h, parent["physical_page"], parent["line"], k, parent[k]["text"]])
    if not all(norm(line(l)) in norm(doc.pages[pg - 1]) for l in anchor_lines):
        return
    parent.update(role="Inferred")
    grade_calc = concentration_interval(oxide, "%", fraction)
    amount = contained(reported_interval(ore[2].text), grade_calc, "%")
    ids = [parent[k]["input_id"] for k in ["fraction", "grade"]]
    f = registered("%")
    g = fixed_formula(HEAVY_MINERAL_RULE, HEAVY_MINERAL_FORMULA, "%", ids, policy="C-23")
    m = fixed_formula(
        "class-hm-treo-contained-v1",
        "ore_Mt * HM_pct * TREO_of_HM_pct / 10",
        "kt",
        [parent["ore"]["input_id"], *ids],
        operand_formula_id=f.formula_id,
        operand_formula_sha256=f.sha256,
    )
    data = dict(
        rows=[parent],
        assay=dict(chemical_label=label, unit="%"),
        ore=dict(unit="Mt"),
        mineral_basis=dict(
            page=pg,
            **row(*note),
            role="THM fraction of whole ore, oxides as % of THM",
            fraction_row=line(ore),
            grade_row=line(assay),
            header=list(map(box, [thm, treo, y])),
            material=box(thm_column),
            grade=box(grade),
        ),
    )
    return data, {"inf_treo_grade": (grade_calc, g, [parent]), "inf_treo_kt": (amount, m, [parent])}
