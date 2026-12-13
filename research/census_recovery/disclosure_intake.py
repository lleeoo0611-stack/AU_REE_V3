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
S = W / "disclosure"
S.mkdir(parents=True, exist_ok=True)
from public_intake import read
from functools import partial
import public_intake as shared


def save(name, value):
    shared.save(S, name, value)


board = json.load(gzip.open(W / "base/census_candidate_r342.json.gz"))
ev = json.load(gzip.open(W / "base/census_evidence_r342.json.gz"))
parent = board["candidate_id"]
cutoff = board["cutoff"]
P = {
    x["project_id"]: x
    for x in board["projects"]
    if x["cells"]["mre_scope"]["status"] in ("NO_MRE_IN_REVIEWED_SOURCES", "NEEDS_VERIFICATION")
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
editions = read(S / "editions.json", [])
queue = {}
add = partial(shared.add, P, queue, routes)


def acquire(stage, timeout=14):
    shared.acquire((cutoff, C, queue, editions, routes, restricted, save, held, 32, "editions"), stage, timeout)


if __name__ == "__main__":
    for code, pids in sorted(issuers.items()):
        add(index_url(code), pids, "exchange", code)
        add(archive_index_url(code, 2024), pids, "archive", code)
    for i in P:
        for u in values(i, "issuer_website"):
            add(u, [i], "issuer")
    acquire("registered_issuer")
    for row in leads:
        retain(row["index_sha256"])
        add(
            row["url_hint"],
            row["project_ids"],
            "pdf",
            row["ticker"] or "",
            row["title"],
            row["index_time"] or "",
            row["index_sha256"],
            row["ref"],
        )
    acquire("appendix")
