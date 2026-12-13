"""Forecast display only. Never splice another version's output into a dated schedule."""

from dataclasses import asdict
from zoneinfo import ZoneInfo
from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_display_recovery import FORECAST_DATE_WINDOW
from au_ree_v3.census_forecast_display import CONCENTRATE_OUTPUT
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.development import reported_calendar_date
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.normalization import exact_unit_exponent, reported_interval
from au_ree_v3.observations import NUMBER
from au_ree_v3.sources import validate_capture_proof
from au_ree_v3.table_geometry import open_table_geometry, group_line_cells, same_word_lane
from forecast_scan import z, re, START, RATE

RULE = "census-reported-product-schedules-v1"
ZONE = ZoneInfo("Asia/Taipei")
PRODUCT_RATE = re.compile(rf"(?P<raw>{NUMBER})\s*(?P<unit>[Mk]?tpa)\b")
NARRATIVE = re.compile(
    rf"\bto produce\s+(?P<qualifier>[~≈]?)(?P<raw>{NUMBER})\s*(?P<unit>[Mk]?tpa)\s+(?P<material>[A-Za-z -]+? concentrate)\b"
)
START_TARGET = re.compile(
    rf"\b(?:project|mine)\s+to be [^.]+?, with production targeted for (?P<token>{FORECAST_DATE_WINDOW})\.", re.I
)
PLAN = re.compile(
    rf"\b(?P<rate>{NUMBER})\s*Mtpa (?:mine plan|plant)\b[^.;]{{0,105}}?\bfirst production (?P<qual>by|in) (?P<token>{FORECAST_DATE_WINDOW})(?=[.; ]|$)",
    re.I,
)
DESIGN = re.compile(
    rf"(?P<qual>~|≈)?(?P<raw>{NUMBER})\s*(?P<unit>[Mk]?tpa) (?P<material>(?:heavy mineral|rare earth) concentrate)$",
    re.I,
)
DATE = re.compile(
    r"\b\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) 20\d\d\b"
)


def norm(text):
    return " ".join(text.split())


def anchor(survey, ed, page, quote, day, **details):
    h = ed["sha256"]
    proof = validate_capture_proof(z.store, ed["receipt_sha256"], h, ZONE)
    decision = evaluate_temporal(
        source_sha256=h,
        cutoff=z.board["cutoff"],
        observation_role="DOCUMENT",
        acquired_at=ed["temporal_decision"]["acquired_at"],
        evidence=(proof,),
    )
    if decision.status != "ELIGIBLE" or day > decision.earliest_proven_public_date:
        raise ValueError("unproven date")
    text = norm(survey.pages(h)[page - 1])
    if not survey.witness(h, page, quote) or text.count(quote) != 1:
        raise ValueError("missing or repeated original anchor")
    pos = text.index(quote)
    return source_anchor(
        ed,
        page=page,
        quote=quote,
        published_at=day,
        locator=f"PDF page {page}, whitespace-folded characters {pos}-{pos + len(quote)}",
        rule=RULE,
        receipt_sha256=ed["receipt_sha256"],
        temporal_decision_id=decision.decision_id,
        temporal_decision=decision.to_dict(),
        temporal_evidence=asdict(proof),
        **details,
    )


def same_card(survey, ed, item):
    h = ed["sha256"]
    e = item["evidence"]
    p = e["page"]
    ctx = e.get("metadata", {}).get("study_evidence", {})
    if not isinstance(ctx, dict) or not (
        h == ctx.get("sha256") == e["sha256"]
        and p == ctx["page"]
        and item["statement_date"]
        and survey.witness(h, p, ctx["quote"])
        and survey.witness(h, p, e["quote"])
    ):
        return
    return e, ctx


def card_cells(reader, p):
    lanes = [group_line_cells(row) for row in reader.word_lines(p)]
    for i, row in enumerate(lanes[:-1]):
        for col in row:
            if not re.fullmatch(r"Product & Annual", col.text, re.I):
                continue
            bottom = [x for x in lanes[i + 1] if same_word_lane(col, x) and x.text.lower() == "production rate"]
            if len(bottom) != 1:
                continue
            body = []
            for cells in lanes[i + 2 : i + 10]:
                matches = [x for x in cells if same_word_lane(bottom[0], x)]
                if len(matches) > 1:
                    break
                if not matches:
                    continue
                block = matches[0]
                if block.bbox[1] - (body or bottom)[-1].bbox[3] > 16:
                    break
                body.append(block)
                if PRODUCT_RATE.search(block.text):
                    yield [col, *bottom, *body]
                    break


def reported_card_rate(survey, ed, item):
    if not (context := same_card(survey, ed, item)):
        return
    e, study = context
    material = item["value"]
    p = e["page"]
    title = CONCENTRATE_OUTPUT.search(e["quote"])
    if not title or title[1].lower() != material.lower():
        return
    mentions = [m for m in NARRATIVE.finditer(e["quote"]) if m["material"].lower() == material.lower()]
    if len(mentions) != 1:
        return
    (m,) = mentions
    with open_table_geometry(z.store.read(ed["sha256"]), "pymupdf") as reader:
        cards = [
            c
            for c in card_cells(reader, p)
            if norm(" ".join(b.text for b in c[2:])).lower().startswith(material.lower())
        ]
    if len(cards) != 1:
        return
    (cells,) = cards
    tokens = PRODUCT_RATE.findall(cells[-1].text)
    if len(tokens) != 1:
        return
    ((raw, unit),) = tokens
    point, low, high = reported_interval(raw)
    scale = exact_unit_exponent(m["unit"][:-2], unit[:-2])
    if point <= 0 or reported_interval(m["raw"])[0].scaleb(scale) != point:
        return
    proof = anchor(
        survey,
        ed,
        p,
        raw + " " + unit,
        e["published_at"],
        rate_lane=[asdict(c) for c in cells],
        study_evidence=study,
        reported_narrative=m[0],
        unit_scale_power=scale,
        precision_interval=[str(low), str(high)],
    )
    ctx = dict(
        role="FORECAST",
        scenario="REPORTED_PROJECT_DESIGN_RATE",
        study=item["scope"],
        period="Annual production rate",
        product_basis=material,
        moisture="NOT_STATED",
        period_heading=" ".join(c.text for c in cells[:2]),
    )
    return entry(
        raw,
        "FORECAST",
        proof,
        statement_date=item["statement_date"],
        scope=item["scope"],
        unit=unit,
        raw_unit=unit,
        basis=material,
        context=ctx,
    )


def public_target(survey, ed, item, pid):
    if not (context := same_card(survey, ed, item)):
        return
    e, study = context
    text = norm(survey.pages(ed["sha256"])[e["page"] - 1])
    for m in START_TARGET.finditer(text):
        sentence = text[text.rfind(". ", 0, m.start()) + 2 : m.end()]
        if "government expects" not in sentence.lower() or not any(
            re.search(r"\b" + re.escape(a.split(" Mineral Sands")[0]) + r" project\b", sentence, re.I)
            for a in index_scope_aliases(z.registry[pid])
        ):
            continue
        return dict(
            project_id=pid,
            column_id=START,
            role="GOVERNMENT_TARGET",
            value=m["token"],
            evidence=anchor(survey, ed, e["page"], sentence, e["published_at"], study_evidence=study),
            note="政府目標，並非發行人投產時程；排除於主表。",
        )


def issuer_day(ed, project, first):
    token = DATE.findall(first)
    if len(token) != 1 or not re.search(r"\b" + re.escape(project.developer.split()[0]) + r"\b", first, re.I):
        return
    return reported_calendar_date(token[0])


def issuer_schedule(survey, ed, pid, pages):
    """Bind all three witnesses within the same issuer, asset, version and throughput scenario."""
    project = z.registry[pid]
    cover = norm(pages[0])
    day = issuer_day(ed, project, cover)
    if not day:
        return
    dated = z.read(z.W / "descriptive/gains.json") if (z.W / "descriptive/gains.json").is_file() else []
    prior = list(z.pr[pid]["cells"]["latest_study"]["entries"]) + [
        x["entry"] for x in dated if x["project_id"] == pid and x["column_id"] == "latest_study"
    ]
    qualified = [
        it
        for it in prior
        if it.get("statement_date")
        and it["statement_date"] <= day
        and survey.witness(it["evidence"]["sha256"], it["evidence"]["page"], it["evidence"]["quote"])
    ]
    if not qualified:
        return
    name = project.name.split(" — ")[0].removesuffix(" Project")
    asset = re.compile(r"\b" + re.escape(name) + r" Project\b", re.I)
    if (
        not asset.search(cover)
        or not project.listing_code
        or not re.search(r"ASX:\s*" + re.escape(project.listing_code) + r"\b", cover, re.I)
    ):
        return
    heads = []
    times = []
    rates = []
    for p, body in enumerate(pages, 1):
        t = norm(body)
        subject = asset.search(t[:100])
        for m in PLAN.finditer(t):
            r = reported_interval(m["rate"])[0]
            times.append((p, r, m))
            if subject and m["qual"] == "by" and "target" in m[0].lower():
                heads.append((p, r, m))
        if not subject or not re.search(r"Operational metrics \(LOM annual avg\.\)", t, re.I):
            continue
        feed = re.search(rf"Mine throughput ({NUMBER}) Mtpa\b", t, re.I)
        outputs = re.findall(rf"rare earth mineral concentrate ({NUMBER}) tpa\b", t, re.I)
        if feed and len(outputs) == 1 and reported_interval(outputs[0])[0] > 0:
            rates.append((p, reported_interval(feed[1])[0], feed[0], outputs[0]))
    if len(heads) != 1 or len(rates) != 1 or len({p for p, r, m in times}) < 2:
        return
    p, r, m = heads[0]
    rp, feed, label, output = rates[0]
    if (
        r != feed
        or {x["token"] for _, v, x in times if v == r} != {m["token"]}
        or any(v != r for _, v, x in times)
    ):
        return
    rate_quote = re.search(rf"rare earth mineral concentrate {re.escape(output)} tpa\b", norm(pages[rp - 1]), re.I)
    proof = anchor(
        survey,
        ed,
        p,
        m[0],
        day,
        document_title=cover,
        scope=asset.search(cover)[0],
        applicability_evidence=qualified[0]["evidence"],
        same_edition_throughput=label,
        annual_production={"page": rp, "quote": rate_quote[0], "period": "LOM annual avg."},
        corroboration=[dict(page=n, quote=x[0]) for n, v, x in times if n != p],
        role="HISTORICAL_ISSUER_TARGET",
    )
    scope = asset.search(cover)[0]
    return entry(
        m["qual"] + " " + m["token"],
        "ENGINEERING_PLAN",
        proof,
        scope=scope,
        statement_date=day,
        context=dict(
            role="ENGINEERING_PLAN",
            study=cover,
            scenario=label,
            period="target first production",
            material_basis=rate_quote[0],
            qualification="Historical issuer target only, subject to financing. No cross-version rate binding.",
        ),
    )


def design_production(survey, ed, pid, p, body, reader):
    """Read process design parameters. Concentrate tonnages are not refined REO or saleable oxide output."""
    project = z.registry[pid]
    cover = norm(survey.pages(ed["sha256"])[0])
    day = issuer_day(ed, project, cover)
    if not day:
        return []
    q = norm(body)
    subject = next((a for a in index_scope_aliases(project) if q.lower().startswith(a.lower() + " ")), None)
    if not subject or not re.search(r"\b(?:definitive feasibility study|DFS) approved\b", q[:115], re.I):
        return []
    qualified = [
        i
        for i in z.pr[pid]["cells"]["latest_study"]["entries"]
        if i["statement_date"] <= day and i.get("context", {}).get("stage") in ("PFS", "BFS", "DFS", "Scoping")
    ]
    if not qualified:
        return []
    study = qualified[0]["evidence"]
    if not survey.witness(study["sha256"], study["page"], study["quote"]):
        return []
    labels = [c for line in reader.word_lines(p) for c in group_line_cells(line)]
    titles = [c for c in labels if c.text.lower() == "dfs parameters and basis of design"]
    if len(titles) != 1:
        return []
    title = titles[0]
    lane = [c for c in labels if same_word_lane(c, title) and c.bbox[1] > title.bbox[1]]
    end = next((k for k, c in enumerate(lane) if c.text.lower() == "mine life"), None)
    if end is None:
        return []
    zone = lane[:end]
    terms = [c.text.lower() for c in zone]
    if not {"production", "rate"}.issubset(terms):
        return []
    feed = [c for c in zone if re.fullmatch(r"~?[\d.]+Mtpa ore", c.text, re.I)]
    if len(feed) != 1:
        return []
    years = [x.text for x in lane if re.fullmatch(r"\d+\+? years", x.text, re.I) and same_word_lane(feed[0], x)]
    if len(years) != 1:
        return []
    proposals = []
    for c in zone:
        m = DESIGN.fullmatch(c.text)
        if not m or not same_word_lane(c, feed[0]):
            continue
        point, lo, hi = reported_interval(m["raw"])
        if point <= 0:
            continue
        proof = anchor(
            survey,
            ed,
            p,
            c.text,
            day,
            geometry=[asdict(x) for x in [title, *zone]],
            cover=cover,
            applicability_evidence=study,
            mine_life=years[0],
            precision_interval=[str(lo), str(hi)],
        )
        product = m["material"]
        ctx = dict(
            role="ENGINEERING_PLAN",
            study=subject + " " + title.text,
            scenario=feed[0].text,
            period="Production rate, " + years[0],
            product_basis=product,
            moisture="NOT_STATED",
            precision_qualifier=m["qual"] or "",
        )
        proposals.append(
            entry(
                (m["qual"] or "") + m["raw"],
                "ENGINEERING_PLAN",
                proof,
                raw_value=m["raw"],
                unit=m["unit"],
                raw_unit=m["unit"],
                basis=product,
                statement_date=day,
                scope=ctx["study"],
                context=ctx,
            )
        )
    return proposals


def issuer_supply(survey, ed, pid, p, body):
    """Keep publisher supply options separate from the historical production-rate card."""
    project = z.registry[pid]
    cover = norm(survey.pages(ed["sha256"])[0])
    day = issuer_day(ed, project, cover)
    if not day:
        return
    t = norm(body)
    with open_table_geometry(z.store.read(ed["sha256"]), "pymupdf") as reader:
        lanes = [group_line_cells(row) for row in reader.word_lines(p)]
    for name in index_scope_aliases(project):
        matches = []
        for n, lane in enumerate(lanes):
            for cell in lane:
                if re.fullmatch(
                    re.escape(name) + r" definitive feasibility study production parameters contemplate supply",
                    cell.text,
                    re.I,
                ):
                    for line in lanes[n + 1 : n + 4]:
                        for other in line:
                            if not same_word_lane(cell, other):
                                continue
                            m = re.fullmatch(
                                rf"of (?P<amount>~?{NUMBER}ktpa) of rare earth concentrate for (?P<term>\d+\+? years)",
                                other.text,
                                re.I,
                            )
                            if m and other.text in t:
                                matches.append((m, other.text, [cell, other]))
                if not re.fullmatch(re.escape(name) + r"\d+", cell.text, re.I):
                    continue
                title = [c for line in lanes[:9] for c in line if c.text == "concentrate supply"]
                term = [c for line in lanes[:9] for c in line if c.text == "Years of supply"]
                if len(title) != 1 or len(term) != 1 or not t.lower().startswith("rare earth concentrate supply"):
                    continue
                values = [c for c in lane if same_word_lane(c, title[0])]
                durations = [c for c in lane if same_word_lane(c, term[0])]
                if len(values) != 1 or len(durations) != 1:
                    continue
                q = values[0].text + " " + durations[0].text
                m = re.fullmatch(rf"(?P<amount>~?{NUMBER}ktpa) (?P<term>\d+)", q)
                if m and t.count(q) == 1:
                    matches.append((m, q, [title[0], term[0], cell, values[0], durations[0]]))
        if len(matches) != 1:
            continue
        m, q, geometry = matches[0]
        term = m["term"] + (" years" if m["term"].isdigit() else "")
        return dict(
            project_id=pid,
            column_id=RATE,
            role="SUPPLY_PLAN",
            value=m["amount"] + " rare earth concentrate · " + term,
            evidence=anchor(
                survey, ed, p, q, day, geometry=[asdict(c) for c in geometry], document_title=cover, subject=name
            ),
            note="發行人簡報中的潛在供應計畫。分版保留供應期，不併入投產時程、工程設計年產或實產。",
        )
