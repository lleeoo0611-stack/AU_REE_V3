"""Capture public catalogue locators and render selected pages for source discovery."""

from datetime import timezone
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
from time import sleep
from urllib.parse import urldefrag, urlsplit

from .contracts import canonical_json
from .sources import (
    ContentStore, fetch_public, is_access_restricted, is_public_https_url, public_response_record, robots_allows,
    validate_capture_proof,
)


PLAN_SCHEMA = "public-source-intake-plan-v1"
CATALOGUE_SCHEMA = "public-catalogue-discovery-v1"
RECEIPT_SCHEMA = "public-source-intake-receipt-v1"
TRANSIENT = {"HTTP_500", "HTTP_502", "HTTP_503", "HTTP_504", "TIMEOUT", "NETWORK_ERROR", "DOWNLOAD_INTERRUPTED"}
MAX_BYTES = 8 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024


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
    limit = entry.get("max_bytes", MAX_BYTES)
    if type(limit) is not int or not 0 < limit <= MAX_DOWNLOAD_BYTES:
        raise ValueError("Public intake byte limit is outside the supported range")
    if type(entry.get("check_robots", False)) is not bool or transport != "http" and "max_bytes" in entry:
        raise ValueError("Invalid public intake capture options")
    if transport == "http" and (resources or "ready_selector" in entry):
        raise ValueError("Only a browser entry may declare render inputs")
    if transport == "playwright" and not entry.get("ready_selector"):
        raise ValueError("A browser entry requires a public document selector")
    host = urlsplit(entry["url"]).hostname
    if len(resources) > 16 or any(
        not _allowed_url(url) or urlsplit(url).hostname != host or urlsplit(url).fragment for url in resources
    ):
        raise ValueError("Browser resources must be explicitly listed HTTPS URLs on the publisher host")


def _get(url, timeout, fetcher, pause, max_bytes):
    attempts = []
    for attempt in range(2):
        result = fetcher(url, "GET", timeout, max_bytes, allow_redirects=False)
        attempts.append({"status": result.status, "http_status": result.http_status, "at": result.at})
        if is_access_restricted(result) or result.status not in TRANSIENT or attempt:
            break
        pause(1)
    return result, attempts


def _intake_row(entry):
    return {"url": entry["url"], "publisher_reference": entry["publisher_reference"],
            "transport": entry["transport"], "response": None, "browser": None, "resources": {}}


def _capture_entry(entry, content, restricted_hosts, robots, fetcher, render, timeout, pause):
    locator, _fragment = urldefrag(entry["url"])
    host = urlsplit(locator).hostname
    row = _intake_row(entry)
    if host in restricted_hosts:
        return {**row, "status": "HOST_RESTRICTED_AFTER_RESPONSE"}

    def get(url, max_bytes=MAX_BYTES):
        result, attempts = _get(url, timeout, fetcher, pause, max_bytes)
        if is_access_restricted(result):
            restricted_hosts.add(host)
        return result, {**public_response_record(result, content), "attempts": attempts}

    def resource(url):
        if url not in entry.get("browser_resources", []) or host in restricted_hosts:
            return None
        if url not in resource_results:
            result, captured = get(url)
            resource_results[url] = result
            row["resources"][url] = captured
        return resource_results[url]

    if entry.get("check_robots", False):
        host_url = urlsplit(locator)._replace(path="/robots.txt", query="", fragment="").geturl()
        if host_url not in robots:
            robots[host_url] = get(host_url, 256 * 1024)
        rules, row["resources"][host_url] = robots[host_url]
        if not robots_allows(locator, rules):
            return {**row, "status": "PUBLISHER_ROBOTS_UNAVAILABLE_OR_DISALLOWED"}
    result, row["response"] = get(locator, entry.get("max_bytes", MAX_BYTES))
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
    for digest in receipt.get("archive_inputs", ()):
        content.read(digest)
    for row in receipt["entries"]:
        items = [(item, "sha256") for item in row["resources"].values()]
        items.extend(((row["response"], "sha256"), (row["browser"], "dom_sha256")))
        for item, key in items:
            if item is not None and item[key] is not None and len(content.read(item[key])) != item["bytes"]:
                raise ValueError("Source intake replay found a missing or inconsistent response")
    return receipt


def catalogue_witnesses(receipt):
    """Index a discovery receipt by exact locator, keeping every publisher witness."""
    if receipt.get("schema") != CATALOGUE_SCHEMA or receipt.get("use") != "SOURCE_DISCOVERY_ONLY":
        raise ValueError("Expected a public catalogue discovery receipt")
    by_url = {}
    for page in receipt["entries"]:
        if page["status"] != "PARSED":
            continue
        for lead in page["leads"]:
            witness = {"catalogue_url": page["url"], "publisher_reference": page["publisher_reference"],
                       "parsed_sha256": page["parsed_sha256"], "kind": lead["kind"], "project_ids": page["project_ids"]}
            by_url.setdefault(lead["url"], []).append(witness)
    return by_url


def _validate_catalogue_review(entries, content):
    available = {}
    for entry in entries:
        if "catalogue_evidence" in entry or "catalogue_discovery_sha256" in entry:
            digest = entry.get("catalogue_discovery_sha256")
            if not digest or not entry.get("check_robots") or entry["transport"] != "http":
                raise ValueError("Reviewed catalogue downloads require pinned evidence and publisher checks")
            if digest not in available:
                available[digest] = catalogue_witnesses(json.loads(content.read(digest)))
            witnesses = available[digest].get(entry["url"])
            if not witnesses or witnesses != entry.get("catalogue_evidence") or witnesses[0]["publisher_reference"] != entry["publisher_reference"]:
                raise ValueError("Reviewed catalogue URL does not match its pinned witnesses")
            for witness in witnesses:
                content.read(witness["parsed_sha256"])


def _archive_responses(content, captures, issuer_pack):
    responses = {}
    inputs = list(captures)
    if issuer_pack is not None:
        from .issuer_originals import SCHEMA as ISSUER_PACK_SCHEMA

        raw = issuer_pack.read_bytes()
        pack = json.loads(raw)
        if pack.get("schema") != ISSUER_PACK_SCHEMA:
            raise ValueError("Expected a recorded issuer acquisition pack")
        inputs.append(content.put(raw))
        responses.update(pack["requests"])
    seen = set()
    for digest in captures:
        record = json.loads(content.read(digest))
        locator = record["requested_url"]
        if locator in seen:
            raise ValueError("Choose one exact capture edition per input URL")
        seen.add(locator)
        validate_capture_proof(content, digest, record["sha256"], timezone.utc)
        responses[locator] = {"status": "FETCHED", "http_status": record["http_status"], "sha256": record["sha256"],
                              "bytes": record["bytes"], "response_mime": record["response_mime"],
                              "final_url": record["final_url"], "at": record["acquired_at"]}
    return responses, inputs


def _archive_intake(entries, content, plan_sha, captures, issuer_pack):
    responses, inputs = _archive_responses(content, captures, issuer_pack)
    rows = []
    for entry in entries:
        if entry["transport"] != "http" or entry.get("check_robots"):
            raise ValueError("Archived intake accepts publisher inputs captured as direct HTTP")
        row = _intake_row(entry)
        locator = urldefrag(entry["url"])[0]
        response = responses.get(locator)
        if response is None:
            rows.append({**row, "status": "NOT_CAPTURED"})
            continue
        if response.get("final_url") != locator:
            rows.append({**row, "status": "SOURCE_POLICY_RESTRICTED"})
            continue
        if response["sha256"] is not None and len(content.read(response["sha256"])) != response["bytes"]:
            raise ValueError("Archived response size differs from its exact bytes")
        rows.append({**row, "status": response["status"], "response": response})
    return {"schema": RECEIPT_SCHEMA, "use": "SOURCE_DISCOVERY_ONLY",
            "plan_sha256": plan_sha, "archive_inputs": inputs, "entries": rows}


def intake_public_sources(plan: Path, store: Path, out: Path, *, replay=None, chromium=None,
                          capture_shas=(), issuer_pack=None, timeout=15, fetcher=fetch_public, pause=sleep, renderer=None):
    """Capture or read back a discovery-only receipt. Research admission remains separate."""
    if not 0 < timeout <= 60:
        raise ValueError("Source intake timeout must be between 0 and 60 seconds")
    entries, plan_sha = load_public_intake_plan(plan)
    content = ContentStore(store)
    _validate_catalogue_review(entries, content)
    if replay is not None and (capture_shas or issuer_pack is not None):
        raise ValueError("Supply a replay receipt or archived acquisition inputs")
    if replay is not None:
        receipt = read_public_intake(content, replay, entries, plan_sha)
    elif capture_shas or issuer_pack is not None:
        receipt = _archive_intake(entries, content, plan_sha, capture_shas, issuer_pack)
    else:
        if renderer is None:
            from .public_page_renderer import render_public_page

            renderer = partial(render_public_page, executable=chromium)
        restricted_hosts, robots = set(), {}
        rows = [_capture_entry(entry, content, restricted_hosts, robots, fetcher, renderer, timeout, pause)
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
