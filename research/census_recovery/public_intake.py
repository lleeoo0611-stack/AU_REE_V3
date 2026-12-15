"""Register public captures using the V3 store and issuer discovery contracts."""

import collections, gzip, json, os, re, sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from au_ree_v3.census_discovery import ZONE
from au_ree_v3.issuer_publication import index_url, archive_index_url
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.registry import load_registry
from au_ree_v3.sources import (
    ContentStore,
    capture_edition,
    fetch_public,
    public_responses,
    is_public_https_url,
)
from hashlib import sha256


def read(f, default=None):
    return json.loads(f.read_bytes()) if f.exists() else default


def save(S, name, value):
    dest = S / (name + ".json")
    tmp = dest.with_suffix(".partial")
    tmp.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str))
    tmp.replace(dest)


def held(oldstores, h):
    return next((s for s in oldstores if s.path(h).is_file()), None)


def retain(C, oldstores, h):
    if not C.path(h).is_file():
        source = held(oldstores, h)
        if not source:
            return None
        C.path(h).parent.mkdir(exist_ok=True, parents=True)
        os.link(source.path(h), C.path(h))
    return C.read(h)


def values(P, pid, col):
    return [x["value"] for x in P[pid]["cells"][col]["entries"]]


def add(P, queue, routes, u, pids, role, code="", title="", instant="", parent_sha="", ref=""):
    if not is_public_https_url(u) or len(u) > 2048 or u in routes:
        return
    linked = set(pids).intersection(P)
    if not linked:
        return
    item = queue.setdefault(
        u, dict(url=u, role=role, code=code, projects=[], parents=[], title=title, instant=instant, refs=[])
    )
    item["projects"] = sorted(set(item["projects"]) | linked)
    if parent_sha and parent_sha not in item["parents"]:
        item["parents"].append(parent_sha)
    if ref and ref not in item["refs"]:
        item["refs"].append(ref)


def acquire(inputs, stage, timeout=14, *, fetch=None):
    cutoff, C, queue, editions, routes, restricted, save, held, limit, bucket = inputs
    profile = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(cutoff))
    prior = C.prior_captures()
    by = collections.defaultdict(list)
    for records in prior.values():
        for ref, rec in records:
            if rec.get("sha256"):
                by[rec["sha256"]].append((ref, rec))
    plans = list(queue.values())
    queue.clear()
    print(stage, "queue", len(plans), flush=True)
    for item, resp in zip(
        plans,
        public_responses(
            plans, "GET", 5, timeout, limit * 1024 * 1024, fetch or fetch_public, restricted_hosts=restricted
        ),
        strict=True,
    ):
        item.update(
            status=resp.status,
            at=resp.at,
            http_status=resp.http_status,
            final=resp.final_url,
            mime=resp.response_mime,
            channel=stage,
        )
        u = item["url"]
        if resp.status == "FETCHED":
            if resp.payload.startswith(b"%PDF") or item["role"] == "pdf":
                k = "catalogue-" + sha256(u.encode()).hexdigest()[:24]
                seed = dict(
                    url=u,
                    source_key=k,
                    source_keys=[k],
                    references=item["parents"],
                    kind="pdf",
                    historical_sha256=[],
                    # A bibliographic reference identifies a search lead only.
                    # Registration needs independent evidence on the retrieved PDF.
                    project_ids=[] if stage == "cited_originals" else item["projects"],
                )
                event, edition = capture_edition(seed, resp, C, profile, prior, by)
                item.update(status=event["status"])
                if edition:
                    item.update(
                        role="pdf",
                        receipt=edition["receipt_sha256"],
                        already_held=held(edition["sha256"]) is not None,
                    )
                    editions.append(edition)
                    save(bucket, editions)
            item.update(sha256=C.put(resp.payload), size=len(resp.payload))
        routes[u] = item
        save("routes", routes)
        save("restrictions", restricted)
        print(item["status"], u[:112], item.get("size", ""), flush=True)


def update_catalogue(workspace, board, projects, catalogues, history, *, timeout=20):
    """Collect new technical notices only. Preserve failed attempts and host restrictions across restarts."""
    from au_ree_v3.issuer_publication import file_url, parse_index
    from inputs import registry

    folder = workspace / "intake"
    folder.mkdir(exist_ok=True)
    cas = ContentStore(workspace / "cas")
    routes = read(folder / "routes.json", {})
    restricted = {}
    prior = set()
    for root in history:
        for path in sorted(root.glob("*/routes.json")):
            records = read(path)
            if isinstance(records, dict):
                prior.update(records)
        for path in sorted(root.glob("*/restrictions.json")):
            restricted.update(read(path))
    restricted.update(read(folder / "restrictions.json", {}))
    restricted.update(read(workspace / "publishers" / board["cutoff"] / "restrictions.json", {}))
    editions = read(folder / "editions.json", [])
    symbols = collections.defaultdict(list)
    for pid, item in registry.items():
        if item.listing_code and pid in projects:
            symbols[item.listing_code].append(pid)
    queue = {}
    from au_ree_v3.issuer_publication import recent_index_url

    # One check per catalogue URL and frozen Taipei day. Never mutate an old version in CAS.
    checked = read(folder / "index_windows.json", {})
    for symbol, members in sorted(symbols.items()):
        for make_url in (index_url, recent_index_url):
            try:
                endpoint = make_url(symbol)
            except ValueError:
                continue
            if urlsplit(endpoint).hostname in restricted:
                continue
            old = routes.get(endpoint)
            if old and old.get("window") == board["cutoff"]:
                continue
            if old:
                archived = cas.put(json.dumps(old, sort_keys=True).encode())
                if archived not in checked.setdefault(endpoint, []):
                    checked[endpoint].append(archived)
                save(folder, "index_windows", checked)
                routes.pop(endpoint)
            add(projects, queue, routes, endpoint, members, "index", symbol)
            if endpoint in queue:
                queue[endpoint]["window"] = board["cutoff"]

    def run(stage):
        known = {e["sha256"] for e in editions}
        acquire(
            (
                board["cutoff"],
                cas,
                queue,
                editions,
                routes,
                restricted,
                lambda k, v: save(folder, k, v),
                lambda h: h if h in known else None,
                40,
                "editions",
            ),
            stage,
            timeout,
        )

    if queue:
        run("public_announcement_indexes")
    for route in list(routes.values()):
        if route.get("role") != "index" or not route.get("sha256"):
            continue
        if route.get("invalid_index"):
            continue
        if route.get("checked_index") == route["sha256"]:
            catalogues.append(route["sha256"])
            continue
        try:
            parse_index(cas.read(route["sha256"]), route["code"])
        except (TypeError, KeyError, ValueError):
            route["invalid_index"] = True
            save(folder, "routes", routes)
            continue
        route["checked_index"] = route["sha256"]
        catalogues.append(route["sha256"])
    if (
        routes
        and any(row.get("checked_index") for row in routes.values())
        and read(folder / "routes.json") != routes
    ):
        save(folder, "routes", routes)
    pattern = re.compile(
        r"resource|reserves|rare earth|scoping|feasibility|JORC|metallurg|TREO|\bREE\b|"
        r"production|quarterly|annual report|presentation|tenement|drilling|project update",
        re.I,
    )
    # Commit the feed cursor last. A crash leaves only unrecorded routes to retry.
    consumed = read(folder / "processed.json", {})
    key = sha256(
        json.dumps(
            [pattern.pattern, sorted((k, sorted(v)) for k, v in symbols.items()), sorted(set(catalogues))],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    if key in consumed:
        return routes
    for sha in sorted(set(catalogues)):
        data = cas.read(sha)
        symbol = json.loads(data)["data"]["symbol"]
        for row in parse_index(data, symbol)["items"]:
            if not row.get("documentKey") or not pattern.search(row.get("headline") or ""):
                continue
            url = file_url(row["documentKey"])
            if url in prior or urlsplit(url).hostname in restricted:
                continue
            add(
                projects,
                queue,
                routes,
                url,
                symbols[symbol],
                "pdf",
                symbol,
                row["headline"],
                row["date"],
                sha,
            )
    if queue:
        run("public_technical_reports")
    consumed[key] = sorted(set(catalogues))
    save(folder, "processed", consumed)
    return routes


def demand(project):
    """Discovery ranking only. A link never provides a measurement."""
    from au_ree_v3.census_discovery import TOPICS, discovery_topics

    columns = project["cells"]
    missing = {f for f, c in columns.items() if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}}
    terms = [TOPICS[t] for t in discovery_topics(project)]
    if any(f.startswith("el_") for f in missing):
        terms.append(r"oxide|distribution|composition|assays?|resource.statement|technical.report")
    if missing & {"development_stage", "deposit_type", "coordinates", "tenements"}:
        terms.append(r"rock.chip|soil.sampl|geochem|drill|explor|geolog|tenure")
    return re.compile("|".join(terms) or "(?!)", re.I)


def schedule_links(projects, pages, cas, seen, restricted):
    """Extend only registered public publisher pages, with field-specific topics."""
    from au_ree_v3.census_discovery import child_links
    from au_ree_v3.issuer_status import index_scope_aliases
    from inputs import registry

    interests = {pid: demand(p) for pid, p in projects.items()}
    aliases = {i: [a.lower() for a in index_scope_aliases(r) if len(a) > 4] for i, r in registry.items()}
    pending = {}
    for page in pages:
        if page.get("role") != "issuer" or page.get("status") != "FETCHED" or not page.get("sha256"):
            continue
        if not (page.get("mime") or "").startswith("text/html") or not is_public_https_url(page["final"]):
            continue
        raw = cas.read(page["sha256"])
        ids = sorted(set(page["projects"]) & projects.keys())
        for url, kind, title, instant in child_links(page, raw, re.compile(".")):
            if url in seen or urlsplit(url).hostname in restricted:
                continue
            label = title + " " + urlsplit(url).path
            if re.search(r"dividend|share.buy.back|notice.of.meeting|change.of.director|equity.securities", label, re.I):
                continue
            named = [i for i in ids if any(a in label.lower() for a in aliases[i])]
            linked = named or [i for i in ids if interests[i].search(label)]
            if not linked and kind == "issuer" and re.search("reports?|announcements?|presentations?", label, re.I):
                linked = ids
            if not linked:
                continue
            add(projects, pending, seen, url, linked, kind, page.get("code", ""), title, instant, page["sha256"])
            if url in pending:
                technical = bool(re.search(r"resource|JORC|study|feasibility|oxide|rare.earth", label, re.I))
                weight = 2 * bool(named) + technical
                pending[url]["priority"] = max(pending[url].get("priority", 0), weight)
    return sorted(pending.values(), key=lambda r: (-r["priority"], r["url"]))


def refresh_publishers(root, board, projects, *, history=(), timeout=16, page_limit=280, pdf_limit=225):
    """One bounded, resumable discovery pass per frozen interval, without minting new versions on retry."""
    folder = root / "publishers" / board["cutoff"]
    folder.mkdir(exist_ok=True, parents=True)
    cas = ContentStore(root / "cas")
    routes = read(folder / "routes.json", {})
    restricted = read(folder / "restrictions.json", {})
    editions = read(folder / "editions.json", [])
    seen = set()
    for parent in history:
        restricted.update(read(parent / "restrictions.json", {}))
        captures = read(parent / "routes.json", {})
        if isinstance(captures, dict):
            seen.update(url for url, r in captures.items() if isinstance(r, dict) and r.get("role") == "pdf")
    restricted.update(read(root / "intake/restrictions.json", {}))
    previous = read(folder / "complete.json")
    if previous:
        verify_snapshot(folder, previous)
    if previous:
        if previous["pages"] >= page_limit and previous["reports"] >= pdf_limit:
            return folder
        cas.put((folder / "complete.json").read_bytes())
        (folder / "complete.json").unlink()
    queue = {}
    for i, project in projects.items():
        if not any(c["status"] not in {"PRESENT", "NOT_APPLICABLE"} for c in project["cells"].values()):
            continue
        for url in values(projects, i, "issuer_website"):
            if urlsplit(url).hostname not in restricted:
                add(projects, queue, routes, url, [i], "issuer")

    def collect(stage):
        known = {ed["sha256"] for ed in editions}
        acquire((board["cutoff"], cas, queue, editions, routes, restricted,
                 lambda k, v: save(folder, k, v), lambda h: h if h in known else None, 25, "editions"), stage, timeout)

    if queue:
        collect("issuer_home")
    for depth in range(3):
        pending = schedule_links(projects, routes.values(), cas, seen | routes.keys(), restricted)
        kind, limit = ("issuer", page_limit) if depth < 2 else ("pdf", pdf_limit)
        available = max(0, limit - sum(r["role"] == kind for r in routes.values()))
        selected = [r for r in pending if r["role"] == kind][:available]
        queue.update((r["url"], r) for r in selected)
        if queue:
            collect("issuer_reports" if kind == "pdf" else "issuer_archive")
    seal = {k: cas.put((folder / k).read_bytes()) for k in ("editions.json", "routes.json", "restrictions.json")
            if (folder / k).exists()}
    save(folder, "complete", dict(pages=page_limit, reports=pdf_limit, queued=len(routes), files=seal,
                                 deferred=[r for r in pending if r["url"] not in routes]))
    return folder


def verify_snapshot(folder, snapshot):
    expected = snapshot["files"]
    for name in ("editions.json", "routes.json", "restrictions.json"):
        path = folder / name
        if (sha256(path.read_bytes()).hexdigest() if path.exists() else None) != expected.get(name):
            raise ValueError("publisher snapshot changed", name)


def publication_links(folder, cas, projects, cutoff):
    """Verify each exact PDF link against the issuer's archived HTML. Only rank eligible disclosures."""
    from datetime import datetime
    from au_ree_v3.census_discovery import child_links

    routes = read(folder / "routes.json", {})
    by_page = collections.defaultdict(list)
    for item in routes.values():
        if item["role"] == "issuer" and item.get("status") == "FETCHED" and item.get("sha256"):
            by_page[item["sha256"]].append(item)
    verified = collections.defaultdict(list)
    for sha, pages in by_page.items():
        body = cas.read(sha)
        for page in pages:
            if not (page.get("mime") or "").startswith("text/html"):
                continue
            host = urlsplit(page["final"]).hostname
            for url, kind, title, instant in child_links(page, body, re.compile(".")):
                record = routes.get(url)
                if not instant or not record or not record.get("receipt") or sha not in record["parents"]:
                    continue
                try:
                    published = datetime.fromisoformat(instant)
                    retrieved = datetime.fromisoformat(page["at"])
                except (ValueError, TypeError):
                    continue
                if published.utcoffset() is None or retrieved.utcoffset() is None or published > retrieved:
                    continue
                if retrieved.astimezone(ZONE).date().isoformat() > cutoff:
                    continue
                day = published.astimezone(ZONE).date().isoformat()
                if day > cutoff or kind != "pdf":
                    continue
                for pid in sorted(set(record["projects"]) & set(page["projects"]) & projects.keys()):
                    if not any(urlsplit(u).hostname == host for u in values(projects, pid, "issuer_website")):
                        continue
                    key = (record["sha256"], record["receipt"], url, pid)
                    witness = dict(url=page["final"], sha256=sha, pdf_url=url, posted_at=instant,
                                   captured_at=page["at"], day=day, title=title)
                    verified[key].append(witness)
    return {k: sorted(rows, key=lambda row: row["sha256"])[0] for k, rows in verified.items()
            if len({r["day"] for r in rows}) == 1}
