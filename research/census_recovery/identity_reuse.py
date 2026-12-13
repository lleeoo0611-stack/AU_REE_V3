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
