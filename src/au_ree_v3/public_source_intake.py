"""Capture public catalogue locators and render selected pages for source discovery."""

from datetime import timezone
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
from time import sleep
from urllib.parse import urldefrag, urlsplit

from .contracts import canonical_json
from .public_intake_schedule import run_intake_schedule, verify_intake_objects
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
DEFAULT_TIMEOUT_SECONDS = 15
MAX_TIMEOUT_SECONDS = 180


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
        if type(entry.get("priority", 100)) is not int or not 0 <= entry.get("priority", 100) <= 999:
            raise ValueError("Public intake priority must be an integer from 0 to 999")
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
    expected = entry.get("expected_content_types", [])
    if not isinstance(expected, list) or any(not isinstance(item, str) or "/" not in item for item in expected):
        raise ValueError("Expected media types must be an explicit MIME list")
    conditional = entry.get("render_if_missing", False)
    if type(conditional) is not bool or conditional and transport != "playwright":
        raise ValueError("Conditional rendering requires a declared browser entry")
    more = entry.get("load_more")
    if more is not None and (transport != "playwright" or not isinstance(more, dict)
            or not isinstance(more.get("button_selector"), str) or not more["button_selector"].strip()
            or type(more.get("max_clicks")) is not int or not 1 <= more["max_clicks"] <= 3):
        raise ValueError("Load more requires a declared browser button and one to three clicks")
    if transport == "playwright" and not entry.get("ready_selector"):
        raise ValueError("A browser entry requires a public document selector")
    host = urlsplit(entry["url"]).hostname
    if len(resources) > 16 or any(
        not _allowed_url(url) or urlsplit(url).hostname != host or urlsplit(url).fragment for url in resources
    ):
        raise ValueError("Browser resources must be explicitly listed HTTPS URLs on the publisher host")


def _get(url, timeout, fetcher, pause, max_bytes, retry_attempts):
    attempts = []
    for attempt in range(retry_attempts):
        result = fetcher(url, "GET", timeout, max_bytes, allow_redirects=False)
        attempts.append({"status": result.status, "http_status": result.http_status, "at": result.at})
        if is_access_restricted(result) or result.status not in TRANSIENT or attempt + 1 == retry_attempts:
            break
        pause(2 ** attempt)
    return result, attempts


def _intake_row(entry):
    return {"url": entry["url"], "publisher_reference": entry["publisher_reference"],
            "transport": entry["transport"], "response": None, "browser": None, "resources": {}}


def _capture_entry(entry, content, restricted_hosts, robots, fetcher, render, timeout, pause, retry_attempts):
    locator, _fragment = urldefrag(entry["url"])
    host = urlsplit(locator).hostname
    row = _intake_row(entry)
    if host in restricted_hosts:
        return {**row, "status": "HOST_RESTRICTED_AFTER_RESPONSE"}

    def get(url, max_bytes=MAX_BYTES):
        result, attempts = _get(url, timeout, fetcher, pause, max_bytes, retry_attempts)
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
    expected = entry.get("expected_content_types", [])
    if result.status == "FETCHED" and expected and result.response_mime not in expected:
        return {**row, "status": "MIME_MISMATCH"}
    if is_access_restricted(result) or result.status != "FETCHED" or entry["transport"] == "http":
        return {**row, "status": result.status}
    if result.response_mime != "text/html":
        return {**row, "status": "MIME_MISMATCH"}
    if entry.get("render_if_missing") and not entry.get("load_more"):
        from .public_page_renderer import has_static_content

        if has_static_content(result.payload, result.final_url, entry["ready_selector"]):
            return {**row, "status": "FETCHED", "routing": "ready-in-http"}
        row["routing"] = "declared-browser-fallback"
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
        verify_intake_objects(content, row)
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
                          capture_shas=(), issuer_pack=None, timeout=DEFAULT_TIMEOUT_SECONDS,
                          fetcher=fetch_public, pause=sleep, renderer=None,
                          http_backend="standard", workers=1, min_interval=0.0, retry_attempts=2, checkpoint=False, resume=None):
    """Capture or read back a discovery-only receipt. Research admission remains separate."""
    if not 0 < timeout <= MAX_TIMEOUT_SECONDS:
        raise ValueError(f"Source intake timeout must be greater than 0 and at most {MAX_TIMEOUT_SECONDS} seconds")
    entries, plan_sha = load_public_intake_plan(plan)
    content = ContentStore(store)
    _validate_catalogue_review(entries, content)
    if http_backend not in {"standard", "scrapling"} or type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("Choose a public HTTP transport and one to eight workers")
    if not 0 <= min_interval <= 10:
        raise ValueError("Public host spacing must be between 0 and 10 seconds")
    if type(retry_attempts) is not int or not 1 <= retry_attempts <= 4:
        raise ValueError("Intake allows one to four attempts for transient errors")
    if (replay is not None and (capture_shas or issuer_pack is not None)
            or resume and (replay is not None or capture_shas or issuer_pack is not None)):
        raise ValueError("Supply one replay, archived input set or checkpoint")
    if replay is not None:
        receipt = read_public_intake(content, replay, entries, plan_sha)
    elif capture_shas or issuer_pack is not None:
        receipt = _archive_intake(entries, content, plan_sha, capture_shas, issuer_pack)
    else:
        if renderer is None:
            from .public_page_renderer import render_public_page

            renderer = partial(render_public_page, executable=chromium)
        backend = {"name": "standard"}
        if http_backend == "scrapling":
            from .scrapling_http import fetch_scrapling, runtime

            _, _, _, backend = runtime()
            if fetcher is fetch_public:
                fetcher = fetch_scrapling
        settings = {"backend": backend, "workers": workers, "min_interval_seconds": float(min_interval),
                    "retry_attempts": retry_attempts, "timeout_seconds": timeout, "chromium": str(chromium) if chromium else None}
        scheduled = (http_backend == "scrapling" or workers != 1 or min_interval or retry_attempts != 2
                     or timeout != DEFAULT_TIMEOUT_SECONDS or checkpoint or resume or any("priority" in entry for entry in entries))
        if scheduled:
            def capture(entry, restricted, robots, paced):
                if http_backend == "scrapling":
                    entry = {**entry, "check_robots": True}
                return _capture_entry(entry, content, restricted, robots, paced, renderer, timeout, pause, retry_attempts)

            rows = run_intake_schedule(entries, content, out, plan_sha, settings, capture, fetcher,
                                       pause, checkpoint=checkpoint, resume=resume)
        else:
            restricted_hosts, robots = set(), {}
            rows = [_capture_entry(entry, content, restricted_hosts, robots, fetcher, renderer, timeout, pause, retry_attempts)
                    for entry in entries]
        receipt = {"schema": RECEIPT_SCHEMA, "use": "SOURCE_DISCOVERY_ONLY",
                   "plan_sha256": plan_sha, "entries": rows}
        if scheduled:
            receipt["execution"] = settings
    raw = (canonical_json(receipt) + "\n").encode()
    digest = content.put(raw)
    out.mkdir(parents=True, exist_ok=True)
    (out / "public_source_intake.json").write_bytes(raw)
    successes = sum(row["status"] in {"FETCHED", "RENDERED"} for row in receipt["entries"])
    return {"status": "PASS" if successes else "BLOCKED", "receipt_sha256": digest,
            "captured_entries": successes, "total_entries": len(entries)}
