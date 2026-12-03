"""Extract PDF source leads offline from verified public intake objects."""

from importlib.metadata import version
import json
import re
from urllib.parse import quote, unquote, urljoin, urlsplit

from .catalogue_feeds import csv_feed_links, xml_feed_links
from .contracts import canonical_json
from .issuer_publication import file_url, index_url, parse_index
from .public_source_intake import (
    CATALOGUE_SCHEMA, MAX_DOWNLOAD_BYTES, PLAN_SCHEMA, RECEIPT_SCHEMA, catalogue_witnesses, load_public_intake_plan,
    read_public_intake,

)
from .public_intake_schedule import verify_intake_objects
from .sources import ContentStore, IntegrityError, is_public_https_url, public_access_restriction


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
    url = _catalogue_url(page_url, href, destinations)
    if url and unquote(urlsplit(url).path).lower().endswith(".pdf"):
        return url
    return None


def _selector_tree(html, url):
    try:
        from scrapling import Selector
    except ImportError as error:
        raise ValueError("Install the source-discovery extra to parse public HTML") from error

    return Selector(html, url=url, adaptive=False)


def _select(tree, policy):
    return getattr(tree, policy.get("selector_engine", "css"))(policy["selector"])


def _anchor(anchor):
    href = anchor.attrib.get("href") if getattr(anchor, "tag", None) == "a" else None
    if href:
        text = anchor.attrib.get("aria-label") or anchor.get_all_text(separator=" ", strip=True)
        return href, " ".join(text.split())
    return None


def _html_anchors(html, url, selector):
    for element in _selector_tree(html, url).css(selector):
        if anchor := _anchor(element):
            yield anchor


def _leads(html, url, policy):
    text_pattern = re.compile(policy["anchor_pattern"], re.I) if "anchor_pattern" in policy else None
    leads = {}
    for href, text in _html_anchors(html, url, policy["selector"]):
        pdf = _pdf_url(url, href, policy["destinations"])
        if pdf and pdf not in leads and (text_pattern is None or text_pattern.search(text)):
            leads[pdf] = {"url": pdf, "anchor_text": text[:400], "project_id": policy["project_id"]}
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


def replay_pdf_link_pages(entries, content, intake_sha256, plan_sha):
    """Reparse the exact captured publisher HTML against the registered selectors."""
    intake = read_public_intake(content, intake_sha256, entries, plan_sha)
    pages = [_page(entry, captured, content, policy)
             for entry, captured in zip(entries, intake["entries"], strict=True)
             if (policy := _rules(entry)) is not None]
    if not pages:
        raise ValueError("Source intake plan has no link discovery policies")
    return pages


def discover_pdf_links(plan, store, out, *, intake_sha256):
    """Read the existing intake receipt and record candidate locators with exact HTML provenance."""
    entries, plan_sha = load_public_intake_plan(plan)
    content = ContentStore(store)
    pages = replay_pdf_link_pages(entries, content, intake_sha256, plan_sha)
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


_CKAN_FORMATS = {
    "GEOJSON": "geojson", "GEOPACKAGE": "geopackage", "FGDB": "geodatabase", "SHP": "shapefile",
    "CSV": "csv", "KML": "kml", "KMZ": "kmz", "JSON": "json", "ZIP": "zip", "PDF": "pdf",
    "WFS": "wfs", "WMS": "wms", "API ARCGIS SERVER MAP SERVICE": "arcgis-layer",
}
_FILE_KINDS = {kind: kind for kind in ("pdf", "csv", "geojson", "json", "zip", "kml", "kmz", "xlsx")}
_FILE_KINDS.update(gpkg="geopackage", shp="shapefile")


def _catalogue_policy(entry):
    policy = entry["catalogue"]
    adapter = policy.get("adapter")
    destinations = policy.get("destinations")
    limit = policy.get("limit", 50)
    if adapter not in _CATALOGUE_ADAPTERS or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("A catalogue requires a supported adapter and a bounded lead count")
    if (not isinstance(destinations, dict) or not destinations or any(
        not isinstance(host, str) or not host or host != urlsplit(f"https://{host}").hostname
        or not isinstance(prefixes, list) or not prefixes
        or any(not isinstance(path, str) or not (path.startswith("/") and path.endswith("/"))
               for path in prefixes) for host, prefixes in destinations.items()
    )):
        raise ValueError("A catalogue requires explicit destination hosts and path prefixes")
    projects = policy.get("project_ids", [])
    if not isinstance(projects, list) or any(not isinstance(pid, str) or not _PROJECT_ID.fullmatch(pid) for pid in projects):
        raise ValueError("Catalogue project IDs must match the Project ID contract")
    if adapter == "issuer-index" and entry["url"] != index_url(policy.get("issuer_code")):
        raise ValueError("Issuer index must match the declared ASX code")
    if adapter == "html":
        _html_policy(policy)
    if adapter == "csv-feed":
        columns = policy.get("columns")
        if not isinstance(columns, dict) or not isinstance(columns.get("url"), str) or not columns["url"].strip():
            raise ValueError("CSV feed requires a declared URL column")
    return policy


def _html_policy(policy):
    if not policy.get("selector", "").strip() or policy.get("selector_engine", "css") not in {"css", "xpath"}:
        raise ValueError("HTML catalogue requires a CSS or XPath link selector")
    if "anchor_pattern" in policy:
        re.compile(policy["anchor_pattern"])
    if witness := policy.get("adaptive_witness"):
        if (not isinstance(witness, str) or not re.fullmatch(r"[0-9a-f]{64}", witness)
                or not policy.get("anchor_pattern")):
            raise ValueError("Adaptive matching requires a pinned prior intake and a title pattern")


def _catalogue_url(base, href, destinations, *, allow_version=False):
    if not isinstance(href, str) or not href.strip() or re.search(r"[\x00-\x1f\x7f]", href):
        return None
    try:
        locator = urlsplit(urljoin(base, href))
        if not is_public_https_url(locator.geturl()) or locator.port not in (None, 443):
            return None
    except ValueError:
        return None
    if locator.query and not (allow_version and re.fullmatch(r"v=[0-9]{1,32}", locator.query)):
        return None
    path = unquote(locator.path)
    if (not path.startswith(tuple(destinations.get(locator.hostname, ())))
            or set(path.split("/")) & {".", ".."} or "\\" in path
            or re.search(r"%[0-9a-f]{2}|[\x00-\x1f\x7f]", path, re.I)):
        return None
    return locator._replace(path=quote(locator.path, safe="/%:@!$&'()*+,;=-._~"), fragment="").geturl()


def _link_record(url, href, text, policy, published=None):
    locator = _catalogue_url(url, href, policy["destinations"], allow_version=policy.get("numeric_version_query") is True)
    if locator:
        suffix = unquote(urlsplit(locator).path).rsplit(".", 1)[-1].lower()
        lead = {"url": locator, "kind": _FILE_KINDS.get(suffix, "web-resource"), "label": text[:400]}
        if published:
            lead["as_reported_publication"] = published[:128]
        return lead
    return None


def _html_link(element, url, policy):
    if (anchor := _anchor(element)) and (not policy.get("anchor_pattern")
            or re.search(policy["anchor_pattern"], anchor[1], re.I)):
        return _link_record(url, *anchor, policy)
    return None


def _previous_anchor(content, witness, url, policy):
    receipt = json.loads(content.read(witness))
    if receipt.get("schema") != RECEIPT_SCHEMA:
        raise ValueError("Adaptive witness must be a public intake receipt")
    rows = [row for row in receipt["entries"] if row["url"] == url and row["status"] in {"FETCHED", "RENDERED"}]
    if len(rows) != 1:
        raise ValueError("Adaptive witness requires one exact prior publisher page")
    row, = rows
    verify_intake_objects(content, row)
    response, browser = row["response"], row["browser"]
    if response["response_mime"] not in ("text/html", "application/xhtml+xml") or response["final_url"] != url:
        raise ValueError("Adaptive witness is not original HTML of the same publisher page")
    digest = browser["dom_sha256"] if row["status"] == "RENDERED" else response["sha256"]
    previous = content.read(digest)
    if public_access_restriction(previous):
        raise ValueError("Restricted HTML cannot be used as an adaptive witness")
    candidates = [element for element in _select(_selector_tree(previous, url), policy)
                  if _html_link(element, url, policy)]
    if len(candidates) != 1:
        raise ValueError("Adaptive witness requires one scoped anchor in the original selector")
    return candidates[0], digest


def _html_catalogue(payload, url, policy, content):
    tree = _selector_tree(payload, url)
    direct = [lead for element in _select(tree, policy) if (lead := _html_link(element, url, policy))]
    if direct or not (witness := policy.get("adaptive_witness")):
        return direct, None
    try:
        reference, prior_html = _previous_anchor(content, witness, url, policy)
    except (IntegrityError, KeyError, OSError, TypeError, ValueError):
        return [], {"method": "scrapling-relocate", "reason": "prior scoped anchor could not be verified",
                    "selector": policy["selector"], "witness_intake_sha256": witness,
                    "parser_version": version("scrapling")}
    threshold = 70
    matches = tree.relocate(reference, percentage=threshold, selector_type=True)
    accepted = [_html_link(element, url, policy) for element in matches] if len(matches) == 1 else []
    leads = [lead for lead in accepted if lead]
    trace = {"method": "scrapling-relocate", "reason": "no eligible primary selector match",
             "selector": policy["selector"], "selector_engine": policy.get("selector_engine", "css"),
             "witness_intake_sha256": witness, "witness_html_sha256": prior_html,
             "parser_version": version("scrapling"), "threshold_percent": threshold,
             "best_match_count": len(matches), "scoped_match_count": len(leads)}
    if leads:
        trace.update(matched_url=leads[0]["url"], matched_text=leads[0]["label"])
    return leads, trace


def _feed_catalogue(payload, url, policy):
    links = xml_feed_links(payload) if policy["adapter"] == "xml-feed" else csv_feed_links(payload, policy)
    for href, text, printed in links:
        if lead := _link_record(url, href, text, policy, printed):
            yield lead


def _ckan_catalogue(payload, url, policy):
    parsed = json.loads(payload)
    if not isinstance(parsed, dict) or parsed.get("success") is not True or not isinstance(parsed.get("result"), dict):
        raise ValueError("Expected a successful CKAN package response")
    resources = parsed["result"].get("resources")
    if not isinstance(resources, list):
        raise ValueError("Expected the CKAN package resource list")
    for resource in resources:
        if not isinstance(resource, dict):
            continue
        kind = _CKAN_FORMATS.get(str(resource.get("format", "")).upper().strip())
        locator = _catalogue_url(url, resource.get("url"), policy["destinations"])
        if kind and locator:
            yield {"url": locator, "kind": kind, "label": str(resource.get("name") or "")[:400],
                   "catalogue_id": resource.get("id")}


def _arcgis_catalogue(payload, url, policy):
    parsed = json.loads(payload)
    index = urlsplit(url)._replace(query="", fragment="").geturl()
    if not index.endswith("/layers") or not isinstance(parsed, dict) or not isinstance(parsed.get("layers"), list):
        raise ValueError("Expected an ArcGIS service layer-list response")
    base = index.removesuffix("/layers")
    for layer in parsed["layers"]:
        if not isinstance(layer, dict) or type(layer.get("id")) is not int or layer["id"] < 0:
            continue
        locator = _catalogue_url(url, f"{base}/{layer['id']}", policy["destinations"])
        if locator:
            yield {"url": locator + "?f=pjson", "kind": "arcgis-layer",
                   "label": str(layer.get("name") or "")[:400], "catalogue_id": layer["id"]}


def _issuer_catalogue(payload, url, policy):
    for item in parse_index(payload, policy["issuer_code"])["items"]:
        key = item["documentKey"]
        if key and (locator := _catalogue_url(url, file_url(key), policy["destinations"])):
            yield {"url": locator, "kind": "pdf", "label": str(item.get("headline") or "")[:400],
                   "catalogue_id": key}


_CATALOGUE_ADAPTERS = {"html": _html_catalogue, "ckan": _ckan_catalogue, "arcgis": _arcgis_catalogue,
                       "issuer-index": _issuer_catalogue, "xml-feed": _feed_catalogue, "csv-feed": _feed_catalogue}
_CATALOGUE_MIME = {
    "html": ("text/html", "application/xhtml+xml"),
    "xml-feed": ("application/xml", "text/xml", "application/atom+xml", "application/rss+xml"),
    "csv-feed": ("text/csv", "application/csv"),
}


def _catalogue_entry(entry, captured, content):
    policy = _catalogue_policy(entry)
    adapter = policy["adapter"]
    raw, browser = captured["response"], captured["browser"]
    row = {"url": entry["url"], "publisher_reference": entry["publisher_reference"], "adapter": adapter,
           "status": captured["status"], "raw_response_sha256": raw["sha256"] if raw else None,
           "parsed_sha256": None, "project_ids": policy.get("project_ids", []), "leads": [], "truncated": False}
    if row["status"] not in {"FETCHED", "RENDERED"} or not raw or raw["http_status"] != 200 or not raw["sha256"]:
        return row
    mime = _CATALOGUE_MIME.get(adapter, ("application/json", "text/plain", "text/json"))
    if raw["response_mime"] not in mime or adapter != "html" and browser:
        return {**row, "status": "MIME_MISMATCH"}
    digest = browser["dom_sha256"] if row["status"] == "RENDERED" else raw["sha256"]
    payload = content.read(digest)
    if restriction := public_access_restriction(payload):
        return {**row, "status": restriction}
    try:
        leads = {}
        if adapter == "html":
            extracted, trace = _html_catalogue(payload, raw["final_url"], policy, content)
            if trace is not None:
                row["adaptive_selection"] = {**trace, "current_html_sha256": digest, "source_url": entry["url"]}
        else:
            extracted = _CATALOGUE_ADAPTERS[adapter](payload, raw["final_url"], policy)
        for lead in extracted:
            leads.setdefault(lead["url"], lead)
    except (KeyError, TypeError, ValueError):
        if adapter == "html":
            raise
        return {**row, "status": "CATALOGUE_INVALID", "parsed_sha256": digest}
    limit = policy.get("limit", 50)
    return {**row, "status": "PARSED", "parsed_sha256": digest, "leads": list(leads.values())[:limit],
            "truncated": len(leads) > limit}


def _catalogue_review_plan(receipt, receipt_sha, selected):
    by_url = catalogue_witnesses(receipt)
    if set(selected) - by_url.keys():
        raise ValueError("Reviewed URLs must exactly match published locators in this discovery receipt")
    return {"schema": PLAN_SCHEMA, "entries": [
        {"url": url, "publisher_reference": by_url[url][0]["publisher_reference"], "transport": "http",
         "check_robots": True, "max_bytes": MAX_DOWNLOAD_BYTES,
         "catalogue_discovery_sha256": receipt_sha, "catalogue_evidence": by_url[url]}
        for url in dict.fromkeys(selected)
    ]}


def discover_public_catalogues(plan, store, out, *, intake_sha256, selected=()):
    """Discover scoped file/service locators from exact public inputs, entirely offline."""
    entries, plan_sha = load_public_intake_plan(plan)
    content = ContentStore(store)
    intake = read_public_intake(content, intake_sha256, entries, plan_sha)
    rows = [_catalogue_entry(entry, captured, content)
            for entry, captured in zip(entries, intake["entries"], strict=True) if "catalogue" in entry]
    if not rows:
        raise ValueError("Source intake plan has no catalogue policies")
    parsed = [row for row in rows if row["status"] == "PARSED"]
    parser = {"name": "Scrapling", "version": version("scrapling")} if any(row["adapter"] == "html" for row in parsed) else None
    receipt = {"schema": CATALOGUE_SCHEMA, "use": "SOURCE_DISCOVERY_ONLY", "intake_sha256": intake_sha256,
               "plan_sha256": plan_sha, "html_parser": parser, "entries": rows}
    raw = (canonical_json(receipt) + "\n").encode()
    digest = content.put(raw)
    reviewed = _catalogue_review_plan(receipt, digest, selected) if selected else None
    out.mkdir(parents=True, exist_ok=True)
    (out / "public_catalogue_discovery.json").write_bytes(raw)
    if reviewed:
        (out / "reviewed_public_intake_plan.json").write_text(canonical_json(reviewed) + "\n", encoding="utf-8")
    return {"status": "PASS" if parsed else "BLOCKED", "receipt_sha256": digest, "parsed_pages": len(parsed),
            "catalogue_leads": len({lead["url"] for row in parsed for lead in row["leads"]})}
