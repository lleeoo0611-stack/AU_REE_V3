"""Recheck unassigned study leads and read version-specific production schedules.

Retain the printed precision of an older forecast. A schedule never supplies
an actual event or joins to a projected annual quantity from a different study.
"""

from collections import defaultdict
from pathlib import Path
import os
import re
import resource
import time
from urllib.parse import urlsplit

from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_display_standard import entry
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.development import reported_calendar_date
from au_ree_v3.table_geometry import group_line_cells, open_table_geometry
from archive_inventory import U, verified_documents, fresh_editions, predecessor, verify_intake
from descriptive_evidence import names, proof_day, DATES
from forecast_evidence import norm, RULE
from forecast_scan import z, START, FIELDS
from forecast_run import select, SCOPING
from production_reuse import witness
from study_reuse import sentence_records, add
from descriptive_run import selection

ROOT = Path(os.getenv("V", U))
OUT = ROOT / "plans"
STUDY = "latest_study"
START_SIG = re.compile(
    r"\b(?:first (?:\w+ )?production|commenc\w+ production|production (?:commenc\w+|scheduled|targeted|starts?))\b",
    re.I,
)
CARD = re.compile(
    r"\bCommissioning is underway, with first production forecast for ((?:March|June|September|December) Quarter (20\d\d))\.",
    re.I,
)
EXPERT = re.compile(
    r"\bfirst production of ([\w ]+) is expected to commence in the ((?:first|second|third|fourth) quarter of (20\d\d))\.",
    re.I,
)
YEAR = re.compile(r"\bAnnual Report (20\d\d)$", re.I)
STAGED = re.compile(r"first (concentrate) production in (Q[1-4] CY(20\d\d))\b", re.I)
RULE_ID = (
    "archive-printed-production-expectations-v1"
    if ROOT == U
    else "archive-printed-production-expectations-v2"
)


def verify(reader, h, n, q):
    t = norm(reader.pages(h)[n - 1])
    if not q or t.count(q) != 1 or not reader.witness(h, n, q):
        raise ValueError("Nonunique schedule witness")
    k = t.index(q)
    return dict(page=n, quote=q, locator=f"PDF page {n}, folded characters {k + 1}–{k + len(q)}")


def asx(project):
    return re.compile(r"\bASX\s*:\s*" + re.escape(project.listing_code) + r"\b", re.I)


def prospectus(project, asset, ed, text, page, head, study):
    """Single Australian Government card. Distinguish forecast from government targets."""
    match = CARD.search(text)
    if not match or not urlsplit(ed["url"]).hostname.endswith(".gov.au"):
        return
    cover = re.fullmatch(r"Australian Critical Minerals Prospectus (20\d\d)", head, re.I)
    if not cover or cover[1] < study["statement_date"][:4] or match[2] < cover[1]:
        return
    ticker = re.search(r"ASX-listed \(" + re.escape(project.listing_code) + r"\)", text[:145], re.I)
    if not ticker or not asset.search(text[:100]) or not asset.search(text[100:320]):
        return
    if (
        not text.endswith(head)
        or text.count("Project Status") != 1
        or "Product & Annual Production Rate" not in text
    ):
        return
    company = project.developer.split()[0]
    if (
        company.lower() not in text[:100].lower()
        or company.lower() not in study["evidence"]["quote"].lower()
    ):
        return
    if not re.search(r"\bwill produce\b.{1,110}\bconcentrate\b", text, re.I):
        return
    return (
        cover[1],
        match[1],
        match[0],
        "Printed project forecast in government prospectus",
        [
            (1, head),
            (page, text[: ticker.end()]),
            (page, text[text.index("Product & Annual Production Rate") :]),
        ],
    )


def expectation(project, asset, ed, text, page, head, study, pages):
    """Check issuer identity and require the project to be the grammatical subject twice."""
    m = EXPERT.search(text)
    if not m or not asx(project).search(head) or "Independent Expert" not in head:
        return
    day = ed["temporal_decision"]["publication_date"]
    if not day or day < study["statement_date"] or m[3] < day[:4]:
        return
    explicit = re.search(
        asset.pattern + r" " + re.escape(m[1]) + r" project is now at a stage where $",
        text[: m.start()],
        re.I,
    )
    if not explicit or project.developer.split()[0].lower() not in head[:350].lower():
        return
    repeated = re.compile(
        asset.pattern
        + r" "
        + re.escape(m[1])
        + r" project which is currently under development and is expected to commence production by the "
        + re.escape(m[2])
        + r"\.",
        re.I,
    )
    examples = [(n, a[0]) for n, line in enumerate(pages, 1) if n != page and (a := repeated.search(line))]
    if not examples:
        return
    return (
        day,
        m[2],
        text[explicit.start() : m.end()],
        "Historical project expectation in issuer-filed expert report",
        [(1, head[: asx(project).search(head).end()]), *examples],
    )


def phase(project, asset, ed, text, page, head, study, pages):
    """Require the annual report's own phase, completed study basis and repeated quarter."""
    year = YEAR.search(head)
    m = STAGED.search(text)
    if not m or not year or year[1] > m[3] or not asset.search(text[:310]):
        return
    review = re.search(
        r"completed a comprehensive review into the project delivery model and capital cost, confirming the .{1,70}?Project remains",
        text,
        re.I,
    )
    if not review or not asset.search(review[0]) or "Stage 1 Key project metrics" not in text:
        return
    title = re.compile(r"First production " + re.escape(m[2].replace("CY", "")) + r"\b")
    repeat = [
        (n, line, title.search(line))
        for n, line in enumerate(pages, 1)
        if n != page and title.search(line) and asset.search(line[:200]) and asx(project).search(line[:240])
    ]
    if len(repeat) != 1:
        return
    n, top, token = repeat[0]
    if not re.search(r"\b" + re.escape(year[1]) + r"\b", top[token.end() :]) or not re.search(
        r"Annual Report", top[token.end() :]
    ):
        return
    report = re.compile(r"Based on Definitive Feasibility level studies .{1,5}DFS.{1,4} information")
    studies = [
        (nr, r[0]) for nr, line in enumerate(pages, 1) if asset.search(line) and (r := report.search(line))
    ]
    if not studies:
        return
    return (
        year[1],
        m[2],
        m[0],
        "Annual report, Stage 1 concentrate, historical EPC schedule",
        [
            (1, head),
            (page, review[0]),
            (page, "Stage 1 Key project metrics"),
            (n, top[: asx(project).search(top).end()]),
            (n, top[token.start() :]),
            *studies,
        ],
    )


def historical_qualification(reader, study):
    """Restore a previously folded PDF ligature only after exact raw re-location."""
    if proof := witness(reader, study):
        return proof
    e = study["evidence"]
    table = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}
    body = reader.pages(e["sha256"])
    if not e["page"] or not 0 < e["page"] <= len(body):
        return
    page = norm(body[e["page"] - 1])
    words = page.split()
    count = len(e["quote"].split())
    for j in range(len(words) - count + 1):
        raw = " ".join(words[j : j + count])
        if raw.translate(str.maketrans(table)) == e["quote"] and page.count(raw) == 1:
            return dict(sha256=e["sha256"], url=e["url"], **verify(reader, e["sha256"], e["page"], raw))


TARGET = re.compile(r"\b(?:first production (?:targeted )?for|production targeted for) (20\d\d)\b", re.I)
START_ROW = re.compile(
    r"\bCommencement of Production Date ((?:Early |Late |Mid[- ]|Q[1-4] )?20\d\d)\b", re.I
)


def timing_table(reader, project, asset, ed, pages, n, study, qualification):
    """Join a slide's claimed study edition by date and exact title, then resolve the production row."""
    hit = START_ROW.search(pages[n - 1])
    if not hit or ed["project_ids"] != [project.project_id] or not asset.search(pages[0]):
        return
    month = DATES.search(pages[0].title())
    if not month or "Key PFS Assumption" not in pages[n - 1]:
        return
    base = study["evidence"]["sha256"]
    title = norm(reader.pages(base)[0])
    refs = []
    citation = re.compile(
        r"ASX announcement dated (\d+ [A-Za-z]+ 20\d\d), titled [“\"]([^”\"]+)[”\"]", re.I
    )
    for k, line in enumerate(pages, 1):
        for ref in citation.finditer(line):
            if (
                reported_calendar_date(ref[1]) == study["statement_date"]
                and ref[2].casefold() in title.casefold()
            ):
                refs.append((k, ref[0]))
    if not refs or not asset.search(title) or not asx(project).search(title):
        return
    qualification["study_title"] = verify(reader, base, 1, title[:240])
    with open_table_geometry(reader.cas.read(ed["sha256"]), "pymupdf") as table:
        rows = [[c.text for c in group_line_cells(row)] for row in table.word_lines(n)]
    if sum(cells[:3] == ["Commencement of Production", "Date", hit[1]] for cells in rows) != 1:
        return
    return (
        reported_calendar_date(month[0]),
        hit[1],
        hit[0],
        "Issuer PFS schedule, production milestone",
        [(1, pages[0]), *refs],
    )


def project_card(project, asset, ed, pages, n, study, target):
    """A date in an investment summary needs both the completed study and named concentrate schedule."""
    line = pages[n - 1]
    if (
        len(pages) < 2
        or "Investment summary" not in line
        or not urlsplit(ed["url"]).hostname.endswith(".gov.au")
    ):
        return
    if not asset.search(line[:200]) or project.developer.casefold() not in line[:200].casefold():
        return
    if not re.search(r"\bFID targeted for [^.;]{1,30} and $", line[: target.start()], re.I):
        return
    stamp = re.search(r"Publication date: ([A-Za-z]+ 20\d\d)", pages[1])
    version = re.search(r"Feasibility Study [–-] .{1,135}?\(([A-Za-z]+ 20\d\d)\)", line, re.I)
    if (
        not stamp
        or not version
        or not asset.search(version[0])
        or reported_calendar_date(version[1]) != study["statement_date"]
    ):
        return
    corroboration = re.compile(asset.pattern + r" concentrate from " + target[1] + r"\b", re.I)
    matches = [(k, m[0]) for k, q in enumerate(pages, 1) if k != n and (m := corroboration.search(q))]
    if not matches:
        return
    return (
        reported_calendar_date(stamp[1]),
        target[1],
        line[line.rfind(". ", 0, target.start()) + 2 : target.end()],
        "Project production target, pending enhanced DFS and FID",
        [(2, stamp[0]), (n, line[: line.index("Investment summary")]), (n, version[0]), *matches],
    )


def prior_release(reader, project, asset, ed, pages, n, study, target, qualification):
    """Require a direct issuer citation to an earlier release, its project acronym, date and product basis."""
    day = ed["temporal_decision"]["publication_date"]
    head = pages[0]
    if not day or not asset.search(head[:250]) or project.developer.casefold() not in head.casefold():
        return
    stage = re.search(r"definitive feasibility study was completed in (20\d\d)", head, re.I)
    if not stage or stage[1] != study["statement_date"][:4]:
        return
    e = study["evidence"]
    body = norm(reader.pages(e["sha256"])[e["page"] - 1])
    citations = [
        m
        for m in re.finditer(r"ASX Release, (\d+ [A-Za-z]+ 20\d\d) [–-] ([^.]{5,95})", body)
        if asset.search(m[2]) and reported_calendar_date(m[1]) == day
    ]
    line = pages[n - 1]
    links = list(re.finditer(asset.pattern + r" Project \(([A-Z]{2,5})\)", line[: target.start()], re.I))
    if (
        len(citations) != 1
        or len(links) != 1
        or citations[0][2].split(" Statement")[0].lower() not in head.lower()
    ):
        return
    link = links[0]
    context = line[link.end() : target.start()]
    qualification["citation"] = verify(reader, e["sha256"], e["page"], citations[0][0])
    if "financing is in progress" not in context.lower() or not re.search(
        r"approval for the " + re.escape(link[1]) + r"\b", context, re.I
    ):
        return
    if not re.search(r"\b(?:this|the) project\b[^.]{1,140}\brare earth products with $", context, re.I):
        return
    return (
        day,
        target[1],
        line[link.start() : target.end()],
        "Historical issuer target, financing in progress",
        [(1, head[:170]), (1, head[head.casefold().index(project.developer.casefold()) : stage.end()])],
    )


def schedule(reader, pid, ed, pages, n, study, asset):
    p = z.registry[pid]
    if not study or not (qualification := historical_qualification(reader, study)):
        return
    args = p, asset, ed, pages[n - 1], n, pages[0], study
    choice = p.listing_code and (prospectus(*args) or expectation(*args, pages) or phase(*args, pages))
    if ROOT != U and not choice:
        choice = timing_table(reader, p, asset, ed, pages, n, study, qualification)
        if not choice and (target := TARGET.search(pages[n - 1])):
            choice = project_card(p, asset, ed, pages, n, study, target) or prior_release(
                reader, p, asset, ed, pages, n, study, target, qualification
            )
    if not choice:
        return
    day, val, quote, role, refs = choice
    td = ed["temporal_decision"]
    h = ed["sha256"]
    if day > td["earliest_proven_public_date"] or td["source_sha256"] != h or val[-4:] < day[:4]:
        return
    if ROOT != U:
        if td["cutoff"] > z.board["cutoff"]:
            return
        verify_intake(reader.cas, ed, td["cutoff"])
    proof = source_anchor(
        ed,
        **verify(reader, h, n, quote),
        published_at=td.get("publication_date") or "",
        receipt_sha256=ed["receipt_sha256"],
        temporal_decision=td,
        temporal_decision_id=td["decision_id"],
        corroboration=[verify(reader, h, page, q) for page, q in refs],
        rule=RULE,
        schedule_reader=RULE_ID,
        applicability_evidence=qualification,
        date_role={
            10: "ASX_PUBLICATION"
            if td["publication_date"] == day
            and ed["url"].startswith("https://announcements.asx.com.au/asxpdf/")
            else "PRINTED_EDITION_DAY",
            7: "PRINTED_EDITION_MONTH",
            4: "PRINTED_EDITION_YEAR",
        }[len(day)],
        role="HISTORICAL_PROJECT_FORECAST",
        issuer=role,
    )
    return entry(
        val,
        "ENGINEERING_PLAN",
        proof,
        scope=p.name + " · " + day,
        statement_date=day,
        context=dict(
            role="ENGINEERING_PLAN",
            study=role,
            scenario="Historical disclosure",
            period="First production",
            qualification="Original dated forecast only. No actual start or current timetable. Separate from annual rates.",
        ),
    )


def page_leads(q, ed, patterns, first_words, gaps):
    signal = START_SIG.search(q) or (ROOT != U and START_ROW.search(q))
    study = SCOPING.search(q)
    if not (signal or study):
        return
    words = set(re.findall(r"[a-z0-9]+", q.lower()))
    for i, asset in patterns.items():
        linked = ROOT != U and i in ed["project_ids"] and START in gaps[i] and START_ROW.search(q)
        if not linked and first_words[i].isdisjoint(words):
            continue
        key = STUDY if STUDY in gaps[i] else START
        hit = study if key == STUDY else signal
        if not hit or key not in gaps[i] or not (linked or asset.search(q)):
            continue
        yield i, asset, key, hit[0]


def resolve_schedules(board, checked, candidates, pending, gaps):
    gains, results = [], []
    for (i, k), refs in sorted(checked.items()):
        options = candidates[i, k]
        winners = select(options) if options else []
        note = (
            "同頁提及研究與名稱，未確認同案、日期及已完成成果。"
            if k == STUDY
            else "尚未核對同案、同版本且可定位的明確預定投產日。"
        )
        evidence = dict(reader=RULE_ID, signals=refs, previous=board["candidate_id"])
        if k == STUDY:
            item, conflict = selection(i, k, pending[i, k])
            if item:
                evidence["reviewed_study"] = item
                note = "已讀到研究日期，仍需核對該版發行人、資料用途及同一研究的產品欄位。"
            note = conflict or note
            for f in FIELDS:
                if f in gaps[i]:
                    results.append(
                        dict(
                            project_id=i,
                            column_id=f,
                            reason="未能先確認同範圍已完成的概略研究或更高階研究。" + note,
                            evidence=evidence,
                        )
                    )
        if len(winners) == 1:
            selected = winners[0]
            note = f"{selected['statement_date']} 歷史文件的預計投產時間。單獨展示，不代表已投產或現行計畫，不與跨版年產併用。"
            if ROOT != U:
                role = selected["evidence"]["metadata"]["applicability_evidence"]
                if "citation" in role:
                    note += "原發行人當時的歷史目標，未更新為後續估值文件的不同情境。"
                elif "study_title" in role:
                    note += "預可研表格逐列辨識，只取生產開始，不取工程起年。"
                else:
                    note += "採專案直接預期。更新研究尚未完成，未用取得時間推算公告日。"
            gains.append(dict(project_id=i, column_id=k, entry=selected, method="forecast", note=note))
            evidence["selected"] = selected["evidence"]
        results.append(dict(project_id=i, column_id=k, reason=note, evidence=evidence))
    return gains, results


def main():
    start = time.monotonic()
    board = predecessor(ROOT)
    cs = {p["project_id"]: p["cells"] for p in board["projects"]}
    gaps = {
        i: [f for f in (*FIELDS, STUDY) if c[f]["status"] not in ("PRESENT", "NOT_APPLICABLE")]
        for i, c in cs.items()
    }
    patterns = {i: names(i) for i, v in gaps.items() if v}
    candidates = defaultdict(list)
    checked = defaultdict(list)
    pending = defaultdict(list)
    first_words = {
        i: {token.lower() for token in re.findall(r"[A-Za-z0-9]+", z.registry[i].name) if len(token) > 2}
        for i in patterns
    }
    docs = verified_documents()
    if ROOT != U:
        for ed in fresh_editions(ROOT):
            docs.setdefault(ed["sha256"], ed)
    studies = {i: c[STUDY]["entries"][0] for i, c in cs.items() if c[STUDY]["entries"]}
    readers = [dict(sha256=a["evidence"]["sha256"], kind="pdf") for a in studies.values()]
    reader = z.CensusSourceSurvey(list(docs.values()) + readers, ROOT / "cas")
    pages_total = 0
    if board["cutoff"] != z.board["cutoff"]:
        raise ValueError("Incompatible cutoff")
    with using_pdf_parse_cache(ROOT / "views") as cache:
        for h, ed in sorted(docs.items()):
            if ed["temporal_decision"]["cutoff"] != board["cutoff"] or not proof_day(
                ed["temporal_decision"]
            ):
                continue
            pages = [norm(q) for q in reader.pages(h)]
            pages_total += len(pages)
            for n, q in enumerate(pages, 1):
                for i, asset, key, lead in page_leads(q, ed, patterns, first_words, gaps):
                    checked[i, key].append(dict(sha256=h, page=n, lead=lead))
                    if key == STUDY:
                        for item in sentence_records(i, key, n, q):
                            add(pending, i, key, ed, reader, *item)
                    if key == START and (
                        choice := schedule(reader, i, ed, pages, n, studies.get(i), asset)
                    ):
                        candidates[i, key].append(choice)
    gains, results = resolve_schedules(board, checked, candidates, pending, gaps)
    metrics = dict(
        keys=len(results),
        gains=len(gains),
        sources=len(docs),
        pages=pages_total,
        cache=cache.statistics(),
        seconds=time.monotonic() - start,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    for key, rows in (("findings", results), ("gains", gains), ("metrics", metrics)):
        z.save(OUT / (key + ".json"), rows)
    print(metrics, [(z.registry[x["project_id"]].name, x["entry"]["value"]) for x in gains])


if __name__ == "__main__":
    main()
