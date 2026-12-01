"""Extract PDF source leads offline from verified public intake objects."""

from importlib.metadata import version
import re
from urllib.parse import unquote, urljoin, urlsplit

from .contracts import canonical_json
from .public_source_intake import load_public_intake_plan, read_public_intake
from .sources import ContentStore, is_public_https_url, public_access_restriction


SCHEMA = "source-link-discovery-v1"
_PROJECT_ID = re.compile(r"AU-[0-9a-f]{20}")


def _rules(entry):
    if "link_discovery" not in entry:
        return None
    policy = entry["link_discovery"]
    destinations = policy["destinations"]
    if (not isinstance(destinations, dict) or not destinations
            or any(not host or not isinstance(prefixes, list) or not prefixes
                   or any(not prefix.startswith("/") or not prefix.endswith("/") for prefix in prefixes)
                   for host, prefixes in destinations.items())):
        raise ValueError("PDF discovery requires declared publisher hosts and path prefixes")
    if (not _PROJECT_ID.fullmatch(policy["project_id"]) or not policy["selector"].strip()
            or not 0 < policy.get("limit", 25) <= 50):
        raise ValueError("PDF discovery needs a Project, selector and a bounded lead count")
    if "anchor_pattern" in policy:
        re.compile(policy["anchor_pattern"])
    return policy


def _pdf_url(page_url, href, destinations):
    try:
        locator = urlsplit(urljoin(page_url, href))
        valid = (is_public_https_url(locator.geturl()) and locator.port in (None, 443)
                 and not locator.query)
    except ValueError:
        return None
    path = unquote(locator.path)
    prefixes = tuple(destinations.get(locator.hostname, ()))
    if (not valid or not path.lower().endswith(".pdf") or "\\" in path
            or set(path.split("/")) & {".", ".."}
            or not path.startswith(prefixes)):
        return None
    return locator._replace(fragment="").geturl()


def _leads(html, url, policy):
    try:
        from scrapling import Selector
    except ImportError as error:
        raise ValueError("Install the source-discovery extra to parse public HTML") from error

    selection = Selector(html, url=url, adaptive=False).css(policy["selector"])
    text_pattern = re.compile(policy["anchor_pattern"], re.I) if "anchor_pattern" in policy else None
    leads = {}
    for anchor in selection:
        if anchor.tag != "a" or not anchor.attrib.get("href"):
            continue
        pdf = _pdf_url(url, anchor.attrib["href"], policy["destinations"])
        if pdf and pdf not in leads:
            raw_text = anchor.attrib.get("aria-label") or anchor.get_all_text(separator=" ", strip=True)
            quote = " ".join(raw_text.split())
            if text_pattern is None or text_pattern.search(quote):
                leads[pdf] = {"url": pdf, "anchor_text": quote[:400], "project_id": policy["project_id"]}
    return list(leads.values())


def _page(entry, captured, content, policy):
    raw, browser = captured["response"], captured["browser"]
    observed = {"page_url": entry["url"], "project_id": policy["project_id"], "status": captured["status"],
                "selector": policy["selector"], "html_sha256": None, "leads": [], "truncated": False}
    if captured["status"] not in {"FETCHED", "RENDERED"} or not raw or raw["response_mime"] != "text/html" or raw["http_status"] != 200:
        return observed
    digest = browser["dom_sha256"] if captured["status"] == "RENDERED" else raw["sha256"]
    payload = content.read(digest)
    if restriction := public_access_restriction(payload):
        return {**observed, "status": restriction}
    leads = _leads(payload, raw["final_url"], policy)
    limit = policy.get("limit", 25)
    return {**observed, "status": "PARSED", "html_sha256": digest, "raw_response_sha256": raw["sha256"],
            "leads": leads[:limit], "truncated": len(leads) > limit}


def discover_pdf_links(plan, store, out, *, intake_sha256):
    """Read the existing intake receipt and record candidate locators with exact HTML provenance."""
    entries, plan_sha = load_public_intake_plan(plan)
    content = ContentStore(store)
    intake = read_public_intake(content, intake_sha256, entries, plan_sha)
    pages = [_page(entry, captured, content, policy)
             for entry, captured in zip(entries, intake["entries"], strict=True)
             if (policy := _rules(entry)) is not None]
    if not pages:
        raise ValueError("Source intake plan has no link discovery policies")
    parsed = sum(page["status"] == "PARSED" for page in pages)
    receipt = {"schema": SCHEMA, "use": "SOURCE_DISCOVERY_ONLY", "intake_sha256": intake_sha256,
               "plan_sha256": plan_sha, "parser": {"name": "Scrapling", "version": version("scrapling")} if parsed else None,
               "pages": pages}
    raw = (canonical_json(receipt) + "\n").encode()
    digest = content.put(raw)
    out.mkdir(parents=True, exist_ok=True)
    (out / "source_link_discovery.json").write_bytes(raw)
    unique = {(lead["project_id"], lead["url"]) for page in pages for lead in page["leads"]}
    return {"status": "PASS" if parsed else "BLOCKED", "receipt_sha256": digest,
            "parsed_pages": parsed, "pdf_leads": len(unique)}
