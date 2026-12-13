"""Search accessible content-addressed archives and re-register changed editions separately."""

from collections import defaultdict
from datetime import date
from hashlib import sha256
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import os, re, sys
import inputs as z
from au_ree_v3.sources import capture_edition, public_responses, fetch_public, public_response_record
from au_ree_v3.issuer_publication import archive_index_url, index_url, parse_index, parse_archive_index
from prepare import reference

p = z.W / "restore"
lost = z.read(z.base / "lost.json")
refs = z.read(z.base / "C.json")
cas = z.ContentStore(p / "cas")


def scan():
    targets = {e["sha256"] for e in lost}
    wanted = targets | {e["receipt_sha256"] for e in lost}
    sizes = {e["bytes"] for e in lost}
    seen = set()
    hits = set()
    errors = []
    roots = 0
    for root, dirs, files in os.walk(
        os.getenv("ARCHIVE_ROOT", "/workspace"), onerror=lambda e: errors.append(str(e))
    ):
        if ".git" in dirs:
            dirs.remove(".git")
        roots += root.endswith("/objects")
        for f in files:
            if f[:64] not in wanted and not f.lower().endswith((".pdf", ".html", ".htm")):
                continue
            path = z.Path(root) / f
            if path.is_symlink():
                continue
            try:
                st = path.stat()
                if (st.st_dev, st.st_ino) in seen or (st.st_size not in sizes and f[:64] not in wanted):
                    continue
                seen.add((st.st_dev, st.st_ino))
                body = path.read_bytes()
                if sha256(body).hexdigest() in wanted:
                    hits.add(cas.put(body))
            except OSError as err:
                errors.append(str(err))
    z.save(
        p / "scan.json",
        dict(
            objects_dirs=roots,
            read=len(seen),
            errors=errors,
            verified=sorted(hits),
            missing=sorted(targets - hits),
        ),
    )


def plan():
    urls = {}
    for e in lost:
        u = e["url"]
        d = urls.setdefault(
            u, dict(url=u, role="registered", historical_sha256=[], project_ids=[], kind=e["kind"])
        )
        d["historical_sha256"].append(e["sha256"])
        d["project_ids"] = sorted(
            set(d["project_ids"]) | {r["project_id"] for r in refs if e["sha256"] in r["missing_sha256"]}
        )
    for r in refs:
        i = r["project_id"]
        item = z.pr[i]["cells"]
        for t in item["listing"]["entries"]:
            code = t["value"]
            if re.fullmatch("[A-Z0-9]{3,5}", code):
                for year in (None, 2023, 2024):
                    u = archive_index_url(code, year) if year else index_url(code)
                    urls[u] = dict(url=u, role="catalogue", code=code, year=year, project_ids=[i])
        for t in item["issuer_website"]["entries"]:
            u = t["value"]
            urls[u] = dict(url=u, role="issuer", project_ids=[i])
    return list(urls.values())


def obtain(plans):
    profile = SimpleNamespace(
        timezone=ZoneInfo("Asia/Taipei"), research_cutoff=date.fromisoformat(z.board["cutoff"])
    )
    prior = cas.prior_captures()
    by = defaultdict(list)
    for v in prior.values():
        for row in v:
            by[row[1]["sha256"]].append(row)
    routes = z.read(p / "routes.json") if (p / "routes.json").exists() else {}
    editions = z.read(p / "editions.json") if (p / "editions.json").exists() else []
    todo = [j for j in plans if j["url"] not in routes]
    restricted = {}
    if (p / "restrictions.json").exists():
        restricted = z.read(p / "restrictions.json")
    for j, r in zip(
        todo,
        public_responses(todo, "GET", 5, 16, 48000000, fetch_public, restricted_hosts=restricted),
        strict=True,
    ):
        rec = {**j, **public_response_record(r, cas)}
        if r.status == "FETCHED" and (j["role"] == "registered" or r.payload.startswith(b"%PDF")):
            k = "edition-" + sha256(j["url"].encode()).hexdigest()[:20]
            seed = dict(historical_sha256=[], kind="pdf", references=[], source_key=k, source_keys=[k]) | j
            evt, ed = capture_edition(seed, r, cas, profile, prior, by)
            rec["capture_status"] = evt["status"]
            if ed:
                editions.append(ed)
                z.save(p / "editions.json", editions)
        if r.status == "FETCHED" and j["role"] == "catalogue":
            try:
                rec["items"] = (
                    parse_archive_index(r.payload, j["code"], j["year"])
                    if j["year"]
                    else parse_index(r.payload, j["code"])["items"]
                )
            except ValueError as exc:
                rec["error"] = str(exc)
        routes[j["url"]] = rec
        z.save(p / "routes.json", routes)
        z.save(p / "restrictions.json", restricted)
        print(j["role"], j["url"], r.status, len(rec.get("items", [])), flush=True)
    reference(p / "cas", z.W / "cas")


if __name__ == "__main__":
    scan()
    obtain(plan())
