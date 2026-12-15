"""Replay official live-register responses as dated title-state evidence."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
import re
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from .contracts import ContractViolation, canonical_json
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .development import bind_native_quote
from .issuer_status import index_scope_aliases
from .sources import validate_capture_proof
from .study_freeze import read_acquisition_freeze


SCHEMA = "government-title-editions-v1"
CAPTURE_AS_EDITION = "CAPTURE_AS_EDITION"
SOURCE_UNAVAILABLE = "GOVERNMENT_TITLE_HOLDER_EDITION_UNAVAILABLE"
SCOPE_UNVERIFIED = "PROJECT_TITLE_SCOPE_MISSING_OR_UNVERIFIED"
TITLE_NOT_RETURNED = "TITLE_NOT_RETURNED_BY_PINNED_GOVERNMENT_QUERY"
TITLE_NOT_ACTIVE = "NATIVE_TITLE_IS_NOT_LIVE_AT_ATTESTED_EDITION"
HOLDERS_INCOMPLETE = "NATIVE_HOLDER_COUNT_OR_FIELDS_INCOMPLETE"
VERIFIED = "GOVERNMENT_HOLDER_FIELD_AT_DATASET_EDITION"
_NT_TAG = "{http://www.opengis.net/kml/2.2}"
_NT_MEMBER = "NT_MineralTitles_kml.kml"
_TITLE = re.compile(r"([A-Z]+)\s*(0*\d+)")
_LEGAL_PARTY = re.compile(r"[A-Za-z]")
_AUTHORITY = {
    "QLD": ("spatial-gis.information.qld.gov.au", "/arcgis/rest/services/Economy/MinesPermitsCurrent/MapServer/3/query"),
    "NSW": ("public-gs.geoscience.nsw.gov.au", "/geoserver/ows"),
    "NT": ("geoscience.nt.gov.au", "/contents/prod/Downloads/NT_MineralTitles_kml.zip"),
    "VIC": ("opendata.maps.vic.gov.au", "/geoserver/wfs"),
}
_WFS_LAYER = {"NSW": "mining-and-exploration:titles_title_granted", "VIC": "open-data-platform:minten"}
_ROLE = "REGISTERED_TITLE_HOLDER"
_INVALID_RECORD = "INVALID_NATIVE_TITLE_HOLDER_RECORD"


@dataclass(frozen=True, slots=True)
class NativeHolder:
    title: str
    party: str
    status: str
    grant: date
    expiry: date
    locator: str
    field: str
    interest: Decimal | None = None
    effective: date | None = None
    lifecycle: str | None = None


def title_identity(value):
    """Resolve the native title code, preserving its prefix and sequence."""
    match = _TITLE.fullmatch(value.upper().strip())
    if match is None:
        raise ValueError("A government title requires a prefix and native numeric identifier")
    return f"{match[1]}{int(match[2])}"



def _title_scope_aliases(project):
    parent, _, detail = project.name.partition(" — ")
    unit_scope = detail.casefold().endswith(" resource scope") and not detail.casefold().startswith("as at ")
    if unit_scope:
        return index_scope_aliases(project)
    base = re.split(r"\s+(?:rare earths?|(?:li[–-])?ree\b|critical minerals?\b|project\b)", parent,
                    maxsplit=1, flags=re.I)[0]
    return (*index_scope_aliases(project), base) if len(base) >= 4 else index_scope_aliases(project)


def _scope_quote_matches(quote, title, project):
    match = _TITLE.fullmatch(title_identity(title))
    if re.search(rf"(?<!\w){match[1]}\s*0*{match[2]}(?!\w)", quote, re.I) is None:
        return False
    for alias in _title_scope_aliases(project):
        qualifier = (r"(?:east|west|region|province|craton|basin)\b|"
                     r"(?:(?:rare earths?|resources|metals|mining|gold|tenements|corporation|holdings)\s+)?"
                     r"(?:pty|ltd|limited|nl|plc)\b")
        boundary = rf"(?!\w|[–-](?:east|west)\b|\s+(?:{qualifier}))"
        if re.search(rf"(?<!\w){re.escape(alias)}{boundary}", quote, re.I):
            return True
    return False


def verify_native_title_scope(binding, project, editions, verified, content, cache):
    """Verify the exact native report span with a registered Project name and title identifier."""
    scope = binding.get("scope")
    if not scope:
        return None
    capture = scope["source_capture_sha256"]
    edition = editions.get(capture)
    if not edition or capture not in verified or project.project_id not in edition["project_ids"]:
        return None
    if (edition["kind"], edition["temporal_decision"]["status"], edition["sha256"], edition["url"]) != (
        "pdf", "ELIGIBLE", scope["source_sha256"], scope["source_url"],
    ):
        return None
    if not _scope_quote_matches(scope["quote"], binding["tenement_id"], project):
        return None
    document = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
    anchor = bind_native_quote(document, edition["source_key"], scope["page"], scope["quote"], "PROJECT_TITLE_SCOPE",
                               context=scope.get("context"))
    return {**scope, "locator":anchor.locator, "anchor_id":anchor.anchor_id}


def _official_response(jurisdiction, url):
    parts = urlsplit(url)
    if (parts.hostname, parts.path) != _AUTHORITY[jurisdiction] or (
        parts.scheme, parts.netloc, parts.fragment
    ) != ("https", parts.hostname, ""):
        raise ContractViolation("Government title response differs from the registered official service")
    query = parse_qs(parts.query)
    if jurisdiction in _WFS_LAYER and (
        query.get("request") != ["GetFeature"] or query.get("typeNames") != [_WFS_LAYER[jurisdiction]]
    ):
        raise ContractViolation("Government title response is not the registered native WFS query")
    if jurisdiction == "QLD" and query.get("f") != ["json"]:
        raise ContractViolation("Government title response is not the registered ArcGIS feature query")
    if jurisdiction == "NT" and query:
        raise ContractViolation("Government title response differs from the registered native KML download")


def _recorded_headers(event, raw):
    if not event.get("response_headers"):
        # The sealed R81 journal preserved the normalized MIME and any Last-Modified value.
        headers = [["Content-Type", event["response_mime"]]]
        if value := event.get("last_modified") or event.get("http_last_modified"):
            headers.append(["Last-Modified", value])
        return headers, "RECORDED_NATIVE_HEADER_FIELDS"
    headers = event["response_headers"]
    fields = defaultdict(list)
    for name, value in headers:
        fields[name.casefold()].append(value)
    if fields["content-range"] or fields["content-encoding"] not in ([], ["identity"]):
        raise ContractViolation("Government response is partial or not the native identity bytes")
    if fields["content-length"] and fields["content-length"] != [str(len(raw))]:
        raise ContractViolation("Government response does not agree with the full native length")
    if [value.split(";", 1)[0].strip().casefold() for value in fields["content-type"]] != [
        event["response_mime"]
    ]:
        raise ContractViolation("Government response differs from its native Content-Type")
    return headers, "RECORDED_FULL_RESPONSE_HEADERS"


def _bind_capture(jurisdiction, pin, freeze, content, settings):
    digest, locator = pin["source_sha256"], pin["receipt_sha256"]
    proof = validate_capture_proof(content, locator, digest, settings.timezone)
    receipt = json.loads(content.read(locator))
    url = receipt["requested_url"]
    _official_response(jurisdiction, url)
    if receipt["final_url"] != url:
        raise ContractViolation("Government title response redirected from the registered request")
    keys = (url, digest, locator, receipt["acquired_at"])
    rows = [row for row in freeze["requests"] if (
        row.get("url"), row.get("sha256"), row.get("receipt_sha256"), row.get("completed_at")
    ) == keys]
    if len(rows) != 1:
        raise ContractViolation("Government title capture is not bound to a unique sealed acquisition")
    event = rows[0]
    if (event["http_status"], event["response_mime"], event["bytes"]) != (
        200, receipt["response_mime"], receipt["bytes"]
    ):
        raise ContractViolation("Government title acquisition receipt disagrees with the frozen response")
    raw = content.read(digest)
    if not raw:
        raise ContractViolation("Government title register response is empty")
    headers, header_mode = _recorded_headers(event, raw)
    return raw, proof, {
        "source_sha256": digest, "source_url": url, "source_capture_sha256": locator,
        "http_status": 200, "response_headers": headers, "header_recording_mode": header_mode,
        "acquired_at": receipt["acquired_at"],
        "acquired_at_local": datetime.fromisoformat(receipt["acquired_at"]).astimezone(settings.timezone).isoformat(),
        "acquisition_freeze_sha256": freeze["sha256"],
    }


def _edition_date(capture, raw, jurisdiction, proof, settings):
    # These service fields explicitly denote a dataset edition if the publisher supplies one.
    # WFS response timeStamp, transfer Last-Modified, ZIP timestamps and title grant days have separate roles.
    native = json.loads(raw).get("datasetEditionDate") if jurisdiction in {"QLD", "NSW", "VIC"} else None
    evidence = (proof,)
    basis = CAPTURE_AS_EDITION
    edition = date.fromisoformat(proof.public_on)
    if native is not None:
        edition = date.fromisoformat(native)
        if edition > date.fromisoformat(proof.public_on):
            raise ContractViolation("Government title edition is later than its public capture")
        evidence += (TemporalEvidence(capture["source_sha256"], "PUBLISHER_EDITION_RECORD", edition.isoformat(),
                                      f"sha256:{capture['source_sha256']}#datasetEditionDate",
                                      capture["source_sha256"]),)
        basis = "PUBLISHER_DATASET_EDITION"
    temporal = evaluate_temporal(
        source_sha256=capture["source_sha256"], cutoff=settings.research_cutoff.isoformat(),
        effective_date=edition.isoformat(), acquired_at=capture["acquired_at"], evidence=evidence,
    )
    if temporal.status != "ELIGIBLE":
        raise ContractViolation(temporal.reason)
    return edition, basis, temporal


def _native_epoch(value):
    if type(value) is not int:
        raise ValueError("Expected ArcGIS native timestamp in milliseconds")
    return datetime.fromtimestamp(value / 1000, UTC).date()


def _qld_holder(row):
    attrs = row["attributes"]
    if attrs["permitstatus"] != "Granted":
        return None
    return NativeHolder(attrs["displayname"], attrs["authorisedholdername"], attrs["permitstatus"],
                        _native_epoch(attrs["approvedate"]), _native_epoch(attrs["expirydate"]),
                        f'displayname={attrs["displayname"]}', "authorisedholdername")


def _nsw_holder(row):
    attrs = row["properties"]
    if title_identity(attrs["title"]) != title_identity(attrs["title_code"] + attrs["title_no"]):
        raise ValueError("Native New South Wales title identifier fields conflict")
    return NativeHolder(attrs["title"], attrs["holder"], "Granted", date.fromisoformat(attrs["grant_date"]),
                        date.fromisoformat(attrs["expiry_date"]), row["id"], "holder")


def _vic_holder(row):
    attrs = row["properties"]
    if str(attrs["active"]).casefold() not in {"y", "yes", "true", "1"} or attrs["status"] not in {"Current", "Granted"}:
        return None
    return NativeHolder(attrs["tno"], attrs["own_name"], attrs["status"], date.fromisoformat(attrs["grantl_dt"][:10]),
                        date.fromisoformat(attrs["expl_dt"][:10]), row["id"], "own_name")


def _feature_title(jurisdiction, row):
    if jurisdiction == "QLD":
        return row["attributes"]["displayname"]
    return row["properties"]["title" if jurisdiction == "NSW" else "tno"]


def _feature_groups(raw, jurisdiction, titles):
    data = json.loads(raw)
    features = data.get("features")
    if data.get("error") or data.get("exceededTransferLimit") or not isinstance(features, list):
        raise ContractViolation("Government title feature query is incomplete")
    if jurisdiction != "QLD" and (
        data.get("type") != "FeatureCollection" or data.get("numberMatched") != len(features)
        or data.get("numberReturned") != len(features)
    ):
        raise ContractViolation("Government title WFS response is incomplete")
    parse = {"QLD": _qld_holder, "NSW": _nsw_holder, "VIC": _vic_holder}[jurisdiction]
    results = defaultdict(list)
    for feature in features:
        ident = title_identity(_feature_title(jurisdiction, feature))
        if ident in titles:
            try:
                results[ident].append(parse(feature))
            except (ValueError, KeyError, TypeError, OverflowError):
                results[ident].append(_INVALID_RECORD)
    return results


def _nt_day(value):
    return datetime.strptime(value, "%Y%m%d%H%M%S").date()


def _nt_holder(fields, schema, position):
    if (fields["STATUS"], fields["HLD_TYPE"]) != ("Current", "Holder") or schema not in {
        "#kml_schema_ft_MIN_TITLE_PROD_GRNT", "#kml_schema_ft_MIN_TITLE_EXPL_GRNT",
    }:
        return None
    return NativeHolder(fields["TITLEID"], fields["PTY_NAME"], fields["STATUS"], _nt_day(fields["DT_GRNT"]),
                        _nt_day(fields["DT_EXPIRY"]), f"{_NT_MEMBER}: Placemark {position}; UNIQ_ID={fields['UNIQ_ID']}",
                        "PTY_NAME", Decimal(fields["PCT"]), _nt_day(fields["DT_EFFECT"]), fields["TS_TYPE"])


def ceased_nt_title(fields, schema, position, day):
    """A closed, single-holder grant for historical geography only. Never a live holding."""
    if (schema != "#kml_schema_ft_TITLES_MIN_HISTORICAL"
            or fields.get("STATUS") != "Historical" or fields.get("TS_TYPE") != "Ceased"
            or fields.get("TS_TYPE_CD") != "CESS" or fields.get("HLD_TYPE") != "Holder"
            or fields.get("ACTIVE") != "N" or fields.get("PCT") != "100"):
        return None
    try:
        grant, ceased = _nt_day(fields["DT_GRNT"]), _nt_day(fields["DT_CEASED"])
        if not grant < ceased <= day or not fields["PTY_NAME"] or not fields["UNIQ_ID"]:
            return None
        return NativeHolder(fields["TITLEID"], fields["PTY_NAME"], fields["STATUS"], grant, ceased,
                            f"{_NT_MEMBER}: Placemark {position}; UNIQ_ID={fields['UNIQ_ID']}",
                            "PTY_NAME", Decimal(fields["PCT"]), lifecycle=fields["TS_TYPE"])
    except (ValueError, KeyError, TypeError):
        return None


def _nt_groups(raw, titles):
    grouped = defaultdict(list)
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) != 1 or entries[0].filename != _NT_MEMBER or entries[0].file_size > 128 * 1024 ** 2:
            raise ContractViolation("Government KML package is not the complete native title archive")
        with archive.open(entries[0]) as handle:
            if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", handle.peek(8192)[:8192], re.I):
                raise ContractViolation("Government KML package contains unsupported document declarations")
            number = 0
            for _, node in ElementTree.iterparse(handle, events=("end",)):
                if node.tag != f"{_NT_TAG}Placemark":
                    continue
                number += 1
                fields = {field.attrib["name"]: field.text for field in node.iter(f"{_NT_TAG}SimpleData")}
                if fields.get("TITLEID") in titles:
                    schema = next(node.iter(f"{_NT_TAG}SchemaData")).attrib["schemaUrl"]
                    try:
                        grouped[fields["TITLEID"]].append(_nt_holder(fields, schema, number))
                    except (ValueError, KeyError, TypeError, InvalidOperation):
                        grouped[fields["TITLEID"]].append(_INVALID_RECORD)
                node.clear()
    return grouped


def _live_holders(native, edition):
    if _INVALID_RECORD in native:
        return [], HOLDERS_INCOMPLETE
    matches = [row for row in native if row and row.status != "Historical" and row.grant <= edition <= row.expiry
               and (row.effective is None or row.effective <= edition)]
    if not matches:
        return [], TITLE_NOT_ACTIVE
    parties = {_legal_party(row.party) for row in matches}
    interests = [row.interest for row in matches]
    if None in parties or len(parties) != len(matches) or not _complete_interests(interests):
        return [], HOLDERS_INCOMPLETE
    return matches, VERIFIED


def _legal_party(value):
    return value.strip() if isinstance(value, str) and _LEGAL_PARTY.search(value) else None


def _complete_interests(values):
    if len(values) == 1 and values[0] is None:
        return True
    return all(p is not None and p.is_finite() and 0 < p <= 100 for p in values) and sum(values) == 100


def _holder_row(row, jurisdiction, evidence, edition, basis, temporal, scope):
    name = row.party.strip()
    return {"legal_name": name, "native_holder_text": row.party, "tenement_id": row.title,
            "interest_pct": str(row.interest) if row.interest is not None else None, "status": "VERIFIED",
            "record_type": "GOVERNMENT_REGISTERED_TITLE_FIELD", "registered_government_holder": True,
            "title_status": row.status, "holder_role": _ROLE, "jurisdiction": jurisdiction,
            "evidence": {**evidence, "kind": f"{jurisdiction}_OFFICIAL_LIVE_TITLE_REGISTER",
                         "effective_on": edition.isoformat(), "edition_basis": basis,
                         "edition_id": f"{basis}:{evidence['acquired_at_local']}:{evidence['source_sha256']}",
                         "locator": row.locator, "field": row.field, "quote": row.party, "project_link": scope,
                         "title_granted_on": row.grant.isoformat(), "title_expires_on": row.expiry.isoformat(),
                         "holder_effective_on": row.effective.isoformat() if row.effective else None,
                         "native_lifecycle_type": row.lifecycle},
            "temporal_decision": json.loads(canonical_json(temporal.to_dict()))}


def read_government_title_rows(raw, jurisdiction, title_ids):
    """Parse the native legal-register rows for requested title identifiers."""
    titles = {title_identity(value) for value in title_ids}
    return _nt_groups(raw, titles) if jurisdiction == "NT" else _feature_groups(raw, jurisdiction, titles)


def _evaluate_titles(jurisdiction, bindings, pin, freeze, settings, content, scope_resolver, projects):
    if not pin:
        return [(item, SOURCE_UNAVAILABLE, []) for item in bindings]
    raw, proof, evidence = _bind_capture(jurisdiction, pin, freeze, content, settings)
    edition, basis, temporal = _edition_date(evidence, raw, jurisdiction, proof, settings)
    native = read_government_title_rows(raw, jurisdiction, (item["tenement_id"] for item in bindings))
    rows = []
    for item in bindings:
        title = title_identity(item["tenement_id"])
        try:
            scope = scope_resolver(item, item["tenement_id"], projects[item["project_id"]])
        except (OSError, ValueError, KeyError):
            scope = None
        if scope is None:
            rows.append((item, SCOPE_UNVERIFIED, []))
        elif title not in native:
            rows.append((item, TITLE_NOT_RETURNED, []))
        else:
            candidates, reason = _live_holders(native[title], edition)
            rows.append((item, reason, [_holder_row(row, jurisdiction, evidence, edition, basis, temporal, scope)
                                        for row in candidates]))
    return rows


def load_government_title_spec(path, pin):
    """Read a profile-relative versioned Decision 29 binding."""
    child = (path.parent / pin["path"]).resolve()
    if not child.is_relative_to(path.parent.resolve()):
        raise ContractViolation("Government title binding lies outside its study profile")
    raw = child.read_bytes()
    if sha256(raw).hexdigest() != pin["sha256"]:
        raise ContractViolation("Government title binding SHA differs from its study profile")
    return json.loads(raw)


def government_title_source_shas(spec):
    """Return exact external edition inputs for CAS replay."""
    return {pin[field] for pin in spec["sources"].values() for field in ("source_sha256", "receipt_sha256")}


def review_title_editions(spec, settings, projects, scope_resolver, content):
    """Verify per-title legal roles from pinned public bytes and a separate Project-title anchor."""
    if spec["schema"] != SCHEMA:
        raise ContractViolation("Government title binding uses an incompatible schema")
    keys = [(item["jurisdiction"], item["project_id"], title_identity(item["tenement_id"]))
            for item in spec["bindings"]]
    if any(state not in _AUTHORITY or pid not in projects for state, pid, _ in keys) or len(keys) != len(set(keys)):
        raise ContractViolation("Government title bindings require unique registered Project-title keys")
    freeze = read_acquisition_freeze(settings)
    if freeze is None:
        raise ContractViolation("Government title editions require the sealed acquisition")
    groups = defaultdict(list)
    for item in spec["bindings"]:
        groups[item["jurisdiction"]].append(item)
    output = defaultdict(list)
    for jurisdiction, bindings in groups.items():
        try:
            reviewed = _evaluate_titles(jurisdiction, bindings, spec["sources"].get(jurisdiction), freeze,
                                        settings, content, scope_resolver, projects)
        except (OSError, ValueError, KeyError, TypeError, BadZipFile, ElementTree.ParseError, InvalidOperation):
            reviewed = [(item, SOURCE_UNAVAILABLE, []) for item in bindings]
        for item, reason, holders in reviewed:
            output[item["project_id"]].append({"tenement_id":item["tenement_id"], "reason":reason,
                                               "jurisdiction":jurisdiction, "holders":holders})
    return dict(output)


# Public entry points for evidence-bound Census readback.
NT_MEMBER = _NT_MEMBER
NT_TAG = _NT_TAG
bind_register_capture = _bind_capture
edition_date = _edition_date
live_holders = _live_holders
nsw_holder = _nsw_holder
nt_groups = _nt_groups
qld_holder = _qld_holder
recorded_headers = _recorded_headers
title_scope_aliases = _title_scope_aliases
