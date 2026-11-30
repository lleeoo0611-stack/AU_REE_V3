"""Verify legal links between governed title holders and the cutoff ASX directory."""

from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
import re

from .contracts import ContractViolation, canonical_json
from .development import bind_native_quote
from .exchange_listing import canonical_issuer_name
from .issuer_publication import PUBLICATION_SCHEMA, is_dated_asx_pdf, verify_publisher_edition
from .registry import SHA256
from .sources import validate_edition_proofs


DIRECT = "CURRENT_TITLE_HOLDER_MATCHES_ASX_DIRECTORY"
CONTROLLED = "CURRENT_TITLE_HOLDER_CONTROLLED_BY_LISTED_ISSUER"
AMBIGUOUS = "CONFLICTING_TITLE_HOLDER_ISSUER_LINKS"
UNBOUND = "CURRENT_TITLE_HOLDER_AND_LISTED_PARENT_UNBOUND"
NO_CURRENT_TITLE = "NO_CURRENT_PROJECT_TITLE_HOLDER_SNAPSHOT"
_CHAIN_ROLES = {DIRECT, CONTROLLED}
_ATTRIBUTE_FIELDS = {"asx_code": "ASX_CODE", "unlisted_company": "UNLISTED_COMPANY"}
_ACTIVE = {"ACTIVE", "LIVE", "CURRENT", "GRANTED"}
_CONTROL = re.compile(r"\b(?:a\s+)?(?:direct\s+|indirect\s+)?(?:(?:wholly[- ]owned|100\s*%[- ](?:owned)?)\s+)?subsidiary\s+of\b|\b100\s*%\s+owned\s+by\b", re.I)
_NEGATED = re.compile(r"\b(?:former(?:ly)?|previously|ceased|proposed|conditional|not|would|will|intends?|option)\b", re.I)
_CAPTURE_ROLE = "CAPTURE_AS_EDITION"


def _digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


POLICY_SHA256 = _digest({"schema": "registered-title-holder-issuer-chain-v1", "role": "CENSUS_LISTING_METADATA",
                         "temporal_status": "CURRENT_REGISTRATION_AND_EXACT_CUTOFF_DIRECTORY",
                         "paths": [DIRECT, CONTROLLED], "operator": "INDEPENDENT", "applicability": "INDEPENDENT"})


def _identity(value):
    return canonical_issuer_name(value or "")


def _full_name_matches(companies):
    by_name = defaultdict(list)
    for code, row in companies.items():
        by_name[_identity(row["legal_name"])].append(code)
    return by_name


def _current_holding(item, content, settings):
    evidence = item.get("evidence", {})
    temporal = item.get("temporal_decision", {})
    if (item.get("status") != "VERIFIED" or item.get("registered_government_holder") is not True
            or str(item.get("title_status")).upper() not in _ACTIVE or not _identity(item.get("legal_name"))
            or not item.get("tenement_id") or not isinstance(evidence.get("project_link"), dict)
            or temporal.get("status") != "ELIGIBLE" or temporal.get("source_sha256") != evidence.get("source_sha256")):
        return False
    scope = evidence["project_link"]
    if (not all(evidence.get(key) for key in ("source_sha256", "source_capture_sha256", "locator", "effective_on"))
            or not all(scope.get(key) for key in ("source_sha256", "locator"))
            or not (scope.get("source_url") or scope.get("url"))
            or not scope["locator"].startswith("PDF page ")):
        return False
    receipt = json.loads(content.read(evidence["source_capture_sha256"]))
    captured = datetime.fromisoformat(receipt["acquired_at"])
    if captured.utcoffset() is None:
        raise ContractViolation("Current title authority requires a recorded capture timezone")
    cutoff = settings.research_cutoff.isoformat()
    return (evidence["effective_on"] <= cutoff
            and captured.astimezone(settings.timezone).date() == settings.research_cutoff)


def _find_exact_name(directory, names, legal):
    codes = names.get(_identity(legal), ())
    if len(codes) != 1:
        return None
    return directory.find(codes[0], legal)


def _controlled_sentence(quote, child, parent):
    normalized = _identity(quote)
    child_name, parent_name = _identity(child), _identity(parent)
    child_pattern = re.compile(rf"(?<!\w){re.escape(child_name)}(?!\w)")
    parent_pattern = re.compile(rf"(?<!\w){re.escape(parent_name)}(?!\w)")
    if not child_name or not parent_name or child_name == parent_name or _NEGATED.search(normalized):
        return False
    for child_witness in child_pattern.finditer(normalized):
        following = normalized[child_witness.end():].strip(" ,(")
        relation = _CONTROL.match(following.removeprefix("which ").removeprefix("is ").strip())
        if relation:
            parent_witness = parent_pattern.match(following.removeprefix("which ").removeprefix("is ").strip()[relation.end():].strip())
            if parent_witness:
                return True
    return False


def _publication_of_control(edition, content, settings):
    proofs = validate_edition_proofs(content, edition, settings.timezone)
    dates = {item.public_on for item in proofs if item.kind == "PUBLISHER_EDITION_RECORD"}
    if dates:
        return next(iter(dates)) if len(dates) == 1 else None
    if not proofs or not is_dated_asx_pdf(edition["final_url"]):
        return None
    record = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH", "source_sha256": edition["sha256"],
              "capture_sha256": edition["receipt_sha256"]}
    receipt = json.loads(content.read(edition["receipt_sha256"]))
    proof = verify_publisher_edition(record, receipt=receipt, edition=edition, timezone=settings.timezone,
                                     reference_sha=sha256((canonical_json(record) + "\n").encode()).hexdigest())
    return proof.public_on


def _controlled_table(spec, document, edition, anchor, parent, child):
    table = spec["control_table"]
    controls = {key: bind_native_quote(document, edition["source_key"], spec["page"], quote,
                                       f"LEGAL_CONTROL_TABLE_{key.upper()}") for key, quote in table.items()}
    if (set(controls) != {"heading", "parent", "ownership"}
            or not re.search(r"\b(?:consolidated entities|subsidiaries)\b", controls["heading"].quote, re.I)
            or _identity(parent) not in _identity(controls["parent"].quote)
            or _identity(parent) in _identity(anchor.quote)
            or not _identity(anchor.quote).startswith(_identity(child) + " ")
            or not re.search(r"\b(?:ownership|equity)\b", controls["ownership"].quote, re.I)
            or not re.search(r"\binterest\b", controls["ownership"].quote, re.I)
            or any(item.text_span["end"] > anchor.text_span["start"] for item in controls.values())):
        return None
    if not re.search(r"\b(?:Australia|[A-Z][A-Za-z]+)\s+(?:100|[5-9][0-9])(?:\.\d+)?\s*(?:%\s*)?\d",
                     anchor.quote):
        return None
    return [item.to_dict() for item in controls.values()]


def _parent_control(spec, edition, project, registered, directory, people, verified, content, cache, settings):
    if not edition or edition["receipt_sha256"] not in verified or edition["kind"] != "pdf":
        return None
    if (project not in edition["project_ids"] or edition["sha256"] != spec["source_sha256"]
            or edition["temporal_decision"]["status"] != "ELIGIBLE"):
        return None
    name, child, public = spec["parent_legal_name"], spec["holder_legal_name"], spec["public_on"]
    parent = _find_exact_name(directory, people, name)
    if (not parent or public > settings.research_cutoff.isoformat()
            or not any(_identity(holder["legal_name"]) == _identity(child) for holder in registered)
            or _publication_of_control(edition, content, settings) != public):
        return None
    document = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
    anchor = bind_native_quote(document, edition["source_key"], spec["page"], spec["quote"], "LEGAL_SUBSIDIARY_CONTROL")
    other_anchors = []
    if "control_table" in spec:
        other_anchors = _controlled_table(spec, document, edition, anchor, name, child)
        if not other_anchors:
            return None
    elif not _controlled_sentence(anchor.quote, child, name):
        return None
    return {"directory": parent, "corporate_relationship": {**anchor.to_dict(), "source_url": edition["url"],
             "source_capture_sha256": edition["receipt_sha256"], "public_on": public, "holder_legal_name": child,
             "parent_legal_name": name, "control_table_anchors": other_anchors}}


def _new_link(holder, directory, *, corporate=None):
    return {"role": CONTROLLED if corporate else DIRECT, "registered_title": holder, "directory": directory,
            **({"corporate_relationship": corporate} if corporate else {})}


def _project_links(project, registered, specs, directory, editions, verified, content, cache, settings):
    names = _full_name_matches(directory.rows)
    parents = defaultdict(list)
    for spec in specs:
        if control := _parent_control(spec, editions.get(spec["source_capture_sha256"]), project, registered,
                                      directory, names, verified, content, cache, settings):
            parents[_identity(spec["holder_legal_name"])].append(control)
    links = []
    for holder in registered:
        if direct := _find_exact_name(directory, names, holder["legal_name"]):
            links.append(_new_link(holder, direct))
        else:
            links.extend(_new_link(holder, match["directory"], corporate=match["corporate_relationship"])
                         for match in parents[_identity(holder["legal_name"])])
    return links


def resolve_holder_issuer(row, specs, directory, editions, verified, content, cache, settings):
    """Retain each exact title-to-listed-entity association, including JV participants."""
    incumbent = row["issuer"]
    if directory is None or directory.edition["edition_date"] != settings.research_cutoff.isoformat():
        return incumbent, [], "EXACT_CUTOFF_EXCHANGE_DIRECTORY_UNAVAILABLE"
    active = [item for item in row["registered_holders"] if _current_holding(item, content, settings)]
    if not active:
        return incumbent, [], NO_CURRENT_TITLE
    links = _project_links(row["project_id"], active, specs, directory, editions, verified, content, cache, settings)
    codes = {link["directory"]["ticker"] for link in links}
    if not codes:
        return incumbent, links, UNBOUND
    if len(codes) != 1 or incumbent.get("ticker") and incumbent["ticker"] not in codes or incumbent["listing_status"] == "DELISTED":
        return incumbent, links, AMBIGUOUS
    first = min(links, key=lambda link: (link["role"] != DIRECT, link["registered_title"]["tenement_id"]))
    if incumbent["listing_status"] == "LISTED":
        return incumbent, links, first["role"]
    joined = {**incumbent, "listing_status": "LISTED", "exchange": "ASX", "ticker": first["directory"]["ticker"],
              "legal_name": first["directory"]["legal_name"], "status_date": first["directory"]["edition_date"],
              "reason": first["role"], "directory_evidence": first["directory"], "holder_issuer_link": first}
    return joined, links, first["role"]


def _projected_listing(row, column, manifest, release):
    proof = row["issuer"]["holder_issuer_link"]
    holder, directory = proof["registered_title"], proof["directory"]
    evidence = holder["evidence"]
    temporal = holder["temporal_decision"]
    reference = proof.get("corporate_relationship") or evidence["project_link"]
    role = proof["role"]
    construct = [POLICY_SHA256, row["project_id"], column, release, manifest, proof]
    link_sha = _digest(construct)
    metadata = {
        "evidence_type": "SOURCE_BOUND_TEXT_ATTRIBUTE", "display_only": True, "policy_sha256": POLICY_SHA256,
        "attribute_kind": _ATTRIBUTE_FIELDS[column], "attribute_role": role, "publication_date": directory["edition_date"],
        "native_field": "registered_title_holder", "native_value": holder["legal_name"],
        "source_capture_sha256": evidence["source_capture_sha256"], "source_manifest_sha256": manifest,
        "research_cutoff": row["cutoff"], "dataset_version_date": evidence["effective_on"],
        "scope_reference_sha256": reference.get("source_sha256") or reference["source_sha"],
        "scope_reference_locator": reference["locator"],
        "scope_reference_url": reference.get("source_url") or reference["url"],
        **{f"issuer_asx_directory_{key}": directory[key] for key in (
            "source_sha256", "source_capture_sha256", "source_url", "edition_date", "csv_row", "legal_name",
        )},
        **({"research_method_flag": _CAPTURE_ROLE} if evidence.get("edition_basis") == _CAPTURE_ROLE else {}),
        "holder_issuer_link": proof, "holder_issuer_link_sha256": link_sha, "issuer_asx_directory_code": directory["ticker"],
        "temporal_decision": temporal,
    }
    return {
        "value": directory["ticker"] if column == "asx_code" else "否", "value_origin": "SOURCE_EVIDENCE",
        "value_state": "PRESENT", "evidence_state": "VALIDATED_DESCRIPTIVE", "reason": role,
        "source_sha256": evidence["source_sha256"], "source_key": evidence["kind"], "source_url": evidence["source_url"],
        "anchor_id": _digest(["REGISTERED_TITLE_ANCHOR", holder]), "locator": canonical_locator(evidence["locator"]),
        "scope": row["project_name"], "rules_sha256": POLICY_SHA256, "release_id": release,
        "selection_id": _digest(["SELECTED_LISTING", link_sha]), "validation_id": _digest(["VALIDATED_LISTING", link_sha]),
        "temporal_decision_id": temporal["decision_id"], "temporal_status": temporal["status"],
        "temporal_evidence_ids": canonical_json(temporal["matching_evidence_ids"]),
        "temporal_policy_version": temporal["policy_version"], "metadata_evidence": canonical_json(metadata),
    }


def canonical_locator(locator):
    """Preserve a native title locator, whether the official service returns text or structured fields."""
    return canonical_json(locator) if isinstance(locator, dict) else locator


def holder_listing_cells(rows, source_manifest_sha256, release_id):
    """Project only newly authenticated title-derived issuer cells into Census."""
    return {(row["project_id"], column): _projected_listing(row, column, source_manifest_sha256, release_id)
            for row in rows or () if row["issuer"].get("holder_issuer_link") for column in _ATTRIBUTE_FIELDS}


def matches_holder_listing(kind, column, value, scope, metadata):
    """Verify the separate legal-holder listing role in published descriptive metadata."""
    role = metadata.get("attribute_role")
    directory_day = metadata.get("issuer_asx_directory_edition_date")
    holder = metadata.get("native_value")
    issuer = metadata.get("issuer_asx_directory_legal_name")
    locator = metadata.get("scope_reference_locator")
    code = metadata.get("issuer_asx_directory_code")
    if (role not in _CHAIN_ROLES or _ATTRIBUTE_FIELDS.get(column) != kind or not scope or not holder or not issuer
            or not isinstance(locator, str) or not locator.startswith("PDF page ")
            or metadata.get("policy_sha256") != POLICY_SHA256 or metadata.get("research_cutoff") != directory_day
            or metadata.get("publication_date") != directory_day or not isinstance(code, str)
            or not re.fullmatch(r"[A-Z0-9]{3,6}", code)
            or any(not isinstance(metadata.get(name), str) or not SHA256.fullmatch(metadata[name]) for name in (
                "scope_reference_sha256", "source_capture_sha256", "issuer_asx_directory_source_sha256",
                "issuer_asx_directory_source_capture_sha256",
            ))
            or (role == DIRECT and _identity(holder) != _identity(issuer))):
        return False
    if column == "asx_code":
        return value == code
    return value == "否"


def assert_holder_listing_cell(cell, saved):
    """Recompute the exact project, title, issuer and selection composite fingerprint."""
    proof = saved["holder_issuer_link"]
    recorded = {"project_id": cell["project_id"], "project_name": cell["scope"], "cutoff": saved["research_cutoff"],
                "issuer": {"holder_issuer_link": proof}}
    expected = _projected_listing(recorded, cell["column_id"], saved["source_manifest_sha256"], cell["release_id"])
    valid = matches_holder_listing(saved["attribute_kind"], cell["column_id"], cell["value"], cell["scope"], saved)
    if not valid or any(cell[field] != expected[field] for field in expected if field != "metadata_evidence") or saved != json.loads(expected["metadata_evidence"]):
        raise ContractViolation("Census listing does not bind the verified registered title and exact ASX rows")
