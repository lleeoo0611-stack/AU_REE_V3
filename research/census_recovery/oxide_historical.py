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
if __package__:
    from .oxide_distribution import single, spans, one, amt
else:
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


def _scope_name(text):
    return re.sub(r"^mt\.?\s+", "mount ", " ".join(text.casefold().split()))


def _resource_period(lines, table, scope):
    """The source can print a table backlink in a separate two-column geological note."""
    from au_ree_v3.development import reported_calendar_date

    token = rf"\(Table {re.escape(table)}\) at (.+?) \(as of (\d+)(?:st|nd|rd|th)? (\w+ \d{{4}})\) to JORC Code"
    left = " ".join(re.split(r"\s{3,}", line.strip())[0] for line in lines if line.strip())
    link = single(re.finditer(token, left, re.I))
    if not link or _scope_name(link[1]) != _scope_name(scope):
        return
    try:
        return reported_calendar_date(f"{link[2]} {link[3]}")
    except ValueError:
        return


def _aggregate_rows(lines, index, page):
    """Bind only a named project total with its own class rows. Never sum deposit rows."""
    from au_ree_v3.comparability import TOTAL_REO_15

    from au_ree_v3.derivation_math import converted_reported_interval

    heads = spans(lines, page, index)
    if len(heads) < 3:
        return
    field = re.fullmatch(r"(\w+\d) (ppm|%)", heads[-1].text)
    if (not field or field[1] not in TOTAL_REO_15 or heads[0].text != "000 tonnes"
            or not re.fullmatch(r"T?REO%\d*", heads[1].text)):
        return
    stop = one(lines, page, r"^\s*Source:\s+\S+")
    title = one(lines, page, r"^\s*Total (?:T?REO|mineral) resources?\s*$")
    if not title or not stop or not index < title.line < stop.line:
        return
    rows = [k for k in range(title.line + 1, stop.line) if lines[k-1].strip()]
    if len(rows) != 4:
        return
    categories = ("Measured", "Indicated", "Inferred", "Total")
    measured = []
    for cat, n in zip(categories, rows):
        data = spans(lines, page, n)
        if len(data) != len(heads) + 1 or data[0].text != cat:
            return
        if any(not column_spans_overlap(x, y) for x, y in zip(heads, data[1:])):
            return
        if not re.fullmatch(r"\d+(?:[ ,]\d{3})*", data[1].text):
            return
        if not all(re.fullmatch(r"\d+(?:\.\d+)?", x.text) for x in data[2:]):
            return
        measured.append((Decimal(re.sub("[ ,]", "", data[1].text)), data[-1]))
    mass, reading = measured[-1]
    if converted_reported_interval(reading.text, field[2], "%", None)[1] > amt(data[2])[2]:
        return
    if mass <= 0 or any(m <= 0 for m, _ in measured) or sum(m for m, _ in measured[:-1]) != mass:
        return
    # The reported total is an observation. Record any discrepancy against an
    # independent recomputation, never substitute or derive from this series.
    weighted = [sum(m * amt(v)[i] for m, v in measured[:-1]) / mass for i in (0, 1, 2)]
    overlap = max(weighted[1], amt(reading)[1]) <= min(weighted[2], amt(reading)[2])
    return dict(basis=field[1], unit=field[2], reading=reading.to_dict(), header=heads[-1].to_dict(),
                lines=[index, title.line, *rows, stop.line], mass_kt=str(mass), grade_pct=data[2].text,
                class_weighted=list(map(str, weighted)),
                classes_reproduce_total=overlap)


def historical_total(lines, index, page, subject):
    """Parse a public multi-deposit resources table independently of the current MRE."""
    heading = single((k for k in range(max(1, index-5), index)
                      if re.match(r"^Table \d+(?:\.\d+)*\. Resources for ", lines[k-1], re.I)))
    if not heading:
        return
    caption = " ".join(" ".join(lines[heading-1:index-1]).split())
    title = re.fullmatch(r"Table (\d+(?:\.\d+)*)\. Resources for (.+?) deposits at (.+?) "
                         r"\(using cut-off grade of (\d+(?:\.\d+)?)% (T?REO)\)\.", caption, re.I)
    if not title or _scope_name(title[3]) != _scope_name(subject) or re.search(r"reserve|target", caption, re.I):
        return
    period = _resource_period(lines, title[1], title[3])
    panel = _aggregate_rows(lines, index, page)
    if not period or not panel:
        return
    panel["lines"].insert(0, heading)
    link = one(lines, page, rf"\(Table {re.escape(title[1])}\) at ")
    if not link or link.line >= len(lines):
        return
    panel["lines"].extend([link.line, link.line+1])
    return dict(panel, caption=caption, day=period, scope=title[3], page=page,
                cutoff=dict(amount=title[4], unit="%", analyte=title[5]))


def _physical_total(body, lines, panel):
    """Read the original again via PyMuPDF; no cached layout assent."""
    import pymupdf
    from au_ree_v3.table_geometry import group_words_by_line, mupdf_words

    with pymupdf.open(stream=body, filetype="pdf") as pdf:
        rows = group_words_by_line(mupdf_words(pdf[panel["page"]-1]))
    relevant = panel["lines"][1:-2]
    words = [" ".join(w.text for w in r) for r in rows]
    indices = [single(i for i, s in enumerate(words) if s == " ".join(lines[k-1].split())) for k in relevant]
    if None in indices or sorted(indices) != indices:
        return
    upper, last = rows[indices[0]], rows[indices[-2]][-1]
    if [w.text for w in upper[-2:]] != [panel["basis"], panel["unit"]]:
        return
    if last.text != panel["reading"]["text"] or not upper[-2].bbox[0] <= last.bbox[0] < last.bbox[2] <= upper[-1].bbox[2]:
        return
    return dict(header=[list(v.bbox) for v in upper[-2:]], total=list(last.bbox))


def _government_period(edition, survey, cutoff):
    from au_ree_v3.census_public_disclosures import exact_public_response, public_intake_rows
    from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
    from zoneinfo import ZoneInfo

    ref = edition["receipt_sha256"]
    response = exact_public_response(survey.cas, public_intake_rows(survey.cas, ref), edition["url"], "application/pdf")
    if (response["sha256"], response["at"]) != (edition["sha256"], edition["acquired_at"]):
        raise ValueError("Mismatched archived PDF capture")
    stamp = datetime.fromisoformat(response["at"])
    if stamp.utcoffset() is None:
        raise ValueError("unqualified public capture date")
    day = stamp.astimezone(ZoneInfo("Asia/Taipei")).date().isoformat()
    proof = TemporalEvidence(edition["sha256"], "ARCHIVED_PUBLIC_CAPTURE", day, "sha256:"+ref, ref)
    clock = evaluate_temporal(source_sha256=edition["sha256"], observation_role="DOCUMENT", cutoff=cutoff,
                              acquired_at=response["at"], evidence=[proof])
    return publication_bound(clock, cutoff)


def matching_summary(raw, panel):
    """Match the mass and bulk grade in one column, never the adjacent company statistics."""
    lines = raw.splitlines()
    for number, line in enumerate(lines):
        title = re.search(r"\bTotal (.+?)\s*$", line, re.I)
        if not title or _scope_name(title[1]) != _scope_name(panel["scope"]):
            continue
        start, end = max(0, number-2), number + 5
        block = lines[start:end]
        section = " ".join(" ".join(x[title.start():].split()) for x in block)
        if not re.search(r"\bmineral resources? Total ", section, re.I):
            continue
        amounts = single(re.finditer(r"\b([\d,]+)\s*kt at (\d+(?:\.\d+)?)%", section, re.I))
        contained = single(re.finditer(r"\bcontained (T?REO) of ([\d,]+)\s*kt\b", section, re.I))
        if not amounts or not contained or contained[1] != panel["cutoff"]["analyte"]:
            continue
        if amounts[1].replace(",", "") != panel["mass_kt"] or amounts[2] != panel["grade_pct"]:
            continue
        _, lo, hi = reported_interval(amounts[2])
        _, low, high = reported_interval(contained[2])
        scale = Decimal(panel["mass_kt"]) / 100
        if min(high, hi * scale) < max(low, lo * scale):
            continue
        yield dict(quote=" ".join(" ".join(block).split()), column=title.start()+1, line=number+1,
                   contained_kt=contained[2], grade_pct=amounts[2], mass_kt=amounts[1])


def _related_totals(panel, survey, cutoff):
    """Additional public readings only. No shared statement inferred from matching figures."""
    from au_ree_v3.census_public_disclosures import exact_dated_asx_pdf
    from au_ree_v3.contracts.temporal import evaluate_temporal
    from zoneinfo import ZoneInfo

    for h, editions in sorted(survey.editions.items()):
        for ed in editions:
            published = ed["temporal_decision"].get("publication_date")
            if not published or published[:4] != panel["day"][:4] or not panel["day"] <= published <= cutoff:
                continue
            if not ed["url"].startswith("https://announcements.asx.com.au/asxpdf/"):
                continue
            for page, text in enumerate(survey.pages(h), 1):
                for match in matching_summary(text, panel):
                    pin = dict(url=ed["url"], source_sha256=h, intake_sha256=ed["receipt_sha256"])
                    record, proof = exact_dated_asx_pdf(survey.cas, pin, ZoneInfo("Asia/Taipei"))
                    time = evaluate_temporal(source_sha256=h, cutoff=cutoff, publication_date=proof.public_on,
                                             observation_role="DOCUMENT", acquired_at=record["acquired_at"], evidence=[proof])
                    if proof.public_on == published and publication_bound(time, cutoff) and survey.witness(h, page, match["quote"]):
                        yield dict(**record, page=page, **match, publication=published, decision=time.decision_id,
                                   comparison="context only, estimate identity not established", transfer=False)


def _historical_resource(pid, project, document, edition, page, line, panel, cutoff, survey):
    from au_ree_v3.census_display_evidence import source_anchor
    from au_ree_v3.census_display_standard import entry
    from au_ree_v3.observations import digest

    h = edition["sha256"]
    lines = document[page-1].splitlines()
    map_evidence = [x["evidence"] for c in project["cells"].values() for x in c["entries"]
                    if x.get("material") == "INDICATIVE_MIX" and x["evidence"].get("sha256") == h]
    maps = [e["metadata"].get("deposit_map") for e in map_evidence if e["metadata"].get("subject_project") == pid]
    anchor = next((m for m in maps if m and m["quote"].startswith(panel["scope"]+" ")
                   and survey.witness(h, m["page"], m["quote"])), None)
    present = single(project["cells"]["mre_date"]["entries"])
    if not anchor or not present or present.get("date_basis") != "EFFECTIVE_DATE":
        return
    if present["evidence"]["sha256"] == h or not panel["day"] < present["value"] <= cutoff:
        return
    clock = _government_period(edition, survey, cutoff)
    if not clock or panel["day"] > clock["publication_sort_day"]:
        return
    geometry = _physical_total(survey.cas.read(h), lines, panel)
    if not geometry:
        return
    fragments = [dict(page=page, line=n, quote=" ".join(lines[n-1].split())) for n in panel["lines"]]
    if not all(survey.witness(h, q["page"], q["quote"]) for q in fragments):
        return
    if not survey.witness(h, page, panel["caption"]):
        return
    fragments.append(dict(page=page, quote=panel["caption"]))
    reading = panel["reading"]
    raw = reading["text"]
    material = "材料未另註 · 資源表原報"
    label = "歷史原報合計 " + panel["day"] + "，不得與現行估算合併"
    if not panel["classes_reproduce_total"]:
        label += "，分級回算與原報值不符"
    proof = source_anchor(
        edition, page=page, locator=reading["locator"], quote=" ".join(lines[reading["line"]-1].split()),
        subject_project=pid, deposit_map=anchor, receipt=edition["receipt_sha256"],
        temporal_decision_id=clock["temporal_decision_id"], column_fragments=fragments,
        rule="R-SCOPE-PROJECT-TOTAL", historical_scope=panel, whole_project_basis=panel["caption"],
        cutoff=panel["cutoff"], material=material, geometry=geometry, display_only=True, formal=False,
        related_reports=list(_related_totals(panel, survey, cutoff)),
        mcda_eligible=False, disclosure_count_eligible=False, derivation_eligible=False,
    )
    proof.update(clock)
    for key in ("evidence_ids", "matching_evidence_ids"):
        proof["temporal_check"][key] = list(proof["temporal_check"][key])
    return entry(raw, "AS_REPORTED_RESOURCE", proof, category="TOTAL", scope=panel["caption"]+" · "+label,
                 context=dict(historical_mix=label), statement_id=digest([pid, h, page, panel["caption"], panel["day"]]),
                 material=material, statement_date=panel["day"], unit=panel["unit"], raw_unit=panel["unit"],
                 basis=panel["basis"], native_precision=list(map(str, reported_interval(raw)[1:])),
                 lineage_id=digest([pid, h, page, line, reading]))


def _cue_context(lines, line, expected):
    """Recognise a printed field as a table header even if the caption mentions cut-off."""
    head = lines[line-1]
    if len(head.split()) < 2:
        return
    above = " ".join(" ".join(lines[max(0, line-6):line]).split())
    following = lines[line:line+35]
    if re.search(r"\b(?:Annual Mineral Resources Statement|Mineral Resources? Estimate)\b", above, re.I):
        total = next((s for s in following if re.match(r"^\s*Grand Total\s+\d", s, re.I)), None)
        if total and re.search(r"\bTonnes\s+% TREO\s+", head, re.I):
            title = single(x.strip() for x in lines[:line] if re.fullmatch(r"\s*[\w -]+ Project\s*", x))
            if title and _scope_name(title[:-8]) != expected:
                return "different project caption", title
            if not re.search(r"\b(?:ppm|ppt|ppb|g/t)\b", " ".join(lines[line-1:line+2]), re.I):
                return "component unit absent", total
    if re.search(r"(?i)\b(?:oxide conversion factors?|molar masses?|conversion of elements)\b", above):
        return "conversion factor", above
    return None


def _cue_verdict(roles):
    """Report a witness for the most specific observed obstruction, not an absence claim."""
    if "component unit absent" in roles:
        return "B", "component unit absent"
    if "different project caption" in roles:
        return "I", "different project caption"
    if "local value and unit" in roles:
        return "J", "local value and unit"
    if "conversion factor" in roles:
        return "I", "conversion factor"
    explicit = {"price", "threshold", "sample or process", "product"}
    if roles and roles.keys() <= explicit:
        return "I", min(roles)
    return "J", "species label" if "species label" in roles else "formula or sum"


def _review_oxide_field(key, findings, project, survey, cutoff, names, pages):
    from collections import Counter
    from urllib.parse import urlsplit
    from au_ree_v3.census_display_recovery import select_readback_items

    pid, field = key
    roles, examples, candidates = Counter(), {}, []
    for row in findings:
        h, pg, line = row["sha256"], row["page"], row["line"]
        if (h, pg) not in pages:
            pages[h, pg] = survey.pages(h)[pg-1].splitlines()
        lines = pages[h, pg]
        if not row["quote"].strip() or lines[line-1].strip() != row["quote"].strip():
            raise ValueError("oxide location differs from the original")
        source = single(e for e in survey.editions[h] if e["temporal_decision"]["decision_id"] == row["temporal_decision"]
                        and urlsplit(e["final_url"]).hostname in {"www.ga.gov.au", "ga.gov.au"})
        role, detail = _cue_context(lines, line, names[pid]) or (row["role"], None)
        example = dict(sha256=h, page=pg, line=line, quote=row["quote"].strip(), context=detail)
        examples.setdefault(role, example)
        roles[role] += 1
        if source and re.search(r"\d\s+(?:ppm|%)", row["quote"]):
            panel = historical_total(lines, line, pg, names[pid])
            if panel and field == "el_" + panel["basis"].lower():
                item = _historical_resource(pid, project, survey.pages(h), source, pg, line, panel, cutoff, survey)
                if item:
                    candidates.append(item)
    cause, reason = _cue_verdict(roles)
    example = examples.get(reason)
    accepted = select_readback_items(field, candidates)
    gain = None
    if len(accepted) == 1:
        value, = accepted
        proof = value["evidence"]
        cause, reason = "A", "published historical total, isolated from selected estimate"
        example = {k: proof[k] for k in ("sha256", "page", "quote", "locator")}
        gain = dict(project_id=pid, column_id=field, entry=value)
    elif candidates:
        cause, reason = "I", "different printed totals"
    review = dict(project_id=pid, column_id=field, cause=cause, reason=reason, roles=dict(roles),
                  example=example, sources=len({x["sha256"] for x in findings}), occurrences=len(findings))
    return review, gain


def review_oxide_gaps(board, routing, survey):
    """Revisit all oxide page leads without changing a selected statement or opening a new database."""
    import gzip
    import json

    projects = {p["project_id"]: p for p in board["projects"]}
    names = {i: _scope_name(re.sub(r" Project$", "", v["name"])) for i, v in projects.items()}
    wanted = {(r["project_id"], r["column_id"]): [] for r in routing["cells"]
              if r["column_id"].startswith("el_") and r["gate"] == "page cue without bound value"}
    body = survey.cas.read(routing["preselection"]["ledger"])
    for x in json.loads(gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body):
        if x["lane"] != "species":
            continue
        for f in x["fields"]:
            if (x["project"], f) in wanted:
                wanted[x["project"], f].append(x)
    pages, reviewed, gains = {}, [], []
    for (pid, field), rows in sorted(wanted.items()):
        if not rows or projects[pid]["cells"][field]["entries"]:
            raise ValueError("different oxide review baseline")
        review, gain = _review_oxide_field((pid, field), rows, projects[pid], survey, board["cutoff"], names, pages)
        reviewed.append(review)
        if gain:
            gains.append(gain)
    return dict(reviewed=reviewed, gains=gains, physical_pages=len(pages))
