"""Requery an archived government layer for the authorised Census display purpose."""

from collections import defaultdict
from datetime import datetime
from gzip import decompress
from hashlib import sha256
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from .census_display_standard import entry
from .contracts import canonical_json
from .geography import SITE_ROLES, official_point_role, transform_site_to_wgs84
from .government_title_editions import title_identity, verify_native_title_scope
from .issuer_status import index_scope_aliases
from .researcher_resource_rules import GOV_REQUERY
from .sources import ContentStore, fetch_public, public_response_record, validate_capture_proof

SCHEMA = "census-government-layer-requery-v1"
BASIS = "GOV_LAYER_REQUERY"
_WA = ("public-services.slip.wa.gov.au", "/public/rest/services/SLIP_Public_Services/Industry_and_Mining_WFS/MapServer/0/query")
_VIC = ("opendata.maps.vic.gov.au", "/geoserver/wfs")
_GA = ("services.ga.gov.au", "/gis/rest/services/AustralianCriticalMineralsOperatingMinesAndDeposits/MapServer")


def _query(url):
    route = urlsplit(url)
    if route.scheme != "https" or route.netloc != route.hostname or route.fragment:
        raise ValueError("Expected the public HTTPS layer's original URL")
    params = dict(parse_qsl(route.query, strict_parsing=True))
    target = route.hostname, route.path
    if target == _VIC and params.get("typeNames") == "open-data-platform:minten" and params.get("request") == "GetFeature":
        return route, params, "VIC"
    if target == _WA and "where" in params:
        return route, params, "WA"
    if route.hostname == _GA[0] and route.path in {f"{_GA[1]}/{n}/query" for n in (5, 6, 7)} and "where" in params:
        return route, params, "GA"
    raise ValueError("URL is outside the approved government layers")


def _url(route, params):
    return route._replace(query=urlencode(params)).geturl()


def _page(url, store, fetcher):
    got = public_response_record(fetcher(url, "GET", 75, 32_000_000, allow_redirects=False), store)
    return got | {"requested_url": url}


def _read(row, store):
    if row["status"] != "FETCHED" or row["http_status"] != 200 or row["requested_url"] != row["final_url"]:
        raise ValueError("Government query could not be read from its exact public endpoint")
    if datetime.fromisoformat(row["at"]).utcoffset() is None:
        raise ValueError("Government requery must record an acquisition time zone")
    body = store.read(row["sha256"])
    if len(body) != row["bytes"]:
        raise ValueError("Government query length does not match its receipt")
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("error") or data.get("exceptions"):
        raise ValueError("Government query returned a service error")
    return data


def _page_config(params, kind):
    if kind == "VIC":
        return "startIndex", "count", int(params.get("startIndex", 0)), int(params.get("count", 1000)), "tno"
    return "resultOffset", "resultRecordCount", int(params.get("resultOffset", 0)), int(params.get("resultRecordCount", 500)), (
        "site_code" if kind == "WA" else "objectid")


def _count_query(route, params):
    return _url(route, {"where": params["where"], "f": "json", "returnCountOnly": "true"})


def _walk(row, store, get):
    """Run a query transcript or validate the exact same transcript offline."""
    route, params, kind = _query(row["query_url"])
    offset_key, limit_key, offset, size, identity = _page_config(params, kind)
    if offset < 0 or size <= 0:
        raise ValueError("Invalid historical layer page size or offset")
    expected_count = None if kind == "VIC" else _read(get(_count_query(route, params)), store)["count"] - offset
    request = row["query_url"]
    features, seen, pages = [], set(), []
    while True:
        page = get(request)
        data = _read(page, store)
        if kind == "VIC":
            if data.get("type") != "FeatureCollection" or not isinstance(data.get("numberMatched"), int):
                raise ValueError("WFS must report its matching feature count and CRS")
            crs = data.get("crs", {}).get("properties", {}).get("name")
            if crs != "urn:ogc:def:crs:EPSG::7844":
                raise ValueError("Unexpected WFS CRS")
            if expected_count is None:
                expected_count = data["numberMatched"] - offset
            if data["numberMatched"] != expected_count + int(params.get(offset_key, 0)):
                raise ValueError("WFS feature count changed during pagination")
        else:
            wkid = 7844 if kind == "WA" else 4283
            if (data.get("spatialReference", {}).get("wkid"), data.get("geometryType")) != (wkid, "esriGeometryPoint"):
                raise ValueError("Unexpected ArcGIS geometry or CRS")
        batch = data["features"]
        if not isinstance(batch, list) or (kind == "VIC" and data.get("numberReturned") != len(batch)):
            raise ValueError("Unexpected government feature response")
        for feature in batch:
            record = feature["properties" if kind == "VIC" else "attributes"]
            key = feature.get("id") if kind == "VIC" else record.get(identity)
            if not key or key in seen:
                raise ValueError("Unstable feature identifiers across government pages")
            seen.add(key)
            features.append((page["sha256"], feature))
        pages.append(page["sha256"])
        if len(features) == expected_count and not data.get("exceededTransferLimit"):
            return features, pages, kind
        if not batch or len(features) >= expected_count:
            raise ValueError("Government pagination did not reconcile with the matching feature count")
        offset += len(batch)
        request = _url(route, params | {offset_key: offset, limit_key: size, **(
            {"orderByFields": params.get("orderByFields", identity)} if kind != "VIC" else {})})


def acquire_requeries(missing, cutoff, store, fetcher=fetch_public):
    """Record the unmodified query first, including complete native response pages."""
    records = []
    for source in missing:
        for url in source["urls"]:
            try:
                _query(url)
            except ValueError:
                continue
            row = {"old_sha256": source["sha256"], "query_url": url, "query_parameters": dict(parse_qsl(urlsplit(url).query)),
                   "availability_basis": BASIS, "responses": []}
            first = _page(url, store, fetcher)
            row["responses"].append(first)
            def get(request):
                if request == url:
                    return first
                response = _page(request, store, fetcher)
                row["responses"].append(response)
                return response
            try:
                features, pages, kind = _walk(row, store, get)
                row.update(page_sha256s=pages, new_sha256=pages[0], feature_count=len(features), layer=kind,
                           acquired_at=first["at"], status="PASS", replaced_exact_bytes=pages[0] == source["sha256"])
            except (ValueError, KeyError, TypeError) as error:
                row.update(status="BLOCKED", detail=str(error))
            records.append(row)
    receipt = {"schema": SCHEMA, "cutoff": cutoff, "layers": records}
    return receipt, store.put(canonical_json(receipt).encode())


def _aliases(project):
    return {_fold(value) for value in index_scope_aliases(project) if len(_fold(value)) >= 5}


def _fold(value):
    return " ".join(re.findall(r"[a-z\d]+", value.casefold()))


_STATE = {"西澳大利亞州":"WA", "北領地":"NT", "維多利亞州":"VIC", "南澳大利亞州":"SA",
          "昆士蘭州":"QLD", "新南威爾斯州":"NSW", "塔斯馬尼亞州":"TAS"}
_PROJECT = re.compile(r"(.+?) (?:Heavy )?(?:Rare Earths?|REE)(?: and (?:Heavy Minerals|Niobium|Mineral Sands))? Project", re.I)


def _statement_sites(registry, cells):
    """Resolve a commodity suffix only with an independent, same-state resource heading."""
    sites = {}
    owners = defaultdict(set)
    for pid, project in registry.items():
        state = _STATE.get(getattr(project, "state", ""))
        name, _, scope = project.name.partition(" — ")
        match = _PROJECT.fullmatch(name)
        if not state or not match:
            continue
        alias = _fold(match[1])
        owners[state,alias].add(pid)
        # Never collapse a named deposit, licence, block or area to its parent.
        if scope and not re.fullmatch(r"(?:As at \d{1,2} [A-Za-z]+ \d{4}|TOTAL INDICATED RESOURCES) resource scope", scope, re.I):
            continue
        anchors = cells.get(pid, {}).get("mre_scope", {}).get("entries", ())
        if len(anchors) != 1 or len(alias)<5:
            continue
        anchor, = anchors
        proof = anchor["evidence"]
        meta = proof.get("metadata", {})
        identified = anchor.get("statement_id") or (meta.get("scope_witness")==anchor["value"]
                     and meta.get("scope_locator") and meta.get("temporal_decision_id"))
        if (not identified or not proof.get("sha256") or not proof.get("page")
                or "OCR_UNCHECKED" in anchor.get("badges", ()) or anchor.get("evidence_grade") == "OCR_UNCHECKED"):
            continue
        heading = _fold(anchor["value"])
        if re.search(r"\b" + re.escape(alias) + r"\b", heading) and re.search(r"\bresource(?:s)?\b", heading):
            sites[pid] = dict(name=alias, state=state, statement_id=anchor.get("statement_id"),
                              scope=anchor["value"], sha256=proof["sha256"], page=proof["page"],
                              locator=meta.get("scope_locator") or proof.get("locator"))
    return {pid:s for pid,s in sites.items() if len(owners[s["state"],s["name"]])==1}


def _matched_point(project, kind, feature, site=None):
    attrs = feature["attributes"]
    columns = ("short_name", "site_title", "proj_title") if kind == "WA" else ("projectname",)
    registered = _aliases(project)
    if not any(_fold(attrs.get(column) or "") in registered for column in columns):
        state = "WA" if kind == "WA" else attrs.get("state")
        roles = ("short_name", "site_title") if kind == "WA" else ("projectname",)
        if (not site or state != site["state"] or not any(_fold(attrs.get(k) or "")==site["name"] for k in roles)
                or not re.search(r"rare earth|\bree\b", attrs.get("commodities") or attrs.get("site_commo") or "", re.I)):
            return None
    else:
        site = None
    native_role = attrs.get("site_type_") or attrs.get("status") or ""
    role = official_point_role(native_role.split(" - ", 1)[0])
    if role not in SITE_ROLES:
        return None
    if not re.search(r"rare earth|\bree\b|monazite|xenotime|mineral sands|niobium", str(attrs), re.I):
        return None
    point = feature["geometry"]
    crs = "EPSG:7844" if kind == "WA" else "EPSG:4283"
    longitude, latitude = transform_site_to_wgs84(point["x"], point["y"], crs)
    if not (-45 < latitude < -10 and 110 < longitude < 155):
        return None
    value = f"{latitude:.6f}, {longitude:.6f}"
    identity = attrs.get("site_code") or attrs["objectid"]
    quote = canonical_json({k: attrs.get(k) for k in columns} | {"role": role, "native_geometry": point, "native_crs": crs})
    return "coordinates", value, identity, quote, {**({"statement_site": site} if site else {}), "unit": "degrees", "geometry_role": "GOVERNMENT_SITE_POINT",
        "latitude": str(latitude), "longitude": str(longitude), "datum": "WGS84", "native_coordinates": point,
        "transformation": f"{crs} to EPSG:4326"}


def _matched_title(cells, feature, scoped_titles):
    props = feature["properties"]
    if str(props.get("statusldsc", "")).casefold() != "currently active":
        return None
    code = title_identity(props["tno"])
    reported = {title_identity(token) for item in cells["tenements"]["entries"]
                for token in re.findall(r"\b[A-Z]+\d+\b", str(item["value"]))}
    if code in reported or code in scoped_titles:
        quote = canonical_json({"tno": props["tno"], "status": props["statusldsc"]})
        return "tenements", code, feature["id"], quote, {"title_scope_evidence": scoped_titles.get(code)}
    return None


def review_requery_titles(bindings, registry, survey):
    """Revalidate official title identifiers against previously registered issuer scope."""
    titles = defaultdict(dict)
    for binding in bindings:
        if binding["jurisdiction"] != "VIC" or not binding.get("scope"):
            continue
        scope = binding["scope"]
        capture = scope["source_capture_sha256"]
        try:
            validate_capture_proof(survey.cas, capture, scope["source_sha256"], survey.research_timezone)
            native = verify_native_title_scope(binding, registry[binding["project_id"]], survey.editions_by_capture,
                                               {capture}, survey.cas, survey.cache)
        except (ValueError, OSError):
            continue
        if native:
            titles[binding["project_id"]][title_identity(binding["tenement_id"])] = native
    return titles


def requery_options(receipt_sha, store, missing, board, registry, cutoff, *, title_scopes=None):
    """Keep the old identifier fixed and project only verified native features."""
    if not receipt_sha:
        return {}, [], set()
    receipt = json.loads(store.read(receipt_sha))
    if (receipt["schema"], receipt["cutoff"]) != (SCHEMA, cutoff):
        raise ValueError("Government requery was not issued for this Census cutoff")
    prior = {row["sha256"]: row for row in missing}
    cells = {p["project_id"]: p["cells"] for p in board["projects"]}
    options, recovered = defaultdict(list), set()
    title_scopes = title_scopes or {}
    sites = _statement_sites(registry, cells)
    for row in receipt["layers"]:
        if row["query_url"] not in prior[row["old_sha256"]]["urls"] or row["availability_basis"] != BASIS:
            raise ValueError("Government requery does not match the original registered request")
        if row["status"] != "PASS":
            continue
        responses = {x["requested_url"]: x for x in row["responses"]}
        features, pages, kind = _walk(row, store, responses.__getitem__)
        if (pages, pages[0], len(features), kind) != (row["page_sha256s"], row["new_sha256"], row["feature_count"], row["layer"]):
            raise ValueError("Government requery transcript differs from the recorded edition")
        recovered.add(row["old_sha256"])
        for pid in sorted({pid for pid, _ in prior[row["old_sha256"]]["cells"]}):
            for digest, feature in features:
                result = (_matched_title(cells[pid], feature, title_scopes.get(pid, {})) if kind == "VIC"
                          else _matched_point(registry[pid], kind, feature, sites.get(pid)))
                if result is None:
                    continue
                field, value, identity, quote, extra = result
                proof = {"sha256": digest, "source_sha256": digest, "page": None, "locator": f"feature={identity}",
                         "quote": quote, "url": row["query_url"], "rule_id": GOV_REQUERY, "published_at": None,
                         "metadata": {"old_sha256": row["old_sha256"], "query_url": row["query_url"],
                            "capture_at": row["acquired_at"], "availability_basis": BASIS,
                            "represented_cutoff": cutoff, "receipt_sha256": receipt_sha, "title_scope_evidence": extra.pop("title_scope_evidence", None)}}
                options[pid, field].append({**proof, "rule_id": GOV_REQUERY, "candidate_value": value, "blocking_reason": "",
                    "attempt_result": "LOCATED", "read_method": ["government_native_feature"],
                    "entry": entry(value, "SOURCE_EVIDENCE", proof, **extra)})
    return dict(options), receipt["layers"], recovered


def requery_from_candidate(candidate, assets, out):
    """Execute the authorised online stage against an immutable Census candidate."""
    manifest = json.loads((candidate / "manifest.json").read_bytes())
    board = (candidate / "census.json").read_bytes()
    ledger = (candidate / "census_field_binding_loop.json.gz").read_bytes()
    for name, raw in (("census.json", board), ("census_field_binding_loop.json.gz", ledger)):
        if sha256(raw).hexdigest() != manifest["artifacts"][name]:
            raise ValueError("Government requery base does not match its held manifest")
    data = json.loads(decompress(ledger))
    routes = data.get("government_requery", {}).get("baseline_routes") or data["missing_originals"]
    store = ContentStore(assets)
    receipt, sha = acquire_requeries(routes, json.loads(board)["cutoff"], store)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(store.read(sha))
    passed = sum(row["status"] == "PASS" for row in receipt["layers"])
    return {"status": "PASS" if passed and passed == len(receipt["layers"]) else "BLOCKED",
            "receipt_sha256": sha, "passed": passed, "layers": len(receipt["layers"])}


def coordinate_matches(receipt_sha, store, missing, board, registry, cutoff, project_ids, references):
    """Traverse all layers. Native points, title polygons and proximity have distinct roles."""
    from math import radians, sin, cos, asin, sqrt

    def distance(p,q):
        lat,lon,x,y = map(radians,(*p,*q))
        return round(12742*asin(sqrt(sin((x-lat)/2)**2+cos(lat)*cos(x)*sin((y-lon)/2)**2)),3)

    routes = [{**row, "cells":[[pid,"coordinates"] for pid in sorted(project_ids)]} for row in missing]
    options, layers, _ = requery_options(receipt_sha,store,routes,board,registry,cutoff)
    for (pid,field),items in options.items():
        if field!="coordinates":
            continue
        for item in items:
            item["entry"]["validation"] = "government_native_feature"
            item["metadata"]["matched_by"] = ("registered_name_and_resource_heading" if item["entry"].get("statement_site")
                                              else "registered_name_or_alias")
    matches = defaultdict(list)
    for layer in layers:
        for sha in layer["page_sha256s"]:
            for feature in json.loads(store.read(sha))["features"]:
                if layer["layer"]=="VIC":
                    continue
                native = feature["geometry"]
                if not native:
                    continue
                near = {p:min(distance((float(native["y"]),float(native["x"])),ref) for ref in refs)
                        for p,refs in references.items() if refs}
                close = {p:km for p,km in near.items() if km<=5}
                for p in close:
                    if p in project_ids:
                        matches[p].append({"sha256":sha, "point":native,"km":close,
                                           "ambiguous":len(close)>1,"method":"distance_screen_only"})
    record = {pid:{"layers":len(layers), "name_and_alias_points":len(options.get((pid,"coordinates"),[])),
                   "title_polygons":len(options.get((pid,"tenements"),[])), "distance_matches":matches[pid],
                   "reference_pairs":len(references.get(pid,[]))} for pid in sorted(project_ids)}
    return {k:v for k,v in options.items() if k[1]=="coordinates"},record


# Public entry points for evidence-bound Census readback.
STATE_PREFIXES = _STATE
fold_location_name = _fold
