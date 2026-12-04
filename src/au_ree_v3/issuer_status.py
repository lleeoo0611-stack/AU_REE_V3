"""Verify Census current attributes from the newest official issuer announcement."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
import re

from .contracts import EvidenceAnchor, canonical_json
from .contracts.temporal import TemporalDecision, TemporalEvidence, evaluate_temporal
from .development import bind_native_quote
from .documents import DocumentCache, DocumentError
from .exchange_listing import ASX_DIRECTORY, canonical_issuer_name, directory_reference_matches, load_asx_directory
from .issuer_publication import (
    NSW_PUBLIC_ATTACHMENT, completed_months, current_window_start, file_url, index_url, parse_index, select_latest,
)
from .sources import ContentStore, IntegrityError, validate_edition_proofs


SCHEMA = "issuer-current-attributes-v1"
TENEMENT_SCOPE_SCHEMA = "issuer-current-attributes-v2"
TENEMENT_SCOPE_METHOD = "issuer-tenement-project-identity-v1"
INDEX_SCOPE_SCHEMA = "issuer-current-attributes-v3"
INDEX_POLICY_VERSION = "census-issuer-index-selection-v2"
POLICY_VERSION = "census-issuer-current-selection-v1"
FIELDS = {
    "ASX_CODE": ("asx_code", {"ISSUER_TICKER_ATTESTED"}),
    "UNLISTED_COMPANY": ("unlisted_company", {"ASX_ISSUER_LISTED"}),
    "DEVELOPER": ("developer", {"CURRENT_PROJECT_OPERATOR", "CURRENT_PROJECT_HOLDER"}),
}
_CODE = r"[A-Z0-9]{3,6}"
_TICKER = re.compile(rf"\b(?i:ASX\s*(?:(?:company|stock)\s+)?(?:(?:code|ticker)\s*)?)[:–-]\s*({_CODE})\b")
_FORM = re.compile(r"\b(?:pty\.?\s+)?(?:limited|ltd\.?|inc\.?|nl|plc)\.?$", re.I)
_TRAILING_DESCRIPTORS = re.compile(r"\s+(?:rare earth(?:s| elements?)?|mineral sands|critical minerals?|"
                                   r"li[ -]+ree(?: exploration)?|ree(?: exploration)?|niobium[–-]ree)$", re.I)
_TRANSITION = re.compile(r"\b(?:will|would|proposed|option|subject to|conditional|former|previously|had been)\b", re.I)
_DELISTING = re.compile(r"\b(?:was|has been|is)\s+(?:delisted from|removed from)\s+(?:the\s+)?ASX\b", re.I)
_INDEX_DELISTING = re.compile(r"\b(?:delisting|removal from (?:the )?official list)\b", re.I)
_OTHER_PROJECT = re.compile(r"\b(?:adjoining|adjacent to|analogue|formerly held|formerly owned|peer project)\b", re.I)
_NON_PROJECT_SUFFIX = re.compile(
    r"^[\s-]+(?:(?:craton|province|region|basin)\b"
    r"|(?:(?:rare earths?|rare earth elements?|resources?|minerals?|metals?|mining)\s+)?"
    r"(?:(?:limited|ltd|plc|nl|pty)\b|\(ASX:))", re.I,
)
_LEGAL_ENTITY = r"[A-Z][A-Za-z0-9&' .-]{1,72}?(?:Pty\.? +)?(?:Limited|Ltd\.?|Inc\.?|NL|PLC)\b"
_TENEMENT_INTEREST_HEADER = re.compile(
    r"^Tenement table Tenement Number Project Area % Interest Held at end(?: For personal use only)? of quarter$", re.I,
)
_TENEMENT_INTEREST_ROW = re.compile(r"^(?P<tenement>EL\s+\d+) [A-Za-z][-\w .–&]{1,70} 100%$", re.I)
_PROJECT_TENEMENT = re.compile(
    rf"^(?:The )?(?P<project>[^.;]{{3,70}}?) (?:Project|Prospect) is within (?P<tenement>EL\s+\d+) "
    rf"and is 100% held by {_LEGAL_ENTITY}, a wholly[ -]owned subsidiary of (?P<issuer>{_LEGAL_ENTITY}) "
    rf"\(ASX:\s*(?P<code>{_CODE})(?:\s+or Company)?\)\.?$", re.I,
)
_POLICY = {
    "version": POLICY_VERSION, "months": 12, "fields": {k: [name, sorted(roles)] for k, (name, roles) in FIELDS.items()},
    "proof": "OFFICIAL_ASX_INDEX_LATEST_EXACT_PDF", "issuer_ticker_pattern": _TICKER.pattern,
    "project_pattern": _TRAILING_DESCRIPTORS.pattern, "transition_pattern": _TRANSITION.pattern,
    "named_operator_vocabulary": _LEGAL_ENTITY,
}
POLICY_SHA = sha256(canonical_json(_POLICY).encode()).hexdigest()
INDEX_POLICY = {
    "version": INDEX_POLICY_VERSION, "months": 12, "fields": ["ASX_CODE", "UNLISTED_COMPANY"],
    "scope_witness": "EXACT_CURRENT_ISSUER_DOCUMENT_NAMED_PROJECT_OR_VERIFIED_TENEMENT",
    "attribute_witness": "ASX_OFFICIAL_INDEX_ISSUER",
    "historical_policy_sha256": POLICY_SHA,
}
INDEX_POLICY_SHA = sha256(canonical_json(INDEX_POLICY).encode()).hexdigest()
ROLLING_SCOPE_SCHEMA = "issuer-current-attributes-v5"
ROLLING_INDEX_POLICY_VERSION = "census-issuer-rolling-index-selection-v1"
ROLLING_INDEX_POLICY = {
    "version": ROLLING_INDEX_POLICY_VERSION,
    "months": "PROFILE_ISSUER_ANNOUNCEMENT_WINDOW_MONTHS",
    "scope_witness": "NEWEST_VERIFIED_EXACT_ISSUER_EDITION_NAMING_REGISTERED_PROJECT_OR_VERIFIED_TENEMENT",
    "status_witness": "OFFICIAL_ASX_DIRECTORY_EXACT_LEGAL_NAME_AND_TICKER",
    "age": "COMPLETED_CALENDAR_MONTHS_AS_OF_RESEARCH_CUTOFF",
    "historical_policy_sha256": INDEX_POLICY_SHA,
}
ROLLING_INDEX_POLICY_SHA = sha256(canonical_json(ROLLING_INDEX_POLICY).encode()).hexdigest()
OPERATOR_SCOPE_SCHEMA = "issuer-current-attributes-v4"
OPERATOR_POLICY_VERSION = "census-issuer-self-described-operator-v1"
OPERATOR_ROLE = "ISSUER_SELF_DESCRIBED_OPERATOR"
_OPERATOR_INTEREST = "ISSUER_PROJECT_TENEMENT_INTEREST"
_OPERATOR_RELATION = "ISSUER_PROJECT_OPERATOR_RELATIONSHIP"
_OPERATOR_IDENTITY = "ISSUER_OPERATOR_DOCUMENT_IDENTITY"
_OPERATOR_TABLE_PROJECT = "ISSUER_OPERATOR_LEASE_SCHEDULE_PROJECT"
_OPERATOR_TABLE_LEASES = "ISSUER_OPERATOR_LEASE_SCHEDULE_IDENTIFIERS"
_ISSUER_CERTIFICATION = rf"\bcertify\b.+\bon behalf of (?P<issuer>{_LEGAL_ENTITY})\.?$"
_OPERATOR_TABLE = {
    "project": (_OPERATOR_TABLE_PROJECT, r"Name Of Operation\s+(?P<body>.+)"),
    "leases": (_OPERATOR_TABLE_LEASES, r"Mining Leases? #\s+(?P<body>ML\s*\d+(?:/\d+)?(?:\s*(?:&|and|,)\s*ML\s*\d+(?:/\d+)?)*)"),
    "tenement_interest": (_OPERATOR_INTEREST, r"Name Of Holder Of Mining Lease\s+(?P<body>.+)"),
    "operation": (_OPERATOR_RELATION, r"Name Of Operator\s+(?P<body>.+)"),
}
_TENURE = (
    r"(?:tenements?|(?:mining|mineral|retention|exploration|prospecting) (?:licen[cs]es?|leases?|permits?|rights?)"
    r"|(?:ML|EL|RL)\s*\d+(?:/\d+)?)"
)
_CURRENT_ROLE_EXCLUSIONS = re.compile(
    r"\b(?:not|no longer|former(?:ly)?|previous(?:ly)?|ceased|was|were|had|sold|disposed|unless|if|may|could|"
    r"planned|planning|expects?|intends?|agreement to|earning|earn.in|on behalf of|adjacent|adjoining|nearby|"
    r"according to|said|reported by|infrastructure access)\b|\b0\s?%", re.I,
)
_ROLE_CLAUSE = r"[^.!?;:]{0,120}?"
_OPERATING_ACTION = (
    r"(?:operates?|manages?|(?:is|are|acts? as) (?:the )?(?:(?:project|joint venture|JV) )?"
    r"(?:operator|manager)(?: and (?:operator|manager))? (?:of|for))"
)
_INTEREST_ACTION = r"(?:holds?|owns?|retains?|(?:has|have) (?:(?:an?|[1-9][\d.]*\s?(?:%|per cent)) )interest in)"
OPERATOR_POLICY = {
    "version": OPERATOR_POLICY_VERSION, "months": 12, "field": "DEVELOPER", "role": OPERATOR_ROLE,
    "purpose": "CENSUS_DISPLAY", "proof": "EXACT_ISSUER_DOCUMENT_WITH_PUBLISHER_EDITION_DATE",
    "anchors": [_OPERATOR_IDENTITY, _OPERATOR_INTEREST, _OPERATOR_RELATION],
    "tenure": _TENURE, "operating_action": _OPERATING_ACTION, "interest_action": _INTEREST_ACTION,
    "role_clause": _ROLE_CLAUSE, "exclusions": _CURRENT_ROLE_EXCLUSIONS.pattern, "previous_policy_sha256": INDEX_POLICY_SHA,
    "signed_lease_schedule": _OPERATOR_TABLE, "certification_pattern": _ISSUER_CERTIFICATION,
    "lease_schedule_publication": NSW_PUBLIC_ATTACHMENT,
}
OPERATOR_POLICY_SHA = sha256(canonical_json(OPERATOR_POLICY).encode()).hexdigest()
POLICY_VERSIONS = {POLICY_SHA: POLICY_VERSION, INDEX_POLICY_SHA: INDEX_POLICY_VERSION,
                   OPERATOR_POLICY_SHA: OPERATOR_POLICY_VERSION,
                   ROLLING_INDEX_POLICY_SHA: ROLLING_INDEX_POLICY_VERSION}
INDEX_FIELDS = ("ASX_CODE", "UNLISTED_COMPANY")
INDEX_SCOPE_ROLES = ("INDEXED_PROJECT_NAME", "INDEXED_PROJECT_TENEMENT")


def _plain(text):
    return " ".join(text.split())


def _core_name(name):
    return _FORM.sub("", _plain(name)).strip(" .")


def _phrase(text):
    return rf"(?<!\w){re.escape(text)}(?!\w)"


def _aliases(project):
    parts = project.name.split(" — ", 1)
    main = re.sub(r"\s+Project$", "", parts[0], flags=re.I)
    if len(parts) == 2 and re.search(r"\bscope$", parts[1], re.I):
        scope = re.sub(r"\s+(?:resource\s+)?scope$", "", parts[1], flags=re.I)
        if re.search(r"\b(?:as at|resource|total|indicated|inferred|blocks?|combined)\b", scope, re.I):
            return (main,) if scope.lower().startswith("as at ") else ()
        return (scope,)
    detail = _TRAILING_DESCRIPTORS.sub("", main)
    return tuple(dict.fromkeys(alias for alias in (main, detail) if len(alias) >= 5))


def _anchor(document, source_key, page, original, role):
    try:
        return bind_native_quote(document, source_key, page, original, role)
    except DocumentError:
        return None


def _headings(document):
    for page in range(1, min(2, len(document.pages)) + 1):
        lines = [_plain(line) for line in document.pages[page - 1].splitlines() if line.strip()]
        for index, line in enumerate(lines[:48]):
            yield page, line
            if index + 1 < len(lines):
                yield page, f"{line} {lines[index + 1]}"


def _declared_alias(quote, issuer):
    match = re.search(rf"{_phrase(issuer)}(?:\s*\(ASX:\s*{_CODE}\))?\s*"
                      r"\(([^():]{2,55}?)\s+or\s+the Company\)", quote, re.I)
    return match[1] if match else None


def _announcement_subject(document, source_key, issuer_name, code):
    cited = re.compile(rf"{_phrase(_core_name(issuer_name))}(?:\s+(?:pty\.?\s+)?(?:limited|ltd\.?|inc\.?|nl|plc)\b)?", re.I)
    issuer, ticker, alias = None, None, None
    for page, quote in _headings(document):
        present = cited.search(quote)
        if not present:
            continue
        issuer = issuer or _anchor(document, source_key, page, present[0], "CURRENT_ISSUER_NAME")
        if alias is None and _declared_alias(quote, present[0]):
            alias = _anchor(document, source_key, page, quote, "CURRENT_ISSUER_DEFINED_ALIAS")
        codes = _TICKER.findall(quote)
        if codes and set(codes) == {code}:
            ticker = ticker or _anchor(document, source_key, page, quote, "CURRENT_ISSUER_TICKER")
        if issuer and ticker:
            if alias:
                break
    return issuer, ticker, alias


def _project_role(quote, alias, issuer):
    """Validate only an explicit actor, held Project, or operator in the original text."""
    name, scope = _phrase(_core_name(issuer)), _phrase(alias)
    if _TRANSITION.search(quote):
        return None
    actor = rf"(?:{name}(?:\s+(?:pty\.?\s+)?(?:limited|ltd\.?|inc\.?|nl|plc)\b)?|\bthe company\b)"
    bridge = r"[^.;]{0,56}?"
    if re.search(rf"(?:{actor}\s+(?:is (?:the )?(?:project |JV )?operator (?:of|for)|operates?)\s+{bridge}{scope}|"
                 rf"{scope}{bridge}\b(?:is\s+)?operated by\s+{actor})", quote, re.I):
        return "CURRENT_PROJECT_OPERATOR"
    full = r"100\s*%\s*[-–]?\s*owned|wholly owned"
    if re.search(rf"(?:{actor}\s+(?:owns?|holds?)\s+100\s*%\s+(?:of\s+)?{bridge}{scope}|"
                 rf"\b(?:our|the company's)\s+(?:{full})\s+{scope}|"
                 rf"{scope}{bridge}(?:{full})\s+by\s+{actor})", quote, re.I):
        return "CURRENT_PROJECT_HOLDER"
    if re.search(rf"(?:\b(?:our|the company['’]s)\s+(?:(?:flagship|existing|exploration|100\s*%\s*[-–]?owned)\s+)*{scope}\b|"
                 rf"{actor}\s+(?:owns?|holds?|is (?:an?|a) joint venture partner in)\s+{bridge}{scope}|"
                 rf"{actor}\s+[^.;]{{0,100}}?\b(?:for|at)\s+its\s+{scope}[^.;]{{0,45}}?\bprojects?\b)", quote, re.I):
        return "CURRENT_PROJECT_RELATIONSHIP"
    return None


def _project_evidence(document, source_key, project, issuers):
    role_priority = {"CURRENT_PROJECT_OPERATOR": 0, "CURRENT_PROJECT_HOLDER": 1, "CURRENT_PROJECT_RELATIONSHIP": 2}
    found = {}
    for page, raw in enumerate(document.pages, 1):
        if not any(re.search(_phrase(alias), _plain(raw), re.I) for alias in _aliases(project)):
            continue
        for block in document.blocks(page):
            for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z])", _plain(block.text)):
                if not (0 < len(sentence) <= 420):
                    continue
                for alias in _aliases(project):
                    role = next((role for issuer in issuers if (role := _project_role(sentence, alias, issuer))), None)
                    if role is None or role in found:
                        continue
                    if anchor := _anchor(document, source_key, page, sentence, "CURRENT_PROJECT_RELATIONSHIP"):
                        found[role] = alias, anchor
    if not found:
        return None, None, None
    role = min(found, key=role_priority.__getitem__)
    alias, anchor = found[role]
    return alias, role, anchor


def _named_operator(quote, scope):
    if _TRANSITION.search(quote):
        return None
    subject = rf"(?i:{_phrase(scope)}[^.;]{{0,34}}?\b(?:is|are)\s+operated by\s+)"
    hit = re.search(rf"{subject}(?P<actor>{_LEGAL_ENTITY})", quote)
    return hit["actor"] if hit else None


def _operator_evidence(document, source_key, scope):
    found = {}
    for page, raw in enumerate(document.pages, 1):
        if "operated by" not in raw.casefold() or scope.casefold() not in _plain(raw).casefold():
            continue
        for block in document.blocks(page):
            for quote in re.split(r"(?<=[.;])\s+(?=[A-Z])", _plain(block.text)):
                name = _named_operator(quote, scope)
                if not name or name in found:
                    continue
                actor = _anchor(document, source_key, page, name, "CURRENT_NAMED_OPERATOR")
                relation = _anchor(document, source_key, page, quote, "CURRENT_NAMED_OPERATOR_RELATIONSHIP")
                if actor and relation:
                    found[name] = actor, relation
    return found


def _conflicting_listing(document, issuer):
    return any(_DELISTING.search(line) and re.search(_phrase(issuer), line, re.I) and not _TRANSITION.search(line)
               for page in document.pages for line in page.splitlines())


def assertion_matches(assertion, anchors, temporal, scope_evidence=None):
    roles = {anchor.role: anchor.quote for anchor in anchors}
    if scope_evidence is not None:
        return tenement_scope_matches(assertion, anchors, temporal, scope_evidence)
    issuer, relation = (roles.get(key) for key in ("CURRENT_ISSUER_NAME", "CURRENT_PROJECT_RELATIONSHIP"))
    alias = _declared_alias(_plain(roles.get("CURRENT_ISSUER_DEFINED_ALIAS", "")), issuer) if issuer else None
    names = tuple(name for name in (issuer, alias) if name)
    actor_role = next((role for name in names if relation and (role := _project_role(_plain(relation), assertion.scope, name))), None)
    if not actor_role:
        return False
    if assertion.publication_date != temporal.get("earliest_proven_public_date") or temporal["observation_role"] != "DOCUMENT":
        return False
    if assertion.attribute_kind == "ASX_CODE":
        ticker = _plain(roles.get("CURRENT_ISSUER_TICKER", ""))
        return set(_TICKER.findall(ticker)) == {assertion.controlled_term} and bool(re.search(_phrase(issuer), ticker, re.I))
    if assertion.attribute_kind == "UNLISTED_COMPANY":
        return assertion.controlled_term == "ASX_LISTED"
    if operator := roles.get("CURRENT_NAMED_OPERATOR"):
        return (assertion.controlled_term == operator and assertion.role == "CURRENT_PROJECT_OPERATOR"
                and _named_operator(roles.get("CURRENT_NAMED_OPERATOR_RELATIONSHIP", ""), assertion.scope) == operator)
    return assertion.controlled_term == issuer and actor_role == assertion.role


@dataclass(frozen=True)
class CurrentAttribute:
    kind: str
    role: str
    controlled: str
    scope: str
    anchors: tuple
    scope_evidence: dict | None = None
    index_evidence: dict | None = None

    @property
    def policy_sha256(self):
        if self.role == OPERATOR_ROLE:
            return OPERATOR_POLICY_SHA
        if not self.index_evidence:
            return POLICY_SHA
        return ROLLING_INDEX_POLICY_SHA if "issuer_announcement_window_months" in self.index_evidence else INDEX_POLICY_SHA


def _witness_matches(reference, temporal, anchor, months):
    try:
        publication = date.fromisoformat(reference["public_on"])
        cutoff = date.fromisoformat(temporal["cutoff"])
        code = reference["code"]
        document_key = reference["document_key"]
        scoped_url = f"{index_url(code)}#{document_key}"
        file_url(document_key)
        evidence = TemporalEvidence(anchor.source_sha, "PUBLISHER_EDITION_RECORD", reference["public_on"],
                                    scoped_url, reference["record_sha256"])
    except (KeyError, TypeError, ValueError):
        return False
    return (current_window_start(cutoff, months) <= publication <= cutoff
            and temporal["status"] == "ELIGIBLE" and temporal["observation_role"] == "DOCUMENT"
            and temporal["source_sha256"] == anchor.source_sha and reference["index_url"] == index_url(code)
            and temporal.get("earliest_proven_public_date") == reference["public_on"]
            and evidence.evidence_id in temporal["matching_evidence_ids"]
            and bool(re.fullmatch(r"[a-f0-9]{64}", reference["index_sha256"]))
            and bool(reference["issuer"].strip()))


def index_assertion_matches(assertion, anchors, temporal, index_evidence, scope_evidence=None, *, policy=INDEX_POLICY_SHA):
    if not index_evidence or assertion.attribute_kind not in INDEX_FIELDS or not anchors:
        return False
    anchor = anchors[0]
    code = index_evidence.get("code")
    expected_value = code if assertion.attribute_kind == "ASX_CODE" else "ASX_LISTED"
    months = index_evidence.get("issuer_announcement_window_months") if policy == ROLLING_INDEX_POLICY_SHA else 12
    if policy == ROLLING_INDEX_POLICY_SHA and not _rolling_reference_matches(index_evidence, temporal):
        return False
    if (assertion.controlled_term != expected_value or assertion.source_term != anchor.quote
            or assertion.publication_date != index_evidence.get("public_on")
            or anchor.role not in INDEX_SCOPE_ROLES or not _witness_matches(index_evidence, temporal, anchor, months)):
        return False
    if anchor.role == "INDEXED_PROJECT_NAME":
        return scope_evidence is None and bool(re.search(_phrase(assertion.scope), _plain(anchor.quote), re.I))
    if scope_evidence is None or not _index_tenement_matches(assertion, anchors, temporal, scope_evidence):
        return False
    if policy == ROLLING_INDEX_POLICY_SHA:
        historical = _PROJECT_TENEMENT.fullmatch(_plain(scope_evidence["anchor"]["quote"]))
        return bool(historical and _same_tenement_issuer(historical, index_evidence))
    return True


def is_index_policy(policy):
    return policy in (INDEX_POLICY_SHA, ROLLING_INDEX_POLICY_SHA)


def issuer_policy_supports(policy, kind, role=None):
    if policy == OPERATOR_POLICY_SHA:
        return kind == "DEVELOPER" and role in {None, OPERATOR_ROLE}
    return kind in FIELDS and (policy == POLICY_SHA or is_index_policy(policy) and kind in INDEX_FIELDS) and (
        role is None or role in FIELDS[kind][1]
    )


def _announcement_dates(publication, cutoff, months):
    return {
        "issuer_announcement_window_months": months,
        "announcement_window_start": current_window_start(cutoff, months).isoformat(),
        "announcement_cutoff": cutoff.isoformat(),
        "announcement_age_months": completed_months(publication, cutoff),
    }


def _announcement_dates_match(metadata, publication_date, cutoff_date):
    try:
        cutoff, publication = date.fromisoformat(cutoff_date), date.fromisoformat(publication_date)
        months = metadata["issuer_announcement_window_months"]
        if type(months) is not int or months < 1 or not current_window_start(cutoff, months) <= publication <= cutoff:
            return False
        return all(metadata.get(key) == value for key, value in _announcement_dates(publication, cutoff, months).items())
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


_ASX_PUBLIC_FIELDS = ("source_sha256", "source_capture_sha256", "source_url", "edition_date", "csv_row", "legal_name",
                      "source_evidence_mode", "lost_receipt_sha256", "acquisition_ledger_sha256")


def _rolling_reference_matches(index, temporal):
    listing = index.get("asx_listing", {})
    listing_time = listing.get("temporal_decision", {})
    return (
        _announcement_dates_match(index, index.get("public_on"), temporal["cutoff"])
        and listing.get("exchange") == "ASX"
        and listing.get("ticker") == index.get("code")
        and bool(canonical_issuer_name(listing.get("legal_name")))
        and canonical_issuer_name(listing.get("legal_name")) == canonical_issuer_name(index.get("issuer"))
        and listing.get("source_url") == ASX_DIRECTORY
        and listing_time.get("status") == "ELIGIBLE"
        and listing_time.get("observation_role") == "HISTORICAL_MEASUREMENT"
        and listing_time.get("effective_date") == listing.get("edition_date")
        and listing_time.get("source_sha256") == listing.get("source_sha256")
        and listing_time.get("earliest_proven_public_date") == listing.get("edition_date")
        and listing_time.get("cutoff") == temporal["cutoff"]
    )


def public_index_fields(index):
    fields = {f"issuer_index_{key}": index[field] for key, field in (
        ("code", "code"), ("url", "index_url"), ("sha256", "index_sha256"), ("document_key", "document_key"),
    )}
    if "issuer_announcement_window_months" in index:
        dates = _announcement_dates(
            date.fromisoformat(index["public_on"]), date.fromisoformat(index["announcement_cutoff"]),
            index["issuer_announcement_window_months"],
        )
        fields.update(dates)
        fields.update({f"issuer_asx_directory_{k}": v for k, v in index["asx_listing"].items() if k in _ASX_PUBLIC_FIELDS})
    return fields

def _public_directory_matches(metadata):
    try:
        version = date.fromisoformat(metadata["issuer_asx_directory_edition_date"])
        cutoff = date.fromisoformat(metadata["announcement_cutoff"])
        row = metadata["issuer_asx_directory_csv_row"]
        return (version <= cutoff and type(row) is int and row > 1
                and bool(metadata["issuer_asx_directory_legal_name"].strip())
                and metadata["issuer_asx_directory_source_url"] == ASX_DIRECTORY
                and directory_reference_matches({
                    key: metadata.get(f"issuer_asx_directory_{key}") for key in _ASX_PUBLIC_FIELDS
                }))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False

def matches_public_index(metadata, kind, value):
    code = metadata.get("issuer_index_code")
    digest = metadata.get("issuer_index_sha256")
    try:
        valid_url = metadata["issuer_index_url"] == index_url(code)
        file_url(metadata["issuer_index_document_key"])
    except (KeyError, TypeError, ValueError):
        return False
    if metadata.get("policy_sha256") == ROLLING_INDEX_POLICY_SHA and not (
        _announcement_dates_match(metadata, metadata.get("publication_date"), metadata.get("announcement_cutoff"))
        and _public_directory_matches(metadata)
    ):
        return False
    return valid_url and isinstance(digest, str) and bool(re.fullmatch(r"[a-f0-9]{64}", digest)) and (
        kind == "UNLISTED_COMPANY" or kind == "ASX_CODE" and code == value
    )


def _tenement_witnesses(anchors, reference, issuer):
    header_anchor = anchors.get("CURRENT_ISSUER_TENEMENT_HEADER")
    row_anchor = anchors.get("CURRENT_ISSUER_TENEMENT_ROW")
    if (header_anchor is None or row_anchor is None or header_anchor.page != row_anchor.page
            or header_anchor.text_span["end"] >= row_anchor.text_span["start"]):
        return None
    header = _TENEMENT_INTEREST_HEADER.fullmatch(_plain(header_anchor.quote))
    row = _TENEMENT_INTEREST_ROW.fullmatch(_plain(row_anchor.quote))
    project = _PROJECT_TENEMENT.fullmatch(_plain(reference.quote))
    if not (header and row and project and issuer):
        return None
    if (_plain(project["tenement"]).upper() != _plain(row["tenement"]).upper()
            or _core_name(project["issuer"]).casefold() != _core_name(issuer).casefold()):
        return None
    return project


def _validated_tenement_reference(assertion, temporal, scope_evidence):
    if (scope_evidence.get("method") != TENEMENT_SCOPE_METHOD
            or scope_evidence.get("project_id") != assertion.project_id
            or assertion.attribute_kind not in INDEX_FIELDS
            or temporal["observation_role"] != "DOCUMENT"
            or assertion.publication_date != temporal.get("earliest_proven_public_date")):
        return None
    reference = EvidenceAnchor.from_dict(scope_evidence["anchor"])
    reference_time = TemporalDecision(**scope_evidence["temporal_decision"])
    time_body = {key: value for key, value in reference_time.to_dict().items() if key != "decision_id"}
    if (reference.source_sha == assertion.source_sha256 or reference.role != "CURRENT_PROJECT_TENEMENT_IDENTITY"
            or reference_time.source_sha256 != reference.source_sha or reference_time.status != "ELIGIBLE"
            or reference_time.cutoff != temporal["cutoff"] or reference_time.observation_role != "DOCUMENT"
            or not reference_time.matching_evidence_ids
            or reference_time.decision_id != sha256(canonical_json(time_body).encode()).hexdigest()
            or not re.fullmatch(r"[a-f0-9]{64}", scope_evidence.get("capture_sha256", ""))):
        return None
    return reference


def tenement_scope_matches(assertion, anchors, temporal, scope_evidence):
    """Check the historical issuer-and-ticker-dependent project identity route."""
    reference = _validated_tenement_reference(assertion, temporal, scope_evidence)
    if reference is None:
        return False
    by_role = {anchor.role: anchor for anchor in anchors}
    roles = {role: anchor.quote for role, anchor in by_role.items()}
    issuer, ticker = roles.get("CURRENT_ISSUER_NAME"), _plain(roles.get("CURRENT_ISSUER_TICKER", ""))
    witness = _tenement_witnesses(by_role, reference, issuer)
    if not (witness and assertion.scope == witness["project"] and scope_evidence.get("tenement") == witness["tenement"]
            and set(_TICKER.findall(ticker)) == {witness["code"]} and re.search(_phrase(issuer), ticker, re.I)):
        return False
    return assertion.controlled_term == (witness["code"] if assertion.attribute_kind == "ASX_CODE" else "ASX_LISTED")


def _index_tenement_matches(assertion, anchors, temporal, scope_evidence):
    reference = _validated_tenement_reference(assertion, temporal, scope_evidence)
    if reference is None or len(anchors) != 2:
        return False
    anchor, header = anchors
    historical = _PROJECT_TENEMENT.fullmatch(_plain(reference.quote))
    current = _TENEMENT_INTEREST_ROW.fullmatch(_plain(anchor.quote))
    return bool(historical and current and historical["project"] == assertion.scope
                and header.role == "CURRENT_ISSUER_TENEMENT_HEADER" and header.page == anchor.page
                and _TENEMENT_INTEREST_HEADER.fullmatch(_plain(header.quote))
                and header.text_span["end"] < anchor.text_span["start"]
                and _plain(current["tenement"]).upper() == _plain(historical["tenement"]).upper()
                and scope_evidence.get("tenement") == historical["tenement"])


def index_scope_aliases(project):
    """Resolve registered aliases for review, retaining an explicit narrow scope when given."""
    if " — " in project.name:
        registered_scope = project.name.split(" — ", 1)[1]
        narrow = re.sub(r"\s+(?:niobium[–-]ree\s+|resource\s+)?scope$", "", registered_scope, flags=re.I)
        if narrow != registered_scope and not re.search(r"\b(?:as at|blocks?|combined|area|total|indicated|inferred)\b", narrow, re.I):
            return tuple(dict.fromkeys((narrow, *_aliases(project))))
    return _aliases(project)


def bind_index_scope(document, source_key, project, witness):
    """Read the registered native Project witness from the exact issuer PDF."""
    scope, quote = witness["scope"], witness["quote"]
    parent, delimiter, _ = project.name.partition(" — ")
    normalized = _plain(quote)
    if (scope not in index_scope_aliases(project) or not re.search(_phrase(scope), normalized, re.I)
            or _OTHER_PROJECT.search(quote)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_PROJECT_SCOPE_UNBOUND")
    if delimiter and re.fullmatch(r"(?:area|block|phase|stage)\s+\w+", scope, re.I) and not re.search(
        _phrase(re.sub(r"\s+Project$", "", parent, flags=re.I)), normalized, re.I,
    ):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_NARROW_SCOPE_PARENT_UNBOUND")
    return bind_native_quote(document, source_key, witness["page"], quote, "INDEXED_PROJECT_NAME",
                             context=witness.get("context_quote"))


def discover_named_project_witnesses(document, source_key, project, *, max_pages=None):
    """Locate reviewable native Project mentions in one already scoped issuer edition."""
    aliases = tuple((alias, re.compile(_phrase(alias), re.I))
                    for alias in sorted(index_scope_aliases(project), key=lambda item: (-len(item), item))
                    if len(alias) >= 4)
    discovered = set()
    for page, native in enumerate(document.pages[:max_pages], 1):
        if not any(pattern.search(_plain(native)) for _, pattern in aliases):
            continue
        for block in document.blocks(page):
            context = _plain(block.text)
            for quote in re.split(r"(?<=[.!?])\s+(?=[A-Z])", context):
                witness = _discovered_scope_witness(document, source_key, project, quote, context, page, aliases)
                if witness and (page, witness["quote"]) not in discovered:
                    discovered.add((page, witness["quote"]))
                    yield witness


def _discovered_scope_witness(document, source_key, project, quote, context, page, aliases):
    if len(quote) > 600 or _OTHER_PROJECT.search(quote):
        return None
    scope = next((alias for alias, pattern in aliases
                  if any(not _NON_PROJECT_SUFFIX.match(quote[match.end():]) for match in pattern.finditer(quote))), None)
    if not scope:
        return None
    witness = {"page": page, "scope": scope, "quote": quote}
    if quote != context and _plain(document.pages[page - 1]).count(quote) > 1:
        witness["context_quote"] = context
    try:
        bind_index_scope(document, source_key, project, witness)
    except DocumentError:
        return None
    return witness


def _operator_actor(issuer):
    form = r"(?:\s+(?:pty\.?\s+)?(?:limited|ltd\.?|inc\.?|nl|plc)\b)?"
    return rf"(?:{_phrase(_core_name(issuer))}{form}|\bthe company\b|\bwe\b)"


def _operator_roles(issuer, scope):
    actor, subject = _operator_actor(issuer), _phrase(scope)
    suffix = r"(?: [\w–-]+){0,4} (?:Project|Mine|Joint Venture|JV)"
    named = rf"{subject}(?:{suffix})?"
    active = (rf"{actor}\s+(?:(?:owns?|holds?) (?:and |& ))?{_OPERATING_ACTION}\s+(?:(?:the|its|our) )?"
              rf"{named}(?:$|[.,:;]|\s+(?:at|in|on|with|under|for)\b)")
    direct = rf"{named}\s+(?:is |are )?(?:operated|managed) by\s+{actor}(?!['’])"
    related = rf"{named}\s+(?:{_TENURE})\b|\b(?:{_TENURE})\s+(?:for|of|at|within|covering|forming) (?:the )?{named}"
    holds = rf"{actor}\s+{_INTEREST_ACTION}\s+{_ROLE_CLAUSE}(?:{related})"
    held = rf"(?:{related}){_ROLE_CLAUSE}\b(?:is |are )?(?:held|owned) by\s+{actor}(?!['’])"
    return {role: re.compile(expression, re.I) for role, expression in (
        (_OPERATOR_INTEREST, rf"(?:{holds}|{held})"), (_OPERATOR_RELATION, rf"(?:{active}|{direct})"),
    )}


def _declares_own_role(anchor, pattern):
    quote = _plain(anchor.quote)
    return (not _CURRENT_ROLE_EXCLUSIONS.search(quote) and not _TRANSITION.search(quote)
            and not _OTHER_PROJECT.search(quote) and pattern.search(quote) is not None)


def operator_assertion_matches(assertion, anchors, temporal):
    """Recheck issuer identity and both scoped role quotes in Census lineage."""
    publication = temporal.get("earliest_proven_public_date")
    if (not publication or temporal.get("observation_role") != "DOCUMENT"
            or assertion.role != OPERATOR_ROLE or assertion.attribute_kind != "DEVELOPER"
            or assertion.publication_date != publication or not anchors or anchors[0].page not in {1, 2}):
        return False
    cutoff, publication = date.fromisoformat(temporal["cutoff"]), date.fromisoformat(publication)
    if not current_window_start(cutoff) <= publication <= cutoff:
        return False
    if assertion.controlled_term != _operator_witness_issuer(anchors, assertion.scope):
        return False
    return True


def _operator_witness_issuer(anchors, scope):
    roles = tuple(anchor.role for anchor in anchors)
    primary = (_OPERATOR_IDENTITY, _OPERATOR_INTEREST, _OPERATOR_RELATION)
    if roles == (*primary, _OPERATOR_TABLE_PROJECT, _OPERATOR_TABLE_LEASES):
        return _lease_schedule_issuer(anchors, scope)
    if roles != primary:
        return None
    issuer, interest, operation = anchors
    if not _separate_operator_witnesses(interest, operation):
        return None
    patterns = _operator_roles(issuer.quote, scope)
    if all(
        _declares_own_role(anchor, patterns[anchor.role]) for anchor in (interest, operation)
    ):
        return issuer.quote
    return None


def _lease_schedule_issuer(anchors, scope):
    identity, interest, operation, name, leases = anchors
    ordered = name, operation, leases, interest, identity
    offsets = [anchor.text_span["start"] for anchor in ordered]
    if len({anchor.page for anchor in ordered}) != 1 or sorted(set(offsets)) != offsets:
        return None
    statement = _plain(identity.quote)
    certified = re.search(_ISSUER_CERTIFICATION, statement, re.I)
    if not certified or not re.search(_phrase(scope), statement, re.I):
        return None
    rows = {_OPERATOR_TABLE[field][0]: re.fullmatch(_OPERATOR_TABLE[field][1], _plain(anchor.quote), re.I)
            for field, anchor in zip(("project", "leases", "tenement_interest", "operation"), (name, leases, interest, operation))}
    if not all(rows.values()) or not re.search(_phrase(scope), rows[_OPERATOR_TABLE_PROJECT]["body"], re.I):
        return None
    issuer = certified["issuer"]
    if all(rows[role]["body"].casefold() == issuer.casefold() for role in (_OPERATOR_INTEREST, _OPERATOR_RELATION)):
        return issuer
    return None


def matches_public_operator(metadata, value):
    native = metadata.get("native_value", "")
    match = re.search(_ISSUER_CERTIFICATION, _plain(native), re.I)
    return bool(value) and value == (match["issuer"] if match else native)


def _separate_operator_witnesses(interest, operation):
    return _plain(interest.quote) != _plain(operation.quote) and (
        interest.page != operation.page or interest.text_span["start"] != operation.text_span["start"]
    )


def _bind_operator_roles(document, edition, project, witness, issuer_name):
    scope = witness["scope"]
    if scope not in index_scope_aliases(project):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_OPERATOR_PROJECT_SCOPE_UNBOUND")
    source_key, identity = edition["source_key"], witness["issuer"]
    if issuer_name is None:
        return _bind_lease_schedule_roles(document, source_key, witness)
    if identity["page"] not in {1, 2} or _core_name(identity["quote"]).casefold() != _core_name(issuer_name).casefold():
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_OPERATOR_IDENTITY_UNBOUND")
    issuer = bind_native_quote(document, source_key, identity["page"], identity["quote"], _OPERATOR_IDENTITY)
    patterns = _operator_roles(issuer.quote, scope)
    anchors = []
    for field, role in (("tenement_interest", _OPERATOR_INTEREST), ("operation", _OPERATOR_RELATION)):
        locator = witness[field]
        anchor = bind_native_quote(document, source_key, locator["page"], locator["quote"], role)
        if not _declares_own_role(anchor, patterns[role]):
            raise DocumentError("EVIDENCE_INSUFFICIENT", f"{role}_UNBOUND")
        anchors.append(anchor)
    if not _separate_operator_witnesses(*anchors):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_OPERATOR_INDEPENDENT_ANCHORS_UNAVAILABLE")
    return CurrentAttribute("DEVELOPER", OPERATOR_ROLE, issuer.quote, scope, (issuer, *anchors))


def _bind_lease_schedule_roles(document, source_key, witness):
    identity = witness["issuer"]
    anchors = [bind_native_quote(document, source_key, identity["page"], identity["quote"], _OPERATOR_IDENTITY)]
    for field in ("tenement_interest", "operation", "project", "leases"):
        role, _ = _OPERATOR_TABLE[field]
        locator = witness[field]
        anchors.append(bind_native_quote(document, source_key, locator["page"], locator["quote"], role))
    issuer = _lease_schedule_issuer(anchors, witness["scope"])
    if not issuer or anchors[0].page not in {1, 2}:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "SIGNED_ISSUER_LEASE_SCHEDULE_UNBOUND")
    return CurrentAttribute("DEVELOPER", OPERATOR_ROLE, issuer, witness["scope"], tuple(anchors))


def _operator_index_publication(proofs, witness, content, settings):
    if witness.get("publication_authority") == NSW_PUBLIC_ATTACHMENT:
        for proof in proofs:
            if proof.kind == "PUBLISHER_EDITION_RECORD" and proof.reference_sha256 == witness["publisher_proof_sha256"]:
                record = json.loads(content.read(proof.reference_sha256))
                if record["kind"] == NSW_PUBLIC_ATTACHMENT:
                    return None, proof.public_on
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_OPERATOR_PLANNING_PORTAL_WITNESS_UNBOUND")
    index = _official_index_witness(proofs, witness["code"], content, settings)
    if index["document_key"] != witness["document_key"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_OPERATOR_DOCUMENT_KEY_MISMATCH")
    return index["issuer"], index["public_on"]


def _published_operator_issuer(proofs, witness, content, settings, edition):
    issuer, publication = _operator_index_publication(proofs, witness, content, settings)
    temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=settings.research_cutoff.isoformat(),
                                 observation_role="DOCUMENT", acquired_at=edition["acquired_at"],
                                 reacquired_at=edition["reacquired_at"], evidence=proofs)
    cutoff = settings.research_cutoff
    if (temporal.status != "ELIGIBLE" or temporal.earliest_proven_public_date != publication
            or not current_window_start(cutoff) <= date.fromisoformat(publication) <= cutoff):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_OPERATOR_PUBLICATION_DAY_UNBOUND")
    return issuer, temporal


def _review_operator_scope(settings, case, project, editions, verified, content, cache):
    witness = case.get("operator_scope")
    if not witness:
        return None, None, None, case["operator_lookup_reason"]
    capture = witness["capture_sha256"]
    edition = editions.get(capture)
    if (not edition or capture not in verified or project.project_id not in edition["project_ids"]
            or witness["expected_source_sha256"] != edition["sha256"]):
        return None, edition, None, "ISSUER_OPERATOR_VERIFIED_EDITION_UNAVAILABLE"
    try:
        proofs = validate_edition_proofs(content, edition, settings.timezone)
        issuer, temporal = _published_operator_issuer(proofs, witness, content, settings, edition)
        document = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
        claim = _bind_operator_roles(document, edition, project, witness, issuer)
    except DocumentError as error:
        return None, edition, None, str(error)
    except (OSError, IntegrityError):
        return None, edition, None, "ISSUER_OPERATOR_ORIGINAL_REPLAY_BLOCKED"
    return claim, edition, temporal, None


def _tenement_scope_claims(document, edition, project, issuer, ticker, case, verified_scope):
    reference, reference_time, source = verified_scope
    primary = (
        ("issuer_name", "CURRENT_ISSUER_NAME"), ("ticker", "CURRENT_ISSUER_TICKER"),
        ("schedule_header", "CURRENT_ISSUER_TENEMENT_HEADER"), ("schedule_row", "CURRENT_ISSUER_TENEMENT_ROW"),
    )
    anchors = tuple(bind_native_quote(document, edition["source_key"], case[field]["page"], case[field]["quote"], role)
                    for field, role in primary)
    if _conflicting_listing(document, anchors[0].quote):
        return {}, "CONFLICTING_CURRENT_LISTING_EVIDENCE"
    witness = _tenement_witnesses({anchor.role: anchor for anchor in anchors}, reference, anchors[0].quote)
    if (not witness or witness["code"] != ticker or _core_name(anchors[0].quote).casefold() != _core_name(issuer).casefold()
            or not re.match(_phrase(witness["project"]), project.name, re.I)
            or set(_TICKER.findall(_plain(anchors[1].quote))) != {ticker}
            or not re.search(_phrase(anchors[0].quote), _plain(anchors[1].quote), re.I)):
        return {}, "EXACT_CURRENT_TENEMENT_AND_PROJECT_SCOPE_UNPROVEN"
    proof = {"method": TENEMENT_SCOPE_METHOD, "project_id": project.project_id, "tenement": witness["tenement"],
             "capture_sha256": source["receipt_sha256"], "source_url": source["url"], "anchor": reference.to_dict(),
             "temporal_decision": reference_time.to_dict()}
    return {
        kind: CurrentAttribute(kind, role, controlled, witness["project"], anchors, proof)
        for kind, role, controlled in (("ASX_CODE", "ISSUER_TICKER_ATTESTED", ticker),
                                       ("UNLISTED_COMPANY", "ASX_ISSUER_LISTED", "ASX_LISTED"))
    }, {"DEVELOPER": "TENEMENT_INTEREST_DOES_NOT_ATTEST_CURRENT_PROJECT_OPERATOR"}


def _read_tenement_scope(scope, project, editions, verified, content, cache, settings):
    capture = scope["capture_sha256"]
    source = editions.get(capture)
    if (not source or capture not in verified or project.project_id not in source["project_ids"]
            or source["sha256"] != scope["source_sha256"] or source["kind"] != "pdf"):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EXACT_PROJECT_TENEMENT_REFERENCE_UNAVAILABLE")
    digest = source["sha256"]
    proofs = validate_edition_proofs(content, source, settings.timezone)
    temporal = evaluate_temporal(source_sha256=digest, cutoff=settings.research_cutoff.isoformat(), observation_role="DOCUMENT",
                                 acquired_at=source["acquired_at"], reacquired_at=source["reacquired_at"], evidence=proofs)
    if temporal.status != "ELIGIBLE":
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EXACT_PROJECT_TENEMENT_REFERENCE_NOT_ELIGIBLE")
    document = cache.pdf(content.read(digest), digest)
    witness = scope["project_scope"]
    anchor = bind_native_quote(document, source["source_key"], witness["page"], witness["quote"], "CURRENT_PROJECT_TENEMENT_IDENTITY")
    return anchor, temporal, source


def _same_tenement_issuer(historical, index):
    return (
        historical["code"].upper() == index["code"]
        and canonical_issuer_name(historical["issuer"]) == canonical_issuer_name(index["issuer"])
    )


def _pinned_tenement_project(witness, historical, project, rolling_index):
    if rolling_index and not _same_tenement_issuer(historical, rolling_index):
        return False
    if historical["project"] in index_scope_aliases(project):
        return True
    return bool(witness.get("legacy_tenement_scope") and re.match(_phrase(historical["project"]), project.name, re.I))


def _index_tenement_witness(witness, document, edition, project, editions, verified, content, cache, settings,
                            *, rolling_index=None):
    reference, temporal, source = _read_tenement_scope(witness["tenement_identity"], project, editions, verified,
                                                       content, cache, settings)
    key = edition["source_key"]
    header = bind_native_quote(document, key, witness["page"], witness["header"], "CURRENT_ISSUER_TENEMENT_HEADER")
    anchor = bind_native_quote(document, key, witness["page"], witness["quote"], "INDEXED_PROJECT_TENEMENT")
    if (not _TENEMENT_INTEREST_HEADER.fullmatch(_plain(header.quote))
            or header.text_span["end"] >= anchor.text_span["start"]):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_TENEMENT_SCHEDULE_UNBOUND")
    historical = _PROJECT_TENEMENT.fullmatch(_plain(reference.quote))
    current = _TENEMENT_INTEREST_ROW.fullmatch(_plain(anchor.quote))
    if not (historical and current and _pinned_tenement_project(witness, historical, project, rolling_index)
            and _plain(historical["tenement"]).upper() == _plain(current["tenement"]).upper()):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_TENEMENT_PROJECT_UNBOUND")
    return historical["project"], (anchor, header), {
        "method": TENEMENT_SCOPE_METHOD, "project_id": project.project_id, "tenement": historical["tenement"],
        "capture_sha256": source["receipt_sha256"], "source_url": source["url"], "anchor": reference.to_dict(),
        "temporal_decision": temporal.to_dict(),
    }


def _official_index_witness(proofs, code, content, settings, *, months=12, include_instant=False):
    cutoff = settings.research_cutoff
    beginning = current_window_start(cutoff, months)
    for proof in proofs:
        if proof.kind != "PUBLISHER_EDITION_RECORD":
            continue
        record = json.loads(content.read(proof.reference_sha256))
        if record["kind"] != "ASX_OFFICIAL_INDEX" or code is not None and record["code"] != code:
            continue
        index = record["index"]
        issuer = parse_index(index["body"], record["code"])
        publication = date.fromisoformat(proof.public_on)
        if not beginning <= publication <= cutoff:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_SCOPE_OUTSIDE_WINDOW")
        if any(
            publication <= datetime.fromisoformat(row["date"]).astimezone(settings.timezone).date() <= cutoff
            and _INDEX_DELISTING.search(row.get("headline", "")) for row in issuer["items"]
        ):
            raise DocumentError("SCIENTIFIC_CONFLICT", "CONFLICTING_CURRENT_LISTING_EVIDENCE")
        witness = {"code": issuer["symbol"], "issuer": issuer["displayName"], "index_url": index["url"],
                   "index_sha256": index["sha256"], "document_key": record["document_key"],
                   "record_sha256": proof.reference_sha256, "public_on": proof.public_on}
        if include_instant:
            witness["publication_instant"] = next(row["date"] for row in issuer["items"]
                                                  if row["documentKey"] == record["document_key"])
        return witness
    raise DocumentError("EVIDENCE_INSUFFICIENT", "OFFICIAL_ISSUER_INDEX_WITNESS_UNAVAILABLE")


def indexed_listing_claims(settings, case, project, edition, editions, verified, content, cache):
    """Replay separate scope and listing witnesses for an exact issuer-indexed PDF."""
    source = edition["sha256"]
    witness = case["index_scope"]
    if witness["expected_source_sha256"] != source:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_PROJECT_EDITION_MISMATCH")
    proofs = validate_edition_proofs(content, edition, settings.timezone)
    index = _official_index_witness(proofs, witness["code"], content, settings)
    if index["document_key"] != witness["document_key"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_PROJECT_DOCUMENT_KEY_MISMATCH")
    temporal = evaluate_temporal(source_sha256=source, cutoff=settings.research_cutoff.isoformat(),
                                 observation_role="DOCUMENT", acquired_at=edition["acquired_at"],
                                 reacquired_at=edition["reacquired_at"], evidence=proofs)
    if temporal.status != "ELIGIBLE" or temporal.earliest_proven_public_date != index["public_on"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_PUBLICATION_DAY_UNBOUND")
    document = cache.pdf(content.read(source), source, witness["page"])
    if "tenement_identity" in witness:
        scope, anchors, reference = _index_tenement_witness(witness, document, edition, project, editions, verified,
                                                             content, cache, settings)
    else:
        scope, reference = witness["scope"], None
        anchors = (bind_index_scope(document, edition["source_key"], project, witness),)
    return _index_claims(index, scope, anchors, reference), temporal


def _index_claims(index, scope, anchors, reference):
    return {
        "ASX_CODE": CurrentAttribute("ASX_CODE", "ISSUER_TICKER_ATTESTED", index["code"], scope, anchors, reference, index),
        "UNLISTED_COMPANY": CurrentAttribute("UNLISTED_COMPANY", "ASX_ISSUER_LISTED", "ASX_LISTED", scope, anchors, reference, index),
    }


def current_claims(document, edition, project, issuer, ticker):
    key = edition["source_key"]
    issuer_anchor, ticker_anchor, alias_anchor = _announcement_subject(document, key, issuer, ticker)
    if issuer_anchor is None:
        return {}, "ANNOUNCEMENT_ISSUER_UNPROVEN"
    name = issuer_anchor.quote
    if _conflicting_listing(document, name):
        return {}, "CONFLICTING_CURRENT_LISTING_EVIDENCE"
    alias = _declared_alias(alias_anchor.quote, name) if alias_anchor else None
    scope, role, relation = _project_evidence(document, key, project, tuple(actor for actor in (name, alias) if actor))
    if relation is None:
        return {}, "SUBJECT_AMBIGUOUS"
    subject = (issuer_anchor, relation, alias_anchor) if alias_anchor else (issuer_anchor, relation)
    results = {"UNLISTED_COMPANY": CurrentAttribute("UNLISTED_COMPANY", "ASX_ISSUER_LISTED", "ASX_LISTED", scope, subject)}
    if ticker_anchor is not None:
        results["ASX_CODE"] = CurrentAttribute("ASX_CODE", "ISSUER_TICKER_ATTESTED", ticker, scope, (*subject, ticker_anchor))
    operators = _operator_evidence(document, key, scope)
    if len(operators) > 1:
        return results, {"DEVELOPER": "CONFLICTING_CURRENT_OPERATOR_EVIDENCE"}
    if operators:
        operator, witnesses = next(iter(operators.items()))
        results["DEVELOPER"] = CurrentAttribute("DEVELOPER", "CURRENT_PROJECT_OPERATOR", operator, scope,
                                                (witnesses[0], *subject, witnesses[1]))
    elif role in FIELDS["DEVELOPER"][1]:
        results["DEVELOPER"] = CurrentAttribute("DEVELOPER", role, name, scope, subject)
    return results, None


def _holder_outcome(kind, error):
    if error:
        if not isinstance(error, dict):
            return error
        if kind in error:
            return error[kind]
    return {"ASX_CODE": "QUOTE_DOES_NOT_BIND_EXCHANGE_TICKER_TO_PROJECT_ISSUER", "DEVELOPER": "OPERATOR_NOT_STATED"}.get(kind)


def _replay_announcement(case, project, edition, content, cache, settings, editions, verified):
    proofs = validate_edition_proofs(content, edition, settings.timezone)
    source = edition["sha256"]
    indexes = [json.loads(content.read(proof.reference_sha256)) for proof in proofs if proof.kind == "PUBLISHER_EDITION_RECORD"]
    index = next((row for row in indexes if row["kind"] == "ASX_OFFICIAL_INDEX" and row["code"] == case["code"]), None)
    if not index or case["code"] != project.listing_code:
        return {}, None, "INDEX_OR_ISSUER_MISMATCH"
    issuer = parse_index(index["index"]["body"], case["code"])
    latest, reason = select_latest(issuer, settings.research_cutoff, settings.timezone)
    if not latest or latest["documentKey"] != index["document_key"]:
        return {}, None, reason or "ANNOUNCEMENT_NOT_LATEST"
    temporal = evaluate_temporal(source_sha256=source, cutoff=settings.research_cutoff.isoformat(), observation_role="DOCUMENT",
                                 acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs)
    if temporal.status != "ELIGIBLE":
        return {}, temporal, temporal.reason
    document = cache.pdf(content.read(source), source)
    if scope := case.get("tenement_scope"):
        if scope["expected_current_sha256"] != source:
            return {}, temporal, "LATEST_TENEMENT_PUBLICATION_EDITION_UNREVIEWED"
        reference = _read_tenement_scope(scope, project, editions, verified, content, cache, settings)
        candidates, reason = _tenement_scope_claims(document, edition, project, issuer["displayName"], issuer["symbol"], scope, reference)
        return candidates, temporal, reason
    candidates, reason = current_claims(document, edition, project, issuer["displayName"], issuer["symbol"])
    return candidates, temporal, reason


def _review_index_scope(settings, case, project, editions, verified, content, cache):
    scope = case.get("index_scope")
    if not scope:
        return {}, None, None, case["index_lookup_reason"]
    capture = scope["capture_sha256"]
    edition = editions.get(capture)
    if not edition or capture not in verified or project.project_id not in edition["project_ids"]:
        return {}, edition, None, "ISSUER_INDEX_VERIFIED_CAPTURE_UNAVAILABLE"
    try:
        claims, temporal = indexed_listing_claims(settings, case, project, edition, editions, verified, content, cache)
    except DocumentError as error:
        return {}, edition, None, str(error)
    except (OSError, IntegrityError):
        return {}, edition, None, "ISSUER_INDEX_ORIGINAL_REPLAY_BLOCKED"
    return claims, edition, temporal, None


def _conflicting_issuer_routes(case, existing, indexed):
    has_listing = any(kind in existing for kind in INDEX_FIELDS)
    return has_listing and indexed and case["code"] != indexed["ASX_CODE"].controlled


def _pinned_rolling_scope(case, index, edition):
    witness = case.get("index_scope")
    if witness and (witness["expected_source_sha256"], witness["document_key"]) == (edition["sha256"], index["document_key"]):
        return witness
    witness = case.get("tenement_scope")
    if witness and witness["expected_current_sha256"] == edition["sha256"]:
        return {"page": witness["schedule_row"]["page"], "quote": witness["schedule_row"]["quote"],
                "header": witness["schedule_header"]["quote"], "tenement_identity": witness, "legacy_tenement_scope": True}
    return None


def _rolling_project_scope(settings, case, project, edition, index, document, editions, verified, content, cache):
    source_key = edition["source_key"]
    witness = _pinned_rolling_scope(case, index, edition)
    if witness and "tenement_identity" in witness:
        return _index_tenement_witness(
            witness, document, edition, project, editions, verified, content, cache, settings, rolling_index=index,
        )
    accepted_codes = {project.listing_code, case.get("code"), (case.get("index_scope") or {}).get("code")}
    if index["code"] not in accepted_codes:
        names = (index["issuer"], _core_name(index["issuer"]))
        if _project_evidence(document, source_key, project, names)[2] is None:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_PROJECT_RELATIONSHIP_NOT_ATTESTED")
    if not witness:
        witness = next(discover_named_project_witnesses(document, source_key, project), None)
    if not witness:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_PROJECT_SCOPE_UNBOUND")
    anchor = bind_index_scope(document, source_key, project, witness)
    return witness["scope"], (anchor,), None


def _read_rolling_edition(settings, case, project, edition, editions, verified, content, cache):
    source = edition["sha256"]
    months = settings.issuer_announcement_window_months
    proofs = validate_edition_proofs(content, edition, settings.timezone)
    index = _official_index_witness(proofs, None, content, settings, months=months, include_instant=True)
    cutoff = settings.research_cutoff
    temporal = evaluate_temporal(
        source_sha256=source, cutoff=cutoff.isoformat(), publication_date=index["public_on"], observation_role="DOCUMENT",
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs,
    )
    if temporal.status != "ELIGIBLE" or temporal.earliest_proven_public_date != index["public_on"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_INDEX_PUBLICATION_DAY_UNBOUND")
    index.update(_announcement_dates(date.fromisoformat(index["public_on"]), cutoff, months))
    document = cache.pdf(content.read(source), source)
    scope, anchors, reference = _rolling_project_scope(
        settings, case, project, edition, index, document, editions, verified, content, cache,
    )
    return index, edition, temporal, scope, anchors, reference


def _latest_rolling_edition(settings, case, project, eligible_editions, editions, verified, content, cache):
    candidates, errors = {}, set()
    for edition in eligible_editions:
        try:
            candidate = _read_rolling_edition(settings, case, project, edition, editions, verified, content, cache)
        except DocumentError as error:
            errors.add(str(error))
            continue
        except (OSError, IntegrityError, KeyError, TypeError, ValueError):
            errors.add("ISSUER_INDEX_ORIGINAL_REPLAY_BLOCKED")
            continue
        index = candidate[0]
        instant = datetime.fromisoformat(index["publication_instant"])
        key = (index["code"], index["document_key"], edition["sha256"])
        candidates.setdefault(instant, {})[key] = candidate
    if not candidates:
        if len(errors) == 1:
            return None, next(iter(errors))
        return None, "NO_VERIFIED_IN_WINDOW_NAMED_PROJECT_ANNOUNCEMENT" if errors else case["index_lookup_reason"]
    latest = candidates[max(candidates)]
    if len(latest) != 1:
        return None, "CONFLICTING_CURRENT_ANNOUNCEMENT_ORDER"
    return next(iter(latest.values())), None


def _listing_disposition(directory, candidate, reason):
    if candidate is None:
        return {}, None, None, reason, None
    index, edition, temporal, scope, anchors, reference = candidate
    announcement = {
        "capture_sha256": edition["receipt_sha256"], "source_sha256": edition["sha256"], "source_url": edition["url"],
        "scope": scope, "scope_locator": anchors[0].locator, "scope_quote": anchors[0].quote,
        **{key: index[key] for key in ("code", "issuer", "public_on", "publication_instant",
                                      "announcement_age_months", "issuer_announcement_window_months")},
    }
    if directory is None:
        return {}, edition, temporal, "ASX_CUTOFF_DIRECTORY_UNAVAILABLE", announcement
    listing = directory.find(index["code"], index["issuer"])
    if listing is None:
        return {}, edition, temporal, directory.status(index["code"], index["issuer"]), announcement
    index = {**index, "asx_listing": listing}
    return _index_claims(index, scope, anchors, reference), edition, temporal, None, announcement


def _rolling_row(case, kind, disposition, policy_key, policy):
    claim, edition, _, reason = disposition
    outcome = "VERIFIED_ORIGINAL_CURRENT_ATTRIBUTE" if claim else reason
    return {"project_id": case["project_id"], "column_id": FIELDS[kind][0], "attribute_kind": kind,
            "baseline_reason": case["targets"].get(kind, "ROLLING_ISSUER_EVIDENCE_REVIEW"),
            "capture_sha256": edition["receipt_sha256"] if edition else None,
            "source_sha256": edition["sha256"] if edition else None,
            "reason": outcome, "status": "PASS" if claim else "FAIL" if (outcome or "").startswith("CONFLICTING_") else "BLOCKED",
            policy_key: policy}


def _review_rolling_issuer_status(spec, settings, projects, editions, verified, content, cache):
    cases = {case["project_id"]: case for case in spec["cases"]}
    if (spec["cutoff"] != settings.research_cutoff.isoformat() or spec["policy_sha256"] != POLICY_SHA
            or spec.get("index_policy_sha256") != INDEX_POLICY_SHA or spec.get("operator_policy_sha256") != OPERATOR_POLICY_SHA
            or spec.get("rolling_index_policy_sha256") != ROLLING_INDEX_POLICY_SHA
            or len(cases) != len(spec["cases"]) or set(cases) != set(projects)):
        raise ValueError("Rolling issuer policy must match the profile and cover every registered Project")
    directory = load_asx_directory(settings.project_holders_path, settings, content)
    by_project = defaultdict(list)
    for capture in sorted(verified & editions.keys()):
        edition = editions[capture]
        if edition["kind"] == "pdf" and any(
            proof["kind"] == "PUBLISHER_EDITION_RECORD" for proof in edition["temporal_evidence"]
        ):
            for key in edition["project_ids"]:
                by_project[key].append(edition)
    rows, found = [], []
    for key, case in cases.items():
        project = projects[key]
        candidate, reason = _latest_rolling_edition(settings, case, project, by_project[key], editions, verified, content, cache)
        claims, edition, temporal, reason, announcement = _listing_disposition(directory, candidate, reason)
        for kind in INDEX_FIELDS:
            claim = claims.get(kind)
            row = _rolling_row(case, kind, (claim, edition, temporal, reason), "index_policy_sha256", ROLLING_INDEX_POLICY_SHA)
            if announcement:
                row["verified_announcement"] = announcement
            rows.append(row)
            if claim:
                found.append((row, claim, edition, temporal))
        operator = _review_operator_scope(settings, case, project, editions, verified, content, cache)
        row = _rolling_row(case, "DEVELOPER", operator, "operator_policy_sha256", OPERATOR_POLICY_SHA)
        rows.append(row)
        claim, edition, temporal, _ = operator
        if claim:
            found.append((row, claim, edition, temporal))
    return rows, found


def review_issuer_status(settings, projects, editions, verified, content, cache):
    """Read the version-pinned disposition plan and reverify every positive publication."""
    spec = json.loads(settings.issuer_status_path.read_bytes())
    if spec["schema"] == ROLLING_SCOPE_SCHEMA:
        return _review_rolling_issuer_status(spec, settings, projects, editions, verified, content, cache)
    if getattr(settings, "issuer_announcement_window_months", 12) != 12:
        raise ValueError("The pinned current-issuer binding contract requires its historical twelve-month window")
    has_operator = spec["schema"] == OPERATOR_SCOPE_SCHEMA
    has_index = has_operator or spec["schema"] == INDEX_SCOPE_SCHEMA
    if (spec["schema"] not in {SCHEMA, TENEMENT_SCOPE_SCHEMA, INDEX_SCOPE_SCHEMA, OPERATOR_SCOPE_SCHEMA}
            or spec["cutoff"] != settings.research_cutoff.isoformat()
            or spec["policy_sha256"] != POLICY_SHA
            or has_index and spec.get("index_policy_sha256") != INDEX_POLICY_SHA
            or has_operator and spec.get("operator_policy_sha256") != OPERATOR_POLICY_SHA):
        raise ValueError("Current-issuer policy does not match the pinned research cutoff")
    if has_operator and {case["project_id"] for case in spec["cases"] if "DEVELOPER" in case["targets"]} != set(projects):
        raise ValueError("Current-issuer operator plan must dispose every registered Project")
    found, rows, cases = [], [], set()
    for case in spec["cases"]:
        key, digest = case["project_id"], case.get("capture_sha256")
        if spec["schema"] == SCHEMA and "tenement_scope" in case:
            raise ValueError("Current tenement identity evidence requires the v2 binding contract")
        project, edition = projects[key], editions.get(digest)
        if key in cases:
            raise ValueError("Duplicate current-issuer project plan")
        cases.add(key)
        candidates, temporal, reason = {}, None, case.get("lookup_status")
        if edition is not None and digest in verified and key in edition["project_ids"]:
            try:
                candidates, temporal, reason = _replay_announcement(case, project, edition, content, cache, settings, editions, verified)
            except DocumentError as error:
                reason = str(error) if case.get("tenement_scope") else "OFFICIAL_ANNOUNCEMENT_REPLAY_BLOCKED"
            except (OSError, IntegrityError):
                reason = "OFFICIAL_ANNOUNCEMENT_REPLAY_BLOCKED"
        elif digest:
            reason = "VERIFIED_CAPTURE_UNAVAILABLE"
        indexed = (_review_index_scope(settings, case, project, editions, verified, content, cache) if has_index
                   else ({}, None, None, None))
        index_claims, index_edition, index_time, index_reason = indexed
        issuer_conflict = _conflicting_issuer_routes(case, candidates, index_claims)
        for kind, baseline_reason in case["targets"].items():
            column, _ = FIELDS[kind]
            claim = candidates.get(kind)
            selected_edition, selected_temporal = edition, temporal
            kind_reason = reason
            if not claim and has_index and kind in INDEX_FIELDS:
                claim = index_claims.get(kind)
                selected_edition, selected_temporal = index_edition, index_time
                kind_reason = index_reason
            if issuer_conflict and kind in INDEX_FIELDS:
                claim, kind_reason = None, "CONFLICTING_CURRENT_ISSUER_LINKS"
            operator_target = has_operator and kind == "DEVELOPER"
            if operator_target:
                claim, selected_edition, selected_temporal, kind_reason = _review_operator_scope(
                    settings, case, project, editions, verified, content, cache,
                )
            outcome = "VERIFIED_ORIGINAL_CURRENT_ATTRIBUTE" if claim else _holder_outcome(kind, kind_reason)
            row = {"project_id": key, "column_id": column, "attribute_kind": kind, "baseline_reason": baseline_reason,
                   "capture_sha256": selected_edition["receipt_sha256"] if selected_edition else None if operator_target else digest,
                   "source_sha256": selected_edition["sha256"] if selected_edition else None,
                   "reason": outcome, "status": "PASS" if claim else "FAIL" if (outcome or "").startswith("CONFLICTING_") else "BLOCKED"}
            if has_index and kind in INDEX_FIELDS:
                row["index_policy_sha256"] = INDEX_POLICY_SHA
            if operator_target:
                row["operator_policy_sha256"] = OPERATOR_POLICY_SHA
            if claim:
                found.append((row, claim, selected_edition, selected_temporal))
            rows.append(row)
    return rows, found
