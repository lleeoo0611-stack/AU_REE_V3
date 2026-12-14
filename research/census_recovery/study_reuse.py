"""Read registered source and referenced original releases for dated Census milestones.

The prior scope and date are retrieval links. Only a re-read dated issuer report
with a named project, actual results and an identified source may supply a value.
"""

from collections import defaultdict
from pathlib import Path
import os
import re
import resource
import time

import inputs as z
from descriptive_evidence import (
    DATES,
    MILESTONE,
    REE,
    FIELD_RULES,
    clean,
    names,
    publication,
    proof_day,
    publication_calendar_date,
    descriptive_value,
    short_name,
)
from descriptive_run import as_entry, selection, NEED, HINTS
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.development import (
    EXPLORATION_POLICY_SHA,
    explicit_exploration_event,
    reported_calendar_date,
)

STAGE = "development_stage"
STUDY = "latest_study"
OUT = Path(os.environ["T"]) / "study"
NOTICE = re.compile(r"\b(?:ASX\s+(?:announcement|release)|RNS number|release date)\b", re.I)
RESULT = re.compile(r"\b\d[\d,.]*\s*Mt\b.{0,120}\d[\d,.]*\s*(?:ppm|%)", re.I)
MRE = re.compile(
    r"\b(?:MRE|Mineral Resources?|resource (?:upgrade|estimat\w+)|maiden (?:JORC )?resource)\b", re.I
)
STUDY_RELEASE = re.compile(
    r"\b(?:Scoping Study|(?:Definitive |Pre[- ]?)?Feasibility Study|PFS|BFS|DFS)"
    r"(?: \(\w+\))?(?: was| has been)? (?:completed|finalised|released|published) (?:in|on) ",
    re.I,
)


def linked_releases(projects, keys):
    """Allow only an original release already linked to a resource statement and temporal receipt."""
    for i, field in keys:
        if field != STAGE:
            continue
        for date in projects[i]["cells"]["mre_date"]["entries"]:
            m = date["evidence"].get("metadata", {})
            original = m.get("original_resource_release")
            stamp = m.get("original_temporal_decision")
            if not original and m.get("matching_rendition"):
                original = date["evidence"]
                stamp = m["temporal_decision"]
            if not original or not stamp or not proof_day(stamp):
                continue
            h = original["sha256"]
            if stamp["source_sha256"] != h or not z.store.path(h).exists():
                continue
            yield (
                i,
                dict(
                    sha256=h,
                    kind="pdf",
                    temporal_decision=stamp,
                    url=original["url"],
                    receipt_sha256=original["metadata"].get("intake_sha256"),
                    project_ids=[i],
                ),
            )


def witness(view, a):
    return a.get("page") and view.witness(a["sha256"], a["page"], a["quote"])


def resource_links(cells, h, view):
    """Rebind both ends of the archived statement or recheck the actual same-file scope."""
    for scope in cells["mre_scope"]["entries"]:
        s = scope["evidence"]
        for date in cells["mre_date"]["entries"]:
            a = date["evidence"]
            meta = a.get("metadata", {})
            link = meta.get("original_resource_release") or meta.get("matching_rendition")
            if h != s["sha256"] and h != (link or {}).get("sha256") and h != a["sha256"]:
                continue
            if not witness(view, s) or not witness(view, a):
                continue
            if meta.get("matching_rendition"):
                if link["sha256"] != s["sha256"] or link["quote"] != a["quote"] or h != a["sha256"]:
                    continue
                if not all(
                    view.witness(ref["sha256"], ref["page"], row["quote"])
                    for ref in (a, link)
                    for row in ref["metadata"]["classified_panel"]
                ):
                    continue
            if link and link["sha256"] == h and not witness(view, link):
                continue
            if not link and (
                a["sha256"] != h
                or (
                    scope.get("statement_id")
                    and date.get("statement_id")
                    and scope["statement_id"] != date["statement_id"]
                )
            ):
                continue
            yield dict(
                scope=s,
                date=a,
                statement=scope.get("statement_id"),
                reported=date["value"],
                linked_original=link if link and link["sha256"] == h else None,
            )


def subject(i, text):
    if matched := names(i).search(text):
        return matched
    words = re.findall(r"[A-Za-z0-9]+", short_name(z.registry[i]))
    return len(words) >= 3 and re.search(r"(?:\W+(?:and )?)".join(map(re.escape, words)), text, re.I)


def cite(p, start, quote):
    return dict(
        page=p, quote=quote, locator=f"PDF page {p}, folded characters {start + 1}–{start + len(quote)}"
    )


def result_release(i, head, link):
    # Use the release date on the announcement, never the effective date in its table.
    token = DATES.search(head[:260])
    if not token or not token[0][0].isdigit():
        return
    day = publication_calendar_date(token[0])
    explicit = link["linked_original"]
    if explicit and explicit.get("published_at") and day != explicit["published_at"]:
        return
    if link["reported"].startswith("≤ ") and day != link["reported"][2:]:
        return
    if not (NOTICE.search(head[:245]) or explicit):
        return
    company = z.registry[i].developer.split()[0]
    issuer = re.search(r"\b" + re.escape(company) + r"\b", head[:3200], re.I)
    if not issuer and not (explicit and "issuer_identity" in explicit.get("metadata", {})):
        return
    statement = head[:1600]
    if not subject(i, statement) or not REE.search(statement) or not MRE.search(statement):
        return
    outcome = RESULT.search(statement)
    if not outcome or not re.search(
        r"\b(?:maiden|upgrade|update|increase|doubles|delivers|completed)\b", statement, re.I
    ):
        return
    if any(
        re.search(MILESTONE[k], statement[: outcome.end()], re.I) for k in ("planned", "negated", "uncertain")
    ):
        return
    upto = max(outcome.end(), MRE.search(statement).end(), REE.search(statement).end())
    upto = max(upto, subject(i, statement).end())
    # Preserve complete tokens and the release sentence, avoiding a trailing partial word.
    stop = re.search(r"(?<=[.]) | [•◼] ", statement[upto:])
    quote = statement[: upto + stop.start()] if stop else statement.rsplit(" ", 1)[0]
    if not subject(i, quote) or not MRE.search(quote):
        return
    return (
        day,
        cite(1, 0, quote),
        dict(
            rule_ref="E-20",
            publication_date=day,
            date_role="MILESTONE_BY_PUBLICATION",
            outcome=cite(1, outcome.start(), outcome[0]),
            publication=cite(1, token.start(), token[0]),
            issuer=cite(1, issuer.start(), issuer[0]) if issuer else explicit["metadata"]["issuer_identity"],
            source_statement=link,
        ),
    )


def add(options, i, f, ed, view, cite_ref, role, value, note, meta):
    h = ed["sha256"]
    bound = proof_day(ed["temporal_decision"])
    day = meta.get("event_date") or meta.get("publication_date") or meta["completed"]
    if not bound or day > bound["publication_sort_day"] or not witness(view, dict(cite_ref, sha256=h)):
        return
    if bound["published_at"] and meta.get("publication_date") and bound["published_at"] != day:
        return
    # A project with a historical issuer may cite a later, independently recorded
    # name change. Recheck its own native page and ABN instead of attributing that
    # notice to the resource publication or the current company.
    identity = meta.get("issuer", {})
    if "sha256" in identity:
        issuer_view = CensusSourceSurvey([dict(sha256=identity["sha256"], kind="pdf")], z.store.root)
        company_number = identity.get("metadata", {}).get("abn")
        if not company_number or not witness(issuer_view, identity):
            return
        if not all(
            company_number in clean(reader.pages(source)[0])
            for reader, source in ((view, h), (issuer_view, identity["sha256"]))
        ):
            return
    meta["assessment_cutoff"] = z.board["cutoff"]
    item = dict(
        field=f,
        rule_id=FIELD_RULES.get(f, "R-BIND-DESCRIPTIVE"),
        value=value,
        candidate_value=value,
        role=role,
        note=note,
        sha256=h,
        source_date=meta.get("publication"),
        url=ed.get("final_url") or ed["url"],
        receipt=ed["receipt_sha256"],
        metadata=meta,
        **bound,
        **cite_ref,
    )
    options[i, f].append(item)


def sentence_records(i, f, n, text):
    # No transfer between adjacent assets in a portfolio, or between completed and planned studies.
    for m in re.finditer(r"[^.;•]+(?:[.;•]|$)", text):
        if len(m[0]) > 580:
            continue
        s = m[0].strip()
        if not names(i).search(s) or not REE.search(s):
            continue
        if re.search(
            r"\b(?:adjacent|not|no|proposed|pending|would|will|planned|other|targeting|future|previous)\b",
            s,
            re.I,
        ):
            continue
        if any(names(j).search(s) for j in z.registry if i != j):
            continue
        ref = cite(n, m.start() + len(m[0]) - len(m[0].lstrip()), s)
        if f == STUDY:
            typed = descriptive_value(f, s)
            term = STUDY_RELEASE.search(s)
            if not term or not typed:
                continue
            date = DATES.match(s, term.end()) or re.compile(r"20\d{2}\b").match(s, term.end())
            if not date:
                continue
            value = reported_calendar_date(date[0])
            yield (
                ref,
                "DATED_COMPLETED_STUDY",
                typed["value"] + " · " + value,
                "同案具名、完成及日期均見同一原句。",
                dict(completed=value, meaning=typed),
            )
        else:
            for date in DATES.finditer(s):
                if explicit_exploration_event(date[0], s):
                    when = publication_calendar_date(date[0])
                    yield (
                        ref,
                        "DATED_EXPLORATION_EVENT",
                        "探勘（" + when + "）",
                        "同一原句明示專案、稀土活動與日期。",
                        dict(event_date=when, rule_ref="E-5", policy_sha256=EXPLORATION_POLICY_SHA),
                    )


def scan(projects, keys, view, sources):
    checks = defaultdict(list)
    options = defaultdict(list)
    for (h, i), ed in sorted(sources.items()):
        pages = view.pages(h)
        for f in (STAGE, STUDY):
            if (i, f) not in keys:
                continue
            rec = dict(
                sha256=h, receipt=ed["receipt_sha256"], pages=len(pages), eligible_roles=[], named_roles=[]
            )
            checks[i, f].append(rec)
            if f == STAGE and pages:
                for link in resource_links(projects[i]["cells"], h, view):
                    result = result_release(i, clean(pages[0]), link)
                    if result:
                        day, proof, meta = result
                        add(
                            options,
                            i,
                            f,
                            ed,
                            view,
                            proof,
                            "DATED_MRE_RELEASE",
                            "已公布礦產資源估算（不晚於 " + day + "）",
                            "採原始估算成果公告及同案表格。僅證明該時點已發布，不代替有效日、可研或目前營運狀態。",
                            meta,
                        )
            for n, body in enumerate(pages, 1):
                if not HINTS[f].search(body):
                    continue
                rec["eligible_roles"].append(n)
                text = clean(body)
                if not names(i).search(text):
                    continue
                rec["named_roles"].append(n)
                for item in sentence_records(i, f, n, text):
                    add(options, i, f, ed, view, *item)
    return checks, options


def main():
    start = time.monotonic()
    projects = {p["project_id"]: p for p in z.read("docs/research/census_candidate_r343.json.gz")["projects"]}
    keys = {
        (r["project_id"], r["column_id"])
        for r in z.read("docs/research/census_evidence_r343.json.gz")["dispositions"]
        if r["outcome"] == "BLOCKED" and r["column_id"] in {STAGE, STUDY}
    }
    sources = {(h, i): ed for h, i, ed in publication(z.editions) if (i, STAGE) in keys or (i, STUDY) in keys}
    for i, ed in linked_releases(projects, keys):
        sources.setdefault((ed["sha256"], i), ed)
    with using_pdf_parse_cache(OUT / "views") as cache:
        view = CensusSourceSurvey(list(sources.values()), z.store.root)
        checks, options = scan(projects, keys, view, sources)
    additions = []
    findings = []
    for i, f in sorted(keys):
        item, conflict = selection(i, f, options[i, f])
        key = dict(project_id=i, column_id=f)
        reason = conflict or NEED[f]
        if not item and not conflict:
            records = checks[i, f]
            reason = (
                f"回讀 {len(records)} 份登錄文件或原報，{sum(len(a['named_roles']) for a in records)} 頁同時有案名及欄義線索。"
                + reason
            )
        if item:
            reason = item["note"]
            additions.append(dict(**key, entry=as_entry(i, f, item), note=reason, method="study"))
            print(z.registry[i].name, item["value"], item["sha256"][:8], flush=True)
        findings.append(
            dict(
                **key,
                reason=reason,
                evidence=dict(
                    method="R-BIND-DESCRIPTIVE / E-5 / E-20",
                    reviewed=checks[i, f],
                    matched=len(options[i, f]),
                ),
            )
        )
    z.save(OUT / "gains.json", additions)
    z.save(OUT / "findings.json", findings)
    counts = {record["sha256"]: record["pages"] for items in checks.values() for record in items}
    metrics = dict(
        keys=len(keys),
        documents=len(counts),
        pages=sum(counts.values()),
        gains=len(additions),
        cache=cache.statistics(),
        seconds=time.monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    print(metrics)
    z.save(OUT / "metrics.json", metrics)


if __name__ == "__main__":
    main()


def section_completion(section):
    """Apply the existing dated study rule to the assertion, retaining the full named section."""
    signal = section["passage"]
    if signal["role"] != "COMPLETION_MENTION":
        return
    quote = signal["quote"]
    term = STUDY_RELEASE.search(quote)
    typed = descriptive_value(STUDY, quote)
    if not term or not typed:
        return
    token = DATES.match(quote, term.end())
    if not token:
        return
    try:
        day = reported_calendar_date(token[0])
    except ValueError:
        return
    if day:
        return (cite(section["page"], section["start"], section["quote"]), "DATED_COMPLETED_STUDY",
                typed["value"] + " · " + day, "同一專案章節明示研究成果及完成日期。",
                dict(completed=day, meaning=typed, assertion=quote))


def linked_context(pid, fields, ed, view):
    """A study in progress and a proposed product are only display context."""
    from reported_context import ACTIVE, PRODUCT, PROPOSE, UNRELATED, PLAN, STUDY as STUDY_TERM
    from forecast_scan import ANNUAL

    sha = ed["sha256"]
    record = getattr(view, "reconstruction", {}).get(sha, {})
    if "product" in fields and pid in ed["project_ids"]:
        for page, raw in enumerate(view.pages(sha), 1):
            if "flowsheet" in raw.casefold():
                for fact in project_product(" ".join(raw.split()), z.registry[pid]):
                    yield dict(fact, page=page, sha256=sha)
    for group in record.get("sections", ()):
        if group["project"] != pid:
            continue
        passage = group["passage"]
        if passage["role"] == "QUALIFIED":
            continue
        body = passage["quote"]
        source = group["quote"]
        base = dict(page=group["page"], start=group["start"], sha256=sha, distance=len(source))
        if STAGE in fields and not UNRELATED.search(body):
            # A completed PFS and an ongoing DFS can share one sentence. Only
            # accept an explicit subject and its own present-tense predicate.
            active = [m for m in STUDY_TERM.finditer(body)
                      if re.match(r"(?i)^\s*(?:\([A-Z]{3}\)\s*)?(?:is|remains)\s+(?:under ?way|in progress)\b",
                                  body[m.end():]) and not re.search(r"(?i)\b(?:DFS|BFS|PFS)\b", m[0])]
            if len(active) == 1 and ACTIVE.search(body) and not re.search(
                r"(?i)\b(?:other|proposed|suspended|might|may|would|expected to|prior)\b", body
            ):
                yield dict(base, quote=source, field=STAGE, term=active[0][0], role="STUDY_IN_PROGRESS")
        if "product" not in fields or len(group["rates"]) != 1:
            continue
        rate, = group["rates"]
        text = rate["quote"]
        product = PRODUCT.search(text)
        action = PROPOSE.search(text)
        if not product or not action or not PLAN.search(text) or UNRELATED.search(text):
            continue
        if len(PRODUCT.findall(text)) != 1 or len(ANNUAL.findall(text)) != 1:
            continue
        if not 0 <= product.start() - action.end() <= 60 or rate["quantity"] not in text[action.end():product.start()]:
            continue
        page = clean(view.pages(sha)[group["page"] - 1])
        end = page.find(text) + len(text)
        quote = page[group["start"]:end]
        if quote.startswith(source) and page.count(quote) == 1:
            yield dict(base, quote=quote, field="product", term=product[0], role="PROPOSED_PRODUCT")


def project_product(text, project):
    """Connect a proposed flowsheet to its own issuer's named project paragraph.

    Anchor both the heading and subject. Require a repeated corporate identifier,
    the same jurisdiction and an explicit product objective in the next sentence.
    """
    name = project.name
    code = project.listing_code
    if not code or not project.developer or not name.lower().endswith(" project"):
        return
    if not re.search(r"(?i)\b" + re.escape(project.developer) + r"\b", text[:500]):
        return
    heading = re.compile(
        rf"\b{re.escape(name)}\s+[–—-]\s+([A-Z][a-z]+(?: [A-Z][a-z]+){{0,2}}?) "
        rf"(?:The Company[’']s|{re.escape(code)}[’']s) (?:100% owned )?{re.escape(name)} in \1 "
        r"(?:hosts|contains|has) [^.]{1,260}\. ", re.I)
    targets = re.compile(
        rf"{re.escape(code)} (?:is (?:advancing|developing)|has proposed) (?:an? )?[^.;]{{0,45}}?flowsheet\b"
        r"[^.;]{0,175}?\b(?:targeting|for) (?:the )?production of (?:an? )?(?:high[- ]quality )?"
        r"(?P<product>mixed rare earth (?:carbonate(?:/hydroxide)?|hydroxide|oxide)|"
        r"(?:monazite|xenotime|rare earths?|heavy mineral) concentrate|NdPr oxide) product\b[^.;]{0,160}\.", re.I)
    for match in heading.finditer(text):
        target = targets.match(text, match.end())
        if not target:
            continue
        quote = text[match.start():target.end()]
        if (text.count(quote) != 1 or re.search(r"(?i)\b(?:no|not|other|another|other projects?|"
                r"testwork|pilot|sample|trial|lab|cancelled|abandoned|instead|except|alternative|could|may)\b",
                quote) or re.search(r"(?i)\b(?:project|deposit|prospect)\b", target[0])):
            continue
        yield dict(field="product", role="PROPOSED_PRODUCT", quote=quote, start=match.start(),
                   term=target["product"], distance=target.start("product")-match.end())
