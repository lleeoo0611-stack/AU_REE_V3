"""Capture public catalogue locators and render selected pages for source discovery."""

from dataclasses import asdict
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
from time import sleep
from urllib.parse import urldefrag, urlsplit

from .contracts import canonical_json
from .sources import ContentStore, fetch_public, is_access_restricted, is_public_https_url


PLAN_SCHEMA = "public-source-intake-plan-v1"
RECEIPT_SCHEMA = "public-source-intake-receipt-v1"
TRANSIENT = {"HTTP_500", "HTTP_502", "HTTP_503", "HTTP_504", "TIMEOUT", "NETWORK_ERROR", "DOWNLOAD_INTERRUPTED"}
MAX_BYTES = 8 * 1024 * 1024


def _allowed_url(url):
    return (isinstance(url, str) and is_public_https_url(url)
            and urlsplit(url).port in {None, 443})


def load_public_intake_plan(path):
    """Read, validate, and fingerprint the exact intake plan."""
    raw = path.read_bytes()
    plan = json.loads(raw)
    if plan["schema"] != PLAN_SCHEMA or not plan["entries"]:
        raise ValueError("Expected a nonempty public source intake plan")
    seen = set()
    for entry in plan["entries"]:
        locator, _fragment = urldefrag(entry["url"])
        if not _allowed_url(locator) or locator in seen or not _allowed_url(entry["publisher_reference"]):
            raise ValueError("Each public entry requires a unique HTTPS URL and publisher reference")
        seen.add(locator)
        _validate_transport(entry)
    return plan["entries"], sha256(raw).hexdigest()


def _validate_transport(entry):
    transport = entry["transport"]
    if transport not in {"http", "playwright"}:
        raise ValueError("Unknown public intake transport")
    resources = entry.get("browser_resources", [])
    if transport == "http" and (resources or "ready_selector" in entry):
        raise ValueError("Only a browser entry may declare render inputs")
    if transport == "playwright" and not entry.get("ready_selector"):
        raise ValueError("A browser entry requires a public document selector")
    host = urlsplit(entry["url"]).hostname
    if len(resources) > 16 or any(
        not _allowed_url(url) or urlsplit(url).hostname != host or urlsplit(url).fragment for url in resources
    ):
        raise ValueError("Browser resources must be explicitly listed HTTPS URLs on the publisher host")


def _get(url, timeout, fetcher, pause):
    attempts = []
    for attempt in range(2):
        result = fetcher(url, "GET", timeout, MAX_BYTES, allow_redirects=False)
        attempts.append({"status": result.status, "http_status": result.http_status, "at": result.at})
        if is_access_restricted(result) or result.status not in TRANSIENT or attempt:
            break
        pause(1)
    return result, attempts


def _record(result, attempts, content):
    row = {key: value for key, value in asdict(result).items() if key != "payload"}
    return {**row, "attempts": attempts, "sha256": content.put(result.payload) if result.payload is not None else None,
            "bytes": len(result.payload) if result.payload is not None else None}


def _capture_entry(entry, content, restricted_hosts, fetcher, render, timeout, pause):
    locator, _fragment = urldefrag(entry["url"])
    host = urlsplit(locator).hostname
    row = {"url": entry["url"], "publisher_reference": entry["publisher_reference"],
           "transport": entry["transport"], "response": None, "browser": None, "resources": {}}
    if host in restricted_hosts:
        return {**row, "status": "HOST_RESTRICTED_AFTER_RESPONSE"}

    def get(url):
        result, attempts = _get(url, timeout, fetcher, pause)
        if is_access_restricted(result):
            restricted_hosts.add(host)
        return result, _record(result, attempts, content)

    def resource(url):
        if url not in entry.get("browser_resources", []) or host in restricted_hosts:
            return None
        if url not in resource_results:
            result, captured = get(url)
            resource_results[url] = result
            row["resources"][url] = captured
        return resource_results[url]

    result, row["response"] = get(locator)
    if is_access_restricted(result) or result.status != "FETCHED" or entry["transport"] == "http":
        return {**row, "status": result.status}
    if result.response_mime != "text/html":
        return {**row, "status": "MIME_MISMATCH"}
    resource_results = {}
    status, rendered, engine = render(entry, result, resource, timeout, MAX_BYTES)
    if status in {"ACCESS_CHALLENGE", "AUTHENTICATION_REQUIRED", "TERMS_CONFIRMATION_REQUIRED"}:
        restricted_hosts.add(host)
    row["browser"] = {**engine, "status": status, "dom_sha256": content.put(rendered) if rendered else None,
                      "bytes": len(rendered) if rendered else None}
    return {**row, "status": status}


def read_public_intake(content, replay, entries, plan_sha):
    """Read a pinned intake receipt and verify all of its exact CAS objects."""
    receipt = json.loads(content.read(replay))
    if receipt["schema"] != RECEIPT_SCHEMA or receipt["plan_sha256"] != plan_sha:
        raise ValueError("Source intake replay does not match the pinned plan")
    if [row["url"] for row in receipt["entries"]] != [entry["url"] for entry in entries]:
        raise ValueError("Source intake replay changes the locator cohort")
    for row in receipt["entries"]:
        items = [(item, "sha256") for item in row["resources"].values()]
        items.extend(((row["response"], "sha256"), (row["browser"], "dom_sha256")))
        for item, key in items:
            if item is not None and item[key] is not None and len(content.read(item[key])) != item["bytes"]:
                raise ValueError("Source intake replay found a missing or inconsistent response")
    return receipt


def intake_public_sources(plan: Path, store: Path, out: Path, *, replay=None, chromium=None,
                          timeout=15, fetcher=fetch_public, pause=sleep, renderer=None):
    """Capture or read back a discovery-only receipt. Research admission remains separate."""
    if not 0 < timeout <= 60:
        raise ValueError("Source intake timeout must be between 0 and 60 seconds")
    entries, plan_sha = load_public_intake_plan(plan)
    content = ContentStore(store)
    if replay is not None:
        receipt = read_public_intake(content, replay, entries, plan_sha)
    else:
        if renderer is None:
            from .public_page_renderer import render_public_page

            renderer = partial(render_public_page, executable=chromium)
        restricted_hosts = set()
        rows = [_capture_entry(entry, content, restricted_hosts, fetcher, renderer, timeout, pause)
                for entry in entries]
        receipt = {"schema": RECEIPT_SCHEMA, "use": "SOURCE_DISCOVERY_ONLY",
                   "plan_sha256": plan_sha, "entries": rows}
    raw = (canonical_json(receipt) + "\n").encode()
    digest = content.put(raw)
    out.mkdir(parents=True, exist_ok=True)
    (out / "public_source_intake.json").write_bytes(raw)
    successes = sum(row["status"] in {"FETCHED", "RENDERED"} for row in receipt["entries"])
    return {"status": "PASS" if successes else "BLOCKED", "receipt_sha256": digest,
            "captured_entries": successes, "total_entries": len(entries)}
