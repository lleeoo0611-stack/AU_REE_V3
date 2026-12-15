"""Per-project search of a frozen inventory. Retrieval aliases never authorize a scope."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.census_display_statement_context import read_dated_absence
from au_ree_v3.census_field_binding import reported_tenement_numbers
from au_ree_v3.issuer_status import index_scope_aliases
from research.census_recovery import announcement_registry as registry
from research.census_recovery import disclosure_targets as discovery
from research.census_recovery import evidence_links as links
from research.census_recovery import statement_panels as panels
from research.census_recovery.binding_review import named_subject
from research.census_recovery.estimate_links import document_subjects
from research.census_recovery.statement_review import verified_document_records, verified_inventory


# The recovery index uses the registered name. A commodity suffix, punctuation
# or issuer prefix can hide the way a deposit appears on an earlier release.
def search_names(project):
    base = project.name.split(" — ")[0]
    root = re.split(
        r"\s+(?:rare earths?|kaolin|ree|scandium|li|copper|uranium|exploration|project|mineral sands?)\b",
        base, 1, flags=re.I,
    )[0]
    options = set(index_scope_aliases(project)) | {root}
    if project.developer and root.lower().startswith(project.developer.split()[0].lower() + " "):
        options.add(root.split(" ", 1)[1])
    for value in tuple(options):
        if re.match(r"(?i)^mt\.? ", value):
            options.add(re.sub(r"(?i)^mt\.? ", "Mount ", value))
    return sorted(x for x in options if len(x) >= 4)


def search_index(aliases):
    routes = defaultdict(set)
    for pid, options in aliases.items():
        for option in options:
            routes[re.sub(r"[\s/–-]+", " ", option.lower())].add(pid)
    forms = [re.escape(name).replace(r"\ ", r"[\s/–-]+") for name in sorted(routes, key=lambda s: (-len(s), s))]
    pattern = re.compile(r"\b(?:" + "|".join(forms) + r")\b", re.I)
    return pattern, routes


def mentions(search, text):
    pattern, routes = search
    result = defaultdict(list)
    for hit in pattern.finditer(text):
        for pid in routes[re.sub(r"[\s/–-]+", " ", hit[0].lower())]:
            result[pid].append(hit)
    return result


def tenure_numbers(entries):
    return {number for row in entries for number in reported_tenement_numbers(str(row["value"]))}


def tenure_records(store, corpus):
    """Historical grants and surrenders stay attached to the exact title, never a parent company."""
    records = defaultdict(list)
    states = json.loads(store.read(corpus["captures"]["history.json"]))
    for capture in states["earlier"] + states["polygons"]:
        if capture["status"] != "FETCHED":
            continue
        h = capture["sha256"]
        for feature in json.loads(store.read(h))["features"]:
            record = feature["attributes"]
            title = re.sub(r"\s+", "", record["fmt_tenid"]).upper()
            dates = {k: datetime.fromtimestamp(record[k]/1000, timezone.utc).date().isoformat()
                     for k in ("startdate", "enddate", "extract_date") if record.get(k)}
            records[title].append(dict(sha256=h, feature=record["objectid"], title=title,
                                       holder=record.get("holdername"), status=record["tenstatus"], **dates))
    return records


TOPICS = {
    "issuer change": r"\b(?:formerly|formerly known as|name change|renamed|changed its name|merged|merger|takeover)\b",
    "ownership": r"\b(?:acquired|sold|divest\w*|surrendered|farm[ -]?in|joint venture|held by|owned by)\b",
    "deposit": r"\b(?:deposits?|prospects?|district|formerly|historically|previously)\b",
    "estimate": r"\b(?:jorc|mre|(?:maiden|mineral) resources?|resource (?:statement|estimate))\b",
    "study": r"\b(?:pfs|dfs|bfs|scoping study|feasibility stud(?:ies|y))\b",
    "annual": r"\b(?:annual report|annual financial report|year ended)\b",
    "publication": r"\b(?:asx|announcements?|releases?)\b",
    "government geology": r"\b(?:geological survey|geoscience australia|minedex|sarig|strike|geological mapping)\b",
    "byproduct": r"\b(?:by[ -]?product|co[ -]?product|secondary product|associated critical minerals)\b",
}
TOPICS = {key: re.compile(value, re.I) for key, value in TOPICS.items()}
OTHER = re.compile(r"\b(?:cu|au|pb|zn|fe|ag|cu\s*eqv?)\s*(?:%|g/t|ppm)", re.I)
CLASS_ROW = re.compile(r"(?i)^(?:measured|indicated|inferred)\s+\d")
GRADE = re.compile(r"(?i)(?:\d\s*(?:%|ppm)\s*(?:TREO|MREO|REO)|(?:TREO|MREO|REO)\s*\(?(?:%|ppm))")
REE = re.compile(r"(?i)\b(?:[A-Za-z]{1,2}[₂₃₄₆2-6]?O[₁₃₇137]{1,2}|TREYO|MREO|REY|lanthanides?)\b")


def other_metal_table(lines, line, pid, patterns):
    """Demand an explicit heading, reported metal grades and classified data, not an index entry."""
    title = lines[line]
    if not (links.TABLE.match(title) and links.RESOURCE.search(title)) or registry.EXCLUDE.search(title):
        return
    if named_subject(title, patterns) != [pid]:
        return
    window = lines[line:line+10]
    headers = " ".join(window[:4])
    if not OTHER.search(headers) or not re.search(r"(?i)\b(?:tonnes?|Mt|kt)\b", headers):
        return
    if sum(bool(CLASS_ROW.search(s)) for s in window) < 2:
        return
    if discovery.REE.search(" ".join(window)) or REE.search(" ".join(window)):
        return
    return dict(line=line+1, quote=" ".join(window).strip())


def inspect_case_page(body, pid, hits, patterns, issuer):
    folded = links.folded(body)
    for hit in hits:
        excerpt = folded[max(0, hit.start()-150):hit.end()+150]
        for name, pattern in TOPICS.items():
            if pattern.search(excerpt):
                yield name, excerpt
        if GRADE.search(excerpt) and links.RESOURCE.search(excerpt):
            yield "REE grade near resource", excerpt
    for day, ref in links.dated_mentions([body]).items():
        clause = ref["clause"]
        if not links.financial_period(ref) and patterns[pid].search(clause) and links.ESTIMATE.search(clause):
            yield "dated search window", dict(day=day, quote=clause)
    if section := panels.page_context(body, patterns, pid, issuer):
        yield "section", section


def catalogue(project, pid, search, routes, dates, urls, cutoff):
    named, matched = [], [row for row in routes.values() if pid in row["projects"]]
    titles = 0
    for (issuer, day), items in sorted(dates.items()):
        if not issuer or issuer != project.listing_code or not day or day > cutoff:
            continue
        for url, title, origin in items:
            titles += 1
            if pid in mentions(search, title):
                named.append(dict(day=day, url=url, title=title, index=origin,
                                  held=sorted(urls.get(url, ())), attempt=routes.get(url, {}).get("status")))
    counts = Counter((r["role"], r["status"]) for r in matched)
    return dict(announcements=titles, named=named,
                attempts=[[role, status, n] for (role, status), n in sorted(counts.items())])


def classify(cells, survey, other, cutoff):
    """Findings are limited to the named table/date. No current-project absence is inferred."""
    for entry in cells["mre_status"]["entries"]:
        proof = entry["evidence"]
        if proof.get("metadata", {}).get("rule") != "census-dated-absence-witnesses-v1":
            continue
        if not proof.get("published_at") or proof["published_at"] > cutoff:
            continue
        pin = dict(sha256=proof["sha256"], physical_page=proof["page"], bbox=proof["metadata"]["bbox"])
        if proof["quote"] and read_dated_absence(survey, pin) == proof["quote"]:
            return 5, "absence stated only on the quoted date", proof
    if other:
        return 4, "other commodity table without an independent REE grade in that panel", other[0]
    return 6, "no conclusive dated REE estimate for this subject", None


def scan_history(index, survey, patterns, owners, projects, search, titles, records):
    """Include deposits not listed in the edition registry. Keep every matched physical page."""
    result = defaultdict(dict)
    for h in sorted(index):
        pages = survey.pages(h)
        if len(pages) != index[h]["pages"]:
            raise ValueError("incomplete page inventory")
        clock = records[h]["clock"]
        for n, body in enumerate(pages, 1):
            text = links.folded(body)
            names = mentions(search, text)
            rights = defaultdict(set)
            for title in reported_tenement_numbers(text):
                for pid in titles.get(title, ()):
                    rights[pid].add(title)
            for pid in sorted(names.keys() | rights.keys()):
                row = result[pid].setdefault(h, dict(
                    day=clock["day"], upper=clock["by"], conflict=clock["conflict"],
                    registered=pid in owners[h], named=[], tenures={}, events=defaultdict(list), metals=[],
                ))
                if rights[pid]:
                    row["tenures"][n] = sorted(rights[pid])
                if pid not in names:
                    continue
                row["named"].append(n)
                for event, detail in inspect_case_page(body, pid, names[pid], patterns, projects[pid].listing_code):
                    row["events"][event].append((n, detail))
                if pid in owners[h] and links.RESOURCE.search(text):
                    lines = [links.folded(s) for s in body.splitlines()]
                    for j, label in enumerate(lines):
                        if links.TABLE.match(label) and (table := other_metal_table(lines, j, pid, patterns)):
                            row["metals"].append(dict(sha256=h, page=n, day=clock["day"], **table))
    return result


def summarize(documents):
    counts, examples = Counter(), {}
    sections, citations, tables, dates, pages = Counter(), [], [], [], {}
    for h, row in sorted(documents.items()):
        pages[h] = [row["named"], {str(n): titles for n, titles in row["tenures"].items()}]
        if row["day"] and not row["conflict"]:
            dates.append((row["day"], h))
        tables.extend(row["metals"])
        for event, items in row["events"].items():
            counts[event] += len({n for n, _ in items})
            for n, detail in items:
                if event == "section":
                    sections[detail["reason"]] += 1
                elif event == "dated search window":
                    citations.append(dict(sha256=h, page=n, **detail))
                elif event not in examples or row["registered"] and not examples[event]["registered"]:
                    examples[event] = dict(sha256=h, page=n, quote=detail, registered=row["registered"])
    return dict(pages=pages, dated=sorted(dates), topics=counts, examples=examples, sections=sections,
                dated_windows=citations, other_commodity_panels=tables)


def citation_scan(corpus, survey, index, docs, cases, owners, routes, restricted):
    """Reopen citations in the acquired second generation too. No new network in a frozen run."""
    store = survey.cas
    packet = json.loads(store.read(corpus["captures"]["citations.json"]))
    pointers = json.loads(store.read(packet["files"]["positions.json"]))
    saved = {}
    for key, ref in pointers.items():
        record = json.loads(store.read(ref))
        h, reader, day = record["inputs"]
        if (record["kind"] != "citations" or record["key"] != key or reader != packet["reader"]
                or day > corpus["cutoff"] or h not in index or h in saved):
            raise ValueError("citation checkpoint does not match archive")
        saved[h] = record["result"]
    pages = defaultdict(lambda: defaultdict(set))
    for pid, rows in docs.items():
        for h, row in rows.items():
            for n in set(row["named"]) | row["tenures"].keys():
                pages[h][str(n)].add(pid)
    reviewed = {}
    fresh = 0
    for h in sorted(index):
        aliases = index[h]["aliases"]
        if h not in pages and not (cases.keys() & (owners[h] | aliases.keys())):
            continue
        for pid, locators in aliases.items():
            for page in locators:
                pages[h][str(page)].add(pid)
        if h not in saved:
            saved[h] = discovery.citation_pages(store, h, survey.pages(h), corpus["cutoff"])
            fresh += 1
        reviewed[h] = dict(
            **saved[h], projects=sorted(owners[h]), pages={k: sorted(v) for k,v in pages[h].items()}
        )
    editions = [e for captures in survey.editions.values() for e in captures]
    queue, ledger = discovery.citation_plan(reviewed, editions, cases, routes, restricted, store)
    counts = defaultdict(Counter)
    for row in ledger:
        for pid in row["projects"]:
            counts[pid][row["reason"]] += 1
    return dict(
        documents=len(reviewed), fresh=fresh, prior=packet["files"]["positions.json"],
        dispositions=Counter(row["reason"] for row in ledger if row["projects"]),
        decisions_sha256=digest(as_json(ledger)), queue=queue,
    ), counts


def scope_history(workspace, evidence, inventory=None):
    """Compare the closed estimate cohort with the whole corpus, without changing the snapshot."""
    from descriptive_evidence import PROJECTS, names

    state, board, index, corpus, survey = inventory or verified_inventory(workspace)
    cases = {c["project"]: c for c in evidence["cohort"]}
    projects = {p["project_id"]: p["cells"] for p in board["projects"]}
    expected = {pid for pid, cells in projects.items() if not cells["mre_scope"]["entries"]
                and cells["mre_scope"]["status"] != "NOT_APPLICABLE"}
    if set(cases) != expected or len(cases) != len(evidence["cohort"]):
        raise ValueError("scope search did not cover the frozen cohort")
    records = verified_document_records(corpus, index, survey.cas)
    owners, _ = document_subjects(survey, index, board["cutoff"])
    routes, restricted = discovery.citation_history(corpus, survey.cas)
    dates = discovery.cited_dates(routes, survey.cas)
    urls = defaultdict(set)
    for h, captures in survey.editions.items():
        for capture in captures:
            for key in ("url", "final_url"):
                urls[capture[key]].add(h)
    registrations = tenure_records(survey.cas, corpus)
    aliases = {pid: search_names(PROJECTS[pid]) for pid in cases}
    search = search_index(aliases)
    patterns = {pid: names(pid) for pid in PROJECTS}
    numbers = {pid: tenure_numbers(projects[pid]["tenements"]["entries"]) for pid in cases}
    rights = defaultdict(set)
    for pid, titles in numbers.items():
        for title in titles:
            rights[title].add(pid)
    found = scan_history(index, survey, patterns, owners, PROJECTS, search, rights, records)
    lookup, counts = citation_scan(corpus, survey, index, found, cases, owners, routes, restricted)
    output = {}
    for pid, case in sorted(cases.items()):
        project = PROJECTS[pid]
        report = summarize(found[pid])
        category, limitation, proof = classify(
            projects[pid], survey, report["other_commodity_panels"], board["cutoff"]
        )
        output[pid] = dict(
            project_name=project.name, registry_developer=project.developer, issuer=project.listing_code,
            retrieval_only=aliases[pid], rights=sorted(numbers[pid]),
            government=[r for title in sorted(numbers[pid]) for r in registrations.get(title, ())],
            diagnosis=category, limitation=limitation, proof=proof, projection_allowed=False,
            external=catalogue(project, pid, search, routes, dates, urls, board["cutoff"]),
            outbound=counts[pid], historical_gaps=case["historical_gaps"], prior_links=case["reference_checks"],
            next_document=case["next_document"], **report,
        )
    return dict(
        source=state["inputs"], candidate=state["candidate"], cutoff=board["cutoff"],
        originals=len(index), pages=sum(r["pages"] for r in index.values()),
        citations=lookup, prior_sha256=digest(as_json(evidence)), cases=output,
    )


def publisher_search(history, inventory):
    """Run the maintained public discovery reader on the *same* unbound projects."""
    state, board, _, corpus, survey = inventory
    if (state["inputs"], state["candidate"]) != (history["source"], history["candidate"]):
        raise ValueError("publisher search belongs to a different frozen inventory")
    routes, restricted = discovery.citation_history(corpus, survey.cas)
    groups = {pid: dict(resource_window=True, operands={}, affected=["mre_scope"]) for pid in history["cases"]}
    projects = {p["project_id"]: p for p in board["projects"]}
    editions = [e for captures in survey.editions.values() for e in captures]
    return {r["url"]: r for r in discovery.leads(routes, {}, survey.cas, projects, groups, restricted, editions)}


def supplemental_review(folder, plan, cutoff, inventory):
    """Check isolated public responses against the planned URLs. Never mutate the sealed inventory."""
    from urllib.parse import urlsplit
    from zoneinfo import ZoneInfo

    from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
    from au_ree_v3.contracts.temporal import evaluate_temporal
    from au_ree_v3.sources import validate_edition_proofs
    from research.census_recovery.public_intake import read

    routes = json.loads((folder/"routes.json").read_bytes())
    if routes.keys() != plan.keys():
        raise ValueError("unreconciled external search")
    editions = read(folder/"editions.json", [])
    survey = CensusSourceSurvey(editions, folder/"cas")
    existing = inventory[-1]
    if cutoff != inventory[1]["cutoff"]:
        raise ValueError("unplanned temporal scope")

    def basename(url):
        item = urlsplit(url)
        return item.hostname, item.path.rsplit("/", 1)[-1]

    output = {}
    for url, response in sorted(routes.items()):
        if any(response.get(k) != v for k, v in plan[url].items()):
            raise ValueError("response does not match its parent and citation")
        row = output[url] = dict(response=response, projection_allowed=False)
        if not (h := response.get("sha256")):
            continue
        raw = survey.cas.read(h)
        row["new_sha"] = h not in existing.editions
        row["filename_leads"] = sorted(k for k, group in existing.editions.items()
                                        if any(basename(e["url"]) == basename(url) for e in group))
        if not response.get("receipt"):
            if raw.startswith(b"%PDF"):
                raise ValueError("PDF has no capture receipt")
            continue
        edition = survey.editions_by_capture[response["receipt"]]
        if (h, url, []) != (edition["sha256"], edition["url"], edition["project_ids"]):
            raise ValueError("unverified citation inherited a project or different edition")
        proofs = validate_edition_proofs(survey.cas, edition, ZoneInfo("Asia/Taipei"))
        clock = evaluate_temporal(source_sha256=h, cutoff=cutoff, observation_role="DOCUMENT", evidence=proofs,
                                  acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"])
        if as_json(clock.to_dict()) != as_json(edition["temporal_decision"]):
            raise ValueError("temporal evidence changed")
        pages = survey.pages(h)
        row.update(edition=edition, pages=len(pages), cover=links.folded(pages[0])[:240] if pages else "",
                   sections=[dict(page=n, quote=links.folded(text)[max(0, match.start()-100):match.end()+100])
                             for n, text in enumerate(pages, 1)
                             if (match := discovery.REE.search(links.folded(text)))],
                   grade_pages=[n for n, pg in enumerate(pages, 1) if GRADE.search(pg)],
                   citations=discovery.citation_pages(survey.cas, h, pages, cutoff))
    return output
