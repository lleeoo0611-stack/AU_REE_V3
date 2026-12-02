"""Verify project tenure and issuer evidence at a fixed research cutoff."""

from collections import Counter, defaultdict
import csv
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
import json
import re
from urllib.parse import parse_qs, urlsplit

from .contracts import ContractViolation, canonical_json, require_text
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .development import bind_native_quote, reported_calendar_date
from .documents import DocumentCache, DocumentError
from .exchange_listing import asx_removal_pins, exchange_listing_pins, load_asx_directory, review_asx_removals
from .geography import review_registered_tenement_holders
from .holder_issuer_chain import resolve_holder_issuer
from .issuer_publication import completed_months, current_window_start
from .issuer_status import index_scope_aliases
from .registry import SHA256
from .sources import ContentStore, validate_capture_proof, validate_edition_proofs


SCHEMA = "project-holders-v1"
ROLLING_SCHEMA = "project-holders-v2"
TITLE_ISSUER_SCHEMA = "project-holders-v3"
ISSUER_SCHEDULE = "ISSUER_TENEMENT_SCHEDULE"
LISTING_STATES = frozenset({"LISTED", "UNLISTED_PRIVATE", "UNLISTED_GOVERNMENT", "DELISTED", "UNKNOWN"})
_FUTURE_OR_FORMER = re.compile(
    r"\b(?:formerly|previously|proposed|conditional|option to|earn.in|will|subject to|would|ceased|no longer|not)\b", re.I,
)
_TENEMENT = re.compile(r"[A-Z]{1,4}\s*\d+(?:\s*/\s*\d+)?", re.I)
_WITNESS_ROLES = ("scope", "date", "holder", "table_header", "legal_name")
_WA_HOST = "services.slip.wa.gov.au"
_WA_LAYER = "/public/rest/services/SLIP_Public_Services/Industry_and_Mining/MapServer/3"
_WA_FIELDS = tuple(f"holder{number}" for number in range(1, 10))


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ContractViolation("Holder evidence requires an exact calendar day")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ContractViolation("Holder evidence has an invalid calendar day") from error


def _has(text, value):
    term = re.escape(" ".join(value.split()))
    return re.search(rf"(?<!\w){term}(?!\w)", " ".join(text.split()), re.I) is not None


def _tenure(text, identity):
    comparable = lambda value: re.sub(r"\s+", "", value).casefold()
    return any(comparable(token.group()) == comparable(identity) for token in _TENEMENT.finditer(text))


def _interest(value):
    if value is None:
        return None
    try:
        if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.\d+)?", value):
            raise InvalidOperation()
        result = Decimal(value)
    except InvalidOperation as error:
        raise ContractViolation("Project tenure percentage must retain a finite reported number") from error
    if not 0 < result <= 100:
        raise ContractViolation("Project tenure percentage must be greater than 0 and at most 100")
    return result


def _check_holder(holder):
    evidence = holder.get("evidence", {})
    require_text(legal_holder=holder.get("legal_name"), tenement_id=holder.get("tenement_id"))
    if not _TENEMENT.fullmatch(holder["tenement_id"]) or evidence.get("kind") != ISSUER_SCHEDULE:
        raise ContractViolation("Unsupported Project holder binding")
    for field in ("source_sha256", "source_capture_sha256"):
        if not isinstance(evidence.get(field), str) or not SHA256.fullmatch(evidence[field]):
            raise ContractViolation("Holder evidence requires exact source and capture SHA")
    require_text(source_url=evidence.get("source_url"), native_quote=evidence.get("quote"))
    if (not evidence["source_url"].startswith("https://") or type(evidence.get("page")) is not int
            or evidence["page"] < 1):
        raise ContractViolation("Holder evidence requires a public exact native witness")
    _day(evidence["effective_on"])
    _interest(holder.get("interest_pct"))
    for key in _WITNESS_ROLES:
        witness = evidence.get(f"{key}_witness")
        if witness is not None:
            require_text(**{f"{key}_quote": witness.get("quote")})
            if type(witness.get("page")) is not int or witness["page"] < 1:
                raise ContractViolation(f"Holder {key} witness requires a native page")


def _binding_rows(path, settings, registry):
    payload = path.read_bytes()
    spec = json.loads(payload)
    if (spec.get("schema") not in {SCHEMA, ROLLING_SCHEMA, TITLE_ISSUER_SCHEMA} or spec.get("cutoff") != settings.research_cutoff.isoformat()
            or spec.get("timezone") != str(settings.timezone)):
        raise ContractViolation("Project holder table uses another study cutoff or contract")
    projects = {project.project_id: project.name for project in registry.projects}
    rows = {row["project_id"]: row for row in spec["projects"]}
    if len(rows) != len(spec["projects"]) or rows.keys() != projects.keys():
        raise ContractViolation("Holder table must cover each registered Project exactly once")
    for key, row in rows.items():
        _check_binding_row(row, projects[key])
    return rows, sha256(payload).hexdigest()


def project_holder_source_shas(path):
    """Return exact external profile source objects for the release closure."""
    document = json.loads(path.read_bytes())
    government = document.get("government_wa")
    digests = set()
    if government:
        digests.update(government[section][key] for section in ("data", "metadata")
                       for key in ("source_sha256", "receipt_sha256"))
        if len(digests) != 4 or any(not isinstance(value, str) or not SHA256.fullmatch(value) for value in digests):
            raise ContractViolation("Government holder publication requires four immutable source objects")
    if pin := exchange_listing_pins(path):
        digests.add(pin["source_sha256"])
        if "receipt_sha256" in pin:
            digests.add(pin["receipt_sha256"])
    for pin in asx_removal_pins(document).values():
        digests.update((pin["archive_sha256"], pin["capture_sha256"]))
    if government_pin := document.get("government_title_editions"):
        from .government_title_editions import government_title_source_shas, load_government_title_spec

        digests.update(government_title_source_shas(load_government_title_spec(path, government_pin)))
    return digests

def _check_binding_row(row, name):
    issuer = row["issuer"]
    require_text(holder_gap=row.get("holder_gap"), issuer_reason=issuer.get("reason"))
    if row.get("project_name") != name:
        raise ContractViolation("Project holder row must retain exact register identity")
    if issuer.get("listing_status") not in LISTING_STATES:
        raise ContractViolation("Project holder row must record a governed listing state")
    if issuer["listing_status"] == "UNKNOWN" and (issuer.get("exchange") or issuer.get("ticker")):
        raise ContractViolation("Unknown listing cannot assert a current exchange or ticker")
    for holder in row["holders"]:
        _check_holder(holder)
    identities = [(holder["tenement_id"], holder["legal_name"], holder["evidence"]["source_sha256"])
                  for holder in row["holders"]]
    if len(set(identities)) != len(identities):
        raise ContractViolation("Holder evidence repeats a legal holder/title/source association")


def _source_and_time(binding, project, editions, verified, content, settings):
    edition = editions.get(binding["source_capture_sha256"])
    if (not edition or edition["receipt_sha256"] not in verified or edition["kind"] != "pdf"
            or project.project_id not in edition["project_ids"]
            or (edition["sha256"], edition["url"]) != (binding["source_sha256"], binding["source_url"])):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "HOLDER_SCOPED_SOURCE_EDITION_NOT_ATTESTED")
    cutoff = settings.research_cutoff.isoformat()
    proofs = validate_edition_proofs(content, edition, settings.timezone)
    if _day(binding["effective_on"]) > settings.research_cutoff:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "HOLDER_EFFECTIVE_DATE_AFTER_CUTOFF")
    decision = evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, effective_date=binding["effective_on"],
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs,
    )
    if decision.status != "ELIGIBLE":
        raise DocumentError("EVIDENCE_INSUFFICIENT", decision.reason)
    return edition, proofs, decision


def _take_anchors(cache, content, edition, evidence):
    document = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
    witnesses = {"row": evidence}
    witnesses.update({key: evidence[f"{key}_witness"] for key in _WITNESS_ROLES
                      if evidence.get(f"{key}_witness")})
    return {key: bind_native_quote(document, edition["source_key"], witness["page"], witness["quote"],
                                   f"TENEMENT_{key.upper()}", context=witness.get("context"))
            for key, witness in witnesses.items()}


def _project_title_aliases(project):
    names = index_scope_aliases(project)
    _, has_variant, variant = project.name.partition(" — ")
    if has_variant and variant.casefold().endswith(" scope"):
        names = names[:1]
    if qualifier := re.fullmatch(r"(.+?)\s+(?:heavy|light) rare earths? project", project.name, re.I):
        names = (qualifier[1], *names)
    explicit_project_codes = tuple(re.findall(r"\b[A-Z]{2,}\d+[A-Za-z]?\b", variant))
    return project.name, *names, *explicit_project_codes


def _checked_scope(project, holder, anchors):
    text = (anchors.get("scope") or anchors["row"]).quote
    text = re.sub(re.escape(holder["legal_name"]), "", text, flags=re.I)
    return (_tenure(text, holder["tenement_id"])
            and any(_has(text, name) for name in _project_title_aliases(project)))


def _in_clause(claim, name, expected):
    entity = rf"(?<!\w){re.escape(name)}(?!\w)"
    number = r"(?P<pct>\d+(?:\.\d+)?)\s*%"
    one = rf"(?:{number}[-\s]*)?(?:held|owned)\s+(?:directly\s+)?by\s+{entity}"
    two = rf"{entity}\s+(?:directly\s+)?(?:holds?|owns?)\b(?:\s+{number})?"
    if expected is None and re.search(rf"{entity}\s+is currently listed as (?:the )?tenement holder\b", claim, re.I):
        return True
    for pattern in (one, two):
        matches = re.finditer(pattern, claim, re.I)
        if any(expected is None or match["pct"] and Decimal(match["pct"]) == expected for match in matches):
            return True
    return False


def _table_owner(claim, holder, anchors, expected):
    header, row = anchors.get("table_header"), anchors["row"]
    if header is None or header.page != row.page or header.text_span["end"] >= row.text_span["start"]:
        return False
    columns = " ".join(header.quote.split())
    entity = holder["legal_name"]
    alias = holder.get("native_legal_alias")
    if alias:
        witness = anchors.get("legal_name")
        if not witness or not re.search(rf"\b{re.escape(alias)}\s*:\s*{re.escape(entity)}\b", witness.quote, re.I):
            return False
        entity = alias
    if not _has(claim, entity):
        return False
    if re.search(r"\bRegistered holder\s+Interest\b", columns, re.I):
        listed = re.search(rf"\b{re.escape(entity)}\s+(\d+(?:\.\d+)?)%$", claim, re.I)
        return bool(listed and expected is not None and Decimal(listed[1]) == expected)
    if not re.search(r"\bcurrent\b", claim, re.I):
        return False
    if re.search(r"\bHolder\s+Project\s+Status\b", columns, re.I):
        return expected is None
    if not re.search(r"\bRegistered Owner\D{0,3}%\s*Interest\b", columns, re.I):
        return False
    owner_value = re.search(rf"\b{re.escape(entity)}\s+(\d+(?:\.\d+)?)%?\s+Current\b", claim, re.I)
    return bool(owner_value and expected is not None and Decimal(owner_value[1]) == expected)


def _checked_ownership(holder, anchors):
    row = anchors["row"].quote
    claim = (anchors.get("holder") or anchors["row"]).quote
    expected = _interest(holder.get("interest_pct"))
    return (_tenure(row, holder["tenement_id"]) and _tenure(claim, holder["tenement_id"])
            and not _FUTURE_OR_FORMER.search(claim) and not _FUTURE_OR_FORMER.search(row)
            and (_in_clause(claim, holder["legal_name"], expected) or _table_owner(claim, holder, anchors, expected)))


def _checked_effective(binding, anchors, proofs):
    token = binding.get("effective_date_token")
    if token:
        witness = anchors.get("date") or anchors["row"]
        try:
            return _has(witness.quote, token) and reported_calendar_date(token) == binding["effective_on"]
        except (ValueError, TypeError):
            return False
    # An exact publisher date may date a current-tense claim. A capture day cannot
    # stand in for the date the issuer made the assertion.
    return any(proof.kind == "PUBLISHER_EDITION_RECORD" and proof.public_on == binding["effective_on"]
               for proof in proofs)


def _verify_holder(holder, project, editions, verified, content, cache, settings):
    evidence = holder["evidence"]
    try:
        edition, proofs, temporal = _source_and_time(evidence, project, editions, verified, content, settings)
        anchors = _take_anchors(cache, content, edition, evidence)
        if not _checked_scope(project, holder, anchors):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "HOLDER_PROJECT_TITLE_SCOPE_NOT_ATTESTED")
        if not _checked_ownership(holder, anchors):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "TITLE_LEGAL_HOLDER_OR_REPORTED_INTEREST_NOT_ATTESTED")
        if not _checked_effective(evidence, anchors, proofs):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "TITLE_HOLDING_EFFECTIVE_DAY_NOT_ATTESTED")
    except (OSError, ValueError) as error:
        return {**holder, "status": "BLOCKED", "reason": str(error)}
    return {**holder, "status": "VERIFIED", "record_type": "ISSUER_REPORTED_TENEMENT_HOLDING",
            "registered_government_holder": False, "anchors": [anchor.to_dict() for anchor in anchors.values()],
            "temporal_decision": json.loads(canonical_json(temporal.to_dict()))}


def _selected_holders(cases):
    groups = defaultdict(list)
    for case in cases:
        if case["status"] == "VERIFIED":
            title = re.sub(r"\s+", "", case["tenement_id"]).upper()
            groups[title].append(case)
    selected, conflicts = [], []
    for title, matches in sorted(groups.items()):
        latest = max(case["evidence"]["effective_on"] for case in matches)
        candidates = [case for case in matches if case["evidence"]["effective_on"] == latest]
        holdings = {(case["legal_name"], case.get("interest_pct")) for case in candidates}
        shares = [_interest(share) for _, share in holdings if share is not None]
        if sum(shares, Decimal(0)) > 100 or len({holder for holder, _ in holdings}) != len(holdings):
            conflicts.append({"tenement_id": title, "reason": "TITLE_HOLDER_OR_INTEREST_CONFLICT",
                              "evidence": candidates})
            continue
        unique = {}
        for case in sorted(candidates, key=lambda value: value["evidence"]["source_sha256"]):
            unique.setdefault((case["legal_name"], case.get("interest_pct")), case)
        selected.extend(unique.values())
    return selected, conflicts


def _attributable_entity_cell(project_id, column, attributes):
    from .project_attributes import validate_attribute_cell

    cell = attributes.get((project_id, column))
    if not cell or cell["value_state"] != "PRESENT" or cell["temporal_status"] != "ELIGIBLE":
        return None
    validate_attribute_cell({**cell, "project_id": project_id, "column_id": column})
    metadata = json.loads(cell["metadata_evidence"])
    return {
        "column_id": column, "value": cell["value"], "source_sha256": cell["source_sha256"],
        "source_url": cell["source_url"], "source_capture_sha256": metadata["source_capture_sha256"],
        "page": cell["physical_page"], "locator": cell["locator"], "scope": cell["scope"],
        "selection_id": cell["selection_id"], "publication_date": metadata["publication_date"],
        "anchors": metadata["anchors"], "index_evidence": metadata.get("issuer_index_evidence"),
        "role": metadata["attribute_role"],
    }


def _current_issuer(project, source, attributes):
    known = [_attributable_entity_cell(project.project_id, column, attributes)
             for column in ("asx_code", "unlisted_company")]
    ticker, listed = known
    if not ticker or not listed or listed["value"] != "否":
        return {"legal_name": None, "listing_status": "UNKNOWN", "exchange": None, "ticker": None,
                "reason": source["reason"], "evidence": [item for item in known if item]}
    index = ticker["index_evidence"] or {}
    resolved = index.get("issuer") or next((anchor["quote"] for anchor in ticker["anchors"]
                                            if anchor["role"] == "CURRENT_ISSUER_NAME"), None)
    return {"legal_name": resolved, "exchange": "ASX", "ticker": ticker["value"], "listing_status": "LISTED",
            "reason": "CURRENT_PROJECT_ISSUER_AND_EXCHANGE_PROOFS",
            "status_date": ticker["publication_date"], "evidence": known}


def _rolling_issuer_reviews(rows):
    reviewed = {}
    for row in rows or ():
        key = row["project_id"]
        if proof := row.get("verified_announcement"):
            if key in reviewed and proof != reviewed[key]:
                raise ContractViolation("Holder review found conflicting verified issuer announcements")
            reviewed[key] = proof
    return reviewed


def _dated_removal_source(binding, project, edition, verified, content, cache, settings):
    if (not edition or edition["receipt_sha256"] not in verified or edition["kind"] != "pdf"
            or project.project_id not in edition["project_ids"]
            or edition["sha256"] != binding["source_sha256"]):
        return None
    proofs = validate_edition_proofs(content, edition, settings.timezone)
    publisher_days = {proof.public_on for proof in proofs if proof.kind == "PUBLISHER_EDITION_RECORD"}
    beginning = current_window_start(settings.research_cutoff, settings.issuer_announcement_window_months).isoformat()
    cutoff = settings.research_cutoff.isoformat()
    if (publisher_days != {binding["public_on"]} or not beginning <= binding["public_on"] <= cutoff
            or edition["temporal_decision"]["status"] != "ELIGIBLE"):
        return None
    document = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
    anchors = {role: bind_native_quote(document, edition["source_key"], row["page"], row["quote"],
                                      f"DELISTED_ISSUER_{role.upper()}")
               for role, row in binding["witnesses"].items()}
    return anchors


def _associated_removal_issuer(binding, project, edition, anchors, settings):
    code, issuer = binding["code"], binding["issuer"]
    scope = anchors["scope"]
    if (not _has(anchors["identity"].quote, issuer) or not _has(anchors["identity"].quote, code)
            or not _has(anchors["exchange"].quote, "ASX") or not _has(anchors["exchange"].quote, code)
            or not _has(scope.quote, code)
            or not any(_has(scope.quote, alias) for alias in _project_title_aliases(project))):
        return None
    return {"public_on": binding["public_on"], "source_sha256": edition["sha256"],
            "capture_sha256": edition["receipt_sha256"], "source_url": edition["url"],
            "issuer": issuer, "code": code, "scope": project.name, "scope_quote": scope.quote,
            "scope_locator": scope.locator, "authority": "EXACT_DATED_ASX_PROJECT_ISSUER_BEFORE_REMOVAL",
            "announcement_age_months": completed_months(date.fromisoformat(binding["public_on"]), settings.research_cutoff),
            "issuer_announcement_window_months": settings.issuer_announcement_window_months,
            "independent_issuer_anchors": [anchor.to_dict() for anchor in anchors.values()]}


def _review_removal_scopes(document, registry, editions, verified, content, cache, settings, removals):
    projects = {project.project_id: project for project in registry.projects}
    result = {}
    for binding in document.get("exchange_removal_scopes", ()):
        project_id, code = binding["project_id"], binding["code"]
        if project_id not in projects or code not in removals or project_id in result:
            raise ContractViolation("Exchange removal scope is not a unique study Project and confirmed code action")
        edition = editions.get(binding["source_capture_sha256"])
        try:
            anchors = _dated_removal_source(binding, projects[project_id], edition, verified, content, cache, settings)
        except (OSError, ValueError):
            continue
        if anchors and binding["public_on"] <= removals[code]["archive_day"]:
            proof = _associated_removal_issuer(binding, projects[project_id], edition, anchors, settings)
            if proof:
                result[project_id] = proof
    return result


def _rolling_current_issuer(project, source, attributes, directory, publication, removals):
    issuer = _current_issuer(project, source, attributes)
    code = issuer["ticker"] or (publication or {}).get("code") or project.listing_code
    legal = issuer["legal_name"] or (publication or {}).get("issuer")
    directory_reason = (directory.status(code, legal) if directory else "EXACT_CUTOFF_EXCHANGE_DIRECTORY_UNAVAILABLE")
    exchange = directory.find(code, legal) if directory and code and legal else None
    if exchange and issuer["listing_status"] == "LISTED":
        return {**issuer, "status_date": exchange["edition_date"], "directory_evidence": exchange,
                "announcement_date": (publication or {}).get("public_on", issuer["status_date"]),
                "verified_announcement": publication}
    removal = removals.get(code)
    if (removal and publication and legal and directory and code not in directory.rows
            and directory.edition["temporal_decision"]["status"] == "ELIGIBLE"
            and publication["code"] == code and publication["public_on"] <= removal["archive_day"]):
        return {**issuer, "legal_name": legal, "listing_status": "DELISTED", "exchange": "ASX", "ticker": None,
                "reason": "EXACT_PROJECT_ISSUER_AND_AFFIRMATIVE_EXCHANGE_REMOVAL",
                "verified_announcement": publication, "status_date": removal["archive_day"],
                "exchange_removal_evidence": removal, "exchange_code_lead": code}
    if exchange:
        directory_reason = "EXCHANGE_MATCH_NEEDS_VALIDATED_CENSUS_ISSUER_ASSERTIONS"
    return {**issuer, "legal_name": legal, "listing_status": "UNKNOWN", "exchange": None, "ticker": None,
            "reason": directory_reason, "prior_listing_reason": source["reason"],
            "verified_announcement": publication, "exchange_code_lead": code, "exchange_code_removal_lead": removal}


def _review_row(project, spec, editions, verified, content, cache, settings, attributes, *, rolling=None):
    results = [_verify_holder(claim, project, editions, verified, content, cache, settings)
               for claim in spec["holders"]]
    selected, conflicts = _selected_holders(results)
    issuer = (_rolling_current_issuer(
        project, spec["issuer"], attributes, rolling[0], rolling[1].get(project.project_id), rolling[2],
    )
              if rolling else _current_issuer(project, spec["issuer"], attributes))
    operator = _attributable_entity_cell(project.project_id, "developer", attributes)
    return {
        "project_id": project.project_id, "project_name": project.name, "state": project.state,
        "cutoff": settings.research_cutoff.isoformat(), "holders": selected, "holder_conflicts": conflicts,
        "holder_gap": spec["holder_gap"], "holder_outcomes": results, "issuer": issuer, "operator": operator,
        "leads": spec.get("leads", []),
    }


def _registered_holdings(settings, manifest, content):
    path = settings.government_geography_path
    if not path:
        return {}
    geography = json.loads(path.read_bytes())
    bindings = geography.get("representative_tenements")
    return review_registered_tenement_holders(bindings, manifest, content) if bindings else {}


def _wa_public_capture(pin, path, settings, content):
    digest, receipt_sha = pin["source_sha256"], pin["receipt_sha256"]
    proof = validate_capture_proof(content, receipt_sha, digest, settings.timezone)
    receipt = json.loads(content.read(receipt_sha))
    predicate = {"f": ["json"]} if path == _WA_LAYER else None
    for key in ("requested_url", "final_url"):
        url = urlsplit(receipt[key])
        if (url.scheme, url.netloc, url.path, url.fragment) != ("https", _WA_HOST, path, ""):
            raise ContractViolation("Government title source was not returned by the registered authority and layer")
        if predicate is not None and parse_qs(url.query) != predicate:
            raise ContractViolation("Government title metadata is not the exact public layer description")
    if parse_qs(urlsplit(receipt["requested_url"]).query) != parse_qs(urlsplit(receipt["final_url"]).query):
        raise ContractViolation("Government title request filters changed during acquisition")
    return json.loads(content.read(digest)), receipt, proof


def _wa_title_features(spec, settings, content):
    metadata, _, _ = _wa_public_capture(spec["metadata"], _WA_LAYER, settings, content)
    fields = {row["name"]: row["type"] for row in metadata["fields"]}
    if (metadata.get("id") != 3 or metadata["name"] != "Mining Tenements (DMIRS-003)"
            or "TENGRAPH" not in metadata["description"] or fields.get("extract_da") != "esriFieldTypeDate"
            or any(fields.get(key) != "esriFieldTypeString" for key in (*_WA_FIELDS, "fmt_tenid", "tenstatus"))):
        raise ContractViolation("Publisher metadata does not establish the native title and edition fields")
    data, receipt, capture = _wa_public_capture(spec["data"], f"{_WA_LAYER}/query", settings, content)
    if "error" in data or data.get("exceededTransferLimit") or not isinstance(data.get("features"), list):
        raise ContractViolation("Official title query did not preserve its returned features")
    features = {row["attributes"]["fmt_tenid"]: row["attributes"] for row in data["features"]}
    if len(features) != len(data["features"]):
        raise ContractViolation("Official title query repeats a native title identifier")
    return features, receipt, capture


def _title_key(value):
    return re.sub(r"\s+", "", value).upper()


def _wa_scope(binding, row, registered, project, editions, verified, content, cache, settings, *, title_matches=None):
    title = _title_key(binding["tenement_id"])
    if scope := binding.get("scope"):
        edition = editions.get(scope["source_capture_sha256"])
        if (not edition or edition["receipt_sha256"] not in verified or edition["kind"] != "pdf"
                or project.project_id not in edition["project_ids"] or edition["temporal_decision"]["status"] != "ELIGIBLE"
                or (edition["sha256"], edition["url"]) != (scope["source_sha256"], scope["source_url"])):
            return None
        document = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
        anchor = bind_native_quote(document, edition["source_key"], scope["page"], scope["quote"], "PROJECT_TITLE_SCOPE",
                                   context=scope.get("context"))
        if not ((title_matches or _tenure)(anchor.quote, title)
                and any(_has(anchor.quote, name) for name in _project_title_aliases(project))):
            return None
        return {**scope, "locator": anchor.locator, "anchor_id": anchor.anchor_id}
    for prior in registered:
        if _title_key(prior["tenement_id"]) == title:
            return prior["evidence"]["project_link"]
    for holder in row["holders"]:
        if _title_key(holder["tenement_id"]) == title:
            return {"source_sha256": holder["evidence"]["source_sha256"], "witnesses": holder["anchors"]}
    return None


def _wa_date(value, settings):
    if type(value) is not int:
        raise ContractViolation("Government title date is not the publisher's native timestamp")
    return datetime.fromtimestamp(value / 1000, UTC).astimezone(settings.timezone).date()


def _wa_bound_holders(feature, pin, receipt, capture, scope, settings):
    cutoff = settings.research_cutoff.isoformat()
    edition_date = _wa_date(feature["extract_da"], settings).isoformat()
    if not edition_date <= capture.public_on or feature["tenstatus"] != "LIVE":
        return [], "NATIVE_TITLE_IS_NOT_LIVE_AT_ATTESTED_EDITION"
    if not _wa_date(feature["grantdate"], settings).isoformat() <= edition_date <= _wa_date(feature["enddate"], settings).isoformat():
        return [], "TITLE_EDITION_OUTSIDE_NATIVE_GRANTED_INTERVAL"
    metadata = pin["metadata"]["source_sha256"]
    digest = pin["data"]["source_sha256"]
    locator = f'fmt_tenid={feature["fmt_tenid"]}; tenid={feature["tenid"]}'
    proof = TemporalEvidence(digest, "PUBLISHER_EDITION_RECORD", edition_date,
                             f"sha256:{metadata}#extract_da:{feature['extract_da']}", metadata)
    temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff, effective_date=edition_date,
                                 acquired_at=receipt["acquired_at"], evidence=(capture, proof))
    if temporal.status != "ELIGIBLE":
        return [], temporal.reason
    holders = [(field, feature[field].strip()) for field in _WA_FIELDS if isinstance(feature.get(field), str)
               and feature[field].strip()]
    if not holders or feature.get("holdercnt") != len(holders):
        return [], "NATIVE_HOLDER_COUNT_OR_FIELDS_INCOMPLETE"
    return [_wa_native_holder(name, field, feature, pin, receipt, scope, edition_date, locator, temporal)
            for field, name in holders], "GOVERNMENT_HOLDER_FIELD_AT_DATASET_EDITION"


def _wa_native_holder(name, field, feature, pin, receipt, scope, edition_date, locator, temporal):
    return {"legal_name": name, "native_holder_text": name, "tenement_id": feature["fmt_tenid"],
            "interest_pct": None, "status": "VERIFIED", "record_type": "GOVERNMENT_REGISTERED_TITLE_FIELD",
            "registered_government_holder": True, "title_status": feature["tenstatus"],
            "evidence": {"kind": "WA_DMIRS_003_TENGRAPH_LIVE_TITLE", "effective_on": edition_date,
                         "source_sha256": pin["data"]["source_sha256"], "source_url": receipt["final_url"],
                         "source_capture_sha256": pin["data"]["receipt_sha256"], "locator": locator,
                         "field": field, "quote": name, "metadata_sha256": pin["metadata"]["source_sha256"],
                         "native_extract_da": feature["extract_da"], "project_link": scope},
            "temporal_decision": json.loads(canonical_json(temporal.to_dict()))}


def _verified_wa_cases(spec, rows, registered, projects, editions, verified, content, cache, settings):
    features, receipt, capture = _wa_title_features(spec, settings, content)
    project_rows = {row["project_id"]: row for row in rows}
    binding_keys = [(item["project_id"], item["tenement_id"]) for item in spec["bindings"]]
    if (len(set(binding_keys)) != len(binding_keys) or not all(project in projects for project, _ in binding_keys)
            or any(not _TENEMENT.fullmatch(title) for _, title in binding_keys)):
        raise ContractViolation("WA title bindings must use known project IDs and unique title identities")
    result = defaultdict(list)
    for binding in spec["bindings"]:
        key, title = binding["project_id"], binding["tenement_id"]
        try:
            scoped = _wa_scope(binding, project_rows[key], registered.get(key, ([], None))[0], projects[key],
                               editions, verified, content, cache, settings)
        except (OSError, ValueError, KeyError):
            scoped = None
        candidates, reason = [], "PROJECT_TITLE_SCOPE_MISSING_OR_UNVERIFIED"
        if scoped and title in features:
            candidates, reason = _wa_bound_holders(features[title], spec, receipt, capture, scoped, settings)
        elif scoped:
            reason = "TITLE_NOT_RETURNED_BY_PINNED_GOVERNMENT_QUERY"
        result[key].append({"tenement_id": title, "reason": reason, "holders": candidates})
    return result


def _combine_registered_history(previous, edition_rows):
    groups = defaultdict(list)
    for holder in (*previous, *(holder for row in edition_rows for holder in row["holders"])):
        groups[_title_key(holder["tenement_id"])].append(holder)
    selected, superseded = [], []
    for key in sorted(groups):
        newest = max(holder["evidence"]["effective_on"] for holder in groups[key])
        for holder in groups[key]:
            target = selected if holder["evidence"]["effective_on"] == newest else superseded
            target.append(holder)
    return selected, superseded


def _tag_registered(row, holdings, reason):
    row["registered_holders"] = holdings
    row["registered_holder_review_reason"] = reason
    for government in holdings:
        title = re.sub(r"\s+", "", government["tenement_id"]).upper()
        candidates = [item for item in row["holders"] if re.sub(r"\s+", "", item["tenement_id"]).upper() == title]
        if not candidates or all(_has(government["native_holder_text"], item["legal_name"]) for item in candidates):
            continue
        same_day = all(item["evidence"]["effective_on"] == government["evidence"]["effective_on"] for item in candidates)
        if same_day:
            row["holder_conflicts"].append({"tenement_id": title, "reason": "GOVERNMENT_REGISTERED_HOLDER_PRECEDENCE",
                                            "registered": government, "issuer_reported": candidates})
        else:
            row["holder_conflicts"].append({"tenement_id": title, "reason": "DIFFERENT_TITLE_ROLE_OR_EVIDENCE_DATE",
                                            "registered": government, "issuer_reported": candidates})



def _current_title_review(path, document, settings, projects, rows, registered, editions, verified, content, cache):
    if not (pin := document.get("government_title_editions")):
        return {}
    from .government_title_editions import load_government_title_spec, review_title_editions, title_identity, verify_native_title_scope

    row_by_project = {row["project_id"]: row for row in rows}

    def scope_resolver(binding, title, project):
        project_row = row_by_project[project.project_id]
        if not binding.get("scope") or title_identity(title) != title_identity(binding["tenement_id"]):
            return None
        if scope := verify_native_title_scope(binding, project, editions, verified, content, cache):
            return scope
        return _wa_scope(binding, project_row, registered.get(project.project_id, ([], ""))[0], project,
                         editions, verified, content, cache, settings,
                         title_matches=lambda text, expected: any(title_identity(item.group()) == title_identity(expected)
                                                                  for item in _TENEMENT.finditer(text) if "/" not in item.group()))

    spec = load_government_title_spec(path, pin)
    return review_title_editions(spec, settings, projects, scope_resolver, content)


def _enrich_issuer_links(row, ledger, directory, editions, verified, content, cache, settings):
    project = row["project_id"]
    sources = [witness for witness in ledger if witness["project_id"] == project]
    issuer, links, reason = resolve_holder_issuer(row, sources, directory, editions, verified, content, cache, settings)
    if issuer["listing_status"] == "UNKNOWN" and reason in {"CURRENT_TITLE_HOLDER_AND_LISTED_PARENT_UNBOUND", "CONFLICTING_TITLE_HOLDER_ISSUER_LINKS"}:
        issuer = {**issuer, "prior_listing_reason": issuer["reason"], "reason": reason}
    row["issuer"] = {**issuer, "verified_holder_issuer_links": links, "holder_issuer_link_reason": reason}
    return reason

def review_project_holders(path, settings, registry, manifest, source_receipt, assets, attributes, *, issuer_reviews=None):
    """Re-run holding claims and record current issuer/operator results without mixing entity roles."""
    if manifest is None or source_receipt is None or not assets:
        raise ContractViolation("Holder review requires the pinned manifest and exact source CAS")
    bindings, digest = _binding_rows(path, settings, registry)
    content, cache = ContentStore(assets), DocumentCache()
    editions = {edition["receipt_sha256"]: edition for edition in manifest["editions"]}
    verified = frozenset(source_receipt["verified_capture_sha256"])
    document = json.loads(path.read_bytes())
    rolling = None
    if document["schema"] in {ROLLING_SCHEMA, TITLE_ISSUER_SCHEMA}:
        removals = review_asx_removals(document, settings, content)
        earlier = _review_removal_scopes(document, registry, editions, verified, content, cache, settings, removals)
        publications = {**earlier, **_rolling_issuer_reviews(issuer_reviews)}
        rolling = load_asx_directory(path, settings, content), publications, removals
    rows = [_review_row(project, bindings[project.project_id], editions, verified, content, cache, settings, attributes,
                        rolling=rolling) for project in registry.projects]
    registered = _registered_holdings(settings, manifest, content)
    spec = document.get("government_wa")
    projects = {project.project_id: project for project in registry.projects}
    wa = _verified_wa_cases(spec, rows, registered, projects, editions, verified, content, cache, settings) if spec else {}
    v3 = document["schema"] == TITLE_ISSUER_SCHEMA
    current_titles = _current_title_review(path, document, settings, projects, rows, registered, editions, verified,
                                           content, cache) if v3 else {}
    link_reasons = Counter()
    for row in rows:
        previous, reason = registered.get(row["project_id"], ([], "NO_VERSIONED_EXACT_GOVERNMENT_PROJECT_TITLE_LINK"))
        gov_rows = [*wa.get(row["project_id"], ()), *current_titles.get(row["project_id"], ())]
        combined, history = _combine_registered_history(previous, gov_rows)
        _tag_registered(row, combined, "GOVERNMENT_HOLDER_FIELD_AT_DATASET_EDITION" if combined else reason)
        row.update(registered_holding_history=history, government_title_review=gov_rows)
        if v3:
            link_reasons[_enrich_issuer_links(row, document.get("issuer_legal_links", ()), rolling[0], editions, verified,
                                               content, cache, settings)] += 1
    return rows, {
        "schema": document["schema"], "bindings_sha256": digest, "projects": len(rows),
        "cutoff": settings.research_cutoff.isoformat(), "timezone": str(settings.timezone),
        "listing_status_counts": dict(Counter(row["issuer"]["listing_status"] for row in rows)),
        "listing_unknown_reasons": {row["project_id"]: row["issuer"]["reason"] for row in rows
                                    if row["issuer"]["listing_status"] == "UNKNOWN"},
        "verified_holding_projects": sum(bool(row["holders"]) for row in rows),
        "verified_registered_holding_projects": sum(bool(row["registered_holders"]) for row in rows),
        "government_title_holder_rows": sum(len(row["registered_holders"]) for row in rows),
        "holder_outcome_counts": dict(Counter(item["status"] for row in rows for item in row["holder_outcomes"])),
        "source_kind_record_counts": dict(Counter(item["evidence"]["kind"] for row in rows
                                                 for item in (*row["holders"], *row["registered_holders"]))),
        "holder_sources": sorted({item["evidence"]["source_sha256"] for row in rows for item in row["holders"]}),
        "rows": rows,
        **({"holder_issuer_link_counts": dict(link_reasons)} if v3 else {}),
        **({"exchange_directory": rolling[0].edition if rolling[0] else None,
            "exchange_directory_rows": len(rolling[0].rows) if rolling[0] else 0,
            "verified_scoped_announcements": len(rolling[1]),
            "exchange_code_removals": rolling[2]} if rolling else {}),
    }


def project_holders_csv(rows):
    """Serialize one row per Project with structured evidence for multiple legal holders."""
    with StringIO(newline="") as buffer:
        writer = csv.DictWriter(buffer, fieldnames=(
            "project_id", "project_name", "state", "cutoff", "holders", "holder_gap", "holder_conflicts",
            "registered_holders", "registered_holder_review_reason", "issuer", "listing_status", "listing_reason",
            "registered_holding_history", "government_title_review", "operator", "decision16", "leads",
        ), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            values = {column: row[column] for column in writer.fieldnames if column in row}
            values.update(listing_status=row["issuer"]["listing_status"], listing_reason=row["issuer"]["reason"])
            writer.writerow({key: canonical_json(value) if isinstance(value, (dict, list)) else value
                             for key, value in values.items()})
        return buffer.getvalue().encode("utf-8")


def attach_applicability_outcomes(receipt, applicability):
    """Join Decision 16 checks without treating holders or operators as applicability proof."""
    if applicability is None:
        return
    by_project = {row["project_id"]: row for row in applicability["rows"]}
    if by_project.keys() != {row["project_id"] for row in receipt["rows"]}:
        raise ContractViolation("Holder and applicability receipts differ in Project scope")
    for row in receipt["rows"]:
        outcome = by_project[row["project_id"]]
        row["decision16"] = {"status": outcome["status"], "reason": outcome.get("reason"),
                             "issuer_assertion": outcome.get("issuer_assertion"),
                             "a1_issuer_index": outcome.get("a1_issuer_index")}
    receipt["decision16_status_counts"] = dict(Counter(row["status"] for row in by_project.values()))
    receipt["decision17_operator_count"] = sum(row["operator"] is not None and
                                               row["operator"]["role"] == "ISSUER_SELF_DESCRIBED_OPERATOR"
                                               for row in receipt["rows"])
