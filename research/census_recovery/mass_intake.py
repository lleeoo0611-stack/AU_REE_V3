"""Follow explicit MRE/revision links from registered issuer catalogues via V3 public capture."""

import json, re, os, sys, hashlib
from collections import defaultdict
from datetime import date
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from au_ree_v3.census_discovery import child_links, eligible_discoveries, ZONE
from au_ree_v3.sources import ContentStore, capture_edition, fetch_public, public_responses
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
import inputs as z

OUT = z.W / "mass"
STORE = ContentStore(OUT / "cas")
PROFILE = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(z.board["cutoff"]))
RESOURCE = re.compile(
    r"mineral[\W_]+resource|ore[\W_]+reserve|jorc|\bmre\b|TREO|resource[\W_]+(?:update|estimate)|annual[\W_]+report|technical[\W_]+(?:assessment|report)|statement[\W_]+of[\W_]+resources|feasibility[\W_]+study|geology|orebody|critical[\W_]+minerals[\W_]+project|presentation|project[\W_]+update|exploration|drilling|processing|scoping|rare[\W_]+earth",
    re.I,
)
from public_intake import read as load


def candidates():
    wanted = {pid for pid, _ in z.keys("mass")}
    requests = {}
    tried = {e["url"] for e in z.editions}
    excluded = {}
    for loc in [
        z.R / "search",
        z.R / "corporate",
        z.W / "oxide",
        z.W / "forecast",
        z.W / "disclosure",
        z.W / "descriptive",
        OUT,
    ]:
        excluded.update(load(loc / "restrictions.json", {}))
        routes = load(loc / "routes.json", {})
        if isinstance(routes, dict):
            tried.update(routes)
        else:
            tried.update(t["url"] for t in routes if "url" in t)
    for group in ("forecast", "descriptive", "oxide", "disclosure"):
        for item in load(z.W / group / "editions.json", []):
            if item.get("kind") != "html" or not wanted.intersection(item["project_ids"]):
                continue
            sha = item["sha256"]
            if not z.store.path(sha).exists():
                continue
            source = {"role": "issuer", "url": item["url"], "final": item.get("final_url") or item["url"]}
            for url, role, title, instant in child_links(source, z.store.read(sha), re.compile(".*")):
                if not url or role != "pdf" or url in tried or urlsplit(url).query:
                    continue
                if not RESOURCE.search(title + " " + unquote(urlsplit(url).path.rsplit("/", 1)[-1])):
                    continue
                request = requests.setdefault(url, dict(url=url, title=title, role="pdf", projects=[], parents=[]))
                request["projects"] = sorted(set(request["projects"]) | wanted.intersection(item["project_ids"]))
                request["parents"] = sorted(set(request["parents"]) | {sha})
    return list(requests.values()), excluded


def intake():
    plans, restricted = candidates()
    print("unseen links", len(plans), flush=True)
    if "--list" in sys.argv:
        for t in plans:
            print(t["url"][:145])
        return
    prior = STORE.prior_captures()
    by = defaultdict(list)
    for records in prior.values():
        for h, r in records:
            if r.get("sha256"):
                by[r["sha256"]].append((h, r))
    routes = load(OUT / "routes.json", {})
    captures = load(OUT / "captures.json", [])
    for item, resp in zip(
        plans,
        public_responses(plans, "GET", 3, 15, 30 * 1024 * 1024, fetch_public, restricted_hosts=restricted),
        strict=True,
    ):
        url = item["url"]
        item.update(
            status=resp.status,
            at=resp.at,
            http_status=resp.http_status,
            final=resp.final_url,
            mime=resp.response_mime,
        )
        if resp.status == "FETCHED":
            k = "technical-" + hashlib.sha256(url.encode()).hexdigest()[:24]
            seed = dict(
                url=url,
                source_key=k,
                source_keys=[k],
                references=item["parents"],
                kind="pdf",
                historical_sha256=[],
                project_ids=item["projects"],
            )
            event, edition = capture_edition(seed, resp, STORE, PROFILE, prior, by)
            item.update(status=event["status"], sha256=STORE.put(resp.payload), size=len(resp.payload))
            if edition:
                captures.append(edition)
                z.save(OUT / "captures.json", captures)
        routes[url] = item
        z.save(OUT / "routes.json", routes)
        z.save(OUT / "restrictions.json", restricted)
        print(item["status"], url[:120], flush=True)
    root = z.board["candidate_id"]
    body = dict(
        schema="census-discovery-v1", parent=root, depth=1, routes=list(routes.values()), editions=captures
    )
    key = STORE.put(json.dumps(body, sort_keys=True).encode())
    ck = dict(parent=root, discovery_sha256=key, previous_discovery_sha256=None)
    with using_pdf_parse_cache(z.W / "views"):
        ok = list(
            eligible_discoveries(ck, z.registry, STORE, {e["sha256"] for e in z.editions}, z.board["cutoff"])
        )
    checks = {t["receipt"]: t for t in ck["catalogue_checks"]}
    accepted = [
        dict(e, project_ids=sorted(checks[e["receipt_sha256"]]["witnesses"]))
        for e in ok
        if checks[e["receipt_sha256"]]["temporal"]["status"] == "ELIGIBLE"
    ]
    z.save(OUT / "catalogue.json", ck)
    z.save(OUT / "editions.json", accepted)
    print("accepted", len(accepted))


if __name__ == "__main__":
    intake()
