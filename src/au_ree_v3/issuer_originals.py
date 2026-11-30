"""Capture and reread scoped issuer disclosures inside the research window."""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime
from hashlib import sha256
import json
import re

from .contracts import canonical_json
from .documents import DocumentCache, DocumentError
from .issuer_publication import (
    archive_index_url, current_window_start, file_url, index_url, is_dated_asx_pdf,
    parse_archive_index, parse_index, select_latest,
)
from .issuer_status import bind_index_scope, index_scope_aliases
from .registry import load_profile, load_registry
from .sources import (
    ContentStore, HttpResult, IntegrityError, capture_source_annex, fetch_public, public_responses,
    validate_edition_proofs,
)


SCHEMA = "issuer-current-originals-pack-v1"
_INDEX_LIMIT = 5 * 1024 * 1024
_DOCUMENT_LIMIT = 64 * 1024 * 1024
_DISPLAY_LEGAL = re.compile(r"\s+(?:pty\.?\s+)?(?:limited|ltd\.?|nl|plc|inc\.?)$", re.I)
_TENEMENT = re.compile(r"(?<!\w)(?:EL|ML|RL|M|E|P)\s+\d+(?:/\d+)?(?!\w)", re.I)
_CODE = re.compile(r"(?<!\w)ASX\s*[:–-]\s*([A-Z0-9]{3,6})(?!\w)", re.I)
_REPORTS = {
    "ANNUAL_REPORT": re.compile(r"\bannual report\b", re.I),
    "QUARTERLY_ACTIVITIES": re.compile(r"\bquarterly\b.{0,32}\b(?:activities|activity|report)\b|\bappendix 5b\b", re.I),
    "RESOURCE_OR_RESERVE": re.compile(r"\b(?:mineral resource|ore reserve|resource estimate|maiden resource)", re.I),
}


def _write(path, value):
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")


def _lookup_store(content, prior, fetcher):
    def fetch(url, method, timeout, max_bytes):
        if prior is not None:
            row = prior.get(url)
            if row is None:
                raise IntegrityError(f"Replay lacks the recorded public request: {url}")
            body = content.read(row["sha256"]) if row["sha256"] else None
            if body is not None and len(body) != row["bytes"]:
                raise IntegrityError("Recorded response size differs from its exact bytes")
            return HttpResult(**{name: row[name] for name in HttpResult.__dataclass_fields__ if name != "payload"},
                              payload=body)
        return fetcher(url, method, timeout, max_bytes)
    return fetch


def _responses(urls, requests, content, fetch, workers, timeout, limit, restricted, *, offline=False):
    if not urls:
        return
    urls = list(dict.fromkeys(urls))
    plans = [{"url": url} for url in urls]
    replies = (fetch(url, "GET", timeout, limit) for url in urls) if offline else public_responses(
        plans, "GET", workers, timeout, limit, fetch, restricted_hosts=restricted)
    for url, response in zip(urls, replies, strict=True):
        row = {key: value for key, value in asdict(response).items() if key != "payload"}
        row["url"] = url
        row["sha256"] = content.put(response.payload) if response.payload is not None else None
        row["bytes"] = len(response.payload) if response.payload is not None else None
        requests[url] = row
        yield url, row, response


def _window(profile, value):
    return current_window_start(profile.research_cutoff) <= value <= profile.research_cutoff


def _phrase(term, text):
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.I)


def _categories(headline, projects=()):
    kinds = [name for name, pattern in _REPORTS.items() if pattern.search(headline)]
    if any(_phrase(alias, headline) for project in projects for alias in index_scope_aliases(project)):
        kinds.append("PROJECT_NAMED_ANNOUNCEMENT")
    return kinds


def _selected_index_rows(index, profile, projects):
    current = []
    for row in index["items"]:
        published = datetime.fromisoformat(row["date"]).astimezone(profile.timezone).date()
        if not _window(profile, published):
            continue
        if not row["documentKey"]:
            continue
        categories = _categories(row.get("headline", ""), projects)
        if categories:
            current.append((row, categories))
    latest, _reason = select_latest(index, profile.research_cutoff, profile.timezone)
    if latest is not None and all(row != latest for row, _ in current):
        current.append((latest, ["LATEST_INDEX_WITNESS"]))
    return current


def _archive_scope(raw, code, year, profile, projects):
    rows = parse_archive_index(raw, code, year)
    dates = [row["archive_day"] for row in rows]
    selected = []
    seen_periods = set()
    for row in rows:
        day = date.fromisoformat(row["archive_day"])
        if not _window(profile, day):
            continue
        accepted = []
        for category in _categories(row["headline"], projects):
            # Track the last reported activity per publication quarter. The actual
            # report's fiscal period is verified separately in the original.
            slot = (category, day.year, (day.month - 1) // 3) if category == "QUARTERLY_ACTIVITIES" else (category,)
            if category == "PROJECT_NAMED_ANNOUNCEMENT" or slot not in seen_periods:
                seen_periods.add(slot)
                accepted.append(category)
        if accepted:
            selected.append({**row, "categories": accepted, "access": "ARCHIVE_HEADLINE_ONLY"})
    return {
        "status": "OFFICIAL_ARCHIVE_ROWS_READ",
        "requested_calendar_year": year,
        "observed_first": min(dates, default=None),
        "observed_last": max(dates, default=None),
        "row_count": len(rows),
        "completeness": "NOT_ATTESTED_FOR_ABSENCE",
        "announcements": selected,
    }


def _collect_indexes(profile, groups, requests, content, fetch, workers, timeout, restricted, offline):
    years = range(current_window_start(profile.research_cutoff).year, profile.research_cutoff.year + 1)
    archive = {archive_index_url(code, year): (code, year) for year in reversed(years) for code in groups}
    recent = {index_url(code): code for code in groups}
    result, plans = defaultdict(list), {}
    for url, receipt, response in _responses([*recent, *archive], requests, content, fetch,
                                             workers, timeout, _INDEX_LIMIT, restricted, offline=offline):
        code, year = archive[url] if url in archive else (recent[url], None)
        view = {"url": url, "status": receipt["status"], "sha256": receipt["sha256"],
                "http_status": receipt["http_status"], "coverage": "NOT_ATTESTED_FOR_ABSENCE"}
        if response.status == "FETCHED":
            try:
                if response.final_url != url:
                    raise ValueError("Official index redirects away from its exact query")
                if year is None:
                    view.update(_add_live_index(profile, code, groups[code], response, receipt, plans))
                else:
                    view.update(_archive_scope(response.payload, code, year, profile, groups[code]))
            except (KeyError, ValueError, TypeError, IndexError):
                view["status"] = "OFFICIAL_INDEX_UNREPLAYABLE"
        result[code].append(view)
    return result, plans


def _add_live_index(profile, code, projects, response, receipt, plans):
    index = parse_index(response.payload, code)
    observed = [datetime.fromisoformat(row["date"]).astimezone(profile.timezone).date().isoformat()
                for row in index["items"]]
    index_record = {"url": receipt["url"], "final_url": response.final_url, "http_status": response.http_status,
                    "sha256": receipt["sha256"], "body": response.payload.decode("utf-8")}
    selected = []
    for row, kinds in _selected_index_rows(index, profile, projects):
        key = row["documentKey"]
        url = file_url(key)
        proof = {"kind": "ASX_OFFICIAL_INDEX", "code": code, "document_key": key, "index": index_record}
        plans[url] = {"url": url, "codes": [code], "kind": "pdf", "routes": ["ASX_OFFICIAL_INDEX"],
                      "issuer": index["displayName"], "headline": row.get("headline", ""), "proof": proof}
        selected.append({"document_id": key, "publication": row["date"], "categories": kinds,
                         "headline": row.get("headline", ""), "url": url})
    return {"issuer": index["displayName"], "observed_first": min(observed, default=None),
            "observed_last": max(observed, default=None), "row_count": len(observed), "announcements": selected}


def _additional_plans(profile, registry, grouped, located, catalog):
    plans = {}
    project_ids = {project.project_id for project in registry}
    for entry in located:
        codes = sorted(set(entry["codes"]))
        url = entry["url"]
        if set(codes) - grouped.keys() or not is_dated_asx_pdf(url):
            raise ValueError("Located ASX PDF requires a registered issuer and exact official public path")
        day = datetime.strptime(url.split("/")[-3], "%Y%m%d").date()
        if not _window(profile, day):
            raise ValueError("Located ASX PDF is outside the issuer review window")
        existing = plans.setdefault(url, {"url": url, "codes": [], "kind": "pdf",
                                           "routes": ["PUBLIC_SEARCH_EXACT_ASX_EDITION"],
                                           "proof": {"kind": "ASX_DATED_EDITION_PATH"}})
        existing["codes"] = sorted(set(existing["codes"]) | set(codes))
    other_ids = project_ids - {project.project_id for scoped in grouped.values() for project in scoped}
    for seed in catalog["seed_urls"]:
        scoped = sorted(set(seed["project_ids"]) & other_ids)
        if scoped:
            url = seed["url"]
            if url in plans and plans[url]["codes"]:
                raise ValueError("Unlisted or alternate-exchange seed duplicates a classified ASX locator")
            existing = plans.setdefault(url, {"url": url, "codes": [], "project_ids": [], "kind": seed["kind"],
                                               "routes": [], "issuer": seed["publisher"], "proof": None})
            existing["project_ids"] = sorted(set(existing["project_ids"]) | set(scoped))
            existing["routes"] = sorted(set(existing["routes"]) | {seed["channel"]})
    return plans


def _native_views(cache, payload, digest, kind):
    if kind == "pdf":
        document = cache.pdf(payload, digest)
        views = [(page, document.locate(page)) for page in range(1, len(document.pages) + 1)]
        return document, views
    if kind == "html":
        document = cache.html(payload, digest)
        return None, [(None, row) for row in document.fragments]
    return None, []


def _issuer_identity(plan, groups, views):
    if plan["proof"] and plan["proof"]["kind"] == "ASX_OFFICIAL_INDEX":
        return plan["issuer"], plan["codes"]
    if not plan["codes"]:
        return plan.get("issuer"), []
    header = " ".join(" ".join(row.text.split()) for _, row in views[:2])
    printed_codes = {code.upper() for code in _CODE.findall(header)}
    if printed_codes.intersection(plan["codes"]):
        matched = sorted(printed_codes.intersection(plan["codes"]))
    else:
        matched = []
        for code in plan["codes"]:
            actors = {_DISPLAY_LEGAL.sub("", project.developer or "") for project in groups[code]}
            if any(len(actor.split()) >= 2 and _phrase(actor, header) for actor in actors):
                matched.append(code)
    if len(matched) != 1:
        return None, []
    code, = matched
    return groups[code][0].developer, [code]


def _unbound_project_mention(project, views):
    parent = project.name.partition(" — ")[0]
    name = re.sub(r"\s+Project$", "", parent, flags=re.I)
    for alias in dict.fromkeys((*index_scope_aliases(project), name, *_TENEMENT.findall(project.name))):
        if len(alias) < 5:
            continue
        for page, view in views:
            for line in view.text.splitlines():
                if _phrase(alias, line):
                    return {"scope": alias, "page": page, "locator": view.locator, "quote": line.strip(),
                            "binding": "NAME_OR_TENEMENT_MENTION_ONLY"}
    return None


def _project_witness(project, document, views, source_key):
    if document is not None:
        for alias in index_scope_aliases(project):
            for page, view in views:
                for line in view.text.splitlines():
                    if not _phrase(alias, line):
                        continue
                    quote = " ".join(line.split())
                    try:
                        anchor = bind_index_scope(document, source_key, project,
                                                  {"scope": alias, "page": page, "quote": quote})
                    except DocumentError:
                        continue
                    return {"scope": alias, "page": page, "locator": anchor.locator, "quote": anchor.quote,
                            "binding": "EXACT_ISSUER_INDEX_PROJECT_SCOPE"}
    return _unbound_project_mention(project, views)


def _review_document(plan, request, response, groups, projects, cache):
    possible_projects = plan.get("project_ids") or [project.project_id for code in plan["codes"] for project in groups[code]]
    detail = {"url": plan["url"], "routes": plan["routes"], "status": request["status"],
              "sha256": request["sha256"], "witnesses": {}, "issuer": plan.get("issuer"),
              "searched_projects": sorted(possible_projects)}
    if response.payload is None:
        return detail, None
    digest = request["sha256"]
    source_key = f"issuer-pack-{sha256(plan['url'].encode('utf-8')).hexdigest()[:24]}"
    try:
        document, views = _native_views(cache, response.payload, digest, plan["kind"])
    except (DocumentError, UnicodeError):
        detail["status"] = "NATIVE_ORIGINAL_UNREADABLE"
        return detail, None
    issuer, codes = _issuer_identity(plan, groups, views)
    detail["issuer"] = issuer
    if plan["codes"] and not codes:
        detail["status"] = "DISCLOSED_ISSUER_UNBOUND"
        return detail, None
    scoped = plan.get("project_ids") or [project.project_id for code in codes for project in groups[code]]
    witnesses = {key: witness for key in scoped if (witness := _project_witness(projects[key], document, views, source_key))}
    detail.update({"witnesses": witnesses, "decoded_pdf_pages": len(document.pages) if document else 0})
    if not witnesses:
        detail["status"] = "NO_SCOPED_PROJECT_WITNESS"
        return detail, None
    bound = sorted(key for key, witness in witnesses.items() if witness["binding"] == "EXACT_ISSUER_INDEX_PROJECT_SCOPE")
    if not bound or plan["proof"] is None:
        detail["status"] = "PROJECT_ROLE_OR_SCOPE_REVIEW_NEEDED"
        return detail, None
    seed = {"source_key": source_key, "source_keys": [source_key], "project_ids": bound,
            "references": ["ISSUER_CURRENT_ORIGINALS_PACK"], "publisher": issuer,
            "url": plan["url"], "kind": plan["kind"], "historical_sha256": []}
    detail["status"] = "SCOPED_NATIVE_WITNESSES"
    return detail, (seed, response, plan["proof"])


def _read_baseline(profile, manifest, content, projects, cache):
    result = defaultdict(list)
    for edition in manifest["editions"]:
        if edition["kind"] not in {"pdf", "html"} or edition["temporal_decision"]["status"] != "ELIGIBLE":
            continue
        try:
            proofs = validate_edition_proofs(content, edition, profile.timezone)
            dates = sorted({p.public_on for p in proofs if p.kind == "PUBLISHER_EDITION_RECORD"})
            if not dates or not _window(profile, date.fromisoformat(dates[0])):
                continue
            document, views = _native_views(cache, content.read(edition["sha256"]), edition["sha256"], edition["kind"])
        except (OSError, DocumentError, IntegrityError):
            continue
        for key in edition["project_ids"]:
            if witness := _project_witness(projects[key], document, views, edition["source_key"]):
                result[key].append({"url": edition["url"], "sha256": edition["sha256"], "capture_sha256": edition["receipt_sha256"],
                                    "public_on": dates[0], "witness": witness, "status": "BASELINE_PUBLIC_EDITION"})
    return result


def _projects_report(profile, projects, indexes, baseline, attempts, annex):
    captures = {row["url"]: row for row in annex["editions"]}
    reports, failures = defaultdict(list), defaultdict(Counter)
    for row in attempts:
        edition = captures.get(row["url"])
        for project_id in row["searched_projects"]:
            failures[project_id][row["status"]] += 1
        for project_id, witness in row["witnesses"].items():
            document = {"url": row["url"], "sha256": row["sha256"], "issuer": row["issuer"], "witness": witness,
                        "status": row["status"], "capture_sha256": None}
            if edition is not None and project_id in edition["project_ids"]:
                decision = edition["temporal_decision"]
                public_day = decision["earliest_proven_public_date"]
                current_published = public_day and _window(profile, date.fromisoformat(public_day)) and any(
                    proof["kind"] == "PUBLISHER_EDITION_RECORD" and proof["public_on"] == public_day
                    for proof in edition["temporal_evidence"])
                status = decision["status"] if current_published else "NAMED_ORIGINAL_PUBLICATION_UNPROVEN"
                document.update({"capture_sha256": edition["receipt_sha256"], "status": status,
                                 "public_on": public_day if current_published else None,
                                 "temporal_decision_id": decision["decision_id"]})
            reports[project_id].append(document)
    return [_project_report(project, indexes, baseline[key], reports[key], failures[key])
            for key, project in projects.items()]


def _project_report(project, indexes, baseline, additional, attempts):
    eligible = (any(item["witness"]["binding"] == "EXACT_ISSUER_INDEX_PROJECT_SCOPE" for item in baseline)
                or any(item["status"] == "ELIGIBLE" for item in additional))
    reason = None
    if not eligible:
        if baseline or additional:
            reason = "NAMED_ORIGINAL_NOT_ADMITTED_BY_SCOPE_OR_PUBLICATION"
        elif not attempts:
            reason = "NO_RETRIEVABLE_ORIGINAL_LOCATOR_IN_REVIEWED_INDEXES"
        else:
            reason = "REVIEWED_ORIGINALS_LACK_A_CURRENT_SCOPED_WITNESS"
    return {"project_id": project.project_id, "project_name": project.name, "issuer_code": project.listing_code,
            "indexes": indexes.get(project.listing_code, []), "baseline_originals": baseline,
            "additional_originals": additional, "document_attempts": dict(attempts),
            "status": "HAS_ELIGIBLE_NAMED_ORIGINAL" if eligible else "NO_ELIGIBLE_NAMED_ORIGINAL", "reason": reason}


def acquire_issuer_pack(profile_path, prior_manifest, out, *, store, located_path=None, replay_pack=None,
                        workers=4, timeout=20, fetcher=fetch_public):
    """Build or replay a complete-cohort review from preserved public source responses."""
    profile = load_profile(profile_path)
    projects = {p.project_id: p for p in load_registry(profile.registry_path).projects}
    groups = defaultdict(list)
    for project in projects.values():
        if project.listing_code:
            groups[project.listing_code].append(project)
    groups = dict(sorted(groups.items()))
    manifest_data = prior_manifest.read_bytes()
    baseline_sha = sha256(manifest_data).hexdigest()
    supplied = json.loads(replay_pack.read_bytes()) if replay_pack else None
    if supplied is not None and (supplied["schema"], supplied["baseline_source_manifest_sha256"]) != (SCHEMA, baseline_sha):
        raise ValueError("Issuer pack replay changes the working source baseline")
    frozen_plan = supplied["located_source_plan"] if supplied is not None else []
    located = json.loads(located_path.read_bytes()) if located_path else frozen_plan
    if supplied is not None and located != frozen_plan:
        raise ValueError("Issuer pack replay changes the captured locator plan")
    content, requests, blocked = ContentStore(store), {}, {}
    offline = supplied is not None
    fetch = _lookup_store(content, supplied["requests"] if offline else None, fetcher)
    indexes, plans = _collect_indexes(profile, groups, requests, content, fetch, workers, timeout, blocked, offline)
    catalog = json.loads(profile.source_catalog_path.read_bytes())
    for url, plan in _additional_plans(profile, projects.values(), groups, located, catalog).items():
        plans.setdefault(url, plan)
    cache, source_rows, reviews = DocumentCache(), [], []
    for url, request, response in _responses(list(plans), requests, content, fetch,
                                             workers, timeout, _DOCUMENT_LIMIT, blocked, offline=offline):
        review, scoped = _review_document(plans[url], request, response, groups, projects, cache)
        reviews.append(review)
        if scoped is not None:
            source_rows.append(scoped)
    out.mkdir(parents=True, exist_ok=True)
    annex = capture_source_annex(profile_path, prior_manifest, source_rows, out, store=store, purpose=SCHEMA)
    baseline = _read_baseline(profile, json.loads(manifest_data), content, projects, cache)
    rows = _projects_report(profile, projects, indexes, baseline, reviews, annex)
    result = {
        "schema": SCHEMA, "status": "PASS", "research_cutoff": profile.research_cutoff.isoformat(),
        "window_start": current_window_start(profile.research_cutoff).isoformat(), "timezone": profile.timezone.key,
        "baseline_source_manifest_sha256": baseline_sha,
        "source_annex_sha256": sha256((out / "source_manifest.json").read_bytes()).hexdigest(),
        "located_source_plan": located,
        "requests": requests, "documents": reviews, "projects": rows,
        "counts": {"projects": len(rows), "index_issuers": len(groups), "requests": Counter(
            row["status"] for row in requests.values()),
            "project_states": Counter(row["status"] for row in rows),
            "documents": Counter(row["status"] for row in reviews),
            "new_source_annex": annex["counts"]},
    }
    _write(out / "issuer_current_pack_v1.json", result)
    return result
