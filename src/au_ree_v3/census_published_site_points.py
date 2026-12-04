"""Reopen published mine positions and representative tenement points for Census."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import re
from subprocess import SubprocessError
from urllib.parse import urlsplit

from .census_public_disclosures import exact_public_response, public_intake_rows
from .contracts import canonical_json
from .contracts.temporal import TemporalEvidence, date_bounds, evaluate_temporal
from .development import bind_native_quote, reported_calendar_date
from .geography import (
    official_point_role, review_tenement_representatives, tenement_publication_url, transform_site_to_wgs84,
)
from .issuer_status import index_scope_aliases
from .official_geography import government_point_cells, selected_government_point
from .public_intake_schedule import verify_intake_objects
from .public_source_intake import RECEIPT_SCHEMA


SCHEMA = "census-published-mine-site-points-v1"
_REGISTER_ROOT = "/your-business/public-registers/environmental-impact-assessments-register/completed-assessments/register/"
_DRAFT_SUFFIX = "/draft-environmental-impact-statement-eis"
_NTEPA_HOST = "ntepa.nt.gov.au"
_GRID = re.compile(r"Grid: GDA 1994 MGA Zone (5[0-6])")
_DMS = r"(?P<{axis}raw>(?P<{axis}d>\d{{2,3}})° (?P<{axis}m>[0-5]?\d)[’′'] (?P<{axis}s>[0-5]?\d)[”″\"])"
_SITE = re.compile(
    r"The (?P<site>[\w -]{2,90} Mine Site) is located [^.()]{1,175} "
    rf"\(latitude {_DMS.format(axis='lat')} longitude {_DMS.format(axis='lon')} or "
    r"(?P<north>\d{7}) N (?P<east>\d{6}) E\)\.",
    re.I,
)
_CALENDAR = r"\d{1,2} [A-Z][a-z]+ \d{4}"
_UPDATED = re.compile(rf"Last updated:\s*({_CALENDAR})")
_RELEASE = re.compile(r"The draft EIS was made available for comment from (\d{1,2} [A-Z][a-z]+) "
                      r"to \d{1,2} [A-Z][a-z]+ (\d{4})\.")
_ARCSECOND = Decimal(1) / 3600


def _authority_locator(url, path):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == _NTEPA_HOST and parts.path.startswith(path) and not (
        parts.query or parts.fragment
    )


def _capture(case, store, mime):
    url = case["url"]
    response = exact_public_response(store, public_intake_rows(store, case["receipt"]), url, mime)
    if response["sha256"] != case["sha256"]:
        raise ValueError("The cited government dossier edition differs from the captured bytes")
    return response, store.read(response["sha256"])


def _main_html(case, store):
    from scrapling import Selector

    _, body = _capture(case, store, "text/html")
    main, = Selector(body.decode("utf-8"), url=case["url"], adaptive=False).css("main")
    return main


def _text(node):
    return " ".join(node.get_all_text(separator=" ", strip=True).split())


def _require_link(node, url, label):
    link, = [anchor for anchor in node.css("a")
             if anchor.attrib.get("href") == url and _text(anchor) == label]
    return link


def _public_dossier(pin, store, report):
    register, index, assessment, pdf = (pin[name] for name in ("register", "index", "assessment", "pdf"))
    if (not _authority_locator(register["url"], _REGISTER_ROOT) or index["url"] != register["url"] + _DRAFT_SUFFIX
            or any(not _authority_locator(item["url"], "/_resources/documents/eia/") for item in (assessment, pdf))):
        raise ValueError("Site report needs the competent authority's original project dossier")
    public_register, draft_index = _main_html(register, store), _main_html(index, store)
    _require_link(public_register, index["url"], "Draft Environmental Impact Statement (EIS)")
    _require_link(public_register, assessment["url"], "Assessment Report")
    appendix, = [row for row in draft_index.css("tr") if _text(row).startswith(pin["appendix"] + " ")]
    _require_link(appendix, pdf["url"], pin["appendix_title"])
    public_release, = _RELEASE.findall(_text(public_register))
    released = reported_calendar_date(" ".join(public_release))
    updated, = _UPDATED.findall(_text(draft_index))
    public_by = datetime.strptime(updated, "%d %B %Y").date().isoformat()
    released_label = datetime.fromisoformat(released).strftime("%d/%m/%Y")
    date_quote = f"{released_label} Draft EIS for the Project released for public comment"
    anchor = bind_native_quote(report, "government-assessment", assessment["release_page"], date_quote, "PUBLICATION_DATE")
    return released, public_by, anchor


def _dms(match, axis):
    degrees, minutes, seconds = [match[axis + unit] for unit in ("d", "m", "s")]
    magnitude = Decimal(degrees) + Decimal(minutes) / 60 + Decimal(seconds) / 3600
    return match[axis + "raw"], -magnitude if axis == "lat" else magnitude


def reconcile_reported_mine_position(quote, grid):
    """Validate two original coordinate encodings at their printed precision."""
    site, projection = _SITE.fullmatch(quote), _GRID.fullmatch(grid)
    if site is None or projection is None:
        raise ValueError("Document lacks an explicit mine coordinate pair or declared CRS")
    native_crs = f"EPSG:283{projection[1]}"
    metres = site["east"], site["north"]
    transformed = transform_site_to_wgs84(*metres, native_crs)
    dms = [_dms(site, axis) for axis in ("lon", "lat")]
    if any(abs(value - printed) > _ARCSECOND / 2 for value, (_, printed) in zip(transformed, dms, strict=True)):
        raise ValueError("Projected coordinates disagree with the original geographic coordinates")
    coordinates = [format(value.quantize(Decimal("0.0001")), "f") for value in transformed]
    if not (110 <= Decimal(coordinates[0]) <= 156 and -45 <= Decimal(coordinates[1]) <= -10):
        raise ValueError("Position is outside the research geography")
    return site["site"], native_crs, metres, [token for token, _ in dms], coordinates


def _publication_point(pin, project, survey, cutoff, release_id):
    store = survey.cas
    source = pin["pdf"]
    acquired, body = _capture(source, store, "application/pdf")
    corroboration = pin["publisher_copy"]
    _, publisher_copy = _capture(corroboration, store, "application/pdf")
    if urlsplit(corroboration["url"]).netloc == _NTEPA_HOST or publisher_copy != body:
        return None
    _, assessment_body = _capture(pin["assessment"], store, "application/pdf")
    assessment = survey.cache.pdf(assessment_body, pin["assessment"]["sha256"])
    released, public_by, release_anchor = _public_dossier(pin, store, assessment)
    doc = survey.cache.pdf(body, source["sha256"])
    key = "NTEPA_PUBLIC_EIS"
    point = bind_native_quote(doc, key, **pin["site"], purpose="REPORTED_MINE_POINT")
    grid = bind_native_quote(doc, key, **pin["grid"], purpose="COORDINATE_REFERENCE_SYSTEM")
    grid_scope = bind_native_quote(doc, key, **pin["grid_scope"], purpose="REPORTED_MINE_MAP_SCOPE")
    dated = bind_native_quote(doc, key, **pin["edition"], purpose="REPORT_EDITION")
    named = bind_native_quote(doc, key, **pin["dossier_scope"], purpose="PROJECT_SCOPE")
    site, native_crs, metres, tokens, coordinates = reconcile_reported_mine_position(point.quote, grid.quote)
    scope = pin["scope"]
    boundary = rf"(?<!\w){re.escape(scope)}(?!\w)"
    if (scope not in index_scope_aliases(project) or not re.match(boundary, site, re.I)
            or not re.search(boundary, named.quote, re.I) or grid.page != grid_scope.page
            or not re.fullmatch(r"Mine site Figure \d+", grid_scope.quote, re.I)):
        return None
    effective = reported_calendar_date(dated.quote)
    if not (date_bounds(effective)[0] <= date_bounds(released)[0] <= date_bounds(public_by)[0]):
        return None
    publisher = TemporalEvidence(source["sha256"], "PUBLISHER_EDITION_RECORD", public_by,
                                 pin["index"]["url"] + "#appendices", pin["index"]["sha256"])
    temporal = evaluate_temporal(source_sha256=source["sha256"], cutoff=cutoff, effective_date=effective,
                                 acquired_at=acquired["at"], observation_role="HISTORICAL_MEASUREMENT",
                                 evidence=(publisher,))
    if temporal.status != "ELIGIBLE":
        return None
    decision = temporal.to_dict()
    record = {"dataset": key, "native_id": site, "native_name": site, "native_role": "Mine Site",
              "native_crs": native_crs, "crs": "EPSG:4326", "source_sha256": source["sha256"],
              "source_capture_sha256": source["receipt"], "source_url": source["url"], "locator": point.locator,
              "project_link": {"project_id": project.project_id, "scope": scope, "anchor": named.to_dict()},
              "native_coordinates": tokens, "coordinates": coordinates, "geometry_role": official_point_role("mine"),
              "version_metadata_capture_sha256": pin["index"]["receipt"],
              "checks": {"CUTOFF": {"version_reference_sha256": pin["index"]["sha256"],
                                    "dataset_version_date": effective, "dataset_version_id": pin["appendix_title"],
                                    "publisher_evidence_id": publisher.evidence_id, "temporal_decision": decision,
                                    "publisher_registry": {"archive_date": public_by, "release_day": released,
                                                           "register_sha256": pin["register"]["sha256"]}}}}
    witnesses = {"native_unit": "arc_degree_minute_second", "physical_page": point.page,
                 "native_projected_metres": metres, "scope_role": "EIS_REPORTED_MINE_SITE",
                 "display_precision_decimal_places": 4, "source_angular_resolution_arcsecond": 1,
                 "positional_accuracy_m": None,
                 "issuer_same_edition": corroboration,
                 "anchors": [anchor.to_dict() for anchor in (point, grid, grid_scope, dated, named, release_anchor)]}
    return selected_government_point(project.project_id, record, release_id, source_context=witnesses)


def published_mine_site_geography(profile, registry, survey, cutoff, projects):
    """Reuse the government coordinate contract while projecting supplemental native sites."""
    if profile["schema"] != SCHEMA:
        raise ValueError("Unsupported published mine site profile")
    case_ids = [pin["project_id"] for pin in profile["bindings"]]
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("Published mine site profile repeats a project")
    site_profile = {"schema": profile["schema"], "bindings": profile["bindings"]}
    release_id = sha256(canonical_json(site_profile).encode()).hexdigest()
    selected = {}
    for pin in profile["bindings"]:
        project = pin["project_id"]
        if projects.get(project, {}).get("entries", {}).get("coordinates"):
            continue
        try:
            point = _publication_point(pin, registry[project], survey, cutoff, release_id)
        except (ImportError, OSError, KeyError, ValueError, SubprocessError):
            continue
        if point is not None:
            selected[project] = point
    rows = government_point_cells({"selected": selected})
    return {"cells": [{**row, "project_id": pid, "column_id": field} for (pid, field), row in rows.items()]}


def _recovered_tenement_intakes(plan, store):
    observed = set()
    for pin in plan["intake_sha256s"]:
        try:
            receipt = json.loads(store.read(pin))
        except FileNotFoundError:
            continue
        if receipt.get("schema") != RECEIPT_SCHEMA or len(receipt["entries"]) != 1:
            raise ValueError("Expected one archived tenement acquisition per receipt")
        row, = receipt["entries"]
        response = row.get("response") or {}
        if (row["status"] != "FETCHED" or response.get("http_status") != 200
                or response.get("final_url") != row["url"]
                or tenement_publication_url(row["url"]) in {None, "DIRECT"}
                or response.get("sha256") not in plan["bindings"]["layers"]):
            raise ValueError("Unexpected original in the recovered WA archive plan")
        try:
            verify_intake_objects(store, row)
        except FileNotFoundError:
            continue
        observed.add(response["sha256"])
    return observed


def recovered_tenement_geography(bundle, manifest, store, registry, projects, *, additional=()):
    """Replay the archived plan and keep newly bound cases in a separate selection identity."""
    if not bundle or not (pin := bundle.get("archived_tenement_plan_sha256")):
        return None
    plan = json.loads(store.read(pin))
    spec = plan["bindings"]
    if plan["schema"] != "census-archived-tenement-plan-v1":
        raise ValueError("Recovered WA archive inputs do not match the pinned tenement plan")
    opened = _recovered_tenement_intakes(plan, store)
    editions = defaultdict(list)
    for edition in manifest["editions"]:
        editions[edition["sha256"]].append(edition)
    occupied = {key for key, project in projects.items() if project["entries"].get("coordinates")}
    plans = [(pin, spec["bindings"])]
    if additional:
        fingerprint = sha256(canonical_json({"archive_plan_sha256": pin, "bindings": additional}).encode())
        plans.append((fingerprint.hexdigest(), additional))
    selected = {}
    for release_id, bindings in plans:
        inputs = {**spec, "bindings": [row for row in bindings if row["layer_sha256"] in opened]}
        found, _ = review_tenement_representatives(inputs, manifest, editions, store, registry, occupied, release_id)
        occupied.update(found)
        selected.update(found)
    return {"cells": [{**row, "project_id": pid, "column_id": axis}
                      for (pid, axis), row in government_point_cells({"selected": selected}).items()]}
