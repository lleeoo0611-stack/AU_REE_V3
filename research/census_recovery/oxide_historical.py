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
