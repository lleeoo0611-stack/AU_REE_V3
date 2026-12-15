"""Reconnect a named project to an issuer's title schedule, retaining the scope of the list."""

import os
import re
import resource
import time
from pathlib import Path
from collections import defaultdict
from descriptive_evidence import (
    FIELD_RULES,
    PROJECTS,
    clean,
    evidence,
    proof_day,
    publication,
    reported_tenement_numbers,
    short_name,
    verified_source_date,
)
from descriptive_run import as_entry, selection
from au_ree_v3.development import publication_calendar_date
from au_ree_v3.resource_table_binding import layout_line_spans, column_spans_overlap
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
import inputs as z

BASE = Path(os.environ["T"])
TARGET = BASE / "identity"
BRIDGE = re.compile(
    r"(?:resource estimate|MRE)(?: \(MRE\))? for (?:the )?([A-Za-z-]+) ([\d,& ]+) "
    r"Prospects? at (?:the )?([A-Z][a-z-]+) (?:Rare Earth Elements \(REE\) )?Project\b",
    re.I,
)
HEADER = re.compile(r"Tenement (?:No\.?|Number|ID)", re.I)


def area_name(project, pages):
    """Match a unique project area when the registry also prepends the issuer's name."""
    name = short_name(project)
    prefix, _, rest = name.partition(" ")
    if len(rest.split()) < 2 or project.developer.split()[0].casefold() != prefix.casefold():
        return None
    if not any(project.developer.lower().removesuffix(" ltd") in clean(b).lower() for b in pages):
        return None
    return rest if sum(rest.lower() in x.name.lower() for x in PROJECTS.values()) == 1 else None


def schedules(i, pages):
    area = area_name(PROJECTS[i], pages)
    if not area:
        return
    for p, body in enumerate(pages, 1):
        header = None
        as_at = next(
            (
                evidence(p, n, s)
                for n, s in enumerate(body.splitlines(), 1)
                if re.fullmatch(r"Tenement schedule at [0-9]{1,2} [A-Za-z]+ [0-9]{4}", clean(s), re.I)
            ),
            None,
        )
        if not as_at:
            continue
        for j, row in enumerate(body.splitlines(), 1):
            spans = layout_line_spans(row, p, j, disjoint=True)
            if len(spans) < 4:
                continue
            if HEADER.fullmatch(spans[0].text) and spans[3].text.lower() == "project area":
                header = spans
                continue
            if not header or not all(column_spans_overlap(header[k], spans[k]) for k in (0, 1, 3)):
                continue
            if spans[3].text.casefold() != area.casefold() or spans[1].text.casefold() != "granted":
                continue
            if not re.fullmatch(r"100\s*%", spans[-1].text) or re.search(r"\brights\b", row, re.I):
                continue
            ids = reported_tenement_numbers(spans[0].text)
            if len(ids) == 1:
                yield (
                    ids,
                    evidence(p, j, row),
                    dict(
                        title_subject=area,
                        as_at=as_at,
                        schedule_header=evidence(p, header[0].line, body.splitlines()[header[0].line - 1]),
                        scope_note="原報專案區授予清單，已排除僅有特定商品權益的列。未判定現況或單一礦體邊界。",
                    ),
                )


def title_declarations(i, pages):
    """Join the issuer's MRE cover and the JORC tenure column through an explicit parent name."""
    if not pages:
        return
    name = PROJECTS[i].name
    target = set(re.findall(r"\b\d+\b", name))
    for link in BRIDGE.finditer(clean(pages[0])):
        if not name.startswith(link[1] + " ") or not target or not target <= set(re.findall(r"\d+", link[2])):
            continue
        parent = link[3]
        decl = re.compile(r"\bThe " + re.escape(parent) + r" Project consists of (\d+) granted\s*$", re.I)
        for p, page in enumerate(pages, 1):
            if not re.search(r"\btenure status\b|\bMineral tenement\b", page, re.I):
                continue
            lines = page.splitlines()
            for j, row in enumerate(lines[:-1], 1):
                found = decl.search(row)
                if not found:
                    continue
                titles = re.search(r"Exploration Licen[sc]es \(([^)]+)\)\.", lines[j], re.I)
                if not titles or abs(found.start() - titles.start()) > 5:
                    continue
                ids = reported_tenement_numbers(titles[1])
                if len(ids) == int(found[1]):
                    yield (
                        ids,
                        evidence(p, j + 1, lines[j]),
                        dict(
                            title_subject=parent,
                            cover_link=evidence(1, "MRE", link[0]),
                            declaration=evidence(p, j, row),
                            scope_note="估算首頁明示的母專案礦權清單，不能分派個別探區或作定位依據。",
                        ),
                    )


def proposals(i, ed, pages):
    h = ed["sha256"]
    clock = proof_day(ed["temporal_decision"])
    for parse in (schedules, title_declarations):
        for ids, anchor, relation in parse(i, pages):
            pieces = [anchor] + [x for x in relation.values() if isinstance(x, dict)]
            if not all(z.survey.witness(h, x["page"], x["quote"]) for x in pieces):
                continue
            value = " · ".join(ids)
            yield dict(
                field="tenements",
                role="PROJECT_TENEMENT_SCHEDULE",
                rule_id=FIELD_RULES["tenements"],
                sha256=h,
                **anchor,
                **clock,
                value=value,
                candidate_value=value,
                clause={"value": value},
                note=relation["scope_note"],
                metadata=relation,
                source_date=verified_source_date(pages),
                receipt=ed["receipt_sha256"],
                url=ed.get("final_url") or ed["url"],
            )


def archived_editions(store):
    """Only replay archived PDF bytes proven by the original dated ASX intake."""
    from zoneinfo import ZoneInfo
    from au_ree_v3.census_public_disclosures import exact_dated_asx_pdf
    from au_ree_v3.contracts.temporal import evaluate_temporal

    for pin in z.read(TARGET / "intakes.json"):
        ed, pub = exact_dated_asx_pdf(store, pin, ZoneInfo("Asia/Taipei"))
        td = evaluate_temporal(
            source_sha256=ed["sha256"],
            observation_role="DOCUMENT",
            cutoff=z.board["cutoff"],
            publication_date=pub.public_on,
            acquired_at=ed["acquired_at"],
            evidence=(pub,),
        )
        if td.status == "ELIGIBLE":
            yield dict(ed, kind="pdf", temporal_decision=td.to_dict(), project_ids=[])


def resource_tenure(pages):
    """A cover identifying a partial licence and a matching statement in the body are both needed."""
    for j, row in enumerate(pages[0].splitlines(), 1):
        direct = re.fullmatch(
            r"([A-Z]+\d+) Mineral Sands? Project, portion of (EL *\d+), (.+)", clean(row), re.I
        )
        if not direct:
            continue
        ids = reported_tenement_numbers(direct[2])
        for p, body in enumerate(pages[1:], 2):
            for line_no, line in enumerate(body.splitlines(), 1):
                if (
                    re.search(r"Mineral Resource has been reported within\b", line, re.I)
                    and reported_tenement_numbers(line) == ids
                ):
                    yield (
                        ids,
                        evidence(1, j, row),
                        dict(
                            title_subject=direct[1] + " · 原報部分範圍",
                            supporting_statement=evidence(p, line_no, line),
                            scope_note="歷史資源聲明只涵蓋此礦權的一部分，未合併申請中權號，不能作現況或中心點。",
                        ),
                    )


def named_appendix(pages):
    """Retain drill-program title IDs only, never hole coordinates or a claim of full project tenure."""
    from au_ree_v3.geography import quoted_title_ids

    for p, body in enumerate(pages, 1):
        lines = body.splitlines()
        if not lines:
            continue
        caption = re.fullmatch(r"Appendix \d+: ([A-Za-z -]+) Drillhole Collars", clean(lines[0]), re.I)
        if not caption:
            continue
        hdr = next(
            (
                (n, row)
                for n, row in enumerate(lines[:8], 1)
                if re.search(r"Hole ID.*Dip.*Tenement\s+DrillCo", row)
            ),
            None,
        )
        if not hdr:
            continue
        support = {}
        last = 0
        continued = []
        for phys, more in enumerate(pages[p - 1 :], p):
            records = more.splitlines()
            top = next(((n, r) for n, r in enumerate(records[:8], 1) if clean(r) == clean(hdr[1])), None)
            if top is None or (phys != p and re.search("Appendix", more, re.I)):
                break
            left = top[1].index("Tenement") - 2
            end = top[1].index("DrillCo")
            continued.append(evidence(phys, *top))
            for j, row in enumerate(records[top[0] :], top[0] + 1):
                hit = re.match(r"^\s*(\d+)\s+[A-Z]+\d+\s+\d", row)
                if not hit:
                    continue
                val = row[left:end].strip()
                ids = quoted_title_ids(val)
                if int(hit[1]) != last + 1 or not re.fullmatch(r"P\s?\d{1,3}/\d+", val) or len(ids) != 1:
                    support = {}
                    break
                last += 1
                support.setdefault(next(iter(ids)).replace(" ", ""), evidence(phys, j, row))
            if not support:
                break
        if support:
            yield (
                sorted(support),
                next(iter(support.values())),
                dict(
                    title_subject=caption[1] + " · 鑽探附表",
                    table_header=evidence(p, hdr[0], hdr[1]),
                    title_witnesses=support,
                    continuations=continued,
                    matched_rows=last,
                    subject=evidence(p, 1, lines[0]),
                    scope_note="僅列歷史鑽探附表直接可見的權號，未推定整體礦權或當前持有人，排除於定位用途。",
                ),
            )


def archival_candidates(ids):
    from au_ree_v3.census_input_diagnosis import CensusSourceSurvey

    store = z.ContentStore(BASE / "cas")
    eds = list(archived_editions(store))
    survey = CensusSourceSurvey(eds, store.root)
    options = defaultdict(list)
    examined = {}
    for ed in eds:
        h = ed["sha256"]
        pages = survey.pages(h)
        examined[h] = len(pages)
        if not pages:
            continue
        cover = clean(pages[0])
        for parse in (resource_tenure, named_appendix):
            for titles, anchor, relation in parse(pages):
                name = relation["title_subject"].split(" · ")[0]
                target = [i for i in ids if re.match(re.escape(name) + r"\b", PROJECTS[i].name, re.I)]
                if len(target) != 1:
                    continue
                i = target[0]
                corp = re.sub(r"\s+(?:NL|Limited|Ltd)$", "", PROJECTS[i].developer, flags=re.I)
                if not (
                    re.search(r"\b" + re.escape(corp) + r"\b", cover, re.I)
                    and re.search(r"\b" + re.escape(name) + r"\b", cover, re.I)
                ):
                    continue
                checks = [
                    *relation.get("continuations", []),
                    anchor,
                    *relation.get("title_witnesses", {}).values(),
                    *[x for x in relation.values() if isinstance(x, dict) and "quote" in x],
                ]
                if not all(survey.witness(h, a["page"], a["quote"]) for a in checks):
                    continue
                value = " · ".join(titles)
                options[i].append(
                    dict(
                        field="tenements",
                        role="PROJECT_TENEMENT_SCHEDULE",
                        rule_id=FIELD_RULES["tenements"],
                        sha256=h,
                        **anchor,
                        **proof_day(ed["temporal_decision"]),
                        value=value,
                        candidate_value=value,
                        clause={"value": value},
                        note=relation["scope_note"],
                        metadata=dict(
                            relation,
                            issuer=corp,
                            display_only=True,
                            mcda_eligible=False,
                            can_supply_g15=False,
                        ),
                        source_date=verified_source_date(pages),
                        receipt=ed["receipt_sha256"],
                        url=ed["url"],
                    )
                )
    z.save(TARGET / "archive_pages.json", examined)
    return options


def latest_archive(rows):
    # These are partial programmes and remain dated original disclosures, not full licence schedules.
    if not rows:
        return None
    recent = max(x["published_at"] for x in rows)
    batch = [r for r in rows if r["published_at"] == recent]
    if len({x["value"] for x in batch}) == 1:
        return min(batch, key=lambda x: x["sha256"])


def filed_schedules(view, cutoff):
    """Bind an entire NT historical schedule from one registered GEMIS report cover."""
    from au_ree_v3.census_display_evidence import filed_report_title_cover
    from au_ree_v3.census_government_requery import STATE_PREFIXES
    from research.census_recovery.statement_review import eligibility

    result = {}
    for sha, versions in sorted(view.editions.items()):
        for doc in sorted(versions, key=lambda r: r["receipt_sha256"]):
            if not doc.get("final_url", "").startswith("https://geoscience.nt.gov.au/gemis/"):
                continue
            for pid in sorted(doc["project_ids"]):
                project = PROJECTS.get(pid)
                if not project or pid in result or STATE_PREFIXES.get(project.state) != "NT":
                    continue
                if not eligibility(doc, pid, sha, cutoff):
                    continue
                links = {}
                for title, _, quote, holder in filed_report_title_cover(view.document(sha), project, doc):
                    links[title] = dict(
                        sha256=sha, receipt_sha256=doc["receipt_sha256"], url=doc["final_url"],
                        page=quote.page, quote=quote.text, locator=quote.locator,
                        holder_quote=holder.text, holder_locator=holder.locator,
                        temporal_decision=doc["temporal_decision"],
                    )
                if links:
                    result[pid] = links
    return result


def quarterly_schedules(view, cutoff, eligible):
    """Keep the quarter's zero-interest rows for audit. Require independent annual confirmation."""
    from au_ree_v3.geography import quarterly_interests
    from research.census_recovery.statement_review import eligibility

    for pid in sorted(eligible):
        project = PROJECTS.get(pid)
        if not project or not project.listing_code:
            continue
        versions = [(h, ed) for h, docs in sorted(view.editions.items()) for ed in docs
                    if eligibility(ed, pid, h, cutoff)]
        groups = {}
        for h, ed in versions:
            pages = view.pages(h)
            if not any(project.developer in clean(text) for text in pages):
                continue
            for n, page in enumerate(pages, 1):
                match = quarterly_interests(page, short_name(project))
                if not match or not view.witness(h, n, match[1]):
                    continue
                interests, quote = match
                groups[tuple(sorted(interests.items()))] = dict(
                    sha256=h, url=ed["final_url"], receipt_sha256=ed["receipt_sha256"],
                    page=n, quote=quote, temporal_decision=ed["temporal_decision"],
                )
        if len(groups) == 1:
            group, evidence = next(iter(groups.items()))
            yield pid, dict(group), evidence, versions


def annual_interests(project, versions, view, interest, owner):
    """Require the same issuer's disclosure of the wholly owned entity and all positive grants."""
    for h, ed in versions:
        pages = view.pages(h)
        if not pages or project.developer not in clean(pages[0]) or "ANNUAL REPORT" not in clean(pages[0]):
            continue
        holder = next(((n, clean(line)) for n, page in enumerate(pages, 1)
                       if "CONSOLIDATED ENTITY DISCLOSURE STATEMENT" in clean(page)
                       for line in page.splitlines()
                       if clean(line).casefold() == (owner + " Body corporate Australia 100.00% Australia").casefold()), None)
        if not holder:
            continue
        for n, page in enumerate(pages, 1):
            matches = re.findall(r"^(EL\d+) (\d+)% Granted$", "\n".join(map(clean, page.splitlines())), re.M)
            if len(matches) == len(interest) and {t: int(v) for t, v in matches} == interest:
                return dict(sha256=h, url=ed["final_url"], receipt_sha256=ed["receipt_sha256"],
                            temporal_decision=ed["temporal_decision"], holder=holder, page=n,
                            grants=[t + " " + amount + "% Granted" for t, amount in matches])


def current_point(schedule, current, view, store, freeze_sha):
    from geo_project import representative

    pid, amounts, quote, versions = schedule
    positive = {k: v for k, v in amounts.items() if v}
    matched = []
    for title, pct in positive.items():
        choices = [r for r in current[title] if r["attributes"]["interest_pct"] == str(pct)]
        if len(choices) != 1 or len({r["geometry_sha256"] for r in current[title]}) != 1:
            return
        matched.append(choices[0])
    names = {r["attributes"]["holder"] for r in matched}
    if len(names) != 1:
        return
    proof = annual_interests(PROJECTS[pid], versions, view, positive, next(iter(names)))
    if not proof or proof["sha256"] == quote["sha256"]:
        return
    group = dict(titles=sorted(positive), linked=dict.fromkeys(positive, quote))
    gain = representative(pid, group, matched, store, issuer_view=view)
    item = gain["entry"]
    item["evidence"]["metadata"].update(subject_project=pid, nt_register=freeze_sha,
        role=item["geometry_role"], annual_confirmation=proof, reported_interest_pct=amounts)
    item["scope"] = "季度表列非零權益 · " + item["scope"]
    gain["note"] = item["scope"] + "。" + gain["note"]
    return gain


def territory_points(freeze_sha, view, cutoff, store):
    """Join only historical NT grants. Current holdings continue through geo_register.features."""
    from datetime import date
    import json
    from types import SimpleNamespace
    from geo_project import representative
    from geo_register import edition, nt_groups, settings
    from au_ree_v3.contracts import canonical_json

    freeze = dict(json.loads(view.cas.read(freeze_sha)), sha256=freeze_sha)
    event, = [r for r in freeze["requests"] if r["key"] == "NT"]
    policy = SimpleNamespace(timezone=settings.timezone, research_cutoff=date.fromisoformat(cutoff))
    payload, day, record = edition(event, freeze, view.cas, settings=policy)
    eligible = json.loads(view.cas.read(event["receipt_sha256"]))["project_ids"]
    groups = filed_schedules(view, cutoff)
    schedules = list(quarterly_schedules(view, cutoff, eligible))
    active = {t for _, amounts, _, _ in schedules for t, pct in amounts.items() if pct}
    titles = {t for group in groups.values() for t in group}
    active -= titles
    current = defaultdict(list)
    index = {}
    for t, loc, crs, geometry, attrs in nt_groups(payload, titles | active, day, historical=True, active_titles=active):
        row = dict(licence=t, locator=loc, crs=crs, attributes=attrs, edition=record,
                   geometry_sha256=store.put(canonical_json(geometry).encode()))
        if t in active:
            current[t].append(row)
        else:
            index[t] = row
    result = {}
    for schedule in schedules:
        if point := current_point(schedule, current, view, store, freeze_sha):
            result[schedule[0]] = point
    for pid, links in groups.items():
        if pid not in eligible or not links.keys() <= index.keys():
            continue
        rows = [index[t] for t in sorted(links)]
        attrs = [r["attributes"] for r in rows]
        if any(a["holder"].casefold() != PROJECTS[pid].developer.casefold() for a in attrs):
            continue
        start, end = max(a["grant"] for a in attrs), min(a["ceased"] for a in attrs)
        if start >= end:
            continue
        gain = representative(pid, dict(titles=sorted(links), linked=links), rows, store, issuer_view=view)
        item = gain["entry"]
        item["scope"] = "歷史礦權 " + start + " 至 " + end + " · " + item["scope"]
        item["evidence"]["metadata"].update(
            historical_interval=[start, end], subject_project=pid, role="HISTORICAL_TENEMENT_CENTROID",
            nt_history=freeze_sha,
        )
        gain["note"] = item["scope"] + "。" + gain["note"]
        result[pid] = gain
    return result


def recover_identity(projects, view, archive, output_cas, *, audit=None):
    """Recheck missing coordinates against the board's frozen WA and NT registers.

    Read the issuer PDFs from the input archive. Write only to the new replay
    store, including both official response sets needed by verify_point.
    """
    import json
    from archive_wa import historical_index, historical_point

    history = {
        meta["history"]
        for project in projects.values()
        for entry in project["cells"]["coordinates"]["entries"]
        if (meta := entry["evidence"].get("metadata", {})).get("history")
    }
    if len(history) != 1:
        raise ValueError("historical coordinates require one pinned government edition")
    sha, = history
    raw = view.cas.read(sha)
    if raw != (archive / "history.json").read_bytes():
        raise ValueError("government history differs from frozen candidate")
    state = z.read(archive / "current.json")
    cutoff = json.loads(view.cas.read(state["inputs"]))["cutoff"]
    bundle = json.loads(raw)
    output_cas.put(raw)
    for row in [*bundle["earlier"], *bundle["polygons"]]:
        output_cas.put(view.cas.read(row["sha256"]))
    index = historical_index(bundle, output_cas, cutoff)
    nt_freezes = {
        v["acquisition_freeze_sha256"]
        for project in projects.values()
        for entry in project["cells"]["coordinates"]["entries"]
        for v in entry["evidence"].get("metadata", {}).get("editions", {}).values()
        if v.get("source_url", "").endswith("/NT_MineralTitles_kml.zip")
    }
    territory = territory_points(next(iter(nt_freezes)), view, cutoff, output_cas) if len(nt_freezes) == 1 else {}
    gains = []
    for pid, project in sorted(projects.items()):
        if project["cells"]["coordinates"]["status"] in {"PRESENT", "NOT_APPLICABLE"}:
            continue
        if pid in territory:
            gain = territory[pid]
            meta = gain["entry"]["evidence"]["metadata"]
            if audit is not None:
                audit[pid] = dict(history=meta.get("nt_history") or meta["nt_register"],
                                  titles=meta["tenements"], status=meta["role"])
            gains.append(gain)
            continue
        group = bundle["assignments"].get(pid)
        if group is None:
            continue
        gain, status = historical_point(pid, group, index, view, cutoff, output_cas=output_cas)
        if audit is not None:
            audit[pid] = dict(history=sha, titles=group["titles"], status=status)
        if gain:
            gain["entry"]["evidence"]["metadata"]["history"] = sha
            gains.append(gain)
    return gains


def main():
    start = time.monotonic()
    old = z.read("docs/research/census_evidence_r343.json.gz")
    remaining = [
        r for r in old["dispositions"] if r["outcome"] == "BLOCKED" and r["column_id"] == "tenements"
    ]
    ids = {x["project_id"] for x in remaining}
    hits, scanned = defaultdict(list), defaultdict(dict)
    gains, findings = [], []
    with using_pdf_parse_cache(BASE / "views") as cache:
        for h, i, ed in publication(z.editions):
            if i not in ids:
                continue
            pages = z.survey.pages(h)
            scanned[i][h] = dict(
                pages=len(pages),
                title_pages=[
                    n
                    for n, b in enumerate(pages, 1)
                    if any(reported_tenement_numbers(s) for s in b.splitlines())
                ],
            )
            hits[i].extend(proposals(i, ed, pages))
    with using_pdf_parse_cache(BASE / "oxide/views") as archived_cache:
        archive = archival_candidates(ids)
    for r in remaining:
        i = r["project_id"]
        k = dict(project_id=i, column_id="tenements")
        item, conflict = selection(i, "tenements", hits[i])
        reason = "缺直接專案區、核准權益及礦權號同列證據，或缺首頁至母專案授予清單的銜接。"
        if not hits[i]:
            item = latest_archive(archive[i])
        if item:
            v = as_entry(i, "tenements", item)
            scope = item["metadata"]["title_subject"]
            day = (item.get("source_date") or {}).get("day", item["published_at"])
            if stamp := item["metadata"].get("as_at"):
                stated = publication_calendar_date(" ".join(stamp["quote"].split()[-3:]))
                if not stated or not day or stated > day:
                    raise ValueError("invalid schedule date")
                day = stated
            v["statement_date"] = day
            v["context"] = dict(reported_area=scope, schedule_date=day)
            v["scope"] = scope
            reason = item["note"]
            gains.append(dict(**k, entry=v, method="descriptive", note=reason))
        findings.append(
            dict(
                **k,
                reason=reason,
                evidence=dict(
                    registered=scanned[i], candidates=hits[i], archive=archive[i], conflict=conflict
                ),
            )
        )
    z.save(TARGET / "gains.json", gains)
    z.save(TARGET / "findings.json", findings)
    z.save(
        TARGET / "metrics.json",
        dict(
            seconds=time.monotonic() - start,
            archive=archived_cache.statistics(),
            cache_hits=cache.hits,
            cache_misses=cache.misses,
            rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )
    print([(PROJECTS[r["project_id"]].name, r["entry"]["value"]) for r in gains])


if __name__ == "__main__":
    main()
