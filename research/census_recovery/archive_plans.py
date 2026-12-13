"""Recheck unassigned study leads and read version-specific production schedules.

Retain the printed precision of an older forecast. A schedule never supplies
an actual event or joins to a projected annual quantity from a different study.
"""

from collections import defaultdict
import re
import resource
import time
from urllib.parse import urlsplit

from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_display_standard import entry
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from archive_inventory import U, verified_documents
from descriptive_evidence import names, proof_day
from forecast_evidence import norm, RULE
from forecast_scan import z, START, FIELDS
from forecast_run import select, SCOPING
from production_reuse import witness
from study_reuse import sentence_records, add
from descriptive_run import selection

OUT = U / "plans"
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
RULE_ID = "archive-printed-production-expectations-v1"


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


def schedule(reader, pid, ed, pages, n, study, asset):
    p = z.registry[pid]
    if not p.listing_code or not study:
        return
    args = p, asset, ed, pages[n - 1], n, pages[0], study
    choice = prospectus(*args) or expectation(*args, pages) or phase(*args, pages)
    if not choice or not (qualification := historical_qualification(reader, study)):
        return
    day, val, quote, role, refs = choice
    td = ed["temporal_decision"]
    h = ed["sha256"]
    if day > td["earliest_proven_public_date"] or td["source_sha256"] != h:
        return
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
        date_role="ASX_PUBLICATION" if len(day) > 4 else "PRINTED_EDITION_YEAR",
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


def main():
    start = time.monotonic()
    board = z.read("docs/research/census_candidate_r344.json.gz")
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
    studies = {i: c[STUDY]["entries"][0] for i, c in cs.items() if c[STUDY]["entries"]}
    readers = [dict(sha256=a["evidence"]["sha256"], kind="pdf") for a in studies.values()]
    reader = z.CensusSourceSurvey(list(docs.values()) + readers, U / "cas")
    pages_total = 0
    with using_pdf_parse_cache(U / "views") as cache:
        for h, ed in sorted(docs.items()):
            if not proof_day(ed["temporal_decision"]):
                continue
            pages = [norm(q) for q in reader.pages(h)]
            pages_total += len(pages)
            for n, q in enumerate(pages, 1):
                signal = START_SIG.search(q)
                study = SCOPING.search(q)
                if not (signal or study):
                    continue
                words = set(re.findall(r"[a-z0-9]+", q.lower()))
                for i, asset in patterns.items():
                    if first_words[i].isdisjoint(words):
                        continue
                    key = STUDY if STUDY in gaps[i] else START
                    hit = study if key == STUDY else signal
                    if not hit or key not in gaps[i] or not asset.search(q):
                        continue
                    checked[i, key].append(dict(sha256=h, page=n, lead=hit[0]))
                    if key == STUDY:
                        for item in sentence_records(i, key, n, q):
                            add(pending, i, key, ed, reader, *item)
                    if key == START and (
                        choice := schedule(reader, i, ed, pages, n, studies.get(i), asset)
                    ):
                        candidates[i, key].append(choice)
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
            gains.append(dict(project_id=i, column_id=k, entry=selected, method="forecast", note=note))
            evidence["selected"] = selected["evidence"]
        results.append(dict(project_id=i, column_id=k, reason=note, evidence=evidence))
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
