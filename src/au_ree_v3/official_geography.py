"""Verify official point responses in a separate research source expansion."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

from .contracts import EntityKind, canonical_json
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .documents import DocumentCache, DocumentError
from .geography import (
    SITE_ROLES, TENEMENT_DATASET, TENEMENT_POINT_METHOD, TENEMENT_POINT_POLICY, TENEMENT_POINT_ROLE,
    evaluate_geography_edition, infrastructure_site_compatibility, linked_geography_edition, official_point_role,
    review_tenement_representatives, tenement_publication_url, transform_site_to_wgs84,
)
from .sources import (
    CAPTURE_SCHEMA, ContentStore, IntegrityError, fetch_public, public_response_record, validate_capture_proof,
    validate_edition_proofs,
)


OFFICIAL_POINTS_SCHEMA = "government-native-point-candidates-v1"
GOVERNMENT_EDITION_POLICY = "government-point-dataset-edition-v1"
GOVERNMENT_EDITION_POLICY_V2 = "government-point-dataset-edition-v2"
GOVERNMENT_POINT_SCOPE = "government-point-dataset-scoped-review-v1"
GOVERNMENT_POINT_ORIGIN = "GOVERNMENT_SITE_POINT"
GOVERNMENT_COORDINATE_ORIGINS = frozenset({GOVERNMENT_POINT_ORIGIN, TENEMENT_POINT_ROLE})
_GA_PRODUCT_URL = "https://pid.geoscience.gov.au/dataset/ga/150802"
_GA_FEATURE_SOURCE = "Australian Critical Minerals Map 2025, https://doi.org/10.26186/150802"
_GA_CITATION_URL = "https://api.datacite.org/dois/10.26186/150802"
_GA_LAYERS = {"GA_CRITICAL_LAYER_5": "DevelopingMines", "GA_CRITICAL_LAYER_6": "CareMaintenanceMines",
              "GA_CRITICAL_DEPOSITS": "MineralDeposit"}
_MONTH_NAMES = "January February March April May June July August September October November December".split()


@dataclass(frozen=True, slots=True)
class OfficialPointLayer:
    host: str
    path: str
    id_field: str
    role_field: str
    project_field: str | None
    commodity_field: str
    crs: str
    datum: str


_POINT_DATASETS = {
    "WA_MINEDEX": OfficialPointLayer(
        "services.slip.wa.gov.au", "/public/rest/services/SLIP_Public_Services/Industry_and_Mining/MapServer/0",
        "site_code", "site_type_", "proj_code", "site_commo", "EPSG:7844", "GDA2020",
    ),
    "GA_CRITICAL_DEPOSITS": OfficialPointLayer(
        "services.ga.gov.au", "/gis/rest/services/AustralianCriticalMineralsOperatingMinesAndDeposits/MapServer/7",
        "objectid", "status", None, "commodities", "EPSG:4283", "GDA94",
    ),
    "GA_OZMIN": OfficialPointLayer(
        "services.ga.gov.au", "/gis/earthresource/ows",
        "ENO", "CLASS", None, "COMMODITY_CODES", "EPSG:4283", "GDA94",
    ),
}

for _layer_number in (5, 6):
    _deposits = _POINT_DATASETS["GA_CRITICAL_DEPOSITS"]
    _POINT_DATASETS[f"GA_CRITICAL_LAYER_{_layer_number}"] = replace(
        _deposits, path=_deposits.path[:-1] + str(_layer_number),
    )


def _point_index(payload, dataset):
    layer = _POINT_DATASETS[dataset]
    if dataset == "GA_OZMIN":
        reported = payload.get("crs", {}).get("properties", {}).get("name", "")
        authorised_codes = {layer.crs, "urn:ogc:def:crs:EPSG::" + layer.crs.split(":")[1]}
        crs_matches = reported in authorised_codes
        valid_type = payload.get("type") == "FeatureCollection"
        def point(feature):
            return feature["properties"], feature["geometry"]
    else:
        reference = payload.get("spatialReference", {})
        codes = {f"EPSG:{reference[key]}" for key in ("wkid", "latestWkid") if key in reference}
        crs_matches = codes == {layer.crs}
        valid_type = payload.get("geometryType") == "esriGeometryPoint"
        def point(feature):
            geometry = feature["geometry"]
            return feature["attributes"], {"type": "Point", "coordinates": [geometry["x"], geometry["y"]]}
    total = payload.get("numberMatched")
    truncated = payload.get("exceededTransferLimit") or (type(total) is int and total != len(payload.get("features", ())))
    if not valid_type or not crs_matches or truncated:
        raise IntegrityError("Official feature response geometry, CRS or completeness differs from its contract")
    found = {}
    for feature in payload["features"]:
        attributes, geometry = point(feature)
        identity = attributes[layer.id_field]
        coordinates = geometry.get("coordinates", ())
        if (not identity or identity in found or geometry.get("type") != "Point" or len(coordinates) != 2
                or not all(type(value) in {int, float} and math.isfinite(value) for value in coordinates)
                or not (110 <= coordinates[0] <= 156 and -45 <= coordinates[1] <= -10)):
            raise IntegrityError("Official native point has ambiguous identity or unsupported coordinates")
        found[identity] = attributes, geometry
    return found


def _is_government_layer(url, dataset, *, metadata=False):
    layer = _POINT_DATASETS[dataset]
    parsed = urlsplit(url)
    expected = layer.path if metadata or dataset == "GA_OZMIN" else layer.path + "/query"
    return parsed.scheme == "https" and parsed.netloc == layer.host and parsed.path == expected


HISTORICAL_POINT_SCHEMA = "historical-government-point-recovery-v1"
_HISTORICAL_POINTS = "spatial_point_quality.csv"
_HISTORICAL_POINTS_SHA = "11ede840da25bb5ec3e50f69a986a03dc5dbfe26baecb51a489de826eed1e777"
_HISTORICAL_LAYER_LABELS = {
    "WA_MINEDEX": ("WA_MINEDEX",),
    "GA2025": ("GA_CRITICAL_LAYER_5", "GA_CRITICAL_LAYER_6", "GA_CRITICAL_DEPOSITS"),
}


def _historical_routes(rows, assets):
    urls = defaultdict(set)
    for asset in assets:
        if asset["role"] == "snapshot":
            urls[asset["sha256"]].add(asset["url"])
    routes = defaultdict(list)
    for row in rows:
        label = row["dataset"]
        if label not in _HISTORICAL_LAYER_LABELS:
            continue
        digest = row["source_sha256"]
        approved = []
        for url in sorted(urls[digest]):
            parsed = urlsplit(url)
            if (label == "WA_MINEDEX" and parsed.scheme == "https"
                    and parsed.netloc == "public-services.slip.wa.gov.au"
                    and parsed.path == "/public/rest/services/SLIP_Public_Services/Industry_and_Mining_WFS/MapServer/0/query"):
                approved.append(("WA_MINEDEX", url))
            approved.extend((key, url) for key in _HISTORICAL_LAYER_LABELS[label] if _is_government_layer(url, key))
        if len(approved) != 1:
            raise IntegrityError(f"V2 point source lacks one archived government layer: {digest}")
        dataset, url = approved[0]
        routes[dataset, digest, url].append(row)
    return routes


def _point_query(dataset, rows):
    layer = _POINT_DATASETS[dataset]
    ids = sorted({row["native_feature_id"] for row in rows})
    pattern = r"S[0-9]+" if dataset == "WA_MINEDEX" else r"[0-9]+"
    if not ids or any(not re.fullmatch(pattern, native_id) for native_id in ids):
        raise IntegrityError("V2 point locator does not match the layer's native identifier")
    values = ",".join(f"'{native_id}'" if dataset == "WA_MINEDEX" else native_id for native_id in ids)
    params = {"f": "json", "where": f"{layer.id_field} IN ({values})", "outFields": "*",
              "outSR": layer.crs.split(":")[1], "returnGeometry": "true"}
    return f"https://{layer.host}{layer.path}/query?{urlencode(params)}"


def _point_recovery(row, dataset, points, capture):
    layer = _POINT_DATASETS[dataset]
    locator = row["native_feature_id"]
    identity = locator if dataset == "WA_MINEDEX" else int(locator)
    row_crs = {"7844": "EPSG:7844", "GDA94": "EPSG:4283"}.get(row["export_crs"], row["export_crs"])
    result = {
        "project_id": row["project_id"], "native_id": locator, "native_id_field": layer.id_field,
        "historical_locator": row["locator"], "historical_crs": row_crs, "capture_crs": layer.crs,
        "source_sha256": capture["source_sha256"], "state": "CANDIDATE",
        "feature_effective_date": None, "location_role": None, "native_role": None, "geometry": None,
        "comparison": ("SOURCE_UNAVAILABLE" if capture["status"] != "FETCHED" else
                       "INVALID_LAYER_RESPONSE" if "layer_error" in capture else "NATIVE_FEATURE_NOT_LOCATED"),
    }
    if identity in points:
        properties, geometry = points[identity]
        original = [Decimal(row[key]) for key in ("longitude", "latitude")]
        same_precision = all(
            Decimal(str(now)).quantize(expected) == expected
            for now, expected in zip(geometry["coordinates"], original, strict=True)
        )
        native_role = properties.get(layer.role_field)
        result.update(geometry=geometry, native_role=native_role, location_role=official_point_role(native_role),
                      historical_coordinates=[str(value) for value in original],
                      comparison="CRS_DIFFERS" if row_crs != layer.crs else
                      "MATCH_AT_HISTORICAL_PRECISION" if same_precision else "COORDINATES_DIFFER")
    return result


def _same_point_request(dataset, requested, final):
    redirected = urlsplit(final)
    return (_is_government_layer(final, dataset) and not redirected.fragment
            and parse_qs(redirected.query, keep_blank_values=True)
            == parse_qs(urlsplit(requested).query, keep_blank_values=True))


def _read_point_capture(dataset, url, store, recorded, fetcher, timezone):
    fields = ("requested_url", "final_url", "acquired_at", "status", "http_status", "source_sha256", "receipt_sha256")
    if recorded is None:
        response = fetcher(url, "GET", 18, 12_000_000)
        capture = {"requested_url": url, "final_url": response.final_url, "acquired_at": response.at,
                   "status": response.status, "http_status": response.http_status,
                   "source_sha256": None, "receipt_sha256": None}
        if response.status == "FETCHED":
            if not _same_point_request(dataset, url, response.final_url):
                capture["status"] = "GOVERNMENT_QUERY_REDIRECTED"
            elif response.http_status != 200 or not response.payload:
                capture["status"] = "INCOMPLETE_RESPONSE"
            else:
                stored = public_response_record(response, store)
                capture["source_sha256"] = stored["sha256"]
                receipt = {
                    **{key: capture[key] for key in ("requested_url", "final_url", "acquired_at", "http_status")},
                    "schema": CAPTURE_SCHEMA, "status": "PUBLIC_CAPTURED", "method": "ANONYMOUS_HTTPS_GET",
                    "kind": "json", "response_mime": response.response_mime, "sha256": capture["source_sha256"],
                    "bytes": stored["bytes"],
                    "acquired_at_utc": datetime.fromisoformat(response.at).astimezone(UTC).isoformat(),
                }
                capture["receipt_sha256"] = store.put(canonical_json(receipt).encode())
    else:
        capture = {key: recorded[key] for key in fields}
    if capture["status"] != "FETCHED":
        if capture["source_sha256"] is not None or capture["receipt_sha256"] is not None:
            raise IntegrityError("A failed point request cannot attest source bytes")
        return capture, {}, ()
    digest, receipt_sha = capture["source_sha256"], capture["receipt_sha256"]
    receipt = json.loads(store.read(receipt_sha))
    if (any(capture[key] != receipt[key] for key in ("requested_url", "final_url", "acquired_at", "http_status"))
            or not _same_point_request(dataset, url, receipt["final_url"])):
        raise IntegrityError("Point capture metadata differs from its verified query receipt")
    try:
        proof = validate_capture_proof(store, receipt_sha, digest, timezone)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        if recorded is not None and recorded.get("layer_error") != str(error):
            raise
        capture["layer_error"] = str(error)
        return capture, {}, ()
    try:
        return capture, _point_index(json.loads(store.read(digest)), dataset), (proof,)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        capture["layer_error"] = str(error)
        return capture, {}, (proof,)


def replay_historical_points(v2_root, store_path, *, prior=None, fetcher=fetch_public):
    """Recover published managed-layer features without assigning release eligibility."""
    from .migration.baseline import BASELINES, PinnedRepository, checked_csv
    from .migration.project_registry import ARCHIVE, ASSETS, RESEARCH_CUTOFF, TIMEZONE, V2_ARCHIVE_FILES

    if store_path.resolve().is_relative_to(v2_root.resolve()):
        raise ValueError("Write point captures outside the V2 reference checkout")
    repo = PinnedRepository(v2_root)
    data = repo.read("engineering", f"{ARCHIVE}/{_HISTORICAL_POINTS}")
    assets = repo.read("engineering", f"{ARCHIVE}/{ASSETS}")
    if data is None or assets is None:
        raise ValueError("Frozen V2 point rows or asset manifest unavailable")
    if sha256(data).hexdigest() != _HISTORICAL_POINTS_SHA or sha256(assets).hexdigest() != V2_ARCHIVE_FILES[ASSETS][1]:
        raise IntegrityError("V2 government point reference fingerprints differ")

    store = ContentStore(store_path)
    cutoff = RESEARCH_CUTOFF.isoformat()
    timezone = ZoneInfo(TIMEZONE)
    routes = _historical_routes(checked_csv(data), json.loads(assets))
    recorded = {}
    if prior is not None:
        if prior["schema"] != HISTORICAL_POINT_SCHEMA or prior["archive_sha256"] != _HISTORICAL_POINTS_SHA:
            raise IntegrityError("Recorded point receipt does not refer to the fixed V2 archive")
        recorded = {row["requested_url"]: row for row in prior["captures"]}
        expected = {_point_query(dataset, rows) for (dataset, _, _), rows in routes.items()}
        if len(recorded) != len(prior["captures"]) or set(recorded) != expected:
            raise IntegrityError("Recorded point receipt does not cover the exact native queries")
    captures, results = [], []
    for (dataset, digest, archive_url), rows in sorted(routes.items()):
        url = _point_query(dataset, rows)
        capture, points, proofs = _read_point_capture(dataset, url, store, recorded.get(url), fetcher, timezone)
        if capture["source_sha256"]:
            capture["temporal_decision"] = evaluate_geography_edition(
                {"sha256": capture["source_sha256"], "publication_date": None,
                 "acquired_at": capture["acquired_at"], "reacquired_at": None},
                {"cutoff": cutoff}, proofs,
            ).to_dict()
        capture.update(dataset=dataset, historical_sha256=digest, historical_url=archive_url)
        captures.append(capture)
        results.extend(_point_recovery(row, dataset, points, capture) for row in rows)
    matched = sum(row["comparison"] == "MATCH_AT_HISTORICAL_PRECISION" for row in results)
    return {
        "schema": HISTORICAL_POINT_SCHEMA, "archive_sha256": _HISTORICAL_POINTS_SHA,
        "archive_commit": BASELINES["refs"]["engineering"], "cutoff": cutoff, "timezone": TIMEZONE,
        "status": "PASS" if results and matched == len(results) else "BLOCKED",
        "counts": {"native_routes": len(routes), "historical_points": len(results), "coordinate_matches": matched,
                   "native_features_reread": sum(row["geometry"] is not None for row in results),
                   "formal_coordinates": 0, "formal_infrastructure": 0},
        "captures": captures, "points": sorted(results, key=lambda item: item["project_id"]),
    }


def _known_point(case, edition, expanded, content, timezone, cache):
    dataset = case["dataset"]
    if (case["project_id"] not in edition["project_ids"]
            or not all(_is_government_layer(edition[key], dataset) for key in ("url", "final_url"))):
        raise DocumentError("SCIENTIFIC_CONFLICT", "OFFICIAL_LAYER_OR_PROJECT_DISCOVERY_SCOPE_MISMATCH")
    proofs = validate_edition_proofs(content, edition, timezone)
    decision = evaluate_geography_edition(edition, expanded, proofs)
    if decision.status != "ELIGIBLE" or json.loads(canonical_json(decision.to_dict())) != edition["temporal_decision"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EXACT_OFFICIAL_EDITION_NOT_PROVEN_BY_CUTOFF")
    cache_key = edition["sha256"], dataset
    if cache_key not in cache:
        cache[cache_key] = _point_index(json.loads(content.read(edition["sha256"])), dataset)
    points = cache[cache_key]
    if case["native_id"] not in points:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "NATIVE_POINT_ID_NOT_LOCATED")
    attributes, geometry = points[case["native_id"]]
    return attributes, geometry, decision


def _native_issuer_scope(case, fixed, content, timezone, views):
    from .development import bind_native_quote

    link = case["issuer_point_link"]
    source = linked_geography_edition(fixed, link["source_sha256"], case["project_id"], "pdf")
    if source["sha256"] not in views or len(views[source["sha256"]].pages) < link["page"]:
        decision = evaluate_geography_edition(source, {"cutoff": case["cutoff"]}, validate_edition_proofs(content, source, timezone))
        if decision.status != "ELIGIBLE":
            raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_PROJECT_LINK_NOT_PROVEN_BY_CUTOFF")
        views[source["sha256"]] = DocumentCache().pdf(content.read(source["sha256"]), source["sha256"], link["page"])
    document = views[source["sha256"]]
    anchors = [
        bind_native_quote(document, source["source_key"], link["page"], link[key], key.upper())
        for key in ("project_quote", "distinctive_subsite_quote")
    ]
    marker = link["same_site_marker"]
    site_code = re.fullmatch(r"([A-Za-z]+)\s*([0-9]+)", marker)
    token = r"\s*".join(site_code.groups()) if site_code else re.escape(marker)
    if not marker or not all(re.search(rf"\b{token}\b", value, re.I)
                            for value in (case["native_site_name"], anchors[1].quote)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "DISTINCTIVE_NATIVE_SUBSITE_IDENTIFIER_UNBOUND")
    return {"source_sha256": source["sha256"], "source_url": source["url"],
            "role": "ISSUER_PROJECT_AND_DISTINCTIVE_SUBSITE_LINK", "anchors": [item.to_dict() for item in anchors]}


def _point_candidate(case, edition, expanded, content, timezone, cache, fixed, fixed_content, views):
    dataset = case["dataset"]
    layer = _POINT_DATASETS[dataset]
    properties, geometry, decision = _known_point(case, edition, expanded, content, timezone, cache)
    native_role = properties.get(layer.role_field)
    role = official_point_role(native_role)
    raw_accuracy = properties.get("ACCURACY_M")
    accuracy = raw_accuracy if type(raw_accuracy) in {float, int} and math.isfinite(raw_accuracy) and raw_accuracy >= 0 else None
    native_project = (properties.get(layer.project_field) or "").strip() if layer.project_field else None
    commodity = properties.get(layer.commodity_field) or ""
    name = next((properties[key] for key in ("site_title", "projectname", "OCCURRENCE_NAME")
                 if properties.get(key)), "")
    linkage = None
    issues = ["FEATURE_SURVEY_OR_APPLICABILITY_DATE_UNBOUND"]
    if accuracy is None:
        issues.append("METRIC_POSITIONAL_ACCURACY_UNDISCLOSED")
    if case.get("native_project_id") and native_project != case["native_project_id"]:
        issues.append("NATIVE_GOVERNMENT_PROJECT_ID_MISMATCH")
    if case.get("issuer_point_link") and "NATIVE_GOVERNMENT_PROJECT_ID_MISMATCH" not in issues:
        linkage = _native_issuer_scope({**case, "cutoff": expanded["cutoff"], "native_site_name": name},
                                       fixed, fixed_content, timezone, views)
    if linkage is None:
        issues.append("EXACT_FIXED_PROJECT_TO_GOVERNMENT_SITE_LINK_UNBOUND")
    if role not in SITE_ROLES:
        issues.append("FEATURE_ROLE_OUTSIDE_MINE_OR_DEPOSIT_POINT")
    if case.get("expected_commodity_token") and case["expected_commodity_token"] not in re.split(r"[,\s]+", commodity):
        issues.append("NATIVE_COMMODITY_SCOPE_MISMATCH")
    rejected = {"NATIVE_GOVERNMENT_PROJECT_ID_MISMATCH", "FEATURE_ROLE_OUTSIDE_MINE_OR_DEPOSIT_POINT",
                "NATIVE_COMMODITY_SCOPE_MISMATCH"}.intersection(issues)
    raw_date = properties.get("extract_da")
    observed_extract = datetime.fromtimestamp(raw_date / 1000, UTC).date().isoformat() if type(raw_date) is int else None
    precision = {"positional_accuracy_m": accuracy, "public_visibility": properties.get("point_conf")}
    compatibility = infrastructure_site_compatibility({
        "source_sha256": edition["sha256"], "crs": layer.crs, "geometry": geometry, "location_role": role,
        "locator": {"native_id": properties[layer.id_field]}, "project_link": linkage, "precision": precision,
        "temporal_decision": None,
    })
    return {
        "source_sha256": edition["sha256"], "source_url": edition["url"], "receipt_sha256": edition["receipt_sha256"],
        "location_role": role, "raw_role": native_role,
        "native_entity_kind": {"OFFICIAL_MINE_POINT": EntityKind.MINE.value,
                               "OFFICIAL_DEPOSIT_POINT": EntityKind.DEPOSIT.value}.get(role),
        "native_feature_status": properties.get("site_stage") or properties.get("status"),
        "native_feature_subtype": properties.get("site_sub_t"),
        "native_locator": {"field": layer.id_field, "native_id": properties[layer.id_field], "native_project_id": native_project},
        "registered_relationship": "DISTINCTIVE_ISSUER_SITE_CHECKED" if linkage else "DISCOVERY_ASSOCIATION_ONLY",
        "native_name": name,
        "commodity": commodity, "crs": layer.crs, "datum": layer.datum, "geometry": geometry,
        "geometry_sha256": sha256(canonical_json(geometry).encode()).hexdigest(),
        "precision": precision, "infrastructure_compatibility": compatibility,
        "document_temporality": decision.to_dict(), "feature_effective_date": None,
        "source_extract_date": observed_extract, "feature_classification": "OFFICIAL_NATIVE_POINT",
        "project_link": linkage, "state": "SHADOW", "open_issues": issues,
        "proposed_site_use": "REJECTED" if rejected else "EVIDENCE_INSUFFICIENT",
        "formal_census": False, "formal_infrastructure": False,
        "native_cross_reference": properties.get("OTHER_ID"),
    }


def review_official_point_candidates(bindings_path, fixed_manifest, fixed_assets, expanded_manifest, expanded_assets,
                                     out=None):
    """Reopen official point editions in a separate expansion journal, with no site admission."""
    fixed_path, expanded_path = map(Path, (fixed_manifest, expanded_manifest))
    if out is not None:
        out = Path(out)
        if (out.resolve() in {fixed_path.resolve(), expanded_path.resolve(), Path(bindings_path).resolve()}
                or any(out.resolve().is_relative_to(Path(assets).resolve()) for assets in (fixed_assets, expanded_assets))):
            raise ValueError("Point candidate receipt requires an output outside the locked sources")
    fixed_bytes, expanded_bytes = fixed_path.read_bytes(), expanded_path.read_bytes()
    fixed, expanded, spec = json.loads(fixed_bytes), json.loads(expanded_bytes), json.loads(Path(bindings_path).read_bytes())
    fixed_sha, expanded_sha = (sha256(body).hexdigest() for body in (fixed_bytes, expanded_bytes))
    if (spec["schema"] != OFFICIAL_POINTS_SCHEMA or spec["fixed_manifest_sha256"] != fixed_sha
            or spec["expanded_manifest_sha256"] != expanded_sha or expanded.get("base_manifest_sha256") != fixed_sha
            or len({e["sha256"] for e in fixed["editions"]}) != 144
            or any(fixed[key] != expanded[key] for key in ("schema", "profile_id", "cutoff", "timezone"))
            or expanded.get("purpose") != "EXPANDED_MANIFEST_GOVERNMENT_GEOGRAPHY_SHADOW"):
        raise IntegrityError("Government review requires separate pinned inputs and the fixed research cohort")
    fixed_editions, expanded_editions = defaultdict(list), {}
    for edition in fixed["editions"]:
        fixed_editions[edition["sha256"]].append(edition)
    for edition in expanded["editions"]:
        if edition["sha256"] in fixed_editions:
            raise IntegrityError("Expansion source bodies overlap the fixed research cohort")
        expanded_editions[edition["receipt_sha256"]] = edition
    timezone = ZoneInfo(fixed["timezone"])
    content, fixed_content = ContentStore(Path(expanded_assets)), ContentStore(Path(fixed_assets))
    cases, decoded, views = {}, {}, {}
    for case in spec["cases"]:
        if case["case_id"] in cases or case["dataset"] not in _POINT_DATASETS:
            raise ValueError("Government point bindings require a unique case and a recognized authority")
        row = {"case_id": case["case_id"], "project_id": case["project_id"], "dataset": case["dataset"]}
        cases[case["case_id"]] = row
        try:
            edition = expanded_editions[case["receipt_sha256"]]
            row.update(_point_candidate(case, edition, expanded, content, timezone, decoded,
                                        fixed_editions, fixed_content, views))
        except (OSError, KeyError):
            row.update(state="SOURCE_UNAVAILABLE", open_issues=["EXACT_GOVERNMENT_SOURCE_OR_FIELD_UNAVAILABLE"])
        except DocumentError as error:
            row.update(state=error.outcome, open_issues=[str(error)])
        except IntegrityError as error:
            row.update(state="SCIENTIFIC_CONFLICT", open_issues=[str(error)])

    relations = []
    for edge in spec["cross_authority_comparisons"]:
        first, second = (cases[case_id] for case_id in edge)
        if first["state"] != "SHADOW" or second["state"] != "SHADOW":
            continue
        native_link = (first["native_cross_reference"] == second["native_locator"]["native_id"]
                       and first["native_cross_reference"] is not None)
        agree = first["location_role"] == second["location_role"]
        relations.append({"case_ids": edge, "exact_native_cross_reference": native_link,
                          "source_roles_agree": agree, "scope_equivalence": False,
                          "verdict": "CROSS_AUTHORITY_ROLE_MISMATCH" if native_link and not agree
                          else "SHADOW_NATIVE_LINK" if native_link else "NATIVE_CROSS_REFERENCE_UNBOUND"})
    metadata = []
    for pin in spec["layer_metadata"]:
        edition = expanded_editions[pin["receipt_sha256"]]
        dataset = pin["dataset"]
        if not all(_is_government_layer(edition[key], dataset, metadata=True) for key in ("url", "final_url")):
            raise IntegrityError("Layer metadata comes from another authority")
        proofs = validate_edition_proofs(content, edition, timezone)
        body = json.loads(content.read(edition["sha256"]))
        decision = evaluate_geography_edition(edition, expanded, proofs)
        if body.get("geometryType") != "esriGeometryPoint" or decision.status != "ELIGIBLE":
            raise IntegrityError("Official point metadata lacks exact time proof or the source role")
        metadata.append({
            "dataset": dataset, "source_sha256": edition["sha256"], "source_url": edition["url"],
            "receipt_sha256": edition["receipt_sha256"], "geometry_type": body["geometryType"],
            "layer_name": body["name"], "declared_fields": [field["name"] for field in body["fields"]],
            "snapshot_period": "2025-12" if "as at December 2025" in body.get("description", "") else None,
            "snapshot_kind": "LAYER_PUBLICATION_DESCRIPTION", "feature_measurement_date": None,
            "temporal_decision": decision.to_dict(),
        })
    report = {
        "schema": OFFICIAL_POINTS_SCHEMA, "scope": "EXPANDED_MANIFEST", "cutoff": fixed["cutoff"], "timezone": fixed["timezone"],
        "fixed_manifest_sha256": fixed_sha, "expanded_manifest_sha256": expanded_sha,
        "bindings_sha256": sha256(Path(bindings_path).read_bytes()).hexdigest(),
        "expanded_unique_sha256": len({edition["sha256"] for edition in expanded["editions"]}),
        "decoded_point_responses": len(decoded), "decoded_point_rows": sum(len(points) for points in decoded.values()),
        "cases": list(cases.values()), "cross_authority_relations": relations, "layer_metadata": metadata,
        "formal_census": 0, "formal_infrastructure": 0,
        "status": "FAIL" if any(row["state"] == "SCIENTIFIC_CONFLICT" for row in cases.values())
        else "PASS" if cases and all(row["state"] == "SHADOW" for row in cases.values()) else "BLOCKED",
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(canonical_json(report) + "\n", encoding="utf-8")
    return report


def official_geography_evidence(bindings_path, fixed_manifest, fixed_assets, expanded_manifest,
                               expanded_assets) -> tuple[dict, ...]:
    """Expose validated native feature context without publishing coordinates or site cells."""
    report = review_official_point_candidates(bindings_path, fixed_manifest, fixed_assets, expanded_manifest,
                                              expanded_assets)
    disagreements = {case_id for relation in report["cross_authority_relations"]
                     if relation["verdict"] == "CROSS_AUTHORITY_ROLE_MISMATCH" for case_id in relation["case_ids"]}
    records = []
    for row in report["cases"]:
        if (row["state"] != "SHADOW" or row["proposed_site_use"] != "EVIDENCE_INSUFFICIENT"
                or row["document_temporality"]["status"] != "ELIGIBLE" or not row["native_name"]):
            continue
        layer = _POINT_DATASETS[row["dataset"]]
        accuracy = row["precision"]["positional_accuracy_m"]
        native_id = row["native_locator"]
        context = {
            "source_scope": "EXPANDED_MANIFEST", "expanded_manifest_sha256": report["expanded_manifest_sha256"],
            "source_kind": "OFFICIAL_STRUCTURED_POINT", "source_capture_url": row["source_url"],
            "capture_date": row["document_temporality"]["earliest_proven_public_date"],
            "feature_effective_date": "UNKNOWN_CONTEXT", "temporal_status": "ELIGIBLE",
            "temporal_decision_id": row["document_temporality"]["decision_id"],
            "native_role": row["raw_role"], "geometry_type": row["geometry"]["type"],
            "crs": row["crs"], "datum": row["datum"],
            "positional_accuracy_m": str(accuracy) if accuracy is not None else "UNKNOWN_CONTEXT",
            "registered_relationship": row["registered_relationship"],
        }
        if row["source_extract_date"]:
            context["source_extract_date"] = row["source_extract_date"]
        if row["precision"]["public_visibility"]:
            context["public_visibility"] = row["precision"]["public_visibility"]
        if native_id["native_project_id"]:
            context["native_project_id"] = native_id["native_project_id"]
        if row["case_id"] in disagreements:
            context["cross_authority_comparison"] = "CROSS_AUTHORITY_ROLE_MISMATCH"
        records.append({
            "project_id": row["project_id"], "data_role": row["location_role"], "state": "SHADOW",
            "label": row["native_name"], "reason": ", ".join(row["open_issues"]),
            "source_sha256": row["source_sha256"], "source_capture_sha256": row["receipt_sha256"],
            "source_url": f"https://{layer.host}{layer.path}", "publication_date": "",
            "locator": f"{row['dataset']}: {native_id['field']}={native_id['native_id']}",
            "quote": row["native_name"], "scope": row["registered_relationship"], "context": context,
        })
    return tuple(records)


def government_geography_source_shas(bindings_path):
    """Enumerate point and publisher metadata objects required for cold replay."""
    spec = json.loads(Path(bindings_path).read_bytes())
    if spec["schema"] not in {GOVERNMENT_EDITION_POLICY, GOVERNMENT_EDITION_POLICY_V2}:
        raise IntegrityError("Unsupported government edition policy")
    return {record[key] for collection in (spec["point_responses"], spec["publisher_metadata"],
                                           spec["publisher_release_reference"])
            for record in collection.values() for key in ("source_sha256", "receipt_sha256")}


def government_geography_uses_tenements(bindings_path):
    return bool(bindings_path and json.loads(Path(bindings_path).read_bytes())["schema"] == GOVERNMENT_EDITION_POLICY_V2)


def _government_record(dataset, pin, store, timezone, *, metadata=False):
    digest, receipt = pin["source_sha256"], pin["receipt_sha256"]
    proof = validate_capture_proof(store, receipt, digest, timezone)
    capture = json.loads(store.read(receipt))
    if (not all(_is_government_layer(capture[key], dataset, metadata=metadata) for key in ("requested_url", "final_url"))
            or (not metadata and not _same_point_request(dataset, capture["requested_url"], capture["final_url"]))):
        raise IntegrityError("Government point or metadata belongs to another authority or layer")
    return json.loads(store.read(digest)), capture, proof


def _government_edition(dataset, properties, metadata):
    if metadata.get("geometryType") != "esriGeometryPoint":
        return None
    description = metadata.get("description", "")
    if dataset in _GA_LAYERS:
        token = re.search(r"\bas at ([A-Za-z]+) (\d{4})\b", description)
        if (metadata.get("name") == _GA_LAYERS[dataset] and _GA_PRODUCT_URL in description
                and properties.get("source") == _GA_FEATURE_SOURCE and token and token[1] in _MONTH_NAMES
                and token[2] == "2025"):
            return f"{token[2]}-{_MONTH_NAMES.index(token[1]) + 1:02d}", "GA_DOI_10.26186/150802", token[0]
    elif dataset == "WA_MINEDEX":
        raw = properties.get("extract_da")
        if (metadata.get("name") == "Minedex (DMIRS-001)" and "spatial extract from MINEDEX database" in description
                and any(field.get("name") == "extract_da" and field.get("type") == "esriFieldTypeDate"
                        for field in metadata.get("fields", ())) and type(raw) is int):
            date = datetime.fromtimestamp(raw / 1000, UTC).date().isoformat()
            return date, f"WA_DMIRS-001_EXTRACT_{date}", f"extract_da={raw}"
    return None


def government_edition_decision(dataset, properties, metadata, *, source_sha256, version_reference_sha256,
                                cutoff, capture_proof, acquired_at, publisher_registry=None):
    """Use the exact publisher edition date, retaining the later acquisition clock."""
    edition = _government_edition(dataset, properties, metadata)
    if edition is None:
        return {"status": "BLOCKED", "reason": "DATASET_VERSION_DATE_UNPROVEN"}
    version_date, identity, witness = edition
    proof_date, proof_sha = version_date, version_reference_sha256
    if publisher_registry is not None:
        proof_date, proof_sha = publisher_registry["registered_date"], publisher_registry["source_sha256"]
    proof = TemporalEvidence(source_sha256, "PUBLISHER_EDITION_RECORD", proof_date,
                             f"sha256:{version_reference_sha256}#{identity}:{witness}", proof_sha)
    temporal = evaluate_temporal(source_sha256=source_sha256, cutoff=cutoff, effective_date=version_date,
                                 acquired_at=acquired_at, evidence=(capture_proof, proof))
    eligible = temporal.status == "ELIGIBLE"
    return {"status": "PASS" if eligible else "BLOCKED",
            "reason": "EXACT_DATASET_EDITION_BY_CUTOFF" if eligible else {
                "HISTORICAL_OBSERVATION_AFTER_CUTOFF": "DATASET_VERSION_AFTER_CUTOFF",
                "HISTORICAL_DATE_PRECISION_SPANS_CUTOFF": "DATASET_VERSION_DATE_UNPROVEN",
            }.get(temporal.reason, temporal.reason),
            "dataset_version_date": version_date, "dataset_version_id": identity, "version_witness": witness,
            "time_basis": "GOVERNMENT_DATASET_EDITION_DATE",
            "version_reference_sha256": version_reference_sha256, "publisher_evidence_id": proof.evidence_id,
            "publisher_registry": publisher_registry,
            "temporal_decision": json.loads(canonical_json(temporal.to_dict()))}


def _registered_ga_edition(pin, store, timezone):
    digest, receipt = pin["source_sha256"], pin["receipt_sha256"]
    validate_capture_proof(store, receipt, digest, timezone)
    event = json.loads(store.read(receipt))
    data = json.loads(store.read(digest))["data"]
    record = data["attributes"]
    if (event["requested_url"] != _GA_CITATION_URL or event["final_url"] != _GA_CITATION_URL
            or data["id"] != "10.26186/150802" or record["url"] != _GA_PRODUCT_URL or record["state"] != "findable"
            or record["publisher"] != "Commonwealth of Australia (Geoscience Australia)"):
        raise IntegrityError("GA edition citation does not match the publisher and feature DOI")
    registration = datetime.fromisoformat(record["registered"].replace("Z", "+00:00"))
    if registration.utcoffset() is None or registration > datetime.fromisoformat(event["acquired_at"]):
        raise IntegrityError("GA edition registration follows acquisition of its publication record")
    return {"registered_date": registration.astimezone(timezone).date().isoformat(), "registered_at": record["registered"],
            "source_sha256": digest, "receipt_sha256": receipt, "url": event["requested_url"]}


def _wgs84_point(properties, geometry, crs):
    native = tuple(Decimal(str(properties[key])) for key in ("longitude", "latitude"))
    for value, original in zip(native, geometry["coordinates"], strict=True):
        if Decimal(str(original)).quantize(value) != value:
            raise IntegrityError("Native coordinate attributes disagree with the source geometry")
    tokens = [format(value, "f") for value in native]
    values = transform_site_to_wgs84(*tokens, crs)
    coordinates = [format(value.quantize(native_value), "f")
                   for value, native_value in zip(values, native, strict=True)]
    if not (Decimal(110) <= Decimal(coordinates[0]) <= Decimal(156)
            and Decimal(-45) <= Decimal(coordinates[1]) <= Decimal(-10)):
        raise IntegrityError("Transformed coordinates are outside the research geography")
    return tokens, coordinates


def _dataset_point(case, spec, store, timezone, editions, cache, views):
    dataset = case["dataset"]
    layer = _POINT_DATASETS[dataset]
    source, reference = (spec[key][dataset] for key in ("point_responses", "publisher_metadata"))
    if dataset not in cache:
        payload, capture, proof = _government_record(dataset, source, store, timezone)
        raw = json.loads(store.read(source["source_sha256"]), parse_float=Decimal)
        native_coordinates = {f["attributes"][layer.id_field]: f["attributes"] for f in raw["features"]}
        try:
            metadata, _, _ = _government_record(dataset, reference, store, timezone, metadata=True)
        except (OSError, KeyError, ValueError, TypeError):
            metadata = None
        cache[dataset] = _point_index(payload, dataset), capture, proof, metadata, native_coordinates
    points, capture, proof, metadata, native_coordinates = cache[dataset]
    properties, geometry = points[case["native_id"]]
    publisher_registry = None
    if dataset in _GA_LAYERS:
        if "GA_CITATION" not in cache:
            try:
                cache["GA_CITATION"] = _registered_ga_edition(spec["publisher_release_reference"]["GA_CITATION"], store, timezone)
            except (OSError, KeyError, ValueError, TypeError):
                cache["GA_CITATION"] = None
        publisher_registry = cache["GA_CITATION"]
    version = {"status": "BLOCKED", "reason": "DATASET_VERSION_DATE_UNPROVEN"}
    if metadata is not None and (dataset not in _GA_LAYERS or publisher_registry is not None):
        version = government_edition_decision(dataset, properties, metadata, source_sha256=source["source_sha256"],
                                              version_reference_sha256=reference["source_sha256"], cutoff=spec["cutoff"],
                                              capture_proof=proof, acquired_at=capture["acquired_at"],
                                              publisher_registry=publisher_registry)
    label = properties.get(layer.role_field)
    role = official_point_role(label)
    name = properties.get("site_title") or properties.get("projectname")
    project_reference = properties.get(layer.project_field) if layer.project_field else None
    scope_reason = case.get("scope_hold") or "APPROVED_CURRENT_PROJECT_FEATURE_BINDING_MISSING"
    linkage = None
    if case.get("issuer_point_link"):
        if case.get("native_project_id", project_reference) != project_reference or not name:
            scope_reason = "NATIVE_GOVERNMENT_PROJECT_ID_MISMATCH"
        else:
            try:
                linkage = _native_issuer_scope({**case, "cutoff": spec["cutoff"], "native_site_name": name},
                                               editions, store, timezone, views)
                scope_reason = "EXACT_PROJECT_AND_GOVERNMENT_SITE_SCOPE"
            except DocumentError as error:
                scope_reason = str(error)
            except (OSError, KeyError, IntegrityError):
                scope_reason = "ISSUER_POINT_LINK_EVIDENCE_UNAVAILABLE"
    checks = {
        "ORIGINAL": {"status": "PASS", "reason": "EXACT_OFFICIAL_NATIVE_FEATURE"},
        "CUTOFF": version,
        "LOCATION_ROLE": {"status": "PASS" if role in SITE_ROLES else "FAIL",
                          "reason": role if role in SITE_ROLES else "NATIVE_ROLE_OUTSIDE_MINE_OR_DEPOSIT_POINT"},
        "SCOPE": {"status": "PASS" if linkage else "BLOCKED", "reason": scope_reason},
    }
    commodity = properties.get(layer.commodity_field) or ""
    if case.get("expected_commodity_token") and case["expected_commodity_token"] not in re.split(r"[,\s]+", commodity):
        checks["SCOPE"] = {"status": "FAIL", "reason": "FORMAL_SCOPE_MISMATCH"}
    result = {"dataset": dataset, "native_id": case["native_id"], "native_name": name, "native_role": label,
              "geometry_role": role, "native_crs": layer.crs, "raw_geometry": geometry,
              "source_sha256": source["source_sha256"], "source_capture_sha256": source["receipt_sha256"],
              "source_url": capture["requested_url"], "version_metadata_capture_sha256": reference["receipt_sha256"],
              "locator": f"{dataset}:{layer.id_field}={case['native_id']}", "project_link": linkage, "checks": checks}
    try:
        raw, coordinates = _wgs84_point(native_coordinates[case["native_id"]], geometry, layer.crs)
        result.update(native_coordinates=raw, coordinates=coordinates, crs="EPSG:4326")
        checks["CRS_PRECISION"] = {"status": "PASS", "reason": "GDAL_TRANSFORM_TO_WGS84_AT_NATIVE_DECIMAL_PRECISION"}
    except (ValueError, TypeError, KeyError, InvalidOperation, OSError, subprocess.SubprocessError) as error:
        checks["CRS_PRECISION"] = {"status": "BLOCKED", "reason": "COORDINATE_TRANSFORM_NOT_VERIFIED",
                                   "diagnostic": type(error).__name__}
    result["eligible"] = all(check["status"] == "PASS" for check in checks.values())
    result["infrastructure_compatibility"] = infrastructure_site_compatibility({
        "source_sha256": source["source_sha256"], "geometry": geometry, "crs": layer.crs,
        "location_role": role, "locator": {"native_id": case["native_id"]}, "project_link": linkage,
        "temporal_decision": version.get("temporal_decision"), "feature_effective_date": None,
        "precision": {"positional_accuracy_m": None},
    })
    return result


def selected_government_point(project, point, release_id, *, source_context=None):
    """Build the common provenance and selection identity for a verified site."""
    version = point["checks"]["CUTOFF"]
    evidence = {key: point[key] for key in ("dataset", "native_id", "native_name", "native_role", "native_crs", "crs",
                                            "source_sha256", "source_capture_sha256", "source_url", "locator",
                                            "project_link", "native_coordinates", "coordinates", "geometry_role",
                                            "version_metadata_capture_sha256")}
    evidence.update({key: version[key] for key in ("version_reference_sha256", "dataset_version_date", "dataset_version_id",
                                                   "publisher_evidence_id", "publisher_registry", "temporal_decision")})
    evidence.update(evidence_type=GOVERNMENT_POINT_ORIGIN, policy=GOVERNMENT_EDITION_POLICY, display_only=True,
                    project_id=project, release_id=release_id)
    if source_context:
        evidence["source_context"] = source_context
        evidence["anchors"] = source_context["anchors"]
    identity = {key: evidence[key] for key in ("project_id", "dataset", "native_id", "source_sha256")}
    evidence["scope_id"] = sha256(canonical_json(identity).encode()).hexdigest()
    evidence["anchor_id"] = sha256(canonical_json({**identity, "locator": evidence["locator"]}).encode()).hexdigest()
    evidence["validation_id"] = sha256(canonical_json(point["checks"]).encode()).hexdigest()
    evidence["selection_id"] = sha256(canonical_json(evidence).encode()).hexdigest()
    return evidence


def _unique_government_point(points):
    eligible = [point for point in points if point.get("eligible")]
    if len(eligible) == 1:
        return eligible[0], None
    if eligible:
        return None, "MULTIPLE_SITES"
    return None, next((check["reason"] for point in points for check in point["checks"].values()
                       if check["status"] != "PASS"), "NO_VERIFIED_MINE_OR_DEPOSIT_POINT")


def review_government_dataset_points(bindings_path, manifest, manifest_sha, assets, registry, release_id):
    """Reopen an exact fixed cohort, select the unique verified site, and preserve failures."""
    raw = Path(bindings_path).read_bytes()
    spec = json.loads(raw)
    scoped = spec["schema"] == GOVERNMENT_POINT_SCOPE
    if (spec["schema"] not in {GOVERNMENT_EDITION_POLICY, GOVERNMENT_EDITION_POLICY_V2, GOVERNMENT_POINT_SCOPE}
            or spec["cutoff"] != manifest["cutoff"]
            or spec["timezone"] != manifest["timezone"]):
        raise IntegrityError("Point bindings do not belong to the pinned research source inputs")
    projects = set(spec["fixed_project_ids"])
    if scoped and (spec["source_manifest_sha256"] != manifest_sha or not projects
                   or spec["fixed_cohort_sha256"] != sha256(canonical_json(sorted(projects)).encode()).hexdigest()):
        raise IntegrityError("Scoped government review does not bind the declared projects and source manifest")
    keys = {(case["project_id"], case["dataset"], case["native_id"]) for case in spec["cases"]}
    if ((not scoped and len(projects) != 26) or len(projects) != len(spec["fixed_project_ids"]) or len(keys) != len(spec["cases"])
            or {project for project, _, _ in keys} != projects
            or not projects.issubset(project.project_id for project in registry.projects)):
        raise IntegrityError("Government point bindings do not cover the exact fixed projects")
    timezone, store = ZoneInfo(spec["timezone"]), ContentStore(Path(assets))
    editions, candidates = defaultdict(list), defaultdict(list)
    for source in manifest["editions"]:
        editions[source["sha256"]].append(source)
    cache, views = {}, {}
    for case in spec["cases"]:
        try:
            row = _dataset_point(case, spec, store, timezone, editions, cache, views)
        except (OSError, KeyError, IntegrityError) as error:
            row = {"dataset": case["dataset"], "native_id": case["native_id"], "eligible": False,
                   "checks": {"ORIGINAL": {"status": "BLOCKED", "reason": "OFFICIAL_SOURCE_OR_FEATURE_UNAVAILABLE",
                                            "diagnostic": type(error).__name__}}}
        candidates[case["project_id"]].append(row)
    picked, cells, verified_sites = {}, [], set()
    for project in sorted(projects):
        point, reason = _unique_government_point(candidates[project])
        if point is not None:
            picked[project] = selected_government_point(project, point, release_id)
        if point is not None or reason == "MULTIPLE_SITES":
            verified_sites.add(project)
        for column in ("latitude", "longitude"):
            cells.append({"project_id": project, "column_id": column, "status": "PASS" if point else "BLOCKED",
                          "reason": "VERIFIED_GOVERNMENT_SITE_POINT" if point else reason})
    representatives = None
    if spec["schema"] == GOVERNMENT_EDITION_POLICY_V2:
        replacement, representatives = review_tenement_representatives(
            spec["representative_tenements"], manifest, editions, store, registry, verified_sites, release_id,
        )
        picked.update(replacement)
    report = {"schema": spec["schema"], "fixed_cohort_sha256": spec["fixed_cohort_sha256"],
            "binding_sha256": sha256(raw).hexdigest(), "cutoff": spec["cutoff"], "timezone": spec["timezone"],
            "release_id": release_id, "issuer_source_manifest_sha256": manifest_sha, "candidates": dict(candidates),
            "selected": picked, "cells": cells, "formal_census_cells": 2 * len(picked), "formal_mcda_added": 0}
    if representatives is not None:
        report["representative_tenements"] = representatives
    return report


_COORDINATE_AXES = {"longitude": 0, "latitude": 1}


def government_point_cells(receipt):
    """Project selected coordinates as verified descriptive Census metadata."""
    cells = {}
    for project, evidence in receipt["selected"].items():
        decision = evidence["temporal_decision"]
        origin = evidence["evidence_type"]
        representative = origin == TENEMENT_POINT_ROLE
        common = {key: evidence[key] for key in ("source_sha256", "source_url", "scope_id", "locator", "selection_id",
                                                 "validation_id", "anchor_id", "geometry_role", "release_id")}
        common.update(value_state="PRESENT", value_origin=origin, evidence_state="VALIDATED_DESCRIPTIVE",
                      reason=TENEMENT_POINT_ROLE if representative else "VERIFIED_GOVERNMENT_SITE_POINT",
                      temporal_status=decision["status"], temporal_decision_id=decision["decision_id"],
                      temporal_policy_version=decision["policy_version"],
                      temporal_evidence_ids=canonical_json(decision["matching_evidence_ids"]),
                      source_key=evidence["dataset"], scope=evidence["native_name"], comparable="NO",
                      unit="decimal_degrees", raw_unit="metre" if representative else "decimal_degrees",
                      metadata_evidence=canonical_json(evidence))
        if context := evidence.get("source_context"):
            common.update(physical_page=str(context["physical_page"]), raw_unit=context["native_unit"])
        for column, axis in _COORDINATE_AXES.items():
            raw = (evidence["calculation_coordinates"] if representative else evidence["native_coordinates"])[axis]
            cells[project, column] = {**common, "value": evidence["coordinates"][axis], "raw_value": raw,
                                      "precision": canonical_json({"mode": "COMPUTED_POSITION" if representative else "EXACT_SOURCE_TOKEN",
                                                                   "token": raw, "unit": common["raw_unit"]})}
    return cells


def validate_government_point_cell(cell):
    evidence = json.loads(cell["metadata_evidence"])
    temporal = evidence["temporal_decision"]
    axis = _COORDINATE_AXES.get(cell["column_id"])
    keys = ("project_id", "release_id", "source_sha256", "source_url", "scope_id", "locator", "selection_id",
            "validation_id", "anchor_id", "geometry_role")
    origin = evidence["evidence_type"]
    representative = origin == TENEMENT_POINT_ROLE
    if (axis is None or cell.get("value_origin") != origin or origin not in GOVERNMENT_COORDINATE_ORIGINS
            or evidence["policy"] != (TENEMENT_POINT_POLICY if representative else GOVERNMENT_EDITION_POLICY)
            or evidence["crs"] != "EPSG:4326"
            or evidence["display_only"] is not True or cell["comparable"] != "NO"
            or not (_valid_tenement_point(evidence) if representative
                    else evidence["geometry_role"] in SITE_ROLES and evidence["project_link"])
            or cell["source_key"] != evidence["dataset"] or cell["scope"] != evidence["native_name"]
            or not all(cell[key] == evidence[key] for key in keys)
            or (cell["value"], cell["raw_value"]) != (evidence["coordinates"][axis],
                (evidence["calculation_coordinates"] if representative else evidence["native_coordinates"])[axis])
            or cell["temporal_status"] != temporal["status"] or temporal["status"] != "ELIGIBLE"
            or cell["temporal_decision_id"] != temporal["decision_id"]
            or temporal["source_sha256"] != cell["source_sha256"]
            or temporal["effective_date"] != evidence["dataset_version_date"]
            or evidence["publisher_evidence_id"] not in temporal["matching_evidence_ids"]):
        raise ValueError("Census coordinate differs from its governed government point")


def _valid_tenement_point(evidence):
    rows = evidence["tenements"]
    return (
        evidence["geometry_role"] == TENEMENT_POINT_ROLE and evidence["dataset"] == TENEMENT_DATASET
        and evidence["coordinate_method"] == TENEMENT_POINT_METHOD and evidence["calculation_crs"] == "EPSG:3577"
        and evidence["version_reference_sha256"] == evidence["source_sha256"]
        and tenement_publication_url(evidence["source_url"]) and rows
        and evidence["native_id"] == ", ".join(sorted({row["licence"] for row in rows}))
        and len(rows) == len({row["licence"] for row in rows})
        and all(row["project_link"]["temporal_decision"]["status"] == "ELIGIBLE" for row in rows)
        and evidence["selection_id"] == sha256(canonical_json({key: value for key, value in evidence.items()
                                                              if key != "selection_id"}).encode()).hexdigest()
    )


# Public entry points for evidence-bound Census readback.
unique_government_point = _unique_government_point
wgs84_point = _wgs84_point


def verify_native_position(proof, payload, longitude, latitude, role):
    """Replay a single official layer location at native precision from CAS-verified bytes."""
    dataset = proof.get("dataset")
    if dataset not in _POINT_DATASETS or proof.get("native_id") is None:
        return "original hash checked"
    if proof.get("source_sha256") != sha256(payload).hexdigest():
        return "wrong point edition"
    indexed = _point_index(json.loads(payload), dataset)
    native = indexed.get(proof["native_id"])
    if native is None:
        return "feature missing"
    properties, geometry = native
    spec = _POINT_DATASETS[dataset]
    if spec.crs != proof.get("native_crs") or official_point_role(properties[spec.role_field]) != role:
        return "coordinate reference or role differs"
    tokens, coordinates = _wgs84_point(properties, geometry, spec.crs)
    if proof.get("native_coordinates") != tokens or coordinates != [longitude, latitude]:
        return "coordinate mismatch"
    return "native identity, role, reference and coordinates verified"


def replay_feature_witness(payload, locator, quote, longitude, latitude):
    """Check native geometry and names on re-queried layers with feature= locators."""
    location = re.fullmatch(r"feature=(S?[0-9]+)", locator or "")
    if not location or not quote:
        return "missing feature witness"
    try:
        claim = json.loads(quote)
    except (TypeError, ValueError):
        return "missing feature witness"
    wa = location[1].startswith("S")
    expected = "EPSG:7844" if wa else "EPSG:4283"
    data = json.loads(payload)
    if (not isinstance(claim, dict) or claim.get("native_crs") != expected
            or str(data.get("spatialReference", {}).get("wkid")) != expected.split(":")[1]
            or data.get("geometryType") != "esriGeometryPoint"):
        return "native reference mismatch"
    features = [row for row in data["features"]
                if str(row["attributes"].get("site_code" if wa else "objectid")) == location[1]]
    if len(features) != 1:
        return "feature identity mismatch"
    attrs, geom = features[0]["attributes"], features[0]["geometry"]
    label = attrs.get("site_type_" if wa else "status") or ""
    role = official_point_role(label.split(" - ")[0])
    if role not in SITE_ROLES or role != claim.get("role"):
        return "native role mismatch"
    names = ("proj_title", "short_name", "site_title") if wa else ("projectname",)
    if not any(claim.get(k) for k in names) or any(attrs.get(k) != claim.get(k) for k in names):
        return "name mismatch"
    if geom != claim.get("native_geometry"):
        return "native geometry mismatch"
    coords = transform_site_to_wgs84(geom["x"], geom["y"], expected)
    if coords != (Decimal(longitude), Decimal(latitude)):
        return "coordinate mismatch"
    return "native identity, role, reference and coordinates verified"
