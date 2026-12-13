"""Read registered issuers' project pages and links to plans from public catalogues."""

from datetime import date
from types import SimpleNamespace
from urllib.parse import urlsplit, urljoin, urldefrag, unquote
import json, os
from forecast_scan import AREA, groups, z, re, sha256, defaultdict
from au_ree_v3.sources import ContentStore, capture_edition, fetch_public, public_responses, is_public_https_url
from au_ree_v3.census_discovery import child_links, ZONE
from au_ree_v3.source_link_discovery import html_anchors
from au_ree_v3.issuer_status import index_scope_aliases

S = ContentStore(AREA / "cas")
from public_intake import read as load

plans = groups()
old = {}
restricted = {}
for place in (z.R / "search", z.R / "corporate", z.W / "disclosure", z.W / "oxide", AREA):
    restricted.update(load(place / "restrictions.json", {}))
    for url, row in load(place / "routes.json", {}).items():
        old[url] = row
routes = load(AREA / "routes.json", {})
editions = load(AREA / "editions.json", [])
queue = {}
sites = defaultdict(set)
for pid in plans:
    for item in z.pr[pid]["cells"]["issuer_website"]["entries"]:
        sites[item["value"].rstrip("/") + "/"].add(pid)


def body(h):
    for store in (
        S,
        z.store,
        ContentStore(z.W / "disclosure/cas"),
        ContentStore(z.W / "oxide/cas"),
        ContentStore(z.R / "search/store"),
    ):
        if store.path(h).is_file():
            return store.read(h)


def enqueue(url, pids, role, title="", parent=None):
    if (
        "\\" in url
        or not is_public_https_url(url)
        or url in routes
        or url in old
        or url in {x["url"] for x in z.editions}
    ):
        return
    if urlsplit(url).query:
        return
    request = queue.setdefault(url, dict(url=url, role=role, title=title, projects=[], parents=[]))
    request["projects"] = sorted(set(request["projects"]) | set(pids))
    if parent and parent not in request["parents"]:
        request["parents"].append(parent)


def run():
    prior = S.prior_captures()
    by = defaultdict(list)
    for records in prior.values():
        for ref, rec in records:
            if rec.get("sha256"):
                by[rec["sha256"]].append((ref, rec))
    profile = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(z.board["cutoff"]))
    while queue:
        planned = sum(x.get("size", 0) for x in routes.values())
        if planned > 300 * 1024 * 1024:
            z.save(AREA / "pending_intake.json", queue)
            return
        todo = [queue.pop(url) for url in list(queue)[:3]]
        for row, resp in zip(
            todo,
            public_responses(todo, "GET", 3, 14, 20 * 1024 * 1024, fetch_public, restricted_hosts=restricted),
            strict=True,
        ):
            url = row["url"]
            row.update(
                at=resp.at,
                final=resp.final_url,
                http_status=resp.http_status,
                status=resp.status,
                mime=resp.response_mime,
            )
            if resp.status == "FETCHED":
                role = "pdf" if resp.payload.startswith(b"%PDF") else row["role"]
                k = "production-disclosure-" + sha256(url.encode()).hexdigest()[:24]
                seed = dict(
                    url=url,
                    source_key=k,
                    source_keys=[k],
                    references=row["parents"],
                    kind="pdf" if role == "pdf" else "html",
                    historical_sha256=[],
                    project_ids=row["projects"],
                )
                event, ed = capture_edition(seed, resp, S, profile, prior, by)
                row.update(role=role, status=event["status"], sha256=S.put(resp.payload), size=len(resp.payload))
                if ed:
                    row.update(receipt_sha256=ed["receipt_sha256"])
                    editions.append(ed)
                    z.save(AREA / "editions.json", editions)
            routes[url] = row
            z.save(AREA / "routes.json", routes)
            z.save(AREA / "restrictions.json", restricted)
            print(row["status"], url[:95], flush=True)


def discover():
    for u, row in list((old | routes).items()):
        pids = set(row.get("projects", [])) & plans.keys()
        if not pids or row["role"] != "issuer" or not row.get("sha256"):
            continue
        if not (data := body(row["sha256"])) or not data.lstrip().startswith(b"<"):
            continue
        aliases = {
            pid: [
                *index_scope_aliases(z.registry[pid]),
                re.split(
                    r" (?:Rare Earths?|Mineral Sands|Critical Minerals?|[*–\-A-Za-z]+ Exploration|—|Project|REE|Heavy Rare Earth)\b",
                    z.registry[pid].name,
                    flags=re.I,
                )[0],
            ]
            for pid in pids
        }
        try:
            for href, text in html_anchors(data, row["final"], "a[href]"):
                url = urldefrag(urljoin(row["final"], href))[0]
                host = urlsplit(url)
                if host.hostname != urlsplit(row["final"]).hostname:
                    continue
                title = unquote(text + " " + host.path).replace("-", " ").replace("_", " ")
                hits = [
                    pid
                    for pid, names in aliases.items()
                    if any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", title, re.I) for n in names)
                ]
                if not hits:
                    if (
                        re.search(r"/(?:presentations|projects|projects-overview)/?$", host.path)
                        and not host.query
                    ):
                        enqueue(url, pids, "issuer", title[:160], row["sha256"])
                    continue
                if host.path.lower().endswith(".pdf"):
                    if re.search(
                        r"scoping|feasibility|update|production|presentation|PFS|DFS|BFS|[pP]roject (?:overview|summary|fact)",
                        title,
                        re.I,
                    ) and not re.search(
                        r"water|compliance|rehab|traffic|submission|ecology|appendix|heritage|transport|monitoring",
                        title,
                        re.I,
                    ):
                        enqueue(url, hits, "pdf", title[:160], row["sha256"])
                elif not re.search(r"\.[A-Za-z0-9]{2,5}$", host.path) and re.search(
                    r"project|development|operations|timelin|plan", title, re.I
                ):
                    enqueue(url, hits, "issuer", title[:160], row["sha256"])
        except (TypeError, ValueError, KeyError):
            continue


if __name__ == "__main__":
    for site, pids in sorted(sites.items()):
        enqueue(site, pids, "issuer")
    run()
    discover()
    run()
    discover()
    run()
