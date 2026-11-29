"""Verify Census current attributes from the newest official issuer announcement."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import re

from .contracts import EvidenceAnchor, canonical_json
from .contracts.temporal import TemporalDecision, evaluate_temporal
from .development import bind_native_quote
from .documents import DocumentCache, DocumentError
from .issuer_publication import parse_index, select_latest
from .sources import ContentStore, IntegrityError, validate_edition_proofs


SCHEMA = "issuer-current-attributes-v1"
TENEMENT_SCOPE_SCHEMA = "issuer-current-attributes-v2"
TENEMENT_SCOPE_METHOD = "issuer-tenement-project-identity-v1"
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


def tenement_scope_matches(assertion, anchors, temporal, scope_evidence):
    """Check a secondary identity witness without weakening the primary source binding."""
    if (scope_evidence.get("method") != TENEMENT_SCOPE_METHOD
            or scope_evidence.get("project_id") != assertion.project_id
            or assertion.attribute_kind not in {"ASX_CODE", "UNLISTED_COMPANY"}
            or temporal["observation_role"] != "DOCUMENT"
            or assertion.publication_date != temporal.get("earliest_proven_public_date")):
        return False
    reference = EvidenceAnchor.from_dict(scope_evidence["anchor"])
    reference_time = TemporalDecision(**scope_evidence["temporal_decision"])
    time_body = {key: value for key, value in reference_time.to_dict().items() if key != "decision_id"}
    if (reference.source_sha == assertion.source_sha256 or reference.role != "CURRENT_PROJECT_TENEMENT_IDENTITY"
            or reference_time.source_sha256 != reference.source_sha or reference_time.status != "ELIGIBLE"
            or reference_time.cutoff != temporal["cutoff"] or reference_time.observation_role != "DOCUMENT"
            or not reference_time.matching_evidence_ids
            or reference_time.decision_id != sha256(canonical_json(time_body).encode()).hexdigest()
            or not re.fullmatch(r"[a-f0-9]{64}", scope_evidence.get("capture_sha256", ""))):
        return False
    by_role = {anchor.role: anchor for anchor in anchors}
    roles = {role: anchor.quote for role, anchor in by_role.items()}
    issuer, ticker = roles.get("CURRENT_ISSUER_NAME"), _plain(roles.get("CURRENT_ISSUER_TICKER", ""))
    witness = _tenement_witnesses(by_role, reference, issuer)
    if not (witness and assertion.scope == witness["project"] and scope_evidence.get("tenement") == witness["tenement"]
            and set(_TICKER.findall(ticker)) == {witness["code"]} and re.search(_phrase(issuer), ticker, re.I)):
        return False
    return assertion.controlled_term == (witness["code"] if assertion.attribute_kind == "ASX_CODE" else "ASX_LISTED")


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


def review_issuer_status(settings, projects, editions, verified, content, cache):
    """Read the version-pinned disposition plan and reverify every positive publication."""
    spec = json.loads(settings.issuer_status_path.read_bytes())
    if (spec["schema"] not in {SCHEMA, TENEMENT_SCOPE_SCHEMA} or spec["cutoff"] != settings.research_cutoff.isoformat()
            or spec["policy_sha256"] != POLICY_SHA):
        raise ValueError("Current-issuer policy does not match the pinned research cutoff")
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
        for kind, baseline_reason in case["targets"].items():
            column, _ = FIELDS[kind]
            claim = candidates.get(kind)
            outcome = "VERIFIED_ORIGINAL_CURRENT_ATTRIBUTE" if claim else _holder_outcome(kind, reason)
            row = {"project_id": key, "column_id": column, "attribute_kind": kind, "baseline_reason": baseline_reason,
                   "capture_sha256": digest, "source_sha256": edition["sha256"] if edition else None,
                   "reason": outcome, "status": "PASS" if claim else "FAIL" if (outcome or "").startswith("CONFLICTING_") else "BLOCKED"}
            if claim:
                found.append((row, claim, edition, temporal))
            rows.append(row)
    return rows, found
