"""Locate public tenement geometries without substituting them for mine sites."""

from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from .contracts import canonical_json
from .contracts.temporal import TemporalEvidence, date_bounds, evaluate_temporal
from .documents import DocumentCache, DocumentError
from .sources import ContentStore, IntegrityError, SCHEMA as SOURCE_MANIFEST, validate_edition_proofs


SCHEMA = "wa-tenement-evidence-v1"
INFRASTRUCTURE_SCHEMA = "infrastructure-evidence-compatibility-v1"
ROLE = "LEGAL_TENEMENT_BOUNDARY"
TENEMENT_POINT_ROLE = "REPRESENTATIVE_POINT_TENEMENT"
TENEMENT_POINT_POLICY = "wa-tenement-representative-point-v1"
TENEMENT_POINT_METHOD = "UNION_AREA_CENTROID_AUSTRALIAN_ALBERS_TO_WGS84"
TENEMENT_DATASET = "WA_CURRENT_MINING_TENEMENTS"
SITE_ROLES = {"OFFICIAL_MINE_POINT", "OFFICIAL_DEPOSIT_POINT"}
INFRASTRUCTURE_LAYERS = {"I1": "ROAD", "I2": "RAIL", "I3": "POWER_GRID", "I4": "PORT"}
_LAYER = "CurrentTenements"
_LICENCE = re.compile(r"[A-Z]{1,3} \d{1,3}/\d{1,6}")
_LICENCE_IN_QUOTE = re.compile(r"\b([A-Z]{1,3})\s*(\d{1,3}/\d{1,6})\b")
_NARRATIVE_LICENCE_LIST = re.compile(r"\b(?:comprises?|consists? of|includes?)\b.{0,180}\b(?:licen[cs]es?|tenements?)\b", re.I)
_CONTINUED_LICENCE_LIST = re.compile(r"^[\s(]*(?:(?:and|or)\s+)?[A-Z]{1,3}\s*\d{1,3}/\d{1,6}\b", re.I)
_TENEMENT_DOWNLOAD = re.compile(
    r"/downloads/dasc/Dynamic/Tenements/CurrentTenements(?:_GDA2020)?_shp\.zip"
)
_TENEMENT_ARCHIVE = re.compile(r"/web/(\d{14})id_/(https://.+)")
_TENEMENT_HOST = "warsydprdstadasc.blob.core.windows.net"
_PUBLIC_TITLE_QUERIES = {
    ("services.slip.wa.gov.au", "/public/rest/services/SLIP_Public_Services/Industry_and_Mining/MapServer/3/query"): (
        {"outfields": "fmt_tenid,tenid,tenstatus,holdercnt,holder1,holder2,holder3,holder4,holder5,holder6,holder7,holder8,holder9,"
                      "grantdate,startdate,enddate,extract_da", "returngeometry": "false", "f": "json"},
        "where", re.compile(r"fmt_tenid IN \('[A-Z]{1,3} [0-9]{1,3}/[0-9]{1,8}'(?:,'[A-Z]{1,3} [0-9]{1,3}/[0-9]{1,8}')*\)"),
    ),
    ("public-gs.geoscience.nsw.gov.au", "/geoserver/ows"): (
        {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typenames": "mining-and-exploration:titles_title_granted",
         "outputformat": "application/json", "count": "20", "propertyname": "title,holder,grant_date,expiry_date,last_renewed,title_code,title_no"},
        "cql_filter", re.compile(r"title_no IN \('[0-9]{1,9}'(?:,'[0-9]{1,9}')*\)"),
    ),
}
_TENEMENT_HOLDER_FIELDS = tuple(f"HOLDER{index}" for index in range(1, 10))

_POINT_ROLES = {"mine": "OFFICIAL_MINE_POINT", "deposit": "OFFICIAL_DEPOSIT_POINT",
                "mineral deposit": "OFFICIAL_DEPOSIT_POINT", "prospect": "PROSPECT"}


def official_point_role(label: str | None) -> str:
    """Preserve the distinction between native sites and other published locations."""
    return _POINT_ROLES.get((label or "").casefold(), "OTHER_OFFICIAL_LOCATION")


def transform_site_to_wgs84(easting, northing, crs):
    """Transform original x/y coordinates in traditional GIS axis order."""
    result = subprocess.run(["gdaltransform", "-s_srs", crs, "-t_srs", "EPSG:4326"],
                            input=f"{easting} {northing}\n", text=True, capture_output=True, check=True, timeout=15)
    longitude, latitude = map(Decimal, result.stdout.split()[:2])
    return longitude, latitude


def evaluate_geography_edition(edition, manifest, proofs, effective_date=None):
    """Evaluate the capture and feature date under the shared temporal policy."""
    return evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=manifest["cutoff"],
        publication_date=edition["publication_date"], acquired_at=edition["acquired_at"],
        reacquired_at=edition["reacquired_at"], effective_date=effective_date,
        observation_role="HISTORICAL_MEASUREMENT" if effective_date else "DOCUMENT", evidence=proofs,
    )


def linked_geography_edition(editions, sha, project, kind):
    """Return the earliest exact edition of the required kind linked to the project."""
    matches = [e for e in editions.get(sha, ()) if project in e["project_ids"] and e["kind"] == kind]
    if not matches:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EXACT_EDITION_PROJECT_LINK_MISSING")
    return min(matches, key=lambda e: (e["acquired_at"], e["edition_id"]))


def _tenement_layer_edition(binding, editions, timezone):
    digest, project = binding["layer_sha256"], binding["project_id"]
    if not (capture := binding.get("statewide_archive_capture_sha256")):
        return linked_geography_edition(editions, digest, project, "zip")
    matches = [edition for edition in editions.get(digest, ()) if edition["kind"] == "zip"
               and edition["receipt_sha256"] == capture and edition["url"] == edition["final_url"]
               and tenement_publication_url(edition["url"], timezone) not in {None, "DIRECT"}]
    if len(matches) != 1:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "SOURCE_VERSION_UNBOUND")
    return matches[0]


def _read_layer(payload, titles, expected_crs, *, include_holders=False):
    if not titles or any(not _LICENCE.fullmatch(title) for title in titles):
        raise ValueError("Expected public WA licence identifiers")
    joined = ",".join(f"'{title}'" for title in sorted(titles))
    fields = "TENID,FMT_TENID,TYPE,SURVSTATUS,TENSTATUS,EXTRACT_DA"
    if include_holders:
        fields += "," + ",".join(("HOLDERCNT", *_TENEMENT_HOLDER_FIELDS))
    query = (f"SELECT {fields} FROM {_LAYER} "
             f"WHERE FMT_TENID IN ({joined})")
    # Give OGR a read-only local view of exactly the bytes the CAS verified.
    with TemporaryDirectory() as directory:
        path = Path(directory) / "tenements.zip"
        path.write_bytes(payload)
        result = subprocess.run(
            ["ogrinfo", "-ro", "-json", "-features", "-dialect", "OGRSQL", "-sql", query,
             f"/vsizip/{path}/{_LAYER}.shp"], check=True, capture_output=True, timeout=60,
        )
    layer, = json.loads(result.stdout)["layers"]
    identity = layer["geometryFields"][0]["coordinateSystem"]["projjson"].get("id", {})
    crs = f'{identity.get("authority")}:{identity.get("code")}'
    if crs != expected_crs:
        raise IntegrityError(f"Government layer CRS {crs} differs from binding {expected_crs}")
    features = defaultdict(list)
    for feature in layer["features"]:
        title = feature["properties"]["FMT_TENID"]
        if feature.get("geometry", {}).get("type") not in {"Polygon", "MultiPolygon"}:
            raise IntegrityError("Tenement geometry is missing or is not a polygon")
        features[title].append(feature)
    return crs, features


def _complete_licence_list_quote(lines, first, last):
    """Keep a pinned narrative title list from silently losing its continuation."""
    if not 1 <= first <= last <= len(lines):
        return ""
    quote = " ".join(" ".join(lines[first - 1:last]).split())
    if _NARRATIVE_LICENCE_LIST.search(quote):
        following = next((line for line in lines[last:] if line.strip()), "")
        if re.search(r"(?:[,;]|\b(?:and|or))$", quote, re.I) or _CONTINUED_LICENCE_LIST.match(following):
            return ""
    return quote


def _issuer_link(binding, title, manifest, editions, content, cache, timezone):
    issuer = linked_geography_edition(editions, binding["issuer_sha256"], binding["project_id"], "pdf")
    decision = evaluate_geography_edition(issuer, manifest, validate_edition_proofs(content, issuer, timezone))
    if decision.status != "ELIGIBLE":
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_LINK_NOT_TIME_ELIGIBLE")
    page = binding["issuer_page"]
    doc = cache.pdf(content.read(issuer["sha256"]), issuer["sha256"], page)
    lines = doc.locate(page).text.splitlines()
    for first, last in binding["issuer_lines"]:
        quote = _complete_licence_list_quote(lines, first, last)
        if binding["project_marker"].casefold() in quote.casefold() and title in _quoted_title_ids(quote):
            return {"source_sha256": issuer["sha256"], "url": issuer["final_url"],
                    "locator": f"PDF page {page}, lines {first}-{last}", "quote": quote,
                    "temporal_decision": asdict(decision)}
    raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_LICENCE_QUOTE_MISSING")


def _quoted_title_ids(quote):
    return {f"{prefix} {serial}" for prefix, serial in _LICENCE_IN_QUOTE.findall(quote)}


def quoted_application(title, quote):
    """An application qualifier belongs to its list, never to another list in the same sentence."""
    if _quoted_title_ids(quote) == {title}:
        return bool(re.search(r"\b(?:application|pending|withdrawn)\b", quote, re.I)
                    and not re.search(r"\b(?:not|granted|surrendered|approved|refused)\b", quote, re.I))
    pending = re.findall(r"\bpending (?:exploration )?licen[cs]e applications?\s*\(([^()]+)\)", quote, re.I)
    return len(pending) == 1 and title in _quoted_title_ids(pending[0])


def historical_grants(rows):
    """Partition a complete WA historical schedule before intersecting grant periods.

    A withdrawn application has no grant period. The register's future sentinel alone
    is insufficient. The caller must also confirm the application in the issuer schedule.
    """
    grants, applications = [], []
    for row in rows:
        attrs = row["attributes"]
        if (attrs.get("tenstatus") == "Dead" and attrs.get("deathreason") == "Withdrawn"
                and attrs.get("grantdate") == 32503593600000  # 2999-12-31 UTC
                and 0 < (attrs.get("startdate") or 0) < attrs["enddate"] < attrs["grantdate"]):
            applications.append(row)
        else:
            grants.append(row)
    return grants, applications


def quarterly_interests(page, subject):
    """Read one complete block of unchanged interests. Do not inherit a neighbouring project's rows."""
    lines = [" ".join(line.split()) for line in page.splitlines() if line.strip()]
    start = [n for n, line in enumerate(lines) if re.fullmatch(r"Table \d+: " + re.escape(subject), line, re.I)]
    if len(start) != 1 or len(lines) <= start[0] + 2:
        return
    first = start[0]
    if lines[first + 1] != "Tenement ID Ownership at start of Quarter Ownership at end of Quarter Change during the Quarter":
        return
    interests = {}
    for n, text in enumerate(lines[first + 2:], first + 2):
        if re.match(r"Table \d+: ", text):
            if interests and any(interests.values()):
                return interests, " ".join(lines[first:n])
            return
        row = re.fullmatch(r"(EL\d+) (\d+)% \2% 0%", text)
        if not row or row[1] in interests or int(row[2]) > 100:
            return
        interests[row[1]] = int(row[2])


def _locations(binding, manifest, editions, content, cache, timezone, layer, *, government=None):
    government = government or linked_geography_edition(editions, binding["layer_sha256"], binding["project_id"], "zip")
    proofs = validate_edition_proofs(content, government, timezone)
    crs, features = layer
    for title in binding["licences"]:
        row = {"project_id": binding["project_id"], "licence": title, "source_sha256": government["sha256"],
               "source_url": government["final_url"], "location_role": ROLE, "crs": crs,
               "formal_indicator": None}
        try:
            row["project_link"] = _issuer_link(binding, title, manifest, editions, content, cache, timezone)
        except (DocumentError, FileNotFoundError, IntegrityError) as error:
            reason = str(error) if isinstance(error, DocumentError) else "ISSUER_EDITION_READBACK_FAILED"
            yield {**row, "status": "CANDIDATE", "reason": reason}
            continue
        matches = features[title]
        if len(matches) != 1:
            yield {**row, "status": "CANDIDATE", "reason": "LICENCE_ABSENT_OR_AMBIGUOUS_IN_LAYER"}
            continue
        feature, = matches
        properties = feature["properties"]
        effective = datetime.strptime(properties["EXTRACT_DA"], "%Y/%m/%d").date().isoformat()
        decision = evaluate_geography_edition(government, manifest, proofs, effective)
        geometry = feature["geometry"]
        row.update({
            "effective_date": effective, "temporal_decision": asdict(decision),
            "locator": {"member": f"{_LAYER}.shp", "feature_id": feature["fid"],
                        "native_id_field": "TENID", "native_id": properties["TENID"]},
            "licence_type": properties["TYPE"], "licence_status": properties["TENSTATUS"],
            "precision": {"survey_status": properties["SURVSTATUS"], "positional_accuracy_m": None},
            "geometry": geometry, "geometry_sha256": sha256(canonical_json(geometry).encode()).hexdigest(),
        })
        row["status"] = "VERIFIED_BOUNDARY" if decision.status == "ELIGIBLE" else "CANDIDATE"
        row["reason"] = "SITE_LOCATION_EVIDENCE_MISSING" if decision.status == "ELIGIBLE" else decision.reason
        yield row


def inventory_tenements(bindings_path: Path, sources_path: Path, store: Path, out: Path) -> dict:
    """Produce a replayable, exact-edition receipt for governed geometry candidates."""
    bindings_bytes, manifest_bytes = bindings_path.read_bytes(), sources_path.read_bytes()
    spec, manifest = json.loads(bindings_bytes), json.loads(manifest_bytes)
    if spec["schema"] != SCHEMA or manifest["schema"] != SOURCE_MANIFEST:
        raise ValueError("Unsupported tenement or source manifest contract")
    if (spec["cutoff"], spec["timezone"]) != (manifest["cutoff"], manifest["timezone"]):
        raise ValueError("Tenement bindings and source manifest require the same cutoff and timezone")
    timezone, content, cache = ZoneInfo(spec["timezone"]), ContentStore(store), DocumentCache()
    editions, titles, rows = defaultdict(list), defaultdict(set), []
    for edition in manifest["editions"]:
        editions[edition["sha256"]].append(edition)
    for binding in spec["bindings"]:
        titles[binding["layer_sha256"]].update(binding["licences"])
    runtime, unavailable = None, {}
    executable = shutil.which("ogrinfo")
    if executable:
        try:
            version = subprocess.run([executable, "--version"], check=True, capture_output=True,
                                     text=True, timeout=10).stdout.strip()
            runtime = {"version": version, "sha256": sha256(Path(executable).read_bytes()).hexdigest()}
        except (OSError, subprocess.SubprocessError):
            pass
    if runtime:
        layers = {}
        for sha, requested in sorted(titles.items()):
            try:
                layers[sha] = _read_layer(content.read(sha), requested, spec["layers"][sha])
            except (OSError, subprocess.SubprocessError, IntegrityError) as error:
                unavailable[sha] = type(error).__name__
        for binding in spec["bindings"]:
            sha = binding["layer_sha256"]
            if sha in layers:
                try:
                    rows.extend(_locations(binding, manifest, editions, content, cache, timezone, layers[sha]))
                except (DocumentError, IntegrityError, OSError) as error:
                    unavailable[f'{sha}:{binding["project_id"]}'] = type(error).__name__
    if unavailable:
        status, reason = "BLOCKED", "ONE_OR_MORE_GOVERNMENT_SOURCE_EDITION_CHECKS_BLOCKED"
    elif runtime:
        status, reason = "PASS", "VERIFIED_OFFICIAL_BOUNDARY_INVENTORY"
    else:
        status, reason = "BLOCKED", "GDAL_SHAPEFILE_RUNTIME_OR_LAYER_UNAVAILABLE"
    counts = {"verified_boundaries": sum(row["status"] == "VERIFIED_BOUNDARY" for row in rows),
              "candidates": sum(row["status"] == "CANDIDATE" for row in rows),
              "formal_indicators": 0}
    result = {"schema": SCHEMA, "status": status, "reason": reason, "cutoff": spec["cutoff"],
              "timezone": spec["timezone"], "runtime": runtime, "counts": counts, "locations": rows,
              "unbound_projects": spec["unbound_projects"], "unavailable": unavailable,
              "bindings_sha256": sha256(bindings_bytes).hexdigest(),
              "sources_sha256": sha256(manifest_bytes).hexdigest()}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(canonical_json(result) + "\n", encoding="utf-8")
    return result


def government_title_publication_query(parsed, query):
    """Recognize supported public title-read URLs without widening other source routes."""
    route = _PUBLIC_TITLE_QUERIES.get((parsed.hostname, parsed.path))
    if route is None:
        return None
    if parsed.scheme != "https" or parsed.netloc != parsed.hostname or parsed.fragment:
        return False
    fixed, filter_field, pattern = route
    values = dict(query)
    selection = values.pop(filter_field, None)
    return (len(query) == len(values) + 1 and values == fixed
            and selection is not None and pattern.fullmatch(selection) is not None)


def tenement_publication_url(url, research_timezone=UTC):
    """Recognize the public WA tenement download and its exact archive routes."""
    outer = urlsplit(url)
    archive = _TENEMENT_ARCHIVE.fullmatch(outer.path) if outer.hostname == "web.archive.org" else None
    inner = urlsplit(archive[2]) if archive else outer
    if (outer.scheme != "https" or inner.scheme != "https" or inner.netloc != _TENEMENT_HOST
            or outer.netloc not in {_TENEMENT_HOST, "web.archive.org"} or outer.fragment
            or not _TENEMENT_DOWNLOAD.fullmatch(inner.path)
            or (outer.query and not re.fullmatch(r"ts=\d{14}", outer.query))):
        return None
    if archive is None:
        return "DIRECT"
    try:
        recorded = datetime.strptime(archive[1], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        return recorded.astimezone(research_timezone).date().isoformat()
    except ValueError:
        return None


def _tenement_version_dictionary(payload, cache):
    member = f"{_LAYER}_DataDictionary.pdf"
    with ZipFile(BytesIO(payload)) as archive:
        native = archive.read(member)
    digest = sha256(native).hexdigest()
    document = cache.pdf(native, digest, 3)
    witness = re.compile(r"EXTRACT_DATE\s+Yes\s+D\s+Date layer was (?:created|extracted from source data)")
    matching_pages = [page for page, text in enumerate(document.pages, 1) if witness.search(text)]
    if ("Current Tenements" not in document.pages[0] or "Spatial Data Infrastructure" not in document.pages[0]
            or len(matching_pages) != 1):
        raise IntegrityError("Government edition date field is undocumented in the pinned archive")
    return {"member": member, "sha256": digest, "field": "EXTRACT_DA", "page": matching_pages[0]}


def _tenement_centroid(locations):
    native_crs = locations[0]["crs"]
    # GIS operates on the union in equal area, so overlap contributes only once.
    collection = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": native_crs}},
                  "features": [{"type": "Feature", "properties": {}, "geometry": row["geometry"]}
                               for row in locations]}
    centroid = "ST_Centroid(ST_Union(ST_Transform(geometry, 3577)))"
    query = (f"SELECT ST_AsText({centroid}) AS albers, "
             f"ST_AsText(ST_Transform({centroid}, 4326)) AS wgs84 FROM verified_tenements")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "verified_tenements.geojson"
        path.write_text(canonical_json(collection), encoding="utf-8")
        output = subprocess.run(["ogrinfo", "-ro", "-json", "-features", "-dialect", "SQLite", "-sql", query,
                                 str(path)], check=True, capture_output=True, timeout=30)
    feature, = json.loads(output.stdout)["layers"][0]["features"]
    points = {}
    for crs, wkt in feature["properties"].items():
        match = re.fullmatch(r"POINT\((-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)\)", wkt or "")
        if not match:
            raise IntegrityError("Tenement union has no valid centroid")
        points[crs] = list(match.groups())
    longitude, latitude = map(Decimal, points["wgs84"])
    if not (110 <= longitude <= 156 and -45 <= latitude <= -10):
        raise IntegrityError("Tenement centroid is outside the research geography")
    return points


def _verified_tenement_group(binding, manifest, editions, content, cache, timezone, layer, *, government=None):
    government = government or linked_geography_edition(editions, binding["layer_sha256"], binding["project_id"], "zip")
    archive_date = tenement_publication_url(government["final_url"], timezone)
    if archive_date is None or not tenement_publication_url(government["url"]):
        return None, "UNVERIFIED_GOVERNMENT_TENEMENT_PUBLISHER", []
    native, dictionary = layer
    rows = list(_locations(binding, manifest, editions, content, cache, timezone, native, government=government))
    if any(not row.get("project_link") for row in rows):
        return None, "PROJECT_TENEMENT_LIST_NOT_VERIFIED", rows
    if not rows or len(rows) != len({row["licence"] for row in rows}):
        return None, "PROJECT_TENEMENT_LIST_NOT_VERIFIED", rows
    quote_titles = set().union(*(_quoted_title_ids(row["project_link"]["quote"]) for row in rows))
    if quote_titles != set(binding["licences"]):
        return None, "PROJECT_TENEMENT_LIST_DOES_NOT_MATCH_ORIGINAL", rows
    if any(not row.get("geometry") for row in rows):
        return None, "PROJECT_TENEMENT_LIST_ABSENT_OR_AMBIGUOUS_IN_EDITION", rows
    if binding.get("statewide_archive_capture_sha256") and any(row["licence_status"] != "LIVE" for row in rows):
        return None, "PROJECT_TENEMENT_LIST_NOT_VERIFIED", rows
    dates = {row["effective_date"] for row in rows}
    if len(dates) != 1:
        return None, "GOVERNMENT_TENEMENT_EDITION_DATE_CONFLICT", rows
    version_date, = dates
    if archive_date != "DIRECT":
        snapshot = date.fromisoformat(archive_date)
        capture_date = datetime.fromisoformat(government["event_acquired_at"]).astimezone(timezone).date()
        if not date.fromisoformat(version_date) <= snapshot <= capture_date:
            return None, "GOVERNMENT_TENEMENT_EDITION_DATE_CONFLICT", rows
    source = government["sha256"]
    version_id = f"WA_CURRENT_MINING_TENEMENTS_{version_date}"
    publisher_proof = TemporalEvidence(source, "PUBLISHER_EDITION_RECORD",
                                       version_date if archive_date == "DIRECT" else archive_date,
                                       f"sha256:{source}#{version_id}:{dictionary['member']}", source)
    capture_proofs = validate_edition_proofs(content, government, timezone)
    if not capture_proofs:
        return None, "GOVERNMENT_TENEMENT_CAPTURE_UNVERIFIED", rows
    decision = evaluate_geography_edition(government, manifest, (*capture_proofs, publisher_proof), version_date)
    if decision.status != "ELIGIBLE":
        return None, decision.reason, rows
    ordered = sorted(rows, key=lambda row: row["licence"])
    return (government, ordered, version_date, version_id, publisher_proof, decision), None, rows


def _tenement_group(binding, manifest, editions, content, cache, timezone, layer):
    government = _tenement_layer_edition(binding, editions, timezone)
    verified, reason, rows = _verified_tenement_group(binding, manifest, editions, content, cache, timezone, layer,
                                                      government=government)
    if verified is None:
        return None, reason, rows
    government, ordered, version_date, version_id, publisher_proof, decision = verified
    native, dictionary = layer
    source = government["sha256"]
    points = _tenement_centroid(ordered)
    selected = {"dataset": TENEMENT_DATASET, "native_name": binding["project_marker"],
                "native_id": ", ".join(row["licence"] for row in ordered), "native_crs": native[0],
                "calculation_crs": "EPSG:3577", "coordinate_method": TENEMENT_POINT_METHOD,
                "source_sha256": source, "source_capture_sha256": government["receipt_sha256"],
                "source_url": government["final_url"], "geometry_role": TENEMENT_POINT_ROLE,
                "version_reference_sha256": source, "dataset_version_date": version_date, "dataset_version_id": version_id,
                "publisher_evidence_id": publisher_proof.evidence_id, "version_witness": dictionary,
                "temporal_decision": json.loads(canonical_json(asdict(decision))), "display_only": True,
                "crs": "EPSG:4326", "coordinates": points["wgs84"], "calculation_coordinates": points["albers"],
                "locator": f"{_LAYER}.shp, FMT_TENID={', '.join(row['licence'] for row in ordered)}",
                "tenements": [{key: row[key] for key in ("licence", "licence_status", "locator", "geometry_sha256",
                                                         "precision", "project_link")}
                              for row in ordered]}
    return selected, TENEMENT_POINT_ROLE, rows


def _native_registered_holders(verified, layer):
    government, rows, version_date, version_id, publisher_proof, decision = verified
    (_, features), dictionary = layer
    for row in rows:
        properties = features[row["licence"]][0]["properties"]
        names = [(field, properties[field].strip()) for field in _TENEMENT_HOLDER_FIELDS
                 if isinstance(properties.get(field), str) and properties[field].strip()]
        if not names or properties.get("HOLDERCNT") != len(names) or properties["TENSTATUS"] != "LIVE":
            continue
        for field, name in names:
            yield {"legal_name": name, "native_holder_text": name, "tenement_id": row["licence"],
                   "interest_pct": None, "status": "VERIFIED", "record_type": "GOVERNMENT_REGISTERED_TITLE_FIELD",
                   "registered_government_holder": True, "title_status": properties["TENSTATUS"],
                   "evidence": {"kind": TENEMENT_DATASET, "effective_on": version_date, "edition_id": version_id,
                                "source_sha256": government["sha256"], "source_url": government["url"],
                                "source_capture_sha256": government["receipt_sha256"], "locator": row["locator"],
                                "field": field, "quote": name, "version_witness": dictionary,
                                "project_link": row["project_link"], "publisher_evidence_id": publisher_proof.evidence_id},
                   "temporal_decision": json.loads(canonical_json(decision.to_dict()))}


def review_registered_tenement_holders(spec, manifest, content):
    """Reopen WA title-holder fields using the existing Project, edition and D4 verification."""
    timezone, cache = ZoneInfo(manifest["timezone"]), DocumentCache()
    if (spec["schema"], spec["cutoff"], spec["timezone"]) != (SCHEMA, manifest["cutoff"], manifest["timezone"]):
        raise IntegrityError("Title-holder bindings do not use the same exact study")
    editions, grouped = defaultdict(list), defaultdict(list)
    for edition in manifest["editions"]:
        editions[edition["sha256"]].append(edition)
    for binding in spec["bindings"]:
        grouped[binding["layer_sha256"]].append(binding)
    reports = {}
    for digest, bindings in sorted(grouped.items()):
        reports.update(_registered_layer_holders(digest, bindings, spec, manifest, editions, content, cache, timezone))
    return reports


def _registered_layer_holders(digest, bindings, spec, manifest, editions, content, cache, timezone):
    try:
        payload = content.read(digest)
        titles = {title for binding in bindings for title in binding["licences"]}
        layer = _read_layer(payload, titles, spec["layers"][digest], include_holders=True)
        native = layer, _tenement_version_dictionary(payload, cache)
    except (OSError, BadZipFile, DocumentError, IntegrityError, KeyError, ValueError, subprocess.SubprocessError):
        return {binding["project_id"]: ([], "GOVERNMENT_TITLE_HOLDER_EDITION_UNAVAILABLE") for binding in bindings}
    result = {}
    for binding in bindings:
        try:
            verified, reason, _ = _verified_tenement_group(binding, manifest, editions, content, cache, timezone, native)
            rows = list(_native_registered_holders(verified, native)) if verified else []
        except (OSError, DocumentError, IntegrityError, KeyError, ValueError, subprocess.SubprocessError):
            rows, reason = [], "PROJECT_TENEMENT_HOLDER_VERIFICATION_FAILED"
        result[binding["project_id"]] = (rows, "GOVERNMENT_HOLDER_FIELD_AT_DATASET_EDITION" if rows else reason)
    return result


def review_tenement_representatives(spec, manifest, editions, content, registry, site_projects, release_id):
    """Evaluate the entire project cohort and fill only verified title-group gaps."""
    projects = {project.project_id: project for project in registry.projects}
    bindings = {row["project_id"]: row for row in spec["bindings"]}
    if (spec["schema"] != SCHEMA or (spec["cutoff"], spec["timezone"]) != (manifest["cutoff"], manifest["timezone"])
            or len(bindings) != len(spec["bindings"]) or not bindings.keys() <= projects.keys()
            or not set(spec["unbound_projects"]) <= projects.keys()):
        raise IntegrityError("Representative tenement bindings differ from the research scope")
    timezone, cache = ZoneInfo(manifest["timezone"]), DocumentCache()
    titles, layers = defaultdict(set), {}
    for project, binding in bindings.items():
        if project not in site_projects:
            titles[binding["layer_sha256"]].update(binding["licences"])
    for digest, requested in sorted(titles.items()):
        try:
            payload = content.read(digest)
            layers[digest] = _read_layer(payload, requested, spec["layers"][digest]), _tenement_version_dictionary(payload, cache)
        except (OSError, BadZipFile, DocumentError, IntegrityError, KeyError, ValueError, subprocess.SubprocessError):
            layers[digest] = None
    cases, selected = [], {}
    for project in sorted(projects):
        binding, point, rows = bindings.get(project), None, []
        if project in site_projects:
            state, reason = "NOT_NEEDED", "VERIFIED_MINE_OR_DEPOSIT_POINT_TAKES_PRECEDENCE"
        elif binding is None:
            state, reason = "BLOCKED", spec["unbound_projects"].get(project, "NO_VERIFIED_PROJECT_TENEMENT_LIST")
        elif binding.get("statewide_archive_capture_sha256") and projects[project].state not in {"WA", "Western Australia", "西澳大利亞州"}:
            state, reason = "BLOCKED", "PROJECT_TENEMENT_LIST_NOT_VERIFIED"
        elif not layers[binding["layer_sha256"]]:
            state, reason = "BLOCKED", "OFFICIAL_TENEMENT_EDITION_OR_DICTIONARY_UNAVAILABLE"
        else:
            try:
                point, reason, rows = _tenement_group(binding, manifest, editions, content, cache, timezone,
                                                       layers[binding["layer_sha256"]])
            except (OSError, DocumentError, IntegrityError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
                reason = "PROJECT_TENEMENT_OR_CENTROID_VERIFICATION_FAILED"
            state = "PASS" if point else "BLOCKED"
        cases.append({"project_id": project, "state": state, "reason": reason,
                      "titles": [{"licence": row["licence"], "state": row["status"], "reason": row["reason"]} for row in rows]})
        if point:
            identity = {"project_id": project, "dataset": point["dataset"], "native_id": point["native_id"],
                        "source_sha256": point["source_sha256"]}
            point.update(project_id=project, release_id=release_id, evidence_type=TENEMENT_POINT_ROLE,
                         policy=TENEMENT_POINT_POLICY, scope_id=sha256(canonical_json(identity).encode()).hexdigest(),
                         anchor_id=sha256(canonical_json(point["tenements"]).encode()).hexdigest(),
                         validation_id=sha256(canonical_json({"checks": cases[-1], "decision": point["temporal_decision"],
                                                              "method": point["coordinate_method"]}).encode()).hexdigest())
            point["selection_id"] = sha256(canonical_json(point).encode()).hexdigest()
            selected[project] = point
    return selected, {"policy": TENEMENT_POINT_POLICY, "cases": cases, "reviewed_projects": len(cases),
                      "display_cells_added": 2 * len(selected), "formal_mcda_added": 0}


def verified_title_containment(spec, project_id, coordinates, manifest, editions, content):
    """Test a WGS84 site against the same independently verified title group as G-15."""
    binding = next((row for row in spec["bindings"] if row["project_id"] == project_id), None)
    if binding is None:
        return {"within": False, "detail": "No governed Project title geometry binding."}
    digest = binding["layer_sha256"]
    cache = DocumentCache()
    try:
        payload = content.read(digest)
        native = _read_layer(payload, binding["licences"], spec["layers"][digest])
        layer = native, _tenement_version_dictionary(payload, cache)
        verified, reason, _ = _verified_tenement_group(
            binding, manifest, editions, content, cache, ZoneInfo(manifest["timezone"]), layer,
        )
        if not verified:
            return {"within": False, "detail": reason}
        _, titles, version_date, version_id, _, decision = verified
        matches = contained_by_title(coordinates, titles)
    except (OSError, ValueError, KeyError, BadZipFile, subprocess.SubprocessError) as error:
        return {"within": False, "source_sha256": digest, "detail": type(error).__name__}
    return {"within": bool(matches), "source_sha256": digest, "matched_licences": matches,
            "dataset_version_date": version_date, "dataset_version_id": version_id,
            "temporal_decision_id": decision.decision_id, "method": "GDAL_WGS84_ST_CONTAINS"}


def contained_by_title(coordinates, titles):
    """Return exact native title IDs whose transformed polygons contain the point."""
    lon, lat = map(Decimal, coordinates)
    if not (110 <= lon <= 156 and -45 <= lat <= -10):
        return ()
    crs, = {row["crs"] for row in titles}
    collection = {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": crs}},
                  "features": [{"type": "Feature", "properties": {"licence": row["licence"]},
                                "geometry": row["geometry"]} for row in titles]}
    point = f"ST_GeomFromText('POINT({lon:f} {lat:f})', 4326)"
    query = (f"SELECT licence FROM verified_tenements WHERE "
             f"ST_Contains(ST_Transform(geometry, 4326), {point})")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "verified_tenements.geojson"
        path.write_text(canonical_json(collection), encoding="utf-8")
        result = subprocess.run(["ogrinfo", "-ro", "-json", "-features", "-dialect", "SQLite", "-sql",
                                 query, str(path)], check=True, capture_output=True, timeout=30)
    return tuple(sorted(row["properties"]["licence"] for row in json.loads(result.stdout)["layers"][0]["features"]))


def _date_upper_bound(value):
    """Preserve a feature's original date precision at the cutoff."""
    try:
        return date_bounds(value)[1]
    except ValueError:
        return None


def infrastructure_site_compatibility(location: dict) -> dict:
    """Assess a geographic feature's suitability as a mine or deposit origin."""
    role = location.get("location_role")
    geometry = location.get("geometry") or {}
    locator = location.get("locator") or {}
    temporal = location.get("temporal_decision") or {}
    effective_token = location.get("feature_effective_date")
    effective = _date_upper_bound(effective_token)
    cutoff_token = temporal.get("cutoff")
    cutoff = _date_upper_bound(cutoff_token) if isinstance(cutoff_token, str) and len(cutoff_token) == 10 else None
    coordinates = geometry.get("coordinates")
    point_coordinates = (
        isinstance(coordinates, (tuple, list)) and len(coordinates) in {2, 3}
        and all(type(value) in (int, float) and math.isfinite(value) for value in coordinates)
    )
    precision = (location.get("precision") or {}).get("positional_accuracy_m")
    missing = [
        name for name, present in (
            ("location_role", role),
            ("source_sha256", location.get("source_sha256")),
            ("native_feature_id", locator.get("native_id")),
            ("crs", location.get("crs")),
            ("geometry", geometry.get("type")),
            ("point_coordinates", point_coordinates),
            ("feature_effective_date", effective),
            ("eligible_temporal_decision", temporal.get("status") == "ELIGIBLE" and temporal.get("decision_id")
             and temporal.get("source_sha256") == location.get("source_sha256")
             and temporal.get("observation_role") == "HISTORICAL_MEASUREMENT"
             and effective is not None and cutoff is not None and effective <= cutoff
             and temporal.get("effective_date") == effective_token),
            ("positional_precision", type(precision) in (int, float) and math.isfinite(precision) and precision >= 0),
            ("verified_project_location_link", location.get("project_link")),
        ) if not present
    ]
    incompatible = [
        name for name, present in (
            ("location_role", role and role not in SITE_ROLES),
            ("geometry_type", geometry.get("type") not in {None, "Point"}),
        ) if present
    ]
    if incompatible:
        return {
            "status": "NOT_COMPARABLE", "reason": "GEOGRAPHIC_ROLE_OR_TYPE_IS_NOT_A_MINE_OR_DEPOSIT_POINT",
            "incompatible_dimensions": incompatible, "missing_dimensions": missing,
        }
    if missing:
        return {
            "status": "INSUFFICIENT_CONTEXT", "reason": "LOCATION_EVIDENCE_INCOMPLETE",
            "incompatible_dimensions": [], "missing_dimensions": missing,
        }
    return {
        "status": "SITE_CANDIDATE", "reason": "SITE_READY_FOR_OFFICIAL_SOURCE_AND_INFRASTRUCTURE_REVIEW",
        "incompatible_dimensions": [], "missing_dimensions": [],
    }


def _check_tenement_feature(feature: dict, editions: dict, cutoff: str) -> dict:
    digest = feature["source_sha256"]
    project = feature["project_id"]
    geometry = feature.get("geometry")
    temporal = feature.get("temporal_decision") or {}
    if feature["location_role"] != ROLE or not any(
        entry["kind"] == "zip" and project in entry["project_ids"]
        and entry["final_url"] == feature["source_url"]
        for entry in editions.get(digest, ())
    ):
        raise IntegrityError("Tenement feature conflicts with its source role or Project linkage")
    if feature["status"] == "VERIFIED_BOUNDARY":
        if not (
            feature["crs"] in {"EPSG:4283", "EPSG:7844"}
            and geometry and geometry["type"] in {"Polygon", "MultiPolygon"}
            and (feature.get("locator") or {}).get("native_id")
            and feature["geometry_sha256"] == sha256(canonical_json(geometry).encode()).hexdigest()
            and temporal.get("source_sha256") == digest and temporal.get("cutoff") == cutoff
            and temporal.get("status") == "ELIGIBLE" and temporal.get("decision_id")
        ):
            raise IntegrityError("Verified tenement feature conflicts with its source or geometry evidence")
    elif feature["status"] != "CANDIDATE":
        raise IntegrityError("Unsupported tenement feature status")
    return {
        "source_sha256": digest, "licence": feature["licence"], "location_role": feature["location_role"],
        "source_url": feature["source_url"], "feature_status": feature["status"],
        "native_locator": feature.get("locator"), "crs": feature["crs"],
        "geometry_type": geometry["type"] if geometry else None,
        "geometry_sha256": feature.get("geometry_sha256"),
        "temporal_decision_id": temporal.get("decision_id"), "precision": feature.get("precision"),
        "site_compatibility": infrastructure_site_compatibility(feature),
    }


def evaluate_infrastructure_candidates(tenements_path: Path, sources_path: Path, out: Path) -> dict:
    """Report I1–I4 evidence gaps on the fixed cohort and preserve legal geometry roles."""
    tenements_path, sources_path, out = Path(tenements_path), Path(sources_path), Path(out)
    tenements_bytes, sources_bytes = tenements_path.read_bytes(), sources_path.read_bytes()
    inventory, manifest = json.loads(tenements_bytes), json.loads(sources_bytes)
    sources_sha = sha256(sources_bytes).hexdigest()
    if not (
        inventory["schema"] == SCHEMA and manifest["schema"] == SOURCE_MANIFEST
        and inventory["sources_sha256"] == sources_sha
        and (inventory["cutoff"], inventory["timezone"]) == (manifest["cutoff"], manifest["timezone"])
    ):
        raise ValueError("Tenement inventory belongs to a different source manifest or research cutoff")
    editions, features = defaultdict(list), defaultdict(list)
    projects = {row["project_id"] for row in manifest["projects"]}
    for edition in manifest["editions"]:
        editions[edition["sha256"]].append(edition)
    for feature in inventory["locations"]:
        project = feature["project_id"]
        if project not in projects:
            raise IntegrityError("Tenement feature belongs to a Project outside the research cohort")
        features[project].append(_check_tenement_feature(feature, editions, manifest["cutoff"]))
    rows = []
    for project in sorted(projects):
        reviewed = features.get(project, [])
        rows.append({
            "project_id": project, "site_status": "INSUFFICIENT_CONTEXT",
            "site_reason": "LEGAL_BOUNDARIES_CANNOT_LOCATE_MINE_OR_DEPOSIT" if reviewed
            else inventory["unbound_projects"].get(project, "REPRESENTATIVE_MINE_OR_DEPOSIT_POINT_UNAVAILABLE"),
            "geometry_evidence": reviewed,
            "criteria": {
                criterion: {
                    "status": "INSUFFICIENT_CONTEXT", "value": None,
                    "required_geometry": layer, "measure": "STRAIGHT_LINE_SPATIAL_PROXIMITY",
                    "missing_dimensions": ["verified_native_site_point", f"verified_official_{layer.lower()}_geometry"],
                } for criterion, layer in INFRASTRUCTURE_LAYERS.items()
            },
        })
    result = {
        "schema": INFRASTRUCTURE_SCHEMA, "status": "PASS" if inventory["status"] == "PASS" else "BLOCKED",
        "cutoff": manifest["cutoff"], "timezone": manifest["timezone"], "sources_sha256": sources_sha,
        "tenement_inventory_sha256": sha256(tenements_bytes).hexdigest(),
        "project_count": len(rows), "legal_boundaries": sum(
            feature["feature_status"] == "VERIFIED_BOUNDARY" for project in features.values() for feature in project
        ),
        "verified_mine_or_deposit_points": 0, "formal_indicators": 0, "project_criteria": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(canonical_json(result) + "\n", encoding="utf-8")
    return result


# Public entry points for evidence-bound Census readback.
complete_licence_list_quote = _complete_licence_list_quote
quoted_title_ids = _quoted_title_ids
read_title_layer = _read_layer
tenement_centroid = _tenement_centroid
