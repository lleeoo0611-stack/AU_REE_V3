"""Review individually located issuer PDFs and test their edition identity in shadow."""

from datetime import datetime, timezone
from hashlib import sha256
import unicodedata
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from .documents import DocumentCache, DocumentError
from .sources import fetch_public, is_access_restricted, is_public_https_url


USER_AGENT = "AU_REE_V3"
EXCLUDED_DOMAINS = ("asx.com.au", "asxonline.com", "markitdigital.com", "marketindex.com.au", "listcorp.com")
_WATERMARK_LINES = {"for personal use only"}


def _issuer_url(value):
    if not is_public_https_url(value):
        return False
    hostname = urlsplit(value).hostname
    return not any(hostname == suffix or hostname.endswith("." + suffix) for suffix in EXCLUDED_DOMAINS)


def _request(url, content, fetcher, *, limit):
    started = datetime.now(timezone.utc).isoformat()
    response = fetcher(url, "GET", 15, limit, allow_redirects=False)
    item = {"url": url, "started_at": started, "completed_at": response.at, "status": response.status,
            "http_status": response.http_status, "response_mime": response.response_mime,
            "sha256": content.put(response.payload) if response.payload is not None else None,
            "bytes": len(response.payload) if response.payload is not None else None}
    return response, item


def _document_permission(url, response):
    if response.http_status == 404:
        return True
    if response.status != "FETCHED" or response.response_mime not in ("text/plain", None):
        return False
    try:
        lines = response.payload.decode("utf-8-sig").splitlines()
    except UnicodeError:
        return False
    rules = RobotFileParser()
    rules.parse(lines)
    return rules.can_fetch(USER_AGENT, url)


def capture_issuer_targets(entries, content, *, fetcher=fetch_public, byte_budget=64 * 1024 * 1024):
    """Request only reviewed issuer locators and preserve responses in the existing CAS."""
    robots, rows, ledger, responses = {}, [], [], {}
    restricted = set()
    for entry in entries:
        url = entry.get("url")
        record = {"target_id": entry["target_id"], "capture": None, "robots": None, "status": "MANUAL_REVIEW"}
        rows.append(record)
        if entry.get("automated_access") != "PUBLIC_PDF_SCOPE_REVIEWED":
            continue
        if not _issuer_url(url) or not _issuer_url(entry["issuer_locator"]):
            raise ValueError("An issuer target cannot be captured from an exchange or aggregator")
        host = urlsplit(url).netloc
        if host in restricted:
            record["status"] = "HOST_RESTRICTED_AFTER_RESPONSE"
            continue
        if host not in robots:
            robots[host] = _request(f"https://{host}/robots.txt", content, fetcher, limit=256 * 1024)
            ledger.append(robots[host][1])
        rule_response, record["robots"] = robots[host]
        if not _document_permission(url, rule_response):
            record["status"] = "PUBLISHER_ROBOTS_UNAVAILABLE_OR_DISALLOWED"
            continue
        if byte_budget <= 0:
            record["status"] = "RESPONSE_TOO_LARGE"
            continue
        if url not in responses:
            response, receipt = _request(url, content, fetcher, limit=byte_budget)
            if is_access_restricted(response):
                restricted.add(host)
            responses[url] = response, receipt
            ledger.append(receipt)
            byte_budget -= receipt["bytes"] or 0
        response, record["capture"] = responses[url]
        record["status"] = response.status
    return rows, ledger, {url: response for url, (response, _) in responses.items()}


def page_fingerprint(pdf_bytes, source_sha256, cache=None):
    """Hash each text page in order for shadow comparison, retaining numbers and punctuation."""
    cache = cache or DocumentCache()
    try:
        pdf = cache.pdf(pdf_bytes, source_sha256)
    except DocumentError:
        return ()
    pages = tuple(_normalized_page(page) for page in pdf.pages)
    return tuple(sha256(page.encode()).hexdigest() for page in pages) if pages and all(pages) else ()


def _normalized_page(page):
    lines = unicodedata.normalize("NFC", page).splitlines()
    return "".join("".join(line.split()) for line in lines
                   if " ".join(line.casefold().split()) not in _WATERMARK_LINES)


def compare_issuer_copies(left, right, *, left_identity, right_identity, cache=None):
    """Compare an independently verified title, publication day and issuer for both exact PDFs."""
    left_sha, right_sha = (sha256(payload).hexdigest() for payload in (left, right))
    if left_sha == right_sha:
        return "BYTE_IDENTICAL"
    if left_identity != right_identity or len(left_identity) != 3 or not all(left_identity):
        return "PUBLICATION_IDENTITY_UNPROVEN"
    cache = cache or DocumentCache()
    first, second = (page_fingerprint(raw, digest, cache) for raw, digest in ((left, left_sha), (right, right_sha)))
    if first and first == second:
        return "CONTENT_IDENTICAL"
    return "PAGE_TEXT_DIFFERS_OR_UNAVAILABLE"
