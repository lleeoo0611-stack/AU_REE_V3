"""Revisit upstream estimate gaps, keeping catalogue leads separate from scoped statements."""

from collections import Counter, defaultdict
from pathlib import Path
import re
import os
import resource
import time

import pymupdf
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_binding_resources import BlankPageOCR
from au_ree_v3.census_resource_review import assess_mre
from au_ree_v3.contracts.temporal import TemporalDecision
from archive_inventory import verified_documents, predecessor, fresh_editions, U
from disclosure_catalogues import bindings, pat
from disclosure_positions import REE, RES
from disclosure_review import model
from projection import project
import inputs as z

ROOT = Path(os.getenv("V", U))
OUT = ROOT / "scope"
TONNES = re.compile(r"(?:\d[\d.,]*\s*(?:Mt|kt|million tonnes|tonnes)|tonnage|\(Mt\))\b", re.I)


def image_context(store):
    """Inspect the old unreadable terminal pages. Nonempty pixels do not prove a table."""
    unreadable = defaultdict(set)
    for i, by_sha in z.read(z.W / "disclosure/positioned.json.gz").items():
        for h, items in by_sha.items():
            if len(h) != 64:
                continue
            unreadable[h, i].update(r["page"] for r in items if r.get("why") == "OCR_UNREADABLE")
    for h, pages in z.read(z.W / "forecast/images.json").items():
        for n, x in pages.items():
            if x["page_role"] == "UNREADABLE_IMAGE":
                for ed in z.survey.editions[h]:
                    for i in ed["project_ids"]:
                        unreadable[h, i].add(int(n))
    for (h, i), ns in sorted(unreadable.items()):
        if not ns:
            continue
        with pymupdf.open(stream=store.read(h), filetype="pdf") as source:
            for n in sorted(ns):
                page = source[n - 1]
                spans = page.get_texttrace()
                inside = [x for x in spans if page.rect.intersects(pymupdf.Rect(x["bbox"]))]
                refs = {x[0] for x in page.get_images()}
                repeat = [
                    p.number + 1
                    for p in source
                    if refs and p.number != n - 1 and refs <= {row[0] for row in p.get_images()}
                ]
                yield dict(
                    sha256=h,
                    project_id=i,
                    page=n,
                    pages=len(source),
                    spans=len(spans),
                    visible_boxes=len(inside),
                    vector_paths=len(page.get_drawings()),
                    image_objects=len(refs),
                    other_pages_with_same_objects=repeat,
                )


def search(survey, docs, pending):
    counts, hits = {}, defaultdict(list)
    # The word index only reduces the number of alias checks; existing patterns establish the lead.
    token_index = defaultdict(set)
    for i in pending:
        for t in bindings[i]["names"] + bindings[i]["tenements"]:
            if len(t) > 2:
                token_index[re.search(r"[A-Za-z0-9]+", t)[0].lower()].add(i)
    for h in sorted(docs):
        pages = survey.pages(h)
        counts[h] = dict(pages=len(pages), nonblank=sum(bool(p.strip()) for p in pages))
        for n, text in enumerate(pages, 1):
            words = set(re.findall(r"[a-z0-9]+", text.lower()))
            possible = set().union(*(token_index[w] for w in words & token_index.keys()))
            for i in sorted(possible):
                if not (m := pat[i].search(text)):
                    continue
                area = text[max(0, m.start() - 110) : m.end() + 130]
                hits[i].append(
                    dict(
                        sha256=h,
                        page=n,
                        alias=m[0],
                        context=" ".join(area.split()),
                        resource=bool(RES.search(text)),
                        rare_earth=bool(REE.search(text)),
                        tonnage=bool(TONNES.search(text)),
                    )
                )
    z.save(OUT / "pages.json", counts)
    z.save(OUT / "leads.json", hits)
    return hits, counts


def run(cache):
    t = time.monotonic()
    docs = verified_documents() if ROOT == U else {e["sha256"]: e for e in fresh_editions(ROOT)}
    survey = z.CensusSourceSurvey(list(docs.values()), ROOT / "cas")
    parent = project(predecessor(ROOT))
    pending = sorted(
        i
        for i in bindings
        if parent[i]["cells"]["mre_scope"]["status"] in {"NO_MRE_IN_REVIEWED_SOURCES", "NEEDS_VERIFICATION"}
    )
    leads, counts = search(survey, docs, pending)
    ocr = BlankPageOCR(survey, model, None, cache=cache)
    stats = Counter()
    findings = []
    for i in pending:
        items = leads[i]
        eligible = sorted(
            {r["sha256"] for r in items if r["resource"] and r["rare_earth"] and r["tonnage"]}
        )
        checks = {}
        for h in eligible:
            ed = docs[h]
            clocks = {ed["receipt_sha256"]: TemporalDecision(**ed["temporal_decision"])}
            decision = assess_mre(
                z.registry[i], {h: ed}, survey, ocr, z.registry, clocks, z.board["cutoff"], set()
            )
            checks[h] = decision
            stats["pair_reviews"] += 1
            stats["candidates"] += len(decision["candidates"])
            stats["ambiguous"] += len(decision["ambiguous"])
        z.save(OUT / f"{i}.json", checks)
        note = (
            f"增查 {len(docs)} 份封存 PDF 文字層，別名或權號落在 {len(items)} 頁。"
            f"同頁兼有資源詞、稀土與噸量訊號的 {len(checks)} 份再經資源判定。"
            "不以搜尋未命中推定無資源。"
        )
        findings.append(
            dict(
                project_id=i,
                column_id="mre_scope",
                reason=note,
                evidence=dict(
                    leads=items,
                    reviewed=eligible,
                    summary=Counter({h: len(d["candidates"]) for h, d in checks.items()}),
                ),
            )
        )
    stats.update(
        documents=len(docs),
        pages=sum(x["pages"] for x in counts.values()),
        nonblank=sum(x["nonblank"] for x in counts.values()),
        projects=len(pending),
        matching_projects=sum(bool(rows) for rows in leads.values()),
        seconds=time.monotonic() - t,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(OUT / "findings.json", findings)
    z.save(OUT / "metrics.json", stats)
    if ROOT == U:
        z.save(OUT / "terminal_pages.json", list(image_context(survey.cas)))
    print(stats)


def resolve_mentions(folder=OUT):
    """A prefix in another registered name cannot identify an estimate for the shorter name."""
    from au_ree_v3.issuer_status import index_scope_aliases

    def normalized(text):
        return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))

    aliases = {i: {normalized(s) for s in index_scope_aliases(q) if s} for i, q in z.registry.items()}
    decisions = []
    for path in sorted(folder.glob("AU-*.json")):
        pid = path.stem
        for h, assessment in z.read(path).items():
            for candidate in assessment["candidates"]:
                sample = candidate.get("context_quote") or candidate["quote"]
                text = " " + normalized(sample) + " "
                covers = sorted(
                    {
                        (j, t)
                        for j, group in aliases.items()
                        if j != pid
                        for t in group
                        if " " + t + " " in text and any(t.startswith(s + " ") for s in aliases[pid])
                    }
                )
                remaining = text
                for _, phrase in sorted(covers, key=lambda row: -len(row[1])):
                    remaining = remaining.replace(" " + phrase + " ", " ")
                other = sorted({j for j, _ in covers})
                excluded = len(other) == 1 and not any(" " + s + " " in remaining for s in aliases[pid])
                decisions.append(
                    dict(
                        requested=pid,
                        matched=other[0] if excluded else None,
                        alias_matches=covers,
                        sha256=h,
                        page=candidate["page"],
                        locator=candidate["locator"],
                        quote=sample,
                        role="OTHER_PROJECT" if excluded else "UNRESOLVED",
                    )
                )
    return decisions


def review_records(folder=OUT):
    """Retain ambiguous leads separately. No return from here can mint an MRE or nonapplicability."""
    collisions = resolve_mentions(folder)
    for row in z.read(folder / "findings.json"):
        pid = row["project_id"]
        items = z.read(folder / (pid + ".json"))
        pending = sum(len(r["ambiguous"]) for r in items.values())
        other = [r for r in collisions if r["requested"] == pid]
        row["evidence"].update(ambiguous=pending, candidates=other)
        if pending:
            row["reason"] += f" 仍有 {pending} 個語境未確定的片段。"
        if other:
            by_target = Counter(r["matched"] for r in other)
            for j, n in by_target.items():
                row["reason"] += (
                    f" {n} 筆屬另一登錄案 {z.registry[j].name}。" if j else f" {n} 筆仍缺範圍判定。"
                )
        yield row


if __name__ == "__main__":
    with using_pdf_parse_cache(ROOT / "views") as cache:
        run(cache)


def window_clock(ed, store, cutoff):
    """Reprove an undated filing's upper bound for this window from its own exact response."""
    from archive_inventory import ZONE, evaluate_temporal
    from au_ree_v3.sources import CAPTURE_SCHEMA, validate_capture_proof

    old = TemporalDecision(**ed["temporal_decision"])
    if old.cutoff == cutoff or ed["publication_date"] or old.reported_publication_date:
        return old
    ref = ed["receipt_sha256"]
    import json
    event = json.loads(store.read(ref))
    if not isinstance(event, dict) or event.get("schema") != CAPTURE_SCHEMA:
        return old  # Unsupported receipt formats cannot supply a new time bound.
    proof = validate_capture_proof(store, ref, ed["sha256"], ZONE)
    return evaluate_temporal(source_sha256=ed["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                             acquired_at=event["acquired_at"], evidence=(proof,))


def current_review(pid, scope, index, view, cutoff, jobs, revision):
    """Refresh the rolling display audit. Keep predecessor leads outside the dated window."""
    from au_ree_v3.census_display_standard import edition_index
    from au_ree_v3.census_resource_window import audit_mre_window

    docs = []
    for h, ed in sorted(scope.items()):
        td = ed["temporal_decision"]
        if td["status"] != "ELIGIBLE" or td["cutoff"] > cutoff or td["source_sha256"] != h:
            raise ValueError("invalid source clock")
        if ed.get("integrity", "EXACT_SHA") != "EXACT_SHA" or not view.cas.read(h):
            raise ValueError("missing PDF")
        # Older inventories lack convenience fields. A title or URL never supplies a date.
        docs.append(dict(ed, integrity="EXACT_SHA", source_key=ed.get("source_key", h),
                         publication_date=ed.get("publication_date") or td.get("publication_date")))
    _, publications = edition_index(dict(editions=docs, cutoff=cutoff))
    notices = {}
    for h in sorted(scope):
        clock = getattr(view, "reconstruction", {}).get(h, {}).get("clock")
        if not clock or (pid, h) in publications or not clock["day"] or not clock["cover"]:
            continue
        if not all(view.witness(h, 1, clock["cover"][k]) for k in ("release", "quote")):
            raise ValueError("publication cover lost")
        notices[h] = clock["cover"]
        publications[pid, h] = clock["day"]
    qualified = {e.get("display_temporal_key", e["receipt_sha256"]): window_clock(e, view.cas, cutoff)
                 for e in docs}
    profile = z.read(Path(__file__).resolve().parents[2] / "config/research_profiles/census_resource_scope_sections_v1.json")
    ids = [[e["sha256"], e["receipt_sha256"], e["temporal_decision"]["decision_id"]] for e in docs]
    window, ref = jobs.run(
        "resource_window", [pid, cutoff, revision, ids, notices],
        lambda: audit_mre_window(docs, publications, view, pid, cutoff, registry=z.registry,
                                 scope_profile=profile, qualified=qualified),
    )
    if notices:
        window = dict(window, cover_notices=notices)
    # Search the full eligible index, including earlier editions and unassigned
    # references. An alias in an issuer's portfolio grants no selection rights.
    mentioned = {}
    for h, record in index.items():
        aliases = record["aliases"].get(pid)
        if aliases and record["roles"].get("statement"):
            pages = sorted(set(aliases).intersection(record["roles"]["statement"]))
            mentioned[h] = dict(local=pages, registered=h in scope, statement=record["roles"]["statement"])
    return dict(reference=ref, window=window, leads=mentioned)
