"""Historical, caption-dated resource totals with independent matching physical editions."""

from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from datetime import datetime
import re
from au_ree_v3.normalization import reported_interval
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.resource_table_binding import original_line_span, column_spans_overlap
from au_ree_v3.census_binding_resources import eligible_oxide_edition
from au_ree_v3.researcher_resource_rules import publication_bound
from oxide_distribution import single, spans, one, amt


def checked_table(item, project, edition, doc):
    e = item["evidence"]
    pg = e["page"]
    lines = doc.pages[pg - 1].splitlines()
    position = re.search(r"line (\d+),", e["locator"])
    if not position:
        return
    row = int(position[1])
    h = e["metadata"]["header"]
    if "line" not in h or h["text"] != item["basis"]:
        return
    head = h["line"]
    scope = one(lines, pg, "^" + re.escape(item["scope"]) + "$")
    if not scope or not registered_resource_scope({"caption_anchors": [scope.to_dict()]}, project):
        return
    if not scope.line < head < row or scope.line + 2 != head:
        return
    title = single(
        original_line_span(lines, k, pg)
        for k in range(row + 1, min(row + 5, len(lines) + 1))
        if re.match(r"\s*Table \d+:", lines[k - 1])
    )
    if not title:
        return
    dates = re.search(r"(\d[\d,]*(?:[.]\d+)?)\s*ppm\s+(\w+)\s+cut.off[.]\s+(\w+ 20\d\d)", title.text, re.I)
    if not dates:
        return
    month = datetime.strptime(dates[3], "%B %Y").strftime("%Y-%m")
    alias = scope.text.split(" Project")[0]
    if not title.text.split(":")[-1].strip().lower().startswith(alias.casefold() + " "):
        return
    number = title.text.split(":")[0]
    shared = []
    for n in range(max(1, pg - 3), pg):
        folded = " ".join(doc.pages[n - 1].split())
        site = re.search(re.escape("main " + alias + " Project (" + number + ")"), folded, re.I)
        code = re.search(
            re.escape(alias)
            + r" Mineral Resource estimate was first reported in "
            + re.escape(dates[3])
            + r" in accordance with the guidelines of the (\d+) Edition of the JORC Code[^.]+\.",
            folded,
            re.I,
        )
        if not code or not site:
            continue
        shared.append(
            dict(page=n, quote=folded[code.start() : site.end()], jorc=code[1], role="FIRST_REPORT_AND_MAIN_SCOPE")
        )
    if len(shared) != 1:
        return
    headings = spans(lines, pg, head)
    u = spans(lines, pg, head - 1)
    if [v.text for v in u[:2]] != ["Category", "Tonnes"]:
        return
    label = single(x for x in headings if x.text == item["basis"])
    if not label:
        return
    unit = single(x for x in u if x.text == "ppm" and column_spans_overlap(x, label))
    if not unit:
        return
    cells = {}
    for line in range(head + 1, row + 1):
        parts = spans(lines, pg, line)
        if not parts:
            continue
        cat = parts[0].text.upper()
        if cat not in ("MEASURED", "INDICATED", "INFERRED", "TOTAL") or cat in cells:
            return
        weight = single(x for x in parts if column_spans_overlap(x, u[1]))
        val = single(x for x in parts if column_spans_overlap(x, label))
        if not val or not weight or not re.fullmatch(r"\d{1,3}(,\d{3})+", weight.text):
            return
        cells[cat] = (weight, val)
    aggregate = cells.pop("TOTAL", None)
    if len(cells) < 2 or not aggregate or aggregate[1].text != item["raw_value"]:
        return
    mass = amt(aggregate[0])[0]
    if mass != sum(amt(w)[0] for w, v in cells.values()) or mass <= 0:
        return
    lower, upper = [sum(amt(w)[0] * amt(v)[i] for w, v in cells.values()) / mass for i in (1, 2)]
    if max(amt(aggregate[1])[1], lower) > min(amt(aggregate[1])[2], upper):
        return
    return dict(
        report_month=month,
        cutoff=dict(amount=dates[1], analyte=dates[2], unit="ppm"),
        total_tonnes=aggregate[0].to_dict(),
        unit=unit.to_dict(),
        caption=title.to_dict(),
        scope=scope.to_dict(),
        witness=shared[0],
        classes={cat: [v.to_dict() for v in pair] for cat, pair in cells.items()},
        precision_control=[str(lower), str(upper)],
    )


def historical_facts(items, project, docs, survey, qualified, cutoff):
    rows = defaultdict(list)
    for f, v in items:
        if not f.startswith("el_") or v["category"] != "TOTAL" or v["unit"] != "ppm":
            continue
        if v["evidence"]["metadata"]["rule"] != "census-display-original-facts-v1":
            continue
        rows[f].append(v)
    for f, staff in rows.items():
        if len({x["evidence"]["sha256"] for x in staff}) < 2:
            continue
        if len({(x["scope"], x["raw_value"], x["raw_unit"], x["material"]) for x in staff}) != 1:
            continue
        matches = []
        for x in staff:
            h = x["evidence"]["sha256"]
            rec = checked_table(x, project, docs[h], survey.document(h))
            if rec:
                matches.append((x, rec))
        if len(matches) != 1:
            continue
        x, rec = deepcopy(matches[0])
        e = x["evidence"]
        h = e["sha256"]
        timing = publication_bound(eligible_oxide_edition(docs[h], qualified), cutoff)
        e.update(timing)
        rec["other_total_readings"] = [v["evidence"] for v in staff if v["evidence"]["sha256"] != h]
        e["metadata"].update(
            historical_scope=rec,
            cutoff=rec["cutoff"],
            date_role="REPORTED_ESTIMATE_MONTH",
            temporal_decision_id=timing["temporal_decision_id"],
        )
        x["statement_date"] = rec["report_month"]
        x["scope"] = x["scope"] + " · " + rec["caption"]["text"] + " · JORC " + rec["witness"]["jorc"]
        yield f, x


# A comparative issuer report can cover several projects. A printed sum, its two
# components and the values in a second panel must all refer to the same total.
PAIRED_RULE = "historical-paired-resource-panels-v1"


def paired_panel(lines, page):
    from au_ree_v3.comparability import TOTAL_REO_15
    from au_ree_v3.observations import NUMBER

    header = one(lines, page, r"^\s*Category\s+Tonnes\s+\w+\+\w+\s+TREO\s+\w+\s+\w+\s*$")
    total = one(lines, page, r"^\s*TOTAL\s+[\d,]+\s+")
    if not header or not total or total.line < header.line + 5:
        return
    headings = spans(lines, page, header.line)
    names = [s.text for s in headings]
    if len(names) != 6 or names[2].split("+") != names[4:]:
        return
    if len(set(names[4:]).intersection(TOTAL_REO_15)) != 2:
        return
    units = spans(lines, page, header.line + 1)
    if [s.text for s in units] != ["%", "%", "ppm", "ppm"]:
        return
    if not all(column_spans_overlap(a, b) for a, b in zip(headings[2:], units)):
        return
    rows = []
    for k, cat in enumerate(("Measured", "Indicated", "Inferred", "TOTAL"), total.line - 3):
        parts = spans(lines, page, k)
        if len(parts) != 6 or parts[0].text.removeprefix("Total ") != cat:
            return
        if not all(re.fullmatch(NUMBER, v.text) for v in parts[1:]):
            return
        if not all(column_spans_overlap(a, b) for a, b in zip(headings[3:], parts[3:])):
            return
        rows.append(parts[1:])
    return dict(labels=names, rows=[[x.text for x in row] for row in rows],
                columns=[dict(header=a.to_dict(), unit=b.to_dict(), reading=c.to_dict())
                         for a, b, c in zip(headings[-2:], units[-2:], rows[-1][-2:])],
                fragments=[dict(page=page, quote=" ".join(lines[n - 1].split()))
                           for n in [header.line, header.line + 1, *range(total.line - 3, total.line + 1)]])


def paired_scope(lines, page, project, labels):
    title = one(lines, page, r"^\s*[\w -]+ Project\s*$")
    jorc = one(lines, page, r"Mineral Resource was first reported .*2012 JORC Code")
    caption = one(lines, page, r"^\s*Table \d+: .* Resources at a .* cut-off, ")
    if not title or not jorc or not caption:
        return
    total = one(lines, page, r"^\s*TOTAL\s+[\d,]+\s+")
    if not total or total.line + 1 != caption.line or not title.line < total.line < jorc.line:
        return
    if not re.match(r"^\s*Category\s+Tonnes", lines[title.line]):
        return
    if not registered_resource_scope({"caption_anchors": [s.to_dict() for s in (title, jorc)]}, project):
        return
    subject = title.text.removesuffix(" Project")
    match = re.fullmatch(r"Table \d+: " + re.escape(subject) + r" Rare Earths Resources at a "
                         + r"(\d+(?:\.\d+)?)%" + re.escape(labels[2]) + r" cut-off, (\w+ 20\d\d)", caption.text)
    if not match or f"{subject} Mineral Resource was first reported {match[2]} " not in jorc.text:
        return
    try:
        month = datetime.strptime(match[2], "%B %Y").strftime("%Y-%m")
    except ValueError:
        return
    return dict(title=title.text, month=month, cutoff=dict(amount=match[1], unit="%", analyte=labels[2]),
                fragments=[dict(page=page, quote=s.text) for s in (title, caption, jorc)])


def corroborate(panel, scope, text, page):
    overview = paired_panel(text.splitlines(), page)
    if not overview or any(overview[k] != panel[k] for k in ("labels", "rows")):
        return
    flat = " ".join(text.split())
    anchor = "JORC Resources at the " + scope["title"]
    if flat.count(anchor) != 1 or "following diluted resources" not in flat.split(anchor)[1].split("Category")[0]:
        return
    # In the second panel require exact left alignment of both individual grades.
    for col in overview["columns"]:
        if col["header"]["start_column"] != col["reading"]["start_column"]:
            return
    return overview["fragments"] + [dict(page=page, quote=anchor)]


def paired_check(rows, combined, text, page):
    tonnes, grade, treo, left, right = map(reported_interval, rows[-1])
    lo, hi = left[1] + right[1], left[2] + right[2]
    if tonnes[0] <= 0 or max(lo, grade[1] * 10000) > min(hi, grade[2] * 10000, treo[2] * 10000):
        return
    match = single(re.finditer(r"contained " + re.escape(combined)
                               + r" has increased to ([\d,]+) tonnes", " ".join(text.split())))
    if not match or not re.fullmatch(r"\d{1,3}(?:,\d{3})+", match[1]):
        return
    mass = reported_interval(match[1])[0]
    if not lo * tonnes[0] <= mass * 1000000 <= hi * tonnes[0]:
        return
    # Do not reconcile class tonnages or use them to infer grade.
    diff = tonnes[0] - sum(reported_interval(row[0])[0] for row in rows[:-1])
    return dict(total_minus_classes_tonnes=str(diff), combined_ppm_bounds=[str(lo), str(hi)],
                contained=dict(page=page, quote=match[0]))


def annual_readings(ed, survey, registry, cutoff, pages, ids):
    from au_ree_v3.contracts.temporal import TemporalDecision

    h = ed["sha256"]
    clock = publication_bound(TemporalDecision(**ed["temporal_decision"]), cutoff)
    if not clock or ed.get("integrity") != "EXACT_SHA" or ed["temporal_decision"]["source_sha256"] != h:
        return
    doc = survey.pages(h)
    code = single((n, m) for n, text in enumerate(doc[:4], 1)
                  for m in re.finditer(r"ASX Code: ([A-Z0-9]{3})\b", text))
    if not code or not any(registry[i].listing_code == code[1][1] for i in ed["project_ids"]):
        return
    issuer = dict(page=code[0], quote=code[1][0])
    for page in pages:
        lines = doc[page - 1].splitlines()
        panel = paired_panel(lines, page)
        if not panel:
            continue
        matches = [(i, paired_scope(lines, page, registry[i], panel["labels"]))
                   for i in ids if registry[i].listing_code == code[1][1]]
        match = single((i, s) for i, s in matches if s and s["month"] < cutoff[:7])
        if not match:
            continue
        pid, scope = match
        copy = single((n, check) for n in pages if n + 1 < page
                      if (check := corroborate(panel, scope, doc[n - 1], n)))
        if not copy:
            continue
        check = paired_check(panel["rows"], panel["labels"][2], doc[copy[0]], copy[0] + 1)
        if check:
            yield from annual_cells(ed, pid, clock, issuer, scope, panel, copy[1], check)


def annual_cells(ed, pid, clock, issuer, scope, panel, repeat, check):
    from au_ree_v3.census_display_evidence import source_anchor
    from au_ree_v3.census_display_standard import entry
    from au_ree_v3.observations import digest

    cut = scope["cutoff"]
    title = f"{scope['title']} · {scope['month']} 歷史 JORC 2012 全案稀釋資源 · {cut['amount']}% {cut['analyte']} cut-off"
    total = panel["fragments"][-1]
    statement = digest([pid, ed["sha256"], scope, total])
    for col in panel["columns"]:
        basis, raw = col["header"]["text"], col["reading"]["text"]
        line = col["reading"]["line"]
        proof = source_anchor(
            ed, **total, locator=f"PDF page {total['page']}, line {line}, {basis} (ppm)",
            column_fragments=[issuer, *scope["fragments"], *panel["fragments"], *repeat, check["contained"]],
            rule=PAIRED_RULE, receipt=ed["receipt_sha256"], subject_project=pid, column=col,
            historical_scope=scope, whole_project_basis=title, material="WHOLE_ORE", cutoff=cut,
            date_role="REPORTED_ESTIMATE_MONTH", cross_check=check, display_only=True,
            mcda_eligible=False, disclosure_count_eligible=False,
        )
        proof.update(clock)
        yield pid, "el_" + basis.lower(), entry(
            raw, "AS_REPORTED_RESOURCE", proof, scope=title, basis=basis, category="TOTAL",
            material="WHOLE_ORE", statement_date=scope["month"], statement_id=statement,
            unit="ppm", raw_unit="ppm", native_precision=list(map(str, reported_interval(raw)[1:])),
            lineage_id=digest([statement, col]),
        )


def verified_annual(pid, field, item, parents, survey, registry, cutoff):
    """Rebind the entire historical record. Neither a badge nor a source alias is authority."""
    proof = item["evidence"]
    meta = proof.get("metadata", {})
    if meta.get("rule") != PAIRED_RULE or len(parents) != 1:
        return False
    parent = parents[0]["evidence"]
    match = single(re.finditer(r"\b([A-Z][a-z]+ 20\d\d)\b", parent["quote"]))
    if not match or proof["sha256"] == parent["sha256"] or not field.startswith("el_"):
        return False
    try:
        current = datetime.strptime(match[1], "%B %Y").strftime("%Y-%m")
    except ValueError:
        return False
    h = proof["sha256"]
    for ed in survey.editions.get(h, ()):
        if ed["receipt_sha256"] != meta.get("receipt"):
            continue
        pages = range(1, len(survey.pages(h)) + 1)
        records = annual_readings(ed, survey, registry, cutoff, pages, registry)
        return single(v for i, f, v in records if (pid, field) == (i, f)) == item and item["statement_date"] < current
    return False
