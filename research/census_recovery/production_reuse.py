"""Reuse completed-study evidence to read issuer schedules and explicit model start years.

No calendar date is inferred from cost years, construction, relative lead times,
product prices, or an unrelated facility. Authoritative statements stay separate.
"""

from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
import os
from pathlib import Path
import re
import resource
import time
from urllib.parse import urlsplit

from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.table_geometry import group_line_cells, open_table_geometry, same_word_lane
from forecast_evidence import anchor, norm
from forecast_scan import FIELDS, RATE, START, sources, z
from forecast_run import select

OUT = Path(os.environ["T"]) / "production"
MARKER = re.compile(r"\b(20\d\d) \(start of production\)", re.I)
SCENARIO = re.compile(r"\b(Base case|Upside case|Downside case) Price Scenario\b", re.I)
OPERATIONS = re.compile(r"Our goal is to be operational by (20\d\d[–—-]20\d\d),?", re.I)
MONTH = re.compile(r"^[A-Z][a-z]+ 20\d\d$")
RULE = "census-reported-product-schedules-v1"


def witness(survey, item):
    e = item["evidence"]
    if not e.get("page") or not survey.witness(e["sha256"], e["page"], e["quote"]):
        return None
    return {k: e[k] for k in ("sha256", "page", "quote", "locator", "url")}


def assumptions(survey, ed, cells, study, pages):
    """A parenthesis must explicitly name the start event in two distinct cases."""
    h = ed["sha256"]
    if study["evidence"]["sha256"] != h:
        return
    rates = [
        r
        for r in cells[RATE]["entries"]
        if r["evidence"]["sha256"] == h
        and r["statement_date"] == study["statement_date"]
        and witness(survey, r)
    ]
    if not rates:
        return
    cases = []
    for p, body in enumerate(pages, 1):
        text = norm(body)
        for match in MARKER.finditer(text):
            prior = list(SCENARIO.finditer(text, 0, match.start()))
            if not prior or match.start() - prior[-1].end() > 300:
                return
            cases.append(
                dict(
                    page=p,
                    scenario=prior[-1][1],
                    token=match[0],
                    year=match[1],
                    quote=text[prior[-1].start() : match.end()],
                )
            )
    if not {"base case", "upside case"} <= {r["scenario"].lower() for r in cases}:
        return
    if len({r["year"] for r in cases}) != 1 or len({r["page"] for r in cases}) < 2:
        return
    primary = next(x for x in cases if x["scenario"].lower() == "base case")
    year = primary["year"]
    if year < study["statement_date"][:4]:
        return
    proof = anchor(
        survey,
        ed,
        primary["page"],
        primary["quote"],
        study["statement_date"],
        role="ENGINEERING_PLAN",
        explicit_event=primary["token"],
        corroboration=cases,
        applicability_evidence=witness(survey, study),
        output_evidence=witness(survey, rates[0]),
    )
    return entry(
        year,
        "ENGINEERING_PLAN",
        proof,
        scope=rates[0]["scope"],
        statement_date=study["statement_date"],
        context=dict(
            role="ENGINEERING_PLAN",
            study=rates[0]["scope"],
            scenario="Base and upside model cases",
            period="start of production",
            qualification="Model assumption only. No actual start or phase-specific ramp date.",
        ),
    )


def timeline_geometry(h, p):
    with open_table_geometry(z.store.read(h), "pymupdf") as reader:
        blocks = [c for row in reader.word_lines(p) for c in group_line_cells(row)]
    header = [x for x in blocks if x.text.lower() == "operations begin"]
    if len(header) != 1:
        return
    col = [x for x in blocks if x.bbox[1] > header[0].bbox[3] and same_word_lane(header[0], x)]
    if len(col) < 3 or not (match := OPERATIONS.fullmatch(col[0].text)):
        return
    if not re.fullmatch(
        r"with an expected project life of (?:around )?\d+ years\.",
        norm(col[1].text + " " + col[2].text),
        re.I,
    ):
        return
    if not all(abs(c.bbox[0] - header[0].bbox[0]) < 3 for c in col[:3]):
        return
    bottom = max(x.bbox[3] for x in blocks)
    footer = [x for x in blocks if MONTH.fullmatch(x.text) and x.bbox[3] >= bottom - 5]
    if len(footer) != 1:
        return
    return match, [asdict(x) for x in [header[0], *col[:3], footer[0]]]


def issuer_plan(survey, ed, cells, study, pid, pages):
    """Validate the issuer domain, project and tenement and retain the full date window."""
    if len(pages) != 1 or not OPERATIONS.search(pages[0]):
        return
    website = [
        x
        for x in cells["issuer_website"]["entries"]
        if urlsplit(x["value"]).hostname == urlsplit(ed["url"]).hostname and witness(survey, x)
    ]
    leases = [
        x
        for x in cells["tenements"]["entries"]
        if re.search(r"\b" + re.escape(x["value"]) + r"\b", pages[0]) and witness(survey, x)
    ]
    if not website or not leases:
        return
    project = next(
        (
            a
            for a in index_scope_aliases(z.registry[pid])
            if re.search(r"\b" + re.escape(a) + r" Project\b", pages[0], re.I)
        ),
        None,
    )
    lines = [norm(l) for l in pages[0].splitlines() if norm(l)]
    if not project:
        return
    binding = timeline_geometry(ed["sha256"], 1)
    if not binding:
        return
    match, positions = binding
    printed = positions[-1]["text"]
    if not lines[-1].endswith(printed):
        return
    month = datetime.strptime(printed, "%B %Y").strftime("%Y-%m")
    if month <= study["statement_date"][:7]:
        return
    first, last = re.split("[–—-]", match[1])
    if not month[:4] <= first <= last:
        return
    proof = anchor(
        survey,
        ed,
        1,
        match[0],
        month,
        role="ENGINEERING_PLAN",
        geometry=positions,
        applicability_evidence=witness(survey, study),
        website=witness(survey, website[0]),
        title_evidence=witness(survey, leases[0]),
        date_quote=printed,
        date_role="PRINTED_PLAN_MONTH",
        label=project + " Project",
    )
    return entry(
        "by " + match[1],
        "ENGINEERING_PLAN",
        proof,
        scope=project + " Project",
        statement_date=month,
        context=dict(
            role="ENGINEERING_PLAN",
            study=lines[0],
            scenario="Issuer project timeline",
            period=positions[0]["text"],
            qualification="Target only, pending approvals. Separate from study outputs and construction.",
        ),
    )


def read_schedules(survey, pid, cells, editions):
    choices = []
    study = next(
        (s for s in cells["latest_study"]["entries"] if s["statement_date"] and witness(survey, s)), None
    )
    if not study:
        return choices
    for h, ed in sorted(editions.items()):
        if not ed.get("temporal_decision") or pid not in ed["project_ids"]:
            continue
        pages = survey.pages(h)
        if not pages:
            continue
        for fn, extra in [(assumptions, ()), (issuer_plan, (pid,))]:
            if value := fn(survey, ed, cells, study, *extra, pages):
                choices.append(value)
    return select(choices) if choices else []


def main():
    start = time.monotonic()
    OUT.mkdir(parents=True, exist_ok=True)
    board = z.read("docs/research/census_candidate_r343.json.gz")
    parents = z.read("docs/research/census_evidence_r343.json.gz")
    if board["candidate_id"] != parents["candidate_id"]:
        raise ValueError("candidate identity")
    cells = {p["project_id"]: p["cells"] for p in board["projects"]}
    todo = defaultdict(list)
    for d in parents["dispositions"]:
        if d["outcome"] == "BLOCKED" and d["column_id"] in FIELDS:
            todo[d["project_id"]].append(d)
    docs = sources(todo)
    gains, findings = [], []
    with using_pdf_parse_cache(OUT / "views") as cache:
        survey = CensusSourceSurvey(
            z.editions + [e for deck in docs.values() for e in deck.values()], z.store.root
        )
        for pid, rows in sorted(todo.items()):
            cs = cells[pid]
            starts = (
                read_schedules(survey, pid, cs, docs[pid])
                if any(x["column_id"] == START for x in rows)
                else []
            )
            for r in rows:
                f = r["column_id"]
                labels = dict(project_id=pid, column_id=f)
                reason = r["reason"] + " 本版尚未綁定同案已完成研究，未以計畫或試驗資料填補。"
                if cs["latest_study"]["entries"]:
                    reason = (
                        r["reason"]
                        + " 未能核驗同版原報各情境一致的日曆投產時程。相對週數、開工與下游設施日期均不可替代。"
                    )
                proof = dict(
                    rule=RULE,
                    previous=board["candidate_id"],
                    source_sha256=sorted(docs[pid]),
                    studies=[x["evidence"] for x in cs["latest_study"]["entries"]],
                )
                if f == START and starts:
                    winner = starts[0]
                    proof["selected"] = winner["evidence"]
                    reason = (
                        "同份研究兩種情境均明載投產起年，保留模型假設角色，不指稱實際投產或第二階段啟動。"
                        if winner["evidence"]["metadata"].get("explicit_event")
                        else "發行人計畫以同案礦權及原件欄位位置核對營運目標區間。待核准，未合併其他版本的年產值。"
                    )
                    gains.append(dict(**labels, entry=winner, note=reason, method="forecast"))
                findings.append(dict(**labels, reason=reason, evidence=proof))
    for nm, records in (("gains", gains), ("findings", findings)):
        z.save(OUT / (nm + ".json"), records)
    stats = dict(
        keys=len(findings),
        gains=len(gains),
        cache=cache.statistics(),
        seconds=time.monotonic() - start,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(OUT / "metrics.json", stats)
    print(stats, [(x["project_id"], x["entry"]["value"]) for x in gains])


if __name__ == "__main__":
    main()
