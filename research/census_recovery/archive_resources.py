"""Read separate ore statements from archived reports, excluding adjacent reserve panels."""

from collections import defaultdict
from datetime import datetime
from pathlib import Path
import json
import os
import re
import resource
import time

from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.development import publication_calendar_date
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.sources import ContentStore
from archive_inventory import verified_documents, predecessor, estimate_fields, fresh_editions
from mass_measurements import compute
from mass_panels import LABEL, box, class_rows, coordinates, line, rails, unique_match, x
from mass_sources import norm, proof, selected
from mass_yield import render
import inputs as z

ROOT = Path(os.environ["U"])
OUT = ROOT / "resources"
LIMIT = re.compile(r"Mineral Resources as at ([A-Za-z]+ \d{4}); (\d+(?:\.\d+)?% [A-Za-z ]+) cut-off:")
INITIAL = re.compile(r"initial Indicated Resource of ([\d.]+)Mt @ ([\d.]+)% TREO\b", re.I)
TOTAL = re.compile(r"Resource (?:at [A-Za-z -]+ )?of ([\d.]+)Mt @ ([\d.]+)% TREO\b")
CITATION = re.compile(r"\(ASX (\d+ [A-Za-z]+ \d{4})\)")


def split_resource(doc, sha, page):
    """Ignore every token from the Reserve heading onward on the right."""
    rows = coordinates(sha, page)
    top = unique_match(
        i
        for i, row in enumerate(rows)
        if line(row).startswith("Resource Tonnes ") and " Reserve Tonnes " in line(row)
    )
    if top is None or top < 3 or len(rows) <= top + 6:
        return
    divider = unique_match(w for w in rows[top] if w.text == "Reserve")
    if not divider:
        return
    edge = divider.bbox[0]
    bands = [tuple(w for w in row if w.bbox[2] < edge) for row in rows]
    caption = norm(" ".join(line(t) for t in bands[top - 3 : top - 1]))
    limit = LIMIT.fullmatch(caption)
    if not limit or not re.match(r"^Resource Tonnes .+ \+ Y2O3$", line(bands[top])):
        return
    if line(bands[top - 1]) != "TREO" or not line(bands[top + 1]).startswith("Category (Mt) "):
        return
    head = rails(bands, top)
    unit = bands[top + 1][-1]
    analyte = [*bands[top - 1], *bands[top][-2:]]
    if not head or unit.text != "(ppm)" or any(abs(x(w) - x(unit)) > 12 for w in analyte):
        return
    head["assay"] = unit, analyte
    data = list(class_rows(bands, head, doc, page))
    if [r["role"] for r in data] != list(LABEL.values()):
        return
    for r in data:
        for role in ("ore", "grade"):
            token = r[role]
            token["input_id"] = digest([sha, page, r["role"], role, token["text"], str(token["bbox"])])
    contained = bands[data[-1]["band"] + 1]
    if not line(contained).startswith("Contained (kt) ") or abs(x(contained[-1]) - x(unit)) > 9:
        return
    table = dict(
        rows=data,
        headings=[line(band) for band in bands[top - 1 : top + 2]],
        reserve_boundary=box(divider),
        ore=dict(heading=box(head["tonnage"]), unit="Mt", unit_witness=box(head["mass"])),
        assay=dict(
            chemical_label=line(analyte), header=list(map(box, analyte)), unit="ppm", unit_witness=box(unit)
        ),
        notes=[],
        notes_for_grade=[],
        partition=None,
        total_contained_kt=dict(value=box(contained[-1])),
    )
    return table, limit


def context(edition, page, month, clock, title, limit, pid):
    sha = edition["sha256"]
    sid = digest([pid, sha, page, month, title, limit[0]])
    anchors = {
        f: dict(sha256=sha, page=page, value=v, quote=q, native_quote=True, statement_id=sid)
        for f, v, q in [
            ("mre_scope", title, title),
            ("mre_date", month, limit[1]),
            ("mre_cutoff", limit[2], limit[2]),
        ]
    }
    if not all(z.survey.witness(sha, page, a["quote"]) for a in anchors.values()):
        return
    return dict(
        **proof(edition),
        publication=clock,
        scope_and_version=anchors,
        selected_scope=f"{title} • {limit[0]}",
    )


def compiled(edition, page, text, clock, pending):
    sha = edition["sha256"]
    header = [i.strip() for i in text.splitlines()[:5]]
    for pid, missing in pending.items():
        if "mi_ore_mt" not in missing:
            continue
        project = z.registry[pid]
        title = project.name
        issuer = re.sub(r" (?:Pty )?Ltd$", "", project.developer)
        if not any(t.split("  ")[0] == title for t in header) or not any(
            issuer + " Ltd" in t for t in header
        ):
            continue
        if title + " Project" not in text or not (
            found := split_resource(z.survey.document(sha), sha, page)
        ):
            continue
        panel, limit = found
        month = datetime.strptime(limit[1], "%B %Y").strftime("%Y-%m")
        ctx = context(edition, page, month, clock, title, limit, pid)
        if not ctx or month > clock["publication_sort_day"][:7]:
            continue
        prior = selected(pid)
        if "mi_ore_mt" in prior or "inf_ore_mt" not in prior or "mre_date" not in prior:
            continue
        old = prior["inf_ore_mt"]["evidence"]
        try:
            previous = datetime.strptime(prior["mre_date"]["value"], "%b-%y").strftime("%Y-%m")
        except ValueError:
            continue
        if previous >= month:
            continue
        old_doc = z.survey.cache.pdf(z.store.read(old["sha256"]), old["sha256"])
        text_rows = old_doc.pages[old["page"] - 1].splitlines()
        boundary = next(
            (n for n, t in enumerate(text_rows) if re.match(r"^\s*Ore Reserves", t)), len(text_rows)
        )
        text_rows = text_rows[:boundary]
        earlier = [
            norm(t)
            for t in text_rows
            if re.match(
                r"^\s*(?:Mineral Resources as at|Measured +\d|Indicated +\d|Inferred +\d|Total +\d)", t
            )
        ]
        if (
            len(earlier) != 5
            or earlier[3] not in norm(old["quote"])
            or prior["mre_date"]["value"] not in earlier[0]
        ):
            continue
        panel["separate_prior_statement"] = dict(
            sha256=old["sha256"],
            page=old["page"],
            url=old["url"],
            quote=earlier,
            estimate_month=previous,
            used_as_operand=False,
        )
        values = compute(pid, panel)
        for field in sorted(missing.intersection(values)):
            item = render(pid, ctx, panel, field, values[field])
            note = f"{month} 獨立版次，{limit[2]}。" + item["note"]
            if not panel["treo_check"]["overlap"]:
                note += " 分類 TREO＋Y₂O₃ 含量與原報合計不相容，僅採一致的礦石噸位。"
            yield finish(item, note, month)


def finish(item, note, month):
    data = item["entry"]
    data["badges"] = sorted(set(data["badges"] + ["MULTI_STATEMENT"]))
    data["context"] = dict(historical_estimate_month=month, product_label=note)
    data["evidence"]["metadata"].update(
        source_role="SEPARATE_EDITION", usable_as_parent_operand=False, mcda_eligible=False
    )
    return dict(item, method="mass", note=note)


def calendar_day(token):
    try:
        return datetime.strptime(token, "%d %b %Y").date().isoformat()
    except ValueError:
        return publication_calendar_date(token)


def report_grade(pid, ed, pages, clock):
    """Bind a two-category release by a dated citation, same total and repeated initial Indicated row."""
    project = z.registry[pid]
    area, _, subject = project.name.partition(" — ")
    area = area.removesuffix(" Project")
    subject = subject.removesuffix(" resource scope")
    if not area or not subject or "mi_treo_grade" in selected(pid):
        return
    texts = [norm(t) for t in pages]
    references = []
    for page, body in enumerate(texts, 1):
        if project.developer.casefold() not in body.casefold():
            continue
        pattern = (
            r"On (\d+ [A-Za-z]+ \d{4}), the Company announced [^.]+Resource tonnage at "
            + re.escape(subject + " - " + area)
            + r"\."
        )
        for m in re.finditer(pattern, body):
            references.append((publication_calendar_date(m[1]), dict(page=page, quote=m[0])))
    days = {day for day, _ in references if day}
    if len(days) != 1:
        return
    day = days.pop()
    prior = selected(pid).get("mre_date", {}).get("value", "").lstrip("≤ ")
    if not day < prior or day > clock["publication_sort_day"]:
        return
    hits = []
    for page, body in enumerate(texts, 1):
        if not (stmt := unique_match(INITIAL.finditer(body))):
            continue
        previous = body[max(0, stmt.start() - 500) : stmt.start()]
        if subject not in previous or not (amount := unique_match(TOTAL.finditer(previous))):
            continue
        hits.append((page, amount.groups(), stmt.groups(), previous, stmt[0]))
    if len(hits) < 2 or len({(t[1], t[2]) for t in hits}) != 1:
        return
    if not any(any(calendar_day(m[1]) == day for m in CITATION.finditer(t[3])) for t in hits):
        return
    claim = unique_match(
        t for t in hits if "Inferred + Indicated Resource of" in t[3] and area in texts[t[0] - 1]
    )
    if not claim:
        return
    page, total, value, detail, quote = claim
    if (
        reported_interval(value[0])[2] >= reported_interval(total[0])[1]
        or not 0 < reported_interval(value[1])[0] <= 100
    ):
        return
    ev = dict(**proof(ed), page=page, quote=quote, locator=f"PDF page {page}, {quote}")
    ev.update(clock)
    ev["metadata"] = dict(
        rule="R-SRC-RESTATEMENT",
        display_only=True,
        resource_announcement_day=day,
        dated_citations=[r for _, r in references],
        reported_cutoff=None,
        statement_class="Inferred + Indicated",
        restatement=[dict(page=p, quote=context + q) for p, _, _, context, q in hits],
        indicated_mt=value[0],
        total_mt=total[0],
        overall_grade_pct=total[1],
    )
    basis = f"{area} • {subject} • {day} 公告，僅 Indicated"
    ref = entry(
        value[1],
        "AS_REPORTED_RESOURCE",
        ev,
        raw_unit="%",
        unit="%",
        material="WHOLE_ORE",
        basis="TREO",
        scope=basis,
        statement_id=digest([pid, basis, ed["sha256"], page]),
        date_basis="ANNOUNCEMENT_REFERENCED",
        category="INDICATED_ONLY",
        native_precision=list(map(str, reported_interval(value[1])[1:])),
    )
    note = f"{day} 公告的舊版估算，原報分類僅 Inferred 和 Indicated。此為 {value[0]} Mt 的 Indicated 品位，未列截值，禁止與後版噸位混算。"
    return finish(dict(project_id=pid, column_id="mi_treo_grade", entry=ref), note, day[:7])


def run():
    start = time.monotonic()
    base = z.read("docs/research/census_candidate_r344.json.gz")
    z.pr = {p["project_id"]: p for p in base["projects"]}
    pending = {
        pid: {
            f
            for f, c in p["cells"].items()
            if f.startswith(("mi_", "mre_", "inf_")) and c["status"] not in ("PRESENT", "NOT_APPLICABLE")
        }
        for pid, p in z.pr.items()
    }
    docs = verified_documents()
    z.store = ContentStore(ROOT / "cas")
    z.survey = CensusSourceSurvey(docs.values(), z.store.root)
    batches = defaultdict(list)
    seen = {}
    with using_pdf_parse_cache(ROOT / "views") as cache:
        for h, e in sorted(docs.items()):
            clock = publication_bound(TemporalDecision(**e["temporal_decision"]), base["cutoff"])
            if not clock or clock["temporal_check"]["source_sha256"] != h:
                continue
            pages = z.survey.pages(h)
            seen[h] = len(pages)
            for j, t in enumerate(pages, 1):
                if "Mineral Resources as at" in t and "Ore Reserves as at" in t:
                    for gain in compiled(e, j, t, clock, pending):
                        batches[gain["project_id"], gain["column_id"]].append(gain)
            if not any("initial indicated resource" in t.lower() for t in pages):
                continue
            for pid in e["project_ids"]:
                if "mi_treo_grade" in pending.get(pid, set()) and (v := report_grade(pid, e, pages, clock)):
                    batches[pid, v["column_id"]].append(v)
        metrics = cache.statistics()
    gains = [t[0] for t in batches.values() if len(t) == 1]
    findings = [
        dict(
            project_id=t["project_id"],
            column_id=t["column_id"],
            reason=t["note"],
            evidence=t["entry"]["evidence"],
        )
        for t in gains
    ]
    for item in gains:
        panel = item["entry"]["evidence"]["metadata"].get("panel")
        if not panel or panel["treo_check"]["overlap"]:
            continue
        pid = item["project_id"]
        for field in sorted(pending[pid].intersection({"mi_treo_grade", "mi_treo_kt"})):
            findings.append(
                dict(
                    project_id=pid,
                    column_id=field,
                    reason="新版的分級噸位吻合，分級含量之和與原報全案含量的精度區間不重疊，不能採計。",
                    evidence=item["entry"]["evidence"],
                )
            )
    metrics.update(
        pdf=len(seen),
        pages=sum(seen.values()),
        fields=len(findings),
        gains=len(gains),
        seconds=time.monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    for name, items in [("gains", gains), ("findings", findings), ("metrics", metrics)]:
        z.save(OUT / f"{name}.json", items)
    print(metrics)


def refresh_reports(folder, project_ids):
    """Follow issuer media listings through the shared public-intake path, reusing recorded attempts."""
    from urllib.parse import urlsplit
    import public_intake as pi

    folder.mkdir(exist_ok=True)
    routes = pi.read(folder / "routes.json", {})
    additions = pi.read(folder / "editions.json", [])
    restricted = pi.read(folder.parent / "sources/restrictions.json", {}) | pi.read(
        folder / "restrictions.json", {}
    )
    queue = {}
    cas = z.ContentStore(folder.parent / "cas")
    options = (
        z.board["cutoff"],
        cas,
        queue,
        additions,
        routes,
        restricted,
        lambda k, v: z.save(folder / (k + ".json"), v),
        lambda h: z.store.path(h).exists() or None,
        165,
        "editions",
    )
    for pid in sorted(project_ids):
        for root in pi.values(z.pr, pid, "issuer_website"):
            if urlsplit(root).hostname in restricted:
                continue
            for term in (z.registry[pid].name.split()[0], "MRE", "REE"):
                pi.add(
                    z.pr,
                    queue,
                    routes,
                    root.rstrip("/") + "/wp-json/wp/v2/media?search=" + term + "&per_page=100",
                    [pid],
                    "issuer",
                    title=term,
                )
    pi.acquire(options, "issuer_report_listing")
    known = {r["url"] for r in z.editions + list(verified_documents().values())}
    for ref in routes.values():
        if ref["role"] != "issuer" or not ref.get("sha256"):
            continue
        raw = cas.read(ref["sha256"])
        if not raw.lstrip().startswith(b"["):
            continue
        for record in json.loads(raw):
            url = record.get("source_url", "")
            if (
                url in known
                or not url.endswith(".pdf")
                or re.search(
                    "Land-Access|Getting-it|Benefits|community_engagement|Greenhouse|Meeting|BDAR|MNES",
                    url,
                    re.I,
                )
            ):
                continue
            pi.add(
                z.pr,
                queue,
                routes,
                url,
                ref["projects"],
                "pdf",
                parent_sha=ref["sha256"],
                title=record["title"]["rendered"],
            )
    pi.acquire(options, "issued_reports", 80)


def recompute_scope(pid, current, fields):
    """Replay only the matching class operands, retaining a separate balance for the newer split table."""
    from mass_panels import panel
    from mass_review import notes
    from mass_hm import hm

    loaded = unique_match(panel(pid))
    if loaded:
        loaded["notes_for_grade"] = notes(pid, loaded)
        results = compute(pid, loaded)
    else:
        loaded, results = hm(pid) or ({}, {})
    prior = selected(pid).get("mi_ore_mt", {}).get("evidence", {})
    if prior.get("metadata", {}).get("source_role") != "SEPARATE_EDITION":
        return loaded, results
    h = prior["sha256"]
    page = prior["page"]
    data, limit = split_resource(z.survey.document(h), h, page)
    if limit[0] not in selected(pid)["mi_ore_mt"]["scope"]:
        raise ValueError("Unbound alternate resource caption")
    values = compute(pid, data)
    current["separate_statement"] = dict(
        sha256=h,
        page=page,
        caption=limit[0],
        rows=data["rows"],
        ore=data["ore_check"],
        assay=data["treo_check"],
        derived=sorted(fields.intersection(values)),
    )
    return loaded, results


def review_reports(refresh):
    """Screen all outstanding ore, grade and mass keys against project, class and material."""
    from mass_sources import review_document, sources
    from mass_review import context as read_context
    from mass_yield import deficit

    started = time.monotonic()
    work = Path(os.environ["V"])
    output = work / "resources"
    baseline = predecessor(work)
    z.pr = {p["project_id"]: p for p in baseline["projects"]}
    pending = defaultdict(set)
    for i, f in estimate_fields(("mi_", "inf_")):
        pending[i].add(f)
    if refresh:
        refresh_reports(output, pending)
    reports = z.read(output / "editions.json")
    z.editions = z.editions + list(verified_documents().values()) + fresh_editions(work)
    z.store = ContentStore(work / "cas")
    z.survey = CensusSourceSurvey(z.editions, z.store.root)
    seen, findings, gains = {}, [], []
    covers = z.read(Path(os.environ["T"]) / "archived.json")
    with using_pdf_parse_cache(work / "views") as cache:
        for pid, fields in sorted(pending.items()):
            records = []
            registered = sources(pid)
            leads = {h: e for h, e in covers.items() if pid in e["cover_hits"] and h not in registered}
            for h, ed in sorted((registered | leads).items()):
                pages = z.survey.pages(h)
                seen[h] = len(pages)
                records.append(
                    dict(
                        **proof(ed),
                        unbound_lead_only=h in leads,
                        **{k: v for k, v in review_document(pid, h, pages).items() if k != "sha256"},
                    )
                )
            ctx = read_context(pid, records)
            table, values = recompute_scope(pid, ctx, fields)
            evidence = {
                k: ctx[k]
                for k in (
                    "sha256",
                    "page",
                    "url",
                    "quote",
                    "temporal_decision_id",
                    "physical_page_review",
                    "survey",
                    "referred_witnesses",
                    "method",
                )
            }
            evidence["calculation"] = {
                k: table[k] for k in ("failed", "cross_checks", "ore_check", "treo_check") if k in table
            }
            evidence["separate_statement"] = ctx.get("separate_statement")
            for field in sorted(fields):
                ore = table.get("ore_check", {})
                rounding = ore.get("rounding_note") and ore["insignificant_integer_zeros"]["overlap"]
                reason, action = deficit(ctx, {} if rounding and not table.get("assay") else table, field)
                if (other := ctx.get("separate_statement")) and not other["assay"]["overlap"]:
                    reason += " 另版分類含量加總與同表 Total 也不相容。"
                    action = "取得舊版原報精度說明或新版發行人更正的分類品位及含量。"
                elif field in values:
                    item = render(pid, ctx, table, field, values[field])
                    gains.append(dict(item, method="mass"))
                    reason, action = item["note"], ""
                findings.append(
                    dict(
                        project_id=pid,
                        column_id=field,
                        reason=reason,
                        evidence=dict(evidence, next_action=action),
                    )
                )
        metrics = cache.statistics()
    metrics.update(
        pdf=len(seen),
        pages=sum(seen.values()),
        fields=len(findings),
        gains=len(gains),
        issuer_pdf=len({r["sha256"] for r in reports}),
        seconds=time.monotonic() - started,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    for name, items in [("gains", gains), ("findings", findings), ("metrics", metrics)]:
        z.save(output / f"{name}.json", items)
    print(metrics)


def recheck(refresh=False):
    """Limit the existing mass reader's shared inputs to this review, even if a file fails."""
    state = z.pr, z.store, z.survey, z.editions
    try:
        review_reports(refresh)
    finally:
        z.pr, z.store, z.survey, z.editions = state


if __name__ == "__main__":
    recheck() if "V" in os.environ else run()
