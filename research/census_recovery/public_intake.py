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
        public_responses(plans, "GET", 5, timeout, limit * 1024 * 1024, fetch_public, restricted_hosts=restricted),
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
