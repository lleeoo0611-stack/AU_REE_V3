"""Read-only retrieval, physical replay and lookup of resource-estimate references.

Candidate discovery never reads the archived original_resource_release labels.
The second pass joins them for retrospective evaluation and evidence replay.
"""

from collections import Counter, defaultdict
from functools import lru_cache
from contextlib import closing, nullcontext
from dataclasses import asdict
import gzip
import json
from pathlib import Path
import re
import sqlite3
from time import perf_counter

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.census_estimate_editions import edition_relation, matches_edition_passage
from au_ree_v3.contracts import EntityRelationship, ResourceScope
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.resource_context import edition_statement_id
from au_ree_v3.researcher_resource_rules import publication_bound
from research.census_recovery import announcement_registry as registry
from research.census_recovery import binding_review as bindings
from research.census_recovery import evidence_links as evidence
from research.census_recovery import resource_feedback as feedback
from research.census_recovery.statement_review import original_inventory, related_sections, verified_document_records, verified_inventory

RULE = "resource-edition-retrieval-v1"
ROOT = Path(__file__).resolve().parents[2]
def frozen_scope(path):
    """Read and verify the sealed cohort before looking up its evidence."""
    receipt = json.loads(path.read_bytes())
    (name,) = [n for n in receipt["artifacts"] if n.startswith("census_routing_")]
    raw = (path.parent / name).read_bytes()
    if digest(raw) != receipt["artifacts"][name]:
        raise ValueError("different routing receipt")
    ledger = json.loads(gzip.decompress(raw))
    if ledger["candidate"] != receipt["candidate_id"]:
        raise ValueError("different routing candidate")
    return receipt, ledger


def scope_sources(board):
    """Use the selected report SHA only. Do not inspect nested references or the annotated date."""
    return {
        p["project_id"]: {x["evidence"]["sha256"] for x in p["cells"]["mre_scope"]["entries"]}
        for p in board["projects"]
    }


def printed_pairs(records):
    for group in evidence.connect(records):
        for pid in group["common_names"]:
            for left in group["witnesses"]:
                for right in group["witnesses"]:
                    if left["sha256"] != right["sha256"]:
                        yield (
                            (pid, left["sha256"], right["sha256"]),
                            dict(
                                via="same printed table",
                                page=left["page"],
                                original_page=right["page"],
                                signature=group["signature"],
                            ),
                        )


def eligible_captures(survey, h, cutoff):
    for e in survey.editions[h]:
        td = TemporalDecision(**e["temporal_decision"])
        if td.source_sha256 == h and td.cutoff <= cutoff and publication_bound(td, cutoff):
            yield e


def document_subjects(survey, index, cutoff):
    registered, subjects = {}, {}
    for h, record in index.items():
        registered[h] = {p for e in eligible_captures(survey, h, cutoff) for p in e["project_ids"]}
        subjects[h] = set(record["aliases"]) | registered[h]
    return registered, subjects


def date_links(records, subjects, reports, mentions):
    by_date = defaultdict(list)
    for h, rec in records.items():
        clock = rec["clock"]
        if clock["day"] and not clock["conflict"]:
            by_date[clock["day"]].append(h)
    for h in sorted(reports):
        upper = records[h]["clock"]["day"] or records[h]["clock"]["by"]
        for day, anchor in mentions(h).items():
            if not upper or not day < upper:
                continue
            for origin in by_date.get(day, ()):
                if h == origin:
                    continue
                for pid in sorted(subjects[origin] & reports[h]):
                    basis = "cover only" if records[origin].get("cover_only") else "edition clock"
                    yield (
                        (pid, h, origin),
                        dict(via="dated resource reference", day=day, date_basis=basis, **anchor),
                    )


def reports_for(board, cases, index, registered):
    reports = defaultdict(set)
    for pid, documents in scope_sources(board).items():
        for h in sorted(documents):
            if h in index:
                reports[h].add(pid)
    for h, doc in index.items():
        for pid in cases.keys() & (set(doc["aliases"]) | registered[h]):
            if doc["roles"].get("statement"):
                reports[h].add(pid)
    return reports


def classify_window(markers, subject, count):
    if count > 1:
        return "multiple projects"
    if subject == "other issuer":
        return subject
    if "non resource" in markers or "trial" in markers:
        return "non resource"
    if "chemical" in markers and (
        "estimate" in markers or ("classification" in markers and "amount" in markers)
    ):
        return "scope and REE lead"
    if "other commodity" in markers:
        return "other commodity"
    if "estimate" in markers or "classification" in markers:
        return "unqualified estimate mention"
    return "sampling or general mention"


def historical_routes(case, survey, index):
    gaps = {}
    for key in case["historical_gaps"]:
        refs = {
            e["url"]
            for group in survey.editions.values()
            for e in group
            if any(
                key == value or isinstance(value, list) and key in value
                for value in (e.get("historical_reference_sha256"), e.get("same_url_predecessor_sha256"))
            )
        }
        gaps[key] = dict(present=key in index, routes=sorted(refs))
    return gaps


def read_case(pid, case, index, survey, owners, patterns, projects, records, gaps):
    """Inspect all named pages plus the named sources of the previous search, including empty hits."""
    hits, seen, examined = {}, set(), []
    page_hints = {}
    for h, doc in sorted(index.items()):
        pages = doc["aliases"].get(pid, ())
        if not pages:
            continue
        actual = survey.pages(h)
        if len(actual) != doc["pages"]:
            raise ValueError("incomplete PDF view", h)
        for pg in sorted(set(pages)):
            seen.add((h, pg))
            for item in feedback.scope_passages(actual[pg - 1], patterns[pid], pg):
                names = registry.documentary_subjects(item["quote"], patterns, owners[h], projects)
                if pid not in names:
                    continue
                kind = classify_window(item["roles"], names[pid], len(names))
                clock = records[h]["clock"]
                row = dict(
                    sha256=h,
                    subject=names[pid],
                    decision=kind,
                    published=clock["day"],
                    local_dates=evidence.DAY.findall(item["quote"]),
                    **item,
                )
                page_hints.setdefault((h, pg), set()).add(kind)
                hits.setdefault(kind, []).append(row)
    for original in case["scope_search"]["cases"]:
        h = original["sha256"]
        physical = survey.pages(h)
        for pg in original["pages"]:
            if not 1 <= pg <= len(physical):
                raise ValueError("scope locator outside original", h)
            examined.append(
                dict(
                    sha256=h,
                    page=pg,
                    page_sha256=digest(physical[pg - 1].encode()),
                    receipt=original["receipt"],
                    published=records[h]["clock"]["day"],
                    hints=sorted(page_hints.get((h, pg), [])),
                )
            )
    return dict(
        project=pid,
        prior=case["gate"],
        locations=examined,
        named_pages=len(seen),
        documents=len({h for h, _ in seen}),
        counts={k: len(v) for k, v in hits.items()},
        historical_gaps=gaps,
        examples={k: max(v, key=lambda r: len(r["roles"])) for k, v in hits.items()},
        next_document=feedback.search_need(hits, physical_pages=len(seen), unbound=bool(examined)),
        projection_allowed=False,
    )


def column_signatures(h, record, survey, changes):
    """Narrow retrieval by reported class, tonnes, grade and units, independent of decorative columns."""
    from research.census_recovery.statement_review import aligned_mass_unit, local_caption

    groups = defaultdict(list)
    for row in record["rows"]:
        title = row["title"]
        if re.fullmatch(r"(?i)table\s+\d+(?:[.-]\d+)*[.:]?", title):
            title = local_caption(survey.pages(h)[row["page"]-1].splitlines(), row)
        category = evidence.CLASS.match(row["quote"])
        if not category or evidence.EXCLUDE.search(title) or not evidence.RESOURCE.search(title):
            continue
        fields = {
            k: [c for c in row["cells"] if c["role"] == k and c["unit"] and c["header"]]
            for k in ("ore_mt", "grade")
        }
        if any(len(items) != 1 for items in fields.values()):
            continue
        ore, grade = fields["ore_mt"][0], fields["grade"][0]
        if not grade["species"]:
            continue
        pg = row["page"]
        lines = survey.pages(h)[pg - 1].splitlines()
        unit, proof = aligned_mass_unit(lines, row, ore)
        if proof:
            changes.append(dict(sha256=h, line=row["line"], **proof))
        if not unit:
            continue
        groups[pg, row["caption"]].append(
            (
                category[1].lower(),
                ore["value"]["text"],
                unit,
                grade["value"]["text"],
                grade["unit"],
                grade["species"],
            )
        )
    for address, parts in groups.items():
        if len({x[0] for x in parts}) >= 2 and len(parts) == len({x[0] for x in parts}):
            yield address, digest(as_json(sorted(parts)))


def extended_pairs(records, subjects, reports, survey, changes):
    targets = set().union(*reports.values())
    lookup = defaultdict(list)
    for h, rec in sorted(records.items()):
        if not subjects[h] & targets:
            continue
        for (pg, line), signature in column_signatures(h, rec, survey, changes):
            lookup[signature].append((h, pg, line))
    for signature, group in lookup.items():
        for h, pg, line in group:
            for other, page, caption in group:
                if h == other:
                    continue
                for pid in sorted(reports.get(h, set()) & subjects[other]):
                    yield (
                        (pid, h, other),
                        dict(
                            via="classified panel",
                            page=pg,
                            line=line,
                            original_page=page,
                            original_line=caption,
                            signature=signature,
                        ),
                    )


def local_filter(key, clue, index, owners, records, cases):
    """Remove chronological and subject mismatches before entering the retrieval queue."""
    pid, h, other = key
    day = records[other]["clock"]["day"]
    upper = records[h]["clock"]["day"] or records[h]["clock"]["by"]
    if not upper or (day or clue.get("day") or records[other]["clock"]["by"] or upper) >= upper:
        return "no prior publication"
    if records[other]["clock"]["conflict"] or records[h]["clock"]["conflict"]:
        return "date conflict"
    if pid not in owners[h] or owners[other] and pid not in owners[other]:
        return "registration mismatch"
    local = {p for p, pages in index[h]["aliases"].items() if clue["page"] in pages}
    if local and pid not in local:
        return "another local project"
    if pid in cases and local != {pid}:
        return "unclear local subject"
    if "original_page" in clue:
        ref = {p for p, pages in index[other]["aliases"].items() if clue["original_page"] in pages}
        if ref and pid not in ref:
            return "another original panel"
    return None


def discover(board, cases, index, survey, records, owners, subjects, patterns, projects, timing, jobs, reader):
    """Freeze both retrieval runs before opening the independent reference bindings."""
    reports = reports_for(board, cases, index, owners)

    @lru_cache(None)
    def mentions(h):
        def read():
            return evidence.dated_mentions(survey.pages(h))

        return jobs.run("estimate_dates", [RULE, reader, h], read)[0] if jobs else read()

    start = perf_counter()
    before = {k: v for k, v in printed_pairs(records) if k[0] in reports.get(k[1], ())}
    timing["printed"] = perf_counter() - start
    dates = dict(date_links(records, subjects, reports, mentions))
    timing["dated"] = perf_counter() - start
    changes = []
    extra = {k: v for k, v in registry.search_aliases(projects, patterns).items() if v is not patterns[k]}
    lookup_key = digest(as_json(sorted((pid, pat.pattern, pat.flags) for pid,pat in extra.items())))
    extended, searchable = {}, {}
    for h, rec in sorted(records.items()):
        clock = rec["clock"]
        lead = clock["lead"] if not clock["conflict"] else None
        if lead and not clock["day"] and clock["by"] and lead["day"] <= clock["by"]:
            rec = dict(rec, clock=dict(clock, day=lead["day"]), cover_only=True)
        extended[h] = rec
        def cover_aliases(h=h):
            pages = survey.pages(h)[:3]
            return sorted(pid for pid, pat in extra.items() if any(pat.search(text) for text in pages))

        aliases = (jobs.run("estimate_covers", [RULE, reader, h, lookup_key], cover_aliases)[0]
                   if jobs else cover_aliases())
        searchable[h] = subjects[h] | set(aliases)
    improved = dict(date_links(extended, searchable, reports, mentions))
    classified = dict(extended_pairs(records, searchable, reports, survey, changes))
    broad = before | improved | classified
    scoped, rejected = {}, {}
    for key, clue in broad.items():
        reason = local_filter(key, clue, index, owners, records, cases)
        if reason:
            rejected[key] = reason
        else:
            scoped[key] = clue
    timing["scoped"] = perf_counter() - start
    return dict(before=before, first=before | dates, broad=broad, after=scoped), changes, rejected


def rank_key(item, records):
    """Prefer a cited day and publisher-dated issue. Ties are retrieval order, never a selection."""
    (_, _, h), clue = item
    clock = records[h]["clock"]
    return ("day" not in clue, not bool(clock["exact"]), clock["day"] or "9999", h)


def shortlist(pairs, records):
    ranked = defaultdict(list)
    for key, hint in sorted(pairs.items(), key=lambda pair: rank_key(pair, records)):
        ranked[key[:2]].append(key[2])
    return ranked


def labelled_pairs(board):
    """Retrospective labels from a sealed display, not available to discovery."""
    for project in board["projects"]:
        pid = project["project_id"]
        for field, cell in project["cells"].items():
            for entry in cell["entries"]:
                source = entry["evidence"]
                parent = source.get("metadata", {}).get("original_resource_release")
                if parent and parent["sha256"] != source["sha256"]:
                    yield (pid, source["sha256"], parent["sha256"]), field, entry


def compare(runs, board, records):
    labels = {key for key, _, _ in labelled_pairs(board)}
    results = {}
    for name, pairs in runs.items():
        rank = shortlist(pairs, records)
        hits = labels.intersection(pairs)
        top = {key for key in hits if rank[key[:2]][0] == key[2]}
        results[name] = dict(
            directed_candidates=len(pairs),
            labels=len(labels),
            found=len(hits),
            missed=len(labels - hits),
            top_one=len(top),
            known_other_rank=len(hits - top),
            unlabelled=len(pairs) - len(hits),
            recall=len(hits) / len(labels) if labels else None,
            missing=sorted(labels - hits),
            unlabelled_precision="UNMEASURED",
        )
    return results


def physical_proof(survey, evidence_row):
    if not matches_edition_passage(survey, evidence_row):
        raise ValueError("edition proof lost its physical witness")
    return {k: evidence_row[k] for k in ("sha256", "page", "locator", "quote", "published_at")}


def approved_origin(survey, item, cutoff):
    """Only replay existing evidence. A reference hit never becomes a C-24 approval."""
    source = item["evidence"]
    meta = source["metadata"]
    parent = meta["original_resource_release"]
    original = meta.get("original_temporal_decision") or parent["metadata"].get("temporal_decision")
    if not original:
        return None
    decision = TemporalDecision(**original)
    if (
        decision.source_sha256 != parent["sha256"]
        or decision.cutoff > cutoff
        or decision.publication_date != parent["published_at"]
        or not publication_bound(decision, cutoff)
    ):
        raise ValueError("unbound archived publication")
    clocks = list(eligible_captures(survey, source["sha256"], cutoff))
    if not clocks or not list(eligible_captures(survey, parent["sha256"], cutoff)):
        raise ValueError("no eligible capture of both editions")
    published = source["published_at"]
    if published and not parent["published_at"] < published <= cutoff:
        raise ValueError("original must precede the restatement")
    return dict(
        primary=physical_proof(survey, parent),
        reported=physical_proof(survey, source),
        original_clock=decision.decision_id,
        clock=meta.get("temporal_decision_id"),
        rule=meta["rule"],
        effective=decision.effective_date,
        upper_bound=decision.publication_date if not decision.effective_date else None,
    )


def replay_class_pair(pid, project, item, survey, proof, profile):
    from au_ree_v3.census_class_section_resources import read_reaffirmed_contained_subtotal

    cells = project["cells"]
    (scope,) = [e for e in cells["mre_scope"]["entries"] if e["statement_id"] == item["statement_id"]]
    (cutoff,) = [e for e in cells["mre_cutoff"]["entries"] if e["statement_id"] == item["statement_id"]]
    level = (cutoff["raw_value"], cutoff["raw_unit"], cutoff["evidence"]["metadata"]["cutoff_analyte"])
    before, after = [survey.document(proof[k]["sha256"]) for k in ("primary", "reported")]
    if (
        before.source_sha256 != profile["original"]["source_sha256"]
        or after.source_sha256 != profile["restatement"]["source_sha256"]
        or profile["project_id"] != pid
        or profile["scope"] != scope["scope"]
    ):
        raise ValueError("classified pair is outside its bound scope")
    mass, _, _, _, detail = read_reaffirmed_contained_subtotal(
        before, after, profile, scope["evidence"], level
    )
    if mass != item["value"] or item["unit"] != "kt":
        raise ValueError("different class subtotal")
    original = detail["original_evidence"]["class_rows"]
    later = detail["restatement_class_rows"]
    classes = sorted(later)
    # The existing reader has already proved dry basis, ore units and the TREO definition on both pages.
    shared = dict(
        project=pid,
        scope=scope["scope"],
        material="ore",
        denominator="dry",
        chemistry="TREO",
        cutoff=level,
        class_partition=classes,
        eligible=True,
    )
    base = dict(
        shared,
        **proof["primary"],
        primary=True,
        effective=proof["effective"],
        published=proof["primary"]["published_at"],
        values=[
            [original[label]["quantities"][role]["value"]["text"] for role in ("ore_mt", "grade")]
            for label in classes
        ],
    )
    current = dict(
        shared,
        **proof["reported"],
        published=proof["reported"]["published_at"],
        values=[[later[label][role]["text"] for role in ("ore_mt", "grade")] for label in classes],
    )
    relation = edition_relation(base, current, direct_reference=True)
    if relation != "restatement":
        raise ValueError("replayed classifications disagree")
    return dict(
        relation=relation,
        original=base,
        report=current,
        citation=detail["restatement_citation"],
        mass_kt=mass,
        original_basis=detail["original_evidence"]["material_witness"],
        report_basis=detail["material_witness"],
    )


def relationship(pid, report, original, relation, anchor, *, estimate=None, fields=(), statement=None):
    witness = digest(as_json(anchor))
    subject = statement or bindings.identity(RULE, pid, report)
    destination = estimate or bindings.identity(RULE, pid, original)
    link = EntityRelationship(
        relationship_id=bindings.identity(RULE, subject, destination, relation, witness),
        subject_id=subject,
        object_id=destination,
        relation=relation,
        anchor_id=witness,
    )
    return dict(
        link=asdict(link),
        project=pid,
        report=report,
        original=original,
        anchor=anchor,
        estimate=estimate,
        fields=sorted(fields),
        projection_allowed=False,
    )


def recover_links(board, survey, pairs):
    """Replay archived decisions separately from the blind search and preserve their original IDs."""
    config = json.loads((ROOT / "config/research_profiles/census_reported_group_lanes_v1.json").read_bytes())
    profiles = config["reaffirmed_contained_subtotals"]
    projects = {p["project_id"]: p for p in board["projects"]}
    matched = defaultdict(list)
    for key, field, item in labelled_pairs(board):
        matched[key].append((field, item))
    for key, entries in sorted(matched.items()):
        pid, h, parent = key
        anchor = dict(search=pairs.get(key), fields={})
        proof = None
        for field, item in entries:
            row = approved_origin(survey, item, board["cutoff"])
            if row:
                proof = row
                anchor["fields"][field] = dict(statement_id=item["statement_id"], **row)
            else:
                physical_proof(survey, item["evidence"])
        if not proof:
            continue
        name = entries[0][1]["scope"]
        scope = ResourceScope(scope_id=bindings.identity(RULE, pid, name), project_id=pid, name=name)
        origin = edition_statement_id(scope, parent, proof["effective"], proof["primary"]["published_at"])
        estimate = bindings.identity(RULE, "origin", pid, origin)
        relation = "archived citation"
        for profile in profiles:
            if (
                profile["project_id"],
                profile["restatement"]["source_sha256"],
                profile["original"]["source_sha256"],
            ) == key:
                (entry,) = [item for field, item in entries if field == "mi_treo_kt"]
                anchor["recalculation"] = replay_class_pair(
                    pid, projects[pid], entry, survey, proof, profile
                )
                relation = "restatement"
        anchor.update(origin_statement=origin, scope=asdict(scope))
        report_id = entries[0][1]["statement_id"] or edition_statement_id(
            scope, h, None, proof["reported"]["published_at"]
        )
        yield relationship(
            pid, h, parent, relation, anchor, estimate=estimate, fields=anchor["fields"], statement=report_id
        )


def panel_conflicts(board, survey, records, patterns):
    """Locate incompatible class partitions even in another report of the same company."""
    for project in board["projects"]:
        pid = project["project_id"]
        exclusion = project["cells"]["mi_treo_grade"].get("applicability_evidence") or {}
        if exclusion.get("category") != "INFERRED_ONLY":
            continue
        current = exclusion["sha256"]
        if not survey.witness(current, exclusion["page"], exclusion["declaration"]["quote"]):
            raise ValueError("classification witness not in the selected report")
        for h, rec in sorted(records.items()):
            if current == h:
                continue
            for row in rec["rows"]:
                if not (
                    re.match(r"(?i)^\s*(?:measured|indicated|M\s*&\s*I)\b", row["quote"])
                    and patterns[pid].search(row["title"])
                    and bindings.named_subject(row["title"], patterns) == [pid]
                ):
                    continue
                pg = row["page"]
                if not all(survey.witness(h, pg, row[k]) for k in ("title", "quote")):
                    raise ValueError("missing class conflict witness")
                yield relationship(
                    pid,
                    current,
                    h,
                    "incompatible classification",
                    dict(
                        selected=dict(
                            page=exclusion["page"],
                            **{k: v for k, v in exclusion["declaration"].items() if k in ("line", "quote")},
                        ),
                        other={k: row[k] for k in ("page", "title", "quote", "line")},
                    ),
                    fields=["mi_treo_grade"],
                )


def panel_subjects(board, survey, patterns):
    """Index selected physical titles without inheriting the issuer's other portfolio projects."""
    for project in board["projects"]:
        pid = project["project_id"]
        for item in project["cells"]["mre_scope"]["entries"]:
            src = item["evidence"]
            if bindings.named_subject(src["quote"], patterns) != [pid]:
                continue
            h = src["sha256"]
            if h not in survey.editions or not survey.witness(h, src["page"], src["quote"]):
                continue
            anchor = dict(physical_proof(survey, src), original_id=item["statement_id"])
            title_id = bindings.identity(RULE, h, src["page"], src["locator"])
            yield relationship(pid, h, None, "named panel", anchor, fields=["mre_scope"], statement=title_id)


def subject_control(board, index, records, owners, patterns, projects, survey):
    """Audit repeated names. Keep the issuer context from the actual edition, not its incoming URL."""
    for pid, documents in scope_sources(board).items():
        for h in sorted(documents):
            if h not in records:
                continue
            for pos in index[h]["aliases"].get(pid, ()):
                page = survey.pages(h)[pos - 1]
                for row in feedback.scope_passages(page, patterns[pid], pos):
                    labels = registry.documentary_subjects(row["quote"], patterns, owners[h], projects)
                    for other, label in labels.items():
                        if label == "other issuer":
                            yield dict(source=h, registered=pid, excluded=other, page=pos, line=row["line"])


def period_conflicts(pairs, survey, patterns, cutoff):
    """Search entire registered documents. A single incompatible period can veto a proposed transfer."""
    from research.census_recovery.statement_panels import period_anchors
    from research.census_recovery.statement_review import distinct_periods, eligibility

    @lru_cache(maxsize=None)
    def numbered(pid, h):
        pages = survey.pages(h)
        if not any(eligibility(e, pid, h, cutoff) for e in survey.editions[h]):
            return []
        return [dict(sha256=h, **anchor) for n, text in enumerate(pages, 1) if patterns[pid].search(text)
                for anchor in period_anchors(pages, n, patterns, pid, cutoff)]

    for pid, report, original in sorted(set(pairs)):
        found = [numbered(pid, h) for h in (original, report)]
        if not all(found):
            continue
        if all(len(rows) == 1 for rows in found):
            proof = distinct_periods(
                survey, patterns, pid, (original, found[0][0]["page"]), (report, found[1][0]["page"]), cutoff
            )
        elif {x["period"] for x in found[0]}.isdisjoint(x["period"] for x in found[1]):
            # Summary and detailed tables can repeat a month. Preserve all witnesses,
            # and never choose one of them as the owner of another table's quantities.
            proof = dict(tables=found[0] + found[1], transfer_allowed=False)
        else:
            continue
        if proof:
            yield relationship(pid, report, original, "different table periods", proof)


def review_edges(board, records, pairs, survey, patterns):
    verified = list(recover_links(board, survey, pairs))
    exclusions = list(panel_conflicts(board, survey, records, patterns))
    confirmed = {(x["project"], x["report"], x["original"]) for x in verified}
    yield from verified
    yield from exclusions
    yield from panel_subjects(board, survey, patterns)
    for blocked in period_conflicts(set(pairs) - confirmed, survey, patterns, board["cutoff"]):
        confirmed.add((blocked["project"], blocked["report"], blocked["original"]))
        yield blocked
    for key, clue in sorted(pairs.items()):
        if key not in confirmed:
            yield relationship(*key, "retrieval only", clue)


def verified_search(root, receipt_path, cache_root=None, jobs=None):
    from descriptive_evidence import PROJECTS, names

    receipt, ledger = frozen_scope(receipt_path)
    with using_pdf_parse_cache(cache_root) if cache_root else nullcontext() as cache:
        state, board, index, corpus, survey = verified_inventory(root)
    if (
        state["candidate"] != receipt["candidate_id"]
        or state["inputs"] != receipt["engineering"]["delivery"]["inputs"]
        or board["cutoff"] != receipt["cutoff"]
    ):
        raise ValueError("candidate is not the approved retrieval baseline")
    cases = {v["project_id"]: v for v in ledger["cells"] if v["column_id"] == "mre_scope"}
    patterns = {pid: names(pid) for pid in PROJECTS}
    records = verified_document_records(corpus, index, survey.cas)
    owners, subjects = document_subjects(survey, index, board["cutoff"])
    timings = {}
    reader = [corpus["reconstruction"]["reader"], corpus["index_version"]]
    runs, changes, rejected = discover(
        board, cases, index, survey, records, owners, subjects, patterns, PROJECTS, timings, jobs, reader
    )
    after = runs["after"]
    cohort = []
    roster = digest(as_json(sorted((pid, pat.pattern, pat.flags, PROJECTS[pid].listing_code)
                                   for pid, pat in patterns.items())))
    for pid, case in sorted(cases.items()):
        gaps = historical_routes(case, survey, index)
        def evaluate(pid=pid, case=case, gaps=gaps):
            return read_case(pid, case, index, survey, owners, patterns, PROJECTS, records, gaps)

        dependencies = feedback.scope_inputs(case, index, records, owners, gaps, roster, reader, board["cutoff"], RULE)
        c = jobs.run("estimate_context", dependencies, evaluate)[0] if jobs else evaluate()
        cohort.append(c)
        c["project_name"] = PROJECTS[c["project"]].name
        c["issuer"] = PROJECTS[c["project"]].listing_code
        c["references"] = sum(k[0] == c["project"] for k in after)
        c["rejected"] = Counter(reason for k, reason in rejected.items() if k[0] == c["project"])
    targets = audit_targets(cases, after, survey, records, patterns, corpus)
    by_url = defaultdict(set)
    for h, editions in survey.editions.items():
        for e in editions:
            by_url[e["url"]].add(h)
    archives = {(c["project"], url): by_url[url] for c in cohort
                for gap in c["historical_gaps"].values() for url in gap["routes"]}
    targets["inventory"] = list(original_inventory(survey, patterns, board["cutoff"], targets["checked"], archives, cases))
    prior = {(doc["project"], doc["sha256"]) for doc in targets["inventory"]}
    targets["related_sections"] = list(related_sections(
        survey, index, cases, records, PROJECTS, patterns, owners, prior
    ))
    for c in cohort:
        c["section_followup"] = Counter(
            section["reason"] for doc in targets["related_sections"] if doc["project"] == c["project"]
            for section in doc["sections"]
        )
        c["source_followup"] = Counter(
            row["excluded"] or row["next_search"] for row in targets["inventory"] if row["project"] == c["project"]
        )
        decisions = [item for item in targets["checked"] if item["project"] == c["project"]]
        c["reference_checks"] = Counter(item["clause_reason"] for item in decisions)
        if not decisions:
            c["unresolved"] = "no locally attributable original link"
        elif any(item["named_table_rows"] for item in decisions):
            c["unresolved"] = "verify estimate, cutoff and basis against named class row"
        else:
            c["unresolved"] = "no named original class row"
    labels = compare(runs, board, records)
    labels["filtered"] = Counter(rejected.values())
    edges = list(review_edges(board, records, after, survey, patterns))
    for row in edges:
        project = PROJECTS[row["project"]]
        row.update(
            issuer=project.listing_code,
            project_name=project.name,
            edition_days={h: records[h]["clock"]["day"] for h in (row["report"], row["original"]) if h},
            rule=RULE,
        )
    controls = list(subject_control(board, index, records, owners, patterns, PROJECTS, survey))
    with closing(sqlite3.connect(":memory:")) as db:
        bindings.index_estimate_links(db, edges)
        bindings.index_estimate_links(db, edges)
        rows = bindings.estimate_history(db)
        if len(rows) != len(edges):
            raise ValueError("unstable occurrence identity")
    payload = dict(
        schema=RULE,
        inputs=state["inputs"],
        candidate=state["candidate"],
        cutoff=board["cutoff"],
        evaluation=labels,
        cohort=cohort,
        links=rows,
        corrections=changes,
        controls=controls,
        inventory=dict(documents=len(records), pages=sum(row["pages"] for row in index.values())),
        target_review=targets,
        projection_allowed=False,
    )
    return payload, cache.statistics() if cache else {}, timings


def target_reason(anchor, candidate, pid, patterns):
    """Local checks cannot infer an estimate from a generic reference list."""
    quote = anchor.get("quote", "")
    if not quote or bindings.named_subject(quote, patterns) != [pid]:
        return "no unique local name"
    # A date list often names several deposits. Do not assign all dates to the same one.
    if len(set(evidence.DAY.findall(quote))) != 1:
        return "multiple dates in passage"
    if "trial" in candidate or "non resource" in candidate:
        return "test or exploration"
    if "chemical" not in candidate:
        return "no REE chemistry in citation"
    if "classification" not in candidate or "amount" not in candidate:
        return "no classified quantity in citation"
    return "requires original classification and scope"


def audit_targets(cases, candidates, survey, records, patterns, corpus):
    """Reread each original. Discover missing public references without fetching a new edition."""
    from descriptive_evidence import PROJECTS
    from research.census_recovery.disclosure_targets import citation_history, cited_dates

    routes, restricted = citation_history(corpus, survey.cas)
    archive = cited_dates(routes, survey.cas)
    reviewed, missing, excluded = [], {}, {}
    for (pid, h, origin), clue in sorted(candidates.items()):
        if pid not in cases:
            continue
        text = clue.get("quote", "")
        if text and not survey.witness(h, clue["page"], text):
            raise ValueError("missing dated passage")
        markers = feedback.context_markers(text)
        reason = target_reason(clue, markers, pid, patterns)
        clause = clue.get("clause", "")
        localized = (
            "financial period"
            if evidence.financial_period(clue)
            else target_reason({"quote": clause}, feedback.context_markers(clause), pid, patterns)
        )
        original = records[origin]
        named = []
        for row in original["rows"]:
            if bindings.named_subject(row["title"], patterns) != [pid]:
                continue
            if not survey.witness(origin, row["page"], row["quote"]):
                raise ValueError("original classification moved")
            named.append(
                dict(
                    page=row["page"],
                    caption=row["title"],
                    row=row["quote"],
                    roles=feedback.context_markers(row["title"] + " " + row["quote"]),
                )
            )
        reviewed.append(
            dict(
                project=pid,
                report=h,
                origin=origin,
                reported_fields=markers,
                reason=reason,
                origin_day=original["clock"]["day"],
                named_table_rows=named,
                clause_reason=localized,
                original_record=original["checkpoint"],
                projection_allowed=False,
            )
        )
    for c in cases.values():
        pid = c["project_id"]
        for item in c["scope_search"]["cases"]:
            h = item["sha256"]
            for pg in item["pages"]:
                page = survey.pages(h)[pg - 1]
                for day, match in evidence.dated_mentions([page]).items():
                    if (
                        day > corpus["cutoff"]
                        or bindings.named_subject(match["quote"], patterns) != [pid]
                        or len(set(evidence.DAY.findall(match["quote"]))) != 1
                    ):
                        continue
                    code = PROJECTS[pid].listing_code
                    key = pid, day
                    refs = [
                        dict(index=idx, title=title, url=url, attempted=url in routes)
                        for url, title, idx in archive.get((code, day), ())
                        if patterns[pid].search(title)
                    ]
                    local = match["clause"]
                    target = dict(
                        project=pid,
                        day=day,
                        issuer=code,
                        sha256=h,
                        page=pg,
                        quote=match["quote"],
                        clause=local,
                        index_matches=refs,
                    )
                    if evidence.financial_period(match):
                        target["excluded"] = "financial period"
                    elif bindings.named_subject(local, patterns) != [pid] or not evidence.ESTIMATE.search(local):
                        target["excluded"] = "different clause"
                    if "excluded" not in target:
                        missing.setdefault(key, target)
                    else:
                        excluded.setdefault(key, target)
    return dict(
        checked=reviewed,
        citation_targets=list(missing.values()),
        indexed_dates=len(archive),
        nearby_only=[v for k, v in excluded.items() if k not in missing],
        archived_routes=len(routes),
        restrictions=len(restricted),
        new_requests=0,
    )


def lookup(path, fingerprint, **filters):
    raw = path.read_bytes()
    if digest(raw) != fingerprint:
        raise ValueError("unexpected estimate review hash")
    snapshot = (
        json.loads(gzip.decompress(raw)) if raw.startswith(b"\x1f\x8b") else json.loads(raw)["evidence"]
    )
    if snapshot["schema"] != RULE or snapshot["projection_allowed"] is not False:
        raise ValueError("unexpected estimate review type")
    with closing(sqlite3.connect(":memory:")) as db:
        bindings.index_estimate_links(db, snapshot["links"])
        return bindings.estimate_history(db, **filters)


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--lookup", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--source")
    parser.add_argument("--project")
    parser.add_argument("--estimate")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--cache-root", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--resume-root", type=Path)
    args = parser.parse_args()
    if args.lookup:
        if not args.sha256 or not any((args.project, args.estimate, args.source)):
            parser.error("Specify --sha256 and at least one of --project, --estimate or --source")
        rows = lookup(
            args.lookup, args.sha256, source=args.source, project=args.project, estimate=args.estimate
        )
        print(as_json(rows).decode())
        return
    if not args.snapshot or not args.workspace or not args.out:
        parser.error("Specify --workspace --snapshot --out")
    started = perf_counter()
    jobs = None
    if args.resume_root:
        from research.census_recovery.resume import Checkpoints

        if args.resume_root.resolve().is_relative_to(args.workspace.resolve()):
            parser.error("Checkpoints require a separate scratch workspace")
        jobs = Checkpoints(args.resume_root)
    data, stats, times = verified_search(args.workspace, args.snapshot, args.cache_root, jobs)
    raw = gzip.compress(as_json(data), mtime=0)
    with args.out.open("xb") as f:
        f.write(raw)
    print(
        json.dumps(
            dict(
                sha256=digest(raw),
                paths=times,
                elapsed=perf_counter() - started,
                cache=stats,
                resume=jobs.stats if jobs else {},
                cohorts=len(data["cohort"]),
                links=Counter(x["link"]["relation"] for x in data["links"]),
            )
        )
    )


if __name__ == "__main__":
    main()
