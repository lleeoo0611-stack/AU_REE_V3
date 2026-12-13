"""Reconcile a dated JORC attributes panel against its independent grades and geological basis."""

import re
from decimal import Decimal
from au_ree_v3.census_native_magnet_groups import read_magnet_resource_summary
from au_ree_v3.census_binding_resources import reported_grade_sum, OXIDE_GROUPS
from au_ree_v3.census_recalculation import calculation_witness, SHARED
from au_ree_v3.census_display_standard import entry
from au_ree_v3.normalization import reported_interval, exact_unit_exponent
from au_ree_v3.resource_table_binding import column_spans_overlap, layout_line_spans, original_line_span
from oxide_distribution import single, one, spans, amt
import inputs as z


def record(doc, page, line0, line1):
    lines = doc.pages[page - 1].splitlines()
    return dict(
        page=page,
        locator=f"PDF page {page}, lines {line0}-{line1}",
        quote=" ".join(" ".join(lines[line0 - 1 : line1]).split()),
    )


def provenance(doc, pg, anchors):
    first, second = anchors
    if first["physical_page"] != pg - 1 or second["physical_page"] != pg:
        return
    subject = re.search(r"/([^/]+?) Mineral Resource estimate", first["text"])
    if not subject or subject[1] + " Mineral Resource estimate" not in second["text"]:
        return
    refs = []
    for page in (pg - 1, pg):
        lines = doc.pages[page - 1].splitlines()
        r = one(lines, page, r"Sources?:\s+File named \[.+?\.pdf\]")
        if not r:
            return
        refs.append(record(doc, page, r.line, r.line + 2))
    if refs[0]["quote"] != refs[1]["quote"] or not re.search("Executive Summary Table on page", refs[0]["quote"]):
        return
    # No economic cutoff is not by itself a denominator. Require a connected
    # estimate model, a single mineralised rock domain, and dry bulk density.
    continuity = one(doc.pages[pg - 2].splitlines(), pg - 1, "Mineral Resource statement is presented in Table")
    if not continuity:
        return
    linked = record(doc, pg - 1, continuity.line, continuity.line + 1)
    if any(v["text"].strip().split(":")[0] not in linked["quote"] for v in anchors):
        return
    basis = {}
    for page in range(pg, min(pg + 10, len(doc.pages) + 1)):
        lines = doc.pages[page - 1].splitlines()
        if subject[1] not in doc.pages[page - 1]:
            continue
        domain = one(lines, page, r"\bsingle mineralised domain\b")
        ore = one(lines, page, r"\bOre and waste discrimination is not required\b")
        if ore:
            orequote = record(doc, page, ore.line, ore.line + 4)
            if "mineralised" in orequote["quote"] and "Mineral Resource model" in orequote["quote"]:
                basis["ore"] = orequote
        if not domain:
            continue
        block = record(doc, page, domain.line - 1, domain.line + 4)
        if "Dry bulk density" not in block["quote"] or "mineralised" not in block["quote"]:
            continue
        role = one(lines, page, r"\boxides\b")
        if not role:
            continue
        grades = record(doc, page, role.line, role.line + 3)
        targets = {re.split("[0-9]", s)[0] for s in OXIDE_GROUPS["magnet_reo"]}
        if (
            not all(re.search(r"\b" + s + r"\b", grades["quote"]) for s in targets)
            or "block model" not in grades["quote"]
        ):
            continue
        basis.update(model=block, grades=grades)
    if len(basis) == 3:
        return dict(
            reported_source=refs, link=linked, basis=basis, denominator="WHOLE_ORE", role="RESOURCE_BLOCK_MODEL"
        )


def align(doc, items, summary):
    page = items[0]["evidence"]["page"]
    lines = doc.pages[page - 1].splitlines()
    unit = items[0]["raw_unit"]
    scale = Decimal(10) ** exact_unit_exponent(unit, "ppm")
    hdr = items[0]["evidence"]["metadata"]["category_header"]["line"]
    columns = spans(lines, page, hdr)[1:]
    tn = spans(lines, page, hdr + 1)
    if not tn[0].text.startswith("Tonnage (Mt)"):
        return
    totals = {col.text: single(t for t in tn[1:] if column_spans_overlap(col, t)) for col in columns}
    if any(v is None for v in totals.values()):
        return
    parts = {cl: details for value, cl, details in summary}
    mass = sum(amt(totals[cl])[0] for cl in parts)
    if mass != amt(totals[columns[-1].text])[0] or mass <= 0:
        return
    checks = []
    for item in items:
        if item["unit"] != unit or item["raw_unit"] != unit or unit != "%":
            return
        header = item["evidence"]["metadata"]["header"]
        fields = spans(lines, page, header["line"])
        if fields[0].text != f"{item['basis']} ({unit})":
            return
        data = {col.text: single(t for t in fields[1:] if column_spans_overlap(t, col)) for col in columns}
        full = data[columns[-1].text]
        if full is None or full.text != item["raw_value"]:
            return
        low = high = Decimal(0)
        for cl, m in parts.items():
            cell = data[cl]
            if not cell or m["unit_anchor"]["text"] != "(ppm)":
                return
            witness = single(a for a in m["observed_component_columns"] if a["header"]["text"] == item["basis"])
            if not witness or reported_interval(witness["value"]["text"])[0] != amt(cell)[0] * scale:
                return
            tonnage = amt(totals[cl])[0]
            if reported_interval(m["resource_summary_controls"][0]["text"])[0] != tonnage:
                return
            low += tonnage * amt(cell)[1]
            high += tonnage * amt(cell)[2]
            checks.append(
                dict(
                    species=item["basis"],
                    jorc_class=cl,
                    ppm_column=witness,
                    mass=totals[cl].to_dict(),
                    reported_position=cell.to_dict(),
                    unit_exponent=exact_unit_exponent(unit, "ppm"),
                )
            )
        if max(low / mass, amt(full)[1]) > min(high / mass, amt(full)[2]):
            return
    return checks


def sums(pid, items, context):
    first = items[0]
    h = first["evidence"]["sha256"]
    profile = z.read("config/research_profiles/census_magnet_resource_summaries_v1.json")
    spec = single(
        s
        for s in profile["bindings"]
        if s["source_sha256"] == h and s["project_id"] == pid and s["statement_date"] == first["statement_date"]
    )
    if not spec or not all(x["evidence"]["metadata"].get("reported_no_cutoff_anchor") for x in items):
        return
    doc = context[2].document(h)
    material = provenance(doc, first["evidence"]["page"], first["evidence"]["metadata"]["scope_anchors"])
    if not material:
        return
    summary = read_magnet_resource_summary(doc, spec)
    if len(summary) < 2:
        return
    checks = align(doc, items, summary)
    if not checks:
        return
    clock, _ = calculation_witness(items, *context)
    read = {v["basis"]: reported_interval(v["raw_value"]) for v in items}
    for key, subset in OXIDE_GROUPS.items():
        if not set(subset) <= read.keys():
            continue
        value, lo, hi = reported_grade_sum(read, subset)
        if Decimal(hi) > 100:
            continue
        selected = [v for v in items if v["basis"] in subset]
        evidence = selected[0]["evidence"]
        versions = dict(
            formula_id="census-paired-oxide-grade-sum-v1",
            formula=" + ".join(subset),
            unit="%",
            rounding_interval=[lo, hi],
            operands=[
                dict(species=v["basis"], value=v["raw_value"], unit="%", evidence=v["evidence"]) for v in selected
            ],
            cutoff=evidence["metadata"]["reported_no_cutoff_anchor"],
            denominator_witnesses=material,
            independent_class_controls=checks,
            temporal_decision_id=clock["temporal_decision_id"],
        )
        extra = {k: first[k] for k in SHARED}
        extra.update(material="WHOLE_ORE", badges=["CALCULATED"], unit="%", raw_unit="%", basis="+".join(subset))
        yield key, entry(value, "DISPLAY_DERIVATION", {**evidence, **clock, "metadata": versions}, **extra)
