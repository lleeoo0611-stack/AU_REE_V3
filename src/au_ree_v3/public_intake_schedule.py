"""Run public intake in bounded host lanes and checkpoint exact response receipts."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from .contracts import canonical_json
from .sources import HttpResult, is_access_restricted


CHECKPOINT_SCHEMA = "public-intake-checkpoint-v1"


def verify_intake_objects(content, row):
    """Verify response and browser objects in the existing CAS."""
    items = [(item, "sha256") for item in row["resources"].values()]
    items.extend(((row["response"], "sha256"), (row["browser"], "dom_sha256")))
    for item, key in items:
        if item is not None and item[key] is not None and len(content.read(item[key])) != item["bytes"]:
            raise ValueError("Source intake replay found a missing or inconsistent response")


def intake_restricts_host(row):
    """Derive a host stop from exact intake response and browser statuses."""
    if row["status"] == "HOST_RESTRICTED_AFTER_RESPONSE":
        return True
    observed = [row, *row["resources"].values()]
    if row["response"]:
        observed.append(row["response"])
    return any(is_access_restricted(HttpResult(item["status"], row["url"], "",
                                              item.get("http_status"))) for item in observed)


def _resume_rows(content, digest, pin, settings, entries):
    if digest is None:
        return {}
    receipt = json.loads(content.read(digest))
    if (receipt.get("schema"), receipt.get("plan_sha256"), receipt.get("execution")) != (
            CHECKPOINT_SCHEMA, pin, settings):
        raise ValueError("Checkpoint plan or execution policy changed")
    known = {entry["url"]: entry["publisher_reference"] for entry in entries}
    rows = {}
    for row in receipt["entries"]:
        url = row["url"]
        if url in rows or known.get(url) != row["publisher_reference"]:
            raise ValueError("Checkpoint contains a different or duplicate locator")
        verify_intake_objects(content, row)
        rows[url] = row
    return rows


def _host_lanes(entries):
    lanes = defaultdict(list)
    for entry in sorted(entries, key=lambda value: value.get("priority", 100)):
        lanes[urlsplit(entry["url"]).hostname].append(entry)
    return tuple(lanes.values())


def run_intake_schedule(entries, content, out, pin, settings, capture, fetcher, pause, *, checkpoint=False, resume=None):
    """Run independent hosts concurrently, with one in-flight request per host."""
    rows = _resume_rows(content, resume, pin, settings, entries)
    lock = Lock()
    out.mkdir(parents=True, exist_ok=True)
    marker = out / "public_source_intake_checkpoint.json"
    lanes = _host_lanes(entries)
    for lane in lanes:
        completed = [entry["url"] in rows for entry in lane]
        if completed != sorted(completed, reverse=True):
            raise ValueError("Checkpoint is missing an earlier locator in a host lane")

    def complete(row):
        with lock:
            rows[row["url"]] = row
            if not (checkpoint or resume):
                return
            snapshot = {"schema": CHECKPOINT_SCHEMA, "plan_sha256": pin, "execution": settings,
                        "entries": [rows[entry["url"]] for entry in entries if entry["url"] in rows]}
            digest = content.put((canonical_json(snapshot) + "\n").encode())
            pending = marker.with_suffix(".tmp")
            pending.write_text(canonical_json({"checkpoint_sha256": digest, "entries": len(rows)}) + "\n",
                               encoding="utf-8")
            pending.replace(marker)

    def run_host(lane):
        robots, restricted = {}, set()
        host = urlsplit(lane[0]["url"]).hostname
        next_request = 0.0

        def paced(*args, **kwargs):
            nonlocal next_request
            wait = next_request - monotonic()
            if wait > 0:
                pause(wait)
            next_request = monotonic() + settings["min_interval_seconds"]
            return fetcher(*args, **kwargs)

        for entry in lane:
            saved = rows.get(entry["url"])
            if saved is not None:
                if intake_restricts_host(saved):
                    restricted.add(host)
            else:
                complete(capture(entry, restricted, robots, paced))

    if settings["workers"] == 1:
        for lane in lanes:
            run_host(lane)
    else:
        with ThreadPoolExecutor(max_workers=settings["workers"]) as pool:
            list(pool.map(run_host, lanes))
    return [rows[entry["url"]] for entry in entries]
