"""Collect and export a bounded ASX JORC research candidate corpus."""

from collections import Counter, defaultdict
import csv
from datetime import date, datetime
from functools import partial
from hashlib import sha256
import json
import re
from time import sleep
from zoneinfo import ZoneInfo

from .contracts import canonical_json
from .documents import DocumentCache, DocumentError
from .issuer_publication import archive_index_url, file_url, index_url, parse_archive_index, parse_index
from .jorc_reports import parse_jorc_report
from .public_source_intake import PLAN_SCHEMA, intake_public_sources
from .registry import load_profile, load_registry
from .source_link_discovery import discover_public_catalogues
from .sources import ContentStore, IntegrityError, fetch_public


SCHEMA = "asx-jorc-candidate-corpus-v1"
TIMEZONE = ZoneInfo("Asia/Taipei")
_HEADLINES = re.compile(r"\b(?:JORC|mineral resources?|ore reserves?|maiden resource|resource upgrade|scoping study|"
                        r"PFS|DFS|feasibility|metallurg\w*|resource estimate)\b", re.I)
_TICKER = re.compile(r"[A-Z0-9]{3,6}")
_LIMITED = {"HTTP_401", "HTTP_403", "HTTP_407", "HTTP_429", "HTTP_451", "ACCESS_CHALLENGE",
            "AUTHENTICATION_REQUIRED", "TERMS_CONFIRMATION_REQUIRED", "SOURCE_POLICY_RESTRICTED",
            "HOST_RESTRICTED_AFTER_RESPONSE", "PUBLISHER_ROBOTS_UNAVAILABLE_OR_DISALLOWED"}


def load_tickers(value, path):
    """Read the requested publisher codes, or the versioned default cohort."""
    tokens = value.split(",") if value else path.read_text(encoding="utf-8").splitlines()
    codes = list(dict.fromkeys(token.strip().upper() for token in tokens if token.strip()))
    if not 1 <= len(codes) <= 93 or any(not _TICKER.fullmatch(code) for code in codes):
        raise ValueError("Supply between 1 and 93 valid ASX ticker symbols")
    return codes


def _index_plan(url):
    return {"url": url, "publisher_reference": url, "transport": "http", "check_robots": True}


def _write_json(path, data):
    raw = (canonical_json(data) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def _run_intake(entries, store, directory, fetch, *, backend="standard"):
    if not entries:
        return None, []
    directory.mkdir(parents=True, exist_ok=True)
    plan = directory / "plan.json"
    _write_json(plan, {"schema": PLAN_SCHEMA, "entries": entries})
    result = intake_public_sources(plan, store.root, directory, fetcher=fetch, http_backend=backend)
    digest = result["receipt_sha256"]
    return digest, json.loads(store.read(digest))["entries"]


def _announcement_date(item):
    return datetime.fromisoformat(item["date"]).astimezone(TIMEZONE).date()


def _official_api_candidates(raw, code, as_of, reference):
    index = parse_index(raw, code)
    items = sorted(index["items"], key=lambda item: (datetime.fromisoformat(item["date"]), item["documentKey"]), reverse=True)
    for item in items:
        title, key = item.get("headline") or "", item["documentKey"]
        day = _announcement_date(item)
        if key and day <= as_of and _HEADLINES.search(title):
            try:
                url = file_url(key)
            except ValueError:
                continue
            yield {"ticker": code, "url": url, "headline": title, "published_on": day.isoformat(),
                   "origin": "official-json", "catalogue": reference}


def _legacy_candidates(raw, code, as_of, reference):
    entries = parse_archive_index(raw, code, as_of.year)
    return [{"issuer_document_id": item["document_id"], "headline": item["headline"],
             "published_on": item["archive_day"], "catalogue": reference, "state": "locator-only"}
            for item in entries if item["archive_day"] <= as_of.isoformat() and _HEADLINES.search(item["headline"])]


def _catalogue_reference(row, capture_sha):
    response = row["response"]
    return {"url": row["url"], "source_sha256": response["sha256"], "capture_receipt_sha256": capture_sha}


def _from_index(row, code, as_of, store, capture_sha, parser):
    if row["status"] != "FETCHED":
        return [], row["status"]
    reference = _catalogue_reference(row, capture_sha)
    try:
        return list(parser(store.read(reference["source_sha256"]), code, as_of, reference)), "parsed"
    except (AttributeError, KeyError, TypeError, ValueError):
        return [], "unrecognized-index"


def _online_indexes(codes, store, out, as_of, fetch):
    api_sha, api_rows = _run_intake([_index_plan(index_url(code)) for code in codes], store, out / "api", fetch)
    candidates, fallback = [], []
    coverage = {code: {} for code in codes}
    publisher_restricted = any(row["status"] in _LIMITED for row in api_rows)
    for code, row in zip(codes, api_rows, strict=True):
        leads, state = _from_index(row, code, as_of, store, api_sha, _official_api_candidates)
        coverage[code].update(official_json=state, official_json_leads=len(leads), official_index_sha256=api_sha)
        candidates.extend(leads)
        if not leads and not publisher_restricted:
            fallback.append(code)
    legacy_sha, legacy_rows = _run_intake([_index_plan(archive_index_url(code, as_of.year)) for code in fallback],
                                          store, out / "legacy", fetch)
    for code, row in zip(fallback, legacy_rows, strict=True):
        leads, state = _from_index(row, code, as_of, store, legacy_sha, _legacy_candidates)
        coverage[code].update(legacy_index=state, legacy_index_sha256=legacy_sha, legacy_public_locators=leads)
    restricted = publisher_restricted or any(row["status"] in _LIMITED for row in legacy_rows)
    for lead in candidates:
        coverage[lead["ticker"]].setdefault("official_public_locators", []).append(
            {**lead, "state": "locator-only" if restricted else "download-eligible"})
    return ([] if restricted else candidates), coverage


def _publisher_catalogues(path, code_by_project, store, out, fetch, *, backend):
    if not path:
        return [], None
    source = json.loads(path.read_bytes())
    if source.get("schema") != PLAN_SCHEMA:
        raise ValueError("Publisher catalogue uses an unsupported acquisition plan")
    entries = [{**entry, "check_robots": True} for entry in source["entries"]
               if set(entry.get("catalogue", {}).get("project_ids", ())) & code_by_project.keys()]
    pin, _rows = _run_intake(entries, store, out, fetch, backend=backend)
    if not pin:
        return [], None
    result = discover_public_catalogues(out / "plan.json", store.root, out, intake_sha256=pin)
    receipt = json.loads(store.read(result["receipt_sha256"]))
    candidates = []
    for row in receipt["entries"]:
        for lead in row["leads"]:
            if lead["kind"] != "pdf":
                continue
            reference = {"url": row["url"], "source_sha256": row["parsed_sha256"],
                         "capture_receipt_sha256": result["receipt_sha256"]}
            for code in sorted({code_by_project[pid] for pid in row["project_ids"] if pid in code_by_project}):
                candidates.append({"ticker": code, "url": lead["url"], "headline": lead["label"],
                                   "published_on": None, "origin": "issuer-catalogue", "catalogue": reference,
                                   "declared_project_ids": sorted(pid for pid in row["project_ids"] if code_by_project.get(pid) == code)})
    return candidates, result["receipt_sha256"]


def _limit_by_ticker(candidates, limit):
    limited = defaultdict(dict)
    for row in candidates:
        rows = limited[row["ticker"]]
        if len(rows) < limit:
            rows.setdefault(row.get("source_sha256") or row["url"], row)
    return [row for rows in limited.values() for row in rows.values()]


def _source_candidates(path, code_by_project):
    raw = path.read_bytes()
    data = json.loads(raw)
    if data.get("schema") != "fresh-source-manifest-v1":
        raise ValueError("Expected an existing V3 source manifest")
    candidates = []
    manifest_sha = sha256(raw).hexdigest()
    for item in sorted(data["editions"], key=lambda row: (row.get("publication_date") or "",
                       row.get("acquired_at") or "", row["sha256"]), reverse=True):
        if item["kind"] != "pdf":
            continue
        for code in sorted({code_by_project[pid] for pid in item["project_ids"] if pid in code_by_project}):
            candidates.append({"ticker": code, "url": item["url"], "source_sha256": item["sha256"],
                               "origin": "archived-v3-source", "headline": item.get("title") or "",
                               "published_on": item.get("publication_date"), "native_receipt_sha256": item.get("receipt_sha256"),
                               "source_manifest_sha256": manifest_sha,
                               "declared_project_ids": sorted(pid for pid in item["project_ids"] if code_by_project.get(pid) == code)})
    return candidates


def _download(candidates, store, root, fetch):
    entries = {item["url"]: {**_index_plan(item["url"]), "publisher_reference": item["catalogue"]["url"],
                             "max_bytes": 64 * 1024 * 1024} for item in candidates}
    capture_sha, captures = _run_intake(list(entries.values()), store, root, fetch)
    by_url = {row["url"]: row for row in captures}
    for candidate in candidates:
        row = by_url[candidate["url"]]
        response = row["response"]
        yield {**candidate, "download_status": row["status"],
               "source_sha256": response["sha256"] if row["status"] == "FETCHED" else None,
               "native_receipt_sha256": capture_sha}


def _report(candidate, store, cache):
    digest = candidate["source_sha256"]
    if not digest:
        return {**candidate, "screen": "not-downloaded"}
    try:
        payload = store.read(digest)
        if not payload.startswith(b"%PDF-"):
            return {**candidate, "screen": "non-pdf-response"}
        result = parse_jorc_report(payload, digest, cache=cache)
    except (OSError, IntegrityError):
        return {**candidate, "screen": "missing-or-invalid-original"}
    except DocumentError as error:
        return {**candidate, "screen": "pdf-unreadable", "diagnostic": str(error)}
    return {**candidate, "screen": "parsed", **result}


def _csv(path, fields, rows):
    def safe(value):
        text = "" if value is None else str(value)
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows({key: safe(row.get(key)) for key in fields} for row in rows)
    return sha256(path.read_bytes()).hexdigest()


_NUMERIC_FIELDS = ("tonnage", "treo", "ndpr", "mreo", "dy_oxide", "tb_oxide")


def _candidate_cells(row):
    matches = defaultdict(list)
    for cell in row.get("cells", []):
        if cell.get("role") == "ore_mt":
            matches["tonnage"].append(cell)
            continue
        header = cell.get("chemical_basis") or re.sub(r"\s*[\[(](?:ppm|%)[\])]\s*$", "", cell.get("header") or "", flags=re.I)
        for field, expression in (("treo", r"\bTREO\b"), ("ndpr", r"\bNdPr\b"),
                                  ("mreo", r"\bMREO\b"), ("dy_oxide", r"\bDy2O3\b"), ("tb_oxide", r"\bTb4O7\b")):
            if cell.get("unit") and re.fullmatch(expression, header, flags=re.I):
                matches[field].append(cell)
    return {name: f"{cells[0]['text']} {cells[0]['unit']}" for name, cells in matches.items() if len(cells) == 1}


def _columns(document, key):
    for row in document.get(key, []):
        yield {"ticker": document["ticker"], "announcement_date": document["published_on"], "title": document["headline"],
               "source_sha256": document["source_sha256"], "page_number": row["physical_page"],
               "table_index": row.get("table_index"), "row_index": row.get("row_index"),
               "classification": row.get("category"), "table_kind": row.get("table_kind"),
               "criterion": row.get("criterion"), "section": row.get("section"), **_candidate_cells(row),
               "locator": row["locator"], "row_data_json": canonical_json(row)}


def run_jorc_pipeline(profile_path, store_path, out, *, codes, limit=5, as_of=None, source_manifest=None,
                      publisher_plan=None, fetcher=fetch_public, pause=sleep, request_interval=3.0, publisher_http_backend="standard"):
    """Build a verifiable research candidate corpus from declared public captures or an existing CAS."""
    if type(limit) is not int or not 1 <= limit <= 20 or not 0 <= request_interval <= 10:
        raise ValueError("JORC collection limits must be bounded")
    if not codes or len(codes) > 93 or len(codes) != len(set(codes)) or any(not _TICKER.fullmatch(code) for code in codes):
        raise ValueError("Invalid JORC ticker cohort")
    if source_manifest and publisher_plan:
        raise ValueError("Offline replay and live publisher acquisition are separate modes")
    profile = load_profile(profile_path)
    registry = load_registry(profile.registry_path)
    code_by_project = {p.project_id: p.listing_code for p in registry.projects if p.listing_code in codes}
    store = ContentStore(store_path)
    day = date.fromisoformat(as_of) if as_of else datetime.now(TIMEZONE).date()
    out.mkdir(parents=True, exist_ok=True)

    # Exchange API and originals keep their existing transport. Declared issuer catalogues can opt in.
    if publisher_http_backend not in {"standard", "scrapling"} or (
            publisher_http_backend != "standard" and publisher_plan is None):
        raise ValueError("A publisher HTTP backend requires a live publisher plan")
    publisher_fetch = fetcher
    if publisher_http_backend == "scrapling":
        from .scrapling_http import fetch_scrapling

        publisher_fetch = fetch_scrapling
    made_request = False

    def paced(transport, *args, **kwargs):
        nonlocal made_request
        if made_request and request_interval:
            pause(request_interval)
        made_request = True
        return transport(*args, **kwargs)

    paced_fetch = partial(paced, fetcher)
    paced_publisher = partial(paced, publisher_fetch)

    catalog_sha = None
    if source_manifest:
        candidates = _limit_by_ticker(_source_candidates(source_manifest, code_by_project), limit)
        coverage = {code: {"mode": "offline"} for code in codes}
    else:
        indexed, coverage = _online_indexes(codes, store, out, day, paced_fetch)
        published, catalog_sha = _publisher_catalogues(publisher_plan, code_by_project, store, out / "publishers",
                                                     paced_publisher, backend=publisher_http_backend)
        candidates = list(_download(_limit_by_ticker(indexed + published, limit), store, out / "downloads", paced_fetch))
    cache = DocumentCache()
    documents = [{**_report(candidate, store, cache),
                  "registry_project_candidates": candidate.get("declared_project_ids",
                      sorted(pid for pid, code in code_by_project.items() if code == candidate["ticker"]))}
                 for candidate in candidates]
    counts = Counter(row["ticker"] for row in documents if row["screen"] == "parsed")
    for code in codes:
        coverage[code]["parsed_pdf_editions"] = counts[code]
    columns = ("ticker", "announcement_date", "title", "source_sha256", "page_number", "table_index", "row_index")
    tables = _csv(out / "ree_jorc_tables.csv", (*columns, "table_kind", "classification", *_NUMERIC_FIELDS, "locator", "row_data_json"),
                  (row for document in documents for row in _columns(document, "resource_rows")))
    methodology = _csv(out / "ree_table1_metallurgy.csv", (*columns, "criterion", "section", "locator", "row_data_json"),
                       (row for document in documents for row in _columns(document, "table_1_sections")))
    editions = sorted({row["source_sha256"] for row in documents if row["screen"] == "parsed"})
    result = {"schema": SCHEMA, "use": "SOURCE_DISCOVERY_ONLY", "status": "PASS" if counts else "BLOCKED",
              "verified_parsed_original_sha256": editions,
              "as_of": day.isoformat(), "ticker_coverage": coverage, "publisher_catalogue_sha256": catalog_sha,
              "documents": documents, "csv_sha256": {"resource_tables": tables, "table_1": methodology}}
    digest = _write_json(out / "ree_jorc_manifest.json", result)
    return {"status": result["status"], "receipt_sha256": digest,
            "total_entries": len(codes), "captured_entries": sum(counts.values())}
