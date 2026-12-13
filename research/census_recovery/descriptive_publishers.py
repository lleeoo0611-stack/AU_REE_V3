"""Resolve scoped news archives at registered issuer domains, retaining links and responses."""

from descriptive_intake import *
from descriptive_evidence import FIELD, entries, names
from urllib.parse import urldefrag, urljoin
from html import unescape

if __name__ == "__main__":
    C = ContentStore(root / "cas")
    profile = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(z.board["cutoff"]))
    prior = C.prior_captures()
    by = defaultdict(list)
    seen = z.read(root / "publisher_routes.json") if (root / "publisher_routes.json").exists() else {}
    queue = {}
    out = []
    prior_ed = z.read(root / "editions.json")
    restricted = z.read(z.R / "search/restrictions.json")

    def add(u, projects, h):
        u = urldefrag(u).url
        if not is_public_https_url(u) or u in seen:
            return
        row = queue.setdefault(u, dict(url=u, project_ids=[], ref=h))
        row["project_ids"] = sorted(set(projects + row["project_ids"]))

    def links(task, ed, payload):
        text = payload.decode("utf8", "replace")
        for link in re.findall(r"""href=['"]([^'"]+)""", text, re.I):
            link = urljoin(ed["final_url"], unescape(link))
            t = urlsplit(link)
            domain = urlsplit(ed["final_url"]).hostname.removeprefix("www.")
            if not t.hostname or (t.hostname != domain and not t.hostname.endswith("." + domain)) or t.query:
                continue
            if not (
                re.search(
                    r"/(?:news(?:-\d+)?|media|announcements|asx-announcements|media-releases|latest-news|investor-news)/?$",
                    t.path,
                    re.I,
                )
                or (re.search("/news/?$", ed["final_url"]) and t.path.count("-") >= 3)
                or any(names(i).search(t.path.replace("-", " ")) for i in task["project_ids"])
            ):
                continue
            if "@" in t.path or re.search(r"\.(?:jpe?g|png|webp|mp4|zip|pdf|css|js)", t.path, re.I):
                continue
            add(link, task["project_ids"], ed["sha256"])

    def capture():
        plans = list(queue.values())
        queue.clear()
        seen.update({p["url"]: p for p in plans})
        for task, r in zip(
            plans,
            public_responses(plans, "GET", 3, 13, 14 * 1024 * 1024, fetch_public, restricted_hosts=restricted),
            strict=True,
        ):
            u = task["url"]
            task.update(status=r.status, http_status=r.http_status, at=r.at, final_url=r.final_url)
            seen[u] = task
            if r.status == "FETCHED":
                kind = "pdf" if r.payload.startswith(b"%PDF") else "html"
                k = "registered-news-" + sha256(u.encode()).hexdigest()[:24]
                seed = dict(
                    url=u,
                    source_key=k,
                    source_keys=[k],
                    references=[task["ref"]],
                    kind=kind,
                    historical_sha256=[],
                    project_ids=task["project_ids"],
                )
                ev, ed = capture_edition(seed, r, C, profile, prior, by)
                task.update(status=ev["status"], sha256=C.put(r.payload), bytes=len(r.payload))
                if ed:
                    task["capture_sha256"] = ed["receipt_sha256"]
                    out.append(ed)
                    if kind == "html" and not re.search("/news/[^/]+/$", urlsplit(u).path):
                        links(task, ed, r.payload)
            z.save(root / "publisher_routes.json", seen)
            print(task["status"], task.get("bytes", ""), u[:120], flush=True)

    for i, fs in FIELD.items():
        if "latest_announcement" not in fs:
            continue
        for a in entries(i, "issuer_website"):
            add(a["value"], [i], a["evidence"]["sha256"])
    for e in prior_ed:
        if e["url"] in seen and e["kind"] == "html":
            links(e, e, C.read(e["sha256"]))
    while queue:
        capture()
    z.save(root / "editions.json", prior_ed + out)
