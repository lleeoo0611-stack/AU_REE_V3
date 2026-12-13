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
from au_ree_v3.sources import ContentStore, capture_edition, fetch_public, public_responses, is_public_https_url
from hashlib import sha256

W = Path(os.environ.get("W", Path(__file__).resolve().parents[1]))
D = Path(os.environ.get("D", W.parent / "au-ree-r341"))
R = Path(os.environ.get("R", W.parent / "au-ree-r342"))
S = W / "oxide"
S.mkdir(parents=True, exist_ok=True)
from public_intake import read
from functools import partial
import public_intake as shared

save = partial(shared.save, S)
board = json.load(gzip.open(W / "base/census_candidate_r342.json.gz"))
ev = json.load(gzip.open(W / "base/census_evidence_r342.json.gz"))
parent = board["candidate_id"]
cutoff = board["cutoff"]
requested = {
    d["project_id"]
    for d in ev["dispositions"]
    if not d["added"]
    and "editions" not in d["details"]
    and (d["column_id"].startswith("el_") or d["column_id"] in ("ndpr", "magnet_reo", "hree_dytb"))
}
P = {
    x["project_id"]: x
    for x in board["projects"]
    if x["cells"]["mre_scope"]["status"] == "PRESENT" and x["project_id"] in requested
}
reg = {
    x.project_id: x for x in load_registry("config/research_profiles/project_registry_2026-11-28.json").projects
}
leads = read(W / "base/B.json")
C = ContentStore(S / "cas")
oldstores = [
    ContentStore(d)
    for d in (
        D / "cas-a",
        D / "oxides" / "store",
        R / "snapshot" / "cas",
        R / "search" / "store",
        R / "corporate" / "store",
    )
]
held = partial(shared.held, oldstores)
retain = partial(shared.retain, C, oldstores)
values = partial(shared.values, P)
issuers = collections.defaultdict(set)
for pid in P:
    for code in values(pid, "listing"):
        if re.fullmatch("[A-Z0-9]{3,5}", code):
            issuers[code].add(pid)
routes = read(S / "routes.json", {})
restricted = read(S / "restrictions.json", {}) | read(R / "search/restrictions.json", {})
editions = read(S / "captures.json", [])
queue = {}
add = partial(shared.add, P, queue, routes)


def acquire(stage, timeout=14):
    shared.acquire((cutoff, C, queue, editions, routes, restricted, save, held, 18, "captures"), stage, timeout)


known = {}
for k in (D / "oxides", R / "search", R / "corporate"):
    known.update(read(k / "routes.json", {}))
    restricted.update(read(k / "restrictions.json", {}))
pin = (D / "discovery.sha").read_text().strip()
while pin:
    item = json.loads(oldstores[0].read(pin))
    pin = item.get("previous")
    for c in item["routes"]:
        known.setdefault(c["url"], c)
blocked = set(oldstores[0].prior_captures())


def enqueue(url, pids, role, **extra):
    if url in known or url in blocked:
        return
    add(url, pids, role, **extra)


if __name__ == "__main__":
    print(len(P), len(issuers))
    for code, pids in sorted(issuers.items()):
        enqueue(index_url(code), pids, "exchange", code=code)
        for year in [2023, 2024, 2025, 2026]:
            enqueue(archive_index_url(code, year), pids, "archive", code=code)
        if code == "ASM":
            for year in [2016, 2017, 2018, 2019, 2020]:
                enqueue(archive_index_url("ALK", year), pids, "archive", code="ALK")
            for site in [*values(next(iter(pids)), "issuer_website"), "https://www.alkane.com.au"]:
                for q in ["toongi", "dubbo", "resource"]:
                    enqueue(site.rstrip("/") + "/wp-json/wp/v2/media?search=" + q, pids, "issuer")
    for pid in sorted(P):
        for site in values(pid, "issuer_website"):
            for route in ["/sitemap.xml", "/wp-json/wp/v2/media?search=resource"]:
                enqueue(site.rstrip("/") + route, [pid], "issuer")
    acquire("historical_catalogue")
