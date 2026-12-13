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


def acquire(inputs, stage, timeout=14):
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
            plans, "GET", 5, timeout, limit * 1024 * 1024, fetch_public, restricted_hosts=restricted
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
                    project_ids=item["projects"],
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
    editions = read(folder / "editions.json", [])
    symbols = collections.defaultdict(list)
    for pid, item in registry.items():
        if item.listing_code and pid in projects:
            symbols[item.listing_code].append(pid)
    queue = {}
    from au_ree_v3.issuer_publication import recent_index_url

    for symbol, members in sorted(symbols.items()):
        for make_url in (index_url, recent_index_url):
            try:
                endpoint = make_url(symbol)
            except ValueError:
                continue
            if endpoint not in prior and urlsplit(endpoint).hostname not in restricted:
                add(projects, queue, routes, endpoint, members, "index", symbol)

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
