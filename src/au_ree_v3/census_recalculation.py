"""Replay display-only arithmetic from bound Census entries, without feeding SQLite selection."""

from decimal import Decimal
from itertools import product
import re

from .census_class_lanes import bind_pair, oxide_panel
from .census_binding_resources import OXIDE_GROUPS, checked_hm_pairs
from .census_display_evidence import display_temporal
from .census_display_statement_context import oxide_disclosure_counts
from .derivations import registered_formula
from .normalization import reported_interval
from .researcher_resource_rules import publication_bound

SHARED = ("statement_id", "scope", "statement_date", "category", "material")
CONTAINED = {f"{q}_treo_kt": (f"{q}_ore_mt", f"{q}_treo_grade") for q in ("mi", "inf")}
GROUPS = {k: tuple("el_" + s.lower() for s in v) for k, v in OXIDE_GROUPS.items()}
TARGETS = {**CONTAINED, **GROUPS}
_ORE_SCALE = {"Mt": "1", "million tonnes": "1", "kt": "0.001", "t": "0.000001"}


def _source_context(item):
    proof = item["evidence"]
    return ([item.get(k) for k in SHARED], proof.get("sha256"), proof.get("page"),
            proof.get("metadata", {}).get("cutoff"))


def _located(item, text):
    raw = item.get("raw_value")
    quote = " ".join(item["evidence"].get("quote", "").split())
    distribution = (item["origin"]=="AS_REPORTED_MINERAL_COMPOSITION"
                    and item.get("panel_heading") and item["material"]=="MINERAL_DISTRIBUTION")
    return ((item["origin"] == "AS_REPORTED_RESOURCE" or distribution) and item.get("evidence_grade") != "OCR_UNCHECKED"
            and "OCR_UNCHECKED" not in item["badges"] and raw and quote and quote in text
            and re.search(r"(?<![\d.])" + re.escape(raw) + r"(?!\d|\.\d)", quote))


def _witness(items, pid, scope, survey, qualified, cutoff):
    shared, h, page, _ = key = _source_context(items[0])
    if not all(shared[i] for i in (0, 1, 3, 4)) or any(_source_context(v) != key for v in items):
        raise ValueError("different or incomplete statement, page, class or material")
    edition = scope.get(h)
    if not edition or pid not in edition["project_ids"]:
        raise ValueError("edition outside project")
    clock = publication_bound(display_temporal(qualified, edition), cutoff)
    if not clock or not page or not 1 <= page <= len(survey.pages(h)):
        raise ValueError("page or time not verified")
    text = " ".join(survey.pages(h)[page-1].split())
    if not all(_located(v, text) for v in items):
        raise ValueError("original printed inputs not reproduced")
    return clock, text


def _reading(item, scale="1"):
    values = tuple(v * Decimal(scale) for v in reported_interval(item["raw_value"]))
    if values[0] <= 0 or values[0] != Decimal(item["value"].replace(",", "")):
        raise ValueError("inconsistent printed magnitude")
    return values


def _contained(field, items, text):
    ore, grade = items
    if (ore["material"] != "WHOLE_ORE" or grade["basis"] != "TREO" or ore["unit"] != "Mt"
            or ore["raw_unit"] not in _ORE_SCALE or grade["raw_unit"] != grade["unit"]
            or grade["unit"] not in ("ppm", "%")):
        raise ValueError("whole ore and TREO grade required")
    classes = ("INFERRED_ONLY",) if field.startswith("inf") else ("INDICATED_ONLY", "MEASURED_INDICATED_TOTAL", "MEASURED_ONLY")
    if ore["category"] not in classes:
        raise ValueError("class mismatch")
    a, b = (v["evidence"] for v in items)
    lines = [re.search(r"\bline (\d+)\b", e["locator"]) for e in (a, b)]
    if a["quote"] != b["quote"] and not (all(lines) and lines[0][1] == lines[1][1]):
        raise ValueError("no common row")
    mass = _reading(ore, _ORE_SCALE[ore["raw_unit"]])
    grades = _reading(grade)
    formula = registered_formula("contained-treo-from-mt-" + ("ppm" if grade["unit"] == "ppm" else "pct") + "-v1")
    values = [format(x*y*Decimal(formula.factor), "f") for x,y in zip(mass,grades,strict=True)]
    info = dict(formula_id=formula.formula_id, formula=formula.expression, formula_sha256=formula.sha256,
                calculated_kt=values[0], rounding_interval=values[1:], ore_to_mt=_ORE_SCALE[ore["raw_unit"]])
    quote = " ".join(a["quote"].split())
    direct = re.search(re.escape(quote) + r" for ([\d,]+(?:\.\d+)?) t of TREO\b", text, re.I)
    if direct and a["quote"] == b["quote"] and quote.upper().endswith("TREO"):
        amount = reported_interval(direct[1])[0] / 1000
        info.update(direct_quote=direct[0], reported_tonnes=direct[1],
                    within_interval=Decimal(values[1]) <= amount <= Decimal(values[2]))
        return format(amount, "f"), "kt", info
    return values[0], "kt", info


def _sum(field, items):
    names = OXIDE_GROUPS[field]
    first = items[0]
    unit = first["unit"]
    if first["material"].startswith("SCREENED_SIZE_FRACTION") or first["material"] == "WHOLE_ORE":
        expected, raw = "ppm", "ppm"
    elif first.get("panel_heading") and first["material"] in ("HEAVY_MINERAL","MINERAL_DISTRIBUTION"):
        expected, raw = ("%（組成）" if first["material"]=="MINERAL_DISTRIBUTION" else "%"), "%"
    elif first["material"] == "REPORTED_TREO":
        expected, raw = "% of TREO", "%"
    else:
        raise ValueError("denominator not independently bound")
    if any(v["basis"] != s or v["unit"] != expected or v["raw_unit"] != raw
           for s,v in zip(names,items,strict=True)):
        raise ValueError("species or unit mismatch")
    if raw == "ppm" and len({v["evidence"]["quote"] for v in items}) != 1:
        raise ValueError("different grade rows")
    readings = [_reading(v) for v in items]
    values = [sum(row) for row in zip(*readings, strict=True)]
    if values[2] > (100 if raw == "%" else 1000000):
        raise ValueError("sum exceeds denominator")
    return format(values[0], "f"), unit, dict(formula_id="census-display-oxide-sum-v1",
        formula=" + ".join(names), rounding_interval=[format(v, "f") for v in values[1:]])


def calculate(field, items, context):
    clock, text = _witness(items, *context)
    value, unit, info = _contained(field, items, text) if field in CONTAINED else _sum(field, items)
    first = items[0]
    proof = first["evidence"]
    names = OXIDE_GROUPS.get(field, ("Ore", "TREO"))
    operands = [dict(species=s, value=v["raw_value"], unit=v["raw_unit"], evidence=v["evidence"],
                     lineage_id=v.get("lineage_id")) for s,v in zip(names,items,strict=True)]
    meta = dict(**info, unit=unit, operands=operands, cutoff=proof.get("metadata", {}).get("cutoff"),
                temporal_decision_id=clock["temporal_decision_id"])
    extra = {k: first[k] for k in SHARED}
    extra.update(unit=unit, raw_unit=unit, raw_value=value, basis="TREO" if field in CONTAINED else "+".join(names),
                 badges=["CALCULATED"])
    if "direct_quote" in info:
        proof = dict(proof, quote=info["direct_quote"])
        extra.update(raw_unit="t", raw_value=info["reported_tonnes"], badges=[])
    return value, {**proof, **clock, "metadata": meta}, extra


def resolved_calculation(field, items, context):
    try:
        return calculate(field, items, context)
    except ValueError:
        if field in CONTAINED:
            rebound = bind_pair(items, context)
            if not rebound:
                raise
            return calculate(field, rebound, context)
        panel = oxide_panel(items, context[2])
        if not panel:
            raise
        material, heading = panel
        rebound = [dict(v, material=material, panel_heading=heading,
                        category=v["category"] or ("DISTRIBUTION" if material=="MINERAL_DISTRIBUTION" else ""))
                   for v in items]
        value, proof, extra = calculate(field, rebound, context)
        proof["metadata"]["denominator_evidence"] = heading
        return value, proof, extra


def recalculate(project, scope, survey, qualified, cutoff, review):
    entries = {f: c["entries"] for f,c in project["cells"].items()}
    context = project["project_id"], scope, survey, qualified, cutoff
    audit = review["recalculation"] = {}
    counts = list(oxide_disclosure_counts(entries))
    audit["elements_reported"] = {"statements": {x["statement_id"]: v for v,_,x in counts},
                                  "existing": [v["value"] for v in entries["elements_reported"]]}
    panels = {k: (v,p,e) for k,v,p,e in checked_hm_pairs(project, GROUPS, scope, survey, qualified, cutoff, review)}
    for field, inputs in TARGETS.items():
        row = audit[field] = {"missing": [f for f in inputs if not entries[f]], "rejected": [], "computed": [],
                              "existing": [v["value"] for v in entries[field]]}
        results = []
        if field in panels:
            results.append(panels[field])
        else:
            for items in product(*(entries[f] for f in inputs)):
                try:
                    results.append(resolved_calculation(field, items, context))
                except ValueError as exc:
                    row["rejected"].append(str(exc))
        for value, proof, extra in results:
            row["computed"].append(dict(value=value, unit=extra["unit"], statement_id=extra["statement_id"],
                                        formula=proof["metadata"]["formula_id"]))
            if not entries[field] and len(results) == 1:
                yield field, value, proof, extra


# Public entry points for evidence-bound Census readback.
calculation_witness = _witness
