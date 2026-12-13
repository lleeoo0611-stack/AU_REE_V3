"""Display-only Decimal envelopes and reconciliation, keeping the author's chemical label."""

from decimal import Decimal as D
import re
from itertools import product
from au_ree_v3.census_resource_quantity_lanes import verify_printed_group, grade_weight_envelope
from au_ree_v3.census_estimate_editions import ORE_PARTITION_SUM
from au_ree_v3.census_balance import FORMULAS, class_balance
from au_ree_v3.derived_resource_display import rounding_digits
from au_ree_v3.derivation_math import contained_mass, converted_reported_interval
from au_ree_v3.derivations import registered_formula
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from mass_sources import selected, row, norm, NOTE, proof, sources
from mass_panels import unique_match, panel
import inputs as z


def intersect(a, b):
    return max(a[1], b[1]) <= min(a[2], b[2])


def add(*a):
    return tuple(map(sum, zip(*a, strict=True)))


def weight(parts):
    ores, grades = zip(*parts, strict=True)
    pts = [
        sum(o * g for o, g in zip(masses, grades_, strict=True)) / sum(masses)
        for masses in product(*(o[1:] for o in ores))
        for grades_ in product(*(g[1:] for g in grades))
    ]
    center = sum(o[0] * g[0] for o, g in parts) / sum(o[0] for o in ores)
    return center, min(pts), max(pts)


def registered(unit):
    return registered_formula("contained-treo-from-mt-" + ("ppm" if unit == "ppm" else "pct") + "-v1")


def contained(ore, grade, unit):
    v, b = contained_mass(ore, grade, registered(unit).factor)
    return tuple(map(D, (v, *b)))


def significant(token):
    return rounding_digits(token, reported_interval(token)[0])


def nominal(values, kind="ore", source_unit="Mt", *, display=False):
    result = []
    for r in values:
        text = r[kind]["text"]
        n = significant(text) if display else None
        a = (
            converted_reported_interval(text, source_unit, "Mt", n)
            if kind == "ore"
            else reported_interval(text, significant_figures=n)
        )
        if min(a) <= 0:
            raise ValueError("zero/negative quantity")
        result.append(a)
    return result


def fixed_formula(name, formula, unit, inputs, **props):
    info = {"formula_id": name, "formula": formula, "unit": unit, **props}
    return {**info, "formula_sha256": digest(info), "input_ids": inputs}


def identify(rows, *keys):
    return [v[k]["input_id"] for v in rows for k in keys]


def summarize_ore(data, group):
    rows = data["rows"]
    source = data["ore"]["unit"]
    ores = nominal(rows, source_unit=source)
    components = [r["ore"]["text"] for r in rows[:-1]]
    vals = add(*ores[:-1])
    try:
        verify_printed_group(rows[-1]["ore"]["text"], components, ceiling=None)
        exact = True
    except ValueError:
        exact = False
    disp = nominal(rows, source_unit=source, display=True)
    bounds = add(*disp[:-1])
    note = next((q for q in data["notes"] if NOTE.search(q["quote"])), None)
    round_ok = intersect(bounds, disp[-1])
    report = dict(
        class_sum_mt=vals,
        printed_total_mt=ores[-1],
        printed_precision_overlap=exact,
        insignificant_integer_zeros=dict(class_sum_mt=bounds, total_mt=disp[-1], overlap=round_ok),
        precision_reference="derived_resource_display.rounding_digits",
        rounding_note=note,
    )
    data["ore_check"] = report
    # A sensitivity to an unprinted digit alone cannot overturn a failed source check.
    retained = disp if not exact and round_ok and note else ores
    if not exact and round_ok and note:
        report["rounding_assumption"] = (
            "Display precision only. The issuer warns about rounded totals and integer zeros are not evidence of significant digits."
        )
    indexes = [rows.index(r) for r in group]
    return exact or bool(note and round_ok), add(*(retained[i] for i in indexes)), retained


def multi(data, sel):
    rows = data["rows"]
    current, first, subtotal, second, total = rows
    ore = nominal(rows, source_unit=data["ore"]["unit"])
    grades = nominal(rows, "grade")
    if not data["partition"] or not data["assay"]:
        return
    expected = sel.get("mi_ore_mt", {})
    if expected.get("category") != "INDICATED_ONLY" or D(expected["value"]) != ore[0][0]:
        return
    if not all(
        re.search(r"\b" + re.escape(n["text"]) + r"\b", sel["mre_scope"]["scope"])
        for n in data["partition"]["deposits"]
    ):
        return
    if not any(re.match(r"^\* TREO\s*=", n["quote"]) for n in data["notes"]):
        return
    projected = [first, second]
    checked = []
    for members, k in [([0, 1], 2), ([2, 3], 4), ([0, 1, 3], 4)]:
        group = add(*(ore[i] for i in members))
        grade = weight([(ore[i], grades[i]) for i in members])
        checked.append(
            dict(
                inputs=[rows[i]["line"] for i in members],
                reported_line=rows[k]["line"],
                ore_mt=group,
                reported_mt=ore[k],
                mass_overlap=intersect(group, ore[k]),
                grade=grade,
                reported_grade=grades[k],
                grade_overlap=intersect(grade, grades[k]),
            )
        )
    data["cross_checks"] = checked
    if not all(q["mass_overlap"] for q in checked):
        return
    ids = identify(projected, "ore")
    tons = add(ore[1], ore[3])
    values = {
        "inf_ore_mt": (
            tons,
            fixed_formula(
                "exclusive-class-project-partition-v1",
                "Σ ore in the same class in disjoint deposits, checked against the reported project total",
                "Mt",
                ids,
                policy="R-SCOPE-PROJECT-TOTAL, complete classified partition in a single reported total",
            ),
            projected,
        )
    }
    if not all(q["grade_overlap"] for q in checked):
        data["failed"] = "PRINTED_SUBTOTAL_GRADE_MISMATCH"
        return values
    values.update(weighted("inf", data, projected))
    return values


def weighted(prefix, data, group):
    unit = data["assay"]["unit"]
    ores = nominal(group, source_unit=data["ore"]["unit"])
    grades = nominal(group, "grade")
    amounts = [contained(a, b, unit) for a, b in zip(ores, grades, strict=True)]
    mix = weight(list(zip(ores, grades, strict=True)))
    if len(group) == 2:
        lo, hi = grade_weight_envelope([r["ore"]["text"] for r in group], [r["grade"]["text"] for r in group])
        if (lo, hi) != mix[1:]:
            raise ValueError("grade envelope did not survive unit scaling")
    ids = identify(group, "ore", "grade")
    f = registered(unit)
    grade = fixed_formula("display-class-weighted-grade-v1", FORMULAS["grade"], unit, ids)
    mass = fixed_formula(
        "display-class-weighted-contained-v1",
        FORMULAS["kt"],
        "kt",
        ids,
        factor=f.factor,
        operand_formula_id=f.formula_id,
        operand_formula_sha256=f.sha256,
    )
    return {prefix + "_treo_grade": (mix, grade, group), prefix + "_treo_kt": (add(*amounts), mass, group)}


def printed_mi(sel, calculation):
    # A combined prose grade can corroborate a printed class pair. Disagreement is not a correction notice.
    if not sel.get("mi_ore_mt"):
        return
    ev = sel["mi_ore_mt"]["evidence"]
    statements = re.findall(
        r"Measured and Indicated (?:Mineral )?Resources? (?:of |total )?([\d.]+)\s*Mt\s*@\s*([.\d]+)\s*(%|ppm)\s*TREO\b",
        ev["quote"],
        re.I,
    )
    if not statements:
        return
    token, grade, unit = statements[0]
    return dict(
        quote=ev["quote"],
        page=ev["page"],
        sha256=ev["sha256"],
        reported_mass=token,
        grade=grade,
        unit=unit,
        printed_precision=reported_interval(grade),
        weighted_grade=calculation,
        overlap=intersect(reported_interval(grade), calculation),
    )


def compute(pid, data):
    sel = selected(pid)
    if data["partition"]:
        return multi(data, sel) or {}
    rows = data["rows"]
    group = rows[:2]
    mass_ok, agg, ores = summarize_ore(data, group)
    existing = sel.get("mi_ore_mt")
    if existing and existing.get("unit") == "Mt":
        prior = reported_interval(existing["value"])
        data["mi_prior_check"] = dict(derived=agg, reported=prior, match=intersect(agg, prior))
        if not intersect(agg, prior):
            mass_ok = False
    out = {}
    unit = data["ore"]["unit"]
    direct_ore = nominal(rows, source_unit=unit)
    out["inf_ore_mt"] = (direct_ore[2], None, [rows[2]])
    if mass_ok:
        form = fixed_formula(
            ORE_PARTITION_SUM["id"], ORE_PARTITION_SUM["expression"], "Mt", identify(group, "ore")
        )
        out["mi_ore_mt"] = (agg, form, group)
    if not data["assay"]:
        return out
    assay = data["assay"]["unit"]
    grades = nominal(rows, "grade")
    amounts = [contained(o, g, assay) for o, g in zip(direct_ore, grades, strict=True)]
    out["inf_treo_grade"] = (grades[2], None, [rows[2]])
    f = registered(assay)
    formula = dict(
        formula_id=f.formula_id,
        formula=f.expression,
        formula_sha256=f.sha256,
        factor=f.factor,
        unit="kt",
        input_ids=identify([rows[2]], "ore", "grade"),
    )
    out["inf_treo_kt"] = (amounts[2], formula, [rows[2]])
    check = data["treo_check"] = dict(component_kt=amounts[:3], total_kt=amounts[-1], sum_kt=add(*amounts[:3]))
    check["overlap"] = intersect(check["total_kt"], check["sum_kt"])
    if data["total_contained_kt"]:
        literal = data["total_contained_kt"]["value"]["text"]
        check["printed_total_kt"] = reported_interval(literal)
        check["printed_overlap"] = intersect(check["printed_total_kt"], check["sum_kt"])
    if not mass_ok:
        return out
    values = weighted("mi", data, group)
    narrative = printed_mi(sel, values["mi_treo_grade"][0])
    if narrative:
        data["narrative"] = narrative
        if not narrative["overlap"]:
            data["failed"] = "COMBINED_GRADE_OUTSIDE_INPUT_ENVELOPE"
            return out
    balance = {r["role"]: (r["role"], r["ore"]["text"], r["grade"]["text"]) for r in rows}
    try:
        raw = class_balance(balance, assay)
        check["strict_class_balance"] = True
        if raw["mi_treo_kt"][0] * ({"Mt": 1, "kt": D(".001")}[unit]) != values["mi_treo_kt"][0][0]:
            raise ValueError("scale")
    except ValueError as exc:
        check["strict_class_balance"] = str(exc)
        # Report the sensitivity at the declared precision separately, without changing the issuer's numbers.
        if str(exc) != "TREO total is inconsistent" or not data["notes_for_grade"]:
            return out
        approx = nominal(rows, "grade", display=True)
        display = [contained(o, g, assay) for o, g in zip(direct_ore, approx, strict=True)]
        check["significant_kt"] = dict(
            parts=display[:3], total=display[-1], overlap=intersect(add(*display[:3]), display[-1])
        )
        if not check["significant_kt"]["overlap"]:
            return out
        values["mi_treo_grade"] = (
            weight(list(zip(direct_ore[:2], approx[:2], strict=True))),
            *values["mi_treo_grade"][1:],
        )
        values["mi_treo_kt"] = (add(*display[:2]), *values["mi_treo_kt"][1:])
    if check.get("printed_overlap", True):
        out.update(values)
    return out
