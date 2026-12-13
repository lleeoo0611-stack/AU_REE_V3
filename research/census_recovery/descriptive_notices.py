"""Follow public, explicitly linked project news and application pages from the verified homepages."""

import re
from html import unescape
from urllib.parse import urldefrag, urljoin
from collections import defaultdict
from descriptive_intake import *
from au_ree_v3.sources import is_public_https_url

if __name__ == "__main__":
    C = ContentStore(root / "cas")
    profile = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(z.board["cutoff"]))
    prior = C.prior_captures()
    by = defaultdict(list)
    paths = {}
    initial = z.read(root / "editions.json")
    if not (root / "contacts.json").exists():
        z.save(root / "contacts.json", initial)
    initial = z.read(root / "contacts.json")
    notices = []
    requests = []
    restricted = z.read(z.R / "search/restrictions.json")
    keys = set(z.keys("descriptive"))

    def follow(ed, second=False):
        ids = ed["project_ids"]
        site = ed["final_url"]
        page = C.read(ed["sha256"]).decode("utf8", "replace")
        for href in re.findall(r'href=[\'"]([^\'"]+)', page, re.I):
            u = urldefrag(urljoin(site, unescape(href))).url
            if not is_public_https_url(u) or u in paths or any(x["url"] == u for x in requests):
                continue
            f = urlsplit(u)
            if not second and f.hostname != urlsplit(site).hostname:
                continue
            if not second and not re.search(
                r"/(?:news/[^/]+|news-resources|[^/]*mining-lease-application|[^/]*project-overview|annual-reports)/?$",
                f.path,
                re.I,
            ):
                continue
            if second and not (
                re.search(r"/news/[^/]+/?$", f.path)
                and f.hostname == urlsplit(site).hostname
                or re.search(r"\.pdf$", f.path, re.I)
                and re.search(r"licen[cs]e|tenement|annual[-_ ]?report|lease|resource|project", f.path, re.I)
            ):
                continue
            if not any((i, "tenements") in keys or (i, "latest_announcement") in keys for i in ids):
                continue
            paths[u] = dict(url=u, project_ids=ids, ref=ed["sha256"])

    def capture():
        plans = list(paths.values())
        paths.clear()
        for task, r in zip(
            plans,
            public_responses(plans, "GET", 3, 13, 18 * 1024 * 1024, fetch_public, restricted_hosts=restricted),
            strict=True,
        ):
            u = task["url"]
            task.update(status=r.status, http_status=r.http_status, at=r.at, final_url=r.final_url)
            requests.append(task)
            if r.status == "FETCHED":
                kind = "pdf" if r.payload.startswith(b"%PDF") else "html"
                k = "issuer-page-" + sha256(u.encode()).hexdigest()[:24]
                seed = dict(
                    url=u,
                    source_key=k,
                    source_keys=[k],
                    references=[task["ref"]],
                    kind=kind,
                    historical_sha256=[],
                    project_ids=task["project_ids"],
                )
                ev, edition = capture_edition(seed, r, C, profile, prior, by)
                task.update(status=ev["status"], sha256=C.put(r.payload), bytes=len(r.payload))
                if edition:
                    task["capture_sha256"] = edition["receipt_sha256"]
                    notices.append(edition)
            z.save(root / "notices.json", requests)
            print(task["status"], task.get("bytes", ""), u[:130], flush=True)

    for item in initial:
        follow(item)
    capture()
    for item in notices:
        if item["kind"] == "html":
            follow(item, True)
    capture()
    z.save(root / "editions.json", initial + notices)
